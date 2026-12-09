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
from typing import Optional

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


def _port(dword: int) -> int:
    return socket.ntohs(dword & 0xFFFF)


def _ipv4(addr: str) -> int:
    return int.from_bytes(socket.inet_aton(addr), "little")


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
    """这条连接的**对端**进程 PID。拿不到返回 ``None``（**不抛**）。

    连接表里一条 loopback 连接有**两行**：一行属于服务端（本进程），
    一行属于客户端。要找对端，必须匹配**方向相反**的那一行 ——
    也就是「它的本地端口 = 我的远端端口，它的远端端口 = 我的本地端口」。
    （第一版按自己的方向匹配，结果永远返回后端自己的 PID；因为自测两端同进程，
    断言还绿了 —— 外部审查跨进程复现。）
    """
    try:
        raw = getattr(sock, "sock", sock)
        local = raw.getsockname()
        remote = raw.getpeername()
        if len(local) < 2 or len(remote) < 2:
            return None
        my_local = (_ipv4(local[0]), int(local[1]))
        my_remote = (_ipv4(remote[0]), int(remote[1]))

        table = _read_table()
        if table is None:
            return None
        rows, count, _buf = table

        hits = set()
        for i in range(count):
            row = rows[i]
            # 对端那一行：它的 local = 我的 remote，它的 remote = 我的 local
            if (row.dwState == 5  # MIB_TCP_STATE_ESTAB
                    and (row.dwLocalAddr, _port(row.dwLocalPort)) == my_remote
                    and (row.dwRemoteAddr, _port(row.dwRemotePort)) == my_local):
                pid = int(row.dwOwningPid)
                if pid:
                    hits.add(pid)
        if len(hits) == 1:
            return hits.pop()
        return None  # 0 条或撞了多条：宁可不给，也不猜
    except Exception:  # noqa: BLE001 —— 只用于审计，任何意外都不能影响连接
        return None


#: ``OpenProcess`` 的最小权限：只要能查 token 就行
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class _TokenUser(ctypes.Structure):
    _fields_ = [("User", _SidAndAttributes)]


def peer_user(pid: Optional[int]) -> Optional[str]:
    """对端进程属于哪个 Windows 用户（``域\\用户名``）。拿不到返回 ``None``。

    握手帧里没有用户信息，后端以前记的是**自己**的 ``getpass.getuser()`` ——
    提权之后那永远是管理员，跨用户追责等于没有。这里按 PID 查进程 token。
    查不到（进程已退出、权限不够、不是 Windows）就返回 ``None``，调用方自己决定记什么。
    """
    if not pid or sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        # **必须声明 argtypes**：不声明的话 ctypes 会把句柄当 32 位 int 传，
        # 64 位系统上直接被截断，函数返回失败（第一版就栽在这）。
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.LookupAccountSidW.restype = wintypes.BOOL
        advapi32.LookupAccountSidW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_void_p, wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ]

        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return None
        try:
            token = wintypes.HANDLE()
            if not advapi32.OpenProcessToken(handle, _TOKEN_QUERY, ctypes.byref(token)):
                return None
            try:
                size = wintypes.DWORD(0)
                advapi32.GetTokenInformation(token, _TOKEN_USER_CLASS, None, 0,
                                             ctypes.byref(size))
                if not size.value:
                    return None
                buf = ctypes.create_string_buffer(size.value)
                if not advapi32.GetTokenInformation(token, _TOKEN_USER_CLASS, buf, size,
                                                    ctypes.byref(size)):
                    return None
                token_user = _TokenUser.from_buffer(buf)
                name_len = wintypes.DWORD(0)
                domain_len = wintypes.DWORD(0)
                sid_type = wintypes.DWORD(0)
                advapi32.LookupAccountSidW(
                    None, token_user.User.Sid, None, ctypes.byref(name_len),
                    None, ctypes.byref(domain_len), ctypes.byref(sid_type),
                )
                if not name_len.value:
                    return None
                name = ctypes.create_unicode_buffer(name_len.value)
                domain = ctypes.create_unicode_buffer(max(1, domain_len.value))
                if not advapi32.LookupAccountSidW(
                    None, token_user.User.Sid, name, ctypes.byref(name_len),
                    domain, ctypes.byref(domain_len), ctypes.byref(sid_type),
                ):
                    return None
                return ("%s\\%s" % (domain.value, name.value)) if domain.value else name.value
            finally:
                kernel32.CloseHandle(token)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:  # noqa: BLE001 —— 只用于审计
        return None


__all__ = ["peer_pid", "peer_user"]
