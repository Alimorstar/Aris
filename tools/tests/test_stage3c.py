"""阶段 3 自测（拆分）：缓存、生命周期与边界行为。"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from unittest import mock

from aris2 import config as cfgmod
from aris2.core.chain_api import ChainApi
from aris2.core.runtime import _FileSink
from aris2.core.scheduler import Scheduler
from aris2.errors import ChainNotFound, SchemaError, ValidationError
from aris2.logbus import LogBus, LogRecord
from aris2.models import KIND_TEMP, MODE_DAILY, MODE_MANUAL, MODE_ONCE, Chain, Schedule
from aris2.store import ChainStore
from helpers import chain, node, task
from test_stage3 import RuntimeCase

class CacheRefreshRaceTest(RuntimeCase):
    def test_reload_does_not_publish_snapshot_when_disk_changes_during_load(self):
        saved = self.put(chain([], id='c1', name='old'))
        load = self.rt.store.load_all

        def edit_after_read():
            snapshot = load()
            if saved.name == 'old':
                saved.name = 'new content with different size'
                self.rt.store.save(saved)
            return snapshot

        with mock.patch.object(self.rt.store, 'load_all', side_effect=edit_after_read):
            self.assertTrue(self.rt.refresh_chains(force=True))
        self.assertEqual(self.rt.iter_chains()[0].name, saved.name)


class RemovedChainFinishTest(RuntimeCase):
    def test_finish_does_not_restore_chain_removed_before_refresh(self):
        saved = self.put(chain([], id='c1', name='demo',
                              schedule=Schedule(mode='interval', every_hours=1)))
        path = self.rt.store.path_for(saved.id)
        # 用替身模拟外部删除，避免触碰真实回收站。
        with mock.patch.object(self.rt.store, 'load', side_effect=ChainNotFound(saved.id)), \
                mock.patch.object(self.rt.store, 'save', wraps=self.rt.store.save) as save:
            Scheduler(self.rt).apply_after_run(saved.id, object())
            save.assert_not_called()
        self.assertTrue(path.is_file())


class UpdateEnabledTest(RuntimeCase):
    def test_update_rejects_non_boolean_enabled_without_saving(self):
        saved = self.put(chain([], id='c1', name='demo', enabled=False))
        api = ChainApi(self.rt, saved, {})
        for bad in ('false', 1, None):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, 'enabled'):
                    api.update(enabled=bad)
                self.assertFalse(self.rt.store.load('c1').enabled)
                self.assertFalse(self.rt.get_chain('c1').enabled)
        api.update(enabled=True)
        self.assertTrue(self.rt.store.load('c1').enabled)
        self.assertTrue(self.rt.get_chain('c1').enabled)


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
