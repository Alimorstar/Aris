#!/usr/bin/env python
"""Aris UI · 本地开发桥（HTTP + SSE → 后端 TCP）

**只用于开发调试，不参与打包。** 正式形态里前端是 Tauri，网络请求全在 Rust 侧
（doc/23 §2）；但 Tauri 壳还没搭起来之前，用这个桥就能让浏览器里的前端直接连上
**真后端**调试，省得每次都靠模拟数据猜。

它做的事很少：

* ``GET  /info``    连后端（端口发现 + 握手，doc/19 §2/§3），回后端信息与只读开关
* ``POST /rpc``     ``{"cmd": ..., "args": {...}}`` → 后端命令 → ``{"ok":true,"data":...}``
* ``GET  /events``  SSE：把后端推的事件帧原样转给浏览器
* ``GET  /``        顺带把 ``ui/`` 下的静态文件发出去（这样同源，不用处理 CORS）

硬规矩（和前端一样）：

* **只绑 127.0.0.1**，绝不绑 0.0.0.0 —— 这套接口能触发任务链运行、改任务链。
* **不发 shutdown**、不替前端去拉后端、不抢单实例锁：它只是个瘦客户端。
* 帧格式、握手、端口发现全部复用 ``aris2.ipc.proto``，**不在这里重写一套协议**。

用法::

    python ui/minimax/tools/dev_bridge.py         # 默认 http://127.0.0.1:47900
    python ui/minimax/tools/dev_bridge.py --port 47901
    python ui/minimax/tools/dev_bridge.py --backend-port 47803

然后打开 http://127.0.0.1:47900/dawn/ 或 /night/ 即可（transport 会自动认成 http）。
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

#: 本桥在 ui/minimax/tools/ 下：上三级才是仓库根
REPO_ROOT = Path(__file__).resolve().parents[3]
#: 它要发出去的静态文件根（ui/minimax/）
UI_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aris2.errors import IpcError  # noqa: E402
from aris2.ipc import proto  # noqa: E402
from aris2.version import (  # noqa: E402
    APP_NAME,
    APP_VERSION,
    IPC_HOST,
    IPC_PORT_FIRST,
    IPC_PORT_LAST,
    PROTO_VERSION,
)

DEFAULT_PORT = 47900
CALL_TIMEOUT = 30.0

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".md": "text/markdown; charset=utf-8",
}


class BackendError(Exception):
    """后端连不上 / 命令失败。``code`` 直接给前端判断用。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Bridge:
    """一条到后端的连接 + 一个读帧线程。

    **读帧只有一个线程**：命令请求也由它发、响应也由它收，事件顺手广播出去。
    这样就不会出现「一个线程在 recv 事件、另一个线程在等响应」的乱序问题
    （``IpcClient`` 的 ``iter_events`` 也明确说了不能和 ``call`` 抢同一个通道）。
    """

    def __init__(self, backend_port: Optional[int] = None):
        self._want_port = backend_port
        self._lock = threading.RLock()   # connect 里会顺手发 subscribe，别自锁
        self._chan: Optional[proto.Channel] = None
        self._info: Dict[str, Any] = {}
        self._port: Optional[int] = None
        self._next_id = 0
        self._requests: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._waiting: Dict[int, Dict[str, Any]] = {}
        self._subscribers: List["queue.Queue[Dict[str, Any]]"] = []
        self._reader: Optional[threading.Thread] = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------ 连接

    def _candidate_ports(self) -> List[int]:
        if self._want_port:
            return [self._want_port]
        out = proto.read_port_files()
        for p in range(IPC_PORT_FIRST, IPC_PORT_LAST + 1):
            if p not in out:
                out.append(p)
        return out

    def connect(self, timeout: float = 3.0) -> Dict[str, Any]:
        with self._lock:
            if self._chan is not None and not self._chan.closed:
                return self.info()
            deadline = time.time() + timeout
            last: Optional[Exception] = None
            for port in self._candidate_ports():
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(min(remaining, 0.5))
                try:
                    sock.connect((IPC_HOST, port))
                except OSError as exc:
                    last = exc
                    sock.close()
                    continue
                chan = proto.Channel(sock)
                try:
                    chan.settimeout(max(0.2, deadline - time.time()))
                    chan.send(proto.make_handshake("client", os.getpid()))
                    hello = chan.recv()
                    if hello is None:
                        raise IpcError("后端在握手后立刻断开了")
                    info = proto.check_handshake(hello, expect_role="backend")
                except (IpcError, OSError) as exc:
                    last = exc
                    chan.close()
                    continue
                chan.settimeout(0.25)
                self._chan = chan
                self._info = dict(info)
                self._port = port
                self._stop.clear()
                self._reader = threading.Thread(target=self._read_loop, name="aris-bridge", daemon=True)
                self._reader.start()
                # 订阅事件（之后后端才会往这条连接推事件帧）
                try:
                    self.call("subscribe")
                except BackendError:
                    pass
                return self.info()
            raise BackendError(
                "backend_unreachable",
                "连不上 Aris 后端（试过端口 %d~%d，最后一个错误：%s）。后端没在跑？"
                % (IPC_PORT_FIRST, IPC_PORT_LAST, last),
            )

    def info(self) -> Dict[str, Any]:
        out = dict(self._info)
        out["port"] = self._port
        out["bridge"] = True
        out["allow_write"] = _read_allow_write()
        return out

    # ------------------------------------------------------------------ 命令

    def call(self, cmd: str, args: Optional[Dict[str, Any]] = None, timeout: float = CALL_TIMEOUT) -> Any:
        if cmd == "shutdown":
            # 前端不该发，桥也不替它发（doc/23 §2）
            raise BackendError("bad_args", "dev_bridge 不转发 shutdown")
        if self._chan is None or self._chan.closed:
            self.connect()
        slot: Dict[str, Any] = {"event": threading.Event(), "ok": False, "data": None, "error": None}
        self._requests.put({"cmd": cmd, "args": args or {}, "slot": slot})
        if not slot["event"].wait(timeout):
            raise BackendError("timeout", "后端在 %s 秒内没回命令 %s" % (timeout, cmd))
        if slot["ok"]:
            return slot["data"]
        err = slot["error"] or {}
        raise BackendError(str(err.get("code", "internal")), str(err.get("message", "后端没给错误信息")))

    def _read_loop(self) -> None:
        chan = self._chan
        if chan is None:
            return
        while not self._stop.is_set():
            # 1) 有请求就先发出去（响应在下面读帧时对上 id）
            while True:
                try:
                    req = self._requests.get_nowait()
                except queue.Empty:
                    break
                self._next_id += 1
                msg_id = self._next_id
                self._waiting[msg_id] = req["slot"]
                try:
                    chan.send(proto.request(msg_id, req["cmd"], req["args"]))
                except IpcError as exc:
                    self._waiting.pop(msg_id, None)
                    slot = req["slot"]
                    slot["error"] = {"code": "internal", "message": str(exc)}
                    slot["event"].set()

            # 2) 读一帧；0.25 秒没数据就回去看看有没有新请求
            try:
                msg = chan.recv()
            except IpcError as exc:
                cause = exc.__cause__
                if isinstance(cause, (socket.timeout, TimeoutError)):
                    continue
                self._fail_all(str(exc))
                return
            except OSError as exc:
                self._fail_all(str(exc))
                return

            if msg is None:
                self._fail_all("后端断开了连接")
                return
            if proto.is_event(msg):
                self._broadcast(msg)
                continue
            if proto.is_response(msg):
                slot = self._waiting.pop(msg.get("id"), None)
                if slot is None:
                    continue
                if msg.get("ok"):
                    slot["ok"] = True
                    slot["data"] = msg.get("data")
                else:
                    slot["error"] = msg.get("error") or {"code": "internal", "message": "后端没给错误信息"}
                slot["event"].set()

    def _fail_all(self, message: str) -> None:
        self._stop.set()
        try:
            if self._chan is not None:
                self._chan.close()
        except Exception:  # noqa: BLE001 —— 关闭失败不影响把错误交还给调用方
            pass
        for slot in list(self._waiting.values()):
            slot["error"] = {"code": "backend_unreachable", "message": message}
            slot["event"].set()
        self._waiting.clear()

    # ------------------------------------------------------------------ 事件

    def subscribe(self) -> "queue.Queue[Dict[str, Any]]":
        q: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=2000)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: "queue.Queue[Dict[str, Any]]") -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)

    def _broadcast(self, frame: Dict[str, Any]) -> None:
        payload = {"event": frame.get("event"), "data": frame.get("data")}
        for q in list(self._subscribers):
            try:
                q.put_nowait(payload)
            except queue.Full:
                # 订阅者太慢：丢掉最旧的一条，绝不因为它把读帧线程卡住
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except queue.Empty:
                    pass


