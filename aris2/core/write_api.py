"""链的「写」能力（后半）：``Runtime`` 的写命令。

拆成 mixin 而不是塞进 ``runtime.py``：那个文件已经 30 KB，再加写命令就过 32 KB 提醒线
（doc/16 1.1）。命令表 ``_COMMANDS`` 仍然挂在 ``Runtime`` 上，``tools/docs_check.py``
照样查得到。

## 五条写命令

| 命令 | 干什么 |
| --- | --- |
| ``create_chain`` | 新建。空 id 由后端补；id 已存在报 ``chain_exists`` |
| ``update_chain`` | 整份 JSON 覆盖保存。可带 ``expected_rev`` / ``expected_updated_at`` 做乐观锁 |
| ``delete_chain`` | 走回收站。正在跑也允许删（本次运行用内存快照） |
| ``validate_chain`` | 深度校验，**不写盘**，给编辑器即时反馈 |
| ``check_code`` | 单段代码语法检查（节点 / 链 preamble / 任务 preamble） |

## 三条规矩

1. **整份提交**。链的每个对象都带 ``_extra``（未知键保留），前端只拿表单字段拼 JSON
   会把用户手写的键和未来字段全抹掉 —— 所以 ``update_chain`` 收的是**整份链**。
2. **结构错拦，语法错不拦**。结构错（跳转指向不存在的节点、id 重复）存进去就是坏链，
   加载时整条链会被跳过，必须拦；节点语法错执行器是容错的，存草稿不该被拦，
   但会在返回值的 ``validation`` 里报出来。
3. **改的是磁盘，不是正在跑的那次**。运行中的链用内存快照，改了只影响下次运行。

## 校验只保留一份在后端

``validate_chain`` / ``create_chain`` / ``update_chain`` 的返回值里都带
``validation``，内容来自 :func:`aris2.core.authoring.inspect_chain`。
前端**不要**自己再实现一套校验 —— 两套必然漂移。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any, Dict, List, Optional

from ..errors import ChainNotFound, CommandError, SchemaError, ValidationError
from ..models import MODE_MANUAL, Chain
from . import authoring
from .scheduler import compute_next_run


def _serialized(chain: Chain) -> str:
    return json.dumps(chain.to_dict(), sort_keys=True)


def _digest(chain: Chain) -> str:
    """一条链的全内容摘要（含未知字段，不依赖字典顺序）。"""
    return hashlib.sha1(_serialized(chain).encode("ascii")).hexdigest()


_patch_context = threading.local()

#: 会改磁盘的命令。``ipc.allow_write=false`` 时一律拒绝（只读模式）。
WRITE_COMMANDS = frozenset({"create_chain", "update_chain", "delete_chain"})

#: 参数名和别的命令撞了类型时按命令覆盖。
#: ``chain`` 在 ``tail_log`` 里是字符串（链名），在写命令里是整份 JSON 对象。
ARG_TYPES_BY_CMD: Dict[str, Dict[str, type]] = {
    "create_chain": {"chain": dict},
    "update_chain": {"chain": dict, "expected_updated_at": str, "expected_rev": int},
    "validate_chain": {"chain": dict},
    "check_code": {"code": str, "kind": str, "label": str},
}


class WriteCommandsMixin:
    """``Runtime`` 的写命令部分。

    依赖宿主（``Runtime``）提供：``store`` / ``config`` / ``logbus`` / ``scheduler`` /
    ``_lock`` / ``_chain_io_lock`` / ``_chains`` / ``_sig`` / ``_runs`` /
    ``emit_event`` / ``get_chain`` / ``delete_chain`` / ``_resolve_chain``。
    """

    # ------------------------------------------------------------------ 内部

    def _save_locked(self, chain: Chain) -> None:
        """写盘并换缓存。**调用方必须已经持有 ``_chain_io_lock``。**

        写成功才更新缓存 —— 失败时内存和磁盘必须一致，否则目录指纹没变、
        ``refresh_chains`` 永远不会重载，坏链会一直留在内存里。
        """
        before = self.store.scan_signature()
        path = self.store.save(chain)
        after = self.store.scan_signature()
        with self._lock:
            self._chains[chain.id] = chain.snapshot()
            # 仅当写入前目录已同步、其他文件未变，才沿用快速路径。
            unchanged = tuple(item for item in before if item[0] != path.name) == tuple(
                item for item in after if item[0] != path.name)
            self._sig = after if self._sig == before and unchanged else None
        self._content_sig[chain.id] = _digest(chain)

    def _notify_chains_changed(self, reason: str, chain: Optional[Chain] = None,
                               chain_id: Optional[str] = None,
                               changed: Optional[List[str]] = None) -> None:
        """推 ``chains_changed`` 事件。**必须在释放 ``_chain_io_lock`` 之后调** ——
        订阅者再慢也不该把链文件 IO 堵住。

        带 ``rev`` / ``updated_at``：前端靠它判断「这条事件是不是我自己刚存的那次」，
        不用重新拉一遍。``changed`` 只在 ``rescan`` 时给（外部改动的链 id 列表）。
        """
        data: Dict[str, Any] = {
            "reason": reason,
            "chain_id": chain.id if chain is not None else chain_id,
            "ts": time.time(),
        }
        if chain is not None:
            data["rev"] = chain.rev
            data["updated_at"] = chain.updated_at
        if changed:
            data["changed"] = list(changed)
        self.emit_event("chains_changed", data)

    def _writes_allowed(self) -> bool:
        """写命令放不放行。**类型写坏时按只读处理（fail-closed）**。

        ``Config._sanitize`` 会把类型不对的值回退成默认值 ``True``，对安全开关来说那是
        fail-open —— 所以这里查 ``config.reverted``：``ipc`` 或开关本身被回退过，
        就当只读，并记一条 warn。
        """
        if {"ipc", "ipc.allow_write"}.intersection(getattr(self.config, "reverted", ())):
            if not getattr(self, "_allow_write_warned", False):
                self._allow_write_warned = True
                self.logbus.warn(
                    "ipc 或 ipc.allow_write 的类型不对，已被回退成默认值 —— "
                    "按只读处理（不放行写命令），请把它改回 true / false"
                )
            return False
        value = self.config.get("ipc.allow_write", True)
        return value if isinstance(value, bool) else False

    def _check_not_mutating(self) -> None:
        if getattr(_patch_context, "active", False):
            raise RuntimeError("patch_chain mutator 不得调用 Runtime 链写入口")

    def patch_chain(self, chain_id: str, mutator: Any) -> Optional[Chain]:
        """**锁内原子读改写**：读磁盘 → ``mutator(chain)`` → 写盘 → 换缓存。

        「锁外读一份快照 → 改 → 整份写回」会把别人在这中间保存的内容**静默回滚**
        （调度器收尾、节点 ``chain.update()`` / ``set_next_run()`` 都踩过）。
        所有「只想改一两个字段」的路径都必须走这里。

        - ``mutator`` 返回 ``False`` = 「不用改」，不写盘（避免 ``rev`` 无谓 +1）；
        - 链在磁盘上已经不在了 → 返回 ``None``，什么都不写；
        - ``mutator`` 抛异常 → 原样抛出，磁盘和缓存都不动。
        - mutator 只改传入的链，不得重入 Runtime 链写入口或等待其他写线程。
        """
        self._check_not_mutating()
        with self._chain_io_lock:
            try:
                chain = self.store.load(chain_id)
            except ChainNotFound:
                return None
            before = _serialized(chain)
            authority = chain.id, chain.rev, chain.created_at, chain.schema
            _patch_context.active = True
            try:
                decision = mutator(chain)
            finally:
                _patch_context.active = False
            chain.id, chain.rev, chain.created_at, chain.schema = authority
            if decision is False or _serialized(chain) == before:
                return chain
            self._save_locked(chain)
        # 锁外推事件
        self._notify_chains_changed("save", chain=chain)
        return chain

    @staticmethod
    def _build_chain(data: Any) -> Chain:
        """JSON → 校验过的 ``Chain``。结构错抛 ``CommandError("invalid_chain")``。

        剥掉 ``running``：那是 ``get_chain`` 顺手塞进返回值的**传输字段**，前端按
        「整份提交」把它原样提交回来，就会被当成未知键写进链文件（``_extra``）。
        """
        if isinstance(data, dict) and "running" in data:
            data = {k: v for k, v in data.items() if k != "running"}
        try:
            obj = Chain.from_dict(data, "chain")
            obj.validate()
        except (SchemaError, ValidationError) as exc:
            raise CommandError("invalid_chain", str(exc)) from exc
        return obj

    @staticmethod
    def _apply_next_run_rule(current: Chain, new: Chain) -> None:
        """schedule 变了、而调用方没动 ``next_run`` → 按新 schedule 重算。

        调用方显式给了不一样的 ``next_run`` 就尊重它（和节点里 ``chain.set_next_run()``
        「条件不满足就不排」是同一个道理）。
        """
        if current.schedule.to_dict() == new.schedule.to_dict():
            return
        if new.next_run != current.next_run:
            return
        new.next_run = compute_next_run(new.schedule, time.time())

    @staticmethod
    def _check_expected(current: Chain, expected_updated_at: Optional[str],
                        expected_rev: Optional[int]) -> None:
        """乐观锁：给了什么就比什么，对不上回 ``conflict``。

        ``expected_rev`` 比 ``expected_updated_at`` 可靠 —— 后者只到秒，
        同一秒内的两次保存撞不出来。两个都给就都要对得上。
        """
        if expected_rev is not None and int(current.rev) != int(expected_rev):
            raise CommandError(
                "conflict",
                "链 %s 在你编辑期间被改过了（磁盘上 rev=%d，你手里是 rev=%d）"
                " —— 先重新 get_chain 再改，别覆盖别人的修改"
                % (current.label, current.rev, expected_rev),
            )
        if expected_updated_at and current.updated_at != expected_updated_at:
            raise CommandError(
                "conflict",
                "链 %s 在你编辑期间被改过了（磁盘上 updated_at=%s，你手里是 %s）"
                " —— 先重新 get_chain 再改，别覆盖别人的修改"
                % (current.label, current.updated_at, expected_updated_at),
            )

    # ------------------------------------------------------------------ 命令

    def _cmd_create_chain(self, chain: dict) -> dict:
        self._check_not_mutating()
        data = authoring.fill_ids(chain)
        obj = self._build_chain(data)
        obj.rev = 0  # 新链的修订号从 0 开始，落盘时 touch() 加到 1
        with self._chain_io_lock:
            if self.store.conflicts_with_new_id(obj.id):
                raise CommandError(
                    "chain_exists",
                    "已经有一条 id 为 %s 的链了 —— 新建时别复用已有 id（留空让后端生成）"
                    % obj.id,
                )
            # 非 manual 又没给 next_run：现在就补一个，否则要等后端重启才排得上。
            if obj.next_run is None and obj.schedule.mode != MODE_MANUAL:
                obj.next_run = compute_next_run(obj.schedule, time.time())
            try:
                self._save_locked(obj)
            except SchemaError as exc:
                # 落盘失败是 IO 问题（磁盘满 / 被占用 / id 形状的兜底拦截），不是「链不合法」
                raise CommandError("save_failed", "写不进链文件：%s" % exc) from exc
        report = authoring.inspect_chain(obj.to_dict())
        self._notify_chains_changed("create", chain=obj)
        self.logbus.info("新建链 %s（%s）" % (obj.label, obj.id), chain_id=obj.id)
        return {"chain": obj.to_dict(), "validation": report, "running": None}

    def _cmd_update_chain(self, chain: dict, expected_updated_at: Optional[str] = None,
                          expected_rev: Optional[int] = None) -> dict:
        self._check_not_mutating()
        # **先看原始入参**有没有 id：fill_ids 会把空 id 补成新的，
        # 补完再查就永远查不出「没给 id」，会一路走到 chain_not_found，误导人。
        raw_id = chain.get("id") if isinstance(chain, dict) else None
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise CommandError("bad_args", "update_chain 的 chain.id 不能为空（要改哪条链？）")
        data = authoring.fill_ids(chain)
        obj = self._build_chain(data)

        with self._chain_io_lock:
            # 从**磁盘**读当前版本：缓存可能还没看到别人的改动，乐观锁必须以磁盘为准。
            try:
                current = self.store.load(obj.id)
            except ChainNotFound as exc:
                raise CommandError("chain_not_found", "找不到任务链：%s" % obj.id) from exc
            except (SchemaError, ValidationError) as exc:
                raise CommandError(
                    "invalid_chain", "磁盘上这条链本身已经读不出来：%s" % exc
                ) from exc
            self._check_expected(current, expected_updated_at, expected_rev)
            self._apply_next_run_rule(current, obj)
            # **服务端权威字段**：rev / created_at / schema 以磁盘为准。
            # 客户端提交的 rev 只用来做乐观锁比对，绝不能决定落盘后的值 ——
            # 否则不带 rev 就把修订号打回 1、带上 9999 就跳到 10000，乐观锁形同虚设。
            obj.rev = current.rev
            obj.created_at = current.created_at
            obj.schema = current.schema
            try:
                self._save_locked(obj)
            except SchemaError as exc:
                # 落盘失败是 IO 问题（磁盘满 / 被占用 / id 形状的兜底拦截），不是「链不合法」
                raise CommandError("save_failed", "写不进链文件：%s" % exc) from exc

        report = authoring.inspect_chain(obj.to_dict())
        with self._lock:
            handle = self._runs.get(obj.id)
        self._notify_chains_changed("update", chain=obj)
        self.logbus.info(
            "已保存链 %s（%s）%s"
            % (obj.label, obj.id, "；它正在运行，改动下次生效" if handle else ""),
            chain_id=obj.id,
        )
        return {
            "chain": obj.to_dict(),
            "validation": report,
            "running": handle.to_dict() if handle else None,
        }

    def _cmd_delete_chain(self, key: str) -> dict:
        self._check_not_mutating()
        target = self._resolve_chain(key)
        with self._lock:
            running = target.id in self._runs
        if not self.delete_chain(target.id):
            with self._chain_io_lock:
                if self.store.exists(target.id):
                    raise CommandError(
                        "delete_failed",
                        "删不掉链 %s：文件仍在（不会静默永久删除）" % target.label,
                    )
                # 已被外部删除：在同一 I/O 临界区确认和清理，不能抹掉后来创建的缓存。
                with self._lock:
                    self._chains.pop(target.id, None)
                    self._sig = None
                self._content_sig.pop(target.id, None)
            self._notify_chains_changed("delete", chain_id=target.id)
        self.logbus.info(
            "已删除链 %s（%s）%s"
            % (target.label, target.id, "；它正在运行，本次运行照跑完" if running else ""),
            chain_id=target.id,
        )
        return {"deleted": True, "chain_id": target.id, "running": running}

    def _cmd_validate_chain(self, chain: dict) -> dict:
        """深度校验一份链 JSON。**不写盘、不抛异常**，问题全在返回值里。"""
        return authoring.inspect_chain(chain)

    def _cmd_check_code(self, code: str, kind: str = "node", label: str = "") -> dict:
        try:
            problem = authoring.check_code(code, kind, label)
        except ValueError as exc:
            raise CommandError("bad_args", str(exc)) from exc
        return {"ok": problem is None, "error": problem}


__all__ = ["WriteCommandsMixin", "WRITE_COMMANDS", "ARG_TYPES_BY_CMD"]
