"""文件大小检查：32 KB 提醒 / 40 KB 警告 / 48 KB 阻止提交。

用法：
    runtime\\python.exe tools\\size_check.py                 # 只查暂存区（提交前钩子用）
    runtime\\python.exe tools\\size_check.py --all           # 扫全仓库（自己体检用）
    runtime\\python.exe tools\\size_check.py path/a.py ...   # 查指定文件

退出码：
    0  没有超过 48 KB 的文件（提醒 / 警告不影响退出码）
    1  有文件超过 48 KB（提交会被阻止）
    2  用法错误 / 不是 git 仓库

设计约定见 doc/16-Aris2工程规范.md 1.1「文件大小检查」。

范围说明：
  - 三档阈值只对 2.0 代码（aris2/）强制生效；1.0 历史代码超限只警告、不阻止提交；
  - data/（链文件与运行产物）、reference/（外部参考资料）整体跳过；
  - .md 文档只按 32 KB 提醒，永不阻止。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

KB = 1024
SOFT = 32 * KB   # 提醒：该考虑拆了
WARN = 40 * KB   # 警告：下次改这个文件前必须先拆
HARD = 48 * KB   # 强制：阻止提交

# 这些扩展名按二进制处理，不参与检查（大小不代表可维护性）
BINARY_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp",
    ".ttf", ".otf", ".woff", ".woff2",
    ".exe", ".dll", ".pyd", ".so", ".zip", ".7z", ".gz",
    ".db", ".sqlite", ".pdf", ".mp3", ".mp4", ".wav",
}

# 这些目录整体跳过：运行产物 / 打包输出 / 版本库内部 / 参考资料
SKIP_DIRS = {
    ".git", "runtime", "output", "backup", ".temp", "__pycache__",
    "build", "dist", "node_modules",
    "data",        # 链文件与运行产物，大小不代表可维护性
    "reference",   # 外部参考资料，不是本项目代码
}

# 文档单独一档：设计文档天然偏长，只提醒、永不阻止
DOC_SUFFIX = ".md"
DOC_SOFT = 32 * KB

# 三档阈值只对 2.0 代码强制生效。2.0 之外（1.0 的 app/ tools/ main.py 等）
# 是历史代码：规范不追溯，超限只警告、不阻止提交 —— 否则修一个 1.0 的 bug
# 会被 hook 挡住，逼人先拆一个 97 KB 的老文件。
ENFORCE_PREFIXES = ("aris2/",)


def _git(args: list[str]) -> str:
    """跑一条 git 命令，失败返回空串（不抛，避免钩子里炸掉）。"""
    try:
        out = subprocess.run(
            ["git"] + args, cwd=str(ROOT), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def staged_files() -> list[Path]:
    """本次暂存的新增 / 修改 / 重命名文件（已删除的不查）。"""
    text = _git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"])
    return [ROOT / line for line in text.splitlines() if line.strip()]


def all_files() -> list[Path]:
    """全仓库受检文件（跳过 SKIP_DIRS）。"""
    result: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        result.append(path)
    return result


def _skip(path: Path) -> bool:
    if path.suffix.lower() in BINARY_EXT:
        return True
    try:
        rel = path.relative_to(ROOT)
    except ValueError:
        return False
    return any(part in SKIP_DIRS for part in rel.parts)


def _fmt(size: int) -> str:
    return "%.1f KB" % (size / KB)


def check(paths: list[Path]) -> tuple[list[str], list[str], list[str]]:
    """返回（提醒列表, 警告列表, 阻止列表），每项是已格式化的行。"""
    soft, warn, hard = [], [], []
    for path in paths:
        if _skip(path) or not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        try:
            rel = path.relative_to(ROOT).as_posix()
        except ValueError:
            rel = str(path)

        if path.suffix.lower() == DOC_SUFFIX:
            # 文档：只提醒，永不阻止
            if size > DOC_SOFT:
                soft.append("  %-52s %8s  （文档，超过 32 KB 建议拆分）" % (rel, _fmt(size)))
            continue

        enforced = rel.startswith(ENFORCE_PREFIXES)

        if not enforced:
            # 非 aris2/ 代码（1.0 遗留、ui/ 前端、工具脚本）只提醒，永不阻止
            if size > HARD:
                warn.append("  %-52s %8s  超过 48 KB（非 aris2/ 代码，不阻止提交）" % (rel, _fmt(size)))
            elif size > WARN:
                warn.append("  %-52s %8s  超过 40 KB（非 aris2/ 代码，不阻止提交）" % (rel, _fmt(size)))
            elif size > SOFT:
                soft.append("  %-52s %8s  超过 32 KB（非 aris2/ 代码，仅提醒）" % (rel, _fmt(size)))
        elif size > HARD:
            hard.append("  %-52s %8s  超过 48 KB，必须先拆" % (rel, _fmt(size)))
        elif size > WARN:
            warn.append("  %-52s %8s  超过 40 KB，下次改动前必须先拆" % (rel, _fmt(size)))
        elif size > SOFT:
            soft.append("  %-52s %8s  超过 32 KB，该考虑拆了" % (rel, _fmt(size)))
    return soft, warn, hard


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0

    if "--all" in argv:
        paths = all_files()
        scope = "全仓库"
    elif argv:
        paths = [Path(a).resolve() for a in argv if not a.startswith("-")]
        scope = "指定文件 %d 个" % len(paths)
    else:
        if not (ROOT / ".git").exists():
            print("[size_check] 不是 git 仓库，跳过")
            return 0
        paths = staged_files()
        scope = "暂存区 %d 个文件" % len(paths)
        if not paths:
            print("[size_check] 暂存区没有文件，跳过")
            return 0

    soft, warn, hard = check(paths)

    print("== 文件大小检查（%s）==" % scope)
    print("   阈值：32 KB 提醒 / 40 KB 警告 / 48 KB 阻止提交")
    if soft:
        print("\n[提醒] 超过 32 KB：")
        print("\n".join(soft))
    if warn:
        print("\n[警告] 超过 40 KB：")
        print("\n".join(warn))
    if hard:
        print("\n[阻止] 超过 48 KB：")
        print("\n".join(hard))
        print("\n== 结论：提交被阻止（%d 个文件超过 48 KB）==" % len(hard))
        print("   拆完再提交。实在要强行提交：git commit --no-verify（不建议，绕过无记录）")
        return 1

    print("\n== 结论：通过 ==")
    return 0


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
