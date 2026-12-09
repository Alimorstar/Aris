"""配置。

**所有配置键在这里集中定义默认值** —— 禁止在别处写魔法字符串（doc/16 1.1）。
`data/config.json` 已在 `.gitignore` 里：1.0 因为密钥进了版本库，抹过一次 git 历史，别踩第二遍。

路径约定也在这里（`app_dir()` / `data_dir()` 等），别处不要自己拼 `data/xxx`。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .errors import ConfigError
from .version import (
    IPC_CONNECT_TIMEOUT,
    IPC_PORT_FIRST,
    IPC_PORT_LAST,
    POLL_SECONDS,
)

# --------------------------------------------------------------------------- 默认值

#: 配置键 → 默认值。**新增键只能加在这里**，别散落到别处。
DEFAULTS: Dict[str, Any] = {
    "general": {
        # 同时最多跑几条链。同一条链永远不并发。
        "max_parallel": 2,
        # 启动时要不要自动提权：auto = 不是管理员就用 UAC 重新拉起；never = 永不提权
        "elevate": "auto",
    },
    "log": {
        # debug / info / warn / error
        "level": "info",
        # 内存环形缓冲保留多少条（tail_log 从这里读）
        "ring_size": 5000,
        # 是否同时落盘到 data/logs/
        "to_file": True,
    },
    "ipc": {
        "port_first": IPC_PORT_FIRST,
        "port_last": IPC_PORT_LAST,
        "connect_timeout": IPC_CONNECT_TIMEOUT,
        # 允许改链 / 删链（create_chain / update_chain / delete_chain）。
        # 关掉就是只读模式：查、触发、停止照常，写命令一律回 write_disabled。
        # 多人共用一台机器、或者只想让 AI 客户端看不让它改时用。
        "allow_write": True,
    },
    "exec": {
        # 单个节点最多走几趟（允许环，靠这个兜底）
        "max_node_visits": 100,
        # 节点被请求停止后，等它自己退出的宽限时间（秒）
        "node_grace_seconds": 3.0,
        # 轮询任务链目录变化的间隔（秒）
        "poll_seconds": POLL_SECONDS,
    },
    "paths": {
        # 相对 app_dir() 的数据目录
        "data": "data",
    },
}

#: 退休键：加载时直接删掉，不留影子数据源。
#: 沿用 1.0 `RETIRED_KEYS` 的做法（字段只增不删，删除走「退休 + 加载时清理」）。
RETIRED_KEYS: Tuple[str, ...] = (
    "llm",
    "email.llm_summary",
    "general.minimize_to_tray",
)


# --------------------------------------------------------------------------- 路径

def app_dir() -> Path:
    """程序根目录。打包后是 exe 所在目录，开发时是仓库根。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """数据根目录。**测试用 `ARIS_DATA_DIR` 环境变量覆盖**，别去改代码。"""
    override = os.environ.get("ARIS_DATA_DIR")
    if override:
        return Path(override).resolve()
    return app_dir() / DEFAULTS["paths"]["data"]


def chains_dir() -> Path:
    """任务链文件目录。正常链与临时链**同目录、同格式**，只靠 `kind` 字段区分。"""
    return data_dir() / "chains"


def logs_dir() -> Path:
    return data_dir() / "logs"


def history_dir() -> Path:
    return data_dir() / "history"


def artifacts_dir() -> Path:
    """节点产物（截图等）。按链分目录。"""
    return data_dir() / "artifacts"


def temp_dir() -> Path:
    """运行期临时文件（端口文件等）。"""
    return data_dir() / ".temp"


def config_path() -> Path:
    return data_dir() / "config.json"


def ensure_dirs() -> None:
    """把数据目录建出来。启动时调一次。"""
    for d in (data_dir(), chains_dir(), logs_dir(), history_dir(), artifacts_dir(), temp_dir()):
        d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- 工具

def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """深度合并。`override` 里的 dict 递归合并，其他类型直接覆盖。"""
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def drop_retired_keys(cfg: Dict[str, Any], retired: Tuple[str, ...] = RETIRED_KEYS) -> List[str]:
    """删掉退休键，支持点号路径。返回实际删掉的键名（用于记日志）。"""
    removed: List[str] = []
    for dotted in retired:
        parts = dotted.split(".")
        cur: Any = cfg
        ok = True
        for p in parts[:-1]:
            if not isinstance(cur, dict) or p not in cur:
                ok = False
                break
            cur = cur[p]
        if not ok or not isinstance(cur, dict):
            continue
        if parts[-1] in cur:
            del cur[parts[-1]]
            removed.append(dotted)
    return removed


