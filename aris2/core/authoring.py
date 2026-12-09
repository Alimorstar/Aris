"""链的「写」能力（前半）：补 id + 深度校验。

前端要能存链，后端就必须有写命令。写命令的三个难点里有两个在这里：

1. **id 谁生成** —— 前端不该自己拼 UUID（漏填、撞车、格式不对都会出事），
   空 id 一律由后端补（:func:`fill_ids`）。
2. **校验只保留一份在后端** —— 前端自己再实现一套必然和后端漂移。
   :func:`inspect_chain` 就是后端那一套，``validate_chain`` 命令直接把它吐出去。

**语法错误不拦存盘**：执行器对「节点有语法错误」是容错的（把那个节点的函数体换成
``raise``，别的节点照跑），所以存草稿不该被拦。但**结构错误**（跳转指向不存在的节点、
id 重复、schedule 不合法）必须拦 —— 存进去就是坏链，加载时整条链会被跳过。

:func:`inspect_chain` 比 ``Chain.validate()`` 多查这些：

- 链 / 任务 preamble 的语法；
- 每个节点的语法（``check_node_syntax``：语法错、``yield`` / ``await`` / ``async def``）；
- ``nonlocal x`` 在任务 preamble 里没有绑定 —— 单查节点语法查不出来，
  但整个任务函数会编译失败、这个任务一个节点都跑不了；
- 一堆「能跑但会坑人」的警告（空节点、重名节点、跳到禁用节点、manual 却排了 next_run……）。

写命令本身在 :mod:`aris2.core.write_api`。
"""

from __future__ import annotations

import ast
import copy
import keyword
import textwrap
import time
from typing import Any, Dict, List, Optional

from ..errors import SchemaError, ValidationError
from ..models import MODE_MANUAL, MODE_ONCE, Chain, Task, iso_to_ts, new_id
from .namespace import (
    BUILTIN_NAMES,
    RESERVED_NAMES,
    _prepare,
    check_node_syntax,
    collect_identifiers,
    compile_chain_preamble,
    compile_task,
    node_function_name,
)


# --------------------------------------------------------------------------- 补 id

def _blank(value: Any) -> bool:
    """``None`` / 空串 / 纯空白都算「没给 id」。"""
    return value is None or (isinstance(value, str) and not value.strip())


def fill_ids(data: Any) -> Any:
    """深拷贝一份，把链 / 任务 / 节点里空着的 id 补成新 UUID。

    **已有 id 一个都不动** —— 跳转（``next`` / ``on_error``）存的就是节点 id，
    乱换 id 等于断链。返回新对象，调用方传进来的那份不会被改。

    不是 dict / tasks 不是数组之类的情况原样返回，交给 ``Chain.from_dict`` 去报
    「结构不对」—— 这里不抢错误消息。
    """
    out = copy.deepcopy(data)
    if not isinstance(out, dict):
        return out
    if _blank(out.get("id")):
        out["id"] = new_id()
    tasks = out.get("tasks")
    if not isinstance(tasks, list):
        return out
    for task in tasks:
        if not isinstance(task, dict):
            continue
        if _blank(task.get("id")):
            task["id"] = new_id()
        nodes = task.get("nodes")
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if isinstance(node, dict) and _blank(node.get("id")):
                node["id"] = new_id()
    return out


# --------------------------------------------------------------------------- 单段代码

