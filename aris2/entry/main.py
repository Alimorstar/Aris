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


def main(argv: Optional[List[str]] = None,
         out: Optional[TextIO] = None,
         err: Optional[TextIO] = None) -> int:
    """程序总入口。返回退出码。"""
    argv = list(sys.argv[1:] if argv is None else argv)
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
