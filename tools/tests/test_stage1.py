"""阶段 1 自测：配置 / 模型 / 图 / 日志总线 / 存储。

覆盖（每条都对应蓝图 5.1 的验收项）：
  - schema 往返、未知键保留、schema 版本过新拒绝
  - 校验：缺字段、类型错、id 重复、跳转指向不存在的节点、on_fail 非法、max_visits < 1
    （自跳允许，靠 max_visits 兜底）
  - schedule 四种 mode 的合法性
  - 快照独立性（运行中的链不受磁盘改动影响的基础）
  - 祖先 / 后代 / 顺序回落 / 未知引用
  - 日志：级别过滤、tail 各维度过滤、订阅与取消、坏订阅者不搞崩 emit、环形上限、clear
  - 存储：原子保存、坏文件跳过、id 重复、文件名不认只认内容、scan_signature 变化、删除
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from aris2 import config as cfgmod
from aris2 import graph
from aris2.errors import (
    ChainNotFound,
    ConfigError,
    NodeNotFound,
    SchemaError,
    TaskNotFound,
    ValidationError,
)
from aris2.logbus import LogBus
from aris2.models import (
    FAIL_TASK,
    KIND_TEMP,
    MODE_DAILY,
    MODE_INTERVAL,
    MODE_ONCE,
    Chain,
    Node,
    Schedule,
    Task,
    iso_to_ts,
    new_id,
    ts_to_iso,
)
from aris2.store import ChainStore


# --------------------------------------------------------------------------- 夹具

def make_node(nid: str, name: str = "", **kw) -> dict:
    d = {"id": nid, "name": name or nid, "code": "pass"}
    d.update(kw)
    return d


def make_chain_dict(**kw) -> dict:
    d = {
        "schema": 1,
        "id": "chain-1",
        "name": "测试链",
        "kind": "normal",
        "enabled": True,
        "schedule": {"mode": "manual"},
        "next_run": None,
        "tasks": [
            {
                "id": "task-1",
                "name": "任务一",
                "retry": 0,
                "enabled": True,
                "nodes": [
                    make_node("n1", "起点"),
                    make_node("n2", "第二步"),
                    make_node("n3", "第三步"),
                ],
            }
        ],
    }
    d.update(kw)
    return d


def make_task(nodes: list) -> Task:
    return Task.from_dict({"id": "t", "name": "t", "nodes": nodes})


# --------------------------------------------------------------------------- config

class ConfigTest(unittest.TestCase):

    def test_defaults_when_file_missing(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = cfgmod.Config.load(Path(td) / "nope.json")
            self.assertEqual(cfg.get("general.max_parallel"), 2)
            self.assertEqual(cfg.get("log.level"), "info")
            self.assertEqual(cfg.get("ipc.port_first"), 47800)
            self.assertEqual(cfg.get("exec.max_node_visits"), 100)
            self.assertEqual(cfg.warnings, [])

    def test_deep_merge_keeps_untouched_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text(json.dumps({"log": {"level": "debug"}}), encoding="utf-8")
            cfg = cfgmod.Config.load(p)
            self.assertEqual(cfg.get("log.level"), "debug")
            # 同组里没写的键仍然有默认值
            self.assertEqual(cfg.get("log.ring_size"), 5000)
            self.assertEqual(cfg.get("general.max_parallel"), 2)

    def test_retired_keys_dropped_on_load(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text(json.dumps({
                "llm": {"api_key": "sk-should-not-survive"},
                "email": {"llm_summary": True, "smtp": "x"},
                "general": {"minimize_to_tray": True, "max_parallel": 5},
            }), encoding="utf-8")
            cfg = cfgmod.Config.load(p)
            self.assertIsNone(cfg.get("llm"))
            self.assertIsNone(cfg.get("email.llm_summary"))
            self.assertIsNone(cfg.get("general.minimize_to_tray"))
            # 同组的其他键不受影响
            self.assertEqual(cfg.get("general.max_parallel"), 5)
            self.assertTrue(any("退休" in w for w in cfg.warnings))

    def test_bad_type_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text(json.dumps({"general": {"max_parallel": "很多"}}), encoding="utf-8")
            cfg = cfgmod.Config.load(p)
            self.assertEqual(cfg.get("general.max_parallel"), 2)
            self.assertTrue(any("类型不对" in w for w in cfg.warnings))

    def test_bool_is_not_accepted_as_int(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text(json.dumps({"general": {"max_parallel": True}}), encoding="utf-8")
            cfg = cfgmod.Config.load(p)
            self.assertEqual(cfg.get("general.max_parallel"), 2)

    def test_bad_json_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text("{ not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                cfgmod.Config.load(p)

    def test_top_level_must_be_object(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text("[1,2,3]", encoding="utf-8")
            with self.assertRaises(ConfigError):
                cfgmod.Config.load(p)

    def test_save_load_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = cfgmod.Config.load(p)
            cfg.set("log.level", "warn")
            cfg.set("general.max_parallel", 7)
            cfg.save()
            again = cfgmod.Config.load(p)
            self.assertEqual(again.get("log.level"), "warn")
            self.assertEqual(again.get("general.max_parallel"), 7)
            # 原子保存不该留下 .tmp
            self.assertFalse((Path(td) / "config.json.tmp").exists())

    def test_set_creates_intermediate_levels(self):
        cfg = cfgmod.Config()
        cfg.set("a.b.c", 1)
        self.assertEqual(cfg.get("a.b.c"), 1)
        self.assertIsNone(cfg.get("a.b.missing"))
        self.assertEqual(cfg.get("nope.deep", "fallback"), "fallback")

    def test_as_dict_is_a_copy(self):
        cfg = cfgmod.Config()
        d = cfg.as_dict()
        d["log"]["level"] = "debug"
        self.assertEqual(cfg.get("log.level"), "info")

    def test_data_dir_env_override(self):
        old = os.environ.get("ARIS_DATA_DIR")
        try:
            os.environ["ARIS_DATA_DIR"] = "Z:/tmp/aris-test-data"
            self.assertEqual(cfgmod.data_dir().name, "aris-test-data")
            self.assertEqual(cfgmod.chains_dir().name, "chains")
            self.assertEqual(cfgmod.temp_dir().name, ".temp")
            self.assertEqual(cfgmod.artifacts_dir().name, "artifacts")
            self.assertEqual(cfgmod.history_dir().name, "history")
            self.assertEqual(cfgmod.logs_dir().name, "logs")
            self.assertEqual(cfgmod.config_path().name, "config.json")
        finally:
            if old is None:
                os.environ.pop("ARIS_DATA_DIR", None)
            else:
                os.environ["ARIS_DATA_DIR"] = old


# --------------------------------------------------------------------------- models

class ModelRoundTripTest(unittest.TestCase):

    def test_round_trip(self):
        chain = Chain.from_dict(make_chain_dict())
        self.assertEqual(chain.id, "chain-1")
        self.assertEqual(len(chain.tasks), 1)
        self.assertEqual(len(chain.tasks[0].nodes), 3)
        again = Chain.from_dict(chain.to_dict())
        self.assertEqual(again.to_dict(), chain.to_dict())

    def test_unknown_keys_are_preserved(self):
        """字段只增不删：未知键必须活下来。"""
        d = make_chain_dict()
        d["future_field"] = {"x": 1}
        d["tasks"][0]["future_task_field"] = "keep-me"
        d["tasks"][0]["nodes"][0]["future_node_field"] = [1, 2]
        d["schedule"]["future_sched_field"] = True

        chain = Chain.from_dict(d)
        out = chain.to_dict()
        self.assertEqual(out["future_field"], {"x": 1})
        self.assertEqual(out["tasks"][0]["future_task_field"], "keep-me")
        self.assertEqual(out["tasks"][0]["nodes"][0]["future_node_field"], [1, 2])
        self.assertTrue(out["schedule"]["future_sched_field"])

    def test_known_keys_win_over_extra(self):
        chain = Chain.from_dict(make_chain_dict())
        chain._extra["name"] = "不该覆盖"
        self.assertEqual(chain.to_dict()["name"], "测试链")

    def test_snapshot_is_independent(self):
        chain = Chain.from_dict(make_chain_dict())
        snap = chain.snapshot()
        chain.tasks[0].nodes[0].code = "改过了"
        chain.tasks.append(Task(id="t2", name="新任务"))
        self.assertEqual(snap.tasks[0].nodes[0].code, "pass")
        self.assertEqual(len(snap.tasks), 1)

    def test_defaults_filled(self):
        chain = Chain.from_dict({"id": "c", "name": "n"})
        self.assertEqual(chain.kind, "normal")
        self.assertTrue(chain.enabled)
        self.assertEqual(chain.schedule.mode, "manual")
        self.assertIsNone(chain.next_run)
        self.assertEqual(chain.tasks, [])
        self.assertEqual(chain.schema, 1)


class ModelValidationTest(unittest.TestCase):

    def test_missing_id(self):
        d = make_chain_dict()
        del d["id"]
        with self.assertRaises(SchemaError):
            Chain.from_dict(d)

    def test_wrong_type(self):
        d = make_chain_dict()
        d["name"] = 123
        with self.assertRaises(SchemaError):
            Chain.from_dict(d)

    def test_schema_too_new(self):
        d = make_chain_dict(schema=99)
        with self.assertRaises(SchemaError) as ctx:
            Chain.from_dict(d)
        self.assertIn("请升级", str(ctx.exception))

    def test_duplicate_task_id(self):
        d = make_chain_dict()
        d["tasks"].append({"id": "task-1", "name": "重复", "nodes": []})
        with self.assertRaises(ValidationError) as ctx:
            Chain.from_dict(d).validate()
        self.assertIn("任务 id 重复", str(ctx.exception))

    def test_duplicate_node_id_across_tasks(self):
        d = make_chain_dict()
        d["tasks"].append({"id": "task-2", "name": "任务二",
                           "nodes": [make_node("n1", "撞名")]})
        with self.assertRaises(ValidationError) as ctx:
            Chain.from_dict(d).validate()
        self.assertIn("节点 id 重复", str(ctx.exception))

    def test_jump_to_unknown_node(self):
        d = make_chain_dict()
        d["tasks"][0]["nodes"][0]["next"] = "不存在"
        with self.assertRaises(ValidationError) as ctx:
            Chain.from_dict(d).validate()
        self.assertIn("指向不存在的节点", str(ctx.exception))

    def test_jump_to_other_task_node_rejected(self):
        """跳转必须指向同一个任务内的节点。"""
        d = make_chain_dict()
        d["tasks"][0]["nodes"][0]["next"] = "other-node"
        d["tasks"].append({"id": "task-2", "name": "任务二",
                           "nodes": [make_node("other-node", "别的任务")]})
        with self.assertRaises(ValidationError):
            Chain.from_dict(d).validate()

    def test_self_jump_allowed(self):
        """自跳允许 —— doc/15 §5.4 的「等待 + 重试循环」靠 on_error 跳回自己。"""
        d = make_chain_dict()
        d["tasks"][0]["nodes"][0]["next"] = "n1"
        d["tasks"][0]["nodes"][0]["on_error"] = "n1"
        d["tasks"][0]["nodes"][0]["max_visits"] = 5
        chain = Chain.from_dict(d)
        chain.validate()  # 不抛
        node = chain.tasks[0].nodes[0]
        self.assertEqual(node.next, node.id)
        self.assertEqual(node.on_error, node.id)

    def test_bad_on_fail(self):
        d = make_chain_dict()
        d["tasks"][0]["nodes"][0]["on_fail"] = "爆炸"
        with self.assertRaises(ValidationError) as ctx:
            Chain.from_dict(d).validate()
        self.assertIn("on_fail", str(ctx.exception))

    def test_max_visits_must_be_positive(self):
        d = make_chain_dict()
        d["tasks"][0]["nodes"][0]["max_visits"] = 0
        with self.assertRaises(ValidationError):
            Chain.from_dict(d).validate()

    def test_negative_retry(self):
        d = make_chain_dict()
        d["tasks"][0]["retry"] = -1
        with self.assertRaises(ValidationError):
            Chain.from_dict(d).validate()

    def test_bad_kind(self):
        with self.assertRaises(ValidationError):
            Chain.from_dict(make_chain_dict(kind="weird")).validate()

    def test_bad_next_run(self):
        with self.assertRaises(ValidationError):
            Chain.from_dict(make_chain_dict(next_run="明天")).validate()


class ScheduleTest(unittest.TestCase):

    def test_manual_default(self):
        Schedule.from_dict({}).validate()

    def test_bad_mode(self):
        with self.assertRaises(ValidationError):
            Schedule.from_dict({"mode": "weekly"}).validate()

    def test_daily_needs_times(self):
        with self.assertRaises(ValidationError):
            Schedule.from_dict({"mode": MODE_DAILY}).validate()

    def test_daily_bad_time(self):
        with self.assertRaises(ValidationError) as ctx:
            Schedule.from_dict({"mode": MODE_DAILY, "times": ["25:00"]}).validate()
        self.assertIn("HH:MM", str(ctx.exception))

    def test_daily_ok(self):
        Schedule.from_dict({"mode": MODE_DAILY, "times": ["08:00", "20:30"]}).validate()

    def test_interval_needs_positive(self):
        with self.assertRaises(ValidationError):
            Schedule.from_dict({"mode": MODE_INTERVAL, "every_hours": 0}).validate()
        Schedule.from_dict({"mode": MODE_INTERVAL, "every_hours": 20}).validate()

    def test_once_needs_valid_at(self):
        with self.assertRaises(ValidationError):
            Schedule.from_dict({"mode": MODE_ONCE}).validate()
        with self.assertRaises(ValidationError):
            Schedule.from_dict({"mode": MODE_ONCE, "at": "某天"}).validate()
        Schedule.from_dict({"mode": MODE_ONCE, "at": "2026-12-05T10:00:00"}).validate()

    def test_schedule_wrong_type(self):
        with self.assertRaises(SchemaError):
            Schedule.from_dict("manual")


class LookupTest(unittest.TestCase):

    def setUp(self):
        self.chain = Chain.from_dict(make_chain_dict())

    def test_find_task_by_id_and_name(self):
        self.assertEqual(self.chain.find_task("task-1").id, "task-1")
        self.assertEqual(self.chain.find_task("任务一").id, "task-1")
        self.assertEqual(self.chain.find_task("任务一".lower()).id, "task-1")

    def test_find_task_missing(self):
        with self.assertRaises(TaskNotFound):
            self.chain.find_task("没有这个")

    def test_ambiguous_task_name(self):
        self.chain.tasks.append(Task(id="task-2", name="任务一"))
        with self.assertRaises(ValidationError) as ctx:
            self.chain.find_task("任务一")
        self.assertIn("请改用 id", str(ctx.exception))

    def test_find_node(self):
        task, node = self.chain.find_node("task-1", "n2")
        self.assertEqual(task.id, "task-1")
        self.assertEqual(node.name, "第二步")

    def test_find_node_missing(self):
        with self.assertRaises(NodeNotFound):
            self.chain.find_node("task-1", "nope")

    def test_task_node_strict(self):
        with self.assertRaises(NodeNotFound):
            self.chain.tasks[0].node("nope")

    def test_is_temp_and_label(self):
        self.assertFalse(self.chain.is_temp)
        temp = Chain.from_dict(make_chain_dict(kind=KIND_TEMP))
        self.assertTrue(temp.is_temp)
        self.assertEqual(temp.label, "测试链")
        self.assertEqual(Chain(id="x", name="").label, "x")


class TimeHelperTest(unittest.TestCase):

    def test_iso_round_trip(self):
        ts = 1793800000.0
        self.assertAlmostEqual(iso_to_ts(ts_to_iso(ts)), ts, places=0)

    def test_bad_iso(self):
        with self.assertRaises(ValidationError):
            iso_to_ts("不是时间")

    def test_new_id_unique(self):
        self.assertNotEqual(new_id(), new_id())
        self.assertEqual(len(new_id()), 36)


# --------------------------------------------------------------------------- graph

class GraphTest(unittest.TestCase):

    def _task(self, specs) -> Task:
        """specs: [(id, next, on_error), ...]"""
        return make_task([
            make_node(nid, nid, **({"next": n} if n else {}), **({"on_error": e} if e else {}))
            for nid, n, e in specs
        ])

    def test_successors_dedup_and_order(self):
        t = self._task([("a", "b", "b"), ("b", None, None)])
        self.assertEqual(graph.successors(t, "a"), ["b"])

    def test_successors_ignores_unknown_target(self):
        t = self._task([("a", "ghost", None)])
        self.assertEqual(graph.successors(t, "a"), [])

    def test_descendants_includes_self(self):
        t = self._task([("a", "b", None), ("b", None, None), ("c", None, None)])
        self.assertEqual(graph.descendants(t, "a"), {"a", "b"})
        self.assertEqual(graph.descendants(t, "b"), {"b"})
        self.assertEqual(graph.descendants(t, "c"), {"c"})

    def test_descendants_follows_on_error(self):
        t = self._task([("a", None, "b"), ("b", None, None)])
        self.assertEqual(graph.descendants(t, "a"), {"a", "b"})

    def test_descendants_handles_cycle(self):
        t = self._task([("a", "b", None), ("b", "a", None)])
        self.assertEqual(graph.descendants(t, "a"), {"a", "b"})
        self.assertEqual(graph.descendants(t, "b"), {"a", "b"})

    def test_descendants_of_unknown(self):
        t = self._task([("a", None, None)])
        self.assertEqual(graph.descendants(t, "ghost"), set())

    def test_ancestors_excludes_self(self):
        t = self._task([("a", "b", None), ("b", "c", None), ("c", None, None)])
        self.assertEqual(graph.ancestors(t, "c"), {"a", "b"})
        self.assertEqual(graph.ancestors(t, "a"), set())

    def test_ancestors_of_cycle_member(self):
        t = self._task([("a", "b", None), ("b", "a", None)])
        self.assertEqual(graph.ancestors(t, "a"), {"b"})

    def test_console_rule_rejects_jump_to_ancestor(self):
        """控制台从 b 开始跑：b 和它的下级 c 允许，跳回上级 a 必须被拒。"""
        t = self._task([("a", "b", None), ("b", "c", None), ("c", "a", None)])
        allowed = graph.console_scope(t, "b")
        self.assertEqual(allowed, {"b", "c"})
        self.assertNotIn("a", allowed)
        self.assertIn("a", graph.upstream(t, "b"))
        self.assertTrue(graph.is_upstream(t, "b", "a"))
        self.assertFalse(graph.is_upstream(t, "b", "c"))

    def test_console_scope_acyclic(self):
        """无环图里，「更上级」就等于严格祖先。"""
        t = self._task([("a", "b", None), ("b", "c", None), ("c", None, None)])
        self.assertEqual(graph.console_scope(t, "b"), {"b", "c"})
        self.assertEqual(graph.upstream(t, "b"), {"a"})
        self.assertEqual(graph.console_scope(t, "a"), {"a", "b", "c"})
        self.assertEqual(graph.upstream(t, "a"), set())

    def test_console_scope_allows_rollback_within_subtree(self):
        """b ↔ c 互跳（子树内相对回退）必须允许 —— 用户明确要这个。"""
        t = self._task([("a", "b", None), ("b", "c", None), ("c", "b", None)])
        self.assertEqual(graph.console_scope(t, "b"), {"b", "c"})
        self.assertEqual(graph.upstream(t, "b"), {"a"})

    def test_console_scope_start_node_always_allowed(self):
        t = self._task([("a", "b", None), ("b", None, None)])
        self.assertIn("b", graph.console_scope(t, "b"))

    def test_console_scope_of_unknown_node(self):
        t = self._task([("a", None, None)])
        self.assertEqual(graph.console_scope(t, "ghost"), set())
        self.assertEqual(graph.upstream(t, "ghost"), set())

    def test_upstream_uses_declaration_order(self):
        """祖先声明在后面、但从 X 走不到它 → 不影响，本來就跳不过去。"""
        t = self._task([("b", None, None), ("a", "b", None)])
        self.assertEqual(graph.ancestors(t, "b"), {"a"})
        self.assertEqual(graph.upstream(t, "b"), set())
        self.assertEqual(graph.console_scope(t, "b"), {"b"})

    def test_upstream_known_limitation_with_cycle(self):
        """已知局限：祖先声明在 X 之后、且有环能绕回去 → 会被当成「下面的节点」放行。

        文档里写明了这一点。正常按顺序写节点不会遇到。
        """
        # 声明顺序 b, c, a；边 b→c, c→a, a→b
        t = self._task([("b", "c", None), ("c", "a", None), ("a", "b", None)])
        self.assertEqual(graph.descendants(t, "b"), {"a", "b", "c"})
        self.assertEqual(graph.ancestors(t, "b"), {"a", "c"})
        self.assertEqual(graph.upstream(t, "b"), set())
        self.assertEqual(graph.console_scope(t, "b"), {"a", "b", "c"})

        # 同样三条边，但按 a, b, c 声明 → a 被正确识别为更上级并排除
        t2 = self._task([("a", "b", None), ("b", "c", None), ("c", "a", None)])
        self.assertEqual(graph.upstream(t2, "b"), {"a"})
        self.assertEqual(graph.console_scope(t2, "b"), {"b", "c"})

    def test_ordered_ids_and_first_enabled(self):
        t = make_task([
            make_node("a", enabled=False),
            make_node("b"),
            make_node("c", enabled=False),
            make_node("d"),
        ])
        self.assertEqual(graph.ordered_ids(t), ["b", "d"])
        self.assertEqual(graph.first_enabled(t).id, "b")

    def test_first_enabled_all_disabled(self):
        t = make_task([make_node("a", enabled=False)])
        self.assertIsNone(graph.first_enabled(t))

    def test_sequential_next(self):
        t = self._task([("a", None, None), ("b", None, None), ("c", None, None)])
        self.assertEqual(graph.sequential_next(t, "a"), "b")
        self.assertEqual(graph.sequential_next(t, "b"), "c")
        self.assertIsNone(graph.sequential_next(t, "c"))

    def test_sequential_next_skips_disabled_and_blocked(self):
        t = make_task([
            make_node("a"),
            make_node("b", enabled=False),
            make_node("c"),
            make_node("d"),
        ])
        self.assertEqual(graph.sequential_next(t, "a"), "c")
        self.assertEqual(graph.sequential_next(t, "a", skip={"c"}), "d")
        self.assertIsNone(graph.sequential_next(t, "a", skip={"c", "d"}))

    def test_sequential_next_of_unknown(self):
        t = self._task([("a", None, None)])
        self.assertIsNone(graph.sequential_next(t, "ghost"))

    def test_unknown_refs(self):
        t = self._task([("a", "ghost", "phantom")])
        self.assertEqual(sorted(graph.unknown_refs(t)), [("a", "next"), ("a", "on_error")])

    def test_node_index(self):
        t = self._task([("a", None, None)])
        self.assertEqual(sorted(graph.node_index(t)), ["a"])


# --------------------------------------------------------------------------- logbus

class LogBusTest(unittest.TestCase):

    def test_level_filter(self):
        bus = LogBus(level="warn")
        self.assertIsNone(bus.debug("看不见"))
        self.assertIsNotNone(bus.warn("看得见"))
        self.assertIsNotNone(bus.error("看得见"))
        self.assertEqual(bus.size(), 2)

    def test_unknown_level_falls_back_to_info(self):
        bus = LogBus(level="info")
        rec = bus.emit("胡说", "msg")
        self.assertEqual(rec.level, "info")

    def test_set_level(self):
        bus = LogBus(level="info")
        bus.set_level("debug")
        self.assertIsNotNone(bus.debug("现在看得见"))
        with self.assertRaises(ValueError):
            bus.set_level("nope")

    def test_tail_filters(self):
        bus = LogBus(level="debug")
        bus.info("a", chain_id="c1", task_id="t1", node_id="n1", run_id="r1")
        bus.warn("b", chain_id="c1", task_id="t2", node_id="n2", run_id="r1")
        bus.error("c", chain_id="c2", task_id="t1", node_id="n1", run_id="r2")
        self.assertEqual([r.msg for r in bus.tail()], ["a", "b", "c"])
        self.assertEqual([r.msg for r in bus.tail(chain_id="c1")], ["a", "b"])
        self.assertEqual([r.msg for r in bus.tail(task_id="t1")], ["a", "c"])
        self.assertEqual([r.msg for r in bus.tail(node_id="n2")], ["b"])
        self.assertEqual([r.msg for r in bus.tail(run_id="r1")], ["a", "b"])
        self.assertEqual([r.msg for r in bus.tail(level="warn")], ["b", "c"])

    def test_tail_limit_and_order(self):
        bus = LogBus(level="debug")
        for i in range(10):
            bus.info("m%d" % i)
        got = bus.tail(3)
        self.assertEqual([r.msg for r in got], ["m7", "m8", "m9"])
        self.assertEqual(bus.tail(0), [])

    def test_ring_size_cap(self):
        bus = LogBus(ring_size=3, level="debug")
        for i in range(10):
            bus.info("m%d" % i)
        self.assertEqual(bus.size(), 3)
        self.assertEqual([r.msg for r in bus.tail()], ["m7", "m8", "m9"])

    def test_subscribe_and_cancel(self):
        bus = LogBus(level="debug")
        got = []
        cancel = bus.subscribe(got.append)
        bus.info("一")
        cancel()
        bus.info("二")
        self.assertEqual([r.msg for r in got], ["一"])
        cancel()  # 重复取消不该抛

    def test_broken_subscriber_does_not_break_emit(self):
        bus = LogBus(level="debug")
        good = []

        def bad(_rec):
            raise RuntimeError("我坏了")

        bus.subscribe(bad)
        bus.subscribe(good.append)
        rec = bus.emit("info", "还要能写")
        self.assertIsNotNone(rec)
        self.assertEqual([r.msg for r in good], ["还要能写"])
        self.assertEqual(bus.size(), 1)

    def test_sink_called(self):
        got = []
        bus = LogBus(level="debug", sink=got.append)
        bus.info("落盘")
        self.assertEqual([r.msg for r in got], ["落盘"])

    def test_clear(self):
        bus = LogBus(level="debug")
        bus.info("a", chain_id="c1")
        bus.info("b", chain_id="c2")
        self.assertEqual(bus.clear(chain_id="c1"), 1)
        self.assertEqual([r.msg for r in bus.tail()], ["b"])
        self.assertEqual(bus.clear(), 1)
        self.assertEqual(bus.size(), 0)

    def test_record_to_dict(self):
        bus = LogBus(level="debug")
        rec = bus.info("msg", chain_id="c", task_id="t", node_id="n", run_id="r")
        d = rec.to_dict()
        self.assertEqual(d["msg"], "msg")
        self.assertEqual(d["chain_id"], "c")
        self.assertEqual(d["task_id"], "t")
        self.assertEqual(d["node_id"], "n")
        self.assertEqual(d["run_id"], "r")
        self.assertEqual(d["level"], "info")
        self.assertIsInstance(d["ts"], float)


# --------------------------------------------------------------------------- store

class StoreTest(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name) / "chains"
        self.store = ChainStore(self.root)
        self.store.ensure()

    def tearDown(self):
        self._td.cleanup()

    def test_create_and_load(self):
        chain = self.store.create("新链")
        self.assertTrue(self.store.exists(chain.id))
        loaded = self.store.load(chain.id)
        self.assertEqual(loaded.name, "新链")
        self.assertEqual(loaded.id, chain.id)
        self.assertEqual(len(chain.id), 36)

    def test_create_rejects_explicit_id(self):
        with self.assertRaises(ValueError):
            self.store.create("x", id="我指定的")

    def test_path_for(self):
        self.assertEqual(self.store.path_for("abc").name, "abc.json")

    def test_save_then_modify_then_reload(self):
        chain = self.store.create("链")
        chain.name = "改名了"
        chain.tasks.append(Task(id="t1", name="任务", nodes=[Node(id="n1", name="节点")]))
        self.store.save(chain)

        loaded = self.store.load(chain.id)
        self.assertEqual(loaded.name, "改名了")
        self.assertEqual(len(loaded.tasks), 1)
        self.assertEqual(loaded.tasks[0].nodes[0].id, "n1")

    def test_save_is_atomic_no_tmp_left(self):
        chain = self.store.create("链")
        self.store.save(chain)
        leftovers = [p.name for p in self.root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_load_missing_raises(self):
        with self.assertRaises(ChainNotFound):
            self.store.load("没有这条")

    def test_filename_is_ignored_content_id_wins(self):
        """人工把文件改成别的名字也能正常加载。"""
        chain = self.store.create("链")
        old = self.store.path_for(chain.id)
        renamed = self.root / "我随手起的名字.json"
        os.replace(old, renamed)

        self.assertTrue(self.store.exists(chain.id))
        loaded = self.store.load(chain.id)
        self.assertEqual(loaded.id, chain.id)

        # 再保存应该写回同一个（人工起的）路径，不新建文件
        self.store.save(loaded)
        self.assertTrue(renamed.exists())
        self.assertFalse(old.exists())

    def test_load_all_skips_bad_files(self):
        good = self.store.create("好的")
        (self.root / "broken.json").write_text("{ 不是 json", encoding="utf-8")
        (self.root / "empty.json").write_text("   ", encoding="utf-8")
        (self.root / "no-id.json").write_text(json.dumps({"name": "没 id"}), encoding="utf-8")
        (self.root / "invalid.json").write_text(json.dumps(make_chain_dict(
            id="inv", tasks=[{"id": "t", "name": "t",
                              "nodes": [make_node("n", next="ghost")]}])),
            encoding="utf-8")

        chains, errors = self.store.load_all()
        self.assertEqual(list(chains), [good.id])
        self.assertEqual(len(errors), 4)
        self.assertTrue(any("不是合法 JSON" in e for e in errors))
        self.assertTrue(any("是空的" in e for e in errors))
        self.assertTrue(any("缺少字段 id" in e for e in errors))
        self.assertTrue(any("指向不存在的节点" in e for e in errors))

    def test_load_all_duplicate_id(self):
        chain = self.store.create("链")
        dup = dict(chain.to_dict())
        (self.root / "dup.json").write_text(json.dumps(dup), encoding="utf-8")
        chains, errors = self.store.load_all()
        self.assertEqual(len(chains), 1)
        self.assertTrue(any("id 重复" in e for e in errors))

    def test_load_all_empty_dir(self):
        chains, errors = self.store.load_all()
        self.assertEqual(chains, {})
        self.assertEqual(errors, [])

    def test_load_all_missing_dir(self):
        store = ChainStore(Path(self._td.name) / "不存在")
        chains, errors = store.load_all()
        self.assertEqual(chains, {})
        self.assertEqual(errors, [])

    def test_save_rejects_invalid_chain(self):
        chain = Chain(id="c", name="c")
        chain.tasks.append(Task(id="t", name="t", nodes=[
            Node(id="n", name="n", next="ghost"),
        ]))
        with self.assertRaises(ValidationError):
            self.store.save(chain)

    def test_delete_permanent(self):
        chain = self.store.create("链")
        self.assertTrue(self.store.delete(chain.id, to_trash=False))
        self.assertFalse(self.store.exists(chain.id))

    def test_delete_missing_returns_false(self):
        self.assertFalse(self.store.delete("没有这条", to_trash=False))

    def test_scan_signature_changes(self):
        sig0 = self.store.scan_signature()
        chain = self.store.create("链")
        sig1 = self.store.scan_signature()
        self.assertNotEqual(sig0, sig1)
        self.assertEqual(self.store.scan_signature(), sig1)

        chain.name = "改名"
        self.store.save(chain)
        sig2 = self.store.scan_signature()
        self.assertNotEqual(sig1, sig2)

        self.store.delete(chain.id, to_trash=False)
        self.assertNotEqual(sig2, self.store.scan_signature())

    def test_scan_signature_ignores_tmp(self):
        (self.root / "x.json.tmp").write_text("{}", encoding="utf-8")
        self.assertEqual(self.store.scan_signature(), ())

    def test_temp_chain_is_just_a_kind(self):
        """临时链与正常链同目录同格式。"""
        temp = self.store.create("临时链", kind=KIND_TEMP)
        normal = self.store.create("正常链")
        chains, errors = self.store.load_all()
        self.assertEqual(errors, [])
        self.assertTrue(chains[temp.id].is_temp)
        self.assertFalse(chains[normal.id].is_temp)


if __name__ == "__main__":
    unittest.main()
