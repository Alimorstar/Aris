"""本地接口：帧、握手、版本协商、端口文件位置。

## 帧格式

``4 字节大端长度`` + ``UTF-8 JSON``。超过 ``IPC_MAX_FRAME`` 直接断连
（防止坏客户端用一个巨大长度把后端内存撑爆）。

## 握手（握手通过前不接受任何命令）

客户端先发::

    {"magic": "ARIS-IPC", "proto": 1, "role": "client", "pid": 1234,
     "app": "Aris", "version": "2.0.0"}

服务端回::

    {"magic": "ARIS-IPC", "proto": 1, "role": "backend", "pid": 5678,
     "app": "Aris", "version": "2.0.0"}

- ``magic`` 不匹配 → 立刻断开（连错进程了）。
- ``proto`` 双方取**较小值**；**主版本不同直接拒绝**并提示升级。
- 字段**只增不删**（doc/16 1.1）。

## 消息

| 方向 | 形状 |
| --- | --- |
| 请求 | ``{"id": 1, "cmd": "list_chains", "args": {}}`` |
| 成功 | ``{"id": 1, "ok": true, "data": {...}}`` |
| 失败 | ``{"id": 1, "ok": false, "error": {"code": "...", "message": "..."}}`` |
| 事件 | ``{"event": "log", "data": {...}}``（无 id） |

## 传输抽象

:class:`Channel` 把 socket 包了一层（发送锁 + 精确读帧）。以后要换命名管道
（收紧成「只允许指定用户」，doc/18 3.2）只改这一层，协议层不动。
"""

from __future__ import annotations

import json
import os
import socket
import struct
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import config as cfgmod
from ..errors import HandshakeError, IpcError
from ..version import (
    APP_NAME,
    APP_VERSION,
    IPC_MAX_FRAME,
    PROTO_MAGIC,
    PROTO_VERSION,
)

_HEADER = struct.Struct(">I")
_HEADER_SIZE = _HEADER.size


# --------------------------------------------------------------------------- 端口文件

def port_file_paths() -> List[Path]:
    """后端写端口文件的三处位置（纯加速手段，缺了也能扫端口段）。

    **注意**：`HKCU` 和 `%TEMP%` 都是「每用户」，跨用户读不到 —— 这就是为什么
    真正跨会话靠的是 loopback（机器级）而不是端口文件（doc/18 3.2）。
    """
    out: List[Path] = [cfgmod.temp_dir() / "ipc.port"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(Path(local) / "Aris" / "ipc.port")
    program = os.environ.get("ProgramData")
    if program:
        out.append(Path(program) / "Aris" / "ipc.port")
    return out


def write_port_files(port: int, warn: Optional[Any] = None) -> int:
    """把端口写到三处。返回成功写了几处。写失败只 warn，不影响启动。"""
    ok = 0
    for path in port_file_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(int(port)), encoding="utf-8")
            ok += 1
        except OSError as exc:
            if warn is not None:
                warn("写端口文件 %s 失败：%s（不影响连接，客户端会扫端口段）" % (path, exc))
    return ok


def parse_port(text: str) -> Optional[int]:
    """解析十进制 TCP 端口，损坏或越界时返回 None。"""
    if not text.isdecimal():
        return None
    try:
        port = int(text)
    except ValueError:  # Python 限制超长整数转换
        return None
    return port if 1 <= port <= 65535 else None


def read_port_files() -> List[int]:
    """读端口文件，返回去重后的候选端口（保持优先级顺序）。"""
    out: List[int] = []
    for path in port_file_paths():
        try:
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        port = parse_port(text)
        if port is not None and port not in out:
            out.append(port)
    return out


def remove_port_files() -> None:
    """后端退出时清掉自己写的端口文件（清不掉就算了）。"""
    for path in port_file_paths():
        try:
            path.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- 消息

def request(msg_id: int, cmd: str, args: Optional[dict] = None) -> dict:
    return {"id": msg_id, "cmd": cmd, "args": args or {}}


def response_ok(msg_id: int, data: Any) -> dict:
    return {"id": msg_id, "ok": True, "data": data}


def response_err(msg_id: int, code: str, message: str) -> dict:
    return {"id": msg_id, "ok": False, "error": {"code": code, "message": message}}


def event(name: str, data: Any) -> dict:
    return {"event": name, "data": data}


def is_request(msg: Any) -> bool:
    return isinstance(msg, dict) and "id" in msg and "cmd" in msg


def is_response(msg: Any) -> bool:
    return isinstance(msg, dict) and "id" in msg and "ok" in msg


def is_event(msg: Any) -> bool:
    return isinstance(msg, dict) and "event" in msg and "id" not in msg


# --------------------------------------------------------------------------- 握手

def make_handshake(role: str, pid: int, proto: Optional[int] = None) -> dict:
    """造握手帧。``proto`` 不给就用本端 ``PROTO_VERSION``（**调用时**读，不绑死定义时的值）。"""
    return {
        "magic": PROTO_MAGIC,
        "proto": int(PROTO_VERSION if proto is None else proto),
        "role": role,
        "pid": int(pid),
        "app": APP_NAME,
        "version": APP_VERSION,
    }


