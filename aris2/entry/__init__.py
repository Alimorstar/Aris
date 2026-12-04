"""三个入口：daemon / CLI / MCP + 托盘。

依赖方向：``models`` / ``core`` / ``ipc`` → ``entry``。**entry 永远不能被 core 引用。**
"""

from .intent import Intent, UsageError, parse_argv

__all__ = ["Intent", "UsageError", "parse_argv"]