def check_code(code: str, kind: str = "node", label: str = "") -> Optional[str]:
    """单独查一段代码的语法。没问题返回 ``None``，否则是中文错误消息。

    ``kind``：

    - ``node``  节点代码（会额外拦 ``yield`` / ``await`` / ``async def``）；
    - ``chain`` 链 preamble（脚本位置，模块级）；
    - ``task``  任务 preamble（任务函数体开头）。

    给编辑器做「边打字边查」用 —— 整条链的检查走 :func:`inspect_chain`。
    """
    if kind == "node":
        return check_node_syntax(code, label or "节点")
    if kind == "chain":
        try:
            compile_chain_preamble(code, "<链 preamble %s>" % (label or ""))
        except SyntaxError as exc:
            return _syntax_text(exc, "链 preamble")
        except ValueError as exc:
            return "代码无法编译：%s" % exc
        return None
    if kind == "task":
        body = _prepare(code) if (code or "").strip() else "pass"
        src = "def _aris_task_probe():\n" + textwrap.indent(body, "    ")
        try:
            compile(src, "<任务 preamble %s>" % (label or ""), "exec")
        except SyntaxError as exc:
            return _syntax_text(exc, "任务 preamble", offset=1)
        except ValueError as exc:
            return "代码无法编译：%s" % exc
        return None
    raise ValueError("kind 只能是 node / chain / task，实际是 %r" % (kind,))


def _syntax_text(exc: SyntaxError, what: str, offset: int = 0) -> str:
    lineno = (exc.lineno or 0) - offset
    suffix = ("（第 %d 行）" % lineno) if lineno > 0 else ""
    return "%s 语法错误：%s%s" % (what, exc.msg, suffix)


# --------------------------------------------------------------------------- 整链检查

def inspect_chain(data: Any) -> Dict[str, Any]:
    """深度检查一份链 JSON。**不写任何东西，也绝不抛异常**。

    **空 id 会在内存里先补上**（和 ``create_chain`` / ``update_chain`` 同一个口径）——
    前端拿着「还没分配 id 的草稿」来校验是正常操作，不该因为缺 id 就被判不合法。
    补出来的 id 不会返回，也不会写盘。

    返回::

        {"ok": bool, "errors": [{"where", "message"}], "warnings": [{"where", "message"}]}

    - ``errors`` 里有东西 = 这份链**不该存**（结构错）或**存了会出事**（任务编译不过）。
    - ``warnings`` 是「能跑，但八成不是用户想要的」。

    「绝不抛异常」是硬契约（``validate_chain`` 命令靠它）：检查器自己出任何意外，
    都转成一条 error 返回，绝不让异常逃到 IPC 层被兜成 ``internal``。
    """
    try:
        return _inspect(data)
    except Exception as exc:  # noqa: BLE001 —— 契约：不抛
        return _report(False, [{"where": "检查器",
                               "message": "校验过程本身出错：%s: %s"
                                          % (type(exc).__name__, exc)}], [])


def _inspect(data: Any) -> Dict[str, Any]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    if not isinstance(data, dict):
        return _report(False, [{"where": "链", "message": "链应该是对象，实际是 %s"
                               % type(data).__name__}], warnings)

    try:
        chain = Chain.from_dict(fill_ids(data), "任务链")
    except (SchemaError, ValidationError) as exc:
        return _report(False, [{"where": "结构", "message": str(exc)}], warnings)
    except Exception as exc:  # noqa: BLE001 —— 兜底：检查器自己崩了要说清楚
        return _report(False, [{"where": "结构", "message": "读不懂这份链：%s: %s"
                               % (type(exc).__name__, exc)}], warnings)

    try:
        chain.validate()
    except ValidationError as exc:
        # 结构坏了就别往下查 —— 后面的检查都建立在结构合法上。
        return _report(False, [{"where": "结构", "message": str(exc)}], warnings)

    _chain_level(chain, errors, warnings)
    chain_names = collect_identifiers(chain.preamble)
    for task in chain.tasks:
        _task_level(chain, task, chain_names, errors, warnings)

    return _report(not errors, errors, warnings)


def _report(ok: bool, errors: List[Dict[str, str]],
            warnings: List[Dict[str, str]]) -> Dict[str, Any]:
    return {"ok": ok, "errors": errors, "warnings": warnings}


