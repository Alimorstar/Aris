"""阶段 3 自测：调度器 + 后端运行时。

覆盖蓝图 5.3 的验收项：next_run 四种 mode 的计算、3 秒轮询能感知新增/修改/删除、
max_parallel 生效、同链不并发、run_chain 受理阶段查链与校验、事件推送、
运行历史、命令分发的错误处理。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from aris2 import config as cfgmod
from aris2.config import Config
from aris2.core.chain_api import ChainApi
from aris2.core.runtime import Runtime, _FileSink
from aris2.core.scheduler import Scheduler, compute_next_run
from aris2.errors import CommandError, SchemaError, ValidationError
from aris2.logbus import LogBus, LogRecord
from aris2.models import (
    KIND_TEMP,
    MODE_DAILY,
    MODE_INTERVAL,
    MODE_MANUAL,
    MODE_ONCE,
    Chain,
    Node,
    Schedule,
    Task,
    iso_to_ts,
    ts_to_iso,
)
from aris2.store import ChainStore
from helpers import chain, node, task


# --------------------------------------------------------------------------- 夹具

class RuntimeCase(unittest.TestCase):
    """每个用例一个独立的临时数据目录 + 一个后端。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": self._td.name})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cfg = Config.load()
        self.rt = Runtime(self.cfg)
        self.addCleanup(self.rt.stop)
        self.events = []
        self.rt.subscribe(lambda name, data: self.events.append((name, data)))

    # ------------------------------------------------------------------ 工具

    def put(self, c: Chain) -> Chain:
        """把链写进后端（磁盘 + 缓存）。"""
        self.rt.save_chain(c)
        return c

    def wait_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.rt._lock:
                if not self.rt._runs:
                    return True
            time.sleep(0.02)
        return False

    def event_names(self):
        return [name for name, _ in self.events]


def slow_chain(cid="chain-1", name="慢链", seconds=0.4, **kw):
    return chain([task("t1", [node("n1", "import time\ntime.sleep(%s)" % seconds)])],
                 id=cid, name=name, **kw)


# --------------------------------------------------------------------------- next_run 计算

class ComputeNextRunTest(unittest.TestCase):

    def test_manual_never_schedules(self):
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_MANUAL), time.time()))

    def test_once_in_future(self):
        at = "2030-01-01T08:00:00"
        self.assertEqual(compute_next_run(Schedule(mode=MODE_ONCE, at=at), time.time()), at)

    def test_once_in_past_not_rescheduled(self):
        at = "2000-01-01T08:00:00"
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_ONCE, at=at), time.time()))

    def test_once_without_at(self):
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_ONCE), time.time()))

    def test_once_bad_at(self):
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_ONCE, at="某天"), time.time()))

    def test_interval_from_now(self):
        now = time.time()
        got = compute_next_run(Schedule(mode=MODE_INTERVAL, every_hours=20), now)
        self.assertAlmostEqual(iso_to_ts(got), now + 20 * 3600, delta=2)

    def test_interval_from_base(self):
        base = time.time() - 3600
        got = compute_next_run(Schedule(mode=MODE_INTERVAL, every_hours=2), time.time(), base=base)
        self.assertAlmostEqual(iso_to_ts(got), base + 2 * 3600, delta=2)

    def test_interval_zero_hours(self):
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_INTERVAL, every_hours=0), time.time()))

    def test_daily_later_today(self):
        now = datetime(2026, 12, 4, 10, 0, 0).timestamp()
        got = compute_next_run(
            Schedule(mode=MODE_DAILY, times=["08:00", "20:30"]), now
        )
        self.assertEqual(got, "2026-12-04T20:30:00")

    def test_daily_rolls_to_tomorrow(self):
        now = datetime(2026, 12, 4, 23, 0, 0).timestamp()
        got = compute_next_run(
            Schedule(mode=MODE_DAILY, times=["08:00", "20:30"]), now
        )
        self.assertEqual(got, "2026-12-05T08:00:00")

    def test_daily_skips_exact_now(self):
        now = datetime(2026, 12, 4, 8, 0, 0).timestamp()
        got = compute_next_run(Schedule(mode=MODE_DAILY, times=["08:00"]), now)
        self.assertEqual(got, "2026-12-05T08:00:00")

    def test_daily_no_times(self):
        self.assertIsNone(compute_next_run(Schedule(mode=MODE_DAILY), time.time()))

    def test_daily_bad_entry_ignored(self):
        now = datetime(2026, 12, 4, 10, 0, 0).timestamp()
        got = compute_next_run(Schedule(mode=MODE_DAILY, times=["乱写", "20:00"]), now)
        self.assertEqual(got, "2026-12-04T20:00:00")

    def test_unknown_mode(self):
        self.assertIsNone(compute_next_run(Schedule(mode="每周"), time.time()))


# --------------------------------------------------------------------------- 轮询刷新

