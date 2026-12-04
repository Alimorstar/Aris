"""后端监听：loopback + 固定端口段 + 握手 + 每连接一线程。

## 行为（doc/18 3.2）

1. 在 ``IPC_PORT_FIRST`` ~ ``IPC_PORT_LAST`` 里从低到高试绑 ``127.0.0.1``，
   绑成功即停。**不开 ``SO_REUSEADDR``** —— 避免两个后端抢同一端口却都以为成功。
2. 把实际端口顺手写到三处（纯加速，写失败只 warn）。
3. **握手通过前不接受任何命令。**
4. 每条命令记来源 PID 与用户（出事能追）。

## 只绑 loopback

``IPC_HOST`` 是 ``127.0.0.1``。**绝不能改成 ``0.0.0.0``** —— 那等于把
「在这台机器上执行程序」的能力开放给同网段所有设备（doc/16 安全约束）。
绑 loopback 的正面副作用：Windows 防火墙不弹窗、不要管理员权限。
"""

from __future__ import annotations

import getpass
import os
import socket
import threading
from typing import Any, Dict, List, Optional

from .. import config as cfgmod
from ..core.runtime import Runtime
from ..errors import CommandError, HandshakeError, IpcError
from ..version import IPC_HOST, IPC_PORT_FIRST, IPC_PORT_LAST
from . import proto

#: 默认订阅哪些事件
DEFAULT_EVENTS = ("log", "status", "run")