def _chain_level(chain: Chain, errors: List[Dict[str, str]],
                 warnings: List[Dict[str, str]]) -> None:
    if (chain.preamble or "").strip():
        try:
            compile_chain_preamble(chain.preamble, "<链 %s>" % chain.label)
        except SyntaxError as exc:
            errors.append({"where": "链 preamble",
                           "message": _syntax_text(exc, "链 preamble")})
        except ValueError as exc:
            errors.append({"where": "链 preamble", "message": "代码无法编译：%s" % exc})

    if not chain.tasks:
        warnings.append({"where": "链 %s" % chain.label,
                         "message": "一个任务都没有 —— 跑起来什么都不会发生"})

    # 调度器只看 next_run（不看 mode），所以 manual + next_run 是真的会到点就跑。
    if chain.schedule.mode == MODE_MANUAL and chain.next_run:
        warnings.append({
            "where": "链 %s" % chain.label,
            "message": "schedule.mode=manual 却排了 next_run=%s —— 调度器只认 next_run，"
                       "到点照样会跑；想彻底手动就把 next_run 清掉" % chain.next_run,
        })
    if not chain.enabled and chain.next_run:
        warnings.append({
            "where": "链 %s" % chain.label,
            "message": "链是禁用的但排了 next_run —— 禁用期间不会跑，重新启用后会立刻跑",
        })
    if chain.schedule.mode == MODE_ONCE and chain.schedule.at:
        try:
            at = iso_to_ts(chain.schedule.at)
        except ValidationError:
            at = None
        if at is not None and at <= time.time():
            warnings.append({
                "where": "链 %s" % chain.label,
                "message": "schedule.mode=once 的 at（%s）已经过去了 —— 不会再排 next_run，"
                           "这条链永远不会再自动跑；想让它跑就改 at，或改成 manual 手动触发"
                           % chain.schedule.at,
            })


def _task_level(chain: Chain, task: Task, chain_names: set,
                errors: List[Dict[str, str]], warnings: List[Dict[str, str]]) -> None:
    where = "任务 %s" % task.label
    if not task.nodes:
        warnings.append({"where": where, "message": "一个节点都没有 —— 这个任务会直接算成功"})

    if _preamble_has_own_return(task.preamble):
        errors.append({
            "where": where,
            "message": "任务 preamble 里有 return —— 任务函数会提前返回，"
                       "节点一个都不会注册，这个任务必然失败（要提前结束请用节点里的 fail/abort）",
        })

    avoid = set(chain_names) | collect_identifiers(task.preamble)
    try:
        _code, _names, node_errors = compile_task(task, "<任务 %s>" % task.label, avoid=avoid)
    except SyntaxError as exc:
        errors.append({"where": where, "message": _task_compile_error(task, exc)})
        return
    except Exception as exc:  # noqa: BLE001 —— 编译失败要报清楚，不能装没事
        errors.append({"where": where,
                       "message": "任务编译失败：%s: %s" % (type(exc).__name__, exc)})
        return

    for node_id, problem in node_errors.items():
        try:
            label = task.node(node_id).label
        except Exception:  # noqa: BLE001 —— 查不到就退回 id
            label = node_id
        errors.append({"where": "%s / 节点 %s" % (where, label), "message": problem})

    # 节点函数名：编译时真的会退回 node_N 的，提醒一下（节点代码里就没法用名字调用它）
    used: set = set()
    for index, node in enumerate(task.nodes):
        reason = _node_name_problem(node.name, used, avoid)
        fname = node_function_name(node, index, used, avoid)
        if node.name and fname != node.name:
            warnings.append({
                "where": "%s / 节点 %s" % (where, node.label),
                "message": "节点名 %r 不能直接当函数名（%s），运行时改用 %s —— "
                           "别的节点没法用名字调它，用 id"
                           % (node.name, reason or "和别的节点重名", fname),
            })

    _task_warnings(task, warnings)


