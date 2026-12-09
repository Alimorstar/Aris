"""阶段 3 补充自测：写命令（create / update / delete / validate / check_code）。

覆盖的规矩（doc/19 §5.3）：
空 id 由后端补、整份提交保留未知字段、结构错拦而语法错不拦、乐观锁冲突、
schedule 变了重算 next_run、删链走回收站、只读模式、chains_changed 事件。
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from aris2.config import Config
from aris2.core import authoring
from aris2.core.runtime import Runtime
from aris2.errors import CommandError
from aris2.models import Chain


# --------------------------------------------------------------------------- 夹具

def chain_dict(**kw) -> dict:
    """一份**没有 id** 的最小链 JSON（id 该由后端补）。"""
    d = {
        "name": "测试链",
        "tasks": [{"name": "任务一", "nodes": [{"name": "节点一", "code": "x = 1"}]}],
    }
    d.update(kw)
    return d


def error_codes(report: dict) -> list:
    return [e["message"] for e in report["errors"]]


def warning_texts(report: dict) -> list:
    return [w["message"] for w in report["warnings"]]


# --------------------------------------------------------------------------- 补 id

class FillIdsTest(unittest.TestCase):

    def test_fills_blank_ids(self):
        got = authoring.fill_ids(chain_dict())
        self.assertTrue(got["id"])
        self.assertTrue(got["tasks"][0]["id"])
        self.assertTrue(got["tasks"][0]["nodes"][0]["id"])

    def test_keeps_existing_ids(self):
        d = chain_dict(id="c1")
        d["tasks"][0]["id"] = "t1"
        d["tasks"][0]["nodes"][0]["id"] = "n1"
        got = authoring.fill_ids(d)
        self.assertEqual(got["id"], "c1")
        self.assertEqual(got["tasks"][0]["id"], "t1")
        self.assertEqual(got["tasks"][0]["nodes"][0]["id"], "n1")

    def test_ids_are_unique(self):
        d = chain_dict()
        d["tasks"].append({"name": "任务二", "nodes": [{"name": "a"}, {"name": "b"}]})
        got = authoring.fill_ids(d)
        ids = [got["id"]]
        for task in got["tasks"]:
            ids.append(task["id"])
            ids.extend(n["id"] for n in task["nodes"])
        self.assertEqual(len(ids), len(set(ids)))

    def test_does_not_mutate_input(self):
        d = chain_dict()
        authoring.fill_ids(d)
        self.assertNotIn("id", d)
        self.assertNotIn("id", d["tasks"][0])

    def test_blank_string_counts_as_missing(self):
        got = authoring.fill_ids(chain_dict(id="   "))
        self.assertTrue(got["id"].strip())

    def test_non_dict_passes_through(self):
        self.assertEqual(authoring.fill_ids(["不是对象"]), ["不是对象"])


# --------------------------------------------------------------------------- 深度校验

class InspectChainTest(unittest.TestCase):

    def test_minimal_chain_is_ok(self):
        report = authoring.inspect_chain(authoring.fill_ids(chain_dict()))
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["errors"], [])

    def test_not_an_object(self):
        report = authoring.inspect_chain(["x"])
        self.assertFalse(report["ok"])
        self.assertIn("对象", report["errors"][0]["message"])

    def test_dangling_jump_is_error(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["next"] = "不存在的节点"
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("不存在的节点" in m for m in error_codes(report)), report)

    def test_duplicate_node_id_is_error(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"].append({"name": "任务二", "nodes": [dict(d["tasks"][0]["nodes"][0])]})
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("重复" in m for m in error_codes(report)), report)
    def test_node_syntax_error_is_reported_with_node_name(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "def ("
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("节点一" in e["where"] for e in report["errors"]), report)

    def test_node_yield_is_reported(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "yield 1"
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("yield" in m for m in error_codes(report)), report)

    def test_task_preamble_syntax_error(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["preamble"] = "def ("
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("preamble" in m for m in error_codes(report)), report)

    def test_chain_preamble_syntax_error(self):
        d = authoring.fill_ids(chain_dict(preamble="import"))
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("链 preamble" in e["where"] for e in report["errors"]), report)

    def test_nonlocal_without_binding_is_caught(self):
        """单查节点语法查不出来（预检会给它补假绑定），整任务编译才炸 —— 必须在这里拦。"""
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "nonlocal q\nq = 1"
        report = authoring.inspect_chain(d)
        self.assertFalse(report["ok"])
        self.assertTrue(any("nonlocal" in m for m in error_codes(report)), report)

    def test_nonlocal_with_binding_is_fine(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["preamble"] = "q = 0"
        d["tasks"][0]["nodes"][0]["code"] = "nonlocal q\nq = 1"
        self.assertTrue(authoring.inspect_chain(d)["ok"])

    def test_warns_about_empty_node(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["code"] = "  "
        report = authoring.inspect_chain(d)
        self.assertTrue(report["ok"])
        self.assertTrue(any("空的" in m for m in warning_texts(report)), report)

    def test_warns_about_duplicate_node_names(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"].append({"name": "节点一", "code": "pass"})
        report = authoring.inspect_chain(d)
        self.assertTrue(any("重名" in m for m in warning_texts(report)), report)

    def test_warns_about_jump_to_disabled_node(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["on_error"] = d["tasks"][0]["nodes"][0]["id"]
        d["tasks"][0]["nodes"][0]["enabled"] = False
        report = authoring.inspect_chain(d)
        self.assertTrue(any("已禁用" in m for m in warning_texts(report)), report)

    def test_warns_about_manual_with_next_run(self):
        d = authoring.fill_ids(chain_dict(next_run="2030-01-01T08:00:00"))
        report = authoring.inspect_chain(d)
        self.assertTrue(any("manual" in m for m in warning_texts(report)), report)

    def test_warns_about_chain_without_tasks(self):
        report = authoring.inspect_chain(authoring.fill_ids({"name": "空链", "tasks": []}))
        self.assertTrue(any("任务都没有" in m for m in warning_texts(report)), report)

    def test_warns_when_node_name_cannot_be_function_name(self):
        d = authoring.fill_ids(chain_dict())
        d["tasks"][0]["nodes"][0]["name"] = "type"  # 内建名
        report = authoring.inspect_chain(d)
        self.assertTrue(any("不能直接当函数名" in m for m in warning_texts(report)), report)

    def test_never_raises_on_garbage(self):
        for junk in (None, 3, "x", {"tasks": "不是数组"}, {"id": 5}):
            report = authoring.inspect_chain(junk)
            self.assertFalse(report["ok"])
            self.assertTrue(report["errors"])


class CheckCodeTest(unittest.TestCase):

    def test_node_ok(self):
        self.assertIsNone(authoring.check_code("x = 1", "node"))

    def test_node_syntax_error(self):
        self.assertIn("语法错误", authoring.check_code("def (", "node"))

    def test_node_yield_rejected(self):
        self.assertIn("yield", authoring.check_code("yield 1", "node"))

    def test_chain_preamble(self):
        self.assertIsNone(authoring.check_code("import os", "chain"))
        self.assertIn("语法错误", authoring.check_code("import", "chain"))

    def test_task_preamble(self):
        self.assertIsNone(authoring.check_code("y = 2", "task"))
        self.assertIn("语法错误", authoring.check_code("def (", "task"))
        # 任务 preamble 在函数体里，所以单独的 return 是合法的
        self.assertIsNone(authoring.check_code("return", "task"))

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            authoring.check_code("x = 1", "宇宙")


# --------------------------------------------------------------------------- 写命令

class WriteCommandTest(unittest.TestCase):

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

        # 回收站：测试里不去真调 shell32，直接删文件（返回 0 = 成功）
        def _send(path):
            try:
                os.unlink(path)
            except OSError:
                return 1
            return 0

        trash_patch = mock.patch("aris2.trash.send_to_trash", side_effect=_send)
        trash_patch.start()
        self.addCleanup(trash_patch.stop)

    # ------------------------------------------------------------------ 工具

    def chains_dir(self) -> Path:
        return Path(self._td.name) / "chains"

    def create(self, **kw) -> dict:
        return self.rt.handle("create_chain", {"chain": chain_dict(**kw)})["chain"]

    def reasons(self) -> list:
        return [d.get("reason") for name, d in self.events if name == "chains_changed"]

    # ------------------------------------------------------------------ create

    def test_create_fills_ids_and_writes_disk(self):
        got = self.rt.handle("create_chain", {"chain": chain_dict()})
        data = got["chain"]
        self.assertTrue(data["id"])
        self.assertTrue(data["tasks"][0]["id"])
        self.assertTrue(data["tasks"][0]["nodes"][0]["id"])
        self.assertTrue(got["validation"]["ok"], got["validation"])
        self.assertTrue((self.chains_dir() / ("%s.json" % data["id"])).is_file())
        self.assertEqual(len(self.rt.handle("list_chains")), 1)
        self.assertIn("create", self.reasons())

    def test_create_starts_rev_at_one(self):
        self.assertEqual(self.create()["rev"], 1)

    def test_create_rejects_existing_id(self):
        first = self.create()
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("create_chain", {"chain": chain_dict(id=first["id"])})
        self.assertEqual(ctx.exception.code, "chain_exists")

    def test_create_rejects_structural_error_and_writes_nothing(self):
        bad = chain_dict()
        bad["tasks"][0]["nodes"][0]["next"] = "不存在的节点"
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("create_chain", {"chain": bad})
        self.assertEqual(ctx.exception.code, "invalid_chain")
        self.assertEqual(self.rt.handle("list_chains"), [])
        self.assertEqual(list(self.chains_dir().glob("*.json")), [])

    def test_create_keeps_unknown_fields_on_disk(self):
        d = chain_dict(my_note="手写的")
        d["tasks"][0]["nodes"][0]["ui"] = {"x": 1}
        created = self.rt.handle("create_chain", {"chain": d})["chain"]
        self.assertEqual(created["my_note"], "手写的")
        self.assertEqual(created["tasks"][0]["nodes"][0]["ui"], {"x": 1})
        again = self.rt.handle("get_chain", {"key": created["id"]})
        self.assertEqual(again["my_note"], "手写的")

    def test_create_computes_next_run_for_daily(self):
        got = self.create(schedule={"mode": "daily", "times": ["08:00"]})
        self.assertTrue(got["next_run"])

    def test_create_saves_syntax_error_but_reports_it(self):
        """节点语法错不拦存盘（执行器容错），但必须在 validation 里报出来。"""
        d = chain_dict()
        d["tasks"][0]["nodes"][0]["code"] = "def ("
        got = self.rt.handle("create_chain", {"chain": d})
        self.assertFalse(got["validation"]["ok"])
        self.assertTrue(any("节点一" in e["where"] for e in got["validation"]["errors"]))

    # ------------------------------------------------------------------ update

    def test_update_changes_name_and_keeps_ids(self):
        created = self.create()
        node_id = created["tasks"][0]["nodes"][0]["id"]
        created["name"] = "改过的"
        got = self.rt.handle("update_chain", {"chain": created})
        self.assertEqual(got["chain"]["name"], "改过的")
        self.assertEqual(got["chain"]["tasks"][0]["nodes"][0]["id"], node_id)
        self.assertEqual(got["chain"]["rev"], created["rev"] + 1)
        self.assertEqual(
            self.rt.handle("get_chain", {"key": created["id"]})["name"], "改过的"
        )

    def test_update_keeps_unknown_fields(self):
        created = self.create(my_note="手写的")
        created["name"] = "改过的"
        got = self.rt.handle("update_chain", {"chain": created})
        self.assertEqual(got["chain"]["my_note"], "手写的")

    def test_update_requires_id(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": chain_dict()})
        self.assertEqual(ctx.exception.code, "bad_args")

    def test_update_unknown_id(self):
        d = chain_dict(id="没有这条")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": d})
        self.assertEqual(ctx.exception.code, "chain_not_found")

    def test_update_fills_id_for_new_node(self):
        created = self.create()
        created["tasks"][0]["nodes"].append({"name": "新节点", "code": "pass"})
        got = self.rt.handle("update_chain", {"chain": created})
        ids = [n["id"] for n in got["chain"]["tasks"][0]["nodes"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_update_rejects_structural_error_and_keeps_disk(self):
        created = self.create()
        broken = dict(created)
        broken["tasks"] = [dict(created["tasks"][0])]
        broken["tasks"][0]["nodes"] = [dict(created["tasks"][0]["nodes"][0])]
        broken["tasks"][0]["nodes"][0]["next"] = "不存在的节点"
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": broken})
        self.assertEqual(ctx.exception.code, "invalid_chain")
        self.assertEqual(self.rt.handle("get_chain", {"key": created["id"]})["rev"],
                         created["rev"])

    def test_update_conflict_on_stale_rev(self):
        created = self.create()
        stale = created["rev"]
        created["name"] = "别人改的"
        self.rt.handle("update_chain", {"chain": created})
        mine = dict(created, name="我改的")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("update_chain", {"chain": mine, "expected_rev": stale})
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertEqual(
            self.rt.handle("get_chain", {"key": created["id"]})["name"], "别人改的"
        )

    def test_update_ok_with_fresh_rev(self):
        created = self.create()
        fresh = self.rt.handle("get_chain", {"key": created["id"]})
        fresh["name"] = "我改的"
        got = self.rt.handle("update_chain", {"chain": fresh, "expected_rev": fresh["rev"]})
        self.assertEqual(got["chain"]["name"], "我改的")

    def test_update_conflict_on_stale_updated_at(self):
        created = self.create()
        mine = dict(created, name="我改的")
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle(
                "update_chain",
                {"chain": mine, "expected_updated_at": "2000-01-01T00:00:00"},
            )
        self.assertEqual(ctx.exception.code, "conflict")

    def test_update_recomputes_next_run_when_schedule_changes(self):
        created = self.create()
        self.assertIsNone(created["next_run"])
        created["schedule"] = {"mode": "daily", "times": ["08:00"]}
        got = self.rt.handle("update_chain", {"chain": created})
        self.assertTrue(got["chain"]["next_run"])

    def test_update_respects_explicit_next_run(self):
        created = self.create()
        created["schedule"] = {"mode": "daily", "times": ["08:00"]}
        created["next_run"] = "2030-01-01T08:00:00"
        got = self.rt.handle("update_chain", {"chain": created})
        self.assertEqual(got["chain"]["next_run"], "2030-01-01T08:00:00")

    def test_update_does_not_touch_a_running_chain(self):
        """运行中的链用内存快照：改盘不影响这次运行。"""
        created = self.create()
        d = chain_dict(id=created["id"])
        d["tasks"][0]["nodes"][0]["code"] = "import time\ntime.sleep(0.6)"
        self.rt.handle("update_chain", {"chain": d})
        self.rt.handle("run_chain", {"key": created["id"]})
        time.sleep(0.15)
        edited = self.rt.handle("get_chain", {"key": created["id"]})
        edited["name"] = "运行中改的"
        got = self.rt.handle("update_chain", {"chain": edited})
        self.assertIsNotNone(got["running"])
        self.assertEqual(got["chain"]["name"], "运行中改的")
        deadline = time.time() + 5
        while time.time() < deadline:
            with self.rt._lock:
                if not self.rt._runs:
                    break
            time.sleep(0.02)
        hist = self.rt.handle("get_history", {"key": created["id"], "limit": 1})
        self.assertEqual(hist[0]["status"], "ok")

    # ------------------------------------------------------------------ delete

    def test_delete_removes_file_and_emits_event(self):
        created = self.create()
        got = self.rt.handle("delete_chain", {"key": created["id"]})
        self.assertTrue(got["deleted"])
        self.assertFalse(got["running"])
        self.assertEqual(self.rt.handle("list_chains"), [])
        self.assertFalse((self.chains_dir() / ("%s.json" % created["id"])).exists())
        self.assertIn("delete", self.reasons())

    def test_delete_by_name(self):
        self.create(name="按名字删")
        self.assertTrue(self.rt.handle("delete_chain", {"key": "按名字删"})["deleted"])

    def test_delete_unknown_key(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("delete_chain", {"key": "没有这条"})
        self.assertEqual(ctx.exception.code, "chain_not_found")

    def test_delete_reports_failure_instead_of_silently_deleting(self):
        created = self.create()
        with mock.patch("aris2.trash.send_to_trash", return_value=1):
            with self.assertRaises(CommandError) as ctx:
                self.rt.handle("delete_chain", {"key": created["id"]})
        self.assertEqual(ctx.exception.code, "delete_failed")
        self.assertTrue((self.chains_dir() / ("%s.json" % created["id"])).is_file())

    # ------------------------------------------------------------------ validate / check_code

    def test_validate_does_not_write(self):
        report = self.rt.handle("validate_chain", {"chain": chain_dict()})
        self.assertTrue(report["ok"])
        self.assertEqual(list(self.chains_dir().glob("*.json")), [])

    def test_validate_reports_problems(self):
        d = chain_dict()
        d["tasks"][0]["nodes"][0]["next"] = "不存在的节点"
        report = self.rt.handle("validate_chain", {"chain": d})
        self.assertFalse(report["ok"])

    def test_check_code_command(self):
        self.assertEqual(self.rt.handle("check_code", {"code": "x = 1"}),
                         {"ok": True, "error": None})
        got = self.rt.handle("check_code", {"code": "def (", "kind": "node"})
        self.assertFalse(got["ok"])
        self.assertIn("语法错误", got["error"])

    def test_check_code_bad_kind(self):
        with self.assertRaises(CommandError) as ctx:
            self.rt.handle("check_code", {"code": "x = 1", "kind": "宇宙"})
        self.assertEqual(ctx.exception.code, "bad_args")

    # ------------------------------------------------------------------ 参数与开关

    def test_chain_arg_must_be_object(self):
        for cmd in ("create_chain", "update_chain", "validate_chain"):
            with self.assertRaises(CommandError) as ctx:
                self.rt.handle(cmd, {"chain": "不是对象"})
            self.assertEqual(ctx.exception.code, "bad_args", cmd)

    def test_tail_log_chain_still_takes_a_string(self):
        """``chain`` 在 tail_log 里仍然是字符串 —— 按命令覆盖类型不能误伤。"""
        created = self.create()
        got = self.rt.handle("tail_log", {"chain": created["id"], "n": 5})
        self.assertIsInstance(got, list)
        self.assertTrue(all(r["chain_id"] == created["id"] for r in got))

    def test_write_disabled_blocks_writes_but_not_reads(self):
        created = self.create()
        self.cfg.set("ipc.allow_write", False)
        for cmd, args in (
            ("create_chain", {"chain": chain_dict()}),
            ("update_chain", {"chain": created}),
            ("delete_chain", {"key": created["id"]}),
        ):
            with self.assertRaises(CommandError) as ctx:
                self.rt.handle(cmd, args)
            self.assertEqual(ctx.exception.code, "write_disabled", cmd)
        # 读命令照常
        self.assertEqual(len(self.rt.handle("list_chains")), 1)
        # 校验不算写
        self.assertTrue(self.rt.handle("validate_chain", {"chain": chain_dict()})["ok"])

    # ------------------------------------------------------------------ 事件

    def test_save_from_node_emits_chains_changed(self):
        created = self.create()
        self.events.clear()
        chain = Chain.from_dict(created)
        chain.name = "节点改的"
        self.rt.save_chain(chain)
        self.assertIn("save", self.reasons())

    def test_external_file_change_emits_rescan(self):
        created = self.create()
        path = self.chains_dir() / ("%s.json" % created["id"])
        text = path.read_text(encoding="utf-8").replace("测试链", "外部改的")
        path.write_text(text, encoding="utf-8")
        self.events.clear()
        self.rt.refresh_chains()
        self.assertIn("rescan", self.reasons())

    def test_noop_reload_does_not_emit(self):
        self.create()
        self.events.clear()
        self.rt.refresh_chains(force=True)
        self.assertEqual(self.reasons(), [])

    def test_chains_changed_is_in_default_events(self):
        from aris2.ipc.server import DEFAULT_EVENTS
        self.assertIn("chains_changed", DEFAULT_EVENTS)
