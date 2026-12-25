#!/usr/bin/env python3
"""Command_Simulator 单元测试启动器。

用法::

    python unit_tests/run_tests.py       # 在工程根目录运行全部
    python unit_tests/run_tests.py -v    # 显示每个用例
    python unit_tests/run_tests.py test_02_blocks  # 只跑一个/多个模块
    python unit_tests/run_tests.py -k fill         # 只跑名字匹配的用例

测试代码在 unit_tests/ 下，只依赖标准库 unittest。
启动器会把工作目录切到工程根目录（ExecuteChange 的 transform_core
在导入时按相对路径读 package/MCBELab/res/blockstate.json）。
"""

from __future__ import annotations

import argparse
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNIT_TESTS = ROOT / "unit_tests"

for path in (str(ROOT), str(UNIT_TESTS)):
    if path not in sys.path:
        sys.path.insert(0, path)

# 必须在导入测试模块之前切换，transform_core 等模块在导入期读相对路径。
os.chdir(ROOT)


def build_suite(args: argparse.Namespace) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    if args.modules:
        suite = loader.loadTestsFromNames(args.modules)
    else:
        suite = loader.discover(str(UNIT_TESTS), pattern=args.pattern,
                                top_level_dir=str(UNIT_TESTS))
    if args.keyword:
        matcher = args.keyword.lower()

        def flatten(current: unittest.TestSuite):
            for item in current:
                if isinstance(item, unittest.TestSuite):
                    yield from flatten(item)
                else:
                    yield item

        selected = unittest.TestSuite()
        for test in flatten(suite):
            if matcher in test.id().lower():
                selected.addTest(test)
        suite = selected
    if args.failfast:
        suite = unittest.TestSuite(suite)
    return suite


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run Command_Simulator unit tests")
    parser.add_argument("modules", nargs="*", help="测试模块名（省略则跑全部）")
    parser.add_argument("-v", "--verbose", action="store_true", help="显示每个用例")
    parser.add_argument("-q", "--quiet", action="store_true", help="只显示失败摘要")
    parser.add_argument("-f", "--failfast", action="store_true", help="首个失败后停止")
    parser.add_argument("-k", "--keyword", help="只跑 id 中包含该子串的用例")
    parser.add_argument("-p", "--pattern", default="test_*.py", help="discover 的文件模式")
    args = parser.parse_args(argv)

    suite = build_suite(args)
    verbosity = 0 if args.quiet else (2 if args.verbose else 1)
    runner = unittest.TextTestRunner(verbosity=verbosity, failfast=args.failfast)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
