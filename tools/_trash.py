"""把指定路径送进 Windows 回收站（SHFileOperationW）。

用法：
    runtime\\python.exe tools\\_trash.py <路径> [<路径> ...]

说明：
  - 只用系统自带的 shell32，不依赖第三方包；
  - 走回收站而不是永久删除；
  - 找不到路径时返回非零退出码。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

FO_DELETE = 0x0003
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_NOERRORUI = 0x0400
FOF_SILENT = 0x0004


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_trash(path: str) -> int:
    buf = ctypes.create_unicode_buffer(path + "\0\0")
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = ctypes.cast(buf, wintypes.LPCWSTR)
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    shell32 = ctypes.windll.shell32
    shell32.SHFileOperationW.restype = ctypes.c_int
    return shell32.SHFileOperationW(ctypes.byref(op))


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python tools\\_trash.py <路径> [<路径> ...]")
        return 2
    bad = 0
    for path in sys.argv[1:]:
        code = send_to_trash(path)
        if code == 0:
            print("已送回收站：%s" % path)
        else:
            bad += 1
            print("失败（错误码 %d）：%s" % (code, path))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
