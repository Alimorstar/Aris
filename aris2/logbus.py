"""日志总线：环形缓冲 + 订阅回调。

设计要点：
  - 日志**按任务分配**：每条记录带 chain_id / task_id / node_id / run_id，
    界面和 MCP 按任务分组展示（doc/14 v0.2 决策 21）。
  - 内存环形缓冲给 `tail_log` 用；要不要落盘由调用方通过 `sink` 回调决定
    （保持本模块与文件 IO 解耦）。
  - 订阅回调**不许把 emit 搞崩**：回调抛异常只记一次 stderr，不重复刷屏。
  - 线程安全：emit / tail / subscribe 都可能来自不同线程。
"""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, List, Optional, Set

LEVELS = ("debug", "info", "warn", "error")
_RANK = {name: i for i, name in enumerate(LEVELS)}

#: 订阅回调签名：收到一条记录
Subscriber = Callable[["LogRecord"], None]


@dataclass(frozen=True)
class LogRecord:
    """一条日志。字段只增不删。"""

    ts: float
    level: str
    msg: str
    chain_id: str = ""
    task_id: str = ""
    node_id: str = ""
    run_id: str = ""

    def to_dict(self) -> dict:
        return {
            "ts": self.ts,
            "level": self.level,
            "msg": self.msg,
            "chain_id": self.chain_id,
            "task_id": self.task_id,
            "node_id": self.node_id,
            "run_id": self.run_id,
        }


class LogBus:
    """日志总线。"""

    def __init__(
        self,
        ring_size: int = 5000,
        level: str = "info",
        sink: Optional[Subscriber] = None,
    ):
        if level not in _RANK:
            level = "info"
        self._lock = threading.RLock()
        self._buf: Deque[LogRecord] = deque(maxlen=max(1, int(ring_size)))
        self._subs: List[Subscriber] = []
        self._broken: Set[int] = set()
        self._level = level
        self._sink = sink

    # ------------------------------------------------------------------ 配置

    def set_level(self, level: str) -> None:
        if level not in _RANK:
            raise ValueError("未知日志级别：%s（可选 %s）" % (level, "/".join(LEVELS)))
        with self._lock:
            self._level = level

    @property
    def level(self) -> str:
        with self._lock:
            return self._level

    def set_sink(self, sink: Optional[Subscriber]) -> None:
        """设置落盘回调（传 None 取消）。"""
        with self._lock:
            self._sink = sink

    # ------------------------------------------------------------------ 写

    def emit(
        self,
        level: str,
        msg: str,
        chain_id: str = "",
        task_id: str = "",
        node_id: str = "",
        run_id: str = "",
    ) -> Optional[LogRecord]:
        """写一条日志。低于当前级别直接丢弃，返回 None。"""
        rank = _RANK.get(level)
        if rank is None:
            level = "info"
            rank = _RANK["info"]
        with self._lock:
            if rank < _RANK[self._level]:
                return None
            rec = LogRecord(
                ts=time.time(),
                level=level,
                msg=str(msg),
                chain_id=chain_id,
                task_id=task_id,
                node_id=node_id,
                run_id=run_id,
            )
            self._buf.append(rec)
            subs = list(self._subs)
            sink = self._sink

        if sink is not None:
            self._safe_call(sink, rec)
        for cb in subs:
            self._safe_call(cb, rec)
        return rec

    def debug(self, msg: str, **ids: str) -> Optional[LogRecord]:
        return self.emit("debug", msg, **ids)

    def info(self, msg: str, **ids: str) -> Optional[LogRecord]:
        return self.emit("info", msg, **ids)

    def warn(self, msg: str, **ids: str) -> Optional[LogRecord]:
        return self.emit("warn", msg, **ids)

    def error(self, msg: str, **ids: str) -> Optional[LogRecord]:
        return self.emit("error", msg, **ids)

    def _safe_call(self, cb: Subscriber, rec: LogRecord) -> None:
        """调回调，异常不外泄。同一回调只报一次错，避免刷屏。"""
        try:
            cb(rec)
        except Exception as exc:  # noqa: BLE001 —— 订阅者的问题不该影响主流程
            key = id(cb)
            with self._lock:
                first = key not in self._broken
                self._broken.add(key)
            if first:
                sys.stderr.write(
                    "[logbus] 订阅回调出错（之后不再重复报）：%s: %s\n"
                    % (type(exc).__name__, exc)
                )

    # ------------------------------------------------------------------ 订阅

    def subscribe(self, cb: Subscriber) -> Callable[[], None]:
        """订阅。返回取消订阅的函数。"""
        with self._lock:
            self._subs.append(cb)

        def _cancel() -> None:
            with self._lock:
                try:
                    self._subs.remove(cb)
                except ValueError:
                    pass

        return _cancel

    # ------------------------------------------------------------------ 读

    def tail(
        self,
        n: int = 200,
        chain_id: Optional[str] = None,
        task_id: Optional[str] = None,
        node_id: Optional[str] = None,
        run_id: Optional[str] = None,
        level: Optional[str] = None,
    ) -> List[LogRecord]:
        """取最近 n 条，可按链 / 任务 / 节点 / 运行 / 级别过滤。

        ``level`` 给了就必须是 ``debug`` / ``info`` / ``warn`` / ``error`` 之一 ——
        未知级别**抛 ValueError**，不能静默退化成「不过滤」（那会把 debug 一起返回，
        调用方以为过滤生效了）。
        """
        want_rank: Optional[int] = None
        if level is not None:
            want_rank = _RANK.get(level)
            if want_rank is None:
                raise ValueError(
                    "未知的日志级别：%r（只能是 %s）" % (level, "/".join(LEVELS))
                )
        limit = max(0, int(n))
        if limit == 0:
            return []
        with self._lock:
            items = list(self._buf)
        out: List[LogRecord] = []
        for rec in reversed(items):
            if chain_id is not None and rec.chain_id != chain_id:
                continue
            if task_id is not None and rec.task_id != task_id:
                continue
            if node_id is not None and rec.node_id != node_id:
                continue
            if run_id is not None and rec.run_id != run_id:
                continue
            if want_rank is not None and _RANK.get(rec.level, 0) < want_rank:
                continue
            out.append(rec)
            if len(out) >= limit:
                break
        out.reverse()
        return out

    def clear(self, chain_id: Optional[str] = None) -> int:
        """清缓冲。给了 chain_id 只清那条链的。返回清掉多少条。"""
        with self._lock:
            if chain_id is None:
                count = len(self._buf)
                self._buf.clear()
                return count
            keep = [r for r in self._buf if r.chain_id != chain_id]
            count = len(self._buf) - len(keep)
            self._buf.clear()
            self._buf.extend(keep)
            return count

    def size(self) -> int:
        with self._lock:
            return len(self._buf)
