"""自测总入口。

用法（Python 用 1.0 的 runtime，2.0 后端只用标准库）：

    Z:/Desktop/Aris/runtime/python.exe tools/run_tests.py            # 全部
    Z:/Desktop/Aris/runtime/python.exe tools/run_tests.py stage1     # 只跑阶段 1
    Z:/Desktop/Aris/runtime/python.exe tools/run_tests.py -v stage2  # 详细输出

约定（doc/16 1.3）：每个阶段一个 `test_stageN.py`；改行为要写回归用例。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = Path(__file__).resolve().parent / "tests"


def main(argv: list) -> int:
    verbose = False
    stage = None
    for arg in argv:
        if arg in ("-v", "--verbose"):
            verbose = True
        elif arg.startswith("-"):
            print("未知选项：%s" % arg)
            return 2
        elif stage is None:
            stage = arg
        else:
            print("只能指定一个阶段，实际给了：%s 和 %s" % (stage, arg))
            return 2

    # 让测试能 import aris2，也能在 tests 目录内互相 import
    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(TESTS_DIR))

    pattern = "test_%s*.py" % stage if stage else "test_*.py"
    loader = unittest.TestLoader()
    suite = loader.discover(
        start_dir=str(TESTS_DIR),
        pattern=pattern,
        top_level_dir=str(TESTS_DIR),
    )

    if suite.countTestCases() == 0:
        print("没找到测试（pattern=%s，目录 %s）" % (pattern, TESTS_DIR))
        return 1

    runner = unittest.TextTestRunner(verbosity=2 if verbose else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
