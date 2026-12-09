"""第三轮审查：合成 TCP 表验证审计身份，不依赖端口分配。"""

import socket
import unittest
from types import SimpleNamespace
from unittest import mock

from aris2.ipc import peer


class PeerTableMatchTest(unittest.TestCase):
    @staticmethod
    def row(local, remote, lport, rport, pid, state=5):
        return SimpleNamespace(dwLocalAddr=int.from_bytes(socket.inet_aton(local), 'little'),
                               dwRemoteAddr=int.from_bytes(socket.inet_aton(remote), 'little'),
                               dwLocalPort=socket.htons(lport), dwRemotePort=socket.htons(rport),
                               dwOwningPid=pid, dwState=state)

    def test_ignores_other_addresses_states_and_swapped_ports(self):
        local, other = '127.0.0.1', '127.0.0.2'
        srv_port, cli_port = 47800, 50103
        sock = SimpleNamespace(getsockname=lambda: (local, srv_port),
                               getpeername=lambda: (local, cli_port))
        rows = [self.row(local, local, srv_port, cli_port, 5),
                self.row(local, local, cli_port, srv_port, 7),
                self.row(other, local, cli_port, srv_port, 9),
                self.row(local, local, cli_port, srv_port, 11, state=11),
                self.row(local, local, socket.htons(cli_port), socket.htons(srv_port), 13)]
        with mock.patch.object(peer, '_read_table', return_value=(rows, len(rows), None)):
            self.assertEqual(peer.peer_pid(sock), 7)
