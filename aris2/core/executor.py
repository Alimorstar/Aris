"""链 → 任务 → 节点的执行循环。

## 执行语义（逐条对照 doc/14）

**任务内**（``_run_task_once``）::

    起始节点 = 任务里第一个 enabled 节点（或控制台指定的节点）
    成功:
        next 有值      → 跳 next
        next 为空      → 列表里下一个 enabled 节点
        没有下一个      → 任务结束
    普通失败（fail() / 未捕获异常 / on_fail="next"）:
        on_error 有值  → 跳 on_error；**补救路径走完，任务不算失败**
        on_error 指向不存在的节点 → 按顺序回落，且**任务算失败**（补救失效）
        否则           → 列表里下一个 enabled 节点（按顺序试），**任务算失败**
    完全失败（abort() / on_fail="task"）:
        立即结束任务，跳到下一个任务

**环**：允许，靠节点自己的 ``max_visits`` 兜底。超限 → 记 error + 任务失败。

**任务重试**：``task.retry = N``，任务失败后重跑 N 次。
**已完成的节点靠节点自己读 ``is_done()`` 跳过 —— 执行器不自动跳。**

**链**：按顺序跑每个 enabled 任务。**有任务失败也继续跑后面的**（决策 18）。
链结果：有任务失败 → ``failed``；全部成功 → ``ok``；被停止 → ``stopped``。

**控制台运行**（``start_node``）：
  - 起始节点必须 ``expose=True``，否则 ``CommandError``；
  - **只跑这一个任务**；
  - **只限制失败后的回退**：``on_error`` 的目标是起始节点的**真上级**
    （``graph.upstream``：能走到起始节点、且声明在它之前）→ 拒绝并记日志；
  - 判据**不是**「目标在不在起始节点的子图里」—— 顺序回落
    （``graph.sequential_next``）能把执行流带到子图外的节点，从那里失败后
    ``on_error`` 到另一个也不是上级的节点，**必须放行**；
  - 正常流程（``next``）走到一个在图上是上级的节点**不算回退，不禁止**。

**停止**：``stop_event``。节点之间检查；节点跑在 daemon 线程里，
真卡死不响应停止的会被标记「已放弃」，线程留着（不强杀 Python 线程，那不安全）。

**临时链**：``kind == "temp"`` 运行**成功** → 送回收站；**失败** → 留存。

## 层级就是 Python 的层级

链 = 脚本（``Chain.preamble``）→ 任务 = 一级函数（``Task.preamble``）→ 节点 = 二级函数。
作用域规则完全是 Python 自己的，**没有任何自动提升之类的魔法**（见 ``namespace.py``）。
"""

from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import graph
from ..errors import (
    CommandError,
    JumpRejected,
    NodeAbort,
    NodeFail,
    NodeNotFound,
    StopRequested,
    ValidationError,
)
from ..logbus import LogBus
from ..models import FAIL_TASK, Chain, Node, Task
from .builtins import RunContext, build_injections
from .chain_api import ChainBridge
from .namespace import (
    TASK_FN_NAME,
    collect_identifiers,
    compile_chain_preamble,
    compile_task,
)

# --------------------------------------------------------------------------- 状态常量

#: 节点结果
STATUS_OK = "ok"
STATUS_FAIL = "fail"          # 普通失败
STATUS_ABORT = "abort"        # 完全失败
STATUS_STOPPED = "stopped"
STATUS_SKIPPED = "skipped"

#: 任务结果
TASK_OK = "ok"
TASK_FAILED = "failed"
TASK_ABORTED = "aborted"
TASK_STOPPED = "stopped"
TASK_SKIPPED = "skipped"

#: 链结果
CHAIN_OK = "ok"
CHAIN_FAILED = "failed"
CHAIN_STOPPED = "stopped"

#: 跳转被拒的哨兵（``None`` 表示「目标不存在，按顺序回落」）
_REJECTED = object()


# --------------------------------------------------------------------------- 结果

@dataclass
class NodeOutcome:
    node_id: str
    node_name: str
    status: str
    error: str = ""
    ms: int = 0

    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "node_name": self.node_name,
            "status": self.status,
            "error": self.error,
            "ms": self.ms,
        }


