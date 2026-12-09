"""阶段 2 自测（拆分）：停止、作用域与语法边界。"""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path
from unittest import mock
import unittest

from aris2.core.executor import CHAIN_FAILED, CHAIN_OK, CHAIN_STOPPED, STATUS_FAIL, STATUS_OK, STATUS_STOPPED, TASK_FAILED
from aris2.core.namespace import _nonlocal_names, _prepare, check_node_syntax, collect_identifiers, compile_task, TASK_FN_NAME
from aris2.errors import CommandError
from helpers import chain, msgs, node, run, set_stop_later, task


# --------------------------------------------------------------------------- 命名空间


class AbandonedSideEffectsTest(unittest.TestCase):
    def test_abandoned_node_cannot_publish_or_write_after_run(self):
        entered = threading.Event()
        release = threading.Event()
        done = threading.Event()
        stop = threading.Event()
        from helpers import FakeBridge
        from aris2.core.executor import ChainRunner
        from aris2.logbus import LogBus

        c = chain([task('t1', [node('n1', """
entered.set()
try:
    if release.wait(5):
        report('late')
        save_image(b'late')
        proc.launch('unused.exe')
        proc.kill(123)
finally:
    done_event.set()
""")])])
        bus = LogBus(level='debug')
        events = []
        results = []
        with tempfile.TemporaryDirectory() as root, \
                mock.patch('aris2.core.builtins.subprocess.Popen') as launch, \
                mock.patch('aris2.core.builtins.subprocess.run') as kill:
            runner = ChainRunner(chain=c, bridge=FakeBridge(), logbus=bus, run_id='test',
                                 stop_event=stop, node_grace=0, artifacts_dir=Path(root),
                                 emit_event=lambda _, data: events.append(data['state']))
            runner._ns.update(entered=entered, release=release, done_event=done)
            worker = threading.Thread(target=lambda: results.append(runner.run()))
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                stop.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(results[0].status, CHAIN_STOPPED)
                self.assertFalse(done.is_set())
            finally:
                release.set()
                worker.join(5)
            self.assertTrue(done.wait(2))
            self.assertNotIn('late', events)
            self.assertEqual(list(Path(root).iterdir()), [])
            launch.assert_not_called()
            kill.assert_not_called()
            self.assertEqual(sum('运行已结束' in msg for msg in msgs(bus, 'warn')), 1)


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

    def test_check_node_syntax_allows_async_def(self):
        """``async def`` 是**嵌套函数**，节点自己还是普通函数 —— 必须放行。

        以前这里断言「拒绝」，结果 ``async def fetch(): ...`` + ``asyncio.run(fetch())``
        这种合法节点被换成 ``raise``，运行时必失败（外部审查复现）。
        """
        got = check_node_syntax("async def f():\n    pass", "甲")
        self.assertIsNone(got)

    def test_async_def_node_actually_runs(self):
        c = chain([task("t1", [
            node("n1", "import asyncio\n"
                       "async def fetch():\n"
                       "    return 7\n"
                       "var.set('值', asyncio.run(fetch()))"),
        ])])
        result, _bridge, _bus, runner, _events = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertEqual(runner._ns["__vars__"].get("", {}).get("值"), 7)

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
