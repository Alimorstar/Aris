"""日志落盘：把日志按天追加到 ``data/logs/aris-YYYYMMDD.log``。

从 ``core/runtime.py`` 拆出来的（那个文件已经贴近 32 KB 提醒线，doc/16 1.1）。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional

from ..logbus import LogBus, LogRecord


class FileSink:
    """按天切分的日志文件 sink。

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


__all__ = ["FileSink"]
