"""数据模型：任务链 → 任务（区域）→ 节点。

schema v1 的形状：

```json
{
  "schema": 1,
  "id": "<chain-uuid>",
  "name": "链名",
  "kind": "normal",
  "enabled": true,
  "schedule": {"mode": "manual", "times": [], "every_hours": 0, "at": null},
  "next_run": null,
  "created_at": "2026-12-04T22:00:00",
  "updated_at": "2026-12-04T22:00:00",
  "rev": 3,
  "tasks": [
    {
      "id": "<task-uuid>",
      "name": "任务名",
      "retry": 0,
      "enabled": true,
      "nodes": [
        {
          "id": "<node-uuid>",
          "name": "节点名",
          "code": "print('hi')",
          "next": null,
          "on_error": null,
          "expose": false,
          "on_fail": "next",
          "max_visits": 100,
          "enabled": true
        }
      ]
    }
  ]
}
```

**约定**：
  - 跳转按 **节点 id** 引用（不用名字，改名不断链）。允许环。
  - **未知键保留**：每个 dataclass 带 `_extra`，`from_dict` 收进去、`to_dict` 写回去。
    这样「字段只增不删」才成立（doc/16 1.1）。
  - **链文件名用 `<chain_id>.json`，不用链名** —— 改名不迁移文件。
    1.0 在改名迁移上吃过大亏（`store.py` 里有一整套 `_migrate_renames`）。
  - 节点 id 在**整条链内唯一**（不只是任务内），这样日志和运行记录按 node_id 查不会歧义。
"""

from __future__ import annotations

import copy
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from .errors import ChainNotFound, NodeNotFound, SchemaError, TaskNotFound, ValidationError
from .version import SCHEMA_VERSION

# --------------------------------------------------------------------------- 常量

KIND_NORMAL = "normal"
KIND_TEMP = "temp"
KINDS = (KIND_NORMAL, KIND_TEMP)

MODE_MANUAL = "manual"
MODE_DAILY = "daily"
MODE_INTERVAL = "interval"
MODE_ONCE = "once"
MODES = (MODE_MANUAL, MODE_DAILY, MODE_INTERVAL, MODE_ONCE)

#: 节点失败后的行为：next = 普通失败（按顺序试下一个节点）；task = 完全失败（跳下一个任务）
FAIL_NEXT = "next"
FAIL_TASK = "task"
FAIL_MODES = (FAIL_NEXT, FAIL_TASK)

DEFAULT_MAX_VISITS = 100

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


# --------------------------------------------------------------------------- 小工具

def new_id() -> str:
    """生成一个新 UUID。**只应在创建时调用**，不要用它「修复」已有 id。"""
    return str(uuid.uuid4())


def now_ts() -> float:
    return time.time()


def ts_to_iso(ts: float) -> str:
    """时间戳 → 本地时间 ISO 字符串（秒级）。"""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


def now_iso() -> str:
    return ts_to_iso(now_ts())


def iso_to_ts(text: str) -> float:
    """ISO 字符串 → 时间戳。解析不了抛 `ValidationError`。

    ``OSError`` / ``OverflowError`` 也要接住：Windows 上 ``datetime.fromisoformat``
    对「本地时区里不存在的时刻」（比如 1969-01-01T00:00:00 在 UTC+8）调 ``timestamp()``
    会抛 ``OSError``，让它逃出去会把「链不合法」变成「后端内部出错」。
    """
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError, OSError, OverflowError) as exc:
        raise ValidationError("时间格式不对：%r（应该像 2026-12-05T10:00:00）" % (text,)) from exc


#: 链 id 会直接拼成文件名（``<chains 目录>/<id>.json``），所以必须挡住能逃出目录的写法。
#: 不做严格白名单（测试和手工文件里出现过中文 id），只禁「能改变路径」的东西。
_ID_BAD_CHARS = re.compile(r'[\x00-\x1f/\\:*?"<>|]')


