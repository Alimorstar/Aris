#!/usr/bin/env python
"""Aris 前端桥：浏览器 ↔ 本机后端（127.0.0.1:47800~47820 的帧协议）。

为什么需要它：
    浏览器的 fetch / EventSource 只能说 HTTP，说不了 Aris 的
    「4 字节大端长度 + UTF-8 JSON」帧。这一层把 HTTP 翻译成帧，
    同时把后端事件转成 SSE。**它自己不是客户端，也不抢单实例锁**。
    它绝不让前端有能力让后端退出 —— 前端不会、桥也不转发 shutdown。

用法：
    python ui/tools/bridge.py            # 起服务并打开浏览器
    python ui/tools/bridge.py --no-open  # 只起服务
    python ui/tools/bridge.py --port 47821 --backend-port 47800

退出：Ctrl+C。前端关掉不影响后端，后端关掉这里会转成「连接中断」。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import socket
import struct
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UI_ROOT = Path(__file__).resolve().parent.parent
HEADER = struct.Struct(">I")
HANDSHAKE = {"magic": "ARIS-IPC", "proto": 1, "role": "client", "app": "ArisUI", "version": "2.0.0"}

BLOCKED_COMMANDS = {"shutdown"}


# --------------------------------------------------------------------------- 后端连接

FORCED_PORT = 0


def port_candidates() -> list[int]:
    """端口文件优先（纯加速），再扫端口段。"""
    if FORCED_PORT:
        return [FORCED_PORT]
    out: list[int] = []
    paths = [UI_ROOT.parent / ".temp" / "ipc.port"]
    if os.environ.get("LOCALAPPDATA"):
        paths.append(Path(os.environ["LOCALAPPDATA"]) / "Aris" / "ipc.port")
    if os.environ.get("ProgramData"):
        paths.append(Path(os.environ["ProgramData"]) / "Aris" / "ipc.port")
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8").strip()
            port = int(text)
            if 1 <= port <= 65535 and port not in out:
                out.append(port)
        except (OSError, ValueError):
            continue
    for port in range(47800, 47821):
        if port not in out:
            out.append(port)
    return out


class Backend:
    """一条到后端的长连接：请求 / 响应对号入座，事件转发给 SSE 订阅者。"""

    def __init__(self) -> None:
        self.sock: socket.socket | None = None
        self.port: int | None = None
        self.info: dict = {}
        self._send_lock = threading.Lock()
        self._pending: dict[int, dict] = {}
        self._pending_lock = threading.Lock()
        self._seq = 0
        self._subs: set[queue.Queue] = set()
        self._subs_lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self._stop = threading.Event()

    # ---- 生命周期
    def start(self) -> None:
        threading.Thread(target=self._keeper, name="backend-keeper", daemon=True).start()

    def _keeper(self) -> None:
        while not self._stop.is_set():
            if self.sock is None:
                if not self._try_connect():
                    self._broadcast("backend", {"connected": False})
                    time.sleep(2.0)
                    continue
                self._broadcast("backend", {"connected": True, **self.info})
            time.sleep(1.5)

    def _try_connect(self) -> bool:
        for port in port_candidates():
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=0.35)
            except OSError:
                continue
            try:
                sock.settimeout(8.0)
                self._send_frame(sock, dict(HANDSHAKE, pid=os.getpid()))
                hello = self._read_frame(sock)
            except (OSError, ValueError):
                sock.close()
                continue
            if not isinstance(hello, dict) or hello.get("magic") != "ARIS-IPC" or hello.get("role") != "backend":
                sock.close()
                continue
            self.sock = sock
            self.port = port
            self.info = {"port": port, "pid": hello.get("pid"), "version": hello.get("version")}
            self._reader = threading.Thread(target=self._read_loop, args=(sock,), name="backend-reader", daemon=True)
            self._reader.start()
            try:
                self.call("subscribe", {"events": ["log", "status", "run", "chains_changed", "notice"]}, timeout=4.0)
            except Exception as exc:  # noqa: BLE001 —— 订阅失败也要能继续查询
                print(f"[bridge] 订阅事件失败：{exc}", file=sys.stderr)
            print(f"[bridge] 已连上后端 127.0.0.1:{port} pid={hello.get('pid')} version={hello.get('version')}")
            return True
        return False

    def _read_loop(self, sock: socket.socket) -> None:
        try:
            while True:
                frame = self._read_frame(sock)
                if not isinstance(frame, dict):
                    continue
                if "event" in frame:
                    if os.environ.get("ARIS_BRIDGE_DEBUG"):
                        print(f"[bridge:debug] event {frame['event']}", file=sys.stderr)
                    self._broadcast(frame["event"], frame.get("data") or {})
                    continue
                with self._pending_lock:
                    waiter = self._pending.pop(frame.get("id"), None)
                if waiter is not None:
                    waiter["value"] = frame
                    waiter["event"].set()
        except (OSError, ValueError):
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
            self.sock = None
            self.port = None
            self.info = {}
            self.info = {}
            with self._pending_lock:
                for waiter in self._pending.values():
                    waiter["event"].set()
                self._pending.clear()
            self._broadcast("backend", {"connected": False})
            print("[bridge] 后端连接断了，2 秒后重试", file=sys.stderr)

    # ---- 帧
    @staticmethod
    def _send_frame(sock: socket.socket, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        sock.sendall(HEADER.pack(len(body)) + body)

    @staticmethod
    def _read_exact(sock: socket.socket, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ValueError("连接关闭")
            buf += chunk
        return buf

    @classmethod
    def _read_frame(cls, sock: socket.socket):
        size = HEADER.unpack(cls._read_exact(sock, HEADER.size))[0]
        if size <= 0 or size > 8 * 1024 * 1024:
            raise ValueError(f"帧长度异常：{size}")
        return json.loads(cls._read_exact(sock, size).decode("utf-8"))

    # ---- 命令
    def call(self, cmd: str, args: dict | None = None, timeout: float = 12.0) -> dict:
        if cmd in BLOCKED_COMMANDS:
            return {"ok": False, "error": {"code": "bad_args", "message": "前端不许让后端退出"}}
        sock = self.sock
        if sock is None:
            return {"ok": False, "error": {"code": "backend_down", "message": "后端没在运行"}}
        with self._pending_lock:
            self._seq = (self._seq + 1) % 1_000_000
            rid = self._seq
            waiter = {"event": threading.Event(), "value": None}
            self._pending[rid] = waiter
        try:
            with self._send_lock:
                self._send_frame(sock, {"id": rid, "cmd": cmd, "args": args or {}})
        except OSError as exc:
            with self._pending_lock:
                self._pending.pop(rid, None)
            return {"ok": False, "error": {"code": "backend_down", "message": f"发送失败：{exc}"}}
        if not waiter["event"].wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            return {"ok": False, "error": {"code": "timeout", "message": "后端没在超时内回应"}}
        reply = waiter["value"]
        if not reply:
            return {"ok": False, "error": {"code": "backend_down", "message": "后端连接断了"}}
        return reply

    # ---- 事件订阅
    def subscribe(self, q: queue.Queue) -> None:
        with self._subs_lock:
            self._subs.add(q)

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._subs_lock:
            self._subs.discard(q)

    def _broadcast(self, event: str, data: dict) -> None:
        with self._subs_lock:
            targets = list(self._subs)
        for q in targets:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                pass

    @property
    def connected(self) -> bool:
        return self.sock is not None


BACKEND = Backend()


# --------------------------------------------------------------------------- HTTP

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "ArisBridge/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # 安静点，只留错误
        if args and str(args[1]).startswith(("4", "5")):
            print("[bridge] %s %s" % (self.address_string(), fmt % args), file=sys.stderr)

    # ---- 公共
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", MIME[".json"])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- GET
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            self._json(200, {
                "ok": True,
                "backend": {"connected": BACKEND.connected, **(BACKEND.info or {})},
            })
            return
        if path == "/api/events":
            self._events()
            return
        self._static(path)

    def _events(self) -> None:
        q: queue.Queue = queue.Queue(maxsize=2000)
        BACKEND.subscribe(q)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self._cors()
        self.end_headers()
        try:
            self._sse(q, "backend", {"connected": BACKEND.connected, **(BACKEND.info or {})})
            while True:
                try:
                    event, data = q.get(timeout=15.0)
                    self._sse(q, event, data)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            BACKEND.unsubscribe(q)

    def _sse(self, q: queue.Queue, event: str, data: dict) -> None:
        payload = json.dumps({"event": event, "data": data}, ensure_ascii=False)
        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
        self.wfile.flush()

    # ---- POST
    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/api/cmd":
            self._json(404, {"ok": False, "error": {"code": "not_found", "message": "没有这个接口"}})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(min(length, 16 * 1024 * 1024)) if length else b"{}"
            req = json.loads(body.decode("utf-8") or "{}")
        except (ValueError, OSError) as exc:
            self._json(400, {"ok": False, "error": {"code": "bad_args", "message": f"请求体读不懂：{exc}"}})
            return
        cmd = str(req.get("cmd") or "")
        args = req.get("args") if isinstance(req.get("args"), dict) else {}
        if not cmd:
            self._json(400, {"ok": False, "error": {"code": "bad_args", "message": "缺少 cmd"}})
            return
        reply = BACKEND.call(cmd, args)
        self._json(200, reply)

    # ---- 静态文件
    def _static(self, path: str) -> None:
        rel = path.lstrip("/") or "index.html"
        target = (UI_ROOT / rel).resolve()
        try:
            target.relative_to(UI_ROOT)
        except ValueError:
            self._json(403, {"ok": False, "error": {"code": "forbidden", "message": "越界路径"}})
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            body = "404 · 没有这个文件".encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)
            return
        data = target.read_bytes()
        ext = target.suffix.lower()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext) or mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Aris 前端桥（HTTP + SSE ↔ 本机后端帧协议）")
    parser.add_argument("--port", type=int, default=47821, help="桥接监听端口，默认 47821")
    parser.add_argument("--backend-port", type=int, default=0, help="直接指定后端端口，默认自动发现")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    if args.backend_port:
        globals()["FORCED_PORT"] = int(args.backend_port)

    BACKEND.start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}/index.html"
    print(f"[bridge] 界面地址 {url}（Ctrl+C 退出；关掉它不影响后端）")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[bridge] 已退出")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
