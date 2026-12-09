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
import time
from collections import deque
from typing import Any, Callable, Deque, List, Optional

from ..core.runtime import Runtime
from ..errors import CommandError, HandshakeError, IpcError
from ..version import IPC_HOST, IPC_PORT_FIRST, IPC_PORT_LAST, PROTO_VERSION
from . import proto
from .peer import peer_pid, peer_user

#: 默认订阅哪些事件（``notice`` 是 daemon 推给订阅者的提示，见 doc/19 §6 补充）
DEFAULT_EVENTS = ("log", "status", "run", "chains_changed", "notice")

#: 握手超时（秒）。握手帧没超时的话，本机任意进程都能挂住一条连接线程。
HANDSHAKE_TIMEOUT = 10.0

#: 每条连接待发事件的队列上限。满了就丢事件（计数 + 首次 warn），绝不阻塞发事件的线程。
EVENT_QUEUE_SIZE = 512

#: ``stop()`` 等所有写线程退出的总时间（秒）。
WRITER_JOIN_TIMEOUT = 5.0


class _Outbox:
    """一条连接的**发送队列 + 专用写线程**。

    为什么不能直接在发事件的线程里 ``sendall``：发事件的线程可能是节点线程 / 运行线程 /
    调度线程 / 任何调 ``logbus`` 的线程。客户端一旦不读（终端 Ctrl+S、``logs --follow | more``、
    进程挂起、TCP 窗口满），socket 缓冲写满后 ``sendall`` 会**无限阻塞**，
    而 ``Channel.close()`` 又要抢同一把发送锁 → ``IpcServer.stop()`` 死锁 →
    后端退不掉、单实例互斥量不释放。

    所以：``put()`` 只入队（满了丢 + 计数），socket 写全部由本类的写线程做。
    """

    def __init__(
        self,
        chan: proto.Channel,
        on_drop: Optional[Callable[["_Outbox"], None]] = None,
        queue_size: int = EVENT_QUEUE_SIZE,
    ):
        self._chan = chan
        self._on_drop = on_drop
        self._max = max(1, int(queue_size))
        self._queue: Deque[dict] = deque()
        self._cv = threading.Condition()
        self._closed = False
        self._dropped = 0
        self._thread = threading.Thread(
            target=self._run, name="aris-ipc-writer", daemon=True
        )
        self._thread.start()

    @property
    def chan(self) -> proto.Channel:
        return self._chan

    @property
    def dropped(self) -> int:
        with self._cv:
            return self._dropped

    @property
    def pending(self) -> int:
        with self._cv:
            return len(self._queue)

    def put(self, obj: dict) -> None:
        """入队一帧。**永不阻塞、永不抛**。队列满了丢事件并计数。"""
        notify_drop = False
        with self._cv:
            if self._closed:
                return
            if len(self._queue) >= self._max:
                self._dropped += 1
                notify_drop = True
            else:
                self._queue.append(obj)
                self._cv.notify()
        if notify_drop and self._on_drop is not None:
            self._on_drop(self)

    def close(self, timeout: float = 2.0) -> None:
        """关队列 + 关通道 + 等写线程退出（带超时，**必须能返回**）。"""
        with self._cv:
            self._closed = True
            self._queue.clear()
            self._cv.notify_all()
        # Channel.close() 不抢发送锁，先 shutdown 再 close —— 卡在 sendall 的写线程立刻失败
        self._chan.close()
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=max(0.0, float(timeout)))

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._queue and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                obj = self._queue.popleft()
            try:
                self._chan.send(obj)
            except (IpcError, OSError):
                return  # 连接断了 / 通道关了 —— 写线程收工，读循环会发现断开


