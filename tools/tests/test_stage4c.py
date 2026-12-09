"""阶段 4 补充自测：从连接反查对端进程 PID / 用户（``aris2/ipc/peer.py``）。

**必须跨进程**：两端同进程的话，「返回后端自己的 PID」这个 bug 会让断言照样变绿
（第一版就是这么把 bug 固化成了预期行为，外部审查跨进程复现）。
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import unittest

from aris2.ipc import peer
from aris2.ipc.peer import _port, peer_pid, peer_user

#: 子进程：连上后原地等着，直到被杀掉
_CHILD = (
    "import socket, sys, time\n"
    "s = socket.socket()\n"
    "s.connect(('127.0.0.1', int(sys.argv[1])))\n"
    "time.sleep(30)\n"
)


class PortCandidateTest(unittest.TestCase):

    def test_network_order_is_decoded(self):
        # 47800 = 0xBAB8；按网络字节序放在低 16 位就是 0xB8BA
        self.assertEqual(_port(0xB8BA), 47800)

    def test_only_network_byte_order_is_used(self):
        self.assertEqual(_port(47800), 0xB8BA)

    def test_equal_bytes_decode_to_same_value(self):
        self.assertEqual(_port(0x0101), 257)


class PeerPidCrossProcessTest(unittest.TestCase):
    """真正的跨进程：子进程连上来，父进程反查它的 PID。"""

    def setUp(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.srv.settimeout(5)
        self.addCleanup(self.srv.close)
        self.child = subprocess.Popen(
            [sys.executable, "-c", _CHILD, str(self.srv.getsockname()[1])],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._kill_child)
        self.conn, _ = self.srv.accept()
        self.addCleanup(self.conn.close)
        time.sleep(0.2)  # 等子进程的连接在系统连接表里稳定下来

    def _kill_child(self):
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover
                self.child.kill()
                self.child.wait(timeout=5)

    def test_returns_the_client_pid_not_the_backend(self):
        got = peer_pid(self.conn)
        if got is None:
            self.skipTest("这台机器上拿不到连接表（权限 / 系统差异），跳过")
        self.assertEqual(got, self.child.pid)
        # 显式排除「返回自己」这种错误实现
        self.assertNotEqual(got, os.getpid())

    def test_accepts_object_with_sock_attribute(self):
        holder = type("Holder", (), {"sock": self.conn})()
        self.assertEqual(peer_pid(holder), peer_pid(self.conn))

    def test_peer_user_of_the_client(self):
        got = peer_user(self.child.pid)
        if got is None:
            self.skipTest("查不到进程 token（权限 / 系统差异），跳过")
        self.assertTrue(got)

    def test_peer_user_of_missing_pid(self):
        self.assertIsNone(peer_user(999999))
        self.assertIsNone(peer_user(None))
        self.assertIsNone(peer_user(0))


class PeerNeverRaisesTest(unittest.TestCase):

    def test_garbage_never_raises(self):
        for junk in (object(), None, 3, "x"):
            self.assertIsNone(peer_pid(junk))

    def test_closed_socket_returns_none(self):
        sock = socket.socket()
        sock.close()
        self.assertIsNone(peer_pid(sock))

    def test_read_table_does_not_raise(self):
        table = peer._read_table()
        if table is None:
            self.skipTest("这台机器上拿不到连接表（权限 / 系统差异），跳过")
        rows, count, _buf = table
        self.assertGreater(count, 0)
        self.assertEqual(len(rows), count)
