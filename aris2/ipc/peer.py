"""从 TCP 连接反查对端进程 PID（Windows，零第三方依赖）。

## 为什么需要

握手帧里的 ``pid`` 是**客户端自报的**，谁都能填。以前后端只有「查 / 触发 / 停止」，
日志里 pid 填错顶多误导排查；现在有了写命令（改链 / 删链），审计日志里一个能随便编的
pid 就不够用了。这里用 ``GetExtendedTcpTable`` 按「本地端口 + 远端端口」反查真正的
对端进程，把两个 pid 都记进日志。

## 只用于审计，不用于鉴权

拿不到就返回 ``None``（不是 Windows、权限不够、表结构变了、多条连接撞了同一对端口）。
真要收紧成「只允许指定用户」得换命名管道 + ACL（doc/18 3.2），协议层不动 ——
loopback 的代价是「本机任何用户都能连」，这一点没有变。
"""

from __future__ import annotations

import ctypes
import socket
import sys
from ctypes import wintypes
from typing import List, Optional

#: ``GetExtendedTcpTable`` 的 ``TableClass``：带 owning PID 的连接表
TCP_TABLE_OWNER_PID_CONNECTIONS = 4
AF_INET = 2


class _MibTcpRowOwnerPid(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


def _port_candidates(dword: int) -> List[int]:
    """``dwLocalPort`` / ``dwRemotePort`` 的两种读法。

    文档说端口按网络字节序放在低 16 位，但不同实现里也有人直接读低 16 位。
    两种都当候选，匹配上哪种算哪种 —— 匹配不上就返回 ``None``，不猜。
    """
    low = dword & 0xFFFF
    swapped = ((low & 0xFF) << 8) | ((low >> 8) & 0xFF)
    return [swapped] if swapped == low else [swapped, low]


def _read_table() -> Optional[tuple]:
    """读连接表，返回 ``(行数组, 行数, 缓冲区)``。缓冲区必须留着（行指向它）。"""
    if sys.platform != "win32":
        return None
    try:
        iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
        fn = iphlpapi.GetExtendedTcpTable
        fn.restype = ctypes.c_ulong
        # (pTcpTable, pdwSize, bOrder, ulAf, TableClass, Reserved)
        fn.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_uint,
            ctypes.c_ulong,
        ]
        size = ctypes.c_ulong(0)
        fn(None, ctypes.byref(size), 0, AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if not size.value:
            return None
        buf = ctypes.create_string_buffer(size.value)
        rc = fn(buf, ctypes.byref(size), 0, AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if rc != 0:
            return None
        count = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
        if not count:
            return None
        # 表结构 = dwNumEntries（DWORD）+ count 行
        rows = (_MibTcpRowOwnerPid * count).from_buffer(buf, ctypes.sizeof(wintypes.DWORD))
        return rows, count, buf
    except Exception:  # noqa: BLE001 —— 拿不到就当没有（只用于审计，绝不能影响连接）
        return None


def peer_pid(sock: object) -> Optional[int]:
    """这条连接的对端进程 PID。拿不到返回 ``None``（**不抛**）。"""
    try:
        raw = getattr(sock, "sock", sock)
        local = raw.getsockname()
        remote = raw.getpeername()
        if len(local) < 2 or len(remote) < 2:
            return None
        lport, rport = int(local[1]), int(remote[1])

        table = _read_table()
        if table is None:
            return None
        rows, count, _buf = table

        hits = set()
        for i in range(count):
            row = rows[i]
            if lport in _port_candidates(row.dwLocalPort) and \
                    rport in _port_candidates(row.dwRemotePort):
                pid = int(row.dwOwningPid)
                if pid:
                    hits.add(pid)
        if len(hits) == 1:
            return hits.pop()
        return None  # 0 条或撞了多条：宁可不给，也不猜
    except Exception:  # noqa: BLE001 —— 只用于审计，任何意外都不能影响连接
        return None


__all__ = ["peer_pid"]
