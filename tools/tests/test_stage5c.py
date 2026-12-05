"""命令行端口和端口发现的回归测试。"""

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aris2.entry.intent import parse_argv
from aris2.entry.main import main
from aris2.errors import BackendUnreachable
from aris2.ipc import proto
from aris2.ipc.client import IpcClient, candidate_ports
from aris2.version import IPC_PORT_FIRST


class PortInputTest(unittest.TestCase):
    def test_invalid_explicit_port_is_usage_error_before_dispatch(self):
        with mock.patch("aris2.entry.main.cli.main", return_value=0) as cli:
            for value in ("0", "-1", "65536", "9" * 4500, "²"):
                with self.subTest(value=value[:8]):
                    err = io.StringIO()
                    self.assertEqual(main(["status", "--port", value], err=err), 2)
                    self.assertIn("--port", err.getvalue())
            cli.assert_not_called()

    def test_explicit_port_accepts_both_boundaries(self):
        for value in (1, 65535):
            self.assertEqual(parse_argv(["status", "--port", str(value)]).flags["port"], value)

    def test_direct_connect_rejects_invalid_port_before_opening_socket(self):
        with mock.patch("aris2.ipc.client.socket.socket", side_effect=AssertionError("opened socket")) as sock:
            with self.assertRaises(BackendUnreachable):
                IpcClient.connect(port=65536)
            sock.assert_not_called()

    def test_invalid_port_files_are_ignored_and_fixed_scan_remains(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / str(i) for i in range(7)]
            for path, value in zip(paths, ("0", "65536", "9" * 4500, "²", "47999", "47999", "")):
                path.write_text(value, encoding="utf-8")
            with mock.patch.object(proto, "port_file_paths", return_value=paths):
                self.assertEqual(proto.read_port_files(), [47999])
                self.assertEqual(candidate_ports()[:2], [47999, IPC_PORT_FIRST])
