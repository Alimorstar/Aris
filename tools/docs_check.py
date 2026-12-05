"""文档自检（2.0 版）。

沿用 1.0 `tools/docs_check.py` 的模式，但检查项是 2.0 自己的 ——
1.0 那份绑的是 1.0 的配置键，搬不过来。

检查项（都是为了抓「文档和代码对不上」）：

1. **文档里的相对链接**指向的文件真的存在。
2. **注入到节点里的每个名字**，`doc/15` 都提到了（防止加了函数忘了写文档）。
3. **`doc/15` 提到的注入名**真的存在（防止文档写了但代码没有）。
4. **`Runtime` 的每条命令**，`doc/19` 都提到了。
5. **MCP 的每个 tool**，`doc/19` 都提到了。
6. **代码里真实用到的错误码**，`doc/19` 的错误码表里都有。

> 试过「文档提到的配置键必须在 DEFAULTS 里有默认值」这一条，**误报太多已经删掉**：
> `log.info` 是日志方法、`ipc.py` 和 `ipc.port` 是文件名 / 路径、1.0 的历史键也会被扫出来。
> 一条满是误报的检查等于没有检查。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Set

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from aris2.core import builtins as core_builtins  # noqa: E402
from aris2.core.runtime import Runtime  # noqa: E402
from aris2.entry import mcp as mcp_mod  # noqa: E402

DOC_DIR = REPO_ROOT / "doc"

#: Markdown 相对链接：[文字](目标)
_LINK_RE = re.compile(r"\]\(([^)#\s]+?)(?:#[^)]*)?\)")

#: `doc/15` 的速查表里会列出注入名；这里只做「双向存在性」检查，不解析表格结构


def _doc_files() -> List[Path]:
    return sorted(DOC_DIR.glob("*.md"))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def check_links() -> List[str]:
    """文档里的相对链接指向的文件必须存在。"""
    problems: List[str] = []
    for doc in _doc_files():
        for target in _LINK_RE.findall(_read(doc)):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if not (doc.parent / target).exists():
                problems.append("%s 里的链接指向不存在的文件：%s" % (doc.name, target))
    return problems


def check_injected_names() -> List[str]:
    """注入到节点里的名字：代码有的 doc/15 要写，doc/15 写的代码要有。"""
    problems: List[str] = []
    doc15 = _read(DOC_DIR / "15-节点编写规范.md")
    if not doc15:
        return ["doc/15-节点编写规范.md 不存在或读不出来"]

    injected = _injected_names()

    for name in sorted(injected):
        if not re.search(r"\b%s\b" % re.escape(name), doc15):
            problems.append("注入到节点里的 %r 在 doc/15 里没有提到" % name)

    # 反向：doc/15 的速查表里列的名字必须真的存在
    for name in _doc15_quick_names(doc15):
        if name not in injected and name not in ("ctx",):
            problems.append("doc/15 提到 %r，但它不在注入名单里" % name)
    return problems


def _injected_names() -> Set[str]:
    """实际注入共享命名空间的名字（不启动任何东西）。"""
    import inspect

    source = inspect.getsource(core_builtins.build_injections)
    return set(re.findall(r'"([a-z_][a-z0-9_]*)":', source))


def _doc15_quick_names(text: str) -> Set[str]:
    """doc/15 第 7 节速查表第一列里的名字。"""
    out: Set[str] = set()
    marker = "## 7. 速查表"
    idx = text.find(marker)
    if idx < 0:
        return out
    for line in text[idx:].splitlines():
        if not line.startswith("| `"):
            continue
        first = line.split("|")[1].strip()
        # 形如：`log.info/warn/error/debug(msg)` / `log(msg)`
        for token in re.findall(r"`([a-z_][a-z0-9_]*)", first):
            out.add(token)
    return out


def check_commands_documented() -> List[str]:
    """Runtime 的每条命令，doc/19 都要提到。"""
    doc19 = _read(DOC_DIR / "19-本地接口协议.md")
    if not doc19:
        return ["doc/19-本地接口协议.md 不存在或读不出来"]
    problems: List[str] = []
    for cmd in sorted(Runtime._COMMANDS):
        if ("`%s`" % cmd) not in doc19:
            problems.append("Runtime 有命令 %r，但 doc/19 没提到" % cmd)
    for cmd in ("subscribe", "unsubscribe"):
        if ("`%s`" % cmd) not in doc19:
            problems.append("传输层有命令 %r，但 doc/19 没提到" % cmd)
    return problems


def check_tools_documented() -> List[str]:
    """MCP 的每个 tool，doc/19 都要提到。"""
    doc19 = _read(DOC_DIR / "19-本地接口协议.md")
    problems: List[str] = []
    for tool in mcp_mod.TOOLS:
        name = tool["name"]
        if ("`%s`" % name) not in doc19:
            problems.append("MCP 有 tool %r，但 doc/19 没提到" % name)
    return problems


def check_error_codes_documented() -> List[str]:
    """代码里真实抛出的错误码，doc/19 的错误码表里要有。"""
    doc19 = _read(DOC_DIR / "19-本地接口协议.md")
    problems: List[str] = []
    for code in _error_codes_in_code():
        if ("`%s`" % code) not in doc19:
            problems.append("代码里用了错误码 %r，但 doc/19 的错误码表里没有" % code)
    return problems


def _error_codes_in_code() -> Set[str]:
    """扫 core / ipc / entry 里 ``CommandError("xxx", ...)`` 用到的错误码。"""
    out: Set[str] = set()
    pattern = re.compile(r'CommandError\(\s*"([a-z_][a-z0-9_]*)"')
    for folder in ("aris2/core", "aris2/ipc", "aris2/entry"):
        for path in (REPO_ROOT / folder).glob("*.py"):
            for code in pattern.findall(_read(path)):
                out.add(code)
    return out


# --------------------------------------------------------------------------- 入口

CHECKS = (
    ("文档相对链接", check_links),
    ("节点注入名", check_injected_names),
    ("后端命令", check_commands_documented),
    ("MCP tool", check_tools_documented),
    ("错误码", check_error_codes_documented),
)


def main() -> int:
    total = 0
    for title, check in CHECKS:
        try:
            problems = check()
        except Exception as exc:  # noqa: BLE001 —— 自检自己崩了要说清楚
            print("[%s] 自检崩溃：%s: %s" % (title, type(exc).__name__, exc))
            total += 1
            continue
        if problems:
            print("[%s] %d 个问题：" % (title, len(problems)))
            for item in problems:
                print("  - %s" % item)
            total += len(problems)
        else:
            print("[%s] 通过" % title)

    if total:
        print("\n结论：%d 个问题" % total)
        return 1
    print("\n结论：通过")
    return 0


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
