"""任务链文件存取。

**文件名的意义只是「一条链一个文件」** —— 加载时只认文件内容里的 `id`，不认文件名。
规范化文件名是 `<chain_id>.json`，但人工改成的别的名字也能正常加载。

**为什么不用链名做文件名**：1.0 用链名，`store.py` 里因此长出一整套改名迁移逻辑
（`_migrate_renames` / `_migrate_task_renames`）。2.0 用 id 做文件名，改名就是改个字段。

删除一律走回收站（`Z:/Agent/AGENTS.md`）。
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import trash
from .errors import ChainNotFound, SchemaError, ValidationError
from .models import KIND_NORMAL, Chain, new_id, now_iso

#: 链文件后缀。`.tmp` 是原子保存的中间产物，扫目录时要跳过。
SUFFIX = ".json"

#: 同一个目录的「写 tmp + os.replace」必须串行 —— 否则两个线程同时保存同一条链时，
#: 一个还在写 tmp，另一个就 ``os.replace`` 撞上 ``[WinError 32] 另一个程序正在使用此文件``。
#: 锁按**目录**分（同一个 root 的多个 ``ChainStore`` 实例也共用一把），不影响别的目录。
_ROOT_LOCKS: Dict[str, threading.RLock] = {}
_ROOT_LOCKS_GUARD = threading.Lock()


def _root_lock(root: Path) -> threading.RLock:
    key = str(Path(root).resolve())
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _ROOT_LOCKS[key] = lock
        return lock


class ChainStore:
    """链文件目录的读写。"""

    def __init__(self, root: Path):
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def ensure(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ 路径

    def path_for(self, chain_id: str) -> Path:
        """规范化路径：`<root>/<chain_id>.json`。

        **纵深防御**：``Chain.validate()`` 已经挡住了能逃出目录的 id，这里再确认一次
        解析后的父目录确实是本目录 —— 万一有别的调用方绕过了 validate，不会把文件写到外面。
        """
        path = self._root / ("%s%s" % (chain_id, SUFFIX))
        try:
            if path.resolve().parent != self._root.resolve():
                raise SchemaError(
                    "链 id %r 会让文件落到任务链目录之外，已拒绝" % (chain_id,)
                )
        except OSError:
            pass  # 解析不了就按原路径走，后面的读写会自己报错
        return path

    def _iter_files(self) -> List[Path]:
        if not self._root.is_dir():
            return []
        out: List[Path] = []
        for p in sorted(self._root.iterdir()):
            if p.is_file() and p.suffix == SUFFIX and not p.name.endswith(".tmp"):
                out.append(p)
        return out

    def _find_path(self, chain_id: str) -> Optional[Path]:
        """按 id 找文件：先试规范化文件名，再扫内容。"""
        try:
            direct = self.path_for(chain_id)
        except SchemaError:
            return None  # 形状不对的 id 不可能对应本目录里的文件
        if direct.is_file():
            return direct
        for p in self._iter_files():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("id") == chain_id:
                return p
        return None

    # ------------------------------------------------------------------ 读

    def exists(self, chain_id: str) -> bool:
        return self._find_path(chain_id) is not None

    def load_path(self, path: Path) -> Chain:
        """读一个文件并校验。失败抛 SchemaError / ValidationError。"""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise SchemaError("读不了链文件 %s：%s" % (path, exc)) from exc
        if not text.strip():
            raise SchemaError("链文件是空的：%s" % path)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SchemaError("链文件 %s 不是合法 JSON：%s" % (path, exc)) from exc

        chain = Chain.from_dict(data, where="链文件 %s" % Path(path).name)
        try:
            chain.validate()
        except ValidationError as exc:
            raise ValidationError("%s（文件 %s）" % (exc, Path(path).name)) from exc
        return chain

    def load(self, chain_id: str) -> Chain:
        """按 id 读一条链。找不到抛 ChainNotFound。"""
        path = self._find_path(chain_id)
        if path is None:
            raise ChainNotFound(chain_id)
        return self.load_path(path)

    def load_all(self) -> Tuple[Dict[str, Chain], List[str]]:
        """扫整个目录。

        返回 `(chains, errors)`：**坏文件记一条错误后跳过，不让整个后端起不来**。
        `errors` 是给人看的中文消息。
        """
        chains: Dict[str, Chain] = {}
        errors: List[str] = []
        for path in self._iter_files():
            try:
                chain = self.load_path(path)
            except (SchemaError, ValidationError) as exc:
                errors.append(str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 —— 兜底：单个坏文件不能拖垮启动
                errors.append("链文件 %s 加载失败：%s: %s" % (path.name, type(exc).__name__, exc))
                continue
            if chain.id in chains:
                errors.append(
                    "链 id 重复：%s 同时出现在 %s 和 %s（只保留了先读到的那个）"
                    % (chain.id, chains[chain.id].label, path.name)
                )
                continue
            chains[chain.id] = chain
        return chains, errors

    # ------------------------------------------------------------------ 写

    def save(self, chain: Chain) -> Path:
        """原子保存。已有文件就写回原路径（保留人工起的文件名），否则用规范名。

        保存前会 `validate()` —— 不让把自相矛盾的链写进磁盘。

        **并发安全**：tmp 文件名带 pid + 随机后缀（不再固定 ``<chain_id>.json.tmp``），
        并且「写 tmp + os.replace」整段在本目录的写锁里完成 —— 两个线程同时保存
        同一条链也不会互相撞掉对方的 tmp 句柄。
        """
        chain.validate()
        chain.touch()
        self.ensure()

        target = self._find_path(chain.id) or self.path_for(chain.id)
        # tmp 名唯一化：pid + uuid4，避免并发保存同一条链共用一个 tmp 文件。
        tmp = target.with_name(
            "%s.%d.%s.tmp" % (target.name, os.getpid(), uuid.uuid4().hex)
        )
        payload = json.dumps(chain.to_dict(), ensure_ascii=False, indent=2) + "\n"
        with _root_lock(self._root):
            try:
                tmp.write_text(payload, encoding="utf-8")
                os.replace(tmp, target)
            except OSError as exc:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                raise SchemaError("写不了链文件 %s：%s" % (target, exc)) from exc
        return target

    def create(self, name: str, kind: str = KIND_NORMAL, **fields) -> Chain:
        """新建一条空链并落盘。返回带新 UUID 的链。

        `fields` 不能带 `id` —— id 只能在这里生成（doc/14 v0.2 决策 6）。
        """
        if "id" in fields:
            raise ValueError("create() 不接受 id：id 只能由程序生成")
        stamp = now_iso()
        chain = Chain(
            id=new_id(),
            name=name,
            kind=kind,
            created_at=stamp,
            updated_at=stamp,
            **fields,
        )
        self.save(chain)
        return chain

    # ------------------------------------------------------------------ 删

    def delete(self, chain_id: str, to_trash: bool = True) -> bool:
        """删一条链。

        默认送回收站。回收站失败时**不静默成功**：返回 False，由调用方决定怎么办
        （执行器会记 warn，临时链则留在原地 —— 宁可留着也不悄悄永久删）。

        这里**不抢** ``save()`` 那把目录写锁：``os.replace`` 是原子的，删和写撞在一起
        最多是「谁后到谁说了算」，不会出现半个文件。真正要防的「删了又被收尾写回来」
        由 ``Runtime.apply_after_run`` 处理（链不在缓存 / 磁盘上了就直接跳过）。
        """
        path = self._find_path(chain_id)
        if path is None:
            return False
        if to_trash:
            if trash.trash_ok(str(path)):
                return not path.exists()
            return False
        try:
            path.unlink()
        except OSError:
            return False
        return True

    # ------------------------------------------------------------------ 变更检测

    def scan_signature(self) -> tuple:
        """目录指纹：`(文件名, mtime_ns, size)` 排序后的元组。

        调度器每 3 秒算一次，和上次比 —— 变了才重新 `load_all()`。
        比对的是 mtime + size，不读文件内容，所以很便宜。
        """
        items: List[Tuple[str, int, int]] = []
        for path in self._iter_files():
            try:
                st = path.stat()
            except OSError:
                continue
            items.append((path.name, st.st_mtime_ns, st.st_size))
        items.sort()
        return tuple(items)
