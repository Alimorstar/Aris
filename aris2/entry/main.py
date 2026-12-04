"""入口总调度：argv → Intent → 对应角色。

**参数只解析一次**（doc/18 5）。冷启动和热转发共用同一段 apply；
**没有兜底行为** —— 不认识的参数直接报用法错，不许变成弹窗或别的什么。
"""

from __future__ import annotations

import sys
from typing import List, Optional, TextIO

from . import cli, daemon, mcp
from .intent import (
    KIND_CLI,
    KIND_DAEMON,
    KIND_MCP,
    HELP_TEXT,
    UsageError,
    describe,
    parse_argv,
)

EXIT_USAGE = 2


def _configure_streams() -> None:
    """非交互（管道 / 重定向）时把 stdout / stderr 改成 UTF-8。

    交互式终端保持控制台自己的编码（不然在 GBK 终端上反而会乱）；
    但输出被管道接走时（脚本、Agent、``> file``）必须是 UTF-8，
    否则中文会按本地代码页重新编码成乱码。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 —— 改不了不影响运行
            pass


def main(argv: Optional[List[str]] = None,
         out: Optional[TextIO] = None,
         err: Optional[TextIO] = None) -> int:
    """程序总入口。返回退出码。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    _configure_streams()
    out = out or sys.stdout
    err = err or sys.stderr

    try:
        intent = parse_argv(argv)
    except UsageError as exc:
        err.write("用法错：%s\n\n" % exc.message)
        err.write(HELP_TEXT)
        return EXIT_USAGE

    if intent.kind == KIND_MCP:
        return mcp.main(port=intent.flags.get("port"))

    if intent.kind == KIND_DAEMON:
        return daemon.main(intent.flags, out=out, err=err)

    if intent.kind == KIND_CLI:
        return cli.main(intent, out=out, err=err)

    err.write("内部错误：未知意图 %s（%s）\n" % (intent.kind, describe(intent)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