def _read_allow_write() -> bool:
    """读 ``data/config.json`` 的 ``ipc.allow_write``，只用于给界面一个初始提示。

    真判断仍以写命令返回的 ``write_disabled`` 为准（doc/19 §5.1）；这里读不到就当可写。
    """
    try:
        from aris2 import config as cfgmod

        path = cfgmod.config_path()
        data = json.loads(path.read_text(encoding="utf-8"))
        value = (data.get("ipc") or {}).get("allow_write")
        return value is True
    except Exception:  # noqa: BLE001 —— 读不到 / 格式不对都不该让桥挂掉
        return True


def make_handler(bridge: Bridge, ui_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ArisDevBridge/" + APP_VERSION

        # 默认会把每条请求打到 stderr；开发时有用，太吵就注释掉
        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("[bridge] %s - %s\n" % (self.address_string(), fmt % args))

        # ---------------------------------------------------------- 工具

        def _send_json(self, obj: Any, status: int = 200) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            try:
                body = path.read_bytes()
            except OSError:
                self._send_json({"ok": False, "error": {"code": "not_found", "message": "没有这个文件"}}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        # ---------------------------------------------------------- GET

        def do_GET(self) -> None:  # noqa: N802 —— BaseHTTPRequestHandler 的约定
            parsed = urlparse(self.path)
            route = unquote(parsed.path)

            if route == "/info":
                try:
                    self._send_json(bridge.connect())
                except BackendError as exc:
                    self._send_json({"ok": False, "error": {"code": exc.code, "message": exc.message}}, 503)
                return

            if route == "/events":
                self._serve_events()
                return

            # 静态文件：只发 ui/ 下面的东西，挡掉目录穿越
            rel = route.lstrip("/") or "index.html"
            target = (ui_dir / rel).resolve()
            if not str(target).startswith(str(ui_dir.resolve())):
                self._send_json({"ok": False, "error": {"code": "forbidden", "message": "越界了"}}, 403)
                return
            if target.is_dir():
                target = target / "index.html"
            if not target.is_file():
                self._send_json({"ok": False, "error": {"code": "not_found", "message": "没有这个文件"}}, 404)
                return
            self._send_file(target)

        def _serve_events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            q = bridge.subscribe()
            try:
                while True:
                    try:
                        payload = q.get(timeout=15.0)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    data = json.dumps(payload, ensure_ascii=False)
                    self.wfile.write(("data: " + data + "\n\n").encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                bridge.unsubscribe(q)

        # ---------------------------------------------------------- POST

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/rpc":
                self._send_json({"ok": False, "error": {"code": "not_found", "message": "只有 /rpc"}}, 404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError) as exc:
                self._send_json({"ok": False, "error": {"code": "bad_args", "message": "请求体不是 JSON：%s" % exc}}, 400)
                return

            cmd = body.get("cmd")
            if not isinstance(cmd, str) or not cmd:
                self._send_json({"ok": False, "error": {"code": "bad_args", "message": "缺 cmd"}}, 400)
                return
            args = body.get("args")
            if args is not None and not isinstance(args, dict):
                self._send_json({"ok": False, "error": {"code": "bad_args", "message": "args 必须是对象"}}, 400)
                return

            try:
                data = bridge.call(cmd, args or {})
                self._send_json({"ok": True, "data": data})
            except BackendError as exc:
                self._send_json({"ok": False, "error": {"code": exc.code, "message": exc.message}})

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Aris UI 本地开发桥（HTTP + SSE → 后端 TCP）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="桥自己监听的端口（默认 %d）" % DEFAULT_PORT)
    parser.add_argument("--backend-port", type=int, default=None, help="指定后端端口（默认自动发现）")
    parser.add_argument("--ui-dir", default=str(UI_ROOT), help="静态文件根目录（默认本目录 ui/minimax）")
    args = parser.parse_args()

    ui_dir = Path(args.ui_dir).resolve()
    if not (ui_dir / "index.html").is_file():
        print("找不到 %s/index.html，--ui-dir 给错了？" % ui_dir, file=sys.stderr)
        return 2

    bridge = Bridge(backend_port=args.backend_port)
    server = ThreadingHTTPServer((IPC_HOST, args.port), make_handler(bridge, ui_dir))
    print("dev_bridge 已启动： http://%s:%d/" % (IPC_HOST, args.port))
    print("  晨曦  http://%s:%d/dawn/" % (IPC_HOST, args.port))
    print("  夜航  http://%s:%d/night/" % (IPC_HOST, args.port))
    print("后端没在跑也没关系：页面会明确提示「后端未运行」，不会自己去拉后端。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，退出（不会关后端）。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
