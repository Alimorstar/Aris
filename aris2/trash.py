"""把文件送进 Windows 回收站（ctypes 调 `SHFileOperationW`）。

零第三方依赖 —— 1.0 试过 `send2trash`（装不上）、PowerShell `Add-Type` 和 COM（被安全策略拦），
最后只能自己调 shell32。这个模块就是那份代码搬进包内，供 `store.py` 删链文件用。

**删除一律走回收站**（`Z:/Agent/AGENTS.md`）。`rm` 和覆盖写入是永久删除，不能拿来代替。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

FO_DELETE = 0x0003
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_NOERRORUI = 0x0400
FOF_SILENT = 0x0004


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_trash(path: str) -> int:
    """把路径送进回收站。返回 0 表示成功，其余是 shell 错误码。

    注意：C: 盘回收站被 `NukeOnDelete=1` 禁用时，`SendToRecycleBin` 会**静默变永久删除**；
    D: / Z: 正常。调用方不能假设「失败就还在」，要自己判断返回值。
    """
    target = str(path)
    buf = ctypes.create_unicode_buffer(target + "\0\0")
    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.hFunc = FO_DELETE
    op.pFrom = ctypes.cast(buf, wintypes.LPCWSTR)
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    shell32 = ctypes.windll.shell32
    shell32.SHFileOperationW.restype = ctypes.c_int
    return int(shell32.SHFileOperationW(ctypes.byref(op)))


def trash_ok(path: str) -> bool:
    """送回收站并返回是否成功。"""
    return send_to_trash(path) == 0
