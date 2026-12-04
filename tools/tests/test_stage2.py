"""阶段 2 自测（上）：执行语义。

命名空间 / 变量规范 / 顺序与跳转 / 两类失败 / 环与重试 / 节点不隔离 /
语法错误 / 控制台暴露 / 停止。

链自修改、内置能力、快照隔离在 `test_stage2b.py`。
"""

from __future__ import annotations

import threading
import unittest

from aris2.core.executor import (
    CHAIN_FAILED,
    CHAIN_OK,
    CHAIN_STOPPED,
    STATUS_ABORT,
    STATUS_FAIL,
    STATUS_OK,
    STATUS_STOPPED,
    TASK_ABORTED,
    TASK_FAILED,
    TASK_OK,
    TASK_SKIPPED,
)
from aris2.core.namespace import DONE_PREFIX, NODE_FN_NAME, VarHelper, compile_node, promote
from aris2.errors import CommandError
from helpers import chain, msgs, node, node_statuses, run, set_stop_later, task


# --------------------------------------------------------------------------- 命名空间

class NamespaceTest(unittest.TestCase):

    def test_compile_wraps_into_function(self):
        code_obj = compile_node("x = 1", "<t>")
        ns = {}
        exec(code_obj, ns)
        self.assertIn(NODE_FN_NAME, ns)
        self.assertTrue(callable(ns[NODE_FN_NAME]))

    def test_compile_empty_code_is_pass(self):
        class _Stub:
            def __init__(self):
                self.promoted = None

            def _promote(self, local_ns):
                self.promoted = local_ns

        ns = {}
        exec(compile_node("", "<t>"), ns)
        stub = _Stub()
        ns[NODE_FN_NAME](stub, stub)  # 不该抛
        self.assertEqual(stub.promoted, {"ctx": stub, "__aris_ctx__": stub})

    def test_compile_handles_tabs(self):
        ns = {}
        exec(compile_node("if True:\n\tx = 1\n", "<t>"), ns)

    def test_compile_syntax_error(self):
        with self.assertRaises(SyntaxError):
            compile_node("x = 1\ny = (((\n", "<t>")

    def test_promote_skips_underscore_and_ctx(self):
        ns = {}
        promote(ns, {"a": 1, "_hidden": 2, "ctx": 3})
        self.assertEqual(ns, {"a": 1})

    def test_promote_warns_on_protected_name(self):
        ns = {"log": object()}
        warns = []
        clobbered = promote(ns, {"log": 1}, warn=warns.append)
        self.assertEqual(clobbered, ["log"])
        self.assertEqual(ns["log"], 1)
        self.assertTrue(any("注入名" in w for w in warns))


class VarHelperTest(unittest.TestCase):

    def setUp(self):
        self.root = {}
        self.var = VarHelper(self.root, task_id="t1", node_id="n1")

    def test_default_scope(self):
        self.var.set("k", 1)
        self.assertEqual(self.root, {"": {"k": 1}})
        self.assertEqual(self.var.get("k"), 1)

    def test_task_scope(self):
        self.var.set("k", 2, task="t1")
        self.assertEqual(self.root["t1"], {"k": 2})
        self.assertIsNone(self.var.get("k"))  # 默认作用域里没有

    def test_task_object_accepted(self):
        from aris2.models import Task

        self.var.set("k", 3, task=Task(id="t9", name="九"))
        self.assertEqual(self.root["t9"], {"k": 3})

    def test_resolve_task_by_name(self):
        var = VarHelper(self.root, resolve_task=lambda k: "t7" if k == "七" else None)
        var.set("k", 4, task="七")
        self.assertEqual(self.root["t7"], {"k": 4})

    def test_no_api_to_assign_level_one(self):
        """一级变量（任务 UUID 那个键）不能被赋值 —— 只能在里面增删改二级。"""
        self.assertFalse(hasattr(self.var, "set_scope"))
        self.var.set("k", 1, task="t1")
        self.var.clear(task="t1")
        self.assertIn("t1", self.root)  # 作用域还在，只是空了
        self.assertEqual(self.root["t1"], {})

    def test_clear_single_key(self):
        self.var.set("a", 1)
        self.var.set("b", 2)
        self.var.clear("a")
        self.assertEqual(self.var.list(), {"b": 2})

    def test_has_and_list_and_scopes(self):
        self.var.set("a", 1)
        self.var.set("b", 2, task="t1")
        self.assertTrue(self.var.has("a"))
        self.assertFalse(self.var.has("zzz"))
        self.assertEqual(self.var.list(), {"a": 1})
        self.assertEqual(sorted(self.var.scopes()), ["", "t1"])

    def test_done_marks_current_task_scope(self):
        self.var.done()
        self.assertTrue(self.var.is_done())
        self.assertEqual(self.root["t1"], {DONE_PREFIX + "n1": True})
        self.assertFalse(self.var.is_done("other"))

    def test_undone(self):
        self.var.done()
        self.var.undone()
        self.assertFalse(self.var.is_done())

    def test_rebind(self):
        self.var.rebind("t2", "n2")
        self.var.done()
        self.assertEqual(self.root["t2"], {DONE_PREFIX + "n2": True})


