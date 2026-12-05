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
from aris2.core.namespace import (
    DONE_PREFIX,
    REG_BY_ID,
    REG_BY_NAME,
    RESERVED_NAMES,
    TASK_FN_NAME,
    VarHelper,
    _nonlocal_names,
    _prepare,
    check_node_syntax,
    collect_identifiers,
    compile_chain_preamble,
    compile_task,
    node_function_name,
)
from aris2.errors import CommandError
from helpers import chain, msgs, node, node_statuses, run, set_stop_later, task


# --------------------------------------------------------------------------- 命名空间

class NamespaceTest(unittest.TestCase):
    """编译：链脚本 → 任务函数 → 节点嵌套函数。纯 Python 作用域。"""

    def _task(self, *nodes, preamble=""):
        from aris2.models import Task

        return Task(id="t", name="t", preamble=preamble, nodes=list(nodes))

    def test_compile_task_defines_nested_node_functions(self):
        t = self._task(node("n1", "x = 1", name="甲"), node("n2", "y = 2", name="乙"))
        code_obj, names, errors = compile_task(t, "<t>")
        self.assertEqual(errors, {})
        self.assertEqual(names, {"n1": "甲", "n2": "乙"})

        ns = {}
        exec(code_obj, ns)
        by_id, by_name = {}, {}
        ns[TASK_FN_NAME](by_id, by_name)
        self.assertEqual(sorted(by_id), ["n1", "n2"])
        self.assertEqual(sorted(by_name), ["乙", "甲"])
        self.assertTrue(callable(by_id["n1"]))

    def test_node_function_uses_node_name(self):
        t = self._task(node("n1", "pass", name="节点一"))
        _code, names, _err = compile_task(t, "<t>")
        self.assertEqual(names["n1"], "节点一")

    def test_node_function_falls_back_for_invalid_name(self):
        t = self._task(node("n1", "pass", name="带 空格"))
        _code, names, _err = compile_task(t, "<t>")
        self.assertEqual(names["n1"], "node_0")

    def test_node_function_avoids_reserved_names(self):
        for reserved in ("log", "ctx", "var", "fail"):
            t = self._task(node("n1", "pass", name=reserved))
            _code, names, _err = compile_task(t, "<t>")
            self.assertEqual(names["n1"], "node_0", reserved)
            self.assertIn(reserved, RESERVED_NAMES)

    def test_node_function_dedupes(self):
        t = self._task(node("n1", "pass", name="同名"), node("n2", "pass", name="同名"))
        _code, names, _err = compile_task(t, "<t>")
        self.assertEqual(names["n1"], "同名")
        self.assertEqual(names["n2"], "node_1")

    def test_node_function_name_helper(self):
        used = set()
        self.assertEqual(node_function_name(node("n", name="好名字"), 0, used), "好名字")
        self.assertEqual(node_function_name(node("n", name=""), 3, used), "node_3")

    def test_syntax_error_node_becomes_raise(self):
        """一个节点有语法错误不能让整个任务函数编译失败。"""
        t = self._task(node("n1", "x = (((", name="坏的"), node("n2", "pass", name="好的"))
        code_obj, _names, errors = compile_task(t, "<t>")
        self.assertIn("n1", errors)
        self.assertIn("语法错误", errors["n1"])
        self.assertNotIn("n2", errors)

        ns = {}
        exec(code_obj, ns)
        by_id, by_name = {}, {}
        ns[TASK_FN_NAME](by_id, by_name)
        with self.assertRaises(RuntimeError) as ctx:
            by_id["n1"]()
        self.assertIn("语法错误", str(ctx.exception))
        by_id["n2"]()  # 好的节点照常能跑

    def test_check_node_syntax_ok(self):
        self.assertIsNone(check_node_syntax("x = 1", "甲"))

    def test_check_node_syntax_reports_original_line(self):
        got = check_node_syntax("x = 1\ny = (((", "甲")
        self.assertIn("第 2 行", got)

    def test_check_node_syntax_handles_tabs(self):
        self.assertIsNone(check_node_syntax("if True:\n\tx = 1\n", "甲"))

    def test_compile_chain_preamble_empty_is_none(self):
        self.assertIsNone(compile_chain_preamble("", "<链>"))
        self.assertIsNone(compile_chain_preamble("   \n", "<链>"))

    def test_compile_chain_preamble_is_module_level(self):
        """链 preamble 是模块级代码：赋值直接落进链命名空间。"""
        code_obj = compile_chain_preamble("abc = 1\nimport json", "<链>")
        ns = {}
        exec(code_obj, ns)
        self.assertEqual(ns["abc"], 1)
        self.assertIn("json", ns)

    def test_registration_param_names(self):
        self.assertEqual(REG_BY_ID, "__by_id__")
        self.assertEqual(REG_BY_NAME, "__by_name__")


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
        """on_error 补救成功 → 任务算成功（doc/15 §3.1，v1.0 语义变更）。"""
        c = chain([task("t1", [
            node("n1", "raise RuntimeError('炸')", on_error="n3"),
            node("n2", "log.info('不该')"),
            node("n3", "log.info('补救')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual([m for m in msgs(bus) if m in ("不该", "补救")], ["补救"])
        self.assertEqual(result.tasks[0].status, TASK_OK)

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
    """作用域就是 Python 的作用域：链脚本 → 任务函数 → 节点嵌套函数。"""

    def test_chain_preamble_import_visible_everywhere(self):
        """脚本位置的 import：所有任务、所有节点都能用。"""
        c = chain([
            task("t1", [node("n1", "log.info(json.dumps({'a': 1}))")]),
            task("t2", [node("n2", "log.info(json.dumps({'b': 2}))")]),
        ], preamble="import json")
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn('{"a": 1}', msgs(bus))
        self.assertIn('{"b": 2}', msgs(bus))

    def test_chain_preamble_var_visible_and_global_writes_it(self):
        """脚本位置的变量：节点能读，用 global 能改，改了后面的节点看得到。"""
        c = chain([task("t1", [
            node("n1", "global abc\nlog.info(str(abc))\nabc = 1"),
            node("n2", "log.info(str(abc))"),
        ])], preamble="abc = 0")
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual([m for m in msgs(bus) if m in ("0", "1")], ["0", "1"])

    def test_global_after_use_is_syntax_error(self):
        """Python 要求 global 声明在使用之前 —— 预检要能拦住。"""
        c = chain([task("t1", [
            node("n1", "log.info(str(abc))\nglobal abc\nabc = 1"),
        ])], preamble="abc = 0")
        result, _, _, _, _ = run(c)
        self.assertIn("语法错误", result.tasks[0].nodes[0].error)

    def test_task_preamble_visible_in_nodes(self):
        """任务 preamble 的变量：任务里所有节点都能用（闭包）。"""
        c = chain([task("t1", [
            node("n1", "log.info(str(shared))"),
            node("n2", "log.info(str(shared))"),
        ], preamble="shared = '任务级'")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(msgs(bus).count("任务级"), 2)

    def test_nonlocal_writes_task_preamble_var(self):
        c = chain([task("t1", [
            node("n1", "nonlocal shared\nshared = '改过了'"),
            node("n2", "log.info(shared)"),
        ], preamble="shared = '原始'")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("改过了", msgs(bus))

    def test_nonlocal_without_binding_fails_task_compile(self):
        """nonlocal 的名字任务 preamble 里没有 → 任务编译失败，报清楚原因。"""
        c = chain([task("t1", [
            node("n1", "nonlocal 不存在的变量\n不存在的变量 = 1"),
            node("n2", "log.info('不该跑到我')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertIn("编译失败", result.tasks[0].error)
        self.assertIn("nonlocal", result.tasks[0].error)
        self.assertNotIn("不该跑到我", msgs(bus))

    def test_node_local_not_visible_in_other_node(self):
        """节点里的局部变量别的节点看不到 —— 这就是 Python。"""
        c = chain([task("t1", [
            node("n1", "local_only = 1"),
            node("n2", "log.info(str(local_only))"),
        ])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[1].status, STATUS_FAIL)
        self.assertIn("NameError", result.tasks[0].nodes[1].error)

    def test_node_import_is_local(self):
        """节点里 import 是节点自己的局部，别的节点看不到。"""
        c = chain([task("t1", [
            node("n1", "import math"),
            node("n2", "log.info(str(math.pi))"),
        ])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[1].status, STATUS_FAIL)
        self.assertIn("NameError", result.tasks[0].nodes[1].error)

    def test_node_can_call_other_node_by_name(self):
        """节点代码里直接调另一个节点 —— 执行器之后仍会按顺序再跑它一次。"""
        c = chain([task("t1", [
            node("n1", "log.info('一')\n节点二()", name="节点一"),
            node("n2", "log.info('被调用')", name="节点二"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual([m for m in msgs(bus) if m in ("一", "被调用")], ["一", "被调用", "被调用"])

    def test_ctx_nodes_exposes_node_functions(self):
        c = chain([task("t1", [
            node("n1", "log.info(str(sorted(ctx.nodes)))", name="甲"),
            node("n2", "pass", name="乙"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertTrue(any("乙" in m and "甲" in m for m in msgs(bus)))

    def test_node_function_not_left_in_namespace(self):
        c = chain([task("t1", [node("n1", "pass")])])
        _, _, _, runner, _ = run(c)
        self.assertNotIn(TASK_FN_NAME, runner._ns)

    def test_promote_is_gone(self):
        """早先那个「自动提升 locals」的机制已经删掉，调用要给出明确报错。"""
        c = chain([task("t1", [node("n1", "ctx._promote({})")])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)
        self.assertIn("已移除", result.tasks[0].nodes[0].error)

    def test_node_can_return(self):
        c = chain([task("t1", [
            node("n1", "log.info('一')\nreturn\nlog.info('不该')"),
        ])])
        _, _, bus, _, _ = run(c)
        self.assertIn("一", msgs(bus))
        self.assertNotIn("不该", msgs(bus))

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
        """节点1 下面有节点2、节点3；节点1 上面有节点0。"""
        return chain([
            task("t1", [
                node("n0", "log.info('0')", next="n1", name="节点0"),
                node("n1", "log.info('1')", next="n2", expose=True, name="节点1"),
                node("n2", "log.info('2')", next="n3", name="节点2"),
                node("n3", "log.info('3')", name="节点3"),
            ]),
            task("t2", [node("d", "log.info('d')")]),
        ])

    def test_requires_expose(self):
        with self.assertRaises(CommandError) as ctx:
            run(self._console_chain(), start_node="n0")
        self.assertEqual(ctx.exception.code, "node_not_exposed")

    def test_unknown_node(self):
        with self.assertRaises(CommandError) as ctx:
            run(self._console_chain(), start_node="没有这个节点")
        self.assertEqual(ctx.exception.code, "node_not_found")

    def test_runs_only_that_task(self):
        result, _, bus, _, _ = run(self._console_chain(), start_node="n1")
        self.assertEqual(len(result.tasks), 1)
        self.assertEqual(result.tasks[0].task_id, "t1")
        self.assertNotIn("d", msgs(bus))

    def test_error_jump_to_upstream_rejected(self):
        """失败后（on_error）回退到上级 → 拒绝。"""
        c = chain([task("t1", [
            node("n0", "log.info('0')", next="n1", name="节点0"),
            node("n1", "log.info('1')", next="n2", expose=True, name="节点1"),
            node("n2", "fail('炸了')", on_error="n0", name="节点2"),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertTrue(any("拒绝跳转" in m for m in msgs(bus, "error")))
        self.assertNotIn("0", msgs(bus))

    def test_next_jump_to_upstream_allowed(self):
        """正常流程（next）走到上级不算回退 → 不禁止。

        链里有环（节点0 → 节点1），靠 max_visits=1 收敛；关键是**没有**「拒绝跳转」。
        """
        c = chain([task("t1", [
            node("n0", "log.info('0')", next="n1", name="节点0", max_visits=1),
            node("n1", "log.info('1')", next="n2", expose=True, name="节点1", max_visits=1),
            node("n2", "log.info('2')", next="n0", name="节点2", max_visits=1),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        self.assertEqual([m for m in msgs(bus) if m in ("0", "1", "2")], ["1", "2", "0"])
        self.assertFalse(any("拒绝跳转" in m for m in msgs(bus, "error")))

    def test_error_jump_to_non_upstream_allowed(self):
        c = chain([task("t1", [
            node("n0", "log.info('0')", next="n1", name="节点0"),
            node("n1", "log.info('1')", next="n2", expose=True, name="节点1"),
            node("n2", "fail('炸了')", on_error="n3", name="节点2"),
            node("n3", "log.info('补救')", name="节点3"),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        self.assertIn("补救", msgs(bus))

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
            run(self._console_chain(), start_node="n1", start_task="t2")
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


# --------------------------------------------------------------------------- 回归
# 下面每一组都对应一条已实跑复现的缺陷；修复前必须失败，修复后必须通过。

class NonlocalCommentTest(unittest.TestCase):
    """缺陷 1：``nonlocal x  # 注释`` 被正则当成名字 ``"x  # 注释"`` → 误判语法错误。"""

    def test_nonlocal_names_strips_trailing_comment(self):
        self.assertEqual(_nonlocal_names("nonlocal x  # 注释"), ["x"])
        self.assertEqual(_nonlocal_names("nonlocal a, b  # 注释"), ["a", "b"])

    def test_check_node_syntax_accepts_nonlocal_with_comment(self):
        self.assertIsNone(check_node_syntax("nonlocal x  # 注释\nx = 1", "甲"))
        self.assertIsNone(
            check_node_syntax("nonlocal a, b  # 两个\na = 1\nb = 2", "甲")
        )

    def test_nonlocal_with_comment_writes_task_preamble_var(self):
        c = chain([task("t1", [
            node("n1", "nonlocal shared  # 改一下\nshared = '改过了'"),
            node("n2", "log.info(shared)"),
        ], preamble="shared = '原始'")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertIn("改过了", msgs(bus))
        self.assertNotIn("原始", msgs(bus))

    def test_nonlocal_multiple_names_with_comment(self):
        """``nonlocal a, b  # 注释`` 必须两个名字都绑上，不能只绑 a。"""
        c = chain([task("t1", [
            node("n1", "nonlocal a, b  # 两个都要绑\na = 'A'\nb = 'B'"),
            node("n2", "log.info(a + b)"),
        ], preamble="a = ''\nb = ''")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertIn("AB", msgs(bus))


class NodeNameShadowTest(unittest.TestCase):
    """缺陷 2：节点函数名遮蔽链/任务 preamble 的变量和内建名。"""

    def _task(self, *nodes, preamble=""):
        from aris2.models import Task

        return Task(id="t", name="t", preamble=preamble, nodes=list(nodes))

    def test_collect_identifiers(self):
        got = collect_identifiers(
            "import json as js\n"
            "def f(a):\n"
            "    b = 1\n"
            "class C:\n"
            "    pass\n"
        )
        for name in ("json", "js", "f", "a", "b", "C"):
            self.assertIn(name, got)
        self.assertEqual(collect_identifiers(""), set())

    def test_compile_task_avoids_given_identifiers(self):
        t = self._task(node("n1", "pass", name="count"), preamble="count = 0")
        _code, names, _err = compile_task(t, "<t>", avoid={"count"})
        self.assertEqual(names["n1"], "node_0")

    def test_compile_task_avoid_is_optional(self):
        """不传 avoid 不能破坏现有调用方。"""
        t = self._task(node("n1", "pass", name="好名字"))
        _code, names, _err = compile_task(t, "<t>")
        self.assertEqual(names["n1"], "好名字")

    def test_node_function_name_avoids_builtins(self):
        for builtin_name in ("type", "open", "list", "str"):
            t = self._task(node("n1", "pass", name=builtin_name))
            _code, names, _err = compile_task(t, "<t>")
            self.assertEqual(names["n1"], "node_0", builtin_name)

    def test_node_name_does_not_shadow_chain_preamble_var(self):
        c = chain([task("t1", [
            node("n1", "log.info(str(count))", name="count"),
            node("n2", "log.info(str(count))", name="另一个"),
        ])], preamble="count = 7")
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual([m for m in msgs(bus) if m == "7"], ["7", "7"])
        self.assertFalse(any("function" in m for m in msgs(bus)))

    def test_node_name_does_not_shadow_task_preamble_var(self):
        c = chain([task("t1", [
            node("n1", "pass", name="shared"),
            node("n2", "log.info(shared)", name="读的人"),
        ], preamble="shared = '任务级'")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("任务级", msgs(bus))

    def test_node_name_does_not_shadow_builtin(self):
        c = chain([task("t1", [
            node("n1", "log.info(str(list('ab')))", name="list"),
            node("n2", "log.info(str(type(1)))", name="type"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertEqual(result.tasks[0].nodes[1].status, STATUS_OK)
        self.assertIn("['a', 'b']", msgs(bus))


class ForbiddenNodeSyntaxTest(unittest.TestCase):
    """缺陷 3：节点里写 yield / await → 静默「成功」但一行都没执行。"""

    def test_check_node_syntax_rejects_yield(self):
        for src in ("yield 1", "x = (yield)"):
            got = check_node_syntax(src, "甲")
            self.assertIsNotNone(got, src)
            self.assertIn("不能用 yield", got)

    def test_check_node_syntax_rejects_yield_from(self):
        got = check_node_syntax("yield from [1]", "甲")
        self.assertIsNotNone(got)
        self.assertIn("不能用 yield", got)

    def test_check_node_syntax_rejects_await(self):
        got = check_node_syntax("await foo()", "甲")
        self.assertIsNotNone(got)
        self.assertIn("不能用 await", got)

    def test_check_node_syntax_rejects_async_def(self):
        got = check_node_syntax("async def f():\n    pass", "甲")
        self.assertIsNotNone(got)
        self.assertIn("不能用 async def", got)

    def test_yield_node_fails_instead_of_silent_ok(self):
        c = chain([task("t1", [
            node("n1", "var.set('跑了', True)\nyield 1"),
            node("n2", "log.info('继续')"),
        ])])
        result, _, bus, runner, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)
        self.assertIn("不能用 yield", result.tasks[0].nodes[0].error)
        self.assertNotIn("跑了", runner._ns["__vars__"].get("", {}))
        self.assertIn("继续", msgs(bus))

    def test_await_node_fails(self):
        c = chain([task("t1", [node("n1", "await foo()"), node("n2", "pass")])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_FAIL)
        self.assertIn("不能用 await", result.tasks[0].nodes[0].error)


class PrepareTest(unittest.TestCase):
    """缺陷 4 / 7：``expandtabs`` 改掉字符串里的真实 TAB；空白代码报无意义行号。"""

    def test_prepare_only_expands_leading_tabs(self):
        got = _prepare("if True:\n\tx = 'a\tb'")
        self.assertEqual(got, "if True:\n    x = 'a\tb'")

    def test_prepare_keeps_tab_in_string_literal(self):
        self.assertEqual(_prepare("log.info('a\tb')"), "log.info('a\tb')")

    def test_prepare_blank_becomes_pass(self):
        for blank in ("", "   ", "   \n", "\t\n  \n"):
            self.assertEqual(_prepare(blank), "pass", repr(blank))

    def test_string_tab_survives_run(self):
        c = chain([task("t1", [node("n1", "log.info('a\tb')")])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        got = [m for m in msgs(bus) if m.startswith("a")]
        self.assertEqual(got, ["a\tb"])

    def test_whitespace_only_node_runs_ok(self):
        self.assertIsNone(check_node_syntax("   \n", "甲"))
        c = chain([task("t1", [
            node("n1", "   \n"),
            node("n2", "log.info('继续')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertEqual(result.tasks[0].nodes[0].error, "")
        self.assertIn("继续", msgs(bus))


class DuplicateNodeNameTest(unittest.TestCase):
    """缺陷 5：同名节点 ``ctx.nodes`` 指向最后一个。"""

    def test_by_name_keeps_first(self):
        from aris2.models import Task

        t = Task(id="t", name="t", nodes=[
            node("n1", "pass", name="同名"),
            node("n2", "pass", name="同名"),
        ])
        code_obj, _names, _err = compile_task(t, "<t>")
        ns = {}
        exec(code_obj, ns)
        by_id, by_name = {}, {}
        ns[TASK_FN_NAME](by_id, by_name)
        self.assertIs(by_name["同名"], by_id["n1"])

    def test_ctx_nodes_points_at_first_and_warns(self):
        c = chain([task("t1", [
            node("n1", "log.info('甲')", name="同名"),
            node("n2", "log.info(ctx.nodes['同名'].__name__)", name="同名"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_OK)
        self.assertIn("同名", msgs(bus))
        self.assertNotIn("node_1", msgs(bus))
        self.assertTrue(any("重名" in m for m in msgs(bus, "warn")))


class PreambleReturnTest(unittest.TestCase):
    """缺陷 6：任务 preamble 里 ``return`` → 真因被「节点函数没有生成」盖掉。"""

    def test_preamble_return_reports_real_cause(self):
        c = chain([task("t1", [
            node("n1", "log.info('不该')"),
            node("n2", "log.info('也不该')"),
        ], preamble="return")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertIn("preamble 提前 return", result.tasks[0].error)
        self.assertNotIn("节点函数没有生成", result.tasks[0].error)
        self.assertEqual(result.tasks[0].nodes, [])
        self.assertNotIn("不该", msgs(bus))
        self.assertNotIn("也不该", msgs(bus))

    def test_preamble_early_return_after_some_work(self):
        c = chain([task("t1", [node("n1", "log.info('不该')")],
                        preamble="log.info('前奏')\nreturn")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertIn("preamble 提前 return", result.tasks[0].error)
        self.assertIn("前奏", msgs(bus))


if __name__ == "__main__":
    unittest.main()