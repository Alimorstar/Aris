"""编译：链脚本 → 任务函数 → 节点嵌套函数。**纯 Python 作用域，不加任何魔法。**

## 层级就是 Python 的层级

```
链 = 一个脚本
  └── 任务 = 一级函数
        └── 节点 = 二级函数（嵌在任务函数里）
```

执行器生成的代码形状：

```python
# 链级 preamble：直接 exec 在链命名空间里 —— 这就是「脚本位置」
import lib1
abc = 0

def __aris_task__(__by_id__, __by_name__):
    # 任务 preamble（任务体的开头）
    import lib2

    def 节点一():                 # 节点 = 嵌在任务里的函数
        global abc               # 想穿透就用 Python 自己的方式
        abc = 1
        lib1.f(); lib2.g()

    __by_id__.update({"<id>": 节点一})
    __by_name__.update({"节点一": 节点一})
```

## 作用域规则（就是 Python 的规则）

| 写在哪 | 谁能用 | 想改它 |
| --- | --- | --- |
| 链 preamble（脚本位置） | 所有任务、所有节点 | 节点里写 `global` |
| 任务 preamble | 这个任务里的所有节点（闭包） | 节点里写 `nonlocal` |
| 节点函数体内 | 只有这个节点自己 | —— |

**节点里 `import x` / `x = 1` 是节点自己的局部变量**，别的节点看不到。
要在节点之间共享，就放到链 preamble 或任务 preamble，或者用 `global` / `nonlocal` 穿透。

> 早先的版本在这里加过一个「节点结束后把 locals 自动提升进共享命名空间」的机制，
> **那是错的** —— 它把 Python 的作用域规则偷偷改掉了。已删除。

## 节点函数的名字

优先用节点名（Python 3 允许中文标识符），不合法或撞名就退回 `node_<序号>`。
所以节点代码里可以直接调用同任务的其他节点：``节点二()``。
"""

from __future__ import annotations

import ast
import builtins as _builtins
import io
import keyword
import re
import tokenize
import unicodedata
from inspect import CO_GENERATOR
from types import CodeType
from typing import Any, Dict, List, Optional, Set, Tuple

from ..models import Node, Task

#: 任务函数在链命名空间里的名字
TASK_FN_NAME = "__aris_task__"

#: 任务函数的两个注册参数
REG_BY_ID = "__by_id__"
REG_BY_NAME = "__by_name__"

#: 注入到链命名空间的名字 —— 节点函数不能叫这些
RESERVED_NAMES = frozenset({
    TASK_FN_NAME, REG_BY_ID, REG_BY_NAME,
    "ctx", "log", "var", "chain", "proc", "save_image",
    "fail", "abort", "done", "is_done", "undone",
    "check_stop", "stop_requested", "sleep", "report",
})

#: 内建名（``type`` / ``open`` / ``list`` …）—— 节点函数不能叫这些，
#: 否则同任务所有节点的内建调用都会被顶掉。
BUILTIN_NAMES = frozenset(dir(_builtins))

#: 完成标记的键前缀。规范写法：`var.set("done:<节点id>", True)`。
DONE_PREFIX = "done:"

#: 默认作用域：不属于任何任务的变量。
DEFAULT_SCOPE = ""


# --------------------------------------------------------------------------- 名字

def collect_identifiers(code: str) -> Set[str]:
    """从一段代码里收集出现过的标识符名（给节点函数起名时避开用）。

    收集：``ast.Name.id`` / ``ast.alias.name``（含 ``asname``）/
    ``FunctionDef.name`` / ``ClassDef.name`` / ``arg.arg`` / ``global`` / ``nonlocal``。
    解析不了（语法错误）就返回空集 —— 不影响调用方。
    """
    out: Set[str] = set()
    if not (code or "").strip():
        return out
    try:
        tree = ast.parse(_prepare(code))
    except (SyntaxError, ValueError):
        return out
    for item in ast.walk(tree):
        if isinstance(item, ast.Name):
            out.add(item.id)
        elif isinstance(item, ast.alias):
            out.add(item.name.split(".", 1)[0])
            if item.asname:
                out.add(item.asname)
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(item.name)
        elif isinstance(item, ast.arg):
            out.add(item.arg)
        elif isinstance(item, (ast.Global, ast.Nonlocal)):
            out.update(item.names)
    return out


