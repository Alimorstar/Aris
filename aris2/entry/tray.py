"""系统托盘（ctypes，零第三方依赖）。

菜单：
  - **状态**：用气泡显示当前运行情况
  - **打开前端**：前端尚未实现，给明确提示（不是静默无反应）
  - **退出**：请求后端关闭

## 失败就降级

托盘起不来（没有交互式会话、被安全软件拦、结构体对不上……）**只记一条 warn**，
后端继续以无界面方式运行。**不要因为托盘起不来就不让后端跑。**
``Aris.exe --no-tray`` 可以主动关掉。

## 为什么不用 pystray / PySide6

- PySide6 是 LGPLv3，放 GitHub 要一直带着「允许用户替换 Qt 库」的义务；
- pystray 要拉 Pillow，多一个依赖；
- 托盘只需要一个图标 + 一个菜单，ctypes 直接调 shell32 / user32 就够。
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Any, Callable, Optional

# --------------------------------------------------------------------------- 常量

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
#: 托盘回调消息
WM_TRAY_CALLBACK = WM_APP + 2
#: ``TaskbarCreated`` 是**注册消息**，必须用 ``RegisterWindowMessageW`` 取（值在
#: 0xC000~0xFFFF）。写死 ``WM_APP + 1``（0x8001）永远收不到 —— explorer.exe 崩溃 / 重启后
#: 托盘图标会消失且**静默失效**，只能重启后端。真实值在建窗口时取，存在实例上。
TASKBAR_CREATED_MSG = "TaskbarCreated"

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIM_MODIFY = 0x00000001
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

IDI_APPLICATION = 32512
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800

MENU_STATUS = 1001
MENU_FRONTEND = 1002
MENU_QUIT = 1003

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

#: 原型只声明一次。**必须显式声明** —— ctypes 默认按 32 位 int 处理参数，
#: 64 位下 LPARAM / WPARAM 会直接 OverflowError，回调里抛异常等于线程崩。
_PROTOTYPES_SET = False


def _setup_prototypes() -> None:
    """给用到的 Win32 函数声明原型与返回类型。"""
    global _PROTOTYPES_SET
    if _PROTOTYPES_SET:
        return
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetMessageW.restype = ctypes.c_int
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
    ]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.LoadIconW.restype = wintypes.HICON
    # 第二个参数是 MAKEINTRESOURCE（整数资源 id），不是字符串 —— 用 c_void_p 传整数
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.AppendMenuW.argtypes = [
        # UINT_PTR 不是一个指针大小的无符号整数；ctypes.wintypes 里**没有**这个成员
        # （写 wintypes.UINT_PTR 会让 _setup_prototypes 每次都抛 AttributeError，
        #  托盘因此永远起不来、只降级）。用 c_size_t 才是 64 位下正确的宽度。
        wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR,
    ]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
    ]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    # 注册消息（TaskbarCreated）：返回 UINT，值在 0xC000~0xFFFF
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]

    # 模块句柄在 64 位下是 64 位指针 —— 不声明 restype 的话默认 c_long，会被截断
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]

    _PROTOTYPES_SET = True


def register_taskbar_created() -> int:
    """取 ``TaskbarCreated`` 的真实消息值（0 表示取不到）。

    单独抽成函数：自测要验它，又不想真建窗口 / 真加托盘图标（有副作用）。
    """
    _setup_prototypes()
    try:
        return int(ctypes.windll.user32.RegisterWindowMessageW(TASKBAR_CREATED_MSG) or 0)
    except Exception:  # noqa: BLE001 —— 取不到就当没有这个通知
        return 0


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


class Tray:
    """托盘图标。``start()`` 返回 False 表示没起来（已降级）。"""

    def __init__(
        self,
        runtime: Any,
        on_quit: Optional[Callable[[], None]] = None,
        on_open_frontend: Optional[Callable[[Any], None]] = None,
    ):
        self._rt = runtime
        self._on_quit = on_quit
        self._on_frontend = on_open_frontend
        self._hwnd = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._ok = False
        self._class_name = "ArisTrayWindow"
        self._wndproc = None  # 必须留引用，否则会被 GC 掉导致回调崩溃
        self._nid = None
        #: ``RegisterWindowMessageW("TaskbarCreated")`` 的真实值，建窗口时取
        self._wm_taskbar_created = 0

    # ------------------------------------------------------------------ 生命周期

    def start(self) -> bool:
        """起托盘线程。返回是否成功。失败只记 warn，不抛。"""
        self._thread = threading.Thread(target=self._run, name="aris-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)
        return self._ok

    def stop(self) -> None:
        hwnd = self._hwnd
        if hwnd:
            try:
                user32 = ctypes.windll.user32
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:  # noqa: BLE001
                pass
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive():
            th.join(timeout=3.0)

    # ------------------------------------------------------------------ 线程主体

    def _run(self) -> None:
        try:
            self._create_window()
            self._add_icon()
            self._ok = True
        except Exception as exc:  # noqa: BLE001 —— 托盘起不来不该影响后端
            self._rt.logbus.warn("托盘初始化失败：%s: %s" % (type(exc).__name__, exc))
            self._ok = False
            self._ready.set()
            return
        self._ready.set()

        msg = wintypes.MSG()
        user32 = ctypes.windll.user32
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # noqa: BLE001
            self._rt.logbus.warn("托盘消息循环出错：%s: %s" % (type(exc).__name__, exc))
        finally:
            self._remove_icon()

    def _create_window(self) -> None:
        _setup_prototypes()
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        # TaskbarCreated 必须用注册消息的真实值（0xC000~0xFFFF），不能写死 0x8001
        self._wm_taskbar_created = register_taskbar_created()

        def _wndproc(hwnd, msg, wparam, lparam):
            return self._handle(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(_wndproc)

        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = self._class_name
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            # 已经注册过（同一个进程里第二次起托盘）不算错
            pass

        hwnd = user32.CreateWindowExW(
            0, self._class_name, "Aris", 0,
            0, 0, 0, 0,
            None, None, wc.hInstance, None,
        )
        if not hwnd:
            raise OSError("CreateWindowExW 失败（没有交互式会话？）")
        self._hwnd = hwnd

    def _icon_data(self) -> "_NOTIFYICONDATAW":
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY_CALLBACK
        nid.hIcon = ctypes.windll.user32.LoadIconW(None, IDI_APPLICATION)
        nid.szTip = "Aris 任务链调度器"
        return nid

    def _add_icon(self) -> None:
        self._nid = self._icon_data()
        if not ctypes.windll.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)):
            raise OSError("Shell_NotifyIconW(NIM_ADD) 失败")

    def _remove_icon(self) -> None:
        if self._nid is None:
            return
        try:
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
        except Exception:  # noqa: BLE001
            pass
        self._nid = None

    # ------------------------------------------------------------------ 消息处理

    def _handle(self, hwnd, msg, wparam, lparam):
        """窗口过程。**任何异常都不能逃出去** —— 逃出去等于线程崩。"""
        user32 = ctypes.windll.user32
        try:
            if msg == WM_COMMAND:
                self._on_command(int(wparam) & 0xFFFF)
                return 0
            if msg == WM_TRAY_CALLBACK:
                # 托盘图标发来的是**回调消息**（uCallbackMessage = WM_TRAY_CALLBACK），
                # 鼠标事件在 lParam 的低字里 —— 直接比 msg 永远比不上（0x8002 ≠ 0x0205），
                # 菜单就永远打不开。
                if int(lparam) & 0xFFFF in (WM_RBUTTONUP, WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._show_menu()
                return 0
            if msg in (WM_RBUTTONUP, WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                # 兜底：万一有人把窗口本身当点击目标（历史行为，保留）
                self._show_menu()
                return 0
            if msg == self._wm_taskbar_created and self._wm_taskbar_created:
                # 资源管理器重启后图标要重新加
                try:
                    self._add_icon()
                except Exception:  # noqa: BLE001
                    pass
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception as exc:  # noqa: BLE001
            self._rt.logbus.warn("托盘消息处理出错：%s: %s" % (type(exc).__name__, exc))
            return 0

    def _show_menu(self) -> None:
        _setup_prototypes()
        user32 = ctypes.windll.user32
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            user32.AppendMenuW(menu, MF_STRING, MENU_STATUS, "状态")
            user32.AppendMenuW(menu, MF_STRING, MENU_FRONTEND, "打开前端")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, MENU_QUIT, "退出")

            # 让菜单能正确消失：先把自己设成前台
            user32.SetForegroundWindow(self._hwnd)
            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            cmd = user32.TrackPopupMenu(
                menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, point.x, point.y, 0, self._hwnd, None
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
            if cmd:
                self._on_command(int(cmd))
        finally:
            user32.DestroyMenu(menu)

    def _on_command(self, cmd: int) -> None:
        if cmd == MENU_STATUS:
            self._balloon("Aris 状态", self._status_text())
        elif cmd == MENU_FRONTEND:
            if self._on_frontend is not None:
                self._on_frontend(self._rt)
            self._balloon("Aris", "前端尚未实现（Tauri 2，协议已定，以后接）")
        elif cmd == MENU_QUIT:
            if self._on_quit is not None:
                self._on_quit()
            self._balloon("Aris", "正在退出…")

    # ------------------------------------------------------------------ 气泡

    def _status_text(self) -> str:
        try:
            status = self._rt.handle("get_status")
        except Exception as exc:  # noqa: BLE001
            return "取状态失败：%s" % exc
        running = status.get("running", [])
        if not running:
            return "空闲（%d 条链，其中临时 %d 条）" % (
                status.get("chain_count", 0), status.get("temp_chain_count", 0),
            )
        names = "、".join(r.get("chain_name", "?") for r in running)
        return "正在跑 %d 条：%s" % (len(running), names)

    def _balloon(self, title: str, text: str) -> None:
        if self._nid is None:
            return
        try:
            nid = self._icon_data()
            nid.uFlags = NIF_INFO
            nid.szInfoTitle = title[:63]
            nid.szInfo = text[:255]
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception as exc:  # noqa: BLE001
            self._rt.logbus.debug("托盘气泡失败：%s" % exc)