@dataclass
class TaskResult:
    task_id: str
    task_name: str
    status: str
    attempts: int = 1
    nodes: List[NodeOutcome] = field(default_factory=list)
    error: str = ""
    started: float = 0.0
    finished: float = 0.0

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
            "started": self.started,
            "finished": self.finished,
            "nodes": [n.to_dict() for n in self.nodes],
        }


@dataclass
class ChainResult:
    run_id: str
    chain_id: str
    chain_name: str
    trigger: str
    status: str
    tasks: List[TaskResult] = field(default_factory=list)
    error: str = ""
    started: float = 0.0
    finished: float = 0.0
    #: 节点调 ``chain.set_next_run()`` 指定的下次运行时间（调度器优先用它）
    requested_next_run: Optional[str] = None
    #: 节点**有没有**调过 ``chain.set_next_run()`` —— 用来区分「没调」和「显式设为不排」
    next_run_touched: bool = False
    #: 节点调了 ``chain.delete_self()``
    self_delete: bool = False

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "chain_id": self.chain_id,
            "chain_name": self.chain_name,
            "trigger": self.trigger,
            "status": self.status,
            "error": self.error,
            "started": self.started,
            "finished": self.finished,
            "requested_next_run": self.requested_next_run,
            "next_run_touched": self.next_run_touched,
            "self_delete": self.self_delete,
            "tasks": [t.to_dict() for t in self.tasks],
        }


# --------------------------------------------------------------------------- 计划

def plan_tasks(
    chain: Chain,
    start_task: Optional[str] = None,
    start_node: Optional[str] = None,
) -> List[Tuple[Task, Optional[str], Optional[str]]]:
    """算出这次运行要跑哪些任务：``[(任务, 起始节点id, 控制台起始节点id)]``。

    - 都不给 → 全部任务，顺序跑
    - 只给 ``start_task`` → 从那个任务开始往后跑
    - 给了 ``start_node`` → **只跑它所在的那个任务**，并把控制台起始节点记下来
      （第三个元素）。执行器用它判断「失败后的回退是不是退到上级」。

    第三个元素是**起始节点 id 本身**，不是「允许集合」—— 顺序回落能走到集合外的
    节点，用集合判定会把合法跳转误拒（见模块文档）。

    校验失败抛 ``CommandError``。**受理阶段就能调它** —— 这样 CLI / MCP 能在
    真正开跑之前把「节点没暴露」「节点不存在」这类错误同步返回给调用方。
    """
    tasks = list(chain.tasks)
    if start_node is not None:
        wanted = chain.find_task(start_task) if start_task is not None else None
        if wanted is not None:
            try:
                selected = wanted.find_node(start_node)
            except NodeNotFound:
                pass  # 查其他任务仅用于区分不存在与任务不匹配
            else:
                if not selected.expose:
                    raise CommandError("node_not_exposed", "节点 %s 未暴露给控制台" % selected.label)
                return [(wanted, selected.id, selected.id)]
        ambiguity = None
        found_task: Optional[Task] = None
        found_node: Optional[Node] = None
        for t in tasks:
            try:
                found_node = t.find_node(start_node)
            except NodeNotFound:
                continue
            except ValidationError as exc:
                ambiguity = exc
                continue
            found_task = t
            break
        if found_task is None or found_node is None:
            if ambiguity is not None and wanted is None:
                raise CommandError("bad_start", str(ambiguity)) from ambiguity
            raise CommandError(
                "node_not_found",
                "任务链 %s 里找不到节点：%s" % (chain.label, start_node),
            )
        if wanted is not None:
            raise CommandError(
                "node_task_mismatch",
                "节点 %s 属于任务 %s，不是指定的 %s"
                % (found_node.label, found_task.label, wanted.label),
            )
        if not found_node.expose:
            raise CommandError(
                "node_not_exposed",
                "节点 %s 没有暴露给控制台（expose=false），不能从它开始运行" % found_node.label,
            )
        return [(found_task, found_node.id, found_node.id)]

    if start_task is not None:
        wanted = chain.find_task(start_task)
        idx = tasks.index(wanted)
        return [(t, None, None) for t in tasks[idx:]]

    return [(t, None, None) for t in tasks]


