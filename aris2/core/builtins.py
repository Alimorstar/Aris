"""节点可用的内置能力 + ``RunContext``（传给节点函数的唯一参数）。

## 节点里能用什么

```python
ctx          # 当前上下文（节点函数的参数）
log          # log.info/warn/error/debug("...") —— 自动带上链/任务/节点 id
var          # 两级变量规范，见 core/namespace.py
chain        # 链自修改，见 core/chain_api.py
proc         # 启动程序 / 等它结束 / 杀它
save_image   # 保存图片到 data/artifacts/<链id>/
fail         # 声明普通失败 → 按顺序试下一个节点
abort        # 声明完全失败 → 跳到下一个任务
done / is_done / undone   # 完成标记（重试时自己读）
check_stop / stop_requested / sleep   # 停止协作
report       # 向控制台暴露当前运行情况
```

## 失败两级

| 写法 | 语义 |
| --- | --- |
| ``fail("原因")`` | **普通失败**：按顺序尝试下一个节点 |
| ``abort("原因")`` | **完全失败**：直接跳到下一个任务 |
| 抛任何未捕获异常 | 等同普通失败 |
| 节点配置 ``on_fail="task"`` | 未捕获异常也按**完全失败**处理 |

## 停止协作

节点跑在 daemon 工作线程里。执行器在节点之间检查停止标志；
节点自己长时间阻塞时要调 ``check_stop()`` / ``stop_requested()`` / ``sleep()``。
**真卡死不响应停止的节点会被标记「已放弃」** —— 线程留着（daemon），
不试图强杀 Python 线程，那不安全。
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ..errors import NodeAbort, NodeFail, StopRequested
from ..logbus import LogBus
from ..models import Chain, Node, Task
from .chain_api import ChainApi, ChainBridge
from .namespace import VarHelper

# --------------------------------------------------------------------------- 日志

class LogHelper:
    """注入到节点里的 ``log``。每次写日志都从 ctx 现取 id（节点会切换）。"""

    def __init__(self, bus: LogBus, ctx: "RunContext"):
        self._bus = bus
        self._ctx = ctx

    def _emit(self, level: str, msg: Any) -> None:
        c = self._ctx
        if c.ended:
            # 运行已结束（被放弃的节点线程还在跑）—— 不再往已结束的 run 上挂日志
            c.note_ended_call("log.%s" % level)
            return
        self._bus.emit(
            level,
            str(msg),
            chain_id=c.chain_id,
            task_id=c.task_id,
            node_id=c.node_id,
            run_id=c.run_id,
        )

    def debug(self, msg: Any) -> None:
        self._emit("debug", msg)

    def info(self, msg: Any) -> None:
        self._emit("info", msg)

    def warn(self, msg: Any) -> None:
        self._emit("warn", msg)

    def error(self, msg: Any) -> None:
        self._emit("error", msg)

    def __call__(self, msg: Any, level: str = "info") -> None:
        """``log("一句话")`` 也行。"""
        self._emit(level, msg)


# --------------------------------------------------------------------------- 进程

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_STILL_ACTIVE = 259

#: 启动程序时用的创建标志：脱离控制台、不跟着后端一起死。
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000


class ProcApi:
    """注入到节点里的 ``proc``。

    只做「启动一个程序 / 等它结束 / 杀它」这三件事。
    **守护进程那一整套（防挂重启、进程消失去抖、子孙 PID 追踪、启动器判定）不做**
    —— doc/14 v0.3 决策 45。
    """

    def __init__(self, stop_event: Optional[threading.Event] = None,
                 ended: Optional[Callable[[str], bool]] = None):
        self._stop = stop_event or threading.Event()
        self._ended = ended

    def launch(
        self,
        path: str,
        args: Optional[list] = None,
        cwd: Optional[str] = None,
        detach: bool = True,
    ) -> Optional[int]:
        """启动一个程序，返回 pid。

        ``detach=True``（默认）让它脱离后端的控制台和进程组，后端退出它不受影响。
        """
        if self._ended is not None and self._ended("proc.launch"):
            return None
        argv = [str(path)] + [str(a) for a in (args or [])]
        flags = 0
        if detach:
            flags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            creationflags=flags,
            close_fds=True,
        )
        return int(proc.pid)

    def is_running(self, pid: int) -> bool:
        """进程还在吗。"""
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return False
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid
        )
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    def wait_gone(
        self,
        pid: int,
        timeout: Optional[float] = None,
        poll: float = 0.5,
    ) -> bool:
        """等进程消失。返回 True = 已经没了；False = 超时或被请求停止。"""
        deadline = None if timeout is None else time.time() + float(timeout)
        while self.is_running(pid):
            if self._stop.is_set():
                return False
            if deadline is not None and time.time() >= deadline:
                return False
            self._stop.wait(max(0.01, float(poll)))
        return True

    def kill(self, pid: int, tree: bool = True) -> bool:
        """杀进程。``tree=True`` 连子进程一起杀。返回是否成功。"""
        if self._ended is not None and self._ended("proc.kill"):
            return False
        argv = ["taskkill", "/PID", str(int(pid)), "/F"]
        if tree:
            argv.insert(2, "/T")
        try:
            done = subprocess.run(
                argv,
                capture_output=True,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError:
            return False
        return done.returncode == 0


# --------------------------------------------------------------------------- 图片

_UNSAFE_NAME = re.compile(r"[^\w\-]+", re.UNICODE)


def _safe_name(name: Optional[str]) -> str:
    if not name:
        return "image"
    cleaned = _UNSAFE_NAME.sub("_", str(name)).strip("_")
    return (cleaned or "image")[:60]


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 1000):
        candidate = path.with_name("%s-%d%s" % (stem, i, suffix))
        if not candidate.exists():
            return candidate
    return path.with_name("%s-%d%s" % (stem, int(time.time()), suffix))


def save_image(data: Any, name: Optional[str] = None, fmt: str = "png",
               out_dir: Optional[Path] = None) -> str:
    """保存一张图片到 ``out_dir``，返回文件路径。

    接受：``bytes`` / PIL ``Image`` / numpy 数组 / 已有文件路径（复制一份）。
    PIL 和 numpy 是**可选依赖**，没装会报清楚的中文错误，不会 import 失败。

    这是 doc/14 v0.3 决策 19 要求「必须有的全局保存图片函数」。
    """
    if out_dir is None:
        raise ValueError("save_image 需要 out_dir")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    ext = "." + str(fmt).lstrip(".").lower()
    base = "%s-%s" % (stamp, _safe_name(name))

    # 1) 已有文件路径 → 复制
    if isinstance(data, (str, os.PathLike)):
        src = Path(data)
        if not src.is_file():
            raise FileNotFoundError("save_image：找不到文件 %s" % src)
        dst = _unique(out_dir / (base + (src.suffix or ext)))
        shutil.copy2(src, dst)
        return str(dst)

    # 2) 原始字节
    if isinstance(data, (bytes, bytearray)):
        dst = _unique(out_dir / (base + ext))
        dst.write_bytes(bytes(data))
        return str(dst)

    # 3) PIL Image（有 save + mode）
    if hasattr(data, "save") and hasattr(data, "mode"):
        dst = _unique(out_dir / (base + ext))
        data.save(str(dst), format=ext.lstrip(".").upper())
        return str(dst)

    # 4) numpy 数组
    if hasattr(data, "shape") and hasattr(data, "dtype"):
        try:
            from PIL import Image  # 可选依赖
        except ImportError as exc:
            raise RuntimeError(
                "保存 numpy 数组需要 Pillow：pip install pillow（或先转成 bytes / PIL Image）"
            ) from exc
        dst = _unique(out_dir / (base + ext))
        Image.fromarray(data).save(str(dst), format=ext.lstrip(".").upper())
        return str(dst)

    raise TypeError("save_image 不认识的数据类型：%s" % type(data).__name__)


# --------------------------------------------------------------------------- RunContext

class GuardedChainApi:
    """包一层 :class:`ChainApi`：运行结束后（``ctx.ended``）所有方法变 no-op + 一条 warn。

    被放弃的节点线程还握着 ``chain`` 的引用 —— 运行结束之后再调
    ``clone_as_temp()`` / ``delete()`` / ``update()`` 就会继续写磁盘。
    只读属性（``id`` / ``is_temp``）不受影响。
    """

    def __init__(self, api: ChainApi, ctx: "RunContext"):
        self._api = api
        self._ctx = ctx

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._api, name)
        if not callable(attr):
            return attr

        def _guarded(*args: Any, **kwargs: Any) -> Any:
            if self._ctx.ended:
                self._ctx.note_ended_call("chain.%s" % name)
                return None
            return attr(*args, **kwargs)

        return _guarded


class RunContext:
    """传给节点函数的唯一参数。

    一个链运行一个实例；每跑一个节点就 ``rebind()`` 一次切换任务 / 节点。

    ``ended``：运行结束后置 True。之后 ``log`` / ``chain`` / ``var`` 全部变成 no-op
    （首次记一条 warn，之后不再刷屏）—— 被放弃的节点线程不该再往已结束的 run 上
    挂日志、不该再写磁盘。
    """

    def __init__(
        self,
        *,
        chain: Chain,
        ns: Dict[str, Any],
        logbus: LogBus,
        stop_event: threading.Event,
        bridge: ChainBridge,
        state: Dict[str, Any],
        run_id: str,
        artifacts_dir: Optional[Path] = None,
        emit_event: Optional[Callable[[str, dict], None]] = None,
        resolve_task: Optional[Callable[[str], Optional[str]]] = None,
    ):
        self.ns = ns
        self.run_id = run_id
        self.chain_id = chain.id
        self.chain_name = chain.label
        self.task_id = ""
        self.task_name = ""
        self.node_id = ""
        self.node_name = ""
        #: 当前是任务的第几次尝试（重试时递增）
        self.attempt = 0
        #: 运行是否已经结束（见类文档）
        self.ended = False
        self._ended_lock = threading.Lock()
        self._ended_warned = False

        self._chain = chain
        self._logbus = logbus
        self._stop = stop_event
        self._artifacts_dir = Path(artifacts_dir) if artifacts_dir else None
        self._emit_event = emit_event

        self.log = LogHelper(logbus, self)
        self.var = VarHelper(
            ns.setdefault("__vars__", {}), "", "",
            resolve_task=resolve_task,
            on_disabled=self.note_ended_call,
        )
        self.chain = GuardedChainApi(ChainApi(bridge, chain, state), self)
        self.proc = ProcApi(stop_event, self._ignore_after_end)
        #: 同任务里其他节点的函数：``{"节点名": 函数, ...}``。节点代码可以直接 ``节点二()``。
        #: 每次进入一个任务时由执行器重新绑定。
        self.nodes: Dict[str, Any] = {}

    # ------------------------------------------------------------------ 运行结束

    def mark_ended(self) -> None:
        """运行结束。之后的 log / chain / var 调用全部变成 no-op。"""
        self.ended = True
        self.var.enabled = False

    def _ignore_after_end(self, what: str) -> bool:
        if self.ended:
            self.note_ended_call(what)
            return True
        return False

    def note_ended_call(self, what: str) -> None:
        """运行结束后被调用的提示 —— **整个运行只记一条** warn，不刷屏。"""
        with self._ended_lock:
            first = not self._ended_warned
            self._ended_warned = True
        if not first:
            return
        self._logbus.emit(
            "warn",
            "运行已结束，%s 之后的调用已忽略（只提示这一次）" % what,
            chain_id=self.chain_id,
            task_id=self.task_id,
            node_id=self.node_id,
            run_id=self.run_id,
        )

    # ------------------------------------------------------------------ 切换

    def rebind(self, task: Task, node: Node, attempt: int) -> None:
        """切到下一个节点。"""
        self.task_id = task.id
        self.task_name = task.label
        self.node_id = node.id
        self.node_name = node.label
        self.attempt = attempt
        self.var.rebind(task.id, node.id)

    # ------------------------------------------------------------------ 失败

    def fail(self, msg: Any = "") -> None:
        """声明**普通失败** —— 按顺序尝试下一个节点。"""
        raise NodeFail(str(msg) or "节点声明普通失败")

    def abort(self, msg: Any = "") -> None:
        """声明**完全失败** —— 直接跳到下一个任务。"""
        raise NodeAbort(str(msg) or "节点声明完全失败")

    # ------------------------------------------------------------------ 停止

    def stop_requested(self) -> bool:
        return self._stop.is_set()

    def check_stop(self) -> None:
        """被请求停止时抛 ``StopRequested``。长循环里要定期调。"""
        if self._stop.is_set():
            raise StopRequested("运行已被请求停止")

    def sleep(self, sec: float) -> bool:
        """可被停止打断的 sleep。返回 True = 正常睡完；False = 被停止打断。"""
        try:
            sec = float(sec)
        except (TypeError, ValueError):
            sec = 0.0
        if sec <= 0:
            return not self._stop.is_set()
        return not self._stop.wait(sec)

    # ------------------------------------------------------------------ 完成标记

    def done(self, node_id: Optional[str] = None) -> None:
        self.var.done(node_id)

    def is_done(self, node_id: Optional[str] = None) -> bool:
        return self.var.is_done(node_id)

    def undone(self, node_id: Optional[str] = None) -> None:
        self.var.undone(node_id)

    # ------------------------------------------------------------------ 产物

    def save_image(self, data: Any, name: Optional[str] = None, fmt: str = "png") -> Optional[str]:
        """保存图片并返回路径，运行结束后返回 None。"""
        if self._ignore_after_end("save_image"):
            return None
        base = self._artifacts_dir or Path("artifacts")
        return save_image(data, name=name, fmt=fmt, out_dir=base / self.chain_id)

    # ------------------------------------------------------------------ 向控制台暴露

    def report(self, state: str, detail: str = "", **extra: Any) -> None:
        """向控制台暴露当前运行情况（这个任务的这个节点成功 / 失败 / 进度）。

        走事件推送，CLI ``logs --follow`` 和前端都能收到。
        """
        if self._ignore_after_end("report"):
            return
        if self._emit_event is None:
            self.log.info("[report] %s %s" % (state, detail))
            return
        payload = {
            "ts": time.time(),
            "run_id": self.run_id,
            "chain_id": self.chain_id,
            "chain_name": self.chain_name,
            "task_id": self.task_id,
            "task_name": self.task_name,
            "node_id": self.node_id,
            "node_name": self.node_name,
            "state": str(state),
            "detail": str(detail),
        }
        payload.update(extra)
        self._emit_event("status", payload)

    # ------------------------------------------------------------------ 内部

    def _promote(self, local_ns: Dict[str, Any]) -> None:
        """已废弃：早期版本在这里把节点 locals 自动提升进共享命名空间。

        那是错的 —— 它把 Python 的作用域规则偷偷改掉了。节点之间要共享变量，
        应该放到链 preamble / 任务 preamble，或者用 ``global`` / ``nonlocal`` 穿透。
        保留这个方法只是为了让旧代码调用时能给出明确报错，而不是静默失效。
        """
        raise RuntimeError(
            "ctx._promote() 已移除：节点之间共享变量请放到链 preamble / 任务 preamble，"
            "或用 global / nonlocal 穿透（见 doc/15）"
        )


# --------------------------------------------------------------------------- 注入

def build_injections(ctx: RunContext) -> Dict[str, Any]:
    """要注入共享命名空间的名字。节点里不用写 ``ctx.`` 也能用。"""
    return {
        "ctx": ctx,
        "log": ctx.log,
        "var": ctx.var,
        "chain": ctx.chain,
        "proc": ctx.proc,
        "save_image": ctx.save_image,
        "fail": ctx.fail,
        "abort": ctx.abort,
        "done": ctx.done,
        "is_done": ctx.is_done,
        "undone": ctx.undone,
        "check_stop": ctx.check_stop,
        "stop_requested": ctx.stop_requested,
        "sleep": ctx.sleep,
        "report": ctx.report,
    }
