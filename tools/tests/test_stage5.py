"""阶段 5 自测：三个入口。

覆盖蓝图 5.5 的验收项：Intent 解析（没有兜底行为，不认识的参数不许变成弹窗）、
CLI 各命令端到端、后端连不上时清晰报错、MCP stdio 的 initialize / tools/list / tools/call、
单实例锁（第二个 daemon 起不来）、托盘失败降级。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from aris2 import config as cfgmod
from aris2.config import Config
from aris2.core.runtime import Runtime
from aris2.entry import cli, daemon, mcp
from aris2.entry.intent import (
    KIND_CLI,
    KIND_DAEMON,
    KIND_MCP,
    UsageError,
    parse_argv,
)
from aris2.entry.main import main as entry_main
from aris2.ipc.server import IpcServer
from helpers import chain, node, task


# --------------------------------------------------------------------------- Intent

class IntentTest(unittest.TestCase):

    def test_empty_is_daemon(self):
        got = parse_argv([])
        self.assertEqual(got.kind, KIND_DAEMON)

    def test_daemon_flag(self):
        self.assertEqual(parse_argv(["--daemon"]).kind, KIND_DAEMON)

    def test_no_tray_is_daemon(self):
        got = parse_argv(["--no-tray"])
        self.assertEqual(got.kind, KIND_DAEMON)
        self.assertTrue(got.flags["no_tray"])

    def test_mcp(self):
        self.assertEqual(parse_argv(["--mcp"]).kind, KIND_MCP)

    def test_mcp_rejects_extra_args(self):
        with self.assertRaises(UsageError):
            parse_argv(["--mcp", "多余的"])

    def test_daemon_rejects_extra_args(self):
        with self.assertRaises(UsageError):
            parse_argv(["--daemon", "多余的"])

    def test_version_and_help(self):
        self.assertEqual(parse_argv(["--version"]).cmd, "version")
        self.assertEqual(parse_argv(["-V"]).cmd, "version")
        self.assertEqual(parse_argv(["--help"]).cmd, "help")
        self.assertEqual(parse_argv(["-h"]).cmd, "help")

    def test_subcommand(self):
        got = parse_argv(["run", "甲", "--task", "t1", "--node", "n1"])
        self.assertEqual(got.kind, KIND_CLI)
        self.assertEqual(got.cmd, "run")
        self.assertEqual(got.positional, ["甲"])
        self.assertEqual(got.args, {"task": "t1", "node": "n1"})

    def test_unknown_command_is_usage_error_not_fallback(self):
        """1.0 的病根：没映射的参数兜底成「弹窗」。2.0 必须报用法错。"""
        with self.assertRaises(UsageError) as ctx:
            parse_argv(["我不知道"])
        self.assertIn("不认识的命令", ctx.exception.message)

    def test_unknown_option_is_usage_error(self):
        with self.assertRaises(UsageError) as ctx:
            parse_argv(["list", "--飞起来"])
        self.assertIn("不认识选项", ctx.exception.message)

    def test_wrong_positional_count(self):
        with self.assertRaises(UsageError):
            parse_argv(["show"])
        with self.assertRaises(UsageError):
            parse_argv(["show", "a", "b"])
        with self.assertRaises(UsageError):
            parse_argv(["list", "多余的"])

    def test_optional_positional(self):
        self.assertEqual(parse_argv(["status"]).positional, [])
        self.assertEqual(parse_argv(["status", "甲"]).positional, ["甲"])
        with self.assertRaises(UsageError):
            parse_argv(["status", "a", "b"])

    def test_option_missing_value(self):
        with self.assertRaises(UsageError):
            parse_argv(["run", "甲", "--task"])

    def test_global_json_flag(self):
        self.assertTrue(parse_argv(["--json", "list"]).flags["json"])
        self.assertTrue(parse_argv(["list", "--json"]).flags["json"])

    def test_global_port(self):
        self.assertEqual(parse_argv(["--port", "47999", "list"]).flags["port"], 47999)

    def test_global_port_bad_value(self):
        with self.assertRaises(UsageError):
            parse_argv(["--port", "不是数字", "list"])
        with self.assertRaises(UsageError):
            parse_argv(["--port"])

    def test_logs_switches_and_n(self):
        got = parse_argv(["logs", "--chain", "甲", "-n", "50", "--follow"])
        self.assertEqual(got.args["chain"], "甲")
        self.assertEqual(got.args["n"], 50)
        self.assertTrue(got.args["follow"])
        self.assertEqual(parse_argv(["logs", "-f"]).args["follow"], True)
        self.assertEqual(parse_argv(["logs", "--lines", "10"]).args["n"], 10)

    def test_logs_bad_n(self):
        with self.assertRaises(UsageError):
            parse_argv(["logs", "-n", "很多"])

    def test_history_limit(self):
        self.assertEqual(parse_argv(["history", "--limit", "20"]).args["limit"], 20)
        with self.assertRaises(UsageError):
            parse_argv(["history", "--limit", "很多"])

    def test_autostart_action(self):
        self.assertEqual(parse_argv(["autostart", "on"]).positional, ["on"])
        with self.assertRaises(UsageError):
            parse_argv(["autostart", "也许"])

    def test_kind_filter(self):
        self.assertEqual(parse_argv(["list", "--kind", "temp"]).args["kind"], "temp")

    def test_no_fallback_for_any_unknown_flag(self):
        for bad in (["--show"], ["--hide"], ["-x"], ["list", "-x"]):
            with self.assertRaises(UsageError):
                parse_argv(bad)


# --------------------------------------------------------------------------- CLI

class CliNoBackendTest(unittest.TestCase):

    def test_version_needs_no_backend(self):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(parse_argv(["version"]), out=out, err=err)
        self.assertEqual(code, 0)
        self.assertIn("Aris 2.0.0", out.getvalue())

    def test_help_needs_no_backend(self):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(parse_argv(["help"]), out=out, err=err)
        self.assertEqual(code, 0)
        self.assertIn("子命令", out.getvalue())

    def test_unreachable_backend_exits_1_with_hint(self):
        out, err = io.StringIO(), io.StringIO()
        # 用一个肯定没人听的端口
        intent = parse_argv(["--port", "47991", "status"])
        code = cli.main(intent, out=out, err=err)
        self.assertEqual(code, 1)
        self.assertIn("连不上", err.getvalue())
        self.assertIn("先启动后端", err.getvalue())


class CliEndToEndTest(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": self._td.name})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.rt = Runtime(Config.load())
        self.addCleanup(self.rt.stop)
        self.rt.start()
        self.server = IpcServer(self.rt, write_ports=False)
        self.addCleanup(self.server.stop)
        self.port = self.server.start()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        intent = parse_argv(["--port", str(self.port)] + argv)
        code = cli.main(intent, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def put(self, cid="c1", name="甲", code="pass", **kw):
        c = chain([task("t1", [node("n1", code)])], id=cid, name=name, **kw)
        self.rt.save_chain(c)
        return c

    def test_list(self):
        self.put()
        code, out, _ = self.run_cli(["list"])
        self.assertEqual(code, 0)
        self.assertIn("甲", out)

    def test_list_empty(self):
        code, out, _ = self.run_cli(["list"])
        self.assertEqual(code, 0)
        self.assertIn("没有任务链", out)

    def test_list_json(self):
        self.put()
        code, out, _ = self.run_cli(["--json", "list"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data[0]["name"], "甲")

    def test_show(self):
        self.put(code="pass")
        code, out, _ = self.run_cli(["show", "甲"])
        self.assertEqual(code, 0)
        self.assertIn("任务：t1", out)
        self.assertIn("节点：n1", out)

    def test_show_unknown_exits_1(self):
        code, _, err = self.run_cli(["show", "没有这条"])
        self.assertEqual(code, 1)
        self.assertIn("chain_not_found", err)

    def test_run_and_wait(self):
        self.put(code="log.info('CLI 触发的')")
        code, out, _ = self.run_cli(["run", "甲"])
        self.assertEqual(code, 0)
        self.assertIn("已受理", out)
        self._wait_idle()
        logs = self.rt.handle("tail_log", {"n": 999})
        self.assertTrue(any("CLI 触发的" in r["msg"] for r in logs))

    def test_run_unknown_exits_1(self):
        code, _, err = self.run_cli(["run", "没有这条"])
        self.assertEqual(code, 1)
        self.assertIn("chain_not_found", err)

    def test_run_unexposed_node_exits_1(self):
        self.put()
        code, _, err = self.run_cli(["run", "甲", "--node", "n1"])
        self.assertEqual(code, 1)
        self.assertIn("node_not_exposed", err)

    def test_run_exposed_node(self):
        c = chain([task("t1", [
            node("n1", "log.info('不该')"),
            node("n2", "log.info('从暴露节点')", expose=True),
        ])], id="c1", name="甲")
        self.rt.save_chain(c)
        code, _, _ = self.run_cli(["run", "甲", "--node", "n2"])
        self.assertEqual(code, 0)
        self._wait_idle()
        logs = [r["msg"] for r in self.rt.handle("tail_log", {"n": 999})]
        self.assertIn("从暴露节点", logs)
        self.assertNotIn("不该", logs)

    def test_stop_when_not_running(self):
        self.put()
        code, _, err = self.run_cli(["stop", "甲"])
        self.assertEqual(code, 1)
        self.assertIn("没有在跑", err)

    def test_status_overview(self):
        self.put()
        code, out, _ = self.run_cli(["status"])
        self.assertEqual(code, 0)
        self.assertIn("链 1 条", out)

    def test_status_for_chain(self):
        self.put()
        code, out, _ = self.run_cli(["status", "甲"])
        self.assertEqual(code, 0)
        self.assertIn("没有在跑", out)

    def test_logs(self):
        self.put(code="log.info('日志内容')")
        self.run_cli(["run", "甲"])
        self._wait_idle()
        code, out, _ = self.run_cli(["logs", "-n", "999"])
        self.assertEqual(code, 0)
        self.assertIn("日志内容", out)

    def test_logs_json(self):
        self.put(code="log.info('JSON 日志')")
        self.run_cli(["run", "甲"])
        self._wait_idle()
        code, out, _ = self.run_cli(["--json", "logs", "-n", "999"])
        self.assertEqual(code, 0)
        self.assertTrue(any(r["msg"] == "JSON 日志" for r in json.loads(out)))

    def test_history(self):
        self.put()
        self.run_cli(["run", "甲"])
        self._wait_idle()
        code, out, _ = self.run_cli(["history", "甲"])
        self.assertEqual(code, 0)
        self.assertIn("ok", out)

    def test_history_empty(self):
        code, out, _ = self.run_cli(["history"])
        self.assertEqual(code, 0)
        self.assertIn("没有运行历史", out)

    def test_reload(self):
        self.put()
        code, out, _ = self.run_cli(["reload"])
        self.assertEqual(code, 0)
        self.assertIn("1 条链", out)

    def test_shutdown(self):
        code, out, _ = self.run_cli(["shutdown"])
        self.assertEqual(code, 0)
        self.assertTrue(self.rt.wait_shutdown(timeout=1.0))

    def test_bad_command_usage_exit_2(self):
        out, err = io.StringIO(), io.StringIO()
        code = entry_main(["飞起来"], out=out, err=err)
        self.assertEqual(code, 2)
        self.assertIn("用法错", err.getvalue())

    def test_entry_routes_version(self):
        out, err = io.StringIO(), io.StringIO()
        code = entry_main(["--version"], out=out, err=err)
        self.assertEqual(code, 0)
        self.assertIn("Aris", out.getvalue())

    def _wait_idle(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.rt._lock:
                if not self.rt._runs:
                    return
            time.sleep(0.02)


# --------------------------------------------------------------------------- MCP

class McpTest(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        patcher = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": self._td.name})
        patcher.start()
        self.addCleanup(patcher.stop)

        self.rt = Runtime(Config.load())
        self.addCleanup(self.rt.stop)
        self.rt.start()
        self.server = IpcServer(self.rt, write_ports=False)
        self.addCleanup(self.server.stop)
        self.port = self.server.start()

        self.rt.save_chain(chain([task("t1", [node("n1", "log.info('MCP 触发')")])],
                                 id="c1", name="甲"))

    def talk(self, messages, port=None):
        """喂几行 JSON-RPC，返回解析后的响应列表。"""
        payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
        out, err = io.StringIO(), io.StringIO()
        server = mcp.McpServer(
            stdin=io.StringIO(payload), stdout=out, stderr=err,
            port=self.port if port is None else port,
        )
        server.serve_forever()
        lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        return [json.loads(ln) for ln in lines], err.getvalue()

    def test_initialize(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2025-06-18"}}])
        self.assertEqual(got[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(got[0]["result"]["serverInfo"]["name"], "aris")
        self.assertIn("tools", got[0]["result"]["capabilities"])

    def test_initialize_unknown_protocol_falls_back(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "1999-01-01"}}])
        self.assertEqual(got[0]["result"]["protocolVersion"], "2024-11-05")

    def test_notification_gets_no_response(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "method": "notifications/initialized"}])
        self.assertEqual(got, [])

    def test_ping(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 2, "method": "ping"}])
        self.assertEqual(got[0]["result"], {})

    def test_tools_list_has_seven(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 3, "method": "tools/list"}])
        tools = got[0]["result"]["tools"]
        self.assertEqual(len(tools), 7)
        names = {t["name"] for t in tools}
        self.assertEqual(names, {
            "list_chains", "get_chain", "run_chain", "stop_chain",
            "get_status", "tail_log", "get_history",
        })
        for tool in tools:
            self.assertIn("inputSchema", tool)
            self.assertIn("description", tool)

    def test_no_destructive_tools(self):
        """第一版不给改链 / 删链这类破坏性 tool。"""
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 3, "method": "tools/list"}])
        names = {t["name"] for t in got[0]["result"]["tools"]}
        for bad in ("update_chain", "delete_chain", "save_chain", "write_config"):
            self.assertNotIn(bad, names)

    def test_call_list_chains(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                             "params": {"name": "list_chains", "arguments": {}}}])
        result = got[0]["result"]
        self.assertFalse(result["isError"])
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data[0]["name"], "甲")

    def test_call_get_chain(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                             "params": {"name": "get_chain", "arguments": {"chain": "甲"}}}])
        data = json.loads(got[0]["result"]["content"][0]["text"])
        self.assertEqual(data["id"], "c1")

    def test_call_run_chain(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                             "params": {"name": "run_chain", "arguments": {"chain": "甲"}}}])
        result = got[0]["result"]
        self.assertFalse(result["isError"])
        data = json.loads(result["content"][0]["text"])
        self.assertIn("run_id", data)
        self._wait_idle()
        logs = [r["msg"] for r in self.rt.handle("tail_log", {"n": 999})]
        self.assertIn("MCP 触发", logs)

    def test_call_run_chain_unknown_is_tool_error(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                             "params": {"name": "run_chain",
                                        "arguments": {"chain": "没有这条"}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("chain_not_found", result["content"][0]["text"])

    def test_call_stop_chain(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                             "params": {"name": "stop_chain", "arguments": {"chain": "甲"}}}])
        data = json.loads(got[0]["result"]["content"][0]["text"])
        self.assertEqual(data, {"stopped": False})

    def test_call_get_status(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                             "params": {"name": "get_status", "arguments": {}}}])
        data = json.loads(got[0]["result"]["content"][0]["text"])
        self.assertEqual(data["chain_count"], 1)

    def test_call_tail_log(self):
        self.rt.handle("run_chain", {"key": "c1"})
        self._wait_idle()
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 10, "method": "tools/call",
                             "params": {"name": "tail_log", "arguments": {"n": 999}}}])
        data = json.loads(got[0]["result"]["content"][0]["text"])
        self.assertTrue(any("MCP 触发" in r["msg"] for r in data))

    def test_call_get_history(self):
        self.rt.handle("run_chain", {"key": "c1"})
        self._wait_idle()
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 11, "method": "tools/call",
                             "params": {"name": "get_history", "arguments": {}}}])
        data = json.loads(got[0]["result"]["content"][0]["text"])
        self.assertEqual(len(data), 1)

    def test_unknown_tool_is_tool_error(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 12, "method": "tools/call",
                             "params": {"name": "删库", "arguments": {}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("未知 tool", result["content"][0]["text"])

    def test_unknown_method_is_jsonrpc_error(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 13, "method": "飞起来"}])
        self.assertEqual(got[0]["error"]["code"], -32601)

    def test_backend_unreachable_is_tool_error_not_crash(self):
        got, _ = self.talk(
            [{"jsonrpc": "2.0", "id": 14, "method": "tools/call",
              "params": {"name": "list_chains", "arguments": {}}}],
            port=47992,
        )
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("连不上", result["content"][0]["text"])

    def test_bad_json_line_ignored(self):
        out, err = io.StringIO(), io.StringIO()
        payload = "这不是 JSON\n" + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        server = mcp.McpServer(stdin=io.StringIO(payload), stdout=out, stderr=err, port=self.port)
        server.serve_forever()
        self.assertEqual(len(out.getvalue().strip().splitlines()), 1)
        self.assertIn("非 JSON", err.getvalue())

    def test_stdout_only_carries_protocol_frames(self):
        """stdout 只能写协议帧 —— 任何别的东西都会把协议搞坏。"""
        out, err = io.StringIO(), io.StringIO()
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
        server = mcp.McpServer(stdin=io.StringIO(payload), stdout=out, stderr=err, port=self.port)
        server.serve_forever()
        for line in out.getvalue().splitlines():
            if line.strip():
                json.loads(line)  # 每一行都必须是合法 JSON

    def _wait_idle(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.rt._lock:
                if not self.rt._runs:
                    return
            time.sleep(0.02)


# --------------------------------------------------------------------------- 单实例

class SingleInstanceTest(unittest.TestCase):

    def test_second_acquire_fails(self):
        first = daemon.SingleInstance()
        self.addCleanup(first.release)
        self.assertTrue(first.acquire())

        second = daemon.SingleInstance()
        self.assertFalse(second.acquire())

    def test_release_allows_reacquire(self):
        first = daemon.SingleInstance()
        self.assertTrue(first.acquire())
        first.release()
        second = daemon.SingleInstance()
        self.addCleanup(second.release)
        self.assertTrue(second.acquire())

    def test_name_contains_global_and_hash(self):
        name = daemon.SingleInstance().name
        self.assertTrue(name.startswith("Global\\"))
        self.assertIn("Aris2.SingleInstance", name)

    def test_daemon_main_reports_already_running(self):
        holder = daemon.SingleInstance()
        self.addCleanup(holder.release)
        self.assertTrue(holder.acquire())

        out, err = io.StringIO(), io.StringIO()
        code = daemon.main({"no_tray": True}, out=out, err=err)
        self.assertEqual(code, 0)
        self.assertIn("已经在运行", out.getvalue())


# --------------------------------------------------------------------------- 托盘

class _FakeRuntime:
    def __init__(self):
        self.logbus = mock.MagicMock()
        self.handled = []

    def handle(self, cmd, args=None, source=None):
        self.handled.append(cmd)
        return {"chain_count": 3, "temp_chain_count": 1, "running": []}

    def emit_event(self, name, data):
        pass


class TrayTest(unittest.TestCase):

    def test_status_text_idle(self):
        from aris2.entry.tray import Tray

        tray = Tray(_FakeRuntime())
        self.assertIn("空闲", tray._status_text())
        self.assertIn("3 条链", tray._status_text())

    def test_status_text_running(self):
        from aris2.entry.tray import Tray

        rt = _FakeRuntime()
        rt.handle = lambda *a, **k: {
            "chain_count": 2, "temp_chain_count": 0,
            "running": [{"chain_name": "甲"}, {"chain_name": "乙"}],
        }
        tray = Tray(rt)
        text = tray._status_text()
        self.assertIn("正在跑 2 条", text)
        self.assertIn("甲", text)

    def test_status_text_handles_failure(self):
        from aris2.entry.tray import Tray

        rt = _FakeRuntime()

        def _boom(*_a, **_k):
            raise RuntimeError("炸了")

        rt.handle = _boom
        self.assertIn("取状态失败", Tray(rt)._status_text())

    def test_start_never_raises(self):
        """托盘起不来只降级，不能抛异常把后端带崩。"""
        from aris2.entry.tray import Tray

        rt = _FakeRuntime()
        tray = Tray(rt, on_quit=lambda: None)
        try:
            result = tray.start()
        except Exception as exc:  # noqa: BLE001
            self.fail("tray.start() 抛了异常：%s" % exc)
        self.assertIsInstance(result, bool)
        tray.stop()

    def test_quit_callback_wired(self):
        from aris2.entry.tray import Tray

        called = []
        tray = Tray(_FakeRuntime(), on_quit=lambda: called.append(True))
        tray._on_command(1003)  # MENU_QUIT
        self.assertEqual(called, [True])

    def test_frontend_callback_wired(self):
        from aris2.entry.tray import Tray

        called = []
        rt = _FakeRuntime()
        tray = Tray(rt, on_open_frontend=lambda r: called.append(r))
        tray._on_command(1002)  # MENU_FRONTEND
        self.assertEqual(len(called), 1)

    def test_unknown_command_ignored(self):
        from aris2.entry.tray import Tray

        tray = Tray(_FakeRuntime())
        tray._on_command(9999)  # 不该抛


class LauncherTest(unittest.TestCase):
    """真的起一个子进程跑 ``main.py`` —— 打包就是把这个文件打成 exe。"""

    def setUp(self):
        self.root = Path(__file__).resolve().parents[2]
        self.launcher = self.root / "main.py"

    def _run(self, *args, timeout=20):
        return subprocess.run(
            [sys.executable, str(self.launcher)] + list(args),
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
        )

    def test_launcher_exists(self):
        self.assertTrue(self.launcher.is_file())

    def test_version_exit_0(self):
        done = self._run("version")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Aris", done.stdout)

    def test_help_exit_0(self):
        done = self._run("--help")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("子命令", done.stdout)

    def test_unknown_command_exit_2(self):
        done = self._run("飞起来")
        self.assertEqual(done.returncode, 2)
        self.assertIn("用法错", done.stderr)

    def test_no_backend_exit_1_with_hint(self):
        done = self._run("--port", "47993", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("连不上", done.stderr)
        self.assertIn("先启动后端", done.stderr)

    def test_piped_chinese_output_is_utf8(self):
        """输出被管道接走时必须是 UTF-8，不能按本地代码页重新编码成乱码。"""
        done = self._run("version")
        self.assertIn("协议", done.stdout)
        self.assertNotIn("鍗", done.stdout)


if __name__ == "__main__":
    unittest.main()
