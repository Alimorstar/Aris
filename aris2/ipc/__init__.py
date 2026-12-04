"""本地接口：协议、服务端、客户端。

依赖方向：``models`` / ``errors`` / ``config`` → ``ipc`` → ``entry``。
``ipc`` 认识 ``core.runtime``（服务端要转发命令给它），但 ``core`` 不认识 ``ipc``。
"""

from .proto import Channel, check_handshake, make_handshake, negotiate_proto

__all__ = ["Channel", "check_handshake", "make_handshake", "negotiate_proto"]