# --------------------------------------------------------------------------- 顺序与跳转

class FlowTest(unittest.TestCase):

    def test_sequential(self):
        c = chain([task("t1", [
            node("n1", "log.info('一')"),
            node("n2", "log.info('二')"),
            node("n3", "log.info('三')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(node_statuses(result), [
            ("n1", STATUS_OK), ("n2", STATUS_OK), ("n3", STATUS_OK),
        ])
        self.assertEqual([m for m in msgs(bus) if m in ("一", "二", "三")], ["一", "二", "三"])

    def test_log_carries_ids(self):
        c = chain([task("t1", [node("n1", "log.info('嗨')")])])
        _, _, bus, _, _ = run(c)
        rec = [r for r in bus.tail() if r.msg == "嗨"][0]
        self.assertEqual(rec.chain_id, "chain-1")
        self.assertEqual(rec.task_id, "t1")
        self.assertEqual(rec.node_id, "n1")
        self.assertEqual(rec.run_id, "run-1")

    def test_next_jump_skips_nodes(self):
        c = chain([task("t1", [
            node("n1", "log.info('一')", next="n3"),
            node("n2", "log.info('二')"),
            node("n3", "log.info('三')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual([m for m in msgs(bus) if m in ("一", "二", "三")], ["一", "三"])

    def test_next_ends_task_when_pointing_at_last(self):
        """next 指向最后一个节点 → 在它之后结束，不再顺序回落。"""
        c = chain([task("t1", [
            node("n1", "pass", next="n3"),
            node("n2", "raise RuntimeError('不该跑到我')"),
            node("n3", "log.info('三')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("三", msgs(bus))

    def test_on_error_jump(self):
        c = chain([task("t1", [
            node("n1", "raise RuntimeError('炸')", on_error="n3"),
            node("n2", "log.info('不该')"),
            node("n3", "log.info('补救')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual([m for m in msgs(bus) if m in ("不该", "补救")], ["补救"])
        self.assertEqual(result.tasks[0].status, TASK_FAILED)

    def test_normal_fail_falls_through_in_order(self):
        c = chain([task("t1", [
            node("n1", "fail('一失败')"),
            node("n2", "log.info('二')"),
            node("n3", "log.info('三')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(node_statuses(result), [
            ("n1", STATUS_FAIL), ("n2", STATUS_OK), ("n3", STATUS_OK),
        ])
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertEqual(result.status, CHAIN_FAILED)
        self.assertIn("二", msgs(bus))
        self.assertIn("三", msgs(bus))

    def test_fail_message_recorded(self):
        c = chain([task("t1", [node("n1", "fail('原因在这')"), node("n2", "pass")])])
        result, _, _, _, _ = run(c)
        self.assertIn("原因在这", result.tasks[0].nodes[0].error)

    def test_uncaught_exception_is_normal_fail(self):
        c = chain([task("t1", [
            node("n1", "raise ValueError('坏了')"),
            node("n2", "log.info('继续')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)
        self.assertIn("ValueError", result.tasks[0].nodes[0].error)
        self.assertIn("继续", msgs(bus))

    def test_abort_ends_task_and_chain_continues(self):
        c = chain([
            task("t1", [
                node("n1", "log.info('一')"),
                node("n2", "abort('游戏没起来')"),
                node("n3", "log.info('不该')"),
            ]),
            task("t2", [node("n4", "log.info('下一个任务')")]),
        ])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_ABORTED)
        self.assertEqual(result.tasks[0].nodes[-1].status, STATUS_ABORT)
        self.assertEqual(result.tasks[1].status, TASK_OK)
        self.assertNotIn("不该", msgs(bus))
        self.assertIn("下一个任务", msgs(bus))
        self.assertEqual(result.status, CHAIN_FAILED)

    def test_on_fail_task_config(self):
        c = chain([task("t1", [
            node("n1", "raise RuntimeError('炸')", on_fail="task"),
            node("n2", "log.info('不该')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_ABORTED)
        self.assertNotIn("不该", msgs(bus))

    def test_on_fail_task_config_applies_to_fail_call(self):
        c = chain([task("t1", [
            node("n1", "fail('也按完全失败')", on_fail="task"),
            node("n2", "log.info('不该')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_ABORTED)
        self.assertNotIn("不该", msgs(bus))

    def test_disabled_node_skipped(self):
        c = chain([task("t1", [
            node("n1", "log.info('一')"),
            node("n2", "log.info('不该')", enabled=False),
            node("n3", "log.info('三')"),
        ])])
        _, _, bus, _, _ = run(c)
        self.assertEqual([m for m in msgs(bus) if m in ("一", "不该", "三")], ["一", "三"])

    def test_disabled_task_skipped(self):
        c = chain([
            task("t1", [node("n1", "log.info('一')")], enabled=False),
            task("t2", [node("n2", "log.info('二')")]),
        ])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_SKIPPED)
        self.assertNotIn("一", msgs(bus))
        self.assertIn("二", msgs(bus))

    def test_empty_task_is_ok(self):
        c = chain([task("t1", [])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_OK)
        self.assertTrue(any("没有可运行的节点" in m for m in msgs(bus)))

    def test_unknown_jump_target_falls_through(self):
        """人工把文件改坏了：跳转目标不存在 → 记 error + 顺序回落，不能崩。"""
        c = chain([task("t1", [
            node("n1", "log.info('一')", next="ghost"),
            node("n2", "log.info('二')"),
        ])], validate=False)
        result, _, bus, _, _ = run(c)
        self.assertIn("二", msgs(bus))
        self.assertTrue(any("跳转目标不存在" in m for m in msgs(bus, "error")))


# --------------------------------------------------------------------------- 环与重试

class CycleAndRetryTest(unittest.TestCase):

    def test_cycle_bounded_by_max_visits(self):
        c = chain([task("t1", [
            node("n1", "pass", next="n2", max_visits=3),
            node("n2", "pass", next="n1"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertIn("超过最大访问次数", result.tasks[0].error)
        self.assertEqual(len(result.tasks[0].nodes), 6)  # n1、n2 各 3 趟

    def test_task_retry_with_is_done_skip(self):
        c = chain([task("t1", [
            node("n1", "if is_done():\n    log.info('跳过')\nelse:\n    done()\n    fail('第一次故意失败')"),
            node("n2", "log.info('二')"),
        ], retry=1)])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].attempts, 2)
        self.assertEqual(result.tasks[0].status, TASK_OK)
        self.assertIn("跳过", msgs(bus))

    def test_retry_not_used_when_ok(self):
        c = chain([task("t1", [node("n1", "pass")], retry=3)])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].attempts, 1)

    def test_abort_does_not_retry(self):
        c = chain([task("t1", [node("n1", "abort('不重试')")], retry=3)])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].attempts, 1)
        self.assertEqual(result.tasks[0].status, TASK_ABORTED)


# --------------------------------------------------------------------------- 节点不隔离

class IsolationTest(unittest.TestCase):

    def test_import_visible_in_later_node(self):
        c = chain([task("t1", [
            node("n1", "import math\nvalue = math.pi"),
            node("n2", "log.info(str(round(value, 2)))"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("3.14", msgs(bus))

    def test_global_penetrates_immediately(self):
        c = chain([task("t1", [
            node("n1", "global shared\nshared = '来自节点一'"),
            node("n2", "log.info(shared)"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("来自节点一", msgs(bus))

    def test_underscore_names_not_promoted(self):
        c = chain([task("t1", [
            node("n1", "_hidden = 1"),
            node("n2", "log.info(str(_hidden))"),
        ])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[1].status, STATUS_FAIL)
        self.assertIn("NameError", result.tasks[0].nodes[1].error)

    def test_locals_promoted_even_on_failure(self):
        c = chain([task("t1", [
            node("n1", "import json\nraise RuntimeError('炸')"),
            node("n2", "log.info(json.__name__)"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertIn("json", msgs(bus))

    def test_overwriting_injected_name_warns(self):
        c = chain([task("t1", [node("n1", "log = 1")])])
        _, _, bus, _, _ = run(c)
        self.assertTrue(any("注入名" in m for m in msgs(bus, "warn")))

    def test_node_can_return(self):
        c = chain([task("t1", [
            node("n1", "log.info('一')\nreturn\nlog.info('不该')"),
        ])])
        _, _, bus, _, _ = run(c)
        self.assertIn("一", msgs(bus))
        self.assertNotIn("不该", msgs(bus))

    def test_node_function_not_left_in_namespace(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, _, _, runner, _ = run(c)
        self.assertNotIn(NODE_FN_NAME, runner._ns)

    def test_sys_exit_zero_is_ok(self):
        c = chain([task("t1", [node("n1", "import sys\nsys.exit(0)")])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)

    def test_sys_exit_nonzero_is_fail(self):
        c = chain([task("t1", [node("n1", "import sys\nsys.exit(3)"), node("n2", "pass")])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)


class SyntaxErrorTest(unittest.TestCase):

    def test_syntax_error_is_normal_fail_not_crash(self):
        c = chain([task("t1", [
            node("n1", "x = ((("),
            node("n2", "log.info('继续')"),
        ])], validate=False)
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)
        self.assertIn("语法错误", result.tasks[0].nodes[0].error)
        self.assertIn("继续", msgs(bus))

    def test_syntax_error_reports_original_line(self):
        c = chain([task("t1", [node("n1", "x = 1\ny = (((")])], validate=False)
        result, _, _, _, _ = run(c)
        self.assertIn("第 2 行", result.tasks[0].nodes[0].error)


# --------------------------------------------------------------------------- 变量

class VarInNodeTest(unittest.TestCase):

    def test_two_scopes(self):
        c = chain([task("t1", [
            node("n1", "var.set('默认', 1)\nvar.set('任务内', 2, task=ctx.task_id)"),
            node("n2", "log.info('%s/%s' % (var.get('默认'), var.get('任务内', task=ctx.task_id)))"),
        ])])
        result, _, bus, runner, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("1/2", msgs(bus))
        self.assertEqual(runner._ns["__vars__"], {"": {"默认": 1}, "t1": {"任务内": 2}})

    def test_cross_task_scope(self):
        c = chain([
            task("t1", [node("n1", "var.set('共享', '来自任务一', task=ctx.task_id)")]),
            task("t2", [node("n2", "log.info(var.get('共享', task='t1'))")]),
        ])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("来自任务一", msgs(bus))

    def test_done_is_per_task(self):
        c = chain([
            task("t1", [node("n1", "done()")]),
            task("t2", [node("n2", "log.info(str(is_done()))")]),
        ])
        _, _, bus, _, _ = run(c)
        self.assertIn("False", msgs(bus))

    def test_var_raw_is_plain_dict(self):
        c = chain([task("t1", [node("n1", "var.raw['手写'] = {'a': 1}")])])
        _, _, _, runner, _ = run(c)
        self.assertEqual(runner._ns["__vars__"], {"手写": {"a": 1}})


# --------------------------------------------------------------------------- 控制台

class ConsoleTest(unittest.TestCase):

    def _console_chain(self):
        return chain([
            task("t1", [
                node("a", "log.info('a')", next="b"),
                node("b", "log.info('b')", next="c", expose=True),
                node("c", "log.info('c')", next="a"),
            ]),
            task("t2", [node("d", "log.info('d')")]),
        ])

    def test_requires_expose(self):
        with self.assertRaises(CommandError) as ctx:
            run(self._console_chain(), start_node="a")
        self.assertEqual(ctx.exception.code, "node_not_exposed")

    def test_unknown_node(self):
        with self.assertRaises(CommandError) as ctx:
            run(self._console_chain(), start_node="没有这个节点")
        self.assertEqual(ctx.exception.code, "node_not_found")

    def test_runs_only_that_task(self):
        result, _, bus, _, _ = run(self._console_chain(), start_node="b")
        self.assertEqual(len(result.tasks), 1)
        self.assertEqual(result.tasks[0].task_id, "t1")
        self.assertNotIn("d", msgs(bus))

    def test_rejects_jump_to_upstream(self):
        result, _, bus, _, _ = run(self._console_chain(), start_node="b")
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertIn("b", msgs(bus))
        self.assertIn("c", msgs(bus))
        self.assertNotIn("a", msgs(bus))
        self.assertTrue(any("拒绝跳转" in m for m in msgs(bus, "error")))

    def test_allows_rollback_within_subtree(self):
        """b ↔ c 互跳是「下面的节点相对回退」，允许；靠 max_visits 收敛。"""
        c = chain([task("t1", [
            node("a", "pass", next="b"),
            node("b", "log.info('b')", next="c", expose=True, max_visits=2),
            node("c", "log.info('c')", next="b"),
        ])])
        result, _, bus, _, _ = run(c, start_node="b")
        self.assertEqual([m for m in msgs(bus) if m in ("b", "c")], ["b", "c", "b", "c"])
        self.assertEqual(result.tasks[0].status, TASK_FAILED)  # 撞 max_visits

    def test_start_task_runs_from_there_onward(self):
        c = chain([
            task("t1", [node("n1", "log.info('一')")]),
            task("t2", [node("n2", "log.info('二')")]),
            task("t3", [node("n3", "log.info('三')")]),
        ])
        result, _, bus, _, _ = run(c, start_task="t2")
        self.assertEqual([t.task_id for t in result.tasks], ["t2", "t3"])
        self.assertNotIn("一", msgs(bus))

    def test_start_task_by_name(self):
        c = chain([
            task("t1", [node("n1", "log.info('一')")], name="第一个"),
            task("t2", [node("n2", "log.info('二')")], name="第二个"),
        ])
        result, _, _, _, _ = run(c, start_task="第二个")
        self.assertEqual([t.task_id for t in result.tasks], ["t2"])

    def test_node_task_mismatch(self):
        with self.assertRaises(CommandError) as ctx:
            run(self._console_chain(), start_node="b", start_task="t2")
        self.assertEqual(ctx.exception.code, "node_task_mismatch")


# --------------------------------------------------------------------------- 停止

class StopTest(unittest.TestCase):

    def test_stop_before_start(self):
        c = chain([task("t1", [node("n1", "log.info('不该')")])])
        stop = threading.Event()
        stop.set()
        result, _, bus, _, _ = run(c, stop_event=stop)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertNotIn("不该", msgs(bus))

    def test_stop_between_nodes(self):
        c = chain([task("t1", [
            node("n1", "ctx._stop.set()"),
            node("n2", "log.info('不该')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertNotIn("不该", msgs(bus))

    def test_check_stop_raises(self):
        c = chain([task("t1", [
            node("n1", "ctx._stop.set()\ncheck_stop()"),
            node("n2", "log.info('不该')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_STOPPED)
        self.assertNotIn("不该", msgs(bus))

    def test_sleep_interrupted_by_stop(self):
        c = chain([task("t1", [
            node("n1", "ctx._stop.set()\nlog.info(str(sleep(5)))"),
            node("n2", "log.info('不该')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertIn("False", msgs(bus))
        self.assertEqual(result.status, CHAIN_STOPPED)

    def test_abandon_unresponsive_node(self):
        """节点无视停止请求（死睡）→ 宽限期过后标记「已放弃」，线程留着不强杀。"""
        c = chain([task("t1", [
            node("n1", "import time\ntime.sleep(1.5)"),
            node("n2", "log.info('不该')"),
        ])])
        stop = threading.Event()
        set_stop_later(stop, 0.15)
        result, _, bus, _, _ = run(c, stop_event=stop, node_grace=0.05)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_STOPPED)
        self.assertIn("已放弃", result.tasks[0].nodes[0].error)
        self.assertNotIn("不该", msgs(bus))
        self.assertTrue(any("没有响应停止" in m for m in msgs(bus, "warn")))

    def test_node_that_polls_stop_exits_cleanly(self):
        """节点自己轮询 stop_requested() → 正常退出，不算放弃。"""
        c = chain([task("t1", [
            node("n1", "while not stop_requested():\n    pass"),
            node("n2", "log.info('不该')"),
        ])])
        stop = threading.Event()
        set_stop_later(stop, 0.15)
        result, _, bus, _, _ = run(c, stop_event=stop, node_grace=0.5)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertFalse(any("没有响应停止" in m for m in msgs(bus, "warn")))


if __name__ == "__main__":
    unittest.main()