# --------------------------------------------------------------------------- 执行器

class ChainRunner:
    """跑一条链。

    ``chain`` 必须是**快照**（``Chain.snapshot()``）—— 运行中的链不受磁盘改动影响。
    """

    def __init__(
        self,
        *,
        chain: Chain,
        bridge: ChainBridge,
        logbus: LogBus,
        run_id: str,
        trigger: str = "manual",
        start_task: Optional[str] = None,
        start_node: Optional[str] = None,
        stop_event: Optional[threading.Event] = None,
        artifacts_dir: Optional[Path] = None,
        emit_event: Optional[Any] = None,
        node_grace: float = 3.0,
        state: Optional[Dict[str, Any]] = None,
    ):
        self._chain = chain
        self._bridge = bridge
        self._logbus = logbus
        self._run_id = run_id
        self._trigger = trigger
        self._stop = stop_event or threading.Event()
        self._node_grace = max(0.0, float(node_grace))
        self._emit_event = emit_event
        #: 节点通过 ``chain.set_next_run`` / ``chain.delete_self`` 写进来的状态
        self._state: Dict[str, Any] = state if state is not None else {}

        self._ns: Dict[str, Any] = {}
        self._ctx = RunContext(
            chain=chain,
            ns=self._ns,
            logbus=logbus,
            stop_event=self._stop,
            bridge=bridge,
            state=self._state,
            run_id=run_id,
            artifacts_dir=artifacts_dir,
            emit_event=emit_event,
            resolve_task=self._resolve_task,
        )
        self._ns.update(build_injections(self._ctx))

        #: 链 preamble 里出现过的标识符 —— 节点函数不能叫这些（会盖掉链级变量）
        self._chain_identifiers = collect_identifiers(chain.preamble)

        self._start_task_key = start_task
        self._start_node_key = start_node

    # ------------------------------------------------------------------ 小工具

    def _log(self, level: str, msg: str, task_id: str = "", node_id: str = "") -> None:
        self._logbus.emit(
            level, msg,
            chain_id=self._chain.id,
            task_id=task_id,
            node_id=node_id,
            run_id=self._run_id,
        )

    def _emit_status(self, task: Task, node: Optional[Node], state: str,
                     detail: str = "", **extra: Any) -> None:
        if self._emit_event is None:
            return
        payload = {
            "ts": time.time(),
            "run_id": self._run_id,
            "chain_id": self._chain.id,
            "chain_name": self._chain.label,
            "task_id": task.id,
            "task_name": task.label,
            "node_id": node.id if node else "",
            "node_name": node.label if node else "",
            "state": state,
            "detail": detail,
        }
        payload.update(extra)
        try:
            self._emit_event("status", payload)
        except Exception as exc:  # noqa: BLE001 —— 事件推送不该搞崩执行
            self._log("warn", "推送状态事件失败：%s: %s" % (type(exc).__name__, exc),
                      task.id, node.id if node else "")

    def _resolve_task(self, key: str) -> Optional[str]:
        """``var.*(task=...)`` 传名字时解析成任务 id。"""
        for t in self._chain.tasks:
            if t.id == key:
                return t.id
        hits = [t for t in self._chain.tasks if t.name == key]
        if len(hits) == 1:
            return hits[0].id
        return None

    # ------------------------------------------------------------------ 选任务

    def _select_tasks(self) -> List[Tuple[Task, Optional[str], Optional[str]]]:
        """见模块级 :func:`plan_tasks`。"""
        return plan_tasks(self._chain, self._start_task_key, self._start_node_key)

    # ------------------------------------------------------------------ 入口

    def run(self) -> ChainResult:
        """跑完整条链，异常退出也封闭节点上下文。"""
        try:
            return self._run()
        finally:
            self._ctx.mark_ended()

    def _run(self) -> ChainResult:
        started = time.time()
        result = ChainResult(
            run_id=self._run_id,
            chain_id=self._chain.id,
            chain_name=self._chain.label,
            trigger=self._trigger,
            status=CHAIN_OK,
            started=started,
        )
        self._log("info", "开始运行（触发方式：%s）" % self._trigger)

        try:
            plan = self._select_tasks()
        except CommandError:
            raise
        except Exception as exc:  # noqa: BLE001 —— 起始参数解析失败统一变成可读的命令错误
            raise CommandError("bad_start", str(exc)) from exc

        # ---- 链级 preamble（脚本位置）：模块级语义，赋值直接落进链命名空间 ----
        preamble_error = None if self._stop.is_set() else self._run_chain_preamble()
        if preamble_error and not self._stop.is_set():
            result.status = CHAIN_FAILED
            result.error = preamble_error
            result.finished = time.time()
            self._post_run(result)
            return result

        for task, start_node_id, console_start in plan:
            if self._stop.is_set():
                result.status = CHAIN_STOPPED
                break
            if not task.enabled:
                result.tasks.append(TaskResult(
                    task_id=task.id, task_name=task.label,
                    status=TASK_SKIPPED, started=time.time(), finished=time.time(),
                ))
                self._log("debug", "任务 %s 已禁用，跳过" % task.label, task.id)
                continue

            tr = self._run_task(task, start_node_id, console_start)
            result.tasks.append(tr)

            if tr.status == TASK_STOPPED:
                result.status = CHAIN_STOPPED
                break
            if tr.status in (TASK_FAILED, TASK_ABORTED):
                result.status = CHAIN_FAILED
                if not result.error:
                    result.error = "任务 %s %s：%s" % (task.label, tr.status, tr.error)
                # 决策 18：有任务失败也继续跑后面的

        if self._stop.is_set():
            result.status = CHAIN_STOPPED
        result.finished = time.time()
        result.requested_next_run = self._state.get("requested_next_run")
        result.next_run_touched = "requested_next_run" in self._state
        result.self_delete = bool(self._state.get("self_delete"))

        self._post_run(result)
        return result

    def _run_chain_preamble(self) -> Optional[str]:
        """执行链级 preamble（脚本位置）。返回中文错误消息，正常返回 ``None``。

        这是**模块级**代码：``import`` 的库、声明的变量直接落进链命名空间，
        所有任务、所有节点都能用；节点里用 ``global`` 就能改它。
        """
        code = self._chain.preamble
        if not (code or "").strip():
            return None
        try:
            code_obj = compile_chain_preamble(code, "<链 %s>" % self._chain.label)
            if code_obj is not None:
                exec(code_obj, self._ns)
        except BaseException as exc:  # noqa: BLE001 —— SystemExit 也不能弄死后端
            msg = "链级 preamble 出错：%s: %s" % (type(exc).__name__, exc)
            self._log("error", msg)
            return msg
        return None

    def _post_run(self, result: ChainResult) -> None:
        """运行结束后的清理 + 收尾日志。"""
        # 先把 ctx 封掉：被放弃的节点线程还握着 ctx / bridge，之后再调 log / chain / var
        # 不该再往已结束的 run 上挂东西、不该再写磁盘。
        self._ctx.mark_ended()

        if result.self_delete:
            # 节点要求清掉自己正在跑的这条（决策 30）
            if self._bridge.delete_chain(self._chain.id):
                self._log("info", "节点要求自删，已清掉链 %s" % self._chain.label)
            else:
                self._log("warn", "节点要求自删，但删除 %s 失败（已保留）" % self._chain.label)
        elif self._chain.is_temp and result.status == CHAIN_OK:
            # 临时链成功即清除（决策 8）
            if self._bridge.delete_chain(self._chain.id):
                self._log("info", "临时链 %s 运行成功，已清除" % self._chain.label)
            else:
                self._log("warn", "临时链 %s 运行成功但清除失败（已保留）" % self._chain.label)
        elif self._chain.is_temp:
            self._log("info", "临时链 %s 未成功（%s），按约定留存"
                      % (self._chain.label, result.status))

        cost = result.finished - result.started
        self._log(
            "info" if result.status == CHAIN_OK else "warn",
            "运行结束：%s（%.1f 秒）" % (result.status, cost),
        )

    # ------------------------------------------------------------------ 任务

    def _run_task(self, task: Task, start_node_id: Optional[str],
                  console_start: Optional[str]) -> TaskResult:
        started = time.time()
        attempts = 0
        status = TASK_OK
        error = ""
        outcomes: List[NodeOutcome] = []

        while True:
            if self._stop.is_set():
                status, error = TASK_STOPPED, ""
                break
            attempts += 1
            status, error, outcomes = self._run_task_once(
                task, attempts, start_node_id, console_start
            )
            if status in (TASK_OK, TASK_ABORTED, TASK_STOPPED):
                break
            if attempts <= task.retry:
                self._log("info", "任务 %s 失败，第 %d/%d 次重试"
                          % (task.label, attempts, task.retry + 1), task.id)
                continue
            break

        result = TaskResult(
            task_id=task.id,
            task_name=task.label,
            status=status,
            attempts=attempts,
            nodes=outcomes,
            error=error,
            started=started,
            finished=time.time(),
        )
        level = "info" if status == TASK_OK else "warn"
        self._log(level, "任务 %s：%s%s"
                  % (task.label, status, ("（%s）" % error) if error else ""), task.id)
        return result

    def _run_task_once(self, task: Task, attempt: int, start_node_id: Optional[str],
                       console_start: Optional[str]) -> Tuple[str, str, List[NodeOutcome]]:
        outcomes: List[NodeOutcome] = []
        index = graph.node_index(task)
        attempted: set = set()
        visits: Dict[str, int] = {}
        had_normal_fail = False

        # ---- 编译任务函数：节点是它里面的嵌套函数 ----
        # 每次尝试都重新 exec —— 任务作用域（任务 preamble 的局部变量）是新的。
        # 节点函数名要避开链 preamble / 任务 preamble 里出现过的标识符（以及内建名）。
        avoid = set(self._chain_identifiers) | collect_identifiers(task.preamble)
        try:
            code_obj, _names, _syntax_errors = compile_task(
                task, "<任务 %s>" % task.label, avoid=avoid
            )
        except Exception as exc:  # noqa: BLE001 —— 任务级代码坏了要报清楚
            msg = "任务 %s 编译失败：%s: %s" % (task.label, type(exc).__name__, exc)
            self._log("error", msg, task.id)
            return (TASK_FAILED, msg, outcomes)

        # 重名节点：ctx.nodes 只保留第一个，这里记一条 warn（否则调用方会静默调错）
        seen_names: Dict[str, str] = {}
        dup_names: List[str] = []
        for node in task.nodes:
            if not node.name:
                continue
            if node.name in seen_names:
                dup_names.append(node.name)
            else:
                seen_names[node.name] = node.id
        if dup_names:
            self._log(
                "warn",
                "任务 %s 里节点重名：%s —— ctx.nodes 里只保留第一个，用 id 区分更保险"
                % (task.label, "、".join(sorted(set(dup_names)))),
                task.id,
            )

        by_id: Dict[str, Any] = {}
        by_name: Dict[str, Any] = {}
        try:
            exec(code_obj, self._ns)
            task_fn = self._ns.pop(TASK_FN_NAME, None)
            if task_fn is None:
                return (TASK_FAILED, "任务函数没有生成（内部错误）", outcomes)
            task_fn(by_id, by_name)
        except BaseException as exc:  # noqa: BLE001 —— preamble 里的 SystemExit 也不能弄死后端
            msg = "任务 %s 的 preamble 出错：%s: %s" % (
                task.label, type(exc).__name__, exc)
            self._log("error", msg, task.id)
            return (TASK_FAILED, msg, outcomes)

        # preamble 里写 return 会让 task_fn 提前返回，__by_id__.update 从没执行 ——
        # 不查的话每个节点都失败在「节点函数没有生成（内部错误）」，真因完全不报。
        missing = [n.label for n in task.nodes if n.id not in by_id]
        if missing:
            msg = ("任务 %s 的 preamble 提前 return 或抛异常，导致节点函数没有注册"
                   "（缺：%s）" % (task.label, "、".join(missing)))
            self._log("error", msg, task.id)
            return (TASK_FAILED, msg, outcomes)

        self._ctx.nodes = by_name

        cur: Optional[str] = start_node_id
        if cur is None:
            first = graph.first_enabled(task)
            cur = first.id if first is not None else None
        if cur is None:
            self._log("warn", "任务 %s 没有可运行的节点" % task.label, task.id)
            return (TASK_OK, "", outcomes)

        while cur:
            if self._stop.is_set():
                return (TASK_STOPPED, "", outcomes)

            node = index.get(cur)
            if node is None:
                self._log("error", "跳转目标不存在：%s（已按顺序回落继续）" % cur, task.id)
                cur = graph.sequential_next(task, cur, attempted)
                continue
            if not node.enabled:
                cur = graph.sequential_next(task, cur, attempted)
                continue

            visits[node.id] = visits.get(node.id, 0) + 1
            if visits[node.id] > node.max_visits:
                msg = "节点 %s 超过最大访问次数 %d（可能有环没退出条件）" % (
                    node.label, node.max_visits)
                self._log("error", msg, task.id, node.id)
                return (TASK_FAILED, msg, outcomes)

            attempted.add(node.id)
            outcome = self._run_node(task, node, attempt, by_id)
            outcomes.append(outcome)
            if self._stop.is_set():
                return (TASK_STOPPED, "", outcomes)

            is_error_jump = False
            if outcome.status == STATUS_OK:
                nxt = node.next
            elif outcome.status == STATUS_ABORT:
                return (TASK_ABORTED, outcome.error, outcomes)
            elif outcome.status == STATUS_STOPPED:
                return (TASK_STOPPED, "", outcomes)
            else:
                nxt = node.on_error
                is_error_jump = True
                # 配了 on_error 就是「补救」：补救路径走完，任务不算失败
                # （doc/15 §3.1「没有下一个 → 任务失败」，反过来说有下一个就不算）。
                if not nxt:
                    had_normal_fail = True

            if nxt:
                target = self._check_jump(task, node, nxt, console_start, is_error_jump)
                if target is _REJECTED:
                    return (TASK_FAILED, "跳转被拒绝", outcomes)
                if target is None:
                    if is_error_jump:
                        # on_error 指向不存在的节点 —— 补救失效，按失败处理
                        had_normal_fail = True
                    cur = graph.sequential_next(task, node.id, attempted)
                    continue
                if is_error_jump:
                    rescued = index.get(target)
                    if rescued is None or not rescued.enabled:
                        # on_error 指向**禁用**节点 —— 补救节点根本没跑，不算补救成功
                        # （等价于「没有可用的补救」，任务算失败）
                        had_normal_fail = True
                cur = target
                continue

            cur = graph.sequential_next(task, node.id, attempted)

        if self._stop.is_set():
            return (TASK_STOPPED, "", outcomes)
        if had_normal_fail:
            return (TASK_FAILED, "有节点普通失败，且没有可用的 on_error 补救", outcomes)
        return (TASK_OK, "", outcomes)

    def _check_jump(self, task: Task, from_node: Node, target: str,
                    console_start: Optional[str], is_error: bool = False) -> Any:
        """检查一次显式跳转。返回目标 id / ``None``（回落）/ ``_REJECTED``。

        **只有失败后的回退（``on_error``）才受控制台范围限制**，而且只禁
        「退到起始节点的**真上级**」（``graph.upstream``：能走到起始节点、且声明在它之前）。

        判据不能用「目标在不在起始节点的子图里」：顺序回落
        （``graph.sequential_next``）会把执行流带到子图外的节点，从那里
        ``on_error`` 到一个也不是上级的节点，用集合判定会误拒。

        正常流程（``next``）走到一个在图上是上级的节点**不算回退**，不禁止
        —— 用户的例子：节点 2 下面有个入口能回到节点 0，从那里走是允许的。
        """
        index = graph.node_index(task)
        if target not in index:
            self._log("error", "跳转目标不存在：%s → %s（已按顺序回落继续）"
                      % (from_node.label, target), task.id, from_node.id)
            return None
        if is_error and console_start is not None \
                and graph.is_upstream(task, console_start, target):
            start_node = index.get(console_start)
            start_label = start_node.label if start_node is not None else console_start
            msg = JumpRejected(
                from_node.label, index[target].label,
                "控制台是从节点 %s 开始运行的，失败后不允许回退到它的上级"
                % start_label,
            )
            self._log("error", str(msg), task.id, from_node.id)
            return _REJECTED
        return target

    # ------------------------------------------------------------------ 节点

    def _run_node(self, task: Task, node: Node, attempt: int,
                  by_id: Dict[str, Any]) -> NodeOutcome:
        """在一个 daemon 线程里跑一个节点函数。"""
        ctx = self._ctx
        ctx.rebind(task, node, attempt)
        self._emit_status(task, node, "running", "节点开始")
        self._log("debug", "节点 %s 开始（第 %d 次尝试）" % (node.label, attempt),
                  task.id, node.id)

        t0 = time.perf_counter()

        fn = by_id.get(node.id)
        if fn is None:
            msg = "节点函数没有生成（内部错误）"
            self._log("error", "节点 %s %s" % (node.label, msg), task.id, node.id)
            return self._finish(task, node, STATUS_FAIL, msg, t0)

        box: Dict[str, Any] = {"exc": None, "done": False}

        def _target() -> None:
            try:
                fn()
            except BaseException as exc:  # noqa: BLE001 —— SystemExit 之类也不能弄死后端
                box["exc"] = exc
            finally:
                box["done"] = True

        thread = threading.Thread(
            target=_target, name="aris-node", daemon=True
        )
        thread.start()

        waited = 0.0
        abandoned = False
        while True:
            thread.join(0.05)
            if box["done"]:
                break
            if self._stop.is_set():
                waited += 0.05
                if waited >= self._node_grace:
                    abandoned = True
                    break

        if abandoned:
            self._log("warn", "节点 %s 没有响应停止请求，已放弃（线程留着，不强杀）"
                      % node.label, task.id, node.id)
            return self._finish(task, node, STATUS_STOPPED, "未响应停止，已放弃", t0)

        exc = box["exc"]
        if exc is None:
            return self._finish(task, node, STATUS_OK, "", t0)
        return self._finish(task, node, *self._classify(task, node, exc), t0)

    def _classify(self, task: Task, node: Node, exc: BaseException) -> Tuple[str, str]:
        """把节点抛出的东西翻译成 (状态, 错误消息)。"""
        if isinstance(exc, NodeAbort):
            return (STATUS_ABORT, str(exc))
        if isinstance(exc, StopRequested):
            return (STATUS_STOPPED, str(exc))
        if isinstance(exc, JumpRejected):
            return (STATUS_FAIL, str(exc))
        if isinstance(exc, SystemExit):
            code = exc.code
            if code is None or (isinstance(code, int) and code == 0):
                return (STATUS_OK, "")
            msg = "节点调用了 sys.exit(%r)" % (code,)
        elif isinstance(exc, NodeFail):
            msg = str(exc)
        else:
            msg = "%s: %s" % (type(exc).__name__, exc)
            self._log("debug", "节点 %s 异常堆栈：\n%s"
                      % (node.label, "".join(traceback.format_exception(exc))), task.id, node.id)
        self._log("error", "节点 %s 失败：%s" % (node.label, msg), task.id, node.id)

        if node.on_fail == FAIL_TASK:
            return (STATUS_ABORT, msg)
        return (STATUS_FAIL, msg)

    def _finish(self, task: Task, node: Node, status: str, error: str,
                t0: float) -> NodeOutcome:
        ms = int((time.perf_counter() - t0) * 1000)
        self._emit_status(task, node, status, error, ms=ms)
        return NodeOutcome(
            node_id=node.id,
            node_name=node.label,
            status=status,
            error=error,
            ms=ms,
        )