def negotiate_proto(mine: int, theirs: int) -> int:
    """版本协商：主版本必须相同，然后取较小值。"""
    if mine // 1000 != theirs // 1000:
        raise HandshakeError(
            "协议主版本不兼容：本端 v%d，对端 v%d —— 请升级 Aris" % (mine, theirs)
        )
    return min(int(mine), int(theirs))


def check_handshake(msg: Any, expect_role: str) -> dict:
    """校验对方的握手帧，返回它。失败抛 ``HandshakeError``。"""
    if not isinstance(msg, dict):
        raise HandshakeError("握手帧不是对象")
    if msg.get("magic") != PROTO_MAGIC:
        raise HandshakeError("魔数不对（%r），对方不是 Aris" % (msg.get("magic"),))
    if msg.get("role") != expect_role:
        raise HandshakeError(
            "角色不对：期望 %s，实际 %r" % (expect_role, msg.get("role"))
        )
    theirs = msg.get("proto")
    if not isinstance(theirs, int) or isinstance(theirs, bool):
        raise HandshakeError("握手帧缺 proto 或类型不对")
    negotiate_proto(PROTO_VERSION, theirs)
    return msg


# --------------------------------------------------------------------------- Channel

class Channel:
    """一条双向帧通道。

    - **发送有锁**：事件推送和命令响应可能并发写同一个 socket。
    - **接收精确读帧**：不依赖 socket 边界。
    - **关闭不抢发送锁**：``close()`` 先 ``shutdown()`` 再 ``close()``。如果关的时候
      还要等 ``_send_lock``，而某个线程正卡在 ``sendall``（客户端不读、TCP 窗口满），
      ``close()`` 就永远返回不了 —— 后端 ``stop()`` 会死锁在这里（见 server.py ``_Outbox``）。
    """

    def __init__(self, sock: socket.socket):
        self._sock = sock
        self._send_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._closed = False

    @property
    def sock(self) -> socket.socket:
        return self._sock

    @property
    def closed(self) -> bool:
        return self._closed

    def settimeout(self, timeout: Optional[float]) -> None:
        try:
            self._sock.settimeout(timeout)
        except OSError:
            pass

    # ------------------------------------------------------------------ 写

    def send(self, obj: dict) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        if len(payload) > IPC_MAX_FRAME:
            raise IpcError("要发的帧太大：%d 字节（上限 %d）" % (len(payload), IPC_MAX_FRAME))
        frame = _HEADER.pack(len(payload)) + payload
        with self._send_lock:
            if self._closed:
                raise IpcError("通道已关闭")
            try:
                self._sock.sendall(frame)
            except OSError as exc:
                raise IpcError("发送失败：%s" % exc) from exc

    # ------------------------------------------------------------------ 读

    def _read_exact(self, size: int) -> Optional[bytes]:
        chunks: List[bytes] = []
        got = 0
        while got < size:
            try:
                chunk = self._sock.recv(size - got)
            except OSError as exc:
                raise IpcError("接收失败：%s" % exc) from exc
            if not chunk:
                return None  # 对端关了
            chunks.append(chunk)
            got += len(chunk)
        return b"".join(chunks)

    def recv(self) -> Optional[dict]:
        """收一帧。对端正常关闭返回 ``None``；帧有问题抛 ``IpcError``。"""
        head = self._read_exact(_HEADER_SIZE)
        if head is None:
            return None
        (length,) = _HEADER.unpack(head)
        if length > IPC_MAX_FRAME:
            raise IpcError("对方要发的帧太大：%d 字节（上限 %d）" % (length, IPC_MAX_FRAME))
        body = self._read_exact(length)
        if body is None:
            raise IpcError("帧不完整（声明 %d 字节，对端提前关闭）" % length)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IpcError("帧内容不是合法 JSON：%s" % exc) from exc

    # ------------------------------------------------------------------ 关

    def close(self) -> None:
        """关通道。**不依赖发送锁** —— 卡在 ``sendall`` 的线程靠 ``shutdown`` 立刻失败。

        可以重复调用。
        """
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        # 先 shutdown：让另一个线程里阻塞的 sendall / recv 立刻报错返回，
        # 否则它们要等到 TCP 超时（可能几分钟）才醒。
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass


def encode_frame(obj: dict) -> bytes:
    """编码一帧（自测用，不经过 socket）。"""
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return _HEADER.pack(len(payload)) + payload


def decode_frame(data: bytes) -> Dict[str, Any]:
    """解码一帧（自测用）。"""
    if len(data) < _HEADER_SIZE:
        raise IpcError("帧头不完整")
    (length,) = _HEADER.unpack(data[:_HEADER_SIZE])
    if length > IPC_MAX_FRAME:
        raise IpcError("帧太大：%d 字节" % length)
    body = data[_HEADER_SIZE:_HEADER_SIZE + length]
    if len(body) != length:
        raise IpcError("帧不完整")
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IpcError("帧内容不是合法 JSON：%s" % exc) from exc
