"""共享命名空间：节点怎么变成函数、locals 怎么提升、变量规范。

## 节点执行模型

链运行 = 一个共享 dict（就是「脚本的位置」）。每个节点的代码被包成一个函数：

```python
def __aris_node__(ctx, __aris_ctx__):
    try:
        <节点代码，缩进 8 空格>
    finally:
        __aris_ctx__._promote(locals())
```

用共享 dict 作为这个函数的 ``__globals__``（``exec(code, ns)``）。这样同时满足三件事：

| 要求 | 怎么满足 |
| --- | --- |
| 「把节点当成函数」 | 真的是函数：有局部作用域、能 ``return``、能 ``def`` 套 ``def`` |
| 「第一个节点 import 的库后面都能用」 | ``finally`` 里把 ``locals()`` **自动提升**回共享 dict |
| 「想要穿透函数就用 Python 的穿透方式」 | ``global x`` 直接写进共享 dict（``__globals__`` 就是它），立即生效 |

**失败时也会提升** —— ``finally`` 天然如此。这是「节点不隔离」的代价，符合设计意图。

**已知坑（写节点的人要知道）**：
  - 节点里 ``import x`` / ``x = 1`` 都是局部的，节点结束后被提升进共享 dict，
    后面节点能用；但**同一次节点执行内**它们仍是局部变量。
  - 提升会**覆盖**前面节点留下的同名变量，包括注入的 ``log`` / ``var`` / ``chain`` 等。
    覆盖注入名会记一条 warn。**别用 ``global`` 去覆盖它们。**
  - ``_`` 开头的名字不会被提升（留给节点放临时变量）。
  - 代码里的 tab 会先 ``expandtabs(4)``，否则和 8 空格缩进混用会 ``TabError``。
"""

from __future__ import annotations

import textwrap
from types import CodeType
from typing import Any, Callable, Dict, List, Optional

#: 节点函数在共享命名空间里的名字。执行完会被 pop 掉，避免污染。
NODE_FN_NAME = "__aris_node__"

#: 注入到共享命名空间的名字。节点覆盖它们会记一条 warn。
PROTECTED_NAMES = frozenset({
    "ctx", "log", "var", "chain", "proc", "save_image",
    "fail", "abort", "done", "is_done", "undone",
    "check_stop", "stop_requested", "sleep", "report",
})

#: 完成标记的键前缀。规范写法：`var.set("done:<节点id>", True)`。
DONE_PREFIX = "done:"

#: 默认作用域：不属于任何任务的变量。
DEFAULT_SCOPE = ""


def compile_node(code: str, filename: str) -> CodeType:
    """把节点代码编译成一个函数定义（不执行）。

    返回的 code object 用 ``exec(code_obj, ns)`` 执行后，会在 ``ns`` 里得到
    ``__aris_node__(ctx, __aris_ctx__)`` 这个函数。

    语法错误直接抛 ``SyntaxError``，由调用方翻译成「节点普通失败」。
    """
    body = code or "pass"
    if "\t" in body:
        body = body.expandtabs(4)
    indented = textwrap.indent(body, "        ")
    src = (
        "def %s(ctx, __aris_ctx__):\n"
        "    try:\n"
        "%s\n"
        "    finally:\n"
        "        __aris_ctx__._promote(locals())\n"
    ) % (NODE_FN_NAME, indented)
    return compile(src, filename, "exec")


def promote(
    ns: Dict[str, Any],
    local_ns: Dict[str, Any],
    warn: Optional[Callable[[str], None]] = None,
) -> List[str]:
    """把节点函数的局部变量提升进共享命名空间。

    跳过 ``_`` 开头的名字和 ``ctx``。覆盖注入名（``PROTECTED_NAMES``）时记一条 warn
    但仍然覆盖 —— 节点不隔离是设计意图，这里只负责让人看得见。

    返回被覆盖的注入名列表。
    """
    clobbered: List[str] = []
    for key, value in local_ns.items():
        if key.startswith("_") or key == "ctx":
            continue
        if key in PROTECTED_NAMES and key in ns:
            clobbered.append(key)
            if warn is not None:
                warn("节点覆盖了注入名 %r —— 后续节点会拿到被改过的版本" % key)
        ns[key] = value
    return clobbered


# --------------------------------------------------------------------------- 变量

class VarHelper:
    """两级变量规范的便利封装。

    **这只是规范，不是机制**（doc/14 v0.3）：底层就是共享命名空间里的一个普通 dict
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
        resolve_task: Optional[Callable[[str], Optional[str]]] = None,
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