def check_id_shape(value: str, where: str) -> None:
    """链 id 的形状检查。不合法抛 :class:`ValidationError`。

    挡住：路径分隔符、盘符冒号、通配符、控制字符、``..``、首尾空白 / 结尾点
    （Windows 会把结尾的点悄悄吃掉，文件名和 id 就对不上了）。
    """
    if not value or not value.strip():
        raise ValidationError("%s 的 id 为空" % where)
    if len(value) > 128:
        raise ValidationError("%s 的 id 太长（%d 字符，上限 128）" % (where, len(value)))
    if _ID_BAD_CHARS.search(value):
        raise ValidationError(
            "%s 的 id %r 含有不能用的字符（/ \\ : * ? \" < > | 或控制字符）"
            " —— id 会拼成文件名，这样能写到任务链目录外面" % (where, value)
        )
    if value in (".", "..") or ".." in value:
        raise ValidationError("%s 的 id %r 含有 ..，会逃出任务链目录" % (where, value))
    if value != value.strip() or value.endswith("."):
        raise ValidationError("%s 的 id %r 首尾有空白或以点结尾（Windows 会悄悄改掉文件名）"
                              % (where, value))
    stem = value.split(".", 1)[0].rstrip(" ").upper()
    if stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} or (
        len(stem) == 4 and stem[:3] in {"COM", "LPT"} and stem[3] in "123456789¹²³"
    ):
        raise ValidationError("%s 的 id %r 使用了 Windows 设备保留名" % (where, value))


def _get_str(d: dict, key: str, where: str, default: Optional[str] = None,
             required: bool = False) -> Optional[str]:
    if key not in d or d[key] is None:
        if required:
            raise SchemaError("%s 缺少字段 %s" % (where, key))
        return default
    value = d[key]
    if not isinstance(value, str):
        raise SchemaError("%s 的 %s 应该是字符串，实际是 %s" % (where, key, type(value).__name__))
    return value


def _get_bool(d: dict, key: str, where: str, default: bool = False) -> bool:
    if key not in d or d[key] is None:
        return default
    value = d[key]
    if not isinstance(value, bool):
        raise SchemaError("%s 的 %s 应该是布尔值，实际是 %s" % (where, key, type(value).__name__))
    return value


