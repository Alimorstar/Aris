"""定时与轮询刷新。

## next_run 是权威

链文件里的 ``next_run`` 字段说了算，调度器只认它。计算规则：

| mode | 怎么算 |
| --- | --- |
| ``manual`` | 不排（``None``） |
| ``once`` | ``schedule.at``；已经过去了就不再排 |
| ``daily`` | ``times`` 里下一个还没到的时刻；今天都过了就取明天最早那个 |
| ``interval`` | ``基准时间 + every_hours`` |

**节点调过 ``chain.set_next_run()`` 就不覆盖它** —— 这是 doc/14 v0.3 决策 33 的核心：
「条件不满足就不排下一次」，1.0 的「完成后固定间隔」做不到这个。

## 3 秒轮询（决策 31）

独立线程，每 ``poll_seconds`` 扫一次 ``ChainStore.scan_signature()``（文件名 + mtime + size），
变了才重新加载。**只影响还没开始的链** —— 正在跑的用内存快照。

## 并发

- ``general.max_parallel``：同时最多跑几条链，超限这一轮跳过（记 debug，不刷屏）。
- **同一条链永远不并发**。
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any, Optional, Set

from ..errors import ChainNotFound, CommandError
from ..models import (
    MODE_DAILY,
    MODE_INTERVAL,
    MODE_MANUAL,
    MODE_ONCE,
    Chain,
    Schedule,
    iso_to_ts,
    ts_to_iso,
)


def compute_next_run(
    schedule: Schedule,
    now: float,
    base: Optional[float] = None,
) -> Optional[str]:
    """按 schedule 算下次运行时间（ISO 字符串），不排就返回 ``None``。

    ``base`` 是 ``interval`` 模式的基准时间（一般是本次运行的开始时间）；
    不给就用 ``now``。
    """
    mode = schedule.mode

    if mode == MODE_MANUAL:
        return None

    if mode == MODE_ONCE:
        if not schedule.at:
            return None
        try:
            at = iso_to_ts(schedule.at)
        except Exception:  # noqa: BLE001 —— 坏时间不该让调度线程崩
            return None
        return schedule.at if at > now else None

    if mode == MODE_INTERVAL:
        if schedule.every_hours <= 0:
            return None
        start = base if base is not None else now
        return ts_to_iso(start + schedule.every_hours * 3600.0)

    if mode == MODE_DAILY:
        if not schedule.times:
            return None
        local_now = datetime.fromtimestamp(now)
        candidates = []
        for item in schedule.times:
            try:
                hour, minute = item.split(":")
                candidates.append((int(hour), int(minute)))
            except (ValueError, AttributeError):
                continue
        if not candidates:
            return None
        candidates.sort()
        for hour, minute in candidates:
            candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate.timestamp() > now:
                return candidate.strftime("%Y-%m-%dT%H:%M:%S")
        # 今天都过了 → 明天最早那个
        hour, minute = candidates[0]
        tomorrow = (local_now + timedelta(days=1)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        return tomorrow.strftime("%Y-%m-%dT%H:%M:%S")

    return None


class Scheduler:
    """调度线程：轮询刷新 + 到点派发。"""

    def __init__(self, runtime: Any, poll_seconds: float = 3.0):
        self._rt = runtime
        self._poll = max(0.2, float(poll_seconds))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        #: 已经因为 ``next_run`` 非法警告过的链 id —— 每条链只 warn 一次，
        #: 否则坏链会每 3 秒刷一条把日志刷爆。
        self._bad_next_run: Set[str] = set()

    # ------------------------------------------------------------------ 生命周期

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="aris-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive():
            th.join(timeout=max(1.0, self._poll * 2))

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 —— 调度线程不能死
                self._rt.logbus.error("调度器出错：%s: %s" % (type(exc).__name__, exc))
            self._stop.wait(self._poll)

    # ------------------------------------------------------------------ 一轮

    def tick(self) -> int:
        """扫一遍，返回这一轮到点的链数量。"""
        now = time.time()
        self._rt.refresh_chains()

        due = []
        for chain in self._rt.iter_chains():
            if not chain.enabled or not chain.next_run:
                continue
            try:
                at = iso_to_ts(chain.next_run)
            except Exception:  # noqa: BLE001 —— 兜底：正常情况加载/保存时就被校验拦下了
                # 坏链只 warn 一次：不记的话每 3 秒一条，日志会被刷爆。
                if chain.id not in self._bad_next_run:
                    self._bad_next_run.add(chain.id)
                    self._rt.logbus.warn(
                        "链 %s 的 next_run 不是合法时间：%r（已跳过，之后不再重复报）"
                        % (chain.label, chain.next_run),
                        chain_id=chain.id,
                    )
                continue
            if at <= now:
                due.append(chain)

        for chain in due:
            try:
                self._rt.start_run(chain.id, trigger="schedule")
            except CommandError as exc:
                # 已在跑 / 超过并发上限 —— 正常情况，记 debug 不刷屏
                self._rt.logbus.debug(
                    "调度跳过 %s：%s" % (chain.label, exc.message), chain_id=chain.id
                )
        return len(due)

    # ------------------------------------------------------------------ next_run 维护

    def ensure_next_run(self, chain: Chain, now: Optional[float] = None) -> bool:
        """链没有 next_run 且不是 manual → 按 mode 算一个并写回。返回有没有改。

        走 ``patch_chain``（锁内原子读改写）：``chain`` 是调用方手里的快照，
        直接改它再整份写回，会把「拿到快照之后」别人保存的内容静默回滚。
        """
        if chain.next_run is not None:
            return False
        if chain.schedule.mode == MODE_MANUAL:
            return False
        nxt = compute_next_run(chain.schedule, now if now is not None else time.time())
        if nxt is None:
            return False
        changed = []

        def _apply(current: Chain) -> bool:
            if current.next_run is not None:
                return False  # 期间别人已经补上了，别覆盖
            current.next_run = nxt
            changed.append(True)
            return True

        self._rt.patch_chain(chain.id, _apply)
        return bool(changed)

    def apply_after_run(self, chain_id: str, result: Any) -> None:
        """一次运行结束后维护 next_run。

        节点调过 ``chain.set_next_run()`` 就尊重它（决策 33）；否则按 mode 算。

        **整段在锁内读改写**：以前是「锁外 ``store.load`` → 算 → ``save_chain`` 整份写回」，
        前端正好在这中间保存的话，链会被静默回滚成旧内容、而 ``rev`` 照样 +1
        （前端下次 ``expected_rev`` 通过，完全察觉不到）—— 外部审查复现过。
        """
        if getattr(result, "next_run_touched", False):
            return  # 节点显式指定了，不覆盖

        def _apply(chain: Chain) -> bool:
            nxt = compute_next_run(
                chain.schedule,
                time.time(),
                base=getattr(result, "started", None),
            )
            if chain.next_run == nxt:
                return False
            chain.next_run = nxt
            return True

        # 链已经不在磁盘上（被删了）→ patch_chain 返回 None，什么都不写。
        self._rt.patch_chain(chain_id, _apply)