def _preamble_has_own_return(code: str) -> bool:
    """任务 preamble 自己这一层有没有 ``return``（嵌套函数里的不算）。

    任务 preamble 是任务函数的函数体开头，``return`` 会让任务函数提前返回 ——
    节点一个都不会注册，执行器判整个任务失败，而语法检查完全通过。
    """
    if not (code or "").strip():
        return False
    try:
        tree = ast.parse(_prepare(code))
    except (SyntaxError, ValueError):
        return False  # 语法错由后面的 compile 统一报
    stack = list(tree.body)
    while stack:
        item = stack.pop()
        if isinstance(item, ast.Return):
            return True
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue  # 嵌套作用域归它自己
        stack.extend(ast.iter_child_nodes(item))
    return False


def _node_name_problem(name: str, used: set, avoid: set) -> Optional[str]:
    """节点名为什么不能直接当函数名（和 ``namespace.node_function_name`` 同一套判据）。"""
    if not name:
        return None
    if not name.isidentifier():
        return "不是合法的 Python 标识符"
    if keyword.iskeyword(name):
        return "是 Python 关键字"
    if name.startswith("__"):
        return "以 __ 开头"
    if name in RESERVED_NAMES:
        return "撞了注入到节点里的名字"
    if name in BUILTIN_NAMES:
        return "撞了 Python 内建名"
    if name in avoid:
        return "撞了链 preamble / 任务 preamble 里出现过的名字"
    if name in used:
        return "和同任务里前面的节点重名"
    return None


def _task_warnings(task: Task, warnings: List[Dict[str, str]]) -> None:
    seen: Dict[str, str] = {}
    for node in task.nodes:
        where = "任务 %s / 节点 %s" % (task.label, node.label)
        if not (node.code or "").strip():
            warnings.append({"where": where, "message": "节点代码是空的 —— 它会直接算成功"})
        if node.name:
            if node.name in seen:
                warnings.append({
                    "where": where,
                    "message": "节点重名（和 %s 撞了）—— ctx.nodes 里只保留第一个，用 id 区分更保险"
                               % seen[node.name],
                })
            else:
                seen[node.name] = node.id
        for field_name in ("next", "on_error"):
            target = getattr(node, field_name)
            if not target:
                continue
            try:
                hit = task.node(target)
            except Exception:  # noqa: BLE001 —— 结构校验已经保证存在，兜底而已
                continue
            if not hit.enabled:
                if field_name == "on_error":
                    warnings.append({
                        "where": where,
                        "message": "on_error 指向已禁用的节点 %s —— 补救不会执行，"
                                   "任务按失败算" % hit.label,
                    })
                else:
                    warnings.append({
                        "where": where,
                        "message": "next 指向已禁用的节点 %s —— 走到那里会被跳过" % hit.label,
                    })
        if node.expose and not task.enabled:
            warnings.append({
                "where": where,
                "message": "节点暴露给控制台，但它所在的任务是禁用的 —— 从控制台起跑会跳过整个任务",
            })


def _task_compile_error(task: Task, exc: SyntaxError) -> str:
    """任务函数整体编译失败时的中文说明。

    最常见的原因有两个：任务 preamble 有语法错；节点里 ``nonlocal x`` 而任务 preamble
    里没有 ``x``（``check_node_syntax`` 单查节点时会给它补一个假绑定，所以单查查不出来，
    到整任务编译才炸 —— 这个坑必须在这里拦下）。

    ``nonlocal`` 只能指向**任务 preamble**（外层函数）的变量：链 preamble 是脚本位置，
    节点要改它得用 ``global`` —— 说「链 preamble 或任务 preamble」会把人引向错的方向。
    """
    msg = str(getattr(exc, "msg", "") or exc)
    if "nonlocal" in msg:
        return ("编译失败：%s —— 节点里 nonlocal 的变量必须先在**任务 preamble** 里有定义"
                "（链 preamble 是脚本位置，节点要改它得用 global）" % msg)
    lines = (task.preamble or "").split("\n")
    lineno = (exc.lineno or 0) - 1  # 生成代码第 1 行是 def 那一行
    if 1 <= lineno <= len(lines):
        return "任务 preamble 语法错误：%s（第 %d 行）" % (msg, lineno)
    return "编译失败：%s" % msg


__all__ = ["fill_ids", "inspect_chain", "check_code"]
