"""阶段 5 的续篇：**启动时自动提权**。

单独一个文件是因为 `test_stage5.py` 已过 32 KB 提醒档。

覆盖：
1. `is_admin` / `describe` / `relaunch_as_admin` 的判定与错误翻译
2. `should_elevate` 的 6 种跳过原因
3. `daemon._maybe_elevate` 的三条路径：已是管理员 / 拉起成功 / 用户点「否」
4. Intent 解析：daemon 开关可任意组合；`--mcp` 仍不接受其他参数
5. 自启命令带 `--no-elevate`
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from aris2.entry import cli as climod
from aris2.entry import daemon as daemonmod
from aris2.entry import elevate
from aris2.entry.intent import KIND_DAEMON, UsageError, parse_argv


class _FakeShell:
    """替掉 `ctypes.windll.shell32`。真的调 ShellExecuteW 会弹 UAC。"""

    def __init__(self, admin: int = 0, result: int = 33):
        self.admin = admin
        self.result = result
        self.calls: list = []

    def IsUserAnAdmin(self) -> int:  # noqa: N802 —— 跟 Win32 名字一致
        return self.admin

    def ShellExecuteW(self, hwnd, verb, exe, params, cwd, show):  # noqa: N802
        self.calls.append((verb, exe, params, cwd, show))
        return self.result


class _Cfg:
    def __init__(self, mode: str = "auto"):
        self.mode = mode

    def get(self, key, default=None):
        return self.mode if key == "general.elevate" else default


class ElevateCoreTest(unittest.TestCase):

    def test_is_admin_true_and_false(self):
        with mock.patch.object(elevate, "_shell32", lambda: _FakeShell(admin=1)):
            self.assertTrue(elevate.is_admin())
        with mock.patch.object(elevate, "_shell32", lambda: _FakeShell(admin=0)):
            self.assertFalse(elevate.is_admin())

    def test_is_admin_breaks_to_false(self):
        """拿不到 API 时按「没有管理员权限」处理 —— 宁可多提一次，别假装已提权。"""

        class _Broken:
            def IsUserAnAdmin(self):  # noqa: N802
                raise AttributeError("no such function")

        with mock.patch.object(elevate, "_shell32", lambda: _Broken()):
            self.assertFalse(elevate.is_admin())

    def test_describe(self):
        self.assertIn("点了「否」", elevate.describe(elevate.ERROR_CANCELLED))
        self.assertIn("拒绝访问", elevate.describe(5))
        self.assertEqual(elevate.describe(33), "已启动")
        self.assertEqual(elevate.describe(7), "错误码 7")

    def test_relaunch_uses_runas_and_keeps_flags(self):
        fake = _FakeShell(result=42)
        with mock.patch.object(elevate, "_shell32", lambda: fake):
            code = elevate.relaunch_as_admin(elevate.relaunch_argv(
                {"keep_console": True, "no_tray": True}))
        self.assertEqual(code, 42)
        verb, _exe, params, _cwd, show = fake.calls[0]
        self.assertEqual(verb, "runas")
        self.assertEqual(show, elevate.SW_SHOWNORMAL)
        for token in ("--elevated", "--keep-console", "--no-tray"):
            self.assertIn(token, params)

    def test_relaunch_argv_always_marks_elevated(self):
        self.assertEqual(elevate.relaunch_argv({}), ["--elevated"])

    def test_should_elevate_paths(self):
        with mock.patch.object(elevate, "_shell32", lambda: _FakeShell(admin=0)):
            self.assertEqual(elevate.should_elevate({}, _Cfg()),
                             (True, ""))
            self.assertFalse(elevate.should_elevate({"elevated": True}, _Cfg())[0])
            self.assertIn("--no-elevate",
                          elevate.should_elevate({"no_elevate": True}, _Cfg())[1])
            self.assertIn("never",
                          elevate.should_elevate({}, _Cfg("never"))[1])

        with mock.patch.object(elevate, "_shell32", lambda: _FakeShell(admin=1)):
            # 已经是管理员：不是「跳过」，所以原因为空
            self.assertEqual(elevate.should_elevate({}, _Cfg()), (False, ""))

    def test_env_switch(self):
        old = os.environ.get("ARIS_NO_ELEVATE")
        try:
            os.environ["ARIS_NO_ELEVATE"] = "1"
            with mock.patch.object(elevate, "_shell32", lambda: _FakeShell(admin=0)):
                need, reason = elevate.should_elevate({}, _Cfg())
            self.assertFalse(need)
            self.assertIn("ARIS_NO_ELEVATE", reason)
        finally:
            if old is None:
                os.environ.pop("ARIS_NO_ELEVATE", None)
            else:
                os.environ["ARIS_NO_ELEVATE"] = old


class DaemonElevateTest(unittest.TestCase):

    def test_already_admin_does_not_relaunch(self):
        fake = _FakeShell(admin=1)
        with mock.patch.object(elevate, "_shell32", lambda: fake), \
             mock.patch.object(daemonmod, "_load_config_for_elevation", lambda: _Cfg()):
            import io
            out, err = io.StringIO(), io.StringIO()
            relaunched, note = daemonmod._maybe_elevate({}, out, err)
        self.assertEqual((relaunched, note), (False, ""))
        self.assertEqual(fake.calls, [])
        self.assertEqual(out.getvalue(), "")

    def test_relaunch_success_exits_parent(self):
        fake = _FakeShell(admin=0, result=42)
        with mock.patch.object(elevate, "_shell32", lambda: fake), \
             mock.patch.object(daemonmod, "_load_config_for_elevation", lambda: _Cfg()):
            import io
            out, err = io.StringIO(), io.StringIO()
            relaunched, note = daemonmod._maybe_elevate({}, out, err)
        self.assertTrue(relaunched)
        self.assertEqual(note, "")
        self.assertIn("管理员权限重新启动", out.getvalue())
        self.assertEqual(len(fake.calls), 1)

    def test_user_declines_continues_non_admin(self):
        fake = _FakeShell(admin=0, result=elevate.ERROR_CANCELLED)
        with mock.patch.object(elevate, "_shell32", lambda: fake), \
             mock.patch.object(daemonmod, "_load_config_for_elevation", lambda: _Cfg()):
            import io
            out, err = io.StringIO(), io.StringIO()
            relaunched, note = daemonmod._maybe_elevate({}, out, err)
        self.assertFalse(relaunched)          # 不退出，继续以普通权限跑
        self.assertIn("点了「否」", note)
        self.assertIn("继续以普通权限运行", err.getvalue())

    def test_no_elevate_flag_skips_shell_call(self):
        fake = _FakeShell(admin=0, result=42)
        with mock.patch.object(elevate, "_shell32", lambda: fake), \
             mock.patch.object(daemonmod, "_load_config_for_elevation", lambda: _Cfg()):
            import io
            relaunched, note = daemonmod._maybe_elevate(
                {"no_elevate": True}, io.StringIO(), io.StringIO())
        self.assertFalse(relaunched)
        self.assertIn("--no-elevate", note)
        self.assertEqual(fake.calls, [])


class IntentDaemonFlagsTest(unittest.TestCase):

    def test_flags_combine_in_any_order(self):
        for argv in (["--no-tray", "--keep-console", "--elevated"],
                     ["--elevated", "--no-tray"],
                     ["--daemon", "--no-elevate"]):
            intent = parse_argv(argv)
            self.assertEqual(intent.kind, KIND_DAEMON, argv)

    def test_flags_set_expected_keys(self):
        intent = parse_argv(["--no-tray", "--keep-console", "--no-elevate", "--elevated"])
        self.assertTrue(intent.flags["no_tray"])
        self.assertTrue(intent.flags["keep_console"])
        self.assertTrue(intent.flags["no_elevate"])
        self.assertTrue(intent.flags["elevated"])

    def test_unknown_flag_under_daemon_rejected(self):
        with self.assertRaises(UsageError):
            parse_argv(["--no-tray", "飞起来"])

    def test_mcp_still_rejects_extra_args(self):
        with self.assertRaises(UsageError):
            parse_argv(["--mcp", "--no-tray"])


class AutostartCommandTest(unittest.TestCase):

    def test_autostart_never_elevates(self):
        """登录时弹 UAC 没人点，自启命令必须带 --no-elevate。"""
        self.assertIn("--no-elevate", climod._autostart_command())


class McpRequestIdRegressionTest(unittest.TestCase):
    def test_null_request_id_gets_a_response(self):
        """JSON-RPC permits null as an id; only a missing id denotes a notification."""
        import io
        import json
        from aris2.entry.mcp import McpServer

        payload = json.dumps({"jsonrpc": "2.0", "id": None, "method": "ping"}) + chr(10)
        out = io.StringIO()
        server = McpServer(stdin=io.StringIO(payload), stdout=out, stderr=io.StringIO())
        self.assertEqual(server.serve_forever(), 0)
        got = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(got, [{"jsonrpc": "2.0", "id": None, "result": {}}])


if __name__ == "__main__":
    unittest.main()