class RefreshTest(RuntimeCase):

    def test_initial_load(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.assertEqual(len(self.rt.iter_chains()), 1)

    def test_refresh_detects_new_file(self):
        self.assertEqual(self.rt.iter_chains(), [])
        self.rt.refresh_chains(force=True)
        self.assertFalse(self.rt.refresh_chains())  # 没变化

        path = cfgmod.chains_dir() / "c2.json"
        path.write_text(json.dumps(chain([task("t1", [node("n1")])],
                                         id="c2", name="乙").to_dict()), encoding="utf-8")
        self.assertTrue(self.rt.refresh_chains())
        self.assertEqual([c.id for c in self.rt.iter_chains()], ["c2"])
        self.assertFalse(self.rt.refresh_chains())

    def test_refresh_detects_modification(self):
        c = self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.rt.refresh_chains(force=True)
        c.name = "改名了"
        path = cfgmod.chains_dir() / "c1.json"
        path.write_text(json.dumps(c.to_dict()), encoding="utf-8")
        self.assertTrue(self.rt.refresh_chains())
        self.assertEqual(self.rt.iter_chains()[0].name, "改名了")

    def test_refresh_detects_deletion(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.rt.refresh_chains(force=True)
        (cfgmod.chains_dir() / "c1.json").unlink()
        self.assertTrue(self.rt.refresh_chains())
        self.assertEqual(self.rt.iter_chains(), [])

    def test_bad_file_logged_not_fatal(self):
        (cfgmod.chains_dir() / "broken.json").write_text("{ 坏了", encoding="utf-8")
        self.rt.refresh_chains(force=True)
        self.assertEqual(self.rt.iter_chains(), [])
        self.assertTrue(any("不是合法 JSON" in r.msg for r in self.rt.logbus.tail(n=999)))

    def test_reload_command(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        got = self.rt.handle("reload")
        self.assertTrue(got["reloaded"])
        self.assertEqual(got["chain_count"], 1)


# --------------------------------------------------------------------------- 调度派发

class SchedulerTickTest(RuntimeCase):

    def test_due_chain_dispatched(self):
        c = self.put(chain([task("t1", [node("n1", "log.info('跑了')")])],
                           id="c1", name="甲"))
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)

        sched = Scheduler(self.rt, poll_seconds=0.2)
        self.assertEqual(sched.tick(), 1)
        self.assertTrue(self.wait_idle())
        self.assertTrue(any("跑了" in r.msg for r in self.rt.logbus.tail(n=999)))

    def test_future_chain_not_dispatched(self):
        c = self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        c.next_run = ts_to_iso(time.time() + 3600)
        self.rt.save_chain(c)
        self.assertEqual(Scheduler(self.rt).tick(), 0)

    def test_disabled_chain_not_dispatched(self):
        c = self.put(chain([task("t1", [node("n1")])], id="c1", name="甲", enabled=False))
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)
        self.assertEqual(Scheduler(self.rt).tick(), 0)

    def test_manual_chain_without_next_run_not_dispatched(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.assertEqual(Scheduler(self.rt).tick(), 0)

    def test_bad_next_run_file_rejected_at_load_scheduler_survives(self):
        """坏 next_run 在加载阶段就被拦下并记错误，调度器不会因此崩。"""
        good = self.put(chain([task("t1", [node("n1")])], id="c1", name="好的"))
        bad = chain([task("t2", [node("n2")])], id="c2", name="坏的")
        bad.next_run = "明天再说"
        (cfgmod.chains_dir() / "c2.json").write_text(
            json.dumps(bad.to_dict()), encoding="utf-8"
        )

        self.rt.refresh_chains(force=True)
        self.assertEqual([c.id for c in self.rt.iter_chains()], ["c1"])
        self.assertTrue(any("时间格式不对" in r.msg for r in self.rt.logbus.tail(n=999)))
        # 调度器照常工作，好的那条链还能被派发
        good.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(good)
        self.assertEqual(Scheduler(self.rt).tick(), 1)
        self.assertTrue(self.wait_idle())

    def test_next_run_recomputed_after_run(self):
        c = self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        c.schedule = Schedule(mode=MODE_INTERVAL, every_hours=1)
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)

        Scheduler(self.rt).tick()
        self.assertTrue(self.wait_idle())

        after = self.rt.get_chain("c1")
        self.assertIsNotNone(after.next_run)
        self.assertGreater(iso_to_ts(after.next_run), time.time())

    def test_once_mode_not_rescheduled(self):
        c = self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        c.schedule = Schedule(mode=MODE_ONCE, at=ts_to_iso(time.time() - 10))
        c.next_run = c.schedule.at
        self.rt.save_chain(c)

        Scheduler(self.rt).tick()
        self.assertTrue(self.wait_idle())
        self.assertIsNone(self.rt.get_chain("c1").next_run)

    def test_node_requested_next_run_respected(self):
        c = self.put(chain([task("t1", [
            node("n1", "chain.set_next_run('2030-01-01T00:00:00')"),
        ])], id="c1", name="甲"))
        c.schedule = Schedule(mode=MODE_INTERVAL, every_hours=1)
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)

        Scheduler(self.rt).tick()
        self.assertTrue(self.wait_idle())
        self.assertEqual(self.rt.get_chain("c1").next_run, "2030-01-01T00:00:00")

    def test_node_explicit_none_respected(self):
        """节点显式设成「不排」→ 调度器不能自作主张再排一次。"""
        c = self.put(chain([task("t1", [
            node("n1", "chain.set_next_run(None)"),
        ])], id="c1", name="甲"))
        c.schedule = Schedule(mode=MODE_INTERVAL, every_hours=1)
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)

        Scheduler(self.rt).tick()
        self.assertTrue(self.wait_idle())
        self.assertIsNone(self.rt.get_chain("c1").next_run)

    def test_ensure_next_run(self):
        c = self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        c.schedule = Schedule(mode=MODE_DAILY, times=["03:00"])
        self.rt.save_chain(c)
        sched = Scheduler(self.rt)
        self.assertTrue(sched.ensure_next_run(c))
        self.assertIsNotNone(self.rt.get_chain("c1").next_run)
        self.assertFalse(sched.ensure_next_run(c))  # 已经有了

    def test_ensure_next_run_skips_manual(self):
        c = self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.assertFalse(Scheduler(self.rt).ensure_next_run(c))

    def test_max_parallel_enforced(self):
        self.cfg.set("general.max_parallel", 1)
        for cid, name in (("c1", "甲"), ("c2", "乙")):
            c = self.put(slow_chain(cid=cid, name=name))
            c.next_run = ts_to_iso(time.time() - 10)
            self.rt.save_chain(c)

        sched = Scheduler(self.rt)
        self.assertEqual(sched.tick(), 2)  # 两条都到点了
        self.assertTrue(self.wait_idle(timeout=8))
        # 但同一时刻只跑了一条（另一条因为超限被跳过）
        hist = self.rt.handle("get_history", {"limit": 10})
        self.assertEqual(len(hist), 1)

    def test_same_chain_not_concurrent(self):
        c = self.put(slow_chain(cid="c1", name="甲"))
        c.next_run = ts_to_iso(time.time() - 10)
        self.rt.save_chain(c)

        self.rt.start_run("c1", trigger="cli")
        with self.assertRaises(CommandError) as ctx:
            self.rt.start_run("c1", trigger="cli")
        self.assertEqual(ctx.exception.code, "already_running")
        self.assertTrue(self.wait_idle(timeout=8))


