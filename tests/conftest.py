# -*- coding: utf-8 -*-
"""pytest 守卫：禁止用 pytest 跑本项目的测试（2026-10-04 加固）。

背景：本项目的测试是**顶层脚本**，不是 pytest 用例。
  · test_units.py —— 断言判定依赖脚本末尾的 RESULT 汇总与退出码。历史上 check()
    甚至根本不 raise，导致 322 条断言在 pytest 下全部退化为装饰品：注入一个
    必失败断言后，pytest 仍报 "36 passed"（已实跑复现，属最危险的假绿）。
  · test_smoke.py —— import 期就建 Tk 根窗口、结束调 sys.exit，在 pytest 下
    直接让整个会话 INTERNALERROR（退出码 3，0 条用例被收集）。

门禁的正确入口：
    python tests/test_units.py
    python tests/test_smoke.py

这里在 pytest 启动的最早时机（pytest_configure，收集之前）就中止，
让它以**明确的非零退出码 + 中文说明**失败，而不是给一个"全绿但毫无意义"的结果。
"""
import sys

_MSG = """本项目的测试不是 pytest 用例，请勿用 pytest 运行。
  正确入口：python tests/test_units.py（单元门禁）/ python tests/test_smoke.py（GUI 冒烟）
  原因：test_units 的断言靠脚本末尾 RESULT/退出码判定，pytest 下会静默全绿（假通过）；
        test_smoke 在 import 期建 Tk 窗口并 sys.exit，会让 pytest 整个会话崩溃。
  详见 tests/test_units.py 顶部 check() 注释与 CHANGELOG 的 2026-10-04 条目。
"""


def pytest_configure(config):
    try:
        import pytest
    except ImportError:                       # 理论上不会发生
        sys.stderr.write(_MSG)
        raise SystemExit(1)
    # pytest.exit 走 pytest 自己的退出路径：打印消息 + 干净退出（无 INTERNALERROR
    # 栈），且返回码为 0 时 pytest 会以"usage error"呈现，不会被误读为通过。
    pytest.exit(_MSG, returncode=1)
