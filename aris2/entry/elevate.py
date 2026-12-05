"""Windows 提权（UAC）：启动时检查管理员权限，没有就用 UAC 重新拉起自己。

## 为什么只给 daemon 提权

用户的原话是「启动时检测是否获得管理员权限，如果没有就直接获取」。这里的「启动」
指的是**后端常驻进程**，也就是双击 exe / 托盘那个。CLI 和 MCP 是瘦客户端，一律不提：

- **CLI**：每条命令都提权 = 每条命令弹一次 UAC，不可用；
- **MCP**：由 AI 客户端（WorkBuddy / Claude Code 等）拉起，没人能点「是」，提权必然失败；
- 提权后的 daemon 仍然只绑 `127.0.0.1`，**普通权限的 CLI / MCP 照常能连** ——
  loopback 不受完整性级别限制，只有「写受保护路径 / 操作提权进程」才需要管理员。

## 什么情况下不提权

| 场景 | 为什么 |
| --- | --- |
| `--elevated` | 已经是提权后拉起的子进程，再提就递归了 |
| `--no-elevate` | 用户显式关掉（自启就是这么用的） |
| `ARIS_NO_ELEVATE=1` | 环境变量，给脚本 / 自测用 |
| `general.elevate = "never"` | 配置里永久关掉 |
| 已经是管理员 | 不需要 |

**开机自启不提权**：`autostart on` 写的是 `HKCU\\...\\Run`，登录时由资源管理器拉起，
那时弹 UAC 没人管、还会卡住登录。自启命令里固定带 `--no-elevate`。
真需要管理员的自启，请改用任务计划程序并勾「使用最高权限运行」。

## 失败怎么办

用户点了「否」、或系统策略拦住 → **不退出**，记一条 warn 继续以普通权限运行。
理由：这个工具 99% 的时间在后台跑普通任务，为了提权失败就完全起不来，代价太大。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: `ShellExecuteW` 的 nShowCmd
SW_SHOWNORMAL = 1

#: `ShellExecuteW` 返回值 <= 32 都是失败；1223 是用户在 UAC 里点了「否」
ERROR_CANCELLED = 1223

#: 常见失败码的中文说明（其余落到「错误码 N」）
_ERROR_TEXT = {
    0: "系统内存或资源不足",
    2: "找不到文件",
    3: "找不到路径",
    5: "拒绝访问（可能被组策略拦下）",
    31: "无法打开该文件类型",
    1223: "你在 UAC 提示里点了「否」",
}


def _shell32() -> Any:
    """取 shell32 —— 单独抽出来是为了自测能替换掉（真的提权会弹 UAC）。"""
    return ctypes.windll.shell32


def is_admin() -> bool:
    """当前进程是否已经是以管理员身份运行。

    判定用 `IsUserAnAdmin()`：它看的是**提权后的令牌**，所以「在管理员组但没提权」
    会返回 False —— 这正是我们要的语义。

    非 Windows 直接返回 True（没有提权这回事）。
    拿不到 API 时返回 **False**：宁可多试一次提权，也别假装自己是管理员。
    """
    if os.name != "nt":
        return True
    try:
        return bool(_shell32().IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def launched(code: int) -> bool:
    """`ShellExecuteW` 的返回值是否表示**真的拉起来了**。

    常规判据是「> 32 即成功」，但有例外：用户点「否」时某些路径返回
    `ERROR_CANCELLED`(1223)，它大于 32 却明显不是成功。所以显式把已知失败码
    排掉，别只看数字大小。
    """
    return code > 32 and code not in _ERROR_TEXT


def describe(code: int) -> str:
    """把 `ShellExecuteW` 的返回值翻成中文。"""
    if code in _ERROR_TEXT:
        return _ERROR_TEXT[code]
    if launched(code):
        return "已启动"
    return "错误码 %d" % code


def _command_for(argv: Sequence[str]) -> Tuple[str, str]:
    """算出 `(可执行文件, 参数串)`。

    打包后（frozen）直接是 exe 自己；开发时是 `python.exe main.py ...` ——
    提权后的子进程必须能独立跑起来，所以开发态要把脚本路径带上。
    """
    args = list(argv)
    if getattr(sys, "frozen", False):
        return sys.executable, subprocess.list2cmdline(args)
    script = os.path.abspath(sys.argv[0] or "main.py")
    return sys.executable, subprocess.list2cmdline([script] + args)


def relaunch_as_admin(argv: Sequence[str], cwd: Optional[str] = None) -> int:
    """用 UAC 重新拉起自己。返回 `ShellExecuteW` 的原始返回值。

    用 :func:`launched` 判断成功（`> 32` 且不是已知失败码）：
    成功时父进程应当立刻退出，别再抢单实例锁；失败时继续以普通权限运行，
    并把 :func:`describe` 记进日志。
    """
    if os.name != "nt":
        return 0
    exe, params = _command_for(argv)
    try:
        result = _shell32().ShellExecuteW(None, "runas", exe, params, cwd, SW_SHOWNORMAL)
    except (AttributeError, OSError):
        return 0
    return int(result)


def relaunch_argv(flags: Dict[str, Any]) -> List[str]:
    """提权后子进程要带的参数（保持父进程的角色与开关）。"""
    argv = ["--elevated"]
    if flags.get("keep_console"):
        argv.append("--keep-console")
    if flags.get("no_tray"):
        argv.append("--no-tray")
    return argv


def should_elevate(flags: Dict[str, Any], config: Any) -> Tuple[bool, str]:
    """要不要提权。返回 `(需要, 跳过原因)`。

    `需要=False` 且 `跳过原因=""` 表示「本来就是管理员」；
    原因非空表示是**主动跳过**（要记日志说明为什么没提权）。
    """
    if flags.get("elevated"):
        return False, "已经是提权后的子进程"
    if flags.get("no_elevate"):
        return False, "指定了 --no-elevate"
    if os.environ.get("ARIS_NO_ELEVATE") == "1":
        return False, "环境变量 ARIS_NO_ELEVATE=1"
    mode = str(config.get("general.elevate", "auto")).lower() if config else "auto"
    if mode == "never":
        return False, "配置 general.elevate = never"
    if is_admin():
        return False, ""
    return True, ""
