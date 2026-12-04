"""Aris 2.0 —— 任务链调度器（重制版）。

分层与依赖方向（单向，禁止反向 import）：

    models  ←  core  ←  entry
    models  ←  ipc    ←  entry

- ``models``  只依赖标准库，不认识 core / entry。
- ``core``    执行内核、存储、日志、调度。可以被 entry 引用，不能引用 entry。
- ``ipc``     本地接口（帧、握手、服务端、客户端）。只认 ``models`` 与 ``errors``。
- ``entry``   三个入口（daemon / CLI / MCP）与托盘。

1.0 的代码在 ``Z:/Desktop/Aris``，与本仓库互不依赖。
"""

from .version import APP_ID, APP_NAME, APP_VERSION, PROTO_VERSION, SCHEMA_VERSION

__all__ = ["APP_ID", "APP_NAME", "APP_VERSION", "PROTO_VERSION", "SCHEMA_VERSION"]
