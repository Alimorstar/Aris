"""节点可用的链自修改 API（doc/14 v0.3 的「运行时自我修改任务链」）。

这是 2.0 最重要的新能力之一。节点可以在运行过程中：

- 改任务链（``update``）
- 复制一份临时链并定好起始时间（``clone_as_temp``）
- 设置下次运行时间（``set_next_run``）
- 删别的链（``delete``）/ 标记清自己正在跑的这条（``delete_self``）

## 内存快照 vs 磁盘（关键语义）

- 链一开始跑就用**内存快照**，磁盘上被改被删，**本次运行照跑完**。
- 所以 ``update`` / ``delete`` 改的是**磁盘**，只影响**还没开始的链**。
- 节点要清**自己正在跑的这条** → ``delete_self()`` 只打标记，
  由执行器在运行结束后统一清（避免「自己删自己」时序问题）。

## 两个典型场景

**识别到维护 → 自我复制并延后**::

    chain.clone_as_temp(next_run="2026-12-05T10:00:00")

**条件满足才排下一次**::

    if 领完奖励 and 游戏已关闭:
        chain.set_next_run(当前时间 + 20 小时)
    # 条件不满足就不排 —— 1.0 的「完成后固定间隔」做不到这个

## 桥接

本模块不直接碰文件系统 —— 通过 ``bridge`` 回调交给 runtime / store。
这样 core 不会反向依赖 runtime，也方便自测用假桥接。
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from ..errors import ValidationError
from ..models import (
    KIND_TEMP,
    MODE_MANUAL,
    MODE_ONCE,
    Chain,
    Schedule,
    Task,
    iso_to_ts,
    new_id,
    now_iso,
    ts_to_iso,
)

#: ``chain.update()`` 允许改的字段。别的一律报错，避免「以为改了其实没改」。
UPDATABLE_FIELDS = ("name", "enabled", "schedule", "next_run", "tasks")


class ChainBridge:
    """core 需要的链存取能力。runtime 实现它；自测用假实现。

    用普通类而不是 ``Protocol``，是为了让自测能直接继承覆盖。
    """

    def save_chain(self, chain: Chain) -> None:
        raise NotImplementedError

    def delete_chain(self, chain_id: str) -> bool:
        raise NotImplementedError

    def get_chain(self, chain_id: str) -> Optional[Chain]:
        raise NotImplementedError

    def patch_chain(self, chain_id: str, mutator: Any) -> Optional[Chain]:
        """读 → 改 → 写，**必须原子**。runtime 覆盖成锁内版本；自测的假桥接用这个默认实现。

        ``mutator(chain)`` 返回 ``False`` 表示「不用改」，不写盘；链不在了返回 ``None``。
        """
        chain = self.get_chain(chain_id)
        if chain is None:
            return None
        if mutator(chain) is False:
            return chain
        self.save_chain(chain)
        return chain

    def list_chains(self) -> List[Dict[str, Any]]:
        raise NotImplementedError


class ChainApi:
    """注入到节点里的 ``chain`` 对象。"""

    def __init__(
        self,
        bridge: ChainBridge,
        snapshot: Chain,
        state: Dict[str, Any],
    ):
        self._bridge = bridge
        self._snapshot = snapshot
        #: 执行器共享的可写状态：``requested_next_run`` / ``self_delete``
        self._state = state

    # ------------------------------------------------------------------ 改

    def update(self, **fields: Any) -> Dict[str, Any]:
        """改当前链的**磁盘文件**。本次运行不受影响（用内存快照）。

        允许的字段见 ``UPDATABLE_FIELDS``。未知字段直接报错 ——
        静默忽略会让人以为改成功了。

        **走 ``bridge.patch_chain()``（锁内原子读改写）**，不是在快照上改完再整份写回：
        后者会把「读盘之后、写盘之前」别人保存的内容（前端存盘、外部编辑器、调度器）
        整份静默回滚 —— 外部审查复现过。
        """
        unknown = [k for k in fields if k not in UPDATABLE_FIELDS]
        if unknown:
            raise ValueError(
                "chain.update() 不认识这些字段：%s（可改：%s）"
                % (", ".join(sorted(unknown)), ", ".join(UPDATABLE_FIELDS))
            )

        def _apply(chain: Chain) -> None:
            if "name" in fields:
                chain.name = str(fields["name"])
            if "enabled" in fields:
                if not isinstance(fields["enabled"], bool):
                    raise ValueError("chain.update(enabled=...) 应该是布尔值")
                chain.enabled = fields["enabled"]
            if "next_run" in fields:
                value = fields["next_run"]
                chain.next_run = None if value is None else ts_to_iso(iso_to_ts(str(value)))
            if "schedule" in fields:
                chain.schedule = Schedule.from_dict(
                    fields["schedule"], "chain.update(schedule)"
                )
            if "tasks" in fields:
                raw = fields["tasks"]
                if not isinstance(raw, list):
                    raise ValueError("chain.update(tasks=...) 应该是数组")
                chain.tasks = [
                    Task.from_dict(t, "chain.update(tasks[%d])" % i)
                    for i, t in enumerate(raw)
                ]

        patched = self._bridge.patch_chain(self._snapshot.id, _apply)
        if patched is None:
            raise ValidationError(
                "链 %s 在磁盘上已经不存在了，无法 update（本次运行仍按内存快照继续）"
                % self._snapshot.label
            )
        return {"id": patched.id, "name": patched.name, "next_run": patched.next_run}

    def set_next_run(self, at: Any) -> str:
        """设置下次运行时间。

        ``at`` 可以是 ISO 字符串（``"2026-12-05T10:00:00"``）或 ``datetime`` / 时间戳。
        传 ``None`` 表示「不排下次」（条件不满足时用）。

        会同时写磁盘并记到本次运行的结果里 —— 调度器算 next_run 时优先用它。
        """
        if at is None:
            iso = None
        elif isinstance(at, (int, float)) and not isinstance(at, bool):
            iso = ts_to_iso(float(at))
        elif hasattr(at, "timestamp"):
            iso = ts_to_iso(float(at.timestamp()))
        else:
            iso = ts_to_iso(iso_to_ts(str(at)))

        def _apply(chain: Chain) -> None:
            chain.next_run = iso

        # 写成功（包括已有同值无需重写）后，才让收尾尊重这次排期。
        if self._bridge.patch_chain(self._snapshot.id, _apply) is not None:
            self._state["requested_next_run"] = iso
        return iso or ""

    # ------------------------------------------------------------------ 临时链

    def clone_as_temp(self, name: Optional[str] = None, next_run: Any = None) -> str:
        """复制一份**临时链**并落盘，返回新链的 id。

        - 新链有**独立 UUID**、``kind="temp"``；
        - 和正常链**同目录、同格式**（doc/14 v0.4 决策 8）；
        - 临时链**运行成功后由执行器清除，失败留存**；
        - 给了 ``next_run`` 就把 schedule 设成 ``once``，跑完不再排；
        - **不给 ``next_run`` 就把 schedule 设成 ``manual``** —— 否则复制出来的
          「不定时间」临时链会继承原链的 schedule（比如 ``daily 08:00``），
          后端一重启 ``Runtime.start`` 的 ``ensure_next_run`` 就给它算一个 next_run
          写回磁盘，临时链自己排上日程、失败留存的越堆越多。
        """
        clone = copy.deepcopy(self._snapshot)
        clone.id = new_id()
        clone.kind = KIND_TEMP
        clone.name = name or ("%s（临时）" % self._snapshot.name)
        stamp = now_iso()
        clone.created_at = stamp
        clone.updated_at = stamp
        # 新链的修订号从 0 开始（落盘时 touch() 会加到 1）
        clone.rev = 0
        # 复制出来的链不该继承「正在跑」的状态
        clone.enabled = True

        if next_run is None:
            clone.next_run = None
            clone.schedule = Schedule(mode=MODE_MANUAL)
        else:
            iso = ts_to_iso(iso_to_ts(str(next_run)))
            clone.next_run = iso
            clone.schedule = Schedule(mode=MODE_ONCE, at=iso)

        self._bridge.save_chain(clone)
        return clone.id

    # ------------------------------------------------------------------ 删

    def delete(self, chain_id: str) -> bool:
        """删**别的**链（直接删文件，走回收站）。

        要清自己正在跑的这条请用 ``delete_self()``。
        """
        if chain_id == self._snapshot.id:
            self.delete_self()
            return True
        return bool(self._bridge.delete_chain(chain_id))

    def delete_self(self) -> None:
        """标记「运行结束后清掉当前这条链」。

        不立刻删 —— 本次运行还在用内存快照，删文件不影响它；
        由执行器在运行结束后统一清（doc/14 v0.5 决策 30）。
        """
        self._state["self_delete"] = True

    # ------------------------------------------------------------------ 查

    def list(self) -> List[Dict[str, Any]]:
        """列出所有链（正常链 + 临时链）。"""
        return list(self._bridge.list_chains())

    def get(self, chain_id: Optional[str] = None) -> Dict[str, Any]:
        """看某条链的结构。不给 id 就是当前这条（内存快照）。"""
        if chain_id is None:
            return self._snapshot.to_dict()
        chain = self._bridge.get_chain(chain_id)
        if chain is None:
            raise ValidationError("找不到任务链：%s" % chain_id)
        return chain.to_dict()

    @property
    def id(self) -> str:
        return self._snapshot.id

    @property
    def is_temp(self) -> bool:
        return self._snapshot.is_temp
