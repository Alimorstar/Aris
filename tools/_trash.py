"""把指定路径送进 Windows 回收站 —— `aris2.trash` 的命令行薄壳。

用法：
    python tools\\_trash.py <路径> [<路径> ...]

实现只有一份，在 `aris2/trash.py`（ctypes 调 `SHFileOperationW`，零第三方依赖）。
这个脚本只负责把包内实现暴露成命令行，方便手工清理用。

说明：
  - 走回收站而不是永久删除（`Z:/Agent/AGENTS.md`）；
  - 找不到路径时返回非零退出码；
  - C: 盘回收站被 `NukeOnDelete=1` 禁用时，`SendToRecycleBin` 会静默变永久删除。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 让脚本能 import 到仓库里的 aris2 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aris2.trash import send_to_trash  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python tools\\_trash.py <路径> [<路径> ...]")
        return 2
    bad = 0
    for path in sys.argv[1:]:
        code = send_to_trash(path)
        if code == 0:
            print("已送回收站：%s" % path)
        else:
            bad += 1
            print("失败（错误码 %d）：%s" % (code, path))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
