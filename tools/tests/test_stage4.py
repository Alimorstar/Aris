"""阶段 4 自测：本地接口 + 端口发现。

覆盖蓝图 5.4 的验收项：帧编解码往返、超长帧拒绝、握手魔数不匹配断开、协议版本协商、
端口段试绑（先占一个端口看它换下一个）、端口文件三处写、客户端扫段能找到后端、
3 秒超时、命令 + 响应、事件推送、并发多连接、握手前不接受命令。
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from aris2 import config as cfgmod
from aris2.config import Config
from aris2.core.runtime import Runtime
from aris2.errors import BackendUnreachable, CommandError, HandshakeError, IpcError
from aris2.ipc import proto
from aris2.ipc.client import IpcClient, candidate_ports
from aris2.ipc.server import IpcServer
from aris2.version import IPC_MAX_FRAME, IPC_PORT_FIRST, IPC_PORT_LAST, PROTO_MAGIC
from helpers import chain, node, task


# --------------------------------------------------------------------------- 帧

class FrameTest(unittest.TestCase):

    def test_round_trip(self):
        obj = {"id": 1, "cmd": "list_chains", "args": {"kind": "normal"}, "中文": "值"}
        self.assertEqual(proto.decode_frame(proto.encode_frame(obj)), obj)

    def test_header_is_big_endian_length(self):
        frame = proto.encode_frame({"a": 1})
        length = int.from_bytes(frame[:4], "big")
        self.assertEqual(length, len(frame) - 4)

    def test_decode_rejects_short_header(self):
        with self.assertRaises(IpcError):
            proto.decode_frame(b"\x00\x00")

    def test_decode_rejects_incomplete_body(self):
        frame = proto.encode_frame({"a": 1})
        with self.assertRaises(IpcError):
            proto.decode_frame(frame[:-1])

    def test_decode_rejects_oversized(self):
        fake = (IPC_MAX_FRAME + 1).to_bytes(4, "big") + b"{}"
        with self.assertRaises(IpcError):
            proto.decode_frame(fake)

    def test_decode_rejects_bad_json(self):
        body = "不是 json".encode("utf-8")
        frame = len(body).to_bytes(4, "big") + body
        with self.assertRaises(IpcError):
            proto.decode_frame(frame)

    def test_message_builders(self):
        self.assertTrue(proto.is_request(proto.request(1, "ping")))
        self.assertTrue(proto.is_response(proto.response_ok(1, {})))
        self.assertTrue(proto.is_response(proto.response_err(1, "x", "y")))
        self.assertTrue(proto.is_event(proto.event("log", {})))
        self.assertFalse(proto.is_event(proto.request(1, "ping")))
        self.assertFalse(proto.is_request(proto.event("log", {})))

    def test_error_response_shape(self):
        got = proto.response_err(7, "chain_not_found", "找不到")
        self.assertEqual(got["ok"], False)
        self.assertEqual(got["error"]["code"], "chain_not_found")
        self.assertEqual(got["error"]["message"], "找不到")


# --------------------------------------------------------------------------- 握手

class HandshakeTest(unittest.TestCase):

    def test_make_and_check(self):
        hello = proto.make_handshake("backend", 1234)
        self.assertEqual(hello["magic"], PROTO_MAGIC)
        self.assertEqual(hello["role"], "backend")
        self.assertEqual(hello["pid"], 1234)
        self.assertEqual(proto.check_handshake(hello, "backend"), hello)

    def test_wrong_magic(self):
        bad = dict(proto.make_handshake("backend", 1), magic="别的")
        with self.assertRaises(HandshakeError) as ctx:
            proto.check_handshake(bad, "backend")
        self.assertIn("魔数", str(ctx.exception))

    def test_wrong_role(self):
        with self.assertRaises(HandshakeError):
            proto.check_handshake(proto.make_handshake("client", 1), "backend")

    def test_not_a_dict(self):
        with self.assertRaises(HandshakeError):
            proto.check_handshake("你好", "backend")

    def test_missing_proto(self):
        bad = dict(proto.make_handshake("backend", 1))
        del bad["proto"]
        with self.assertRaises(HandshakeError):
            proto.check_handshake(bad, "backend")

    def test_proto_takes_minor(self):
        self.assertEqual(proto.negotiate_proto(1, 1), 1)
        self.assertEqual(proto.negotiate_proto(2, 3), 2)

    def test_proto_major_mismatch_rejected(self):
        with self.assertRaises(HandshakeError) as ctx:
            proto.negotiate_proto(1, 1001)
        self.assertIn("升级", str(ctx.exception))


# --------------------------------------------------------------------------- 端口文件

class PortFileTest(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {
            "ARIS_DATA_DIR": self._td.name,
            "LOCALAPPDATA": str(Path(self._td.name) / "local"),
            "ProgramData": str(Path(self._td.name) / "program"),
        })
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_three_locations(self):
        paths = proto.port_file_paths()
        self.assertEqual(len(paths), 3)

    def test_write_and_read(self):
        written = proto.write_port_files(47805)
        self.assertEqual(written, 3)
        self.assertEqual(proto.read_port_files(), [47805])

    def test_read_dedupes(self):
        proto.write_port_files(47800)
        self.assertEqual(proto.read_port_files(), [47800])

    def test_remove(self):
        proto.write_port_files(47800)
        proto.remove_port_files()
        self.assertEqual(proto.read_port_files(), [])

    def test_bad_content_ignored(self):
        for path in proto.port_file_paths():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("不是数字", encoding="utf-8")
        self.assertEqual(proto.read_port_files(), [])

    def test_write_failure_warns_not_raises(self):
        warns = []
        blocked = proto.port_file_paths()[1]
        blocked.parent.mkdir(parents=True, exist_ok=True)
        blocked.mkdir()  # 把文件位置占成目录 → 写失败
        written = proto.write_port_files(47800, warn=warns.append)
        self.assertEqual(written, 2)
        self.assertTrue(warns)

    def test_candidate_ports_prefers_files(self):
        proto.write_port_files(47807)
        got = candidate_ports()
        self.assertEqual(got[0], 47807)
        self.assertEqual(len(got), 1 + (IPC_PORT_LAST - IPC_PORT_FIRST + 1) - 1)

    def test_candidate_ports_explicit(self):
        self.assertEqual(candidate_ports(47999), [47999])


# --------------------------------------------------------------------------- 端到端

class ServerCase(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {
            "ARIS_DATA_DIR": self._td.name,
            "LOCALAPPDATA": str(Path(self._td.name) / "local"),
            "ProgramData": str(Path(self._td.name) / "program"),
        })
        patcher.start()
        self.addCleanup(patcher.stop)

        self.cfg = Config.load()
        self.rt = Runtime(self.cfg)
        self.addCleanup(self.rt.stop)
        self.rt.start()

        self.server = IpcServer(self.rt, write_ports=True)
        self.addCleanup(self.server.stop)
        self.port = self.server.start()

    def client(self, **kw):
        c = IpcClient.connect(timeout=3.0, **kw)
        self.addCleanup(c.close)
        return c


class EndToEndTest(ServerCase):

    def test_ping(self):
        with self.client(port=self.port) as c:
            got = c.call("ping")
            self.assertEqual(got["app"], "Aris")
            self.assertEqual(got["proto"], 1)

    def test_backend_info(self):
        with self.client(port=self.port) as c:
            self.assertEqual(c.backend_info["role"], "backend")
            self.assertEqual(c.proto_version, 1)

    def test_list_and_run(self):
        self.rt.save_chain(chain([task("t1", [node("n1", "log.info('端到端')")])],
                                 id="c1", name="甲"))
        with self.client(port=self.port) as c:
            self.assertEqual(len(c.call("list_chains")), 1)
            c.call("run_chain", key="c1")
            deadline = time.time() + 5
            while time.time() < deadline:
                if not c.call("get_status")["running_count"]:
                    break
                time.sleep(0.05)
            logs = [r["msg"] for r in c.call("tail_log", n=999)]
            self.assertIn("端到端", logs)

    def test_error_response_becomes_command_error(self):
        with self.client(port=self.port) as c:
            with self.assertRaises(CommandError) as ctx:
                c.call("run_chain", key="没有这条")
            self.assertEqual(ctx.exception.code, "chain_not_found")

    def test_unknown_command(self):
        with self.client(port=self.port) as c:
            with self.assertRaises(CommandError) as ctx:
                c.call("飞起来")
            self.assertEqual(ctx.exception.code, "unknown_command")

    def test_bad_args(self):
        with self.client(port=self.port) as c:
            with self.assertRaises(CommandError) as ctx:
                c.call("list_chains", 不存在的参数=1)
            self.assertEqual(ctx.exception.code, "bad_args")

    def test_port_files_written(self):
        self.assertIn(self.port, proto.read_port_files())

    def test_discovery_via_port_file(self):
        # 不给 port，让它自己从端口文件发现
        with self.client() as c:
            self.assertEqual(c.call("ping")["app"], "Aris")

    def test_discovery_via_scan_when_files_missing(self):
        proto.remove_port_files()
        with self.client() as c:
            self.assertEqual(c.call("ping")["app"], "Aris")

    def test_unreachable_raises(self):
        self.server.stop()
        proto.remove_port_files()
        with self.assertRaises(BackendUnreachable):
            IpcClient.connect(timeout=1.0)

    def test_concurrent_clients(self):
        results = []

        def _work():
            try:
                with IpcClient.connect(timeout=3.0, port=self.port) as c:
                    results.append(c.call("ping")["app"])
            except Exception as exc:  # noqa: BLE001
                results.append("错误：%s" % exc)

        threads = [threading.Thread(target=_work) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(results, ["Aris"] * 5)

    def test_call_skips_event_frames(self):
        with self.client(port=self.port) as c:
            c.subscribe(["log"])
            self.rt.logbus.info("插一条日志")
            # 事件帧会被跳过，命令照样拿到结果
            self.assertEqual(c.call("ping")["app"], "Aris")


class EventStreamTest(ServerCase):

    def test_subscribe_and_receive_logs(self):
        with self.client(port=self.port) as c:
            got = c.subscribe(["log"])
            self.assertIn("log", got)

            def _emit():
                time.sleep(0.15)
                self.rt.logbus.info("推过来的")

            threading.Thread(target=_emit, daemon=True).start()
            for msg in c.iter_events(timeout=3.0):
                if msg["data"].get("msg") == "推过来的":
                    break
            else:
                self.fail("没收到事件")

    def test_only_subscribed_events_pushed(self):
        with self.client(port=self.port) as c:
            c.subscribe(["run"])
            self.rt.logbus.info("这条不该推")
            self.rt.emit_event("status", {"chain_id": "c1", "state": "x"})
            c.call("ping")  # 借一次调用把通道里的帧读干净
            # 再订阅全部，确认刚才那两条没被推过来
            c.subscribe(["log", "status", "run"])
            self.rt.emit_event("run", {"chain_id": "c1", "state": "started"})
            for msg in c.iter_events(timeout=3.0):
                self.assertEqual(msg["event"], "run")
                break
            else:
                self.fail("没收到 run 事件")

    def test_unsubscribe_stops_push(self):
        with self.client(port=self.port) as c:
            c.subscribe(["log"])
            c.unsubscribe()
            self.rt.logbus.info("不该推")
            # 通道里应该没有事件帧了 —— 直接收一条命令响应验证
            self.assertEqual(c.call("ping")["app"], "Aris")

    def test_run_events_over_the_wire(self):
        self.rt.save_chain(chain([task("t1", [node("n1", "pass")])], id="c1", name="甲"))
        with self.client(port=self.port) as c:
            c.subscribe(["run"])
            c.call("run_chain", key="c1")
            states = []
            for msg in c.iter_events(timeout=5.0):
                if msg["event"] != "run":
                    continue
                states.append(msg["data"]["state"])
                if msg["data"]["state"] == "finished":
                    break
            self.assertEqual(states, ["started", "finished"])


# --------------------------------------------------------------------------- 安全与健壮

class SecurityTest(ServerCase):

    def test_command_before_handshake_rejected(self):
        """握手通过前不接受任何命令。"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2.0)
        self.addCleanup(sock.close)
        sock.connect(("127.0.0.1", self.port))
        chan = proto.Channel(sock)
        chan.send(proto.request(1, "ping"))  # 没握手就发命令
        try:
            got = chan.recv()
        except IpcError:
            got = None
        self.assertIsNone(got)  # 服务端直接断开，不给任何响应

    def test_wrong_magic_disconnects(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2.0)
        self.addCleanup(sock.close)
        sock.connect(("127.0.0.1", self.port))
        chan = proto.Channel(sock)
        chan.send({"magic": "别的程序", "proto": 1, "role": "client", "pid": 1})
        self.assertIsNone(chan.recv())

    def test_oversized_frame_disconnects(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2.0)
        self.addCleanup(sock.close)
        sock.connect(("127.0.0.1", self.port))
        chan = proto.Channel(sock)
        chan.send(proto.make_handshake("client", os.getpid()))
        self.assertIsNotNone(chan.recv())  # 握手成功
        try:
            sock.sendall((IPC_MAX_FRAME + 1).to_bytes(4, "big"))
            got = chan.recv()
        except (IpcError, OSError):
            got = None
        self.assertIsNone(got)

    def test_client_rejects_non_aris_listener(self):
        """端口段里有别的程序在听 → 握手魔数不对 → 换下一个端口 / 报握手错。"""
        fake = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        fake.bind(("127.0.0.1", 0))
        fake.listen(1)
        fake_port = fake.getsockname()[1]
        self.addCleanup(fake.close)

        def _serve():
            try:
                conn, _ = fake.accept()
                conn.recv(4096)
                conn.sendall(proto.encode_frame({"magic": "别的", "proto": 1, "role": "backend"}))
                conn.close()
            except OSError:
                pass

        threading.Thread(target=_serve, daemon=True).start()
        with self.assertRaises(HandshakeError):
            IpcClient.connect(timeout=1.0, port=fake_port)

    def test_binds_loopback_only(self):
        listener = self.server._listener
        self.assertEqual(listener.getsockname()[0], "127.0.0.1")


class PortRangeTest(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": self._td.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = Config.load()
        self.rt = Runtime(self.cfg)
        self.addCleanup(self.rt.stop)

    def test_picks_next_free_port(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", IPC_PORT_FIRST))
        blocker.listen(1)
        self.addCleanup(blocker.close)

        server = IpcServer(self.rt, write_ports=False)
        self.addCleanup(server.stop)
        port = server.start()
        self.assertEqual(port, IPC_PORT_FIRST + 1)

    def test_all_ports_taken_raises(self):
        blockers = []
        for p in range(IPC_PORT_FIRST, IPC_PORT_LAST + 1):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.bind(("127.0.0.1", p))
                s.listen(1)
                blockers.append(s)
            except OSError:
                s.close()
        for s in blockers:
            self.addCleanup(s.close)

        server = IpcServer(self.rt, write_ports=False)
        with self.assertRaises(IpcError) as ctx:
            server.start()
        self.assertIn("全部被占用", str(ctx.exception))

    def test_stop_removes_port_files(self):
        server = IpcServer(self.rt, write_ports=True)
        server.start()
        self.assertTrue(proto.read_port_files())
        server.stop()
        self.assertEqual(proto.read_port_files(), [])


if __name__ == "__main__":
    unittest.main()
