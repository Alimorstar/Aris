"""阶段 4 补充自测：从连接反查对端进程 PID（``aris2/ipc/peer.py``）。

写命令加进来之后，握手帧里那个**客户端自报**的 pid 不能当审计依据了 ——
这里验证反查本身是对的、拿不到时安静地返回 None（绝不能影响连接）。
"""

from __future__ import annotations

import os
import socket
import unittest

from aris2.ipc import peer
from aris2.ipc.peer import _port_candidates, peer_pid


class PortCandidateTest(unittest.TestCase):

    def test_network_order_is_decoded(self):
        # 47800 = 0xBAB8；按网络字节序放在低 16 位就是 0xB8BA
        self.assertIn(47800, _port_candidates(0xB8BA))

    def test_plain_low_word_is_also_a_candidate(self):
        self.assertIn(47800, _port_candidates(47800))

    def test_same_value_yields_one_candidate(self):
        self.assertEqual(_port_candidates(0x0101), [257])


class PeerPidTest(unittest.TestCase):

    def setUp(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.addCleanup(self.srv.close)
        self.cli = socket.socket()
        self.cli.connect(self.srv.getsockname())
        self.addCleanup(self.cli.close)
        self.conn, _ = self.srv.accept()
        self.addCleanup(self.conn.close)

    def test_finds_our_own_pid(self):
        got = peer_pid(self.conn)
        if got is None:
            self.skipTest("这台机器上拿不到连接表（权限 / 系统差异），跳过")
        self.assertEqual(got, os.getpid())

    def test_accepts_object_with_sock_attribute(self):
        holder = type("Holder", (), {"sock": self.conn})()
        self.assertEqual(peer_pid(holder), peer_pid(self.conn))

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
