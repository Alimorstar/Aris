"""后端常驻进程：单实例锁 + runtime + 本地接口 + 托盘。

## 单实例

用命名互斥量 ``Global\\Aris2.SingleInstance.<安装目录哈希>``：

- 放在 ``Global\\`` 下 → **跨用户会话只有一个实例**（1.0 已验证的行为）。
- 拼上安装目录哈希 → 两个安装目录不会互相抢锁。
- **只有 daemon 抢这把锁**。CLI 和 MCP 不抢 —— 否则 AI 客户端连上来会把托盘实例顶掉。

## 退出顺序

停调度 → 请求所有运行中的链停止 → 关本地接口（删端口文件）→ 停托盘 → 放锁。
"""

from __future__ import annotations

import ctypes
import hashlib
import sys
import time
from ctypes import wintypes
from typing import Any, Dict, Optional, TextIO, Tuple

from .. import config as cfgmod
from ..core.runtime import Runtime
from ..ipc.server import IpcServer
from ..version import MUTEX_BASE
from . import elevate as elevatemod
from . import tray as traymod

_ERROR_ALREADY_EXISTS = 183


class SingleInstance:
    """命名互斥量。``acquire()`` 返回 False 表示已经有实例在跑。"""

    def __init__(self, name: Optional[str] = None):
        self._name = name or _mutex_name()
        self._handle = None

    @property
    def name(self) -> str:
        return self._name

    def acquire(self) -> bool:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            # 创建失败时不当成「已有实例」，否则会永远起不来
            raise OSError(ctypes.get_last_error(), "创建互斥量失败：%s" % self._name)
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle(self._handle)
        self._handle = None


def _mutex_name() -> str:
    digest = hashlib.sha1(str(cfgmod.app_dir()).lower().encode("utf-8")).hexdigest()[:8]
    return "Global\\%s.%s" % (MUTEX_BASE, digest)


def _hide_console() -> None:
    """把后端自己的控制台窗口藏起来。

    **只对打包后的 exe 生效** —— 开发时从终端跑，窗口要留着看输出。

    为什么需要：同一个 exe 既要当后台常驻（99% 时间在托盘，不该弹黑窗口），
    又要当 CLI（需要控制台输出）。PyInstaller 的 ``console=`` 只能二选一，
    所以统一 ``console=True``，由 daemon 启动时自己把窗口藏掉。
    """
    if not getattr(sys, "frozen", False):
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        hwnd = kernel32.GetConsoleWindow()
        if hwnd:
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:  # noqa: BLE001 —— 藏不掉不影响运行
        pass


def _load_config_for_elevation() -> Any:
    """只为了读 `general.elevate` 而加载配置。

    配置坏了不要在这里拦 —— 提权与否按默认走，真正的配置错误留给
    :class:`Runtime` 去报（那里的报错才有上下文）。
    """
    try:
        return cfgmod.Config.load()
    except (cfgmod.ConfigError, OSError):
        return cfgmod.Config()


def _maybe_elevate(flags: Dict[str, Any], out: TextIO, err: TextIO) -> Tuple[bool, str]:
    """启动时检查管理员权限，没有就用 UAC 重新拉起自己。

    返回 `(是否已拉起子进程、父进程该退出, 说明)`。
    说明非空表示「这次没提权」或「提权失败」，调用方把它记进日志。
    """
    need, reason = elevatemod.should_elevate(flags, _load_config_for_elevation())
    if not need:
        return False, reason

    code = elevatemod.relaunch_as_admin(elevatemod.relaunch_argv(flags))
    if elevatemod.launched(code):
        out.write("已用管理员权限重新启动（UAC 已确认），当前进程退出。\n")
        out.flush()
        return True, ""

    note = "提权失败：%s（返回 %d）" % (elevatemod.describe(code), code)
    err.write(note + "，继续以普通权限运行。\n")
    err.flush()
    return False, note


def main(flags: Optional[Dict[str, Any]] = None,
         out: Optional[TextIO] = None, err: Optional[TextIO] = None,
         lock: Optional[SingleInstance] = None) -> int:
    """起后端。返回退出码。

    ``lock`` 可以传一个自定义名字的 :class:`SingleInstance`（自测用），
    不传就用「安装目录哈希」那把真锁。
    """
    flags = flags or {}
    out = out or sys.stdout
    err = err or sys.stderr

    # 提权要在抢锁**之前** —— 父进程不能持着互斥量去拉起子进程，
    # 否则子进程一看锁被占，会以为「已经有实例在跑」然后自己退出。
    relaunched, elevation_note = _maybe_elevate(flags, out, err)
    if relaunched:
        return 0

    if not flags.get("keep_console"):
        _hide_console()

    if lock is None:
        lock = SingleInstance()
    try:
        got = lock.acquire()
    except OSError as exc:
        err.write("起不来：%s\n" % exc)
        return 1
    if not got:
        out.write("Aris 后端已经在运行（互斥量 %s）。\n" % lock.name)
        out.write("用 `Aris.exe status` 看状态，或 `Aris.exe shutdown` 让它退出。\n")
        return 0

    runtime: Optional[Runtime] = None
    server: Optional[IpcServer] = None
    tray = None
    try:
        runtime = Runtime()
        runtime.start()

        if not elevatemod.is_admin():
            runtime.logbus.warn(
                "当前不是管理员权限%s；需要管理员的节点（提权启动程序 / 操作提权进程）会失败。"
                "要提权就去掉 --no-elevate（或把 general.elevate 改回 auto）后重启后端。"
                % (("（%s）" % elevation_note) if elevation_note else "")
            )

        server = IpcServer(runtime)
        port = server.start()
        out.write("Aris 后端已启动，本地接口 127.0.0.1:%d\n" % port)
        out.flush()

        if not flags.get("no_tray"):
            tray = traymod.Tray(
                runtime,
                on_quit=runtime.request_shutdown,
                on_open_frontend=_no_frontend,
            )
            if not tray.start():
                runtime.logbus.warn("托盘没起来，后端以无界面方式继续运行")

        # 等关闭请求（shutdown 命令 / 托盘退出 / Ctrl+C）
        try:
            while not runtime.wait_shutdown(timeout=1.0):
                pass
        except KeyboardInterrupt:
            out.write("\n收到 Ctrl+C，正在退出…\n")

        return 0
    except Exception as exc:  # noqa: BLE001 —— 起不来要说清楚，不能静默退出
        err.write("后端启动失败：%s: %s\n" % (type(exc).__name__, exc))
        return 1
    finally:
        if tray is not None:
            tray.stop()
        if server is not None:
            server.stop()
        if runtime is not None:
            runtime.stop()
        lock.release()


def _no_frontend(runtime: Runtime) -> None:
    """托盘菜单「打开前端」—— 前端还没做，给个明确提示而不是静默无反应。"""
    runtime.logbus.warn("前端尚未实现（后端 + CLI + MCP 已就绪，Tauri 2 前端以后接）")
    runtime.emit_event("notice", {
        "ts": time.time(),
        "level": "warn",
        "msg": "前端尚未实现：Tauri 2 前端以后接，协议已定不返工。",
    })
