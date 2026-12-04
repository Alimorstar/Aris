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
import uuid
from pathlib import Path
from unittest import mock

import ctypes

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

    # ---- 第 3 条：入参校验 / 不许崩 ----

    def test_non_object_params_does_not_crash(self):
        """params 是数组 / 字符串时以前直接 AttributeError 把 MCP 进程带走。"""
        got, _ = self.talk([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": [1, 2]},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": "你好"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": 7},
            {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        ])
        self.assertEqual(len(got), 4, "MCP 进程崩了 / 少回了响应：%r" % got)
        for i in (0, 1, 2):
            self.assertEqual(got[i]["error"]["code"], -32602)
            self.assertIn("params 必须是对象", got[i]["error"]["message"])
        # 崩过一次之后还能正常服务
        self.assertEqual(got[3]["result"], {})

    def test_non_object_request_line_gets_jsonrpc_error(self):
        out, err = io.StringIO(), io.StringIO()
        payload = "[1,2,3]\n" + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        mcp.McpServer(stdin=io.StringIO(payload), stdout=out, stderr=err, port=self.port).serve_forever()
        got = [json.loads(ln) for ln in out.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["error"]["code"], -32600)
        self.assertEqual(got[1]["result"], {})

    def test_method_must_be_string(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": 123}])
        self.assertEqual(got[0]["error"]["code"], -32600)

    def test_missing_required_arg_is_chinese_tool_error(self):
        """缺 chain 以前把后端的 TypeError 当 tool 错误回给 AI。"""
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "get_chain", "arguments": {}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        text = result["content"][0]["text"]
        self.assertIn("缺少必填参数", text)
        self.assertIn("chain", text)
        self.assertNotIn("TypeError", text)

    def test_unknown_argument_rejected(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "get_chain",
                                        "arguments": {"chain": "甲", "乱来": 1}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("未知参数", result["content"][0]["text"])
        self.assertIn("乱来", result["content"][0]["text"])

    def test_enum_violation_rejected(self):
        """kind:"Normal"（大小写错）以前静默返回空。"""
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "list_chains",
                                        "arguments": {"kind": "Normal"}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        text = result["content"][0]["text"]
        self.assertIn("取值不合法", text)
        self.assertIn("normal", text)

    def test_wrong_type_rejected(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "tail_log", "arguments": {"n": "很多"}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("类型不对", result["content"][0]["text"])

    def test_out_of_range_rejected(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "tail_log", "arguments": {"n": 0}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("太小", result["content"][0]["text"])

    def test_non_object_arguments_is_tool_error(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "get_chain", "arguments": ["甲"]}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("arguments 必须是对象", result["content"][0]["text"])

    def test_non_string_tool_name_is_tool_error(self):
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": 42, "arguments": {}}}])
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("name 必须是字符串", result["content"][0]["text"])

    def test_validation_happens_before_touching_backend(self):
        """入参不合格时不该先去连后端 —— 后端没跑也要回参数错。"""
        got, _ = self.talk(
            [{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "get_chain", "arguments": {}}}],
            port=47992,  # 肯定连不上
        )
        result = got[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("缺少必填参数", result["content"][0]["text"])
        self.assertNotIn("连不上", result["content"][0]["text"])

    def test_valid_optional_null_argument_still_works(self):
        """AI 客户端很爱把可选参数写成 null —— 当「没给」处理，不该报错。"""
        got, _ = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "get_status",
                                        "arguments": {"chain": None}}}])
        result = got[0]["result"]
        self.assertFalse(result["isError"])
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["chain_count"], 1)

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
    """单实例锁。

    **不抢真实的那把锁**（``Global\\Aris2.SingleInstance.<安装目录哈希>``）——
    用户真在跑后端时 ``assertTrue(first.acquire())`` 会直接失败，自测结果就依赖环境了。
    用带随机后缀的名字。
    """

    def setUp(self):
        self._name = "Global\\Aris2.SingleInstance.selftest.%s" % uuid.uuid4().hex

    def test_second_acquire_fails(self):
        first = daemon.SingleInstance(self._name)
        self.addCleanup(first.release)
        self.assertTrue(first.acquire())

        second = daemon.SingleInstance(self._name)
        self.assertFalse(second.acquire())

    def test_release_allows_reacquire(self):
        first = daemon.SingleInstance(self._name)
        self.assertTrue(first.acquire())
        first.release()
        second = daemon.SingleInstance(self._name)
        self.addCleanup(second.release)
        self.assertTrue(second.acquire())

    def test_name_contains_global_and_hash(self):
        # 只读名字，不 acquire —— 不碰真实锁
        name = daemon.SingleInstance().name
        self.assertTrue(name.startswith("Global\\"))
        self.assertIn("Aris2.SingleInstance", name)

    def test_custom_name_is_used(self):
        self.assertEqual(daemon.SingleInstance(self._name).name, self._name)

    def test_daemon_main_reports_already_running(self):
        holder = daemon.SingleInstance(self._name)
        self.addCleanup(holder.release)
        self.assertTrue(holder.acquire())

        out, err = io.StringIO(), io.StringIO()
        # 把同名的锁注进 daemon.main —— 不碰用户真实的后端锁
        code = daemon.main({"no_tray": True}, out=out, err=err,
                           lock=daemon.SingleInstance(self._name))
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

    def test_start_degrades_when_window_creation_fails(self):
        """托盘起不来只降级，不能抛异常把后端带崩。

        mock 掉 Win32 建窗口那一步 —— 不在测试进程里真 ``CreateWindowExW`` /
        ``Shell_NotifyIconW``（那会在桌面上闪一个托盘图标）。
        """
        from aris2.entry.tray import Tray

        rt = _FakeRuntime()
        tray = Tray(rt, on_quit=lambda: None)
        with mock.patch.object(Tray, "_create_window",
                               side_effect=OSError("没有交互式会话")):
            result = tray.start()
        self.assertIs(result, False, "建窗口失败时 start() 该返回 False")
        self.assertIsNone(tray._hwnd)
        self.assertFalse(tray._ok)
        warned = [c.args[0] for c in rt.logbus.warn.call_args_list if c.args]
        self.assertTrue(any("托盘初始化失败" in w for w in warned),
                        "降级必须记一条 warn，实际：%r" % warned)
        tray.stop()

    def test_start_reports_success_when_win32_calls_succeed(self):
        """建窗口 + 加图标都成功时 start() 返回 True（全程 mock，零副作用）。"""
        from aris2.entry import tray as traymod

        rt = _FakeRuntime()
        tray = traymod.Tray(rt, on_quit=lambda: None)
        calls = []
        ticks = {"n": 0}

        def _fake_create_window(self):
            self._hwnd = 4242
            calls.append("window")

        def _fake_add_icon(self):
            calls.append("icon")

        def _fake_get_message(_msg, _hwnd, _a, _b):
            ticks["n"] += 1
            return 1 if ticks["n"] == 1 else 0  # 第二轮就退出消息循环

        with mock.patch.object(traymod.Tray, "_create_window", _fake_create_window), \
             mock.patch.object(traymod.Tray, "_add_icon", _fake_add_icon), \
             mock.patch.object(traymod.ctypes.windll.user32, "GetMessageW",
                               side_effect=_fake_get_message):
            result = tray.start()
        self.assertIs(result, True)
        self.assertEqual(tray._hwnd, 4242)
        self.assertEqual(calls, ["window", "icon"])
        tray.stop()

    def test_taskbar_created_is_registered_message(self):
        """第 2 条：TaskbarCreated 必须用 RegisterWindowMessageW 取（0xC000~0xFFFF）。"""
        from aris2.entry import tray as traymod

        self.assertFalse(hasattr(traymod, "WM_TASKBARCREATED"),
                         "写死的 WM_APP+1 常量必须删掉")
        value = traymod.register_taskbar_created()
        self.assertGreaterEqual(value, 0xC000)
        self.assertLessEqual(value, 0xFFFF)
        self.assertNotEqual(value, 0x8001)

    def test_taskbar_created_message_readds_icon(self):
        """收到真实的 TaskbarCreated 消息要重新加图标（explorer.exe 重启后）。"""
        from aris2.entry import tray as traymod

        tray = traymod.Tray(_FakeRuntime())
        tray._hwnd = 4242
        tray._wm_taskbar_created = traymod.register_taskbar_created()
        self.assertNotEqual(tray._wm_taskbar_created, 0)

        added = []

        def _fake_add_icon(self):
            added.append(True)

        with mock.patch.object(traymod.Tray, "_add_icon", _fake_add_icon):
            tray._handle(4242, tray._wm_taskbar_created, 0, 0)
        self.assertEqual(added, [True], "TaskbarCreated 没触发重新加图标")

    def test_tray_callback_message_opens_menu(self):
        """托盘图标发来的是 WM_TRAY_CALLBACK，鼠标事件在 lParam 低字 —— 必须按这个拆。

        以前直接比 ``msg == WM_RBUTTONUP``（0x0205 vs 0x8002），菜单永远打不开。
        """
        from aris2.entry import tray as traymod

        tray = traymod.Tray(_FakeRuntime())
        tray._hwnd = 4242
        opened = []
        tray._show_menu = lambda: opened.append(True)

        tray._handle(4242, traymod.WM_TRAY_CALLBACK, 1, traymod.WM_RBUTTONUP)
        tray._handle(4242, traymod.WM_TRAY_CALLBACK, 1, traymod.WM_LBUTTONUP)
        self.assertEqual(opened, [True, True], "点托盘图标没弹菜单")

        # 托盘回调里的其它事件（比如鼠标移动）不该弹菜单
        tray._handle(4242, traymod.WM_TRAY_CALLBACK, 1, 0x0200)  # WM_MOUSEMOVE
        self.assertEqual(len(opened), 2)

    def test_setup_prototypes_declares_module_handle_restype(self):
        """第 7 条：GetModuleHandleW 必须声明 restype（64 位下默认 c_long 会截断）。"""
        from ctypes import wintypes

        from aris2.entry import tray as traymod

        traymod._setup_prototypes()  # 不许抛
        self.assertIs(ctypes.windll.kernel32.GetModuleHandleW.restype, wintypes.HMODULE)
        self.assertIs(ctypes.windll.user32.RegisterWindowMessageW.restype, wintypes.UINT)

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
