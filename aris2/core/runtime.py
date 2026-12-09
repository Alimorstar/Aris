"""后端运行时：三个入口（CLI / MCP / 前端）共用的唯一能力出口。

- 持有 ``ChainStore`` / ``LogBus`` / ``Scheduler``；
- 实现 ``ChainBridge``，所以节点里的 ``chain.*`` 自修改直接落到这里；
- 维护链缓存、运行中的链、运行历史、当前进度；
- 提供 ``handle(cmd, args, source)`` 统一命令分发（IPC server 只做转发）；
- 提供 ``subscribe(cb)`` 事件推送。

**受理阶段就查链**：`run_chain` 在真正开跑之前解析链、校验起始节点，
链不存在 / 节点没暴露直接抛 ``CommandError`` —— 这样 CLI 能 exit 1
（1.0 无论成败都 return 0，任务计划程序永远认为成功）。
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

from .. import config as cfgmod
from ..config import Config
from ..errors import (
    ChainNotFound,
    CommandError,
    NodeNotFound,
    SchemaError,
    TaskNotFound,
    ValidationError,
)
from ..logbus import LogBus, LogRecord
from ..models import Chain, iso_to_ts, new_id, now_iso
from ..store import ChainStore
from ..version import APP_VERSION, PROTO_VERSION, SCHEMA_VERSION
from .executor import CHAIN_FAILED, ChainResult, ChainRunner, plan_tasks
from .scheduler import Scheduler
from .write_api import ARG_TYPES_BY_CMD, WRITE_COMMANDS, WriteCommandsMixin

#: 内存里保留多少条运行历史
HISTORY_KEEP = 200

#: 事件订阅回调签名
Subscriber = Callable[[str, dict], None]


@dataclass
class RunHandle:
    """一次正在进行的运行。"""

    chain_id: str
    chain_name: str
    run_id: str
    trigger: str
    started: float
    stop_event: threading.Event
    thread: Optional[threading.Thread] = None
    result: Optional[ChainResult] = None

    def to_dict(self) -> dict:
        return {
            "chain_id": self.chain_id,
            "chain_name": self.chain_name,
            "run_id": self.run_id,
            "trigger": self.trigger,
            "started": self.started,
        }


class _FileSink:
    """把日志按天追加到 ``data/logs/aris-YYYYMMDD.log``。

    落盘失败**不能静默**（doc/16 1.2：捕获后至少 ``LOG.warn``）—— 但也不能刷屏，
    所以同一个 sink 只 warn 一次。
    """

    def __init__(self, directory: Path, logbus: Optional[LogBus] = None):
        self._dir = Path(directory)
        self._lock = threading.Lock()
        self._day = ""
        self._path: Optional[Path] = None
        self._logbus = logbus
        self._warned = False

    def __call__(self, rec: LogRecord) -> None:
        day = time.strftime("%Y%m%d", time.localtime(rec.ts))
        prefix = "".join(
            "[%s]" % part
            for part in (rec.chain_id, rec.task_id, rec.node_id) if part
        )
        line = "%s %-5s %s%s\n" % (
            time.strftime("%H:%M:%S", time.localtime(rec.ts)),
            rec.level.upper(),
            prefix,
            rec.msg,
        )
        error: Optional[OSError] = None
        with self._lock:
            try:
                if day != self._day or self._path is None:
                    self._dir.mkdir(parents=True, exist_ok=True)
                    self._day = day
                    self._path = self._dir / ("aris-%s.log" % day)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError as exc:
                error = exc
        # 锁外再 warn：logbus.warn 会回头调本 sink，锁内 warn 会自己把自己锁死。
        if error is not None and not self._warned:
            self._warned = True
            if self._logbus is not None:
                self._logbus.warn(
                    "日志落盘失败（之后不再重复报）：%s: %s" % (type(error).__name__, error)
                )


class Runtime(WriteCommandsMixin):
    """后端运行时。"""

    #: 命令名 → (处理方法名, 允许的参数名)
    _COMMANDS = {
        "ping": ("_cmd_ping", ()),
        "list_chains": ("_cmd_list_chains", ("kind",)),
        "get_chain": ("_cmd_get_chain", ("key",)),
        "run_chain": ("_cmd_run_chain", ("key", "task", "node", "trigger")),
        "stop_chain": ("_cmd_stop_chain", ("key",)),
        "get_status": ("_cmd_get_status", ("key",)),
        "tail_log": ("_cmd_tail_log", ("n", "chain", "task", "node", "level")),
        "get_history": ("_cmd_get_history", ("key", "limit")),
        "reload": ("_cmd_reload", ()),
        "shutdown": ("_cmd_shutdown", ()),
        # ---- 写命令（实现见 core/write_api.py）----
        "create_chain": ("_cmd_create_chain", ("chain",)),
        "update_chain": ("_cmd_update_chain", ("chain", "expected_updated_at", "expected_rev")),
        "delete_chain": ("_cmd_delete_chain", ("key",)),
        "validate_chain": ("_cmd_validate_chain", ("chain",)),
        "check_code": ("_cmd_check_code", ("code", "kind", "label")),
    }

    #: 参数名 → 期望类型。``handle`` 按这张表校验**类型**（doc/19 §5.1：
    #: ``bad_args`` = 「参数名不对 / 类型不对」），不通过就抛 ``CommandError("bad_args")``，
    #: 而不是让 ``TypeError`` / ``ValueError`` 冒到 IPC 层被兜成 ``internal``。
    #: ``bool`` 不算 ``int``（``True`` 当 1 会静默出怪结果）。
    _ARG_TYPES: Dict[str, type] = {
        "key": str,
        "kind": str,
        "task": str,
        "node": str,
        "chain": str,
        "trigger": str,
        "level": str,
        "n": int,
        "limit": int,
    }

    #: 命令名 → 必填参数名。
    _REQUIRED_ARGS = {
        "get_chain": ("key",),
        "run_chain": ("key",),
        "stop_chain": ("key",),
        "create_chain": ("chain",),
        "update_chain": ("chain",),
        "delete_chain": ("key",),
        "validate_chain": ("chain",),
        "check_code": ("code",),
    }

    def __init__(
        self,
        config: Optional[Config] = None,
        store: Optional[ChainStore] = None,
        logbus: Optional[LogBus] = None,
    ):
        self.config = config or Config.load()
        cfgmod.ensure_dirs()
        self.store = store or ChainStore(cfgmod.chains_dir())
        self.store.ensure()
        self.logbus = logbus or LogBus(
            ring_size=int(self.config.get("log.ring_size", 5000)),
            level=str(self.config.get("log.level", "info")),
        )
        if self.config.get("log.to_file", True):
            self.logbus.set_sink(_FileSink(cfgmod.logs_dir(), self.logbus))

        self._lock = threading.RLock()
        # 串行化链文件操作与缓存提交，运行状态不必等磁盘 IO。
        self._chain_io_lock = threading.RLock()
        self._chains: Dict[str, Chain] = {}
        self._runs: Dict[str, RunHandle] = {}
        self._progress: Dict[str, dict] = {}
        self._history: Deque[dict] = deque(maxlen=HISTORY_KEEP)
        self._subs: List[Subscriber] = []
        self._sig: Optional[tuple] = ()
        self._stop = threading.Event()
        self._shutdown = threading.Event()
        self._started_at = 0.0
        #: 日志订阅回调出错只 warn 一次（避免刷屏）
        self._log_sub_warned = False

        self._scheduler = Scheduler(
            self, poll_seconds=float(self.config.get("exec.poll_seconds", 3.0))
        )
        self._log_cancel = self.logbus.subscribe(self._on_log)

    # ================================================================== 生命周期

    def start(self) -> None:
        """启动：加载链、补 next_run、起调度线程。"""
        cfgmod.ensure_dirs()
        self._started_at = time.time()
        self.refresh_chains(force=True)
        for chain in self.iter_chains():
            try:
                self._scheduler.ensure_next_run(chain)
            except Exception as exc:  # noqa: BLE001 —— 单条链出错不该拦住启动
                self.logbus.error(
                    "链 %s 补 next_run 失败：%s: %s" % (chain.label, type(exc).__name__, exc),
                    chain_id=chain.id,
                )
        self._scheduler.start()
        self.logbus.info("后端已启动（%s，协议 v%d，schema v%d）"
                         % (APP_VERSION, PROTO_VERSION, SCHEMA_VERSION))

    def stop(self) -> None:
        """停调度、请求所有运行中的链停止、等它们收尾。"""
        self._shutdown.set()
        self._scheduler.stop()
        with self._lock:
            handles = list(self._runs.values())
        for h in handles:
            h.stop_event.set()
        for h in handles:
            if h.thread is not None and h.thread.is_alive():
                h.thread.join(timeout=5.0)
        self._log_cancel()
        self.logbus.info("后端已停止")

    def wait_shutdown(self, timeout: Optional[float] = None) -> bool:
        """阻塞直到有人要求关闭（``shutdown`` 命令 / 信号）。"""
        return self._shutdown.wait(timeout)

    def request_shutdown(self) -> None:
        self._shutdown.set()

    # ================================================================== 链缓存

    def refresh_chains(self, force: bool = False) -> bool:
        """目录变了就重新加载。返回有没有重新加载。

        真的重载了**且内容确实变了**才推 ``chains_changed`` —— 调度器每 3 秒调一次，
        ``_resolve_chain`` 找不到时还会 ``force=True``，不加这个判断会刷事件。
        """
        with self._chain_io_lock:
            before = self._chains_fingerprint()
            for _ in range(2):
                sig = self.store.scan_signature()
                with self._lock:
                    if not force and sig == self._sig:
                        return False
                chains, errors = self.store.load_all()
                if self.store.scan_signature() == sig:
                    with self._lock:
                        self._chains = chains
                        self._sig = sig
                    break
            else:
                return False  # 外部编辑仍在进行，下次轮询再试
        for err in errors:
            self.logbus.error(err)
        self.logbus.info("链列表已刷新：%d 条" % len(chains))
        if self._chains_fingerprint() != before:
            self._notify_chains_changed("rescan")
        return True

    def iter_chains(self) -> List[Chain]:
        """锁内拷贝一份**快照**列表。

        给快照而不是缓存对象本身：调用方（``ensure_next_run`` 之类）拿到之后会就地改
        ``next_run`` 再 ``save_chain``，万一保存失败，缓存不能被改脏。
        """
        with self._lock:
            return [c.snapshot() for c in self._chains.values()]

    # ================================================================== ChainBridge

    def save_chain(self, chain: Chain) -> None:
        """把链写进磁盘，**写成功才更新缓存**，然后推 ``chains_changed``。

        失败（校验不过 / 写不进去）时缓存原封不动 —— 内存和磁盘必须一致，
        否则目录指纹没变、``refresh_chains`` 永远不会重载，坏链会一直留在内存里。
        """
        with self._chain_io_lock:
            self._save_locked(chain)
        # 锁外推事件：订阅者再慢也不该堵住链文件 IO。
        self._notify_chains_changed("save", chain.id)

    def delete_chain(self, chain_id: str) -> bool:
        with self._chain_io_lock:
            ok = self.store.delete(chain_id)
            if ok:
                with self._lock:
                    self._chains.pop(chain_id, None)
                    self._sig = None
        if ok:
            self._notify_chains_changed("delete", chain_id)
        return ok

    def get_chain(self, chain_id: str) -> Optional[Chain]:
        """取一条链的**快照**（深拷贝）。

        返回缓存对象本身的话，调用方（比如 ``ChainApi.update``）就地改它、
        之后 ``store.save`` 又校验失败，磁盘没写而内存已经是坏链 —— 所以这里
        一律给副本，让调用方**没法**把缓存改脏。

        「文件坏了」不能当成「文件没了」：只捕 :class:`ChainNotFound`，
        ``SchemaError`` / ``ValidationError`` 记 error 后原样抛出，
        否则节点里的 ``chain.update()`` 会报「链在磁盘上已经不存在了」，把用户引向错的方向。
        """
        with self._lock:
            hit = self._chains.get(chain_id)
        if hit is not None:
            return hit.snapshot()
        try:
            return self.store.load(chain_id)
        except ChainNotFound:
            return None
        except (SchemaError, ValidationError) as exc:
            self.logbus.error(
                "链文件 %s 读不出来（不是「不存在」）：%s: %s"
                % (chain_id, type(exc).__name__, exc),
                chain_id=chain_id,
            )
            raise

    def list_chains(self) -> List[dict]:
        return [self._chain_brief(c) for c in self.iter_chains()]

    # ================================================================== 事件

    def subscribe(self, cb: Subscriber) -> Callable[[], None]:
        with self._lock:
            self._subs.append(cb)

        def _cancel() -> None:
            with self._lock:
                try:
                    self._subs.remove(cb)
                except ValueError:
                    pass

        return _cancel

    def emit_event(self, name: str, data: dict) -> None:
        if name == "status" and data.get("chain_id"):
            with self._lock:
                self._progress[data["chain_id"]] = data
        with self._lock:
            subs = list(self._subs)
        for cb in subs:
            try:
                cb(name, data)
            except Exception as exc:  # noqa: BLE001 —— 订阅者的问题不影响后端
                self.logbus.warn("事件订阅回调出错：%s: %s" % (type(exc).__name__, exc))

    def _on_log(self, rec: LogRecord) -> None:
        with self._lock:
            subs = list(self._subs)
        payload = rec.to_dict()
        for cb in subs:
            try:
                cb("log", payload)
            except Exception as exc:  # noqa: BLE001 —— 订阅者的问题不影响后端
                # 不许静默吞错（doc/16 1.2）；但同一来源只记一次，避免刷屏。
                if not self._log_sub_warned:
                    self._log_sub_warned = True
                    self.logbus.warn(
                        "日志订阅回调出错（之后不再重复报）：%s: %s"
                        % (type(exc).__name__, exc)
                    )

    # ================================================================== 运行

    def start_run(
        self,
        key: str,
        start_task: Optional[str] = None,
        start_node: Optional[str] = None,
        trigger: str = "cli",
    ) -> dict:
        """受理一次运行：解析链、校验起始参数、起线程。返回受理信息。"""
        chain = self._resolve_chain(key)
        snapshot = chain.snapshot()

        # 保留受理中的占位，避免两个请求都在正式登记到 _runs 前通过并发检查。
        reservation = RunHandle(
            chain_id=chain.id,
            chain_name=chain.label,
            run_id=new_id(),
            trigger=trigger,
            started=time.time(),
            stop_event=threading.Event(),
        )
        with self._lock:
            if chain.id in self._runs:
                raise CommandError(
                    "already_running", "链 %s 正在运行中（run_id=%s）"
                    % (chain.label, self._runs[chain.id].run_id))
            limit = int(self.config.get("general.max_parallel", 2))
            if len(self._runs) >= limit:
                raise CommandError(
                    "too_many_running",
                    "同时最多跑 %d 条链，现在已经有 %d 条在跑" % (limit, len(self._runs)),
                )
            # 先占位与计入 max_parallel，检查参数时不释放并发配额。
            self._runs[chain.id] = reservation

        try:
            return self._start_reserved_run(
                snapshot, reservation, start_task, start_node
            )
        except BaseException:
            with self._lock:
                if self._runs.get(chain.id) is reservation:
                    self._runs.pop(chain.id, None)
                    self._progress.pop(chain.id, None)
            raise

    def _start_reserved_run(
        self,
        snapshot: Chain,
        reservation: RunHandle,
        start_task: Optional[str],
        start_node: Optional[str],
    ) -> dict:
        """校验运行参数并用已预留的并发名额启动运行线程。"""
        # 受理阶段校验：链存在、任务/节点存在、节点已暴露。
        # ``plan_tasks`` 里 ``chain.find_task`` 抛的是 TaskNotFound / ValidationError，
        # 不是 CommandError —— 不接住的话会一路冒到 IPC 层被兜成 ``internal``
        # （那是「后端内部出错」的语义），``bad_start`` 永远不生效。
        if start_node is not None:
            self._check_node_name_not_ambiguous(snapshot, start_node)
        try:
            plan_tasks(snapshot, start_task, start_node)
        except (TaskNotFound, NodeNotFound, ValidationError) as exc:
            raise CommandError("bad_start", str(exc)) from exc

        run_id = reservation.run_id
        stop_event = reservation.stop_event
        handle = reservation
        thread = threading.Thread(
            target=self._run_thread,
            args=(snapshot, handle, start_task, start_node),
            name="aris-run",
            daemon=True,
        )
        handle.thread = thread
        self.emit_event("run", dict(handle.to_dict(), state="started"))
        thread.start()
        return handle.to_dict()

    def _check_node_name_not_ambiguous(self, chain: Chain, start_node: str) -> None:
        """``plan_tasks`` 找节点时把「名字有多个匹配」的 ValidationError 和「找不到」一起
        ``continue`` 吞掉，最后只报 ``node_not_found`` —— 真因（歧义）丢了。

        这里按同样的顺序先自己解析一遍：只有当**所有任务都没命中**、而其中某个任务
        是因为名字歧义才没命中时，才把歧义原样报出来（否则以 ``plan_tasks`` 的结果为准，
        ``node_not_found`` / ``node_not_exposed`` 语义不变）。
        """
        ambiguity: Optional[ValidationError] = None
        for t in chain.tasks:
            try:
                t.find_node(start_node)
            except NodeNotFound:
                continue
            except ValidationError as exc:
                ambiguity = exc
                continue
            return  # 有任务命中了，交给 plan_tasks 走正常流程
        if ambiguity is not None:
            raise CommandError("bad_start", str(ambiguity))

    def _run_thread(self, snapshot: Chain, handle: RunHandle,
                    start_task: Optional[str], start_node: Optional[str]) -> None:
        result: ChainResult
        try:
            runner = ChainRunner(
                chain=snapshot,
                bridge=self,
                logbus=self.logbus,
                run_id=handle.run_id,
                trigger=handle.trigger,
                start_task=start_task,
                start_node=start_node,
                stop_event=handle.stop_event,
                artifacts_dir=cfgmod.artifacts_dir(),
                emit_event=self.emit_event,
                node_grace=float(self.config.get("exec.node_grace_seconds", 3.0)),
            )
            result = runner.run()
        except CommandError as exc:
            result = self._failed_result(snapshot, handle, exc.message)
        except Exception as exc:  # noqa: BLE001 —— 跑崩了也要落历史、不能静默
            self.logbus.error(
                "运行 %s 异常：%s: %s" % (handle.run_id, type(exc).__name__, exc),
                chain_id=snapshot.id,
            )
            result = self._failed_result(snapshot, handle, "%s: %s" % (type(exc).__name__, exc))
        self._finish_run(snapshot, handle, result)

    def _failed_result(self, snapshot: Chain, handle: RunHandle, error: str) -> ChainResult:
        return ChainResult(
            run_id=handle.run_id,
            chain_id=snapshot.id,
            chain_name=snapshot.label,
            trigger=handle.trigger,
            status=CHAIN_FAILED,
            error=error,
            started=handle.started,
            finished=time.time(),
        )

    def _finish_run(self, snapshot: Chain, handle: RunHandle, result: ChainResult) -> None:
        """收尾：落历史、维护 next_run、推事件，**最后**才把链从运行表里摘掉。

        顺序很重要 —— 摘早了，``get_status`` / 调度器会以为「跑完了」，
        而磁盘上的历史和 next_run 还在写。
        """
        handle.result = result
        record = result.to_dict()
        record["finished_iso"] = now_iso()
        with self._lock:
            self._history.append(record)
        self._append_history_file(snapshot.id, record)
        try:
            self._scheduler.apply_after_run(snapshot.id, result)
        except Exception as exc:  # noqa: BLE001
            self.logbus.error(
                "维护 next_run 失败：%s: %s" % (type(exc).__name__, exc), chain_id=snapshot.id
            )
        self.emit_event("run", dict(handle.to_dict(), state="finished", status=result.status))
        with self._lock:
            self._runs.pop(snapshot.id, None)
            self._progress.pop(snapshot.id, None)

    def _append_history_file(self, chain_id: str, record: dict) -> None:
        directory = cfgmod.history_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / ("%s.jsonl" % chain_id)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            self.logbus.warn("写运行历史失败：%s" % exc, chain_id=chain_id)

    def stop_chain(self, key: str) -> bool:
        """请求停止一条正在跑的链。返回有没有找到在跑的。"""
        chain = self._resolve_chain(key)
        with self._lock:
            handle = self._runs.get(chain.id)
        if handle is None:
            return False
        handle.stop_event.set()
        self.logbus.info("已请求停止 %s" % chain.label, chain_id=chain.id)
        return True

    # ================================================================== 查找

    def _resolve_chain(self, key: str) -> Chain:
        def _lookup() -> Optional[Chain]:
            with self._lock:
                hit = self._chains.get(key)
                if hit is not None:
                    return hit
                named = [c for c in self._chains.values() if c.name == key]
                if len(named) == 1:
                    return named[0]
                if len(named) > 1:
                    raise CommandError(
                        "ambiguous_chain",
                        "叫 %r 的链有 %d 条，请改用 id：%s"
                        % (key, len(named), ", ".join(c.id for c in named)),
                    )
            return None

        hit = _lookup()
        if hit is not None:
            return hit
        self.refresh_chains(force=True)  # 可能是刚写进磁盘的新链
        hit = _lookup()
        if hit is not None:
            return hit
        raise CommandError("chain_not_found", "找不到任务链：%s" % key)

    @staticmethod
    def _chain_brief(chain: Chain) -> dict:
        return {
            "id": chain.id,
            "name": chain.name,
            "kind": chain.kind,
            "enabled": chain.enabled,
            "next_run": chain.next_run,
            "schedule": chain.schedule.to_dict(),
            "task_count": len(chain.tasks),
            "node_count": sum(len(t.nodes) for t in chain.tasks),
            "updated_at": chain.updated_at,
        }

    # ================================================================== 命令

    def handle(self, cmd: str, args: Optional[dict] = None,
               source: Optional[dict] = None) -> Any:
        """统一命令入口。未知命令 / 未知参数 / 缺必填 / 类型不对都抛 ``CommandError``。"""
        entry = self._COMMANDS.get(cmd)
        if entry is None:
            raise CommandError("unknown_command", "未知命令：%s" % cmd)
        method_name, allowed = entry
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise CommandError("bad_args", "args 应该是对象")
        unknown = [k for k in args if k not in allowed]
        if unknown:
            raise CommandError(
                "bad_args",
                "命令 %s 不接受这些参数：%s（可接受：%s）"
                % (cmd, ", ".join(sorted(unknown)), ", ".join(allowed) or "无"),
            )
        for name in self._REQUIRED_ARGS.get(cmd, ()):
            if args.get(name) is None:
                raise CommandError(
                    "bad_args",
                    "命令 %s 缺少必填参数：%s（可接受：%s）"
                    % (cmd, name, ", ".join(allowed) or "无"),
                )
        for name in sorted(args):
            # 个别命令的参数名和别的命令撞了类型（chain：tail_log 里是字符串，
            # 写命令里是整份 JSON 对象），按命令覆盖。
            want = ARG_TYPES_BY_CMD.get(cmd, {}).get(name, self._ARG_TYPES.get(name))
            if want is None:
                continue
            value = args[name]
            if value is None:
                continue  # 显式 None = 「不给」，交给处理方法自己判
            if want is int and isinstance(value, bool):
                ok = False
            else:
                ok = isinstance(value, want)
            if not ok:
                raise CommandError(
                    "bad_args",
                    "命令 %s 的参数 %s 应该是 %s，实际是 %s（%r）"
                    % (cmd, name, want.__name__, type(value).__name__, value),
                )
        if cmd in WRITE_COMMANDS and not self._writes_allowed():
            raise CommandError(
                "write_disabled",
                "后端配置 ipc.allow_write=false（只读模式），不接受命令 %s" % cmd,
            )
        if source:
            ref = args.get("key")
            if ref is None and isinstance(args.get("chain"), dict):
                ref = args["chain"].get("id")
            peer = source.get("peer_pid")
            self.logbus.info(
                "命令 %s 来自 pid=%s user=%s%s"
                % (cmd, source.get("pid", "?"), source.get("user", "?"),
                   (" 实际对端 pid=%s" % peer) if peer else ""),
                chain_id=str(ref or ""),
            )
        return getattr(self, method_name)(**args)

    # ------------------------------------------------------------------ 各命令

    def _cmd_ping(self) -> dict:
        return {
            "app": "Aris",
            "version": APP_VERSION,
            "proto": PROTO_VERSION,
            "schema": SCHEMA_VERSION,
            "pid": _pid(),
        }

    def _cmd_list_chains(self, kind: Optional[str] = None) -> List[dict]:
        out = []
        for chain in self.iter_chains():
            if kind and chain.kind != kind:
                continue
            brief = self._chain_brief(chain)
            with self._lock:
                brief["running"] = chain.id in self._runs
            out.append(brief)
        out.sort(key=lambda d: (d["kind"] != "normal", d["name"]))
        return out

    def _cmd_get_chain(self, key: str) -> dict:
        chain = self._resolve_chain(key)
        data = chain.to_dict()
        with self._lock:
            handle = self._runs.get(chain.id)
        data["running"] = handle.to_dict() if handle else None
        return data

    def _cmd_run_chain(self, key: str, task: Optional[str] = None,
                       node: Optional[str] = None, trigger: str = "cli") -> dict:
        return self.start_run(key, start_task=task, start_node=node, trigger=trigger)

    def _cmd_stop_chain(self, key: str) -> dict:
        return {"stopped": self.stop_chain(key)}

    def _cmd_get_status(self, key: Optional[str] = None) -> dict:
        with self._lock:
            running = [h.to_dict() for h in self._runs.values()]
            limit = int(self.config.get("general.max_parallel", 2))
        # **锁内拷贝**再遍历 —— 持着引用在锁外遍历 `.values()` 会被
        # 并发的 save_chain / delete_chain 改 dict，抛
        # ``RuntimeError: dictionary changed size during iteration``。
        chains = self.iter_chains()
        if key is None:
            return {
                "running": running,
                "running_count": len(running),
                "max_parallel": limit,
                "chain_count": len(chains),
                "temp_chain_count": sum(1 for c in chains if c.is_temp),
                "uptime": (time.time() - self._started_at) if self._started_at else 0.0,
            }
        chain = self._resolve_chain(key)
        with self._lock:
            handle = self._runs.get(chain.id)
            progress = self._progress.get(chain.id)
        return {
            "chain": self._chain_brief(chain),
            "running": handle.to_dict() if handle else None,
            "progress": progress,
        }

    def _cmd_tail_log(self, n: int = 200, chain: Optional[str] = None,
                      task: Optional[str] = None, node: Optional[str] = None,
                      level: Optional[str] = None) -> List[dict]:
        chain_id = None
        if chain:
            chain_id = self._resolve_chain(chain).id
        try:
            records = self.logbus.tail(
                n=n, chain_id=chain_id, task_id=task, node_id=node, level=level
            )
        except ValueError as exc:
            # 未知 level 不能静默退化成「不过滤」—— 那是调用方的参数错，不是内部错。
            raise CommandError("bad_args", str(exc)) from exc
        return [r.to_dict() for r in records]

    def _cmd_get_history(self, key: Optional[str] = None, limit: int = 50) -> List[dict]:
        chain_id = self._resolve_chain(key).id if key else None
        with self._lock:
            items = list(self._history)
        if chain_id:
            items = [r for r in items if r.get("chain_id") == chain_id]
        items.reverse()
        return items[: max(0, int(limit))]

    def _cmd_reload(self) -> dict:
        changed = self.refresh_chains(force=True)
        return {"reloaded": changed, "chain_count": len(self.iter_chains())}

    def _cmd_shutdown(self) -> dict:
        self.request_shutdown()
        return {"ok": True}


def _pid() -> int:
    import os

    return os.getpid()
