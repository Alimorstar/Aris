"""客户端：端口发现 + 握手 + 调用 / 订阅。

## 端口发现（doc/18 3.2）

1. **先读端口文件**（三处任一命中即用）—— 命中就只连一个端口，最快。
2. 读不到就**扫端口段** ``47800~47820``，逐个连；每个连上的先发握手帧，
   对方不是 Aris 后端（或协议版本不兼容）就换下一个端口。
3. 整个过程**总超时 3 秒**（后端刚起、端口文件还没写出来的那几百毫秒会用到）。

## 传输抽象

:class:`IpcClient` 持有 :class:`~aris2.ipc.proto.Channel`。以后换命名管道只改
``connect`` 里建 Channel 的那几行，命令层不动。
"""

from __future__ import annotations

import itertools
import os
import socket
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Iterator, List, Optional

from ..errors import BackendUnreachable, CommandError, HandshakeError, IpcError
from ..version import (
    IPC_CALL_TIMEOUT,
    IPC_CONNECT_TIMEOUT,
    IPC_HOST,
    IPC_PORT_FIRST,
    IPC_PORT_LAST,
    PROTO_VERSION,
)
from . import proto

_msg_ids = itertools.count(1)


def candidate_ports(port: Optional[int] = None) -> List[int]:
    """这次要试的端口列表（按优先级）。"""
    if port is not None:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise BackendUnreachable("指定的端口必须是 1~65535 的整数")
        return [port]
    out = proto.read_port_files()
    for p in range(IPC_PORT_FIRST, IPC_PORT_LAST + 1):
        if p not in out:
            out.append(p)
    return out


class IpcClient:
    """连上后端的一个客户端。"""

    def __init__(self, channel: proto.Channel, info: Dict[str, Any]):
        self._chan = channel
        self._info = info
        #: **协商后**的协议版本（doc/19 §3：双方取较小值）。后续按这个版本说话，
        #: 不能拿后端原样回的那一版当自己的版本用。
        self._proto = proto.negotiate_proto(PROTO_VERSION, int(info["proto"]))
        #: ``call()`` 等响应期间跳过的事件帧，排队等 ``iter_events()`` 来取。
        #: 不排队的话，订阅了事件的客户端在发命令的那一瞬间就会丢日志。
        self._pending: Deque[dict] = deque()
        self._pending_lock = threading.Lock()

    # ------------------------------------------------------------------ 连接

    @classmethod
    def connect(
        cls,
        timeout: float = IPC_CONNECT_TIMEOUT,
        port: Optional[int] = None,
        host: str = IPC_HOST,
    ) -> "IpcClient":
        """连后端。找不到 / 连不上抛 ``BackendUnreachable``；握手不通过抛 ``HandshakeError``。"""
        deadline = time.time() + max(0.2, float(timeout))
        last_error: Optional[Exception] = None
        handshake_errors: List[str] = []

        for candidate in candidate_ports(port):
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(min(remaining, 0.5))
            try:
                sock.connect((host, candidate))
            except OSError as exc:
                last_error = exc
                sock.close()
                continue

            chan = proto.Channel(sock)
            try:
                chan.settimeout(max(0.2, deadline - time.time()))
                chan.send(proto.make_handshake("client", os.getpid()))
                hello = chan.recv()
                if hello is None:
                    raise HandshakeError("后端在握手后立刻断开了")
                info = proto.check_handshake(hello, expect_role="backend")
            except HandshakeError as exc:
                handshake_errors.append("%d: %s" % (candidate, exc))
                chan.close()
                last_error = exc
                continue
            except (IpcError, OSError) as exc:
                chan.close()
                last_error = exc
                continue

            chan.settimeout(IPC_CALL_TIMEOUT)
            return cls(chan, info)

        if handshake_errors and len(handshake_errors) == len(candidate_ports(port)):
            raise HandshakeError("所有端口都连上了但都不是 Aris 后端：%s"
                                 % "; ".join(handshake_errors[:5]))
        raise BackendUnreachable(
            "连不上 Aris 后端（试过端口 %d~%d，最后一个错误：%s）。后端没在跑？"
            % (IPC_PORT_FIRST, IPC_PORT_LAST, last_error)
        )

    @property
    def backend_info(self) -> Dict[str, Any]:
        return dict(self._info)

    @property
    def proto_version(self) -> int:
        return self._proto

    # ------------------------------------------------------------------ 调用

    def call(self, cmd: str, timeout: Optional[float] = None, **args: Any) -> Any:
        """发一条命令并等结果。失败抛 ``CommandError``。

        等待期间收到的事件帧**不会被丢掉** —— 它们排队等 :meth:`iter_events` 来取。
        """
        msg_id = next(_msg_ids)
        self._chan.settimeout(timeout if timeout is not None else IPC_CALL_TIMEOUT)
        self._chan.send(proto.request(msg_id, cmd, args))
        while True:
            msg = self._chan.recv()
            if msg is None:
                raise IpcError("后端在等结果时断开了（命令 %s）" % cmd)
            if proto.is_event(msg):
                with self._pending_lock:
                    self._pending.append(msg)
                continue
            if not proto.is_response(msg):
                continue
            if msg.get("id") != msg_id:
                continue  # 别人的响应，忽略
            if msg.get("ok"):
                return msg.get("data")
            err = msg.get("error") or {}
            raise CommandError(
                str(err.get("code", "unknown")),
                str(err.get("message", "后端没给错误信息")),
            )

    def subscribe(self, events: Optional[List[str]] = None) -> List[str]:
        """订阅事件。订阅之后用 :meth:`iter_events` 读。"""
        got = self.call("subscribe", events=list(events) if events else None)
        return list((got or {}).get("subscribed", []))

    def unsubscribe(self) -> None:
        self.call("unsubscribe")

    def iter_events(self, timeout: Optional[float] = None) -> Iterator[dict]:
        """阻塞读事件帧。连接断开时结束迭代。

        先把 :meth:`call` 期间排队的事件吐出来，再读通道。
        **只能在一个线程里用** —— 和 :meth:`call` 抢同一个通道会乱序。
        """
        while True:
            with self._pending_lock:
                if self._pending:
                    yield self._pending.popleft()
                    continue
            break

        if timeout is not None:
            self._chan.settimeout(timeout)
        while True:
            try:
                msg = self._chan.recv()
            except IpcError:
                return
            if msg is None:
                return
            if proto.is_event(msg):
                yield msg

    # ------------------------------------------------------------------ 关

    def close(self) -> None:
        self._chan.close()

    def __enter__(self) -> "IpcClient":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
