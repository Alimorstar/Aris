"""阶段 2 的续篇：**控制台回退判据** + **节点语法预检的作用域**。

单独一个文件是因为 `test_stage2.py` 已经过了 40 KB 警告档（doc/16 1.1）——
新用例写在这里，别再往那个文件里堆。

覆盖两件事：

1. 控制台运行的 `on_error` 只禁「退到起始节点的**真上级**」，不是「目标在子图外」。
   顺序回落能把执行流带到子图外的节点，从那里失败后跳到另一个也不是上级的节点必须放行。
2. 节点语法预检只看**节点自己这一层**：节点里再定义生成器 / 协程函数是合法的。
"""

from __future__ import annotations

import unittest

from helpers import chain, msgs, node, run, task

from aris2.core.executor import (
    STATUS_FAIL,
    STATUS_OK,
    CHAIN_OK,
    TASK_FAILED,
    TASK_OK,
)
from aris2.core.namespace import check_node_syntax


class ConsoleJumpScopeTest(unittest.TestCase):
    """控制台运行 + 失败后回退：判据是 `graph.upstream`，不是「在不在子图里」。"""

    def test_error_jump_after_sequential_fallback_allowed(self):
        """顺序回落到起始节点子图之外的节点后，从它 on_error 到另一个非上级节点必须放行。

        节点1（expose、无边）跑完按顺序回落到节点2；节点2 失败后 on_error 到节点0，
        而节点0 走不到节点1 —— 它不是「更上级」，不能拒。
        """
        c = chain([task("t1", [
            node("n0", "log.info('0')", name="节点0"),            # 孤立
            node("n1", "log.info('1')", expose=True, name="节点1"),  # 无边
            node("n2", "fail('炸了')", on_error="n0", name="节点2"),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        self.assertFalse(any("拒绝跳转" in m for m in msgs(bus, "error")))
        self.assertIn("0", msgs(bus))                       # 补救节点真的跑了
        self.assertEqual(result.tasks[0].nodes[-1].node_id, "n0")

    def test_rejection_message_names_console_start_node(self):
        """报错文案要说清「控制台是从哪个节点开始的」，不能把 from_node 当主语。"""
        c = chain([task("t1", [
            node("n0", "log.info('0')", next="n1", name="节点0"),
            node("n1", "log.info('1')", next="n2", expose=True, name="节点1"),
            node("n2", "fail('炸了')", on_error="n0", name="节点2"),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        rejected = [m for m in msgs(bus, "error") if "拒绝跳转" in m]
        self.assertEqual(len(rejected), 1)
        self.assertIn("节点 节点1", rejected[0])             # 起始节点是主语
        self.assertIn("节点0", rejected[0])
        self.assertNotIn("回退到 节点2 的上级", rejected[0])
        self.assertEqual(result.tasks[0].status, TASK_FAILED)

    def test_genuine_rollback_still_rejected(self):
        """真上级（能走到起始节点、声明在前）仍然拒 —— 放开的是误判，不是防线。"""
        c = chain([task("t1", [
            node("n0", "log.info('0')", next="n1", name="节点0"),
            node("n1", "log.info('1')", next="n2", expose=True, name="节点1"),
            node("n2", "fail('炸了')", on_error="n0", name="节点2"),
        ])])
        result, _, bus, _, _ = run(c, start_node="n1")
        self.assertEqual(result.tasks[0].status, TASK_FAILED)
        self.assertNotIn("0", msgs(bus))


class NestedScopeSyntaxTest(unittest.TestCase):
    """`check_node_syntax` 的 yield / await / async def 只看节点自己这一层。"""

    def test_nested_generator_in_node_allowed(self):
        self.assertIsNone(check_node_syntax(
            "def gen():\n    yield 1\ntotal = sum(gen())", "甲"))
        c = chain([task("t1", [node("n1",
            "def gen():\n    yield 1\n    yield 2\n"
            "log.info(str(sum(gen())))")])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].nodes[0].status, STATUS_OK)
        self.assertIn("3", msgs(bus))

    def test_nested_async_def_in_node_allowed(self):
        """节点里定义协程函数是合法的 —— 它是**嵌套函数**，不是「把节点变成协程」。

        顶层 ``async def`` 也放行：``async def fetch(): ...`` + ``asyncio.run(fetch())``
        是常见写法，以前被判语法错 → 函数体被换成 ``raise`` → 合法节点运行时必失败
        （外部审查复现）。真正要拦的是节点体**顶层**的 ``await`` / ``yield``。
        """
        self.assertIsNone(check_node_syntax(
            "def outer():\n"
            "    async def inner():\n"
            "        return 1\n"
            "    return inner", "甲"))
        self.assertIsNone(check_node_syntax("async def f():\n    pass", "甲"))
        self.assertIsNone(check_node_syntax(
            "import asyncio\n"
            "async def fetch():\n"
            "    return 1\n"
            "asyncio.run(fetch())", "甲"))
        # 节点体顶层的 await 仍然拒（那才是「节点自己是协程」）
        self.assertIsNotNone(check_node_syntax("await foo()", "甲"))

    def test_nested_await_only_rejected_at_node_level(self):
        self.assertIsNone(check_node_syntax(
            "def outer():\n"
            "    async def inner():\n"
            "        await foo()\n"
            "    return inner", "甲"))
        self.assertIsNotNone(check_node_syntax("await foo()", "甲"))

    def test_toplevel_yield_still_rejected(self):
        """节点自己变成生成器 → 一行都不执行却记成功，必须仍然拒。"""
        for src in ("yield 1", "x = (yield)", "yield from [1]"):
            got = check_node_syntax(src, "甲")
            self.assertIsNotNone(got, src)
            self.assertIn("不能用 yield", got)

    def test_yield_in_class_body_still_rejected(self):
        """类体里的 yield 会让**类定义本身**坏掉，不能当「嵌套作用域」放过。"""
        got = check_node_syntax("class A:\n    yield 1\n", "甲")
        self.assertIsNotNone(got)


class RemediationCountsAsSuccessTest(unittest.TestCase):
    """普通失败被 `on_error` 补救成功后，**任务算成功**（doc/15 §3.1）。

    理由：`on_error` 的意义就是「这一次不用整任务重跑」。若仍判失败，
    会触发 `task.retry` 把整个任务重跑一遍，补救白做。
    节点级仍保留 `fail` 状态，失败痕迹不会丢。
    """

    def test_recovery_makes_task_ok(self):
        c = chain([task("t1", [
            node("n1", "fail('这一步没成')", on_error="n2"),
            node("n2", "log.info('补救成功')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertEqual([(n.node_id, n.status) for t in result.tasks for n in t.nodes],
                         [("n1", STATUS_FAIL), ("n2", STATUS_OK)])
        self.assertIn("补救成功", msgs(bus))
        self.assertEqual(result.tasks[0].status, TASK_OK)
        self.assertEqual(result.status, CHAIN_OK)
        # 失败痕迹仍在任务结果的 error/节点状态里
        self.assertEqual([n.status for n in result.tasks[0].nodes if n.status == STATUS_FAIL],
                         [STATUS_FAIL])

    def test_recovery_does_not_trigger_task_retry(self):
        """补救成功 → 不触发 task.retry；重试一次 n1 会多跑一遍。"""
        c = chain([task("t1", [
            node("n1", "log.info('A跑了')\nfail('没成')", on_error="n2"),
            node("n2", "log.info('补救')"),
        ], retry=2)])
        result, _, bus, _, _ = run(c)
        ran = [m for m in msgs(bus) if m == "A跑了"]
        self.assertEqual(len(ran), 1)
        self.assertEqual(result.tasks[0].status, TASK_OK)
        self.assertEqual(result.tasks[0].attempts, 1)

    def test_failure_after_recovery_still_fails_task(self):
        """补救路径上又失败且没有 on_error → 任务照样失败。"""
        c = chain([task("t1", [
            node("n1", "fail('一')", on_error="n2"),
            node("n2", "fail('补救也不成')"),
        ])])
        result, _, _, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, TASK_FAILED)

    def test_on_error_to_missing_node_still_fails_task(self):
        """on_error 指向不存在的节点 → 补救失效，按顺序回落且任务失败。"""
        c = chain([task("t1", [
            node("n1", "fail('一')", on_error="没有这个节点"),
            node("n2", "log.info('二')"),
        ])], validate=False)
        result, _, bus, _, _ = run(c)
        self.assertIn("跳转目标不存在", " ".join(msgs(bus, "error")))
        self.assertEqual(result.tasks[0].status, TASK_FAILED)

    def test_on_error_to_disabled_node_still_fails_task(self):
        """on_error 指向**禁用**节点 → 补救节点没跑，不能算补救成功。

        这是 GPT 第 4 轮报告「待拍板 2」里那条：它只观察到了「顺序回落」，
        但按用户已定的「补救成功才算成功」，补救节点压根没执行就不能算成功。
        """
        c = chain([task("t1", [
            node("n1", "fail('这一步没成')", on_error="n2"),
            node("n2", "log.info('补救节点跑了')", enabled=False),
            node("n3", "log.info('三')"),
        ])])
        result, _, bus, _, _ = run(c)
        self.assertNotIn("补救节点跑了", msgs(bus))
        self.assertIn("三", msgs(bus))          # 顺序回落照旧
        self.assertEqual(result.tasks[0].status, TASK_FAILED)


if __name__ == "__main__":
    unittest.main()