class IpcServer:
    """本地接口服务端。"""

    def __init__(
        self,
        runtime: Runtime,
        host: str = IPC_HOST,
        port_first: int = IPC_PORT_FIRST,
        port_last: int = IPC_PORT_LAST,
        write_ports: bool = True,
        handshake_timeout: float = HANDSHAKE_TIMEOUT,
        event_queue_size: int = EVENT_QUEUE_SIZE,
    ):
        if host != IPC_HOST:
            raise IpcError("本地接口只能监听 %s" % IPC_HOST)
        self._rt = runtime
        self._host = IPC_HOST
        self._first = int(port_first)
        self._last = int(port_last)
        self._write_ports = write_ports
        self._handshake_timeout = float(handshake_timeout)
        self._queue_size = int(event_queue_size)

        self._listener: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._clients: List[_Outbox] = []
        self._clients_lock = threading.Lock()
        self._port = 0
        self._dropped_total = 0
        self._drop_warned = False

    # ------------------------------------------------------------------ 生命周期

    @property
    def port(self) -> int:
        return self._port

    @property
    def dropped_events(self) -> int:
        """因为客户端读得太慢而丢掉的事件数（自测 / 诊断用）。"""
        with self._clients_lock:
            return self._dropped_total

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
        """关监听、断开所有客户端。**必须能返回** —— 写线程 / 读线程都不许把这里卡死。"""
        self._stop.set()
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        with self._clients_lock:
            boxes = list(self._clients)
            self._clients.clear()
        deadline = time.monotonic() + WRITER_JOIN_TIMEOUT
        for box in boxes:
            box.close(timeout=max(0.1, deadline - time.monotonic()))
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
                if not self._stop.is_set():
                    box = _Outbox(chan, on_drop=self._note_drop, queue_size=self._queue_size)
                    self._clients.append(box)
                    threading.Thread(
                        target=self._serve, args=(box,), name="aris-ipc-client", daemon=True
                    ).start()
                    continue
            chan.close()
            break

    def _drop(self, box: _Outbox) -> None:
        box.close(timeout=1.0)
        with self._clients_lock:
            try:
                self._clients.remove(box)
            except ValueError:
                pass

    def _note_drop(self, box: _Outbox) -> None:
        """丢事件：计数 + **首次** warn（doc/16 1.2「捕获后至少 LOG.warn」，不许静默）。"""
        with self._clients_lock:
            self._dropped_total += 1
            first = not self._drop_warned
            # 先置位再 warn —— warn 自己会产生一条 log 事件再走一遍 _push，
            # 不先置位就会无限递归。
            self._drop_warned = True
        if first:
            try:
                self._rt.logbus.warn(
                    "本地接口事件队列已满（每连接上限 %d 条），开始丢弃事件 —— "
                    "客户端读得太慢或已停止读取（之后不再重复提示）" % self._queue_size
                )
            except Exception:  # noqa: BLE001 —— 记不上日志也不能影响发事件的线程
                pass

    # ------------------------------------------------------------------ 单连接

    def _serve(self, box: _Outbox) -> None:
        chan = box.chan
        cancel_sub = None
        try:
            # 握手阶段设超时：不然本机任意进程都能挂住一条连接线程（daemon 线程会一直堆）
            chan.settimeout(self._handshake_timeout)
            hello = chan.recv()
            if hello is None:
                return
            info = proto.check_handshake(hello, expect_role="client")
            # 协商结果必须真的用上（doc/19 §3：双方取较小值）
            agreed = proto.negotiate_proto(PROTO_VERSION, int(info["proto"]))
            claimed = info.get("pid")
            actual = peer_pid(chan.sock)
            # 对端是哪个用户：按真实 PID 查进程 token。查不到就记 "?"，
            # **不要**退回后端自己的用户名 —— 提权之后那永远是管理员，跨用户追责等于没有。
            who = peer_user(actual) if actual else None
            source = {
                "pid": claimed if claimed is not None else "?",
                "user": who or "?",
                "peer_pid": actual,
                "backend_user": _current_user(),
            }
            if actual is not None and isinstance(claimed, int) and not isinstance(claimed, bool) \
                    and claimed != actual:
                # 只记日志、不拦：自报 pid 本来就不该当鉴权依据（doc/19 §8）。
                self._rt.logbus.warn(
                    "连接自报 pid=%s，但实际对端进程是 pid=%s —— 自报信息不可信"
                    % (claimed, actual)
                )
            chan.send(proto.make_handshake("backend", os.getpid(), proto=agreed))
            chan.settimeout(None)

            while not self._stop.is_set():
                msg = chan.recv()
                if msg is None:
                    break
                if proto.is_event(msg):
                    continue  # 客户端不该发事件
                if not proto.is_request(msg):
                    continue
                cancel_sub = self._dispatch(box, msg, source, cancel_sub)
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
            self._drop(box)

    def _dispatch(self, box: _Outbox, msg: dict, source: dict,
                  cancel_sub: Optional[Any]) -> Optional[Any]:
        # 命令响应仍由读线程直接发（有发送锁保护，帧不会交错）。
        # 事件推送一律走 box 的队列 + 写线程，绝不在发事件的线程里做 socket 写。
        chan = box.chan
        msg_id = msg.get("id")
        cmd = msg.get("cmd")
        args = msg.get("args")
        if args is None:
            args = {}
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
                lambda name, data: self._push(box, wanted, name, data)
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

    def _push(self, box: _Outbox, wanted: set, name: str, data: dict) -> None:
        """把 runtime 的事件推给订阅了的客户端 —— **只入队，不做 socket 写**。

        这个回调可能跑在节点线程 / 运行线程 / 调度线程 / 任何调 ``logbus`` 的线程里，
        所以它**绝对不能阻塞**。队列满了丢事件并计数 + 首次 warn（见 :meth:`_note_drop`）。
        """
        if name not in wanted:
            return
        try:
            box.put(proto.event(name, data))
        except Exception as exc:  # noqa: BLE001 —— 推送失败绝不能影响发事件的线程
            self._rt.logbus.debug("事件入队失败：%s: %s" % (type(exc).__name__, exc))


def _current_user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 —— 拿不到用户名不该影响命令处理
        return "?"


__all__ = ["IpcServer", "DEFAULT_EVENTS", "HANDSHAKE_TIMEOUT", "EVENT_QUEUE_SIZE"]
