"""本地接口参数与连接生命周期回归。"""

import unittest
from types import SimpleNamespace
from unittest import mock

from aris2.core.runtime import Runtime
from aris2.errors import CommandError, IpcError
from aris2.ipc import server as server_module
from aris2.ipc.server import IpcServer


class LoopbackOnlyTest(unittest.TestCase):
    def test_server_rejects_non_loopback_listener_addresses(self):
        for host in ('0.0.0.0', 'localhost', '192.0.2.10'):
            with self.subTest(host=host), self.assertRaisesRegex(IpcError, '127[.]0[.]0[.]1'):
                IpcServer(mock.Mock(), host=host, write_ports=False)


class AcceptShutdownTest(unittest.TestCase):
    def test_connection_accepted_during_stop_is_closed_without_registration(self):
        server = IpcServer(mock.Mock(), write_ports=False)
        conn = mock.Mock()
        listener = mock.Mock()
        server._listener = listener

        def accept():
            server.stop()
            return conn, None

        listener.accept.side_effect = accept
        with mock.patch.object(server_module, '_Outbox') as outbox, \
                mock.patch.object(server_module.threading, 'Thread') as thread:
            server._accept_loop()
        self.assertEqual(server._clients, [])
        conn.close.assert_called_once_with()
        outbox.assert_not_called()
        thread.assert_not_called()


class CommandArgumentsTest(unittest.TestCase):
    def test_server_rejects_false_non_object_args(self):
        runtime = mock.Mock(spec=Runtime)
        server = IpcServer(runtime, write_ports=False)
        box = SimpleNamespace(chan=mock.Mock())
        for args in ([], '', 0, False, [1]):
            with self.subTest(args=args):
                server._dispatch(box, {'id': 1, 'cmd': 'ping', 'args': args}, {}, None)
                response = box.chan.send.call_args.args[0]
                self.assertFalse(response['ok'])
                self.assertEqual(response['error']['code'], 'bad_args')
        runtime.handle.assert_not_called()

    def test_runtime_rejects_invalid_args_and_null_required_key(self):
        cases = [('ping', value) for value in ([], '', 0, False, [1])]
        cases += [(cmd, {'key': None}) for cmd in ('get_chain', 'run_chain', 'stop_chain')]
        runtime = Runtime.__new__(Runtime)
        runtime._resolve_chain = mock.Mock(side_effect=CommandError('chain_not_found', 'test chain missing'))
        for cmd, args in cases:
            with self.subTest(cmd=cmd, args=args):
                with self.assertRaises(CommandError) as caught:
                    runtime.handle(cmd, args)
                self.assertEqual(caught.exception.code, 'bad_args')
        self.assertEqual(runtime.handle('ping', None)['app'], 'Aris')
        self.assertEqual(runtime.handle('ping', {})['app'], 'Aris')
