"""Aris 2.0 启动器。

开发时直接跑：``python main.py``（起后端）/ ``python main.py status`` / ``python main.py --mcp``
打包后由 PyInstaller 打成 ``Aris.exe``，参数分角色（后端常驻 / CLI / MCP）。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 让「直接双击 main.py」也能 import 到 aris2 包
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aris2.entry.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