# --------------------------------------------------------------------------- 受理与命令

class CommandTest(RuntimeCase):

    def test_run_chain_unknown_raises(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "没有这条"})
        self.assertEqual(ctx.exception.code, "chain_not_found")

    def test_run_chain_rejects_unexposed_node(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "node": "n1"})
        self.assertEqual(ctx.exception.code, "node_not_exposed")

    def test_run_chain_rejects_unknown_node(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "node": "没有"})
        self.assertEqual(ctx.exception.code, "node_not_found")

    def test_run_chain_by_name(self):
        self.put(chain([task("t1", [node("n1", "log.info('按名字')")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "甲"})
        self.assertTrue(self.wait_idle())
        self.assertTrue(any("按名字" in r.msg for r in self.rt.logbus.tail(n=999)))

    def test_ambiguous_chain_name(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="同名"))
        self.put(chain([task("t2", [node("n2")])], id="c2", name="同名"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "同名"})
        self.assertEqual(ctx.exception.code, "ambiguous_chain")

    def test_unknown_command(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("飞起来")
        self.assertEqual(ctx.exception.code, "unknown_command")

    def test_bad_args(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("list_chains", {"不存在的参数": 1})
        self.assertEqual(ctx.exception.code, "bad_args")

    def test_ping(self):
        got = self.rt.handle("ping")
        self.assertEqual(got["app"], "Aris")
        self.assertEqual(got["proto"], 1)
        self.assertEqual(got["schema"], 1)
        self.assertIsInstance(got["pid"], int)

    def test_list_chains_and_kind_filter(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="正常"))
        self.put(chain([task("t2", [node("n2")])], id="c2", name="临时", kind=KIND_TEMP))
        self.assertEqual(len(self.rt.handle("list_chains")), 2)
        self.assertEqual(len(self.rt.handle("list_chains", {"kind": "temp"})), 1)
        self.assertEqual(self.rt.handle("list_chains", {"kind": "temp"})[0]["name"], "临时")

    def test_list_chains_sorts_normal_first(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="zzz临时", kind=KIND_TEMP))
        self.put(chain([task("t2", [node("n2")])], id="c2", name="aaa正常"))
        got = self.rt.handle("list_chains")
        self.assertEqual([d["kind"] for d in got], ["normal", "temp"])

    def test_get_chain_structure(self):
        self.put(chain([task("t1", [node("n1", next="n2"), node("n2")])], id="c1", name="甲"))
        got = self.rt.handle("get_chain", {"key": "c1"})
        self.assertEqual(got["id"], "c1")
        self.assertEqual(got["tasks"][0]["nodes"][0]["next"], "n2")
        self.assertIsNone(got["running"])

    def test_stop_chain_when_not_running(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.assertEqual(self.rt.handle("stop_chain", {"key": "c1"}), {"stopped": False})

    def test_stop_chain_when_running(self):
        self.put(slow_chain(cid="c1", name="甲", seconds=2))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertEqual(self.rt.handle("stop_chain", {"key": "c1"}), {"stopped": True})
        self.assertTrue(self.wait_idle(timeout=8))
        hist = self.rt.handle("get_history", {"limit": 5})
        self.assertEqual(hist[0]["status"], "stopped")

    def test_get_status_overview(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.put(chain([task("t2", [node("n2")])], id="c2", name="乙", kind=KIND_TEMP))
        got = self.rt.handle("get_status")
        self.assertEqual(got["chain_count"], 2)
        self.assertEqual(got["temp_chain_count"], 1)
        self.assertEqual(got["running_count"], 0)
        self.assertEqual(got["max_parallel"], 2)

    def test_get_status_for_chain(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        got = self.rt.handle("get_status", {"key": "c1"})
        self.assertEqual(got["chain"]["id"], "c1")
        self.assertIsNone(got["running"])

    def test_tail_log_filters_by_chain_name(self):
        self.put(chain([task("t1", [node("n1", "log.info('甲的日志')")])], id="c1", name="甲"))
        self.put(chain([task("t2", [node("n2", "log.info('乙的日志')")])], id="c2", name="乙"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.rt.handle("run_chain", {"key": "c2"})
        self.assertTrue(self.wait_idle(timeout=8))

        got = self.rt.handle("tail_log", {"chain": "甲", "n": 999})
        texts = [r["msg"] for r in got]
        self.assertIn("甲的日志", texts)
        self.assertNotIn("乙的日志", texts)

    def test_history_written_to_disk(self):
        self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())

        got = self.rt.handle("get_history", {"key": "c1"})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["status"], "ok")
        self.assertEqual(got[0]["trigger"], "cli")

        path = cfgmod.history_dir() / "c1.jsonl"
        self.assertTrue(path.is_file())
        line = json.loads(path.read_text(encoding="utf-8").strip().splitlines()[0])
        self.assertEqual(line["chain_id"], "c1")

    def test_history_newest_first(self):
        self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        got = self.rt.handle("get_history", {"key": "c1", "limit": 10})
        self.assertEqual(len(got), 2)
        self.assertGreaterEqual(got[0]["started"], got[1]["started"])

    def test_shutdown_sets_flag(self):
        self.assertFalse(self.rt._shutdown.is_set())
        self.rt.handle("shutdown")
        self.assertTrue(self.rt.wait_shutdown(timeout=0.5))


# --------------------------------------------------------------------------- 事件

class EventTest(RuntimeCase):

    def test_log_events_pushed(self):
        self.put(chain([task("t1", [node("n1", "log.info('推一把')")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        logs = [d for name, d in self.events if name == "log"]
        self.assertTrue(any(r["msg"] == "推一把" for r in logs))

    def test_run_events_pushed(self):
        self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        runs = [d for name, d in self.events if name == "run"]
        self.assertEqual([r["state"] for r in runs], ["started", "finished"])
        self.assertEqual(runs[1]["status"], "ok")

    def test_status_events_pushed(self):
        self.put(chain([task("t1", [node("n1", "report('进度', '一半')")])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        status = [d for name, d in self.events if name == "status"]
        self.assertTrue(any(d["state"] == "进度" for d in status))

    def test_unsubscribe(self):
        got = []
        cancel = self.rt.subscribe(lambda name, data: got.append(name))
        self.rt.logbus.info("一")
        cancel()
        self.rt.logbus.info("二")
        self.assertEqual(len(got), 1)

    def test_broken_subscriber_does_not_break_runtime(self):
        self.rt.subscribe(lambda name, data: (_ for _ in ()).throw(RuntimeError("坏了")))
        self.rt.logbus.info("照常写")
        self.assertTrue(any(r.msg == "照常写" for r in self.rt.logbus.tail(n=999)))


# --------------------------------------------------------------------------- 节点自修改经过 runtime

class BridgeTest(RuntimeCase):

    def test_node_clone_temp_reaches_disk_and_cache(self):
        self.put(chain([task("t1", [
            node("n1", "new_id = chain.clone_as_temp(next_run='2030-01-01T00:00:00')"),
        ])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())

        temp = [c for c in self.rt.iter_chains() if c.is_temp]
        self.assertEqual(len(temp), 1)
        self.assertEqual(temp[0].next_run, "2030-01-01T00:00:00")
        self.assertTrue((cfgmod.chains_dir() / ("%s.json" % temp[0].id)).is_file())

    def test_node_delete_self_cleans_after_run(self):
        self.put(chain([task("t1", [
            node("n1", "chain.delete_self()"),
            node("n2", "log.info('还在跑')"),
        ])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self.assertTrue(any("还在跑" in r.msg for r in self.rt.logbus.tail(n=999)))
        self.assertIsNone(self.rt.get_chain("c1"))

    def test_node_update_reaches_disk(self):
        self.put(chain([task("t1", [node("n1", "chain.update(name='节点改的')")])],
                       id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self.assertEqual(self.rt.get_chain("c1").name, "节点改的")
        path = cfgmod.chains_dir() / "c1.json"
        self.assertIn("节点改的", path.read_text(encoding="utf-8"))

    def test_temp_chain_success_removed_from_cache(self):
        self.put(chain([task("t1", [node("n1", "pass")])], id="c1", name="临时", kind=KIND_TEMP))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self.assertIsNone(self.rt.get_chain("c1"))

    def test_temp_chain_failure_kept(self):
        self.put(chain([task("t1", [node("n1", "fail('失败')")])],
                       id="c1", name="临时", kind=KIND_TEMP))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self.assertIsNotNone(self.rt.get_chain("c1"))


# --------------------------------------------------------------------------- #1 update 校验失败不脏缓存

class UpdateValidationTest(RuntimeCase):
    """#1：``chain.update()`` 校验失败后，内存缓存被就地改脏且永不重载 ——
    内存与磁盘永久不一致。"""

    BAD_TASKS = (
        "[{'id': 't1', 'name': '任务', 'nodes': ["
        "{'id': 'n1', 'name': '起点', 'code': 'pass', 'next': '不存在的节点'}]}]"
    )

    def _assert_chain_still_good(self, cid="c1"):
        # 磁盘上仍是 1 个任务 / 1 个节点 / 没有坏跳转
        disk = ChainStore(cfgmod.chains_dir()).load(cid)
        self.assertEqual(len(disk.tasks), 1)
        self.assertEqual(len(disk.tasks[0].nodes), 1)
        self.assertIsNone(disk.tasks[0].nodes[0].next)
        # 内存缓存也仍是好的（不能出现「磁盘 1 个、内存坏链」）
        cached = self.rt._chains[cid]
        self.assertEqual(len(cached.tasks), 1)
        self.assertEqual(len(cached.tasks[0].nodes), 1)
        self.assertIsNone(cached.tasks[0].nodes[0].next)
        # 目录指纹没变 → refresh_chains 不会重载，所以缓存必须本来就是对的
        self.assertFalse(self.rt.refresh_chains(force=False))
        # 对外接口也必须看到好数据
        self.assertEqual(self.rt.handle("get_chain", {"key": cid})["tasks"][0]["nodes"][0]["next"],
                         None)
        self.assertEqual(len(self.rt.handle("list_chains")), 1)

    def test_chain_api_update_on_deepcopy(self):
        """ChainApi.update 必须在深拷贝上改，校验失败时缓存一个字段都不动。"""
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        api = ChainApi(self.rt, self.rt._chains["c1"].snapshot(), {})
        with self.assertRaises(ValidationError):
            api.update(tasks=[
                {"id": "t1", "name": "任务", "nodes": [
                    {"id": "n1", "name": "起点", "code": "pass", "next": "不存在的节点"}]}
            ])
        self._assert_chain_still_good()

    def test_node_bad_update_then_chain_still_runs_ok(self):
        """完整复现：节点里 update 坏数据 → 磁盘和缓存都不变 → 之后还能正常跑出 ok。"""
        flag = Path(self._td.name) / "已试过.txt"
        code = (
            "import os\n"
            "p = %r\n"
            "if not os.path.exists(p):\n"
            "    open(p, 'w').close()\n"
            "    chain.update(tasks=%s)\n"
            "log.info('节点跑完了')\n"
        ) % (str(flag), self.BAD_TASKS)
        self.put(chain([task("t1", [node("n1", code)])], id="c1", name="甲"))

        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        self._assert_chain_still_good()

        # 第二次跑：标记文件已在，不再 update → 必须正常跑完
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        hist = self.rt.handle("get_history", {"key": "c1", "limit": 5})
        self.assertEqual(hist[0]["status"], "ok")
        self.assertTrue(any("节点跑完了" in r.msg for r in self.rt.logbus.tail(n=999)))

    def test_save_chain_failure_rolls_back_cache(self):
        """磁盘写失败 → 缓存必须原封不动（磁盘写成功才更新缓存）。

        这条是「顺序不变量」的守卫：真正的用户可见故障（缓存被就地改脏）由
        ``test_chain_api_update_on_deepcopy`` / ``test_node_bad_update_then_chain_still_runs_ok``
        复现。
        """
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        sig_before = self.rt._sig
        bad = chain([task("t1", [node("n1", next="不存在的节点")])],
                    id="c1", name="坏链", validate=False)
        with self.assertRaises(ValidationError):
            self.rt.save_chain(bad)
        self.assertEqual(self.rt._chains["c1"].name, "甲")
        self.assertEqual(self.rt._sig, sig_before)
        self._assert_chain_still_good()
        # 之后正常的保存照样能用
        good = chain([task("t1", [node("n1")])], id="c1", name="改好的")
        self.rt.save_chain(good)
        self.assertEqual(self.rt.get_chain("c1").name, "改好的")

    def test_get_chain_returns_snapshot_not_cache_object(self):
        """get_chain 给快照 —— 调用方改它改不脏缓存，也写不进磁盘。"""
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        got = self.rt.get_chain("c1")
        got.name = "我在外面乱改"
        got.tasks[0].nodes[0].next = "不存在的节点"
        self.assertEqual(self.rt._chains["c1"].name, "甲")
        self.assertIsNone(self.rt._chains["c1"].tasks[0].nodes[0].next)
        self.assertEqual(ChainStore(cfgmod.chains_dir()).load("c1").name, "甲")


# --------------------------------------------------------------------------- #2 并发保存

class ConcurrentSaveTest(RuntimeCase):
    """#2：并发保存同一条链共用 `.tmp` → 大量 WinError 32 + 丢更新。"""

    def test_concurrent_save_chain_never_fails(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        errors: list = []
        barrier = threading.Barrier(6)

        def worker(idx: int) -> None:
            mine = chain([task("t1", [node("n1")])], id="c1", name="甲")
            barrier.wait()
            for i in range(30):
                mine.name = "线程%d-第%d次" % (idx, i)
                try:
                    self.rt.save_chain(mine)
                except Exception as exc:  # noqa: BLE001
                    errors.append("%s: %s" % (type(exc).__name__, exc))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [], "180 次并发保存必须全部成功")
        # 磁盘和缓存一致，且都是合法链
        disk = ChainStore(cfgmod.chains_dir()).load("c1")
        cached = self.rt._chains["c1"]
        self.assertEqual(disk.name, cached.name)
        self.assertEqual(len(disk.tasks), 1)
        self.assertIsNone(disk.tasks[0].nodes[0].next)


# --------------------------------------------------------------------------- #3 / #4 命令参数校验

class ArgValidationTest(RuntimeCase):
    """#3 未知 level 静默不过滤；#4 handle 只校验参数名、不校验必填和类型。"""

    def setUp(self):
        super().setUp()
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        self.rt.logbus.debug("d")
        self.rt.logbus.info("i")
        self.rt.logbus.warn("w")
        self.rt.logbus.error("e")

    # ---- #3

    def test_tail_log_unknown_level_is_bad_args(self):
        for bad in ("bogus", "WARNING", "Warn", ""):
            with self.assertRaises(CommandError, msg=bad) as ctx:
                self.rt.handle("tail_log", {"level": bad})
            self.assertEqual(ctx.exception.code, "bad_args")

    def test_tail_log_valid_level_still_filters(self):
        self.assertEqual([r["msg"] for r in self.rt.handle("tail_log", {"level": "warn", "n": 999})],
                         ["w", "e"])
        self.assertEqual([r["msg"] for r in self.rt.handle("tail_log", {"level": "error", "n": 999})],
                         ["e"])

    # ---- #4 缺必填

    def test_missing_required_key(self):
        for cmd in ("get_chain", "run_chain", "stop_chain"):
            with self.assertRaises(CommandError, msg=cmd) as ctx:
                self.rt.handle(cmd, {})
            self.assertEqual(ctx.exception.code, "bad_args")
            self.assertIn("key", ctx.exception.message)

    # ---- #4 类型

    def test_key_must_be_str(self):
        for cmd in ("get_chain", "run_chain", "stop_chain"):
            with self.assertRaises(CommandError, msg=cmd) as ctx:
                self.rt.handle(cmd, {"key": 123})
            self.assertEqual(ctx.exception.code, "bad_args")

    def test_kind_must_be_str(self):
        """原来 `list_chains(kind=123)` 不报错，静默返回空数组。"""
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("list_chains", {"kind": 123})
        self.assertEqual(ctx.exception.code, "bad_args")
        self.assertEqual(len(self.rt.handle("list_chains", {"kind": "normal"})), 1)

    def test_n_and_limit_must_be_int(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("tail_log", {"n": "abc"})
        self.assertEqual(ctx.exception.code, "bad_args")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("get_history", {"limit": "abc"})
        self.assertEqual(ctx.exception.code, "bad_args")

    def test_bool_is_not_int(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("get_history", {"limit": True})
        self.assertEqual(ctx.exception.code, "bad_args")

    def test_optional_str_args_must_be_str(self):
        for cmd, args in (
            ("run_chain", {"key": "c1", "task": 1}),
            ("run_chain", {"key": "c1", "node": 1}),
            ("run_chain", {"key": "c1", "trigger": 1}),
            ("tail_log", {"chain": 1}),
            ("tail_log", {"task": 1}),
            ("tail_log", {"node": 1}),
            ("tail_log", {"level": 1}),
        ):
            with self.assertRaises(CommandError, msg="%s %s" % (cmd, args)) as ctx:
                self.rt.handle(cmd, args)
            self.assertEqual(ctx.exception.code, "bad_args")

    def test_optional_key_still_optional(self):
        self.assertIsInstance(self.rt.handle("get_status"), dict)
        self.assertEqual(self.rt.handle("get_history"), [])
        self.assertIsInstance(self.rt.handle("list_chains"), list)


# --------------------------------------------------------------------------- #5 bad_start

class BadStartTest(RuntimeCase):
    """#5：``run_chain --task <不存在>`` 抛的不是 CommandError，``bad_start`` 从未生效。"""

    def test_unknown_task_is_bad_start(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "task": "没有这个任务"})
        self.assertEqual(ctx.exception.code, "bad_start")
        self.assertIn("找不到任务", ctx.exception.message)
        # 没受理就是没受理 —— 没有留下运行记录
        self.assertEqual(self.rt.handle("get_history", {"key": "c1"}), [])

    def test_ambiguous_task_name_is_bad_start(self):
        self.put(chain([task("t1", name="同名", nodes=[node("n1")]),
                        task("t2", name="同名", nodes=[node("n2")])], id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "task": "同名"})
        self.assertEqual(ctx.exception.code, "bad_start")
        self.assertIn("请改用 id", ctx.exception.message)

    def test_ambiguous_node_name_is_bad_start(self):
        """plan_tasks 把「名字歧义」和「找不到」一起 continue 吞掉，最后只报 node_not_found。"""
        self.put(chain([task("t1", [node("n1", name="同名"), node("n2", name="同名")])],
                       id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "node": "同名"})
        self.assertEqual(ctx.exception.code, "bad_start")
        self.assertIn("请改用 id", ctx.exception.message)

    def test_existing_node_codes_unchanged(self):
        """歧义只在「所有任务都没命中」时才报；正常流程的 code 不能变。"""
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "node": "没有"})
        self.assertEqual(ctx.exception.code, "node_not_found")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("run_chain", {"key": "c1", "node": "n1"})
        self.assertEqual(ctx.exception.code, "node_not_exposed")

    def test_node_in_second_task_still_found(self):
        """第二个任务里有精确 id 命中 → 不能被第一个任务的歧义挡住。"""
        self.put(chain([
            task("t1", [node("a1", name="同名"), node("a2", name="同名")]),
            task("t2", [node("b1", name="同名", expose=True)]),
        ], id="c1", name="甲"))
        got = self.rt.handle("run_chain", {"key": "c1", "node": "b1"})
        self.assertEqual(got["chain_id"], "c1")
        self.assertTrue(self.wait_idle())


# --------------------------------------------------------------------------- #6 get_status 锁外遍历

class StatusConcurrencyTest(RuntimeCase):
    """#6：``_cmd_get_status`` 持锁取了 ``_chains`` 的引用就释放，锁外遍历 ``.values()``
    → ``dictionary changed size during iteration``。"""

    def test_overview_survives_concurrent_chain_changes(self):
        """必须能真复现：把 GIL 切换间隔调到 1µs，否则 20 条链的 ``.values()``
        遍历太短，切换几乎不会正好落在遍历中间。"""
        for i in range(20):
            self.put(chain([task("t%d" % i, [node("n%d" % i)])],
                           id="c%d" % i, name="链%d" % i))
        old_interval = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        self.addCleanup(sys.setswitchinterval, old_interval)

        dummy = chain([task("t", [node("n")])], id="w", name="w")
        stop = threading.Event()
        started = threading.Event()

        def writer() -> None:
            """模拟 save_chain / delete_chain 就地改同一个 ``_chains`` dict
            （加一条又摘掉，让 dict 大小一直在变，但不至于无限膨胀）。"""
            n = 0
            while not stop.is_set() and n < 400000:
                n += 1
                cid = "w%d" % n
                with self.rt._lock:
                    self.rt._chains[cid] = dummy
                with self.rt._lock:
                    self.rt._chains.pop(cid, None)
                if n == 100:
                    started.set()
            started.set()

        th = threading.Thread(target=writer, daemon=True)
        th.start()
        self.assertTrue(started.wait(timeout=15), "写线程没起来")
        try:
            for _ in range(3000):
                if not th.is_alive():
                    break
                got = self.rt.handle("get_status")
                self.assertIsInstance(got["chain_count"], int)
                self.assertIsInstance(got["temp_chain_count"], int)
        finally:
            stop.set()
            th.join(timeout=30)


# --------------------------------------------------------------------------- #7 clone_as_temp 继承 schedule

class CloneAsTempTest(RuntimeCase):

    def test_no_next_run_does_not_inherit_schedule(self):
        c = chain([task("t1", [node("n1", "chain.clone_as_temp()")])], id="c1", name="甲")
        c.schedule = Schedule(mode=MODE_DAILY, times=["08:00"])
        self.put(c)
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())

        temp = [x for x in self.rt.iter_chains() if x.is_temp]
        self.assertEqual(len(temp), 1)
        self.assertIsNone(temp[0].next_run)
        self.assertEqual(temp[0].schedule.mode, MODE_MANUAL)
        # 后端重启时 ensure_next_run 不会给它算一个 next_run 写回磁盘
        self.assertFalse(Scheduler(self.rt).ensure_next_run(temp[0]))
        self.assertIsNone(self.rt.get_chain(temp[0].id).next_run)
        self.assertIsNone(ChainStore(cfgmod.chains_dir()).load(temp[0].id).next_run)

    def test_with_next_run_still_once(self):
        self.put(chain([task("t1", [
            node("n1", "chain.clone_as_temp(next_run='2030-01-01T00:00:00')"),
        ])], id="c1", name="甲"))
        self.rt.handle("run_chain", {"key": "c1"})
        self.assertTrue(self.wait_idle())
        temp = [x for x in self.rt.iter_chains() if x.is_temp]
        self.assertEqual(len(temp), 1)
        self.assertEqual(temp[0].schedule.mode, MODE_ONCE)
        self.assertEqual(temp[0].next_run, "2030-01-01T00:00:00")


# --------------------------------------------------------------------------- #8 静默吞错

class NoSilentSwallowTest(RuntimeCase):
    """#8：``_on_log`` 和 ``_FileSink.__call__`` 里的 ``except: pass``（doc/16 1.2）。"""

    def test_broken_log_subscriber_is_warned_once(self):
        self.rt.subscribe(lambda name, data: (_ for _ in ()).throw(RuntimeError("日志订阅坏了")))
        self.rt.logbus.info("触发一次")
        got = [r.msg for r in self.rt.logbus.tail(n=999, level="warn")
               if "日志订阅回调出错" in r.msg]
        self.assertEqual(len(got), 1)
        self.assertIn("日志订阅坏了", got[0])
        # 再触发不重复刷屏
        self.rt.logbus.info("触发两次")
        got = [r.msg for r in self.rt.logbus.tail(n=999, level="warn")
               if "日志订阅回调出错" in r.msg]
        self.assertEqual(len(got), 1)

    def test_file_sink_failure_is_warned_once(self):
        bus = LogBus(level="debug")
        blocker = Path(self._td.name) / "blocked"
        blocker.write_text("我是个文件，不是目录", encoding="utf-8")
        sink = _FileSink(blocker, bus)
        rec = LogRecord(ts=time.time(), level="info", msg="落盘")
        sink(rec)
        got = [r.msg for r in bus.tail(n=999, level="warn") if "落盘失败" in r.msg]
        self.assertEqual(len(got), 1)
        sink(rec)
        got = [r.msg for r in bus.tail(n=999, level="warn") if "落盘失败" in r.msg]
        self.assertEqual(len(got), 1)


# --------------------------------------------------------------------------- #9 坏链文件 ≠ 不存在

class GetChainErrorTest(RuntimeCase):

    def test_corrupt_file_raises_instead_of_none(self):
        (cfgmod.chains_dir() / "c9.json").write_text("{ 坏了", encoding="utf-8")
        with self.assertRaises(SchemaError):
            self.rt.get_chain("c9")
        self.assertTrue(any("不是「不存在」" in r.msg
                            for r in self.rt.logbus.tail(n=999, level="error")))

    def test_invalid_chain_file_raises(self):
        bad = chain([task("t1", [node("n1", next="不存在的节点")])],
                    id="c8", name="坏链", validate=False)
        (cfgmod.chains_dir() / "c8.json").write_text(
            json.dumps(bad.to_dict()), encoding="utf-8")
        with self.assertRaises(ValidationError):
            self.rt.get_chain("c8")

    def test_missing_chain_still_returns_none(self):
        self.assertIsNone(self.rt.get_chain("压根没有这条"))


# --------------------------------------------------------------------------- #10 坏 next_run 只 warn 一次

class BadNextRunWarnOnceTest(RuntimeCase):

    def test_bad_next_run_warned_once_per_chain(self):
        self.put(chain([task("t1", [node("n1")])], id="c1", name="甲"))
        bad = chain([task("t2", [node("n2")])], id="c2", name="坏的")
        bad.next_run = "明天再说"
        with self.rt._lock:
            self.rt._chains["c2"] = bad

        sched = Scheduler(self.rt)
        for _ in range(5):
            self.assertEqual(sched.tick(), 0)
        got = [r for r in self.rt.logbus.tail(n=999, level="warn") if "不是合法时间" in r.msg]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].chain_id, "c2")


if __name__ == "__main__":
    unittest.main()