def node_function_name(
    node: Node,
    index: int,
    used: Set[str],
    avoid: Optional[Set[str]] = None,
) -> str:
    """给节点函数起个合法、不撞名的名字。

    除了本任务已有的节点函数名（``used``）和注入名（``RESERVED_NAMES``），
    还要避开：

    - ``avoid``：调用方传进来的「链 preamble / 任务 preamble 里出现过的标识符」
      —— 节点函数定义在任务函数里，会盖掉同名的外层变量；
    - ``BUILTIN_NAMES``：``type`` / ``open`` / ``list`` 之类，
      顶掉之后同任务所有节点的内建调用都会坏掉。
    """
    extra = set(avoid or ())
    candidate = (node.name or "").strip()
    if candidate and not node_name_problem(candidate, used, extra):
        used.add(unicodedata.normalize("NFKC", candidate))
        return candidate

    base = "node_%d" % index
    name = base
    n = 1
    while (
        name in used
        or name in RESERVED_NAMES
        or name in BUILTIN_NAMES
        or name in extra
    ):
        name = "%s_%d" % (base, n)
        n += 1
    used.add(name)
    return name


def node_name_problem(name: str, used: Set[str], avoid: Set[str]) -> Optional[str]:
    if not name.isidentifier():
        return "不是合法的 Python 标识符"
    if keyword.iskeyword(name):
        return "是 Python 关键字"
    canonical = unicodedata.normalize("NFKC", name)
    if canonical.startswith("__"):
        return "以 __ 开头"
    if canonical in RESERVED_NAMES:
        return "撞了注入到节点里的名字"
    if canonical in BUILTIN_NAMES:
        return "撞了 Python 内建名"
    if canonical in avoid:
        return "撞了链 preamble / 任务 preamble 里出现过的名字"
    if canonical in used:
        return "和同任务里前面的节点重名（含 Python 规范化后重名）"
    return None


# --------------------------------------------------------------------------- 语法检查


