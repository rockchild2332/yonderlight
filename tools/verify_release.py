# -*- coding: utf-8 -*-
"""统一验证入口：隔离环境跑 tests/test_*.py，可选构建独立候选 onedir。

用法（必须用当前解释器直接跑本脚本，不要用 pytest）：
    python tools/verify_release.py
    python tools/verify_release.py --build

默认只跑测试。任一 tests/test_*.py 失败则返回非零，即使带了 --build 也不打包。
--build 时在 src/dist/ 下新建独立候选目录做 PyInstaller --onedir，参数与
打包EXE.bat 一致（含 app.ico、pystray._win32）。产物不复制到仓库根目录。
构建后从候选包内读取 wp_const.APP_VERSION，须与源码一致，再用 --smoke-test
隔离启动刚产出的候选 EXE。未传 --build 时不启动任何 EXE。
"""
from __future__ import annotations

import argparse
import ast
import dis
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_ROOT, "src")
_TESTS = os.path.join(_ROOT, "tests")
_CONST = os.path.join(_SRC, "wp_const.py")
_APP_NAME = "Echo's Wallpaper"
_EXE_NAME = _APP_NAME + ".exe"
_ROOT_EXE = os.path.join(_ROOT, _EXE_NAME)
_ROOT_INTERNAL = os.path.join(_ROOT, "_internal")
_PYINSTALLER_EXCLUDES = (
    "numpy", "yaml", "psutil", "charset_normalizer",
    "PIL.AvifImagePlugin", "PIL._avif", "PIL.ImageCms", "PIL._imagingcms",
    "defusedxml", "olefile",
    "asyncio", "multiprocessing", "unittest", "pydoc", "doctest", "xmlrpc",
    "pywin", "pythonwin", "win32ui",
)


