"""CLI 客户端：把意图发给后端。

**CLI 不抢单实例锁** —— 这是 1.0 最别扭的地方（起一个完整进程再转发，还会丢参数）。
2.0 的 CLI 是瘦客户端，直接连后端发命令。

后端没在跑就清晰报错并提示怎么启动，**不要自己去拉起后端**。

退出码：``0`` 成功 / ``1`` 失败 / ``2`` 用法错。
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional, TextIO

from ..errors import BackendUnreachable, CommandError, HandshakeError, IpcError
from ..ipc.client import IpcClient
from ..version import APP_VERSION, IPC_CONNECT_TIMEOUT, PROTO_VERSION, SCHEMA_VERSION
from .intent import HELP_TEXT, Intent

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


class CliError(Exception):
    """CLI 自己的错误（打印后退出码 1）。"""


def main(intent: Intent, out: Optional[TextIO] = None,
         err: Optional[TextIO] = None) -> int:
    """执行一个 CLI 意图，返回退出码。"""
    out = out or sys.stdout
    err = err or sys.stderr
    cmd = intent.cmd

    # ---- 不需要后端的命令 ----
    if cmd == "version":
        out.write("Aris %s（协议 v%d，链文件 schema v%d）\n"
                  % (APP_VERSION, PROTO_VERSION, SCHEMA_VERSION))
        return EXIT_OK
    if cmd == "help":
        out.write(HELP_TEXT)
        return EXIT_OK
    if cmd == "autostart":
        return _autostart(intent, out, err)

    # ---- 需要后端 ----
    try:
        client = IpcClient.connect(
            timeout=IPC_CONNECT_TIMEOUT, port=intent.flags.get("port")
        )
    except BackendUnreachable as exc:
        err.write("连不上 Aris 后端：%s\n" % exc)
        err.write("提示：先启动后端（直接运行 Aris.exe，或 Aris.exe --daemon）。\n")
        return EXIT_FAIL
    except HandshakeError as exc:
        err.write("握手失败：%s\n" % exc)
        return EXIT_FAIL

    try:
        return _dispatch(intent, client, out, err)
    except CommandError as exc:
        err.write("失败：%s（%s）\n" % (exc.message, exc.code))
        return EXIT_FAIL
    except (IpcError, OSError) as exc:
        err.write("通信出错：%s\n" % exc)
        return EXIT_FAIL
    finally:
        client.close()


# --------------------------------------------------------------------------- 分发

def _dispatch(intent: Intent, client: IpcClient, out: TextIO, err: TextIO) -> int:
    cmd = intent.cmd
    args = intent.args
    pos = intent.positional
    as_json = bool(intent.flags.get("json"))

    if cmd == "list":
        data = client.call("list_chains", kind=args.get("kind"))
        _emit(out, data, as_json, _render_list)
        return EXIT_OK

    if cmd == "show":
        data = client.call("get_chain", key=pos[0])
        _emit(out, data, as_json, _render_chain)
        return EXIT_OK

    if cmd == "run":
        data = client.call(
            "run_chain",
            key=pos[0],
            task=args.get("task"),
            node=args.get("node"),
            trigger="cli",
        )
        if as_json:
            out.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        else:
            out.write("已受理：%s（run_id=%s）\n" % (data["chain_name"], data["run_id"]))
        return EXIT_OK

    if cmd == "stop":
        data = client.call("stop_chain", key=pos[0])
        if data.get("stopped"):
            out.write("已请求停止：%s\n" % pos[0])
            return EXIT_OK
        err.write("%s 现在没有在跑\n" % pos[0])
        return EXIT_FAIL

    if cmd == "status":
        data = client.call("get_status", key=pos[0] if pos else None)
        _emit(out, data, as_json, _render_status)
        return EXIT_OK

    if cmd == "logs":
        return _logs(intent, client, out, err)

    if cmd == "history":
        data = client.call(
            "get_history", key=pos[0] if pos else None, limit=int(args.get("limit", 50))
        )
        _emit(out, data, as_json, _render_history)
        return EXIT_OK

    if cmd == "reload":
        data = client.call("reload")
        out.write("已重新扫描：%d 条链\n" % data["chain_count"])
        return EXIT_OK

    if cmd == "shutdown":
        client.call("shutdown")
        out.write("已请求后端退出\n")
        return EXIT_OK

    err.write("内部错误：没处理的命令 %s\n" % cmd)
    return EXIT_FAIL


# --------------------------------------------------------------------------- logs

def _logs(intent: Intent, client: IpcClient, out: TextIO, err: TextIO) -> int:
    args = intent.args
    n = int(args.get("n", 200))
    follow = bool(args.get("follow"))

    got = client.call(
        "tail_log",
        n=n,
        chain=args.get("chain"),
        task=args.get("task"),
        node=args.get("node"),
        level=args.get("level"),
    )
    if intent.flags.get("json"):
        out.write(json.dumps(got, ensure_ascii=False, indent=2) + "\n")
    else:
        for rec in got:
            out.write(_log_line(rec) + "\n")
    out.flush()

    if not follow:
        return EXIT_OK

    client.subscribe(["log"])
    try:
        for msg in client.iter_events():
            if msg.get("event") != "log":
                continue
            out.write(_log_line(msg.get("data") or {}) + "\n")
            out.flush()
    except KeyboardInterrupt:
        return EXIT_OK
    return EXIT_OK


def _log_line(rec: Dict[str, Any]) -> str:
    import time

    stamp = time.strftime("%H:%M:%S", time.localtime(rec.get("ts", 0)))
    scope = "".join(
        "[%s]" % part
        for part in (rec.get("chain_id"), rec.get("task_id"), rec.get("node_id"))
        if part
    )
    return "%s %-5s %s%s" % (stamp, str(rec.get("level", "")).upper(), scope, rec.get("msg", ""))


# --------------------------------------------------------------------------- 渲染

def _emit(out: TextIO, data: Any, as_json: bool, renderer) -> None:
    if as_json:
        out.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        renderer(out, data)


def _render_list(out: TextIO, data: List[dict]) -> None:
    if not data:
        out.write("（没有任务链）\n")
        return
    for item in data:
        mark = "●" if item.get("running") else " "
        kind = "临时" if item.get("kind") == "temp" else "正常"
        enabled = "" if item.get("enabled") else "（已禁用）"
        out.write("%s [%s] %s%s\n" % (mark, kind, item.get("name") or item.get("id"), enabled))
        out.write("    id=%s  任务 %d / 节点 %d  下次=%s\n" % (
            item.get("id"), item.get("task_count", 0), item.get("node_count", 0),
            item.get("next_run") or "未排",
        ))


def _render_chain(out: TextIO, data: dict) -> None:
    out.write("链：%s（%s）\n" % (data.get("name"), data.get("id")))
    out.write("类型：%s  启用：%s  下次运行：%s\n" % (
        data.get("kind"), "是" if data.get("enabled") else "否", data.get("next_run") or "未排",
    ))
    sched = data.get("schedule") or {}
    out.write("定时：%s %s\n" % (sched.get("mode"), sched.get("times") or ""))
    for task in data.get("tasks", []):
        out.write("  任务：%s（%s）  重试 %s\n" % (
            task.get("name"), task.get("id"), task.get("retry", 0),
        ))
        for node in task.get("nodes", []):
            flags = []
            if node.get("expose"):
                flags.append("可被控制台调用")
            if node.get("on_fail") == "task":
                flags.append("失败=完全失败")
            if not node.get("enabled"):
                flags.append("已禁用")
            suffix = "  [%s]" % "，".join(flags) if flags else ""
            out.write("    节点：%s（%s）%s\n" % (node.get("name"), node.get("id"), suffix))
            if node.get("next"):
                out.write("        成功 → %s\n" % node["next"])
            if node.get("on_error"):
                out.write("        失败 → %s\n" % node["on_error"])


def _render_status(out: TextIO, data: dict) -> None:
    if "chain" in data:
        chain = data["chain"]
        out.write("链：%s（%s）\n" % (chain.get("name"), chain.get("id")))
        running = data.get("running")
        if running:
            out.write("运行中：run_id=%s 触发=%s\n" % (running["run_id"], running["trigger"]))
        else:
            out.write("没有在跑\n")
        progress = data.get("progress")
        if progress:
            out.write("当前：任务 %s / 节点 %s → %s\n" % (
                progress.get("task_name"), progress.get("node_name"), progress.get("state"),
            ))
        return
    out.write("链 %d 条（临时 %d 条），并发上限 %d，正在跑 %d 条\n" % (
        data.get("chain_count", 0), data.get("temp_chain_count", 0),
        data.get("max_parallel", 0), data.get("running_count", 0),
    ))
    for item in data.get("running", []):
        out.write("  ● %s  run_id=%s  触发=%s\n" % (
            item.get("chain_name"), item.get("run_id"), item.get("trigger"),
        ))


def _render_history(out: TextIO, data: List[dict]) -> None:
    if not data:
        out.write("（没有运行历史）\n")
        return
    import time

    for rec in data:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(rec.get("started", 0)))
        cost = max(0.0, rec.get("finished", 0) - rec.get("started", 0))
        out.write("%s  %-8s %6.1fs  %s  (%s)\n" % (
            stamp, rec.get("status"), cost, rec.get("chain_name"), rec.get("trigger"),
        ))
        if rec.get("error"):
            out.write("      %s\n" % rec["error"])


# --------------------------------------------------------------------------- 自启动

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "Aris"


def _autostart_command() -> str:
    """自启动命令行。

    **固定带 `--no-elevate`**：HKCU 的 Run 项由资源管理器在登录时拉起，
    那一刻弹 UAC 没人点、还会卡住登录。真需要管理员的自启请改用任务计划
    并勾「使用最高权限运行」。
    """
    from .. import config as cfgmod

    if getattr(sys, "frozen", False):
        return '"%s" --no-elevate' % sys.executable
    import os

    root = cfgmod.app_dir()
    return '"%s" "%s" --no-elevate' % (sys.executable, os.path.join(str(root), "main.py"))


def _autostart(intent: Intent, out: TextIO, err: TextIO) -> int:
    import winreg

    action = intent.positional[0] if intent.positional else "status"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_ALL_ACCESS)
    except OSError as exc:
        err.write("打不开注册表自启动项：%s\n" % exc)
        return EXIT_FAIL

    try:
        if action == "on":
            command = _autostart_command()
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, command)
            out.write("已开启开机自启：%s\n" % command)
            return EXIT_OK
        if action == "off":
            try:
                winreg.DeleteValue(key, _VALUE_NAME)
                out.write("已关闭开机自启\n")
            except FileNotFoundError:
                out.write("本来就没开\n")
            return EXIT_OK
        try:
            value, _kind = winreg.QueryValueEx(key, _VALUE_NAME)
            out.write("已开启：%s\n" % value)
        except FileNotFoundError:
            out.write("未开启\n")
        return EXIT_OK
    except OSError as exc:
        err.write("操作自启动项失败：%s\n" % exc)
        return EXIT_FAIL
    finally:
        winreg.CloseKey(key)