def _literal_continuations(code: str) -> Set[int]:
    """字符串起始行之后、结束行之前（含结束行）的行首不能改。"""
    rows: Set[int] = set()
    fstrings: List[int] = []
    try:
        for item in tokenize.generate_tokens(io.StringIO(code).readline):
            kind = tokenize.tok_name[item.type]
            if kind == "FSTRING_START":
                fstrings.append(item.start[0])
            elif kind == "FSTRING_END":
                rows.update(range(fstrings.pop() + 1, item.end[0] + 1))
            elif kind == "STRING":
                rows.update(range(item.start[0] + 1, item.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        return rows  # 编译负责报告错误
    return rows


def indent_code(code: str, prefix: str) -> str:
    keep = _literal_continuations(code)
    return "\n".join(prefix + line if line.strip() and i not in keep else line
                     for i, line in enumerate(code.split("\n"), 1))


def is_generator(code: CodeType, *path: str) -> bool:
    """检查生成的函数本身，而不是它内部定义的其他作用域。"""
    for name in path:
        code = next(child for child in code.co_consts
                    if isinstance(child, CodeType) and child.co_name == name)
    return bool(code.co_flags & CO_GENERATOR)

def _prepare(code: str) -> str:
    """统一**行首**缩进里的 tab，避免和生成的缩进混用导致 TabError。

    只改每行行首的空白 —— **行内内容一个字都不动**（字符串字面量里的真实 TAB
    必须原样保留）。只有空白、或者**只有注释**的代码整段变成 ``pass``
    （否则编译会报一个毫无意义的「expected an indented block」，节点会被判语法错、
    运行时必然失败 —— 而「空节点算成功」是既定约定）。
    """
    body = code if (code or "").strip() else "pass"
    if _comment_only(code):
        body = "pass"
    if "\t" not in body:
        return body
    out: List[str] = []
    keep = _literal_continuations(body)
    for i, line in enumerate(body.split("\n"), 1):
        if i in keep:
            out.append(line)
            continue
        stripped = line.lstrip(" \t")
        indent = line[: len(line) - len(stripped)]
        out.append(indent.expandtabs(4) + stripped)
    return "\n".join(out)


def _comment_only(code: str) -> bool:
    """整段只有注释（和空行）。

    判据是「每个非空行都以 ``#`` 开头」—— 这样不可能有跨行字符串把 ``#`` 藏在里面，
    所以不会误伤 ``x = 1  # 注释`` 或者三引号里的 ``#``。
    """
    text = code or ""
    if not text.strip():
        return True
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return False
    return True


#: 语法预检包装的层数（``def _outer():`` + 可选的绑定行 + ``def _f():``），
#: 用来把行号换算回节点原始行号。实际值在 ``check_node_syntax`` 里按有没有绑定行算。
_CHECK_BASE_OFFSET = 2

#: ``ast.parse`` 失败时的兜底：扫 ``nonlocal a, b`` 声明（去掉了行尾注释）
_NONLOCAL_RE = re.compile(r"^[ \t]*nonlocal[ \t]+(.+)$", re.MULTILINE)


def _nonlocal_names(code: str) -> List[str]:
    """节点代码里 ``nonlocal`` 声明的名字。

    用 ``ast`` 收集 ``ast.Nonlocal`` —— 正则会把行尾注释（``nonlocal x  # 注释``）
    一起当成名字，导致绑定行生成不出来、合法节点被误判成语法错误。
    """
    names: List[str] = []
    tree = None
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        tree = None

    if tree is not None:
        for item in ast.walk(tree):
            if isinstance(item, ast.Nonlocal):
                for name in item.names:
                    if name not in names:
                        names.append(name)
        return names

    # 兜底：代码本身有语法错误时 ast 解析不了，退回正则（去掉行尾注释）
    for match in _NONLOCAL_RE.finditer(code or ""):
        for part in match.group(1).split(","):
            name = part.split("#")[0].strip()
            if name.isidentifier() and name not in names:
                names.append(name)
    return names


#: 节点里出现这些就是「静默失败」：函数体一行都不会执行，却记成成功。
def _forbidden_in_node(code: str) -> Optional[str]:
    """节点里顶层 ``yield`` / ``await`` → 中文错误消息。

    **只看节点自己这一层**：节点里再定义一个生成器 / 协程函数是合法的
    （``def gen(): yield 1`` + ``for x in gen()``、``async def fetch(): ...`` +
    ``asyncio.run(fetch())`` 完全正常），不能连坐。真正会「静默成功但一行没跑」的
    只有**节点函数本身**变成生成器 / 协程的情况 —— 也就是节点体**顶层**出现
    ``yield`` / ``await``。

    ``def`` / ``async def`` / ``lambda`` / ``class`` 都算**嵌套作用域**，一律不展开
    （它自己的 yield / await 归它自己）。
    """
    try:
        tree = ast.parse(code or "")
    except (SyntaxError, ValueError):
        return None  # 语法错误由后面的 compile 统一报
    stack = list(tree.body)
    while stack:
        item = stack.pop()
        if isinstance(item, (ast.Yield, ast.YieldFrom)):
            return "节点里不能用 yield / yield from（节点是普通函数，不是生成器）"
        if isinstance(item, ast.Await):
            return "节点里不能用 await（节点是普通函数，不是协程）"
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue  # 嵌套作用域不展开：它自己的 yield / await 归它自己
        stack.extend(ast.iter_child_nodes(item))
    return None


def check_node_syntax(code: str, label: str) -> Optional[str]:
    """单独检查一个节点的语法。返回 ``None`` 表示没问题，否则是中文错误消息。

    **必须单独查** —— 节点是任务函数里的嵌套函数，一个节点有语法错误会让整个任务函数
    编译失败。单独查出来之后，执行器把那个节点的函数体换成一个 ``raise``，
    这样只有它自己失败，别的节点照常跑（决策：语法错误不能崩链）。

    预检包装成 ``def _outer(): [<绑定行>] def _f(): <节点代码>``：

    - **必须套外层函数**，否则 ``nonlocal`` 会因为「没有外层函数作用域」被误判；
    - **必须把 ``nonlocal`` 声明的名字在外层绑一下**，否则会报
      ``no binding for nonlocal 'x' found``。真正绑没绑由任务函数决定
      （任务 preamble 里没这个变量的话，任务编译会失败并报清楚）。

    预检只管语法，不管作用域对不对。
    """
    body = _prepare(code)
    problem = _forbidden_in_node(body)
    if problem:
        return problem
    names = _nonlocal_names(body)
    bind = ("    %s\n" % " = ".join(names + ["None"])) if names else ""
    offset = _CHECK_BASE_OFFSET + (1 if names else 0)
    src = "def _outer():\n" + bind + "    def _f():\n" + indent_code(body, "        ")
    try:
        compiled = compile(src, "<节点 %s>" % label, "exec")
        if is_generator(compiled, "_outer", "_f"):
            return "节点里不能用 yield / yield from（节点是普通函数，不是生成器）"
    except SyntaxError as exc:
        lineno = (exc.lineno - offset) if exc.lineno else 0
        suffix = ("（第 %d 行）" % lineno) if lineno > 0 else ""
        return "语法错误：%s%s" % (exc.msg, suffix)
    except ValueError as exc:
        return "代码无法编译：%s" % exc
    return None


# --------------------------------------------------------------------------- 编译

def compile_chain_preamble(code: str, filename: str) -> Optional[CodeType]:
    """编译链级 preamble（脚本位置）。空代码返回 ``None``。

    它是**模块级**代码，用 ``exec(code_obj, ns)`` 执行 —— 赋值直接落进链命名空间。
    """
    if not (code or "").strip():
        return None
    return compile(_prepare(code), filename, "exec")


def compile_task(
    task: Task,
    filename: str,
    avoid: Optional[Set[str]] = None,
) -> Tuple[CodeType, Dict[str, str], Dict[str, str]]:
    """把一个任务编译成一个函数（节点是它里面的嵌套函数）。

    返回 ``(code_obj, 函数名, 语法错误表)``：

    - ``code_obj``：``exec(code_obj, ns)`` 后得到 ``ns[TASK_FN_NAME]``；
    - ``函数名``：``{节点id: 函数名}``；
    - ``语法错误表``：``{节点id: 中文错误消息}`` —— 这些节点的函数体被换成了 ``raise``。

    ``avoid``：节点函数名要额外避开的标识符（调用方传链 preamble / 任务 preamble
    里出现过的名字）。不传就是老行为，不破坏现有调用方。
    """
    used: Set[str] = set()
    names: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    parts: List[str] = ["def %s(%s, %s):\n" % (TASK_FN_NAME, REG_BY_ID, REG_BY_NAME)]

    preamble = _prepare(task.preamble)
    if preamble.strip():
        parts.append(indent_code(preamble, "    ") + "\n")

    for index, node in enumerate(task.nodes):
        fname = node_function_name(node, index, used, avoid)
        names[node.id] = fname
        problem = check_node_syntax(node.code, node.label)
        if problem is None:
            body = _prepare(node.code)
        else:
            errors[node.id] = problem
            body = "raise RuntimeError(%r)" % problem
        parts.append("    def %s():\n" % fname)
        parts.append(indent_code(body, "        ") + "\n")

    by_id = ", ".join("%r: %s" % (nid, fn) for nid, fn in names.items())

    # 重名节点：**只保留第一个**。后写的覆盖前写的会让 ``ctx.nodes["同名"]`` 指向
    # 最后一个节点，静默调错。执行器另外记一条 warn。
    seen_names: Set[str] = set()
    by_name_items: List[str] = []
    for node in task.nodes:
        key = node.name or names[node.id]
        if key in seen_names:
            continue
        seen_names.add(key)
        by_name_items.append("%r: %s" % (key, names[node.id]))
    by_name = ", ".join(by_name_items)

    parts.append("    %s.update({%s})\n" % (REG_BY_ID, by_id))
    parts.append("    %s.update({%s})\n" % (REG_BY_NAME, by_name))

    compiled = compile("".join(parts), filename, "exec")
    if is_generator(compiled, TASK_FN_NAME):
        raise SyntaxError("任务 preamble 本身不能用 yield / yield from")
    return compiled, names, errors


# --------------------------------------------------------------------------- 变量

class VarHelper:
    """两级变量规范的便利封装。

    **这只是规范，不是机制**（doc/14 v0.3）：底层就是链命名空间里的一个普通 dict
    ``ns["__vars__"]``，节点想直接摆弄它也可以。

    结构::

        {"<任务UUID>": {"二级变量": 值, ...}, "": {"不属于任何任务的变量": 值}}

    - **一级变量 = 任务 UUID 这个键本身，节点不能给它赋值** —— 没有 ``set_scope()`` 这种东西。
    - 只能在一级变量**下面**创建 / 清除 / 修改二级变量。
    - ``task=None`` → 写默认作用域（``""``，不属于任何任务）；
      ``task=<任务id 或任务对象>`` → 写那个任务的二级变量。
    """

    def __init__(
        self,
        root: Dict[str, Any],
        task_id: str = "",
        node_id: str = "",
        resolve_task: Optional[Any] = None,
        enabled: bool = True,
        on_disabled: Optional[Any] = None,
    ):
        self._root = root
        self._task_id = task_id
        self._node_id = node_id
        self._resolve = resolve_task
        #: 关掉之后所有方法变 no-op（运行已结束，被放弃的节点线程不该再写东西）
        self.enabled = enabled
        self._on_disabled = on_disabled

    # ------------------------------------------------------------------ 内部

    def _off(self, what: str) -> None:
        """已关掉：通知一下（调用方负责只提示一次），不报错。"""
        if self._on_disabled is not None:
            try:
                self._on_disabled("var.%s" % what)
            except Exception:  # noqa: BLE001 —— 提示失败不能把节点搞崩
                pass

    def rebind(self, task_id: str, node_id: str) -> None:
        """切到下一个节点时更新「当前任务 / 当前节点」。"""
        self._task_id = task_id
        self._node_id = node_id

    @property
    def raw(self) -> Dict[str, Any]:
        """底层 dict。节点可以直接操作（规范不是强制的）。"""
        return self._root

    def _scope(self, task: Any) -> str:
        if task is None:
            return DEFAULT_SCOPE
        if hasattr(task, "id"):
            return str(task.id)
        key = str(task)
        if self._resolve is not None:
            resolved = self._resolve(key)
            if resolved:
                return resolved
        return key

    def _bucket(self, scope: str) -> Dict[str, Any]:
        bucket = self._root.get(scope)
        if not isinstance(bucket, dict):
            bucket = {}
            self._root[scope] = bucket
        return bucket

    # ------------------------------------------------------------------ 二级变量

    def set(self, key: str, value: Any, task: Any = None) -> None:
        """写一个二级变量。"""
        if not self.enabled:
            self._off("set")
            return
        self._bucket(self._scope(task))[str(key)] = value

    def get(self, key: str, default: Any = None, task: Any = None) -> Any:
        if not self.enabled:
            self._off("get")
            return default
        return self._bucket(self._scope(task)).get(str(key), default)

    def has(self, key: str, task: Any = None) -> bool:
        if not self.enabled:
            self._off("has")
            return False
        return str(key) in self._bucket(self._scope(task))

    def clear(self, key: Optional[str] = None, task: Any = None) -> None:
        """清除二级变量。``key=None`` 清空该作用域下的所有二级变量。

        **不会删掉一级变量本身**（那个任务 UUID 键还在，只是空了）。
        """
        if not self.enabled:
            self._off("clear")
            return
        bucket = self._bucket(self._scope(task))
        if key is None:
            bucket.clear()
        else:
            bucket.pop(str(key), None)

    def list(self, task: Any = None) -> Dict[str, Any]:
        """该作用域下所有二级变量（浅拷贝）。"""
        if not self.enabled:
            self._off("list")
            return {}
        return dict(self._bucket(self._scope(task)))

    def scopes(self) -> List[str]:
        """当前存在的一级变量（任务 UUID / ``""``）。"""
        if not self.enabled:
            self._off("scopes")
            return []
        return list(self._root)

    # ------------------------------------------------------------------ 完成标记

    def _done_key(self, node_id: Optional[str]) -> str:
        return DONE_PREFIX + (node_id or self._node_id or "")

    def done(self, node_id: Optional[str] = None) -> None:
        """标记节点已完成。写**当前任务**的作用域（天然按任务隔离）。"""
        if not self.enabled:
            self._off("done")
            return
        self.set(self._done_key(node_id), True, task=self._task_id)

    def is_done(self, node_id: Optional[str] = None) -> bool:
        """节点是否已完成。默认查当前节点。"""
        if not self.enabled:
            self._off("is_done")
            return False
        return bool(self.get(self._done_key(node_id), False, task=self._task_id))

    def undone(self, node_id: Optional[str] = None) -> None:
        """撤销完成标记。"""
        if not self.enabled:
            self._off("undone")
            return
        self.clear(self._done_key(node_id), task=self._task_id)
