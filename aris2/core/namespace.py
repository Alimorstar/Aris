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

import keyword
import re
import textwrap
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

#: 完成标记的键前缀。规范写法：`var.set("done:<节点id>", True)`。
DONE_PREFIX = "done:"

#: 默认作用域：不属于任何任务的变量。
DEFAULT_SCOPE = ""


# --------------------------------------------------------------------------- 名字

def node_function_name(node: Node, index: int, used: Set[str]) -> str:
    """给节点函数起个合法、不撞名的名字。"""
    candidate = (node.name or "").strip()
    if (
        candidate
        and candidate.isidentifier()
        and not keyword.iskeyword(candidate)
        and not candidate.startswith("__")
        and candidate not in RESERVED_NAMES
        and candidate not in used
    ):
        used.add(candidate)
        return candidate

    base = "node_%d" % index
    name = base
    n = 1
    while name in used or name in RESERVED_NAMES:
        name = "%s_%d" % (base, n)
        n += 1
    used.add(name)
    return name


# --------------------------------------------------------------------------- 语法检查

def _prepare(code: str) -> str:
    """统一 tab，避免和生成的缩进混用导致 TabError。"""
    body = code or "pass"
    if "\t" in body:
        body = body.expandtabs(4)
    return body


#: 语法预检包装的层数（``def _outer():`` + 可选的绑定行 + ``def _f():``），
#: 用来把行号换算回节点原始行号。实际值在 ``check_node_syntax`` 里按有没有绑定行算。
_CHECK_BASE_OFFSET = 2

#: 扫节点代码里的 ``nonlocal a, b`` 声明
_NONLOCAL_RE = re.compile(r"^[ \t]*nonlocal[ \t]+(.+)$", re.MULTILINE)


def _nonlocal_names(code: str) -> List[str]:
    """节点代码里 ``nonlocal`` 声明的名字。"""
    names: List[str] = []
    for match in _NONLOCAL_RE.finditer(code or ""):
        for part in match.group(1).split(","):
            name = part.strip()
            if name.isidentifier() and name not in names:
                names.append(name)
    return names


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
    names = _nonlocal_names(body)
    bind = ("    %s\n" % " = ".join(names + ["None"])) if names else ""
    offset = _CHECK_BASE_OFFSET + (1 if names else 0)
    src = "def _outer():\n" + bind + "    def _f():\n" + textwrap.indent(body, "        ")
    try:
        compile(src, "<节点 %s>" % label, "exec")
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
) -> Tuple[CodeType, Dict[str, str], Dict[str, str]]:
    """把一个任务编译成一个函数（节点是它里面的嵌套函数）。

    返回 ``(code_obj, 函数名, 语法错误表)``：

    - ``code_obj``：``exec(code_obj, ns)`` 后得到 ``ns[TASK_FN_NAME]``；
    - ``函数名``：``{节点id: 函数名}``；
    - ``语法错误表``：``{节点id: 中文错误消息}`` —— 这些节点的函数体被换成了 ``raise``。
    """
    used: Set[str] = set()
    names: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    parts: List[str] = ["def %s(%s, %s):\n" % (TASK_FN_NAME, REG_BY_ID, REG_BY_NAME)]

    preamble = _prepare(task.preamble)
    if preamble.strip():
        parts.append(textwrap.indent(preamble, "    ") + "\n")

    for index, node in enumerate(task.nodes):
        fname = node_function_name(node, index, used)
        names[node.id] = fname
        problem = check_node_syntax(node.code, node.label)
        if problem is None:
            body = _prepare(node.code)
        else:
            errors[node.id] = problem
            body = "raise RuntimeError(%r)" % problem
        parts.append("    def %s():\n" % fname)
        parts.append(textwrap.indent(body, "        ") + "\n")

    by_id = ", ".join("%r: %s" % (nid, fn) for nid, fn in names.items())
    by_name = ", ".join(
        "%r: %s" % (node.name or names[node.id], names[node.id])
        for node in task.nodes
    )
    parts.append("    %s.update({%s})\n" % (REG_BY_ID, by_id))
    parts.append("    %s.update({%s})\n" % (REG_BY_NAME, by_name))

    return compile("".join(parts), filename, "exec"), names, errors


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
    ):
        self._root = root
        self._task_id = task_id
        self._node_id = node_id
        self._resolve = resolve_task

    # ------------------------------------------------------------------ 内部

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
        self._bucket(self._scope(task))[str(key)] = value

    def get(self, key: str, default: Any = None, task: Any = None) -> Any:
        return self._bucket(self._scope(task)).get(str(key), default)

    def has(self, key: str, task: Any = None) -> bool:
        return str(key) in self._bucket(self._scope(task))

    def clear(self, key: Optional[str] = None, task: Any = None) -> None:
        """清除二级变量。``key=None`` 清空该作用域下的所有二级变量。

        **不会删掉一级变量本身**（那个任务 UUID 键还在，只是空了）。
        """
        bucket = self._bucket(self._scope(task))
        if key is None:
            bucket.clear()
        else:
            bucket.pop(str(key), None)

    def list(self, task: Any = None) -> Dict[str, Any]:
        """该作用域下所有二级变量（浅拷贝）。"""
        return dict(self._bucket(self._scope(task)))

    def scopes(self) -> List[str]:
        """当前存在的一级变量（任务 UUID / ``""``）。"""
        return list(self._root)

    # ------------------------------------------------------------------ 完成标记

    def _done_key(self, node_id: Optional[str]) -> str:
        return DONE_PREFIX + (node_id or self._node_id or "")

    def done(self, node_id: Optional[str] = None) -> None:
        """标记节点已完成。写**当前任务**的作用域（天然按任务隔离）。"""
        self.set(self._done_key(node_id), True, task=self._task_id)

    def is_done(self, node_id: Optional[str] = None) -> bool:
        """节点是否已完成。默认查当前节点。"""
        return bool(self.get(self._done_key(node_id), False, task=self._task_id))

    def undone(self, node_id: Optional[str] = None) -> None:
        """撤销完成标记。"""
        self.clear(self._done_key(node_id), task=self._task_id)