def _get_int(d: dict, key: str, where: str, default: int = 0) -> int:
    if key not in d or d[key] is None:
        return default
    value = d[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SchemaError("%s 的 %s 应该是整数，实际是 %s" % (where, key, type(value).__name__))
    return value


def _get_num(d: dict, key: str, where: str, default: float = 0.0) -> float:
    if key not in d or d[key] is None:
        return default
    value = d[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SchemaError("%s 的 %s 应该是数字，实际是 %s" % (where, key, type(value).__name__))
    return float(value)


def _get_list(d: dict, key: str, where: str) -> list:
    if key not in d or d[key] is None:
        return []
    value = d[key]
    if not isinstance(value, list):
        raise SchemaError("%s 的 %s 应该是数组，实际是 %s" % (where, key, type(value).__name__))
    return value


def _extra_of(d: dict, known: set) -> Dict[str, Any]:
    """收集未知键，保留到 `_extra`，保证「字段只增不删」。"""
    return {k: v for k, v in d.items() if k not in known}


def _merge_extra(base: dict, extra: Dict[str, Any]) -> dict:
    """先写未知键，再用已知键覆盖（已知键优先）。"""
    out = dict(extra)
    out.update(base)
    return out


# --------------------------------------------------------------------------- Node

_NODE_KEYS = {
    "id", "name", "code", "next", "on_error", "expose", "on_fail", "max_visits", "enabled",
}


@dataclass
class Node:
    """一个节点 = 一段 Python 代码。

    `next` / `on_error` 都填**节点 id**；为空表示按列表顺序走。
    """

    id: str
    name: str
    code: str = ""
    next: Optional[str] = None
    on_error: Optional[str] = None
    #: 是否允许在控制台里「从这个节点开始运行」
    expose: bool = False
    #: 失败后的行为，见 FAIL_MODES
    on_fail: str = FAIL_NEXT
    #: 最多走几趟（允许环，靠这个兜底）
    max_visits: int = DEFAULT_MAX_VISITS
    enabled: bool = True
    _extra: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    # ------------------------------------------------------------------ 序列化

    @classmethod
    def from_dict(cls, d: dict, where: str = "节点") -> "Node":
        if not isinstance(d, dict):
            raise SchemaError("%s 应该是对象，实际是 %s" % (where, type(d).__name__))
        return cls(
            id=_get_str(d, "id", where, required=True) or "",
            name=_get_str(d, "name", where, default="") or "",
            code=_get_str(d, "code", where, default="") or "",
            next=_get_str(d, "next", where),
            on_error=_get_str(d, "on_error", where),
            expose=_get_bool(d, "expose", where),
            on_fail=_get_str(d, "on_fail", where, default=FAIL_NEXT) or FAIL_NEXT,
            max_visits=_get_int(d, "max_visits", where, DEFAULT_MAX_VISITS),
            enabled=_get_bool(d, "enabled", where, True),
            _extra=_extra_of(d, _NODE_KEYS),
        )

    def to_dict(self) -> dict:
        base = {
            "id": self.id,
            "name": self.name,
            "code": self.code,
            "next": self.next,
            "on_error": self.on_error,
            "expose": self.expose,
            "on_fail": self.on_fail,
            "max_visits": self.max_visits,
            "enabled": self.enabled,
        }
        return _merge_extra(base, self._extra)

    # ------------------------------------------------------------------ 校验

    def validate(self, where: str) -> None:
        if not self.id:
            raise ValidationError("%s 的 id 为空" % where)
        if self.on_fail not in FAIL_MODES:
            raise ValidationError(
                "%s（%s）的 on_fail 只能是 %s，实际是 %r"
                % (where, self.id, "/".join(FAIL_MODES), self.on_fail)
            )
        if self.max_visits < 1:
            raise ValidationError(
                "%s（%s）的 max_visits 必须 ≥ 1，实际是 %d" % (where, self.id, self.max_visits)
            )
        # 自跳（next / on_error 指向自己）**允许** —— doc/15 §5.4 的「等待 + 重试循环」
        # 就是 on_error 跳回自己。环靠 max_visits 兜底。

    @property
    def label(self) -> str:
        """给人看的名字：优先 name，没有就退回 id。"""
        return self.name or self.id


# --------------------------------------------------------------------------- Task

_TASK_KEYS = {"id", "name", "nodes", "retry", "enabled", "preamble"}


@dataclass
class Task:
    """一个任务 = 一个区域 = 一个**一级函数**。

    区域里放节点（节点 = 嵌在任务函数里的**二级函数**），**不再套区域**（doc/14 v0.2 决策 7）。

    ``preamble`` 是**任务体的开头部分**：在节点函数定义之前执行。
    在这里 ``import`` 的库、声明的变量，任务里的所有节点都能直接用（闭包）；
    节点想改它们用 ``nonlocal``。
    """

    id: str
    name: str
    nodes: List[Node] = field(default_factory=list)
    #: 任务级代码（任务函数的函数体开头，节点定义之前）。空 = 没有。
    preamble: str = ""
    retry: int = 0
    enabled: bool = True
    _extra: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    # ------------------------------------------------------------------ 序列化

    @classmethod
    def from_dict(cls, d: dict, where: str = "任务") -> "Task":
        if not isinstance(d, dict):
            raise SchemaError("%s 应该是对象，实际是 %s" % (where, type(d).__name__))
        raw_nodes = _get_list(d, "nodes", where)
        nodes = [
            Node.from_dict(n, "%s[%d]" % (where, i))
            for i, n in enumerate(raw_nodes)
        ]
        return cls(
            id=_get_str(d, "id", where, required=True) or "",
            name=_get_str(d, "name", where, default="") or "",
            nodes=nodes,
            preamble=_get_str(d, "preamble", where, default="") or "",
            retry=_get_int(d, "retry", where, 0),
            enabled=_get_bool(d, "enabled", where, True),
            _extra=_extra_of(d, _TASK_KEYS),
        )

    def to_dict(self) -> dict:
        base = {
            "id": self.id,
            "name": self.name,
            "preamble": self.preamble,
            "retry": self.retry,
            "enabled": self.enabled,
            "nodes": [n.to_dict() for n in self.nodes],
        }
        return _merge_extra(base, self._extra)

    # ------------------------------------------------------------------ 校验

    def validate(self, where: str) -> None:
        if not self.id:
            raise ValidationError("%s 的 id 为空" % where)
        if self.retry < 0:
            raise ValidationError("%s（%s）的 retry 不能是负数" % (where, self.id))

        local = set()
        for node in self.nodes:
            node.validate("%s 的节点 %s" % (where, node.label))
            if node.id in local:
                raise ValidationError("%s 里节点 id 重复：%s" % (where, node.id))
            local.add(node.id)

        for node in self.nodes:
            for field_name in ("next", "on_error"):
                target = getattr(node, field_name)
                if target and target not in local:
                    raise ValidationError(
                        "%s 的节点 %s 的 %s 指向不存在的节点：%s"
                        % (where, node.label, field_name, target)
                    )

    # ------------------------------------------------------------------ 查找

    def node(self, node_id: str) -> Node:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise NodeNotFound("", self.label, node_id)

    def find_node(self, key: str) -> Node:
        """按 id 找，找不到按名字找。名字有多个匹配时报错要求用 id。"""
        for n in self.nodes:
            if n.id == key:
                return n
        hits = [n for n in self.nodes if n.name == key]
        if not hits:
            hits = [n for n in self.nodes if n.name.lower() == key.lower()]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise ValidationError(
                "任务 %s 里叫 %r 的节点有 %d 个，请改用 id：%s"
                % (self.label, key, len(hits), ", ".join(h.id for h in hits))
            )
        raise NodeNotFound("", self.label, key)

    @property
    def label(self) -> str:
        return self.name or self.id

    def enabled_nodes(self) -> List[Node]:
        return [n for n in self.nodes if n.enabled]


# --------------------------------------------------------------------------- Schedule

_SCHEDULE_KEYS = {"mode", "times", "every_hours", "at"}


@dataclass
class Schedule:
    """定时策略。

    - ``manual``   只手动触发，不排时间
    - ``daily``    每天在 ``times``（``HH:MM``）触发
    - ``interval`` 每 ``every_hours`` 小时触发一次
    - ``once``     在 ``at``（ISO 时间）触发一次，跑完不再排
    """

    mode: str = MODE_MANUAL
    times: List[str] = field(default_factory=list)
    every_hours: float = 0.0
    at: Optional[str] = None
    _extra: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: dict, where: str = "schedule") -> "Schedule":
        if d is None:
            return cls()
        if not isinstance(d, dict):
            raise SchemaError("%s 应该是对象，实际是 %s" % (where, type(d).__name__))
        times: List[str] = []
        for i, item in enumerate(_get_list(d, "times", where)):
            if not isinstance(item, str):
                raise SchemaError("%s.times[%d] 应该是字符串" % (where, i))
            times.append(item)
        return cls(
            mode=_get_str(d, "mode", where, default=MODE_MANUAL) or MODE_MANUAL,
            times=times,
            every_hours=_get_num(d, "every_hours", where, 0.0),
            at=_get_str(d, "at", where),
            _extra=_extra_of(d, _SCHEDULE_KEYS),
        )

    def to_dict(self) -> dict:
        base = {
            "mode": self.mode,
            "times": list(self.times),
            "every_hours": self.every_hours,
            "at": self.at,
        }
        return _merge_extra(base, self._extra)

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValidationError(
                "schedule.mode 只能是 %s，实际是 %r" % ("/".join(MODES), self.mode)
            )
        if self.mode == MODE_DAILY:
            if not self.times:
                raise ValidationError("schedule.mode=daily 必须给 times（至少一个 HH:MM）")
            for item in self.times:
                if not _TIME_RE.match(item):
                    raise ValidationError("schedule.times 里的 %r 不是 HH:MM 格式" % (item,))
        elif self.mode == MODE_INTERVAL:
            if self.every_hours <= 0:
                raise ValidationError(
                    "schedule.mode=interval 时 every_hours 必须 > 0，实际是 %s" % self.every_hours
                )
        elif self.mode == MODE_ONCE:
            if not self.at:
                raise ValidationError("schedule.mode=once 必须给 at（ISO 时间）")
            iso_to_ts(self.at)  # 解析不了会抛 ValidationError


# --------------------------------------------------------------------------- Chain

_CHAIN_KEYS = {
    "schema", "id", "name", "kind", "enabled", "schedule", "next_run",
    "created_at", "updated_at", "tasks", "preamble", "rev",
}


@dataclass
class Chain:
    """一条任务链 = **一个脚本**。

    层级就是 Python 的层级：

    - ``preamble`` = **脚本位置**的代码，链级作用域执行一次。
      在这里 ``import`` 的库、声明的变量，**所有任务、所有节点都能直接用**；
      节点里用 ``global`` 就能改它。
    - 任务 = 一级函数（``Task.preamble`` 是它的函数体开头）。
    - 节点 = 二级函数，嵌在任务函数里。

    ``kind == "temp"`` 的是临时链：和正常链**同目录、同格式、同一套读写**，
    只是运行成功后由执行器清掉、失败留存（doc/14 v0.4 决策 8）。
    """

    id: str
    name: str
    tasks: List[Task] = field(default_factory=list)
    #: 链级代码（脚本位置）。空 = 没有。
    preamble: str = ""
    kind: str = KIND_NORMAL
    enabled: bool = True
    schedule: Schedule = field(default_factory=Schedule)
    #: 下次运行时间（ISO）。**这个字段是权威**，调度器只认它。
    next_run: Optional[str] = None
    schema: int = SCHEMA_VERSION
    created_at: str = ""
    updated_at: str = ""
    #: 修订号：**每落盘一次 +1**（``store.save`` → ``touch``）。
    #: 乐观锁用它比 ``updated_at`` 可靠 —— ``updated_at`` 只到秒，
    #: 同一秒内的两次保存撞不出来（前端 ``update_chain`` 用 ``expected_rev``）。
    rev: int = 0
    _extra: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    # ------------------------------------------------------------------ 序列化

    @classmethod
    def from_dict(cls, d: dict, where: str = "任务链") -> "Chain":
        if not isinstance(d, dict):
            raise SchemaError("%s 应该是对象，实际是 %s" % (where, type(d).__name__))

        schema = _get_int(d, "schema", where, SCHEMA_VERSION)
        if schema > SCHEMA_VERSION:
            raise SchemaError(
                "任务链文件的 schema 版本是 %d，高于本程序支持的 %d —— 请升级 Aris"
                % (schema, SCHEMA_VERSION)
            )

        raw_tasks = _get_list(d, "tasks", where)
        tasks = [
            Task.from_dict(t, "%s.tasks[%d]" % (where, i))
            for i, t in enumerate(raw_tasks)
        ]
        stamp = now_iso()
        return cls(
            id=_get_str(d, "id", where, required=True) or "",
            name=_get_str(d, "name", where, default="") or "",
            tasks=tasks,
            preamble=_get_str(d, "preamble", where, default="") or "",
            kind=_get_str(d, "kind", where, default=KIND_NORMAL) or KIND_NORMAL,
            enabled=_get_bool(d, "enabled", where, True),
            schedule=Schedule.from_dict(d.get("schedule"), "%s.schedule" % where),
            next_run=_get_str(d, "next_run", where),
            schema=schema,
            created_at=_get_str(d, "created_at", where, default=stamp) or stamp,
            updated_at=_get_str(d, "updated_at", where, default=stamp) or stamp,
            rev=_get_int(d, "rev", where, 0),
            _extra=_extra_of(d, _CHAIN_KEYS),
        )

    def to_dict(self) -> dict:
        base = {
            "schema": self.schema,
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "enabled": self.enabled,
            "preamble": self.preamble,
            "schedule": self.schedule.to_dict(),
            "next_run": self.next_run,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "rev": self.rev,
            "tasks": [t.to_dict() for t in self.tasks],
        }
        return _merge_extra(base, self._extra)

    # ------------------------------------------------------------------ 校验

    def validate(self) -> None:
        """整条链自检。加载时做一次，问题用中文说清楚。"""
        if not self.id:
            raise ValidationError("任务链的 id 为空")
        check_id_shape(self.id, "任务链 %s" % self.label)
        if self.rev < 0:
            raise ValidationError(
                "任务链 %s 的 rev 不能是负数，实际是 %d" % (self.label, self.rev)
            )
        if self.kind not in KINDS:
            raise ValidationError(
                "任务链 %s 的 kind 只能是 %s，实际是 %r"
                % (self.label, "/".join(KINDS), self.kind)
            )
        self.schedule.validate()
        if self.next_run:
            iso_to_ts(self.next_run)

        task_ids = set()
        node_ids = set()
        for task in self.tasks:
            task.validate("任务 %s" % task.label)
            if task.id in task_ids:
                raise ValidationError("任务链 %s 里任务 id 重复：%s" % (self.label, task.id))
            task_ids.add(task.id)
            for node in task.nodes:
                if node.id in node_ids:
                    raise ValidationError(
                        "任务链 %s 里节点 id 重复（必须整条链内唯一）：%s" % (self.label, node.id)
                    )
                node_ids.add(node.id)

    # ------------------------------------------------------------------ 查找

    def task(self, task_id: str) -> Task:
        for t in self.tasks:
            if t.id == task_id:
                return t
        raise TaskNotFound(self.label, task_id)

    def find_task(self, key: str) -> Task:
        """按 id 找，找不到按名字找。名字有多个匹配时报错要求用 id。"""
        for t in self.tasks:
            if t.id == key:
                return t
        hits = [t for t in self.tasks if t.name == key]
        if not hits:
            hits = [t for t in self.tasks if t.name.lower() == key.lower()]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise ValidationError(
                "任务链 %s 里叫 %r 的任务有 %d 个，请改用 id：%s"
                % (self.label, key, len(hits), ", ".join(h.id for h in hits))
            )
        raise TaskNotFound(self.label, key)

    def find_node(self, task_key: str, node_key: str) -> "tuple[Task, Node]":
        task = self.find_task(task_key)
        return task, task.find_node(node_key)

    @property
    def label(self) -> str:
        return self.name or self.id

    @property
    def is_temp(self) -> bool:
        return self.kind == KIND_TEMP

    # ------------------------------------------------------------------ 快照

    def snapshot(self) -> "Chain":
        """深拷贝。

        **运行中的链只用快照** —— 磁盘上被改、被删，本次运行照跑完
        （doc/14 v0.5 决策 28）。这是 2.0 能在运行中自我修改链而不崩的基础。
        """
        return copy.deepcopy(self)

    def touch(self) -> None:
        """落盘前调用：刷新 ``updated_at`` 并把 ``rev`` 加一。"""
        self.updated_at = now_iso()
        self.rev = int(self.rev or 0) + 1
