"""argv → Intent。**参数只解析一次**（doc/18 5）。

1.0 的病根：冷启动和热转发是两套平行逻辑，靠人脑同步，已经出现不一致 ——
`--task` / `--once` 在热路径上直接丢，没被映射的参数一律兜底成「弹窗」。

2.0 的做法：
  - argv 解析一次，产出一个 :class:`Intent`；
  - 冷启动和热转发只是「Intent 的两个执行环境」，共用同一段 apply；
  - **没有兜底行为**：不认识的参数直接报用法错（退出码 2），不许变成弹窗或别的什么。

## 角色划分

| argv | 角色 |
| --- | --- |
| （空）/ ``--daemon`` | 起后端常驻进程 |
| ``--mcp`` | MCP Server（stdio） |
| ``<子命令> ...`` | CLI 客户端 |
| ``--version`` / ``--help`` | 打印后退出（不连后端） |
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..ipc.proto import parse_port

KIND_DAEMON = "daemon"
KIND_CLI = "cli"
KIND_MCP = "mcp"


class UsageError(Exception):
    """用法错。CLI 打印后退出码 2。"""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Intent:
    """一次调用的意图。"""

    kind: str
    cmd: str = ""
    args: Dict[str, Any] = field(default_factory=dict)
    #: 位置参数（已经校验过个数）
    positional: List[str] = field(default_factory=list)
    #: 全局开关：json / no_tray / port
    flags: Dict[str, Any] = field(default_factory=dict)


#: daemon 角色开关 → 要写的 flags 键（``None`` = 只表示「进 daemon 模式」）。
#: **可以任意组合、顺序无关** —— 提权后重新拉起时要一次带上好几个。
_DAEMON_FLAGS: Dict[str, Optional[str]] = {
    "--daemon": None,
    "--no-tray": "no_tray",
    "--keep-console": "keep_console",
    "--no-elevate": "no_elevate",
    # 内部用：提权后拉起的子进程带这个，防止无限递归提权
    "--elevated": "elevated",
}

#: 子命令 → (选项名→参数名, 开关名→参数名, 位置参数个数 | ``-1`` 表示「0 或 1 个」)
#: 开关必须映射到**规范名**，否则 ``--follow`` 和 ``-f`` 会存成两个不同的键。
COMMANDS: Dict[str, Tuple[Dict[str, str], Dict[str, str], Any]] = {
    "list": ({"--kind": "kind"}, {}, 0),
    "show": ({}, {}, 1),
    "run": ({"--task": "task", "--node": "node"}, {}, 1),
    "stop": ({}, {}, 1),
    "status": ({}, {}, -1),
    "logs": (
        {"--chain": "chain", "--task": "task", "--node": "node",
         "--level": "level", "-n": "n", "--lines": "n"},
        {"--follow": "follow", "-f": "follow"},
        0,
    ),
    "history": ({"--limit": "limit"}, {}, -1),
    "reload": ({}, {}, 0),
    "shutdown": ({}, {}, 0),
    "autostart": ({}, {}, 1),
    "version": ({}, {}, 0),
    "help": ({}, {}, 0),
}

#: 全局开关（出现在子命令之前或之后都行）
GLOBAL_FLAGS = ("--json",)

#: 需要带值的全局选项
GLOBAL_OPTS = {"--port": "port"}

HELP_TEXT = """Aris 2.0 —— 任务链调度器

用法：
  Aris.exe                      起后端常驻进程（托盘）
  Aris.exe --daemon             同上
  Aris.exe --no-tray            起后端但不建托盘图标（纯无界面）
  Aris.exe --keep-console       起后端但保留控制台窗口（调试用）
  Aris.exe --no-elevate         起后端但不自动提权（自启就是这么用的）
  Aris.exe --mcp                MCP Server（stdio，给 AI 客户端用）
  Aris.exe <子命令> [参数]      CLI 客户端

子命令：
  list [--kind normal|temp]     列出任务链
  show <链>                     看一条链的结构（任务 → 节点 → 连线）
  run <链> [--task ID] [--node ID]
                                触发运行；--node 要求该节点 expose=true
  stop <链>                     停止正在跑的链
  status [链]                   运行状态（不给链 = 总览）
  logs [--chain 链] [--task ID] [--node ID] [--level L] [-n N] [--follow]
                                取日志；--follow 实时跟随
  history [链] [--limit N]      运行历史
  reload                        强制重新扫任务链目录
  shutdown                      让后端退出
  autostart on|off|status       开机自启
  version / help

全局：
  --json                        输出 JSON（给脚本 / Agent 用）
  --port N                      指定后端端口（默认自动发现）