class IpcServer:
    """本地接口服务端。"""

    def __init__(
        self,
        runtime: Runtime,
        host: str = IPC_HOST,
        port_first: int = IPC_PORT_FIRST,
        port_last: int = IPC_PORT_LAST,
        write_ports: bool = True,
    ):
        self._rt = runtime
        self._host = host
        self._first = int(port_first)
        self._last = int(port_last)
        self._write_ports = write_ports

        self._listener: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._clients: List[proto.Channel] = []
        self._clients_lock = threading.Lock()
        self._port = 0

    # ------------------------------------------------------------------ 生命周期

    @property
    def port(self) -> int:
        return self._port

    def start(self) -> int:
        """绑端口并起 accept 线程。返回实际端口。绑不上任何端口抛 ``IpcError``。"""
        listener = self._bind()
        self._listener = listener
        self._stop.clear()
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="aris-ipc-accept", daemon=True
        )
        self._accept_thread.start()
        if self._write_ports:
            proto.write_port_files(self._port, warn=self._rt.logbus.warn)
        self._rt.logbus.info("本地接口已监听 %s:%d" % (self._host, self._port))
        return self._port

    def _bind(self) -> socket.socket:
        last_error: Optional[Exception] = None
        for port in range(self._first, self._last + 1):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # 故意不开 SO_REUSEADDR：两个后端不该抢同一个端口却都以为成功
            try:
                sock.bind((self._host, port))
                sock.listen(16)
            except OSError as exc:
                last_error = exc
                sock.close()
                continue
            self._port = port
            return sock
        raise IpcError(
            "端口段 %d~%d 全部被占用，无法启动本地接口（最后一个错误：%s）"
            % (self._first, self._last, last_error)
        )

    def stop(self) -> None:
        """关监听、断开所有客户端。"""
        self._stop.set()
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        with self._clients_lock:
            clients = list(self._clients)
            self._clients.clear()
        for chan in clients:
            chan.close()
        th = self._accept_thread
        self._accept_thread = None
        if th is not None and th.is_alive():
            th.join(timeout=2.0)
        if self._write_ports:
            proto.remove_port_files()

    # ------------------------------------------------------------------ accept

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            listener = self._listener
            if listener is None:
                break
            try:
                conn, _addr = listener.accept()
            except OSError:
                break
            chan = proto.Channel(conn)
            with self._clients_lock:
                self._clients.append(chan)
            threading.Thread(
                target=self._serve, args=(chan,), name="aris-ipc-client", daemon=True
            ).start()

    def _drop(self, chan: proto.Channel) -> None:
        chan.close()
        with self._clients_lock:
            try:
                self._clients.remove(chan)
            except ValueError:
                pass

    # ------------------------------------------------------------------ 单连接

    def _serve(self, chan: proto.Channel) -> None:
        cancel_sub = None
        try:
            chan.settimeout(None)
            hello = chan.recv()
            if hello is None:
                return
            info = proto.check_handshake(hello, expect_role="client")
            source = {
                "pid": info.get("pid", "?"),
                "user": _current_user(),
            }
            chan.send(proto.make_handshake("backend", os.getpid()))

            while not self._stop.is_set():
                msg = chan.recv()
                if msg is None:
                    break
                if proto.is_event(msg):
                    continue  # 客户端不该发事件
                if not proto.is_request(msg):
                    continue
                cancel_sub = self._dispatch(chan, msg, source, cancel_sub)
        except (HandshakeError, IpcError, OSError) as exc:
            self._rt.logbus.debug("本地接口连接结束：%s: %s" % (type(exc).__name__, exc))
        except Exception as exc:  # noqa: BLE001 —— 单个连接的问题不能拖垮后端
            self._rt.logbus.error("本地接口连接异常：%s: %s" % (type(exc).__name__, exc))
        finally:
            if cancel_sub is not None:
                try:
                    cancel_sub()
                except Exception:  # noqa: BLE001
                    pass
            self._drop(chan)

    def _dispatch(self, chan: proto.Channel, msg: dict, source: dict,
                  cancel_sub: Optional[Any]) -> Optional[Any]:
        msg_id = msg.get("id")
        cmd = msg.get("cmd")
        args = msg.get("args") or {}
        if not isinstance(args, dict):
            chan.send(proto.response_err(msg_id, "bad_args", "args 应该是对象"))
            return cancel_sub

        # 订阅 / 取消订阅是传输层的事，不进 runtime
        if cmd == "subscribe":
            events = args.get("events") or list(DEFAULT_EVENTS)
            if not isinstance(events, list):
                chan.send(proto.response_err(msg_id, "bad_args", "events 应该是数组"))
                return cancel_sub
            if cancel_sub is not None:
                cancel_sub()
            wanted = set(str(e) for e in events)
            cancel_sub = self._rt.subscribe(
                lambda name, data: self._push(chan, wanted, name, data)
            )
            chan.send(proto.response_ok(msg_id, {"subscribed": sorted(wanted)}))
            return cancel_sub

        if cmd == "unsubscribe":
            if cancel_sub is not None:
                cancel_sub()
                cancel_sub = None
            chan.send(proto.response_ok(msg_id, {"ok": True}))
            return cancel_sub

        try:
            data = self._rt.handle(cmd, args, source=source)
            chan.send(proto.response_ok(msg_id, data))
        except CommandError as exc:
            chan.send(proto.response_err(msg_id, exc.code, exc.message))
        except Exception as exc:  # noqa: BLE001 —— 不能把堆栈糊给客户端，也不能断开
            self._rt.logbus.error("命令 %s 处理失败：%s: %s" % (cmd, type(exc).__name__, exc))
            chan.send(proto.response_err(msg_id, "internal", "%s: %s" % (type(exc).__name__, exc)))
        return cancel_sub

    def _push(self, chan: proto.Channel, wanted: set, name: str, data: dict) -> None:
        """把 runtime 的事件推给订阅了的客户端。推送失败静默 —— 连接断开由读循环发现。"""
        if name not in wanted:
            return
        try:
            chan.send(proto.event(name, data))
        except (IpcError, OSError):
            pass


def _current_user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 —— 拿不到用户名不该影响命令处理
        return "?"


__all__ = ["IpcServer", "DEFAULT_EVENTS", "cfgmod"]
