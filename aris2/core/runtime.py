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
from ..errors import CommandError
from ..logbus import LogBus, LogRecord
from ..models import Chain, iso_to_ts, new_id, now_iso
from ..store import ChainStore
from ..version import APP_VERSION, PROTO_VERSION, SCHEMA_VERSION
from .executor import CHAIN_FAILED, ChainResult, ChainRunner, plan_tasks
from .scheduler import Scheduler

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
    """把日志按天追加到 ``data/logs/aris-YYYYMMDD.log``。"""

    def __init__(self, directory: Path):
        self._dir = Path(directory)
        self._lock = threading.Lock()
        self._day = ""
        self._path: Optional[Path] = None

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
        with self._lock:
            try:
                if day != self._day or self._path is None:
                    self._dir.mkdir(parents=True, exist_ok=True)
                    self._day = day
                    self._path = self._dir / ("aris-%s.log" % day)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError:
                pass  # 落盘失败不该影响运行；ring buffer 里还有


class Runtime:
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
            self.logbus.set_sink(_FileSink(cfgmod.logs_dir()))

        self._lock = threading.RLock()
        self._chains: Dict[str, Chain] = {}
        self._runs: Dict[str, RunHandle] = {}
        self._progress: Dict[str, dict] = {}
        self._history: Deque[dict] = deque(maxlen=HISTORY_KEEP)
        self._subs: List[Subscriber] = []
        self._sig: Optional[tuple] = None
        self._stop = threading.Event()
        self._shutdown = threading.Event()
        self._started_at = 0.0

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
        """目录变了就重新加载。返回有没有重新加载。"""
        sig = self.store.scan_signature()
        with self._lock:
            if not force and sig == self._sig:
                return False
        chains, errors = self.store.load_all()
        with self._lock:
            self._chains = chains
            self._sig = sig
        for err in errors:
            self.logbus.error(err)
        self.logbus.info("链列表已刷新：%d 条" % len(chains))
        return True

    def iter_chains(self) -> List[Chain]:
        with self._lock:
            return list(self._chains.values())

    # ================================================================== ChainBridge

    def save_chain(self, chain: Chain) -> None:
        self.store.save(chain)
        with self._lock:
            self._chains[chain.id] = chain.snapshot()
            self._sig = self.store.scan_signature()

    def delete_chain(self, chain_id: str) -> bool:
        ok = self.store.delete(chain_id)
        if ok:
            with self._lock:
                self._chains.pop(chain_id, None)
                self._sig = self.store.scan_signature()
        return ok

    def get_chain(self, chain_id: str) -> Optional[Chain]:
        with self._lock:
            hit = self._chains.get(chain_id)
        if hit is not None:
            return hit
        try:
            return self.store.load(chain_id)
        except Exception:  # noqa: BLE001 —— 找不到 / 坏文件都当没有
            return None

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
            except Exception:  # noqa: BLE001
                pass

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

        # 受理阶段校验：链存在、任务/节点存在、节点已暴露
        plan_tasks(snapshot, start_task, start_node)

        run_id = new_id()
        stop_event = threading.Event()
        handle = RunHandle(
            chain_id=chain.id,
            chain_name=chain.label,
            run_id=run_id,
            trigger=trigger,
            started=time.time(),
            stop_event=stop_event,
        )
        thread = threading.Thread(
            target=self._run_thread,
            args=(snapshot, handle, start_task, start_node),
            name="aris-run",
            daemon=True,
        )
        handle.thread = thread
        with self._lock:
            self._runs[chain.id] = handle
        self.emit_event("run", dict(handle.to_dict(), state="started"))
        thread.start()
        return handle.to_dict()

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
        """统一命令入口。未知命令 / 未知参数都抛 ``CommandError``。"""
        entry = self._COMMANDS.get(cmd)
        if entry is None:
            raise CommandError("unknown_command", "未知命令：%s" % cmd)
        method_name, allowed = entry
        args = args or {}
        unknown = [k for k in args if k not in allowed]
        if unknown:
            raise CommandError(
                "bad_args",
                "命令 %s 不接受这些参数：%s（可接受：%s）"
                % (cmd, ", ".join(sorted(unknown)), ", ".join(allowed) or "无"),
            )
        if source:
            self.logbus.info(
                "命令 %s 来自 pid=%s user=%s" % (cmd, source.get("pid", "?"), source.get("user", "?")),
                chain_id=str(args.get("key", "")) if "key" in args else "",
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
            chains = self._chains
        if key is None:
            return {
                "running": running,
                "running_count": len(running),
                "max_parallel": limit,
                "chain_count": len(chains),
                "temp_chain_count": sum(1 for c in chains.values() if c.is_temp),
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
        return [
            r.to_dict()
            for r in self.logbus.tail(
                n=n, chain_id=chain_id, task_id=task, node_id=node, level=level
            )
        ]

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
