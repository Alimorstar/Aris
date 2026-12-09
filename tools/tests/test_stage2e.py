"""第三轮审查：执行器终态、编译边界及起始参数。"""

import threading
import unittest

from aris2.core import authoring
from aris2.core.executor import CHAIN_STOPPED, plan_tasks
from aris2.errors import CommandError
from helpers import chain, msgs, node, run, task


class ExecutionBoundaryTest(unittest.TestCase):
    def test_pre_stopped_chain_does_not_execute_preamble(self):
        stop = threading.Event()
        stop.set()
        c = chain([task('t', [node('n')])], preamble="log.info('不应运行')")
        result, _, bus, _, _ = run(c, stop_event=stop)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertNotIn('不应运行', msgs(bus))

    def test_stop_at_last_node_keeps_temp_chain(self):
        c = chain([task('t', [node('n', 'ctx._stop.set()\nassert sleep(10) is False')])],
                  kind='temp')
        result, bridge, _, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertEqual(result.tasks[0].status, 'stopped')
        self.assertEqual(result.tasks[0].nodes[0].status, 'ok')
        self.assertIn(c.id, bridge.chains)
        self.assertEqual(bridge.deleted, [])

    def test_stop_at_failed_node_does_not_retry_preamble(self):
        c = chain([task('t', [node('n', "ctx._stop.set()\nfail('错')")],
                        retry=1, preamble="log.info('preamble')")])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.status, CHAIN_STOPPED)
        self.assertEqual(result.tasks[0].attempts, 1)
        self.assertEqual(msgs(bus).count('preamble'), 1)

    def test_nonzero_exit_obeys_node_failure_level(self):
        c = chain([task('t1', [node('n1', 'raise SystemExit(7)', on_fail='task'),
                              node('n2', "log.info('不应运行')")]),
                   task('t2', [node('n3', "log.info('下个任务')")])])
        result, _, bus, _, _ = run(c)
        self.assertEqual(result.tasks[0].status, 'aborted')
        self.assertNotIn('不应运行', msgs(bus))
        self.assertIn('下个任务', msgs(bus))

    def test_node_traceback_is_from_worker(self):
        c = chain([task('t', [node('n', "raise RuntimeError('节点错误')")])])
        _, _, bus, _, _ = run(c)
        trace = next(s for s in msgs(bus) if '异常堆栈' in s)
        self.assertIn('Traceback', trace)
        self.assertIn('RuntimeError: 节点错误', trace)

    def test_explicit_task_scopes_node_lookup(self):
        c = chain([task('t1', [node('n1', name='入口', expose=False)]),
                   task('t2', [node('n2', name='入口', expose=True)])])
        self.assertEqual([(t.id, n) for t, n, _ in plan_tasks(c, 't2', '入口')],
                         [('t2', 'n2')])

    def test_empty_chain_does_not_accept_unknown_node(self):
        with self.assertRaises(CommandError) as exc:
            plan_tasks(chain([]), start_node='不存在')
        self.assertEqual(exc.exception.code, 'node_not_found')


class CompileBoundaryTest(unittest.TestCase):
    def test_yield_in_nested_definition_default_rejects_only_this_node(self):
        code = 'def helper(x=(yield 1)):\n    pass'
        c = chain([task('t', [node('n1', code), node('n2', "log.info('继续')")])])
        report = authoring.inspect_chain(c.to_dict())
        result, _, bus, _, _ = run(c)
        self.assertFalse(report['ok'])
        self.assertIn('yield', result.tasks[0].nodes[0].error)
        self.assertIn('继续', msgs(bus))

    def test_task_preamble_generator_is_an_authoring_error(self):
        c = chain([task('t', [node('n')], preamble='yield 1')])
        self.assertIn('yield', authoring.check_code('yield 1', 'task') or '')
        report = authoring.inspect_chain(c.to_dict())
        self.assertFalse(report['ok'])
        self.assertTrue(any('yield' in item['message'] for item in report['errors']))

    def test_multiline_strings_keep_original_whitespace_in_all_scopes(self):
        code = 'x = """首行\n\t  二行\n  \n末行"""'
        expected = '首行\n\t  二行\n  \n末行'
        c = chain([task('t', [node('n', code.replace('x =', 'z =', 1) +
                                   '\nlog.info(repr((x, y, z)))')],
                        preamble=code.replace('x =', 'y =', 1))], preamble=code)
        _, _, bus, _, _ = run(c)
        self.assertIn(repr((expected, expected, expected)), msgs(bus))

    def test_nfkc_equivalent_node_name_does_not_overwrite_function(self):
        c = chain([task('t', [node('n1', "log.info('一')", name='K'),
                              node('n2', "log.info('二')", name='K')])])
        _, _, bus, _, _ = run(c)
        self.assertEqual([m for m in msgs(bus) if m in ('一', '二')], ['一', '二'])
        self.assertTrue(any('重名' in row['message'] for row in
                            authoring.inspect_chain(c.to_dict())['warnings']))
