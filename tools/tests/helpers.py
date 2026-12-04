"""自测公共夹具。

`tools/tests` 在 `run_tests.py` 里被加进 `sys.path`，所以各测试文件直接
``from helpers import ...`` 即可。文件名不以 ``test_`` 开头，不会被收集成用例。
"""

from __future__ import annotations

import copy
import threading
from typing import Any, List, Optional, Tuple

from aris2.core.chain_api import ChainBridge
from aris2.core.executor import ChainRunner
from aris2.logbus import LogBus
from aris2.models import Chain, Node, Task


class FakeBridge(ChainBridge):
    """内存版链存取，替掉 runtime。"""

    def __init__(self):
        self.chains = {}
        self.deleted: List[str] = []
        self.saves = 0

    def save_chain(self, chain: Chain) -> None:
        self.chains[chain.id] = copy.deepcopy(chain)
        self.saves += 1

    def delete_chain(self, chain_id: str) -> bool:
        self.deleted.append(chain_id)
        return self.chains.pop(chain_id, None) is not None

    def get_chain(self, chain_id: str) -> Optional[Chain]:
        return self.chains.get(chain_id)

    def list_chains(self) -> List[dict]:
        return [
            {"id": c.id, "name": c.name, "kind": c.kind, "enabled": c.enabled}
            for c in self.chains.values()
        ]


def node(nid: str, code: str = "pass", **kw: Any) -> Node:
    """造一个节点。``name`` 默认等于 id。"""
    d = {"id": nid, "name": kw.pop("name", nid), "code": code}
    d.update(kw)
    return Node.from_dict(d)


def task(tid: str, nodes: List[Node], **kw: Any) -> Task:
    d = {"id": tid, "name": kw.pop("name", tid), "nodes": [n.to_dict() for n in nodes]}
    d.update(kw)
    return Task.from_dict(d)


def chain(tasks: List[Task], validate: bool = True, **kw: Any) -> Chain:
    """造一条链。``validate=False`` 用来模拟「人工把文件改坏了」的情况。"""
    c = Chain(id=kw.pop("id", "chain-1"), name=kw.pop("name", "测试链"), tasks=tasks, **kw)
    if validate:
        c.validate()
    return c


def run(c: Chain, **kw: Any) -> Tuple[Any, FakeBridge, LogBus, ChainRunner, list]:
    """跑一条链，返回 ``(结果, 桥接, 日志总线, 执行器, 事件列表)``。"""
    bus = LogBus(level="debug")
    bridge = FakeBridge()
    bridge.save_chain(c)
    events: list = []
    kw.setdefault("emit_event", lambda name, data: events.append((name, data)))
    runner = ChainRunner(
        chain=c.snapshot(), bridge=bridge, logbus=bus, run_id="run-1", **kw
    )
    result = runner.run()
    return result, bridge, bus, runner, events


def msgs(bus: LogBus, level: Optional[str] = None) -> List[str]:
    """取所有日志消息。给了 ``level`` 只要该级别及以上。"""
    return [r.msg for r in bus.tail(n=100000, level=level)]


def node_statuses(result: Any) -> List[Tuple[str, str]]:
    """``[(节点名, 状态), ...]``，按执行顺序。"""
    return [(n.node_name, n.status) for t in result.tasks for n in t.nodes]


def set_stop_later(stop: threading.Event, delay: float) -> threading.Thread:
    """起一个 daemon 线程，``delay`` 秒后置位停止标志。"""
    def _setter() -> None:
        import time

        time.sleep(delay)
        stop.set()

    th = threading.Thread(target=_setter, daemon=True)
    th.start()
    return th