def read_source_app_version(path=_CONST):
    """从源码 AST 读取 wp_const.APP_VERSION，避免 import 触发建目录。"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "APP_VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(
                            node.value.value, str):
                        return node.value.value
        elif isinstance(node, ast.AnnAssign):
            if (isinstance(node.target, ast.Name)
                    and node.target.id == "APP_VERSION"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                return node.value.value
    raise RuntimeError(f"源码未找到字符串常量 APP_VERSION: {path}")


def _top_level_app_version(code):
    """只看模块顶层字节码里的 APP_VERSION 赋值，不执行模块。"""
    last_const = None
    for instr in dis.get_instructions(code):
        if instr.opname == "LOAD_CONST":
            last_const = instr.argval
        elif instr.opname in ("STORE_NAME", "STORE_GLOBAL") and instr.argval == "APP_VERSION":
            if isinstance(last_const, str):
                return last_const
            break
    return None


def read_frozen_app_version(candidate_dir):
    """从 onedir 主 EXE 的 PYZ.pyz 读取内嵌 wp_const.APP_VERSION，不启动 EXE。

    只认包内字节码，不读候选目录旁路 .py，也不扫描 _internal 里的其它文件。
    """
    exe = candidate_dir
    if os.path.isdir(candidate_dir):
        exe = os.path.join(candidate_dir, _EXE_NAME)
    if not os.path.isfile(exe):
        raise RuntimeError(f"候选 EXE 缺失: {exe}")
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError as e:
        raise RuntimeError(f"无法导入 PyInstaller 归档读取器: {e}") from e
    code = CArchiveReader(exe).open_embedded_archive("PYZ.pyz").extract("wp_const")
    ver = _top_level_app_version(code)
    if not ver:
        raise RuntimeError(f"包内 wp_const 顶层未找到 APP_VERSION: {exe}")
    return ver


def discover_tests(tests_dir=_TESTS):
    names = []
    if not os.path.isdir(tests_dir):
        return names
    for name in sorted(os.listdir(tests_dir)):
        if name.startswith("test_") and name.endswith(".py"):
            names.append(os.path.join(tests_dir, name))
    return names


def _isolated_env(appdata, data_dir, language="zh"):
    env = os.environ.copy()
    env["APPDATA"] = appdata
    env["WP_DATA_DIR"] = data_dir
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["WP_UI_LANG"] = language
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_one_test(script, python=None, *, language="zh", args=()):
    """用当前解释器在独立进程、独立临时目录中跑一个测试脚本。"""
    python = python or sys.executable
    appdata = tempfile.mkdtemp(prefix="wp_verify_appdata_")
    data_dir = tempfile.mkdtemp(prefix="wp_verify_data_")
    env = _isolated_env(appdata, data_dir, language)
    suffix = " [en]" if language == "en" else ""
    print(f"\n===== {os.path.relpath(script, _ROOT)}{suffix} =====")
    print(f"python={python}")
    print(f"APPDATA={appdata}")
    print(f"WP_DATA_DIR={data_dir}")
    try:
        proc = subprocess.run(
            [python, script, *args],
            cwd=_ROOT,
            env=env,
        )
        rc = proc.returncode
    finally:
        shutil.rmtree(appdata, ignore_errors=True)
        shutil.rmtree(data_dir, ignore_errors=True)
    print(f"===== exit {rc} =====")
    return rc


def run_all_tests(python=None):
    scripts = discover_tests()
    if not scripts:
        print("[FAIL] 未找到 tests/test_*.py")
        return 1
    failed = []
    for script in scripts:
        rc = run_one_test(script, python=python)
        if rc != 0:
            failed.append((script, rc))
    # Separate cold-start English GUI gate; legacy unit assertions are Chinese.
    smoke = os.path.join(_TESTS, "test_smoke.py")
    rc = run_one_test(smoke, python=python, language="en", args=("--english-smoke",))
    if rc != 0:
        failed.append((smoke + " [en]", rc))
    if failed:
        print("\n[FAIL] 测试未通过，停止构建：")
        for script, rc in failed:
            print(f"  {os.path.relpath(script, _ROOT)}  exit={rc}")
        return 1
    print("\n[OK] 全部 tests/test_*.py 通过")
    return 0


def _snapshot_root_program():
    """记录根目录程序指纹，构建后核对未被覆盖。"""
    snap = {}
    for path in (_ROOT_EXE, _ROOT_INTERNAL):
        if os.path.exists(path):
            snap[path] = (os.path.getmtime(path),
                          os.path.getsize(path) if os.path.isfile(path) else None)
        else:
            snap[path] = None
    return snap


def _assert_root_untouched(before):
    after = _snapshot_root_program()
    if after != before:
        raise RuntimeError(
            "根目录程序或 _internal 在验证过程中发生变化，已中止。"
            f" before={before!r} after={after!r}"
        )


def _new_candidate_dirs():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dist = os.path.join(_SRC, "dist", f"candidate_{stamp}")
    work = os.path.join(_SRC, "build", f"candidate_{stamp}")
    # 极低概率撞名时再加后缀
    n = 0
    while os.path.exists(dist) or os.path.exists(work):
        n += 1
        dist = os.path.join(_SRC, "dist", f"candidate_{stamp}_{n}")
        work = os.path.join(_SRC, "build", f"candidate_{stamp}_{n}")
    os.makedirs(os.path.dirname(dist), exist_ok=True)
    os.makedirs(os.path.dirname(work), exist_ok=True)
    return dist, work


def build_candidate(python=None):
    """在独立候选目录执行与项目一致的 PyInstaller --onedir，不碰根目录程序。"""
    python = python or sys.executable
    ico = os.path.join(_SRC, "app.ico")
    entry = os.path.join(_SRC, "wallpaper_picker_gui.py")
    if not os.path.isfile(ico):
        raise RuntimeError(f"缺少 app.ico: {ico}")
    if not os.path.isfile(entry):
        raise RuntimeError(f"缺少入口脚本: {entry}")

    distpath, workpath = _new_candidate_dirs()
    cmd = [
        python, "-m", "PyInstaller",
        "--onedir",
        "--windowed",
        "--icon", ico,
        "--add-data", f"{ico}{os.pathsep}.",
        "--name", _APP_NAME,
        "--hidden-import", "pystray",
        "--hidden-import", "pystray._win32",
        "--noupx",
        "--noconfirm",
        "--clean",
        "--distpath", distpath,
        "--workpath", workpath,
        "--specpath", workpath,
    ]
    for mod in _PYINSTALLER_EXCLUDES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(entry)
    print("\n===== PyInstaller candidate build =====")
    print("cwd=", _SRC)
    print("distpath=", distpath)
    print("workpath=", workpath)
    print("cmd=", subprocess.list2cmdline(cmd))
    proc = subprocess.run(cmd, cwd=_SRC)
    if proc.returncode != 0:
        raise RuntimeError(f"PyInstaller 失败，exit={proc.returncode}")

    candidate = os.path.join(distpath, _APP_NAME)
    exe = os.path.join(candidate, _EXE_NAME)
    if not os.path.isfile(exe):
        raise RuntimeError(f"候选 EXE 缺失: {exe}")
    internal = os.path.join(candidate, "_internal")
    if not os.path.isdir(internal):
        raise RuntimeError(f"候选 _internal 缺失: {internal}")
    ico_bundled = os.path.join(internal, "app.ico")
    if not os.path.isfile(ico_bundled):
        # 少数版本会把 datas 放在候选根
        if not os.path.isfile(os.path.join(candidate, "app.ico")):
            raise RuntimeError("候选包未包含 app.ico")
    return candidate


def verify_candidate_version(candidate_dir):
    src_ver = read_source_app_version()
    frozen_ver = read_frozen_app_version(candidate_dir)
    print(f"源码 APP_VERSION={src_ver}")
    print(f"候选内嵌 APP_VERSION={frozen_ver}")
    if frozen_ver != src_ver:
        raise RuntimeError(
            f"候选 EXE 内嵌版本与源码不一致: frozen={frozen_ver!r} source={src_ver!r}"
        )
    return src_ver


def smoke_candidate(candidate_dir, timeout=25, *, language="zh"):
    """隔离启动刚产出的候选 EXE --smoke-test，检查退出码与超时。不碰根目录程序。"""
    exe = os.path.join(candidate_dir, _EXE_NAME)
    if not os.path.isfile(exe):
        raise RuntimeError(f"候选 EXE 缺失: {exe}")
    if os.path.normcase(os.path.abspath(exe)) == os.path.normcase(os.path.abspath(_ROOT_EXE)):
        raise RuntimeError("拒绝启动根目录正在使用的程序")
    appdata = tempfile.mkdtemp(prefix="wp_cand_appdata_")
    data_dir = tempfile.mkdtemp(prefix="wp_cand_data_")
    env = _isolated_env(appdata, data_dir, language)
    print(f"\n===== candidate --smoke-test [{language}] =====")
    print("exe=", exe)
    try:
        proc = subprocess.run(
            [exe, "--smoke-test"],
            cwd=candidate_dir,
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"候选 --smoke-test 超时（{timeout}s）") from e
    finally:
        shutil.rmtree(appdata, ignore_errors=True)
        shutil.rmtree(data_dir, ignore_errors=True)
    print(f"===== smoke exit {proc.returncode} =====")
    if proc.returncode != 0:
        raise RuntimeError(f"候选 --smoke-test 失败，exit={proc.returncode}")
    return proc.returncode


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="隔离跑 tests/test_*.py；--build 时另建独立候选 onedir，校验版本后 --smoke-test 启动候选，不覆盖根目录程序。")
    p.add_argument("--build", action="store_true",
                   help="测试全部通过后构建候选包，校验内嵌版本，再隔离启动候选 --smoke-test")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    python = sys.executable
    print(f"verify_release  interpreter={python}")
    print(f"project={_ROOT}")
    root_before = _snapshot_root_program()

    rc = run_all_tests(python=python)
    if rc != 0:
        if args.build:
            print("[STOP] 测试失败，跳过 --build")
        return rc

    if not args.build:
        print("未传 --build，跳过打包。")
        _assert_root_untouched(root_before)
        return 0

    try:
        candidate = build_candidate(python=python)
        verify_candidate_version(candidate)
        smoke_candidate(candidate, language="zh")
        smoke_candidate(candidate, language="en")
        _assert_root_untouched(root_before)
    except Exception as e:
        print(f"[FAIL] {e}")
        return 1

    print("\n[OK] 候选目录（未复制到仓库根目录，未启动根目录程序）：")
    print(candidate)
    return 0


if __name__ == "__main__":
    sys.exit(main())