退出码：0 成功 / 1 失败 / 2 用法错
"""


def parse_argv(argv: List[str]) -> Intent:
    """把 argv 解析成 Intent。用法错抛 :class:`UsageError`。"""
    argv = list(argv)

    # ---- 全局开关先摘掉（--json / --port N）----
    flags: Dict[str, Any] = {}
    rest: List[str] = []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token in GLOBAL_FLAGS:
            flags[token.lstrip("-")] = True
            i += 1
            continue
        if token in GLOBAL_OPTS:
            if i + 1 >= len(argv):
                raise UsageError("%s 需要一个值" % token)
            value = argv[i + 1]
            port = parse_port(value)
            if port is None:
                raise UsageError("%s 需要 1~65535 的十进制端口号" % token)
            flags[GLOBAL_OPTS[token]] = port
            i += 2
            continue
        rest.append(token)
        i += 1

    if not rest:
        return Intent(kind=KIND_DAEMON, flags=flags)

    head = rest[0]

    # ---- 角色开关 ----
    if head == "--mcp":
        if len(rest) > 1:
            raise UsageError("--mcp 不接受其他参数：%s" % " ".join(rest[1:]))
        return Intent(kind=KIND_MCP, flags=flags)

    # daemon 的角色开关可以任意组合、顺序无关（--no-tray --keep-console 之类）
    if head in _DAEMON_FLAGS:
        key = _DAEMON_FLAGS[head]
        if key:
            flags[key] = True
        j = 1
        while j < len(rest):
            tok = rest[j]
            if tok not in _DAEMON_FLAGS:
                raise UsageError("daemon 模式只接受 %s，不认识：%s"
                                 % (" / ".join(_DAEMON_FLAGS), tok))
            key = _DAEMON_FLAGS[tok]
            if key:
                flags[key] = True
            j += 1
        return Intent(kind=KIND_DAEMON, flags=flags)

    if head in ("--version", "-V"):
        return Intent(kind=KIND_CLI, cmd="version", flags=flags)
    if head in ("--help", "-h", "/?"):
        return Intent(kind=KIND_CLI, cmd="help", flags=flags)

    # ---- 子命令 ----
    cmd = head
    spec = COMMANDS.get(cmd)
    if spec is None:
        raise UsageError("不认识的命令：%s（用 --help 看用法）" % cmd)

    opts, switches, pos_spec = spec
    args: Dict[str, Any] = {}
    positional: List[str] = []
    tail = rest[1:]
    j = 0
    while j < len(tail):
        token = tail[j]
        if token in opts:
            if j + 1 >= len(tail):
                raise UsageError("%s 需要一个值" % token)
            args[opts[token]] = tail[j + 1]
            j += 2
            continue
        if token in switches:
            args[switches[token]] = True
            j += 1
            continue
        if token.startswith("-"):
            raise UsageError("%s 不认识选项 %s" % (cmd, token))
        positional.append(token)
        j += 1

    if pos_spec == -1:
        if len(positional) > 1:
            raise UsageError("%s 最多一个位置参数，实际给了 %d 个" % (cmd, len(positional)))
    elif len(positional) != pos_spec:
        need = "%d 个" % pos_spec
        raise UsageError(
            "%s 需要 %s位置参数，实际给了 %d 个" % (cmd, need, len(positional))
        )

    # 值类型规整
    if "n" in args:
        if not str(args["n"]).isdigit():
            raise UsageError("-n / --lines 的值应该是数字，实际是 %r" % (args["n"],))
        args["n"] = int(args["n"])
    if "limit" in args:
        if not str(args["limit"]).isdigit():
            raise UsageError("--limit 的值应该是数字，实际是 %r" % (args["limit"],))
        args["limit"] = int(args["limit"])
    if cmd == "autostart":
        action = positional[0] if positional else ""
        if action not in ("on", "off", "status"):
            raise UsageError("autostart 只接受 on / off / status，实际是 %r" % action)

    if cmd == "run" and args.get("task") and args.get("node"):
        # 两个都给是允许的（executor 会校验节点属于该任务），这里不拦
        pass

    return Intent(kind=KIND_CLI, cmd=cmd, args=args, positional=positional, flags=flags)


def describe(intent: Intent) -> str:
    """给人看的意图描述（启动日志用）。"""
    if intent.kind == KIND_DAEMON:
        return "后端常驻进程"
    if intent.kind == KIND_MCP:
        return "MCP Server（stdio）"
    parts = [intent.cmd] + list(intent.positional)
    for key, value in sorted(intent.args.items()):
        parts.append("--%s=%s" % (key, value))
    return "CLI：" + " ".join(parts)


def parse_or_none(argv: List[str]) -> Optional[Intent]:
    """解析失败返回 None（给不想抛异常的调用方用）。"""
    try:
        return parse_argv(argv)
    except UsageError:
        return None