def _type_ok(value: Any, sample: Any) -> bool:
    """值类型是否和默认值兼容。bool 不算 int（Python 里 bool 是 int 子类，要显式排掉）。"""
    if isinstance(sample, bool):
        return isinstance(value, bool)
    if isinstance(sample, int):
        return isinstance(value, int) and not isinstance(value, bool)
    if isinstance(sample, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(sample, str):
        return isinstance(value, str)
    if isinstance(sample, list):
        return isinstance(value, list)
    if isinstance(sample, dict):
        return isinstance(value, dict)
    return True


def _sanitize(cfg: Dict[str, Any], defaults: Dict[str, Any], path: str = "",
              reverted: Optional[List[str]] = None) -> List[str]:
    """按默认值的类型校验。类型不对就回退到默认值并记一条警告（不崩）。

    ``reverted`` 收集「被回退的键路径」—— 像 ``ipc.allow_write`` 这种**安全开关**
    不能因为写错类型就静默回到默认值（那是 fail-open），调用方要能知道它被回退过。
    """
    warns: List[str] = []
    for key, sample in defaults.items():
        if key not in cfg:
            continue
        here = "%s.%s" % (path, key) if path else key
        value = cfg[key]
        if isinstance(sample, dict):
            if not isinstance(value, dict):
                warns.append("%s 应该是对象，实际是 %s，已回退默认值" % (here, type(value).__name__))
                cfg[key] = json.loads(json.dumps(sample))
                if reverted is not None:
                    reverted.append(here)
            else:
                warns.extend(_sanitize(value, sample, here, reverted))
            continue
        if not _type_ok(value, sample):
            warns.append("%s 类型不对（应为 %s，实际 %s），已回退默认值"
                         % (here, type(sample).__name__, type(value).__name__))
            cfg[key] = sample
            if reverted is not None:
                reverted.append(here)
    return warns


# --------------------------------------------------------------------------- Config

class Config:
    """配置对象。读一次、用一整个生命周期；要改就 `set()` + `save()`。"""

    def __init__(self, data: Optional[Dict[str, Any]] = None, path: Optional[Path] = None):
        self._data: Dict[str, Any] = deep_merge(
            json.loads(json.dumps(DEFAULTS)), data or {}
        )
        self._path: Path = path or config_path()
        self.warnings: List[str] = []
        #: 加载时因为类型不对被回退到默认值的键路径（安全开关要靠它 fail-closed）
        self.reverted: List[str] = []

    # ------------------------------------------------------------------ 读写

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Config":
        """读配置文件。文件不存在 → 用默认值（首次运行不是错误）。"""
        p = path or config_path()
        raw: Dict[str, Any] = {}
        if p.exists():
            try:
                text = p.read_text(encoding="utf-8")
            except OSError as exc:
                raise ConfigError("读不了配置文件 %s：%s" % (p, exc)) from exc
            if text.strip():
                try:
                    loaded = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ConfigError("配置文件 %s 不是合法 JSON：%s" % (p, exc)) from exc
                if not isinstance(loaded, dict):
                    raise ConfigError("配置文件 %s 顶层应该是对象" % p)
                raw = loaded

        cfg = cls(raw, p)
        removed = drop_retired_keys(cfg._data)
        if removed:
            cfg.warnings.append("已清理退休配置键：%s" % ", ".join(removed))
        reverted: List[str] = []
        cfg.warnings.extend(_sanitize(cfg._data, DEFAULTS, reverted=reverted))
        cfg.reverted = reverted
        return cfg

    def save(self) -> None:
        """原子保存（写 tmp 再 replace），避免写一半被读到半个文件。"""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        try:
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except OSError as exc:
            raise ConfigError("写不了配置文件 %s：%s" % (self._path, exc)) from exc
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------ 访问

    def get(self, dotted: str, default: Any = None) -> Any:
        """按点号路径取值：`cfg.get("log.level")`。"""
        cur: Any = self._data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value: Any) -> None:
        """按点号路径赋值。中间层不存在就建出来。"""
        parts = dotted.split(".")
        cur: Any = self._data
        for part in parts[:-1]:
            if not isinstance(cur.get(part), dict):
                cur[part] = {}
            cur = cur[part]
        cur[parts[-1]] = value

    def as_dict(self) -> Dict[str, Any]:
        """深拷贝一份，别让外面直接改到内部状态。"""
        return json.loads(json.dumps(self._data))

    @property
    def path(self) -> Path:
        return self._path
