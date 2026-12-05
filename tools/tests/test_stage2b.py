"""阶段 2 自测（下）：临时链、链自修改、内置能力、快照隔离。

执行语义在 `test_stage2.py`。
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from aris2.core.builtins import save_image
from aris2.core.executor import (
    CHAIN_FAILED,
    CHAIN_OK,
    CHAIN_STOPPED,
    STATUS_OK,
    ChainRunner,
)
from aris2.logbus import LogBus
from aris2.models import KIND_TEMP
from helpers import FakeBridge, chain, msgs, node, run, set_stop_later, task


# --------------------------------------------------------------------------- 临时链

class TempChainTest(unittest.TestCase):

    def test_success_deletes_temp_chain(self):
        c = chain([task("t1", [node("n1", "pass")])], kind=KIND_TEMP)
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("chain-1", bridge.deleted)

    def test_failure_keeps_temp_chain(self):
        c = chain([task("t1", [node("n1", "fail('失败')")])], kind=KIND_TEMP)
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_FAILED)
        self.assertEqual(bridge.deleted, [])

    def test_stopped_temp_chain_is_kept(self):
        c = chain([task("t1", [node("n1", "abort('算了')")])], kind=KIND_TEMP)
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_FAILED)
        self.assertEqual(bridge.deleted, [])

    def test_normal_chain_never_auto_deleted(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, bridge, _, _, _ = run(c)
        self.assertEqual(bridge.deleted, [])


# --------------------------------------------------------------------------- 链自修改

class ChainApiTest(unittest.TestCase):

    def test_set_next_run_recorded_and_saved(self):
        c = chain([task("t1", [node("n1", "chain.set_next_run('2030-01-01T08:00:00')")])])
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.requested_next_run, "2030-01-01T08:00:00")
        self.assertEqual(bridge.chains["chain-1"].next_run, "2030-01-01T08:00:00")

    def test_set_next_run_none(self):
        c = chain([task("t1", [node("n1", "chain.set_next_run(None)")])])
        result, bridge, _, _, _ = run(c)
        self.assertIsNone(result.requested_next_run)
        self.assertIsNone(bridge.chains["chain-1"].next_run)

    def test_set_next_run_accepts_timestamp(self):
        """Timestamp conversion uses the host's local timezone."""
        c = chain([task("t1", [node("n1", "chain.set_next_run(1893456000)")])])
        result, _, _, _, _ = run(c)
        from aris2.models import ts_to_iso
        self.assertEqual(result.requested_next_run, ts_to_iso(1893456000))

    def test_set_next_run_rejects_garbage(self):
        c = chain([task("t1", [node("n1", "chain.set_next_run('明天')")])])
        result, _, _, _, _ = run(c)
        self.assertIn("时间格式不对", result.tasks[0].nodes[0].error)

    def test_clone_as_temp(self):
        c = chain([task("t1", [
            node("n1", "var.set('new_id', chain.clone_as_temp(next_run='2030-01-01T08:00:00'))"),
        ])])
        result, bridge, _, runner, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        new_id = runner._ns["__vars__"][""]["new_id"]
        self.assertNotEqual(new_id, "chain-1")
        clone = bridge.chains[new_id]
        self.assertEqual(clone.kind, KIND_TEMP)
        self.assertEqual(clone.next_run, "2030-01-01T08:00:00")
        self.assertEqual(clone.schedule.mode, "once")
        self.assertEqual(len(clone.tasks), 1)
        self.assertEqual(len(clone.id), 36)

    def test_clone_as_temp_without_next_run(self):
        c = chain([task("t1", [node("n1", "var.set('new_id', chain.clone_as_temp())")])])
        _, bridge, _, runner, _ = run(c)
        clone = bridge.chains[runner._ns["__vars__"][""]["new_id"]]
        self.assertEqual(clone.kind, KIND_TEMP)
        self.assertIsNone(clone.next_run)
        self.assertEqual(clone.schedule.mode, "manual")

    def test_clone_does_not_copy_running_state(self):
        c = chain([task("t1", [node("n1", "var.set('new_id', chain.clone_as_temp())")])],
                  enabled=False)
        _, bridge, _, runner, _ = run(c)
        # 原链被禁用，但复制出来的临时链必须是启用的（否则永远不会被调度）
        self.assertFalse(bridge.chains["chain-1"].enabled)
        self.assertTrue(bridge.chains[runner._ns["__vars__"][""]["new_id"]].enabled)

    def test_update_does_not_affect_running_snapshot(self):
        c = chain([task("t1", [
            node("n1", "chain.update(name='改过的名字')"),
            node("n2", "log.info(ctx.chain_name)"),
        ])])
        result, bridge, bus, _, _ = run(c)
        self.assertEqual(bridge.chains["chain-1"].name, "改过的名字")
        self.assertIn("测试链", msgs(bus))  # 本次运行仍用内存快照

    def test_update_enabled_and_tasks(self):
        c = chain([task("t1", [
            node("n1", "chain.update(enabled=False, tasks=[{'id': 'nt', 'name': '新任务', 'nodes': [{'id': 'nn', 'name': '新节点', 'code': 'pass'}]}])"),
        ])])
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        saved = bridge.chains["chain-1"]
        self.assertFalse(saved.enabled)
        self.assertEqual(saved.tasks[0].id, "nt")
        self.assertEqual(saved.tasks[0].nodes[0].id, "nn")

    def test_update_rejects_unknown_field(self):
        c = chain([task("t1", [node("n1", "chain.update(不存在的字段=1)")])])
        result, _, _, _, _ = run(c)
        self.assertIn("不认识这些字段", result.tasks[0].nodes[0].error)

    def test_update_rejects_invalid_tasks(self):
        c = chain([task("t1", [node("n1", "chain.update(tasks='不是数组')")])])
        result, _, _, _, _ = run(c)
        self.assertIn("应该是数组", result.tasks[0].nodes[0].error)

    def test_delete_other_chain(self):
        other = chain([task("t9", [node("n9", "pass")])], id="chain-other")
        c = chain([task("t1", [node("n1", "chain.delete('chain-other')")])])
        bus = LogBus(level="debug")
        bridge = FakeBridge()
        bridge.save_chain(c)
        bridge.save_chain(other)
        ChainRunner(chain=c.snapshot(), bridge=bridge, logbus=bus, run_id="r").run()
        self.assertIn("chain-other", bridge.deleted)
        self.assertNotIn("chain-1", bridge.deleted)

    def test_delete_self_marks_and_cleans_after_run(self):
        c = chain([task("t1", [
            node("n1", "chain.delete_self()"),
            node("n2", "log.info('还在跑')"),
        ])])
        result, bridge, bus, _, _ = run(c)
        self.assertTrue(result.self_delete)
        self.assertIn("还在跑", msgs(bus))  # 本次运行照跑完
        self.assertIn("chain-1", bridge.deleted)  # 结束后才清

    def test_delete_self_wins_over_temp_keep(self):
        """临时链失败本应留存，但节点显式要求自删 → 照删。"""
        c = chain([task("t1", [node("n1", "chain.delete_self()\nfail('失败')")])],
                  kind=KIND_TEMP)
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_FAILED)
        self.assertIn("chain-1", bridge.deleted)

    def test_chain_list(self):
        c = chain([task("t1", [node("n1", "log.info(str(len(chain.list())))")])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("1", msgs(bus))

    def test_chain_get_current(self):
        c = chain([task("t1", [node("n1", "d = chain.get()\nlog.info(d['id'])")])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("chain-1", msgs(bus))

    def test_chain_get_unknown(self):
        c = chain([task("t1", [node("n1", "chain.get('没有这条')")])])
        result, _, _, _, _ = run(c)
        self.assertIn("找不到任务链", result.tasks[0].nodes[0].error)

    def test_chain_id_and_is_temp(self):
        c = chain([task("t1", [
            node("n1", "log.info('%s/%s' % (chain.id, chain.is_temp))"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("chain-1/False", msgs(bus))


# --------------------------------------------------------------------------- 内置能力

class BuiltinTest(unittest.TestCase):

    def test_report_emits_status_event(self):
        c = chain([task("t1", [node("n1", "report('一半', '进度 50%')")])])
        _, _, _, _, events = run(c)
        status = [d for name, d in events if name == "status" and d["state"] == "一半"]
        self.assertEqual(len(status), 1)
        self.assertEqual(status[0]["detail"], "进度 50%")
        self.assertEqual(status[0]["node_id"], "n1")
        self.assertEqual(status[0]["chain_id"], "chain-1")

    def test_node_status_events_pushed(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, _, _, _, events = run(c)
        states = [d["state"] for name, d in events if name == "status"]
        self.assertIn("running", states)
        self.assertIn(STATUS_OK, states)

    def test_broken_event_sink_does_not_break_run(self):
        c = chain([task("t1", [node("n1", "pass")])])

        def _boom(_name, _data):
            raise RuntimeError("事件订阅者坏了")

        bus = LogBus(level="debug")
        bridge = FakeBridge()
        bridge.save_chain(c)
        runner = ChainRunner(
            chain=c.snapshot(), bridge=bridge, logbus=bus, run_id="r", emit_event=_boom
        )
        result = runner.run()
        self.assertEqual(result.status, CHAIN_OK)
        self.assertTrue(any("推送状态事件失败" in m for m in msgs(bus, "warn")))

    def test_save_image_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            c = chain([task("t1", [
                node("n1", "var.set('p', save_image(b'123', name='截图'))"),
            ])])
            result, _, _, runner, _ = run(c, artifacts_dir=Path(td))
            self.assertEqual(result.status, CHAIN_OK)
            path = Path(runner._ns["__vars__"][""]["p"])
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_bytes(), b"123")
            self.assertIn("chain-1", str(path))

    def test_save_image_copies_file(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.png"
            src.write_bytes(b"png-bytes")
            got = save_image(str(src), name="x", out_dir=Path(td) / "out")
            self.assertEqual(Path(got).read_bytes(), b"png-bytes")
            self.assertTrue(Path(got).name.endswith(".png"))

    def test_save_image_never_overwrites(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            a = Path(save_image(b"1", name="同名", out_dir=out))
            b = Path(save_image(b"2", name="同名", out_dir=out))
            self.assertNotEqual(a, b)
            self.assertEqual(a.read_bytes(), b"1")
            self.assertEqual(b.read_bytes(), b"2")

    def test_save_image_rejects_unknown_type(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(TypeError):
                save_image(object(), out_dir=Path(td))

    def test_save_image_missing_file(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                save_image(str(Path(td) / "没有.png"), out_dir=Path(td))

    def test_save_image_sanitizes_name(self):
        with tempfile.TemporaryDirectory() as td:
            got = Path(save_image(b"x", name="a/b\\c:d", out_dir=Path(td)))
            for bad in ("/", "\\", ":"):
                self.assertNotIn(bad, got.name)

    def test_proc_is_running_self(self):
        c = chain([task("t1", [
            node("n1", "import os\nlog.info(str(proc.is_running(os.getpid())))"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("True", msgs(bus))

    def test_proc_is_running_bogus_pid(self):
        c = chain([task("t1", [node("n1", "log.info(str(proc.is_running(999999)))")])])
        _, _, bus, _, _ = run(c)
        self.assertIn("False", msgs(bus))

    def test_proc_is_running_bad_value(self):
        c = chain([task("t1", [node("n1", "log.info(str(proc.is_running('不是pid')))")])])
        _, _, bus, _, _ = run(c)
        self.assertIn("False", msgs(bus))

    def test_proc_wait_gone_timeout(self):
        c = chain([task("t1", [
            node("n1", "import os\nlog.info(str(proc.wait_gone(os.getpid(), timeout=0.1)))"),
        ])])
        _, _, bus, _, _ = run(c)
        self.assertIn("False", msgs(bus))

    def test_proc_wait_gone_already_gone(self):
        c = chain([task("t1", [
            node("n1", "log.info(str(proc.wait_gone(999999, timeout=0.1)))"),
        ])])
        _, _, bus, _, _ = run(c)
        self.assertIn("True", msgs(bus))

    def test_log_callable_shorthand(self):
        c = chain([task("t1", [node("n1", "log('简写')")])])
        _, _, bus, _, _ = run(c)
        self.assertIn("简写", msgs(bus))

    def test_ctx_ids_available(self):
        c = chain([task("t1", [node("n1", "log.info('%s|%s|%s' % (ctx.chain_id, ctx.task_id, ctx.node_id))")])])
        _, _, bus, _, _ = run(c)
        self.assertIn("chain-1|t1|n1", msgs(bus))


# --------------------------------------------------------------------------- 快照

class SnapshotTest(unittest.TestCase):

    def test_runner_uses_snapshot_not_disk(self):
        c = chain([task("t1", [
            node("n1", "pass"),
            node("n2", "log.info('二')"),
        ])])
        bus = LogBus(level="debug")
        bridge = FakeBridge()
        bridge.save_chain(c)
        snap = c.snapshot()
        runner = ChainRunner(chain=snap, bridge=bridge, logbus=bus, run_id="r")
        # 磁盘上的链在运行前被改坏
        c.tasks[0].nodes.append(node("n3", "log.info('不该')"))
        bridge.save_chain(c)
        result = runner.run()
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual([r.msg for r in bus.tail() if r.msg in ("二", "不该")], ["二"])

    def test_result_to_dict_shape(self):
        c = chain([task("t1", [node("n1", "pass")])])
        result, _, _, _, _ = run(c)
        d = result.to_dict()
        self.assertEqual(d["status"], CHAIN_OK)
        self.assertEqual(d["chain_id"], "chain-1")
        self.assertEqual(d["run_id"], "run-1")
        self.assertEqual(len(d["tasks"]), 1)
        self.assertEqual(d["tasks"][0]["nodes"][0]["status"], STATUS_OK)
        self.assertIn("ms", d["tasks"][0]["nodes"][0])


class EndedGuardTest(unittest.TestCase):
    """缺陷 8：被放弃的节点线程在运行结束后仍能写日志和链文件。"""

    def test_ctx_marked_ended_after_run(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, _, _, runner, _ = run(c)
        self.assertTrue(runner._ctx.ended)
        self.assertFalse(runner._ctx.var.enabled)

    def test_log_after_end_is_noop_and_warns_once(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, _, bus, runner, _ = run(c)
        before = len(msgs(bus))
        runner._ctx.log.info("结束后的日志")
        runner._ctx.log.error("结束后的错误")
        runner._ctx.log("结束后的简写")
        after = msgs(bus)
        self.assertEqual(len(after) - before, 1)  # 只多一条 warn
        self.assertNotIn("结束后的日志", after)
        self.assertNotIn("结束后的错误", after)
        self.assertNotIn("结束后的简写", after)
        self.assertTrue(any("运行已结束" in m for m in after))

    def test_chain_api_after_end_is_noop(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, bridge, bus, runner, _ = run(c)
        saves = bridge.saves
        deleted = list(bridge.deleted)
        self.assertIsNone(runner._ctx.chain.clone_as_temp())
        self.assertIsNone(runner._ctx.chain.update(name="改名字"))
        self.assertIsNone(runner._ctx.chain.delete("chain-other"))
        self.assertIsNone(runner._ctx.chain.set_next_run("2030-01-01T08:00:00"))
        self.assertEqual(bridge.saves, saves)
        self.assertEqual(bridge.deleted, deleted)
        self.assertEqual(len(bridge.chains), 1)
        self.assertEqual(bridge.chains["chain-1"].name, "测试链")
        # 只读属性照常可读
        self.assertEqual(runner._ctx.chain.id, "chain-1")

    def test_var_after_end_is_noop(self):
        c = chain([task("t1", [node("n1", "var.set('跑的时候', 1)")])])
        _, _, _, runner, _ = run(c)
        ctx = runner._ctx
        ctx.var.set("结束后", 2)
        ctx.var.done()
        self.assertIsNone(ctx.var.get("结束后"))
        self.assertFalse(ctx.var.has("结束后"))
        self.assertEqual(ctx.var.list(), {})
        self.assertEqual(ctx.var.scopes(), [])
        self.assertFalse(ctx.var.is_done())
        self.assertEqual(runner._ns["__vars__"], {"": {"跑的时候": 1}})

    def test_abandoned_node_cannot_write_after_run(self):
        """被放弃的节点线程跑完之后：日志不挂到已结束的 run 上、不再写磁盘。"""
        c = chain([task("t1", [
            node("n1", "import time\n"
                      "time.sleep(0.8)\n"
                      "log.info('迟到的日志')\n"
                      "var.set('迟到的变量', 1)\n"
                      "chain.clone_as_temp()"),
            node("n2", "log.info('不该')"),
        ])])
        stop = threading.Event()
        set_stop_later(stop, 0.1)
        bus = LogBus(level="debug")
        bridge = FakeBridge()
        bridge.save_chain(c)
        runner = ChainRunner(
            chain=c.snapshot(), bridge=bridge, logbus=bus, run_id="run-1",
            stop_event=stop, node_grace=0.05,
        )
        result = runner.run()
        self.assertEqual(result.status, CHAIN_STOPPED)
        saves = bridge.saves
        # 等那个被放弃的线程真的跑完
        for th in [t for t in threading.enumerate() if t.name == "aris-node"]:
            th.join(5.0)
        time.sleep(0.1)

        self.assertNotIn("迟到的日志", msgs(bus))
        self.assertNotIn("迟到的变量", runner._ns["__vars__"].get("", {}))
        self.assertEqual(bridge.saves, saves)
        self.assertEqual(len(bridge.chains), 1)
        self.assertTrue(any("运行已结束" in m for m in msgs(bus)))


if __name__ == "__main__":
    unittest.main()
