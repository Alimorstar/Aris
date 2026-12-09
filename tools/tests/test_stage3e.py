"""阶段 3 补充自测（第二轮）：外部初审发现的缺陷的回归用例。

每一条都对应初审报告里的一条，修前会失败：

- 链 id 无形状校验 → 能把文件写到任务链目录之外（严重）
- ``rev`` 由客户端 JSON 决定 → 乐观锁可被绕过（严重）
- 外部只改节点代码 / schedule 不推 ``chains_changed``（严重）
- 锁外读 → 整份写回，把别人刚保存的内容静默回滚（严重）
- ``_save_locked`` 写失败时缓存被换（自测零覆盖）
- 只读开关 ``ipc.allow_write`` 类型写坏 → fail-open；被拒的写命令不记审计日志
- ``get_chain`` 的 ``running`` 被整份提交写进链文件
- ``validate_chain`` 遇到坏时间会抛异常（违反「不抛」契约）
- 任务 preamble 里的 ``return`` 漏报；``nonlocal`` 提示指错方向
- ``once`` 的 ``at`` 已过去无提示；节点名退回 ``node_N`` 的原因说不清
- 注释-only 节点被判语法错（与「空节点算成功」矛盾）
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from aris2.config import Config
from aris2.core import authoring
from aris2.core.runtime import Runtime
from aris2.errors import CommandError, SchemaError
from helpers import chain, node, run, task

from test_stage3d import chain_dict, error_codes, warning_texts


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

        def _send(path):
            try:
                os.unlink(path)
            except OSError:
                return 1
            return 0

        trash_patch = mock.patch("aris2.trash.send_to_trash", side_effect=_send)
        trash_patch.start()
        self.addCleanup(trash_patch.stop)

    def chains_dir(self) -> Path:
        return Path(self._td.name) / "chains"

    def create(self, **kw) -> dict:
        return self.rt.handle("create_chain", {"chain": chain_dict(**kw)})["chain"]

    def changed_events(self) -> list:
        return [d for name, d in self.events if name == "chains_changed"]

    def log_texts(self) -> list:
        return [r.msg for r in self.rt.logbus.tail(n=500)]


# --------------------------------------------------------------------------- id 形状

class ChainIdShapeTest(RuntimeCase):

    def test_path_traversal_id_is_rejected(self):
        for bad in ("../evil", "..", "a/b", "a\\b", "C:/evil", "C:evil", "x..y",
                    " 带空格", "尾点.", "a" * 200, "有*星号"):
            with self.assertRaises(CommandError, msg=bad) as ctx:
                self.rt.handle("create_chain", {"chain": chain_dict(id=bad)})
            self.assertEqual(ctx.exception.code, "invalid_chain", bad)

    def test_nothing_written_outside_chains_dir(self):
        with self.assertRaises(CommandError):
            self.rt.handle("create_chain", {"chain": chain_dict(id="../逃出去了")})
        self.assertEqual(list(Path(self._td.name).glob("*.json")), [])
        self.assertEqual(list(self.chains_dir().glob("*.json")), [])

    def test_normal_ids_still_work(self):
        for good in ("chain-1", "c1", "同名链", "a_b-C9"):
            got = self.create(id=good)
            self.assertEqual(got["id"], good)


# --------------------------------------------------------------------------- rev 服务端权威

class RevAuthorityTest(RuntimeCase):

    def test_rev_comes_from_disk_not_payload(self):
        created = self.create()
        self.assertEqual(created["rev"], 1)
        # 客户端故意不带 rev：不能把修订号打回 1
        payload = {k: v for k, v in created.items() if k != "rev"}
        payload["name"] = "不带 rev"
        got = self.rt.handle("update_chain", {"chain": payload})
        self.assertEqual(got["chain"]["rev"], 2)

    def test_client_cannot_jump_rev(self):
        created = self.create()
        payload = dict(created, rev=9999, name="跳 rev")
        got = self.rt.handle("update_chain", {"chain": payload})
        self.assertEqual(got["chain"]["rev"], 2)

    def test_optimistic_lock_cannot_be_bypassed(self):
        """B 不带 rev 保存之后，A 拿旧 rev 必须 conflict（第一版会被静默覆盖）。"""
        created = self.create()
        stale = created["rev"]
        # B：不带 rev，直接覆盖
        b = {k: v for k, v in created.items() if k != "rev"}
        b["name"] = "B 改的"
        self.rt.handle("update_chain", {"chain": b})
        # A：拿着旧快照 + 旧 rev
        a = dict(created, name="A 改的")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": a, "expected_rev": stale})
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(
            self.rt.handle("get_chain", {"key": created["id"]})["name"], "B 改的"
        )

    def test_created_at_and_schema_are_server_side(self):
        created = self.create()
        # schema 比本程序新 → 直接拒（from_dict 就拦了）
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": dict(created, schema=99)})
        self.assertEqual(ctx.exception.code, "invalid_chain")
        # schema 被客户端改小 / created_at 被改 → 落盘时以磁盘为准
        payload = dict(created, created_at="1999-01-01T00:00:00", schema=0)
        got = self.rt.handle("update_chain", {"chain": payload})
        self.assertEqual(got["chain"]["created_at"], created["created_at"])
        self.assertEqual(got["chain"]["schema"], created["schema"])


# --------------------------------------------------------------------------- 内容指纹

class ContentFingerprintTest(RuntimeCase):

    def _external_edit(self, chain_id: str, mutate) -> None:
        path = self.chains_dir() / ("%s.json" % chain_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        mutate(data)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_node_code_change_emits_rescan(self):
        created = self.create()
        self.events.clear()
        self._external_edit(created["id"], lambda d: d["tasks"][0]["nodes"][0].update(
            {"code": "x = 2"}))
        self.rt.refresh_chains()
        got = self.changed_events()
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["reason"], "rescan")
        self.assertEqual(got[0]["changed"], [created["id"]])

    def test_schedule_change_emits_rescan(self):
        created = self.create()
        self.events.clear()
        self._external_edit(created["id"], lambda d: d.update(
            {"schedule": {"mode": "daily", "times": ["07:30"]}}))
        self.rt.refresh_chains()
        self.assertEqual([e["reason"] for e in self.changed_events()], ["rescan"])

    def test_node_disabled_change_emits_rescan(self):
        created = self.create()
        self.events.clear()
        self._external_edit(created["id"], lambda d: d["tasks"][0]["nodes"][0].update(
            {"enabled": False}))
        self.rt.refresh_chains()
        self.assertEqual(len(self.changed_events()), 1)

    def test_noop_reload_still_silent(self):
        self.create()
        self.events.clear()
        self.rt.refresh_chains(force=True)
        self.assertEqual(self.changed_events(), [])

    def test_events_carry_rev(self):
        created = self.create()
        got = self.changed_events()
        self.assertEqual(got[-1]["reason"], "create")
        self.assertEqual(got[-1]["rev"], created["rev"])
        self.assertEqual(got[-1]["updated_at"], created["updated_at"])
        edited = dict(created, name="改")
        updated = self.rt.handle("update_chain", {"chain": edited})["chain"]
        last = self.changed_events()[-1]
        self.assertEqual(last["reason"], "update")
        self.assertEqual(last["rev"], updated["rev"])


# --------------------------------------------------------------------------- 原子读改写

class PatchChainTest(RuntimeCase):

    def test_concurrent_patches_do_not_lose_updates(self):
        """两个线程各改一个字段：锁内读改写必须两个都保住。"""
        created = self.create()
        cid = created["id"]

        def patch_name():
            for _ in range(20):
                self.rt.patch_chain(cid, lambda c: setattr(c, "name", "A 改的"))

        def patch_enabled():
            for _ in range(20):
                self.rt.patch_chain(cid, lambda c: setattr(c, "enabled", False))

        threads = [threading.Thread(target=patch_name), threading.Thread(target=patch_enabled)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        final = self.rt.handle("get_chain", {"key": cid})
        self.assertEqual(final["name"], "A 改的")
        self.assertFalse(final["enabled"])

    def test_mutator_false_does_not_write(self):
        created = self.create()
        self.rt.patch_chain(created["id"], lambda c: False)
        self.assertEqual(self.rt.handle("get_chain", {"key": created["id"]})["rev"],
                         created["rev"])

    def test_missing_chain_returns_none(self):
        self.assertIsNone(self.rt.patch_chain("没有这条", lambda c: None))

    def test_mutator_exception_writes_nothing(self):
        created = self.create()

        def boom(c):
            c.name = "不该落盘"
            raise ValueError("故意炸")

        with self.assertRaises(ValueError):
            self.rt.patch_chain(created["id"], boom)
        self.assertEqual(self.rt.handle("get_chain", {"key": created["id"]})["name"],
                         created["name"])

    def test_apply_after_run_uses_patch_not_whole_write(self):
        created = self.create()
        with mock.patch.object(self.rt, "save_chain") as save:
            with mock.patch.object(self.rt, "patch_chain",
                                   side_effect=lambda cid, m: m(self.rt.store.load(cid))) as patch:
                self.rt._scheduler.apply_after_run(created["id"], mock.Mock(
                    next_run_touched=False, started=None))
        save.assert_not_called()
        self.assertEqual(patch.call_count, 1)

    def test_node_update_does_not_roll_back_external_edit(self):
        """节点 ``chain.update(name=...)`` 只改名字，外部同时改了节点代码 —— 两边都要在。"""
        created = self.create()
        cid = created["id"]
        # 外部先把节点代码改了（磁盘），缓存还没刷新
        path = self.chains_dir() / ("%s.json" % cid)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["tasks"][0]["nodes"][0]["code"] = "x = 外部改的"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        # 节点路径走 patch_chain（锁内读盘）
        self.rt.patch_chain(cid, lambda c: setattr(c, "name", "节点改的"))
        final = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(final["name"], "节点改的")
        self.assertEqual(final["tasks"][0]["nodes"][0]["code"], "x = 外部改的")


# --------------------------------------------------------------------------- 写盘失败

class SaveFailureTest(RuntimeCase):

    def test_failed_save_keeps_cache_and_emits_nothing(self):
        created = self.create()
        self.events.clear()
        edited = dict(created, name="写不进去")
        with mock.patch.object(self.rt.store, "save", side_effect=SchemaError("磁盘满了")):
            with self.assertRaises(CommandError) as ctx:
                self.rt.handle("update_chain", {"chain": edited})
        self.assertEqual(ctx.exception.code, "save_failed")
        self.assertEqual(self.rt.handle("get_chain", {"key": created["id"]})["name"],
                         created["name"])
        self.assertEqual(self.changed_events(), [])

    def test_create_write_failure_is_save_failed(self):
        with mock.patch.object(self.rt.store, "save", side_effect=SchemaError("磁盘满了")):
            with self.assertRaises(CommandError) as ctx:
                self.rt.handle("create_chain", {"chain": chain_dict()})
        self.assertEqual(ctx.exception.code, "save_failed")
        self.assertEqual(self.rt.handle("list_chains"), [])


# --------------------------------------------------------------------------- 只读模式

class ReadOnlyModeTest(RuntimeCase):

    def _runtime_with_bad_config(self, raw_value):
        path = Path(self._td.name) / "config.json"
        path.write_text(json.dumps({"ipc": {"allow_write": raw_value}}), encoding="utf-8")
        return Runtime(Config.load(path))

    def test_wrong_type_fails_closed(self):
        for bad in ("false", 0, None, [], {}):
            rt = self._runtime_with_bad_config(bad)
            self.addCleanup(rt.stop)
            with self.assertRaises(CommandError, msg=repr(bad)) as ctx:
                rt.handle("create_chain", {"chain": chain_dict()})
            self.assertEqual(ctx.exception.code, "write_disabled", repr(bad))

    def test_config_warnings_are_logged(self):
        rt = self._runtime_with_bad_config("false")
        self.addCleanup(rt.stop)
        self.assertTrue(any("allow_write" in m for m in
                            [r.msg for r in rt.logbus.tail(n=200)]))

    def test_rejected_write_is_still_audited(self):
        self.cfg.set("ipc.allow_write", False)
        with self.assertRaises(CommandError):
            self.rt.handle("create_chain", {"chain": chain_dict()},
                           source={"pid": 4242, "user": "someone"})
        self.assertTrue(any("create_chain" in m and "4242" in m
                            for m in self.log_texts()), self.log_texts()[-5:])


# --------------------------------------------------------------------------- running 字段

class RunningFieldTest(RuntimeCase):

    def test_running_never_reaches_the_chain_file(self):
        created = self.create()
        fetched = self.rt.handle("get_chain", {"key": created["id"]})
        self.assertIn("running", fetched)  # get_chain 照样带
        fetched["name"] = "整份提交"
        self.rt.handle("update_chain", {"chain": fetched})
        raw = json.loads((self.chains_dir() / ("%s.json" % created["id"])).read_text(
            encoding="utf-8"))
        self.assertNotIn("running", raw)
        self.assertEqual(raw["name"], "整份提交")


# --------------------------------------------------------------------------- 校验器

class ValidatorContractTest(unittest.TestCase):

    def test_bad_next_run_never_raises(self):
        d = authoring.fill_ids(chain_dict(next_run="1969-01-01T00:00:00"))
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("时间" in m for m in error_codes(report)), report)

    def test_task_preamble_return_is_error(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["preamble"] = "return"
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("return" in m for m in error_codes(report)), report)

    def test_return_inside_nested_function_is_fine(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["preamble"] = "def helper():\n    return 1\n"
        self.assertTrue(authoring.inspect_chain(d)["ok"])

    def test_nonlocal_message_points_at_task_preamble(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "nonlocal q\nq = 1"
        report = authoring.inspect_chain(d)
        message = " ".join(error_codes(report))
        self.assertIn("任务 preamble", message)
        self.assertIn("global", message)

    def test_warns_when_once_is_already_past(self):
        d = authoring.fill_ids(chain_dict(
            schedule={"mode": "once", "at": "2000-01-01T00:00:00"}))
        report = authoring.inspect_chain(d)
        self.assertTrue(any("已经过去" in m for m in warning_texts(report)), report)

    def test_node_name_warning_states_the_reason(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["name"] = "type"       # 内建名
        self.assertTrue(any("内建名" in m for m in warning_texts(
            authoring.inspect_chain(d))))
        d["tasks"][0]["nodes"][0]["name"] = "log"        # 注入名
        self.assertTrue(any("注入" in m for m in warning_texts(
            authoring.inspect_chain(d))))
        d["tasks"][0]["preamble"] = "abc = 1"
        d["tasks"][0]["nodes"][0]["name"] = "abc"        # 撞任务 preamble
        self.assertTrue(any("preamble" in m for m in warning_texts(
            authoring.inspect_chain(d))))

    def test_comment_only_node_is_not_a_syntax_error(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "# 只有注释\n# 什么也不干\n"
        self.assertTrue(authoring.inspect_chain(d)["ok"])

    def test_comment_only_node_runs_successfully(self):
        c = chain([task("t1", [
            node("n1", "# 只有注释"),
            node("n2", "var.set('跑了', True)"),
        ])])
        result, _bridge, _bus, runner, _events = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, "ok")
        self.assertTrue(runner._ns["__vars__"].get("", {}).get("跑了"))
