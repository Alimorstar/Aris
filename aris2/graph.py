"""任务内的图计算：可达性、祖先、顺序回落、控制台允许范围。

存在的理由是 doc/14 v0.4 决策 24：**从控制台暴露的节点开始运行时，严禁回退到该节点更上级的节点**。
执行器要判断「这次跳转允不允许」，靠的就是这里的 :func:`upstream` / :func:`is_upstream`
（**不是** :func:`console_scope` 的集合判定 —— 见那个函数的说明）。

图的边 = 节点的 `next`（成功跳哪）+ `on_error`（失败跳哪）。两个都为空时，
按列表顺序走下一个 enabled 节点 —— 那是「顺序」不是「边」，所以不在图里。

## 「更上级」怎么定义

纯「后代集合」不够用：只要下级节点有一条边指回上级，上级就会落进后代集合，
「严禁回退到更上级」就失效了。而纯「祖先集合」又太狠 —— 会把「下面的节点相对回退」
（用户明确要允许的子树内回退）也一起禁掉。

所以定义是：

    节点 y 是 X 的「更上级」 ⟺ y 能走到 X  **且**  y 的声明顺序在 X 之前

- 无环图里，它就等于「X 的严格祖先」；
- 有环图里，靠声明顺序区分「真的在我上面」和「在我下面、只是绕了一圈能回到我」；
- 已知局限：人工把祖先声明在 X **之后**，它会被当成「下面的节点」而放行。
  正常用 UUID + 按顺序写节点不会遇到；真遇到了，把那个节点挪到 X 前面即可。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set, Tuple

from .models import Node, Task


def node_index(task: Task) -> Dict[str, Node]:
    """任务内 id → 节点。"""
    return {n.id: n for n in task.nodes}


def successors(task: Task, node_id: str) -> List[str]:
    """一个节点的显式后继（`next` 在前，`on_error` 在后，去重）。

    不包含「列表里下一个节点」—— 那是顺序回落，由 `sequential_next()` 管。
    """
    index = node_index(task)
    node = index.get(node_id)
    if node is None:
        return []
    out: List[str] = []
    for target in (node.next, node.on_error):
        if target and target in index and target not in out:
            out.append(target)
    return out


def _forward_edges(task: Task) -> Dict[str, List[str]]:
    return {n.id: successors(task, n.id) for n in task.nodes}


def _reverse_edges(task: Task) -> Dict[str, List[str]]:
    rev: Dict[str, List[str]] = {n.id: [] for n in task.nodes}
    for src, targets in _forward_edges(task).items():
        for dst in targets:
            rev.setdefault(dst, []).append(src)
    return rev


def descendants(task: Task, node_id: str) -> Set[str]:
    """从 `node_id` 出发**显式跳转**能到达的节点集合，**包含自身**。

    这就是控制台运行时的「允许集合」：只能在这个集合内部相对回退，
    跳出集合（即回到上级）一律拒绝。
    """
    if node_id not in node_index(task):
        return set()
    edges = _forward_edges(task)
    seen: Set[str] = {node_id}
    stack: List[str] = [node_id]
    while stack:
        cur = stack.pop()
        for nxt in edges.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def ancestors(task: Task, node_id: str) -> Set[str]:
    """能通过显式跳转**到达** `node_id` 的节点集合，**不包含自身**（除非它在自己环里）。

    只用来在报错信息里说明「你跳回的是谁的上级」；判定用 `descendants()`。
    """
    if node_id not in node_index(task):
        return set()
    rev = _reverse_edges(task)
    seen: Set[str] = set()
    stack: List[str] = [node_id]
    while stack:
        cur = stack.pop()
        for prev in rev.get(cur, ()):
            if prev not in seen:
                seen.add(prev)
                stack.append(prev)
    seen.discard(node_id)
    return seen


def ordered_ids(task: Task) -> List[str]:
    """任务内 enabled 节点的 id，按声明顺序。"""
    return [n.id for n in task.nodes if n.enabled]


def first_enabled(task: Task) -> Optional[Node]:
    """任务的默认起始节点 = 第一个 enabled 节点。"""
    for n in task.nodes:
        if n.enabled:
            return n
    return None


def sequential_next(task: Task, node_id: str, skip: Iterable[str] = ()) -> Optional[str]:
    """顺序回落：列表里排在 `node_id` 之后、下一个 enabled 且不在 `skip` 里的节点 id。

    失败时「按顺序尝试下一个节点」走的就是这里。`skip` 用来跳过本轮已经试过的节点，
    避免顺序回落绕回去形成死循环。
    """
    blocked = set(skip)
    seen_current = False
    for n in task.nodes:
        if n.id == node_id:
            seen_current = True
            continue
        if not seen_current:
            continue
        if n.enabled and n.id not in blocked:
            return n.id
    return None


def unknown_refs(task: Task) -> List[Tuple[str, str]]:
    """返回 `(节点id, 字段名)` 列表：指向任务内不存在节点的跳转。

    `Task.validate()` 会把这种情况当错误拦下来；执行器里再查一次是为了兜住
    「人工改文件改坏了」的情况 —— 那时不能崩，要当普通失败继续回落。
    """
    index = node_index(task)
    bad: List[Tuple[str, str]] = []
    for n in task.nodes:
        for field_name in ("next", "on_error"):
            target = getattr(n, field_name)
            if target and target not in index:
                bad.append((n.id, field_name))
    return bad


# --------------------------------------------------------------------------- 控制台允许范围

def order_index(task: Task) -> Dict[str, int]:
    """节点 id → 声明顺序下标。"""
    return {n.id: i for i, n in enumerate(task.nodes)}


def upstream(task: Task, node_id: str) -> Set[str]:
    """`node_id` 的「更上级」集合：能走到它、且声明顺序在它之前的节点。

    见模块文档里「更上级怎么定义」。执行器拒绝跳转、生成报错信息都用它。
    """
    order = order_index(task)
    start = order.get(node_id)
    if start is None:
        return set()
    return {a for a in ancestors(task, node_id) if order.get(a, len(order)) < start}


def console_scope(task: Task, node_id: str) -> Set[str]:
    """从控制台暴露的 `node_id` 开始运行时，它的**子图**：自身 + 显式跳转可达的后代，
    再减去它的「更上级」（见 :func:`upstream`）。

    **这不是执行器的判据** —— 顺序回落（:func:`sequential_next`）能把执行流带到
    这个集合之外的节点（比如声明在后面的孤立节点），从那里失败后 ``on_error``
    到一个也不是上级的节点必须放行。执行器判定用的是
    :func:`is_upstream`（只禁「退到真上级」）。

    这个函数留着做**展示 / 诊断**（「从控制台跑这个节点会涉及哪一片」）。
    """
    allowed = descendants(task, node_id)
    allowed -= upstream(task, node_id)
    return allowed


def is_upstream(task: Task, node_id: str, target: str) -> bool:
    """`target` 是不是 `node_id` 的更上级。

    **执行器的判据**：控制台运行 + 失败后回退（`on_error`）时，只有这一条会拒。
    """
    return target in upstream(task, node_id)
