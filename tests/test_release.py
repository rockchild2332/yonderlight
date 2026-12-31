# -*- coding: utf-8 -*-
"""发布安装与 --smoke-test 隔离测试。只用临时目录，不碰根目录程序/真实 data。"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(_BASE, "tools")
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _TOOLS)

import install_candidate as ic  # noqa: E402

FAILS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(info)) if info else ""))
    if not cond:
        FAILS.append(name)


def _mk_tree(root, exe_bytes, internal_text, data_text='{"keep":1}'):
    os.makedirs(os.path.join(root, "_internal"), exist_ok=True)
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, ic._EXE_NAME), "wb") as f:
        f.write(exe_bytes)
    with open(os.path.join(root, "_internal", "mark.txt"), "w", encoding="utf-8") as f:
        f.write(internal_text)
    with open(os.path.join(root, "data", "settings.json"), "w", encoding="utf-8") as f:
        f.write(data_text)
    with open(os.path.join(root, "keep.txt"), "w", encoding="utf-8") as f:
        f.write("keep")


def _read(path, binary=False):
    with open(path, "rb" if binary else "r", encoding=None if binary else "utf-8") as f:
        return f.read()


def _stage_left(root):
    return [n for n in os.listdir(root) if n.startswith("wp_stage_")]


def test_upgrade_and_no_backup():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    try:
        root = os.path.join(base, "root")
        cand = os.path.join(base, "cand")
        _mk_tree(root, b"OLD", "old")
        _mk_tree(cand, b"NEW", "new")
        ic.install(cand, root, check_version=False)
        check("升级后 EXE 为新文件", _read(os.path.join(root, ic._EXE_NAME), True) == b"NEW")
        check("升级后 _internal 为新文件",
              _read(os.path.join(root, "_internal", "mark.txt")) == "new")
        check("升级不改临时 data",
              _read(os.path.join(root, "data", "settings.json")) == '{"keep":1}')
        check("升级不改其它文件", _read(os.path.join(root, "keep.txt")) == "keep")
        check("成功后不留 backup 目录", not os.path.isdir(os.path.join(root, "backup")))
        check("成功后不留暂存目录", not _stage_left(root), str(_stage_left(root)))
        check("候选目录仍在", os.path.isfile(os.path.join(cand, ic._EXE_NAME)))
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_stage_rollbacks():
    for stage in ("staged", "moved_exe", "moved_internal", "placed_internal", "placed_exe"):
        base = tempfile.mkdtemp(prefix="wp_rel_")
        try:
            root = os.path.join(base, "root")
            cand = os.path.join(base, "cand")
            _mk_tree(root, b"OLD", "old")
            _mk_tree(cand, b"NEW", "new")
            failed = False
            try:
                ic.install(cand, root, check_version=False, fail_at=stage)
            except Exception:
                failed = True
            check(f"{stage} 失败会抛错", failed)
            check(f"{stage} 回滚后旧 EXE 仍在",
                  _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")
            check(f"{stage} 回滚后旧 _internal 仍在",
                  _read(os.path.join(root, "_internal", "mark.txt")) == "old")
            check(f"{stage} 回滚不改 data",
                  _read(os.path.join(root, "data", "settings.json")) == '{"keep":1}')
            check(f"{stage} 失败后不留 backup",
                  not os.path.isdir(os.path.join(root, "backup")))
            check(f"{stage} 失败后不留暂存", not _stage_left(root), str(_stage_left(root)))
        finally:
            shutil.rmtree(base, ignore_errors=True)


def test_reject_paths_and_links():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    try:
        root = os.path.join(base, "root")
        cand = os.path.join(base, "cand")
        _mk_tree(root, b"OLD", "old")
        _mk_tree(cand, b"NEW", "new")
        same = False
        try:
            ic.install(root, root, check_version=False)
        except Exception:
            same = True
        check("拒绝同路径安装", same)
        check("同路径拒绝后旧 EXE 未动",
              _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")

        nested = os.path.join(root, "_internal", "nested_cand")
        _mk_tree(nested, b"NEW", "new")
        overlap = False
        try:
            ic.install(nested, root, check_version=False)
        except Exception:
            overlap = True
        check("拒绝互相覆盖路径", overlap)

        cli_bad = ic.main([cand])
        check("CLI 拒绝非 candidate_* 路径", cli_bad == 1)

        linked = os.path.join(base, "linked_cand")
        os.makedirs(linked)
        shutil.copy2(os.path.join(cand, ic._EXE_NAME), os.path.join(linked, ic._EXE_NAME))
        junction = os.path.join(linked, "_internal")
        mk = subprocess.run(
            ["cmd", "/c", "mklink", "/J", junction, os.path.join(cand, "_internal")],
            capture_output=True, text=True, encoding="oem", errors="replace")
        if mk.returncode != 0:
            check("拒绝链接目录", False, mk.stdout + mk.stderr)
        else:
            rejected = False
            try:
                ic.install(linked, root, check_version=False)
            except Exception:
                rejected = True
            check("拒绝链接目录", rejected)
            check("链接拒绝后旧 EXE 未动",
                  _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_version_mismatch_and_occupied():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    proc = None
    try:
        root = os.path.join(base, "root")
        cand = os.path.join(base, "cand")
        _mk_tree(root, b"OLD", "old")
        _mk_tree(cand, b"NEW", "new")
        bad_ver = False
        try:
            ic.install(cand, root, check_version=True)
        except Exception:
            bad_ver = True
        check("一开始版本不符则拒绝", bad_ver)
        check("版本拒绝后旧 EXE 未动",
              _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")

        fake_exe = os.path.join(root, ic._EXE_NAME)
        shutil.copy2(r"C:\Windows\System32\ping.exe", fake_exe)
        proc = subprocess.Popen(
            [fake_exe, "-t", "127.0.0.1"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)
        occupied = False
        try:
            ic.install(cand, root, check_version=False)
        except Exception as e:
            occupied = "仍在运行" in str(e)
        check("占用中拒绝安装", occupied)
        check("占用拒绝后 data 未改",
              _read(os.path.join(root, "data", "settings.json")) == '{"keep":1}')
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        shutil.rmtree(base, ignore_errors=True)


def test_occupancy_probe_failure():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    orig = ic.running_exe
    try:
        root = os.path.join(base, "root")
        cand = os.path.join(base, "cand")
        _mk_tree(root, b"OLD", "old")
        _mk_tree(cand, b"NEW", "new")

        def boom(_path):
            raise RuntimeError("probe down")

        ic.running_exe = boom
        failed = False
        try:
            ic.install(cand, root, check_version=False)
        except Exception as e:
            failed = "占用探测失败" in str(e)
        check("探测占用失败则拒绝", failed)
        check("探测失败后旧 EXE 未动",
              _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")
    finally:
        ic.running_exe = orig
        shutil.rmtree(base, ignore_errors=True)


def _mk_project_layout(proj, exe_bytes, internal_text):
    cand = os.path.join(proj, "src", "dist", "candidate_20261224_204500", ic._APP_NAME)
    os.makedirs(cand, exist_ok=True)
    _mk_tree(proj, exe_bytes, internal_text)
    _mk_tree(cand, b"NEW", "new")
    return cand


def test_real_layout_overlap_and_cli():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    old_project, old_dist = ic._PROJECT, ic._DIST
    old_src, old_frz = ic.vr.read_source_app_version, ic.vr.read_frozen_app_version
    # A source-only fresh clone legitimately has no installed executable.
    import hashlib

    def root_exe_fingerprint():
        path = os.path.join(_BASE, ic._EXE_NAME)
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as f:
            return (os.path.getsize(path), os.stat(path).st_mtime_ns,
                    hashlib.file_digest(f, "sha256").hexdigest())

    before = root_exe_fingerprint()
    try:
        proj = os.path.join(base, "proj")
        cand = _mk_project_layout(proj, b"OLD", "old")
        ic._PROJECT = proj
        ic._DIST = os.path.join(proj, "src", "dist")
        ic.vr.read_source_app_version = lambda path=None: "9.9.9"
        ic.vr.read_frozen_app_version = lambda exe: "9.9.9"

        check("真实布局 CLI 路径合法", ic._cli_candidate_ok(cand))
        overlap_ok = True
        try:
            ic._reject_overlap(cand, proj)
        except Exception as e:
            overlap_ok = False
            check("真实布局不因项目根包含候选而误判重叠", False, e)
        if overlap_ok:
            check("真实布局不因项目根包含候选而误判重叠", True)

        rc = ic.main([cand])
        check("真实布局 CLI 安装成功", rc == 0, rc)
        check("CLI 后根 EXE 已替换", _read(os.path.join(proj, ic._EXE_NAME), True) == b"NEW")
        check("CLI 后根 _internal 已替换",
              _read(os.path.join(proj, "_internal", "mark.txt")) == "new")
        check("CLI 不改临时 data",
              _read(os.path.join(proj, "data", "settings.json")) == '{"keep":1}')
        check("CLI 不留暂存", not _stage_left(proj), str(_stage_left(proj)))
        check("CLI 不留 backup", not os.path.isdir(os.path.join(proj, "backup")))
        check("真实仓库 EXE 未被这次 CLI 碰到（允许尚未安装）",
              before == root_exe_fingerprint())
    finally:
        ic._PROJECT, ic._DIST = old_project, old_dist
        ic.vr.read_source_app_version = old_src
        ic.vr.read_frozen_app_version = old_frz
        shutil.rmtree(base, ignore_errors=True)


def test_real_layout_rollback():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    try:
        proj = os.path.join(base, "proj")
        cand = _mk_project_layout(proj, b"OLD", "old")
        failed = False
        try:
            ic.install(cand, proj, check_version=False, fail_at="placed_internal")
        except Exception:
            failed = True
        check("真实布局回滚会失败返回", failed)
        check("真实布局回滚后旧 EXE 仍在",
              _read(os.path.join(proj, ic._EXE_NAME), True) == b"OLD")
        check("真实布局回滚后旧 _internal 仍在",
              _read(os.path.join(proj, "_internal", "mark.txt")) == "old")
        check("真实布局回滚不改 data",
              _read(os.path.join(proj, "data", "settings.json")) == '{"keep":1}')
        check("真实布局回滚不留暂存", not _stage_left(proj), str(_stage_left(proj)))
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_data_mtime_and_settings_guard():
    base = tempfile.mkdtemp(prefix="wp_rel_")
    orig_rename = ic._rename
    orig_running = ic.running_exe
    try:
        root = os.path.join(base, "root")
        cand = os.path.join(base, "cand")
        _mk_tree(root, b"OLD", "old")
        _mk_tree(cand, b"NEW", "new")
        data_dir = os.path.join(root, "data")
        settings = os.path.join(data_dir, "settings.json")
        bak = os.path.join(data_dir, "settings.json.bak")
        with open(bak, "w", encoding="utf-8") as f:
            f.write('{"bak":1}')
        ic.running_exe = lambda _p: False

        def bump_dir_mtime(src, dst):
            os.utime(data_dir, (1, 1))
            return orig_rename(src, dst)

        ic._rename = bump_dir_mtime
        ic.install(cand, root, check_version=False)
        check("仅 data 目录 mtime 变化仍安装成功",
              _read(os.path.join(root, ic._EXE_NAME), True) == b"NEW")
        check("仅 mtime 变化不改 settings.json",
              _read(settings) == '{"keep":1}')
        check("仅 mtime 变化不改 settings.json.bak",
              _read(bak) == '{"bak":1}')

        # 恢复旧程序后再测配置变更拒绝
        with open(os.path.join(root, ic._EXE_NAME), "wb") as f:
            f.write(b"OLD")
        with open(os.path.join(root, "_internal", "mark.txt"), "w", encoding="utf-8") as f:
            f.write("old")
        before_settings = _read(settings)
        before_bak = _read(bak)

        def mutate_settings(src, dst):
            with open(settings, "w", encoding="utf-8") as f:
                f.write('{"keep":2,"changed":true}')
            return orig_rename(src, dst)

        ic._rename = mutate_settings
        failed = False
        try:
            ic.install(cand, root, check_version=False)
        except Exception as e:
            failed = "data" in str(e)
        check("关键配置变化则拒绝安装", failed)
        check("配置变化拒绝后程序回滚到旧 EXE",
              _read(os.path.join(root, ic._EXE_NAME), True) == b"OLD")
        check("配置变化拒绝后程序回滚到旧 _internal",
              _read(os.path.join(root, "_internal", "mark.txt")) == "old")
        check("回滚不改用户 settings.json",
              _read(settings) == '{"keep":2,"changed":true}')
        check("回滚不改用户 settings.json.bak", _read(bak) == before_bak)
        check("回滚前用户配置确实已变", before_settings != _read(settings))
    finally:
        ic._rename = orig_rename
        ic.running_exe = orig_running
        shutil.rmtree(base, ignore_errors=True)


def test_smoke_inject_nonzero():
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["WP_SMOKE_TEST_INJECT"] = "1"
    appdata = tempfile.mkdtemp(prefix="wp_rel_appdata_")
    data = tempfile.mkdtemp(prefix="wp_rel_data_")
    env["APPDATA"] = appdata
    env["WP_DATA_DIR"] = data
    try:
        proc = subprocess.run(
            [sys.executable, os.path.join(_SRC, "wallpaper_picker_gui.py"), "--smoke-test"],
            cwd=_BASE, env=env, timeout=20)
        check("注入 Tk 异常后 --smoke-test 非零", proc.returncode != 0, proc.returncode)
    finally:
        shutil.rmtree(appdata, ignore_errors=True)
        shutil.rmtree(data, ignore_errors=True)


def test_smoke_success_isolated():
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env.pop("WP_SMOKE_TEST_INJECT", None)
    appdata = tempfile.mkdtemp(prefix="wp_rel_appdata_")
    data = tempfile.mkdtemp(prefix="wp_rel_data_")
    env["APPDATA"] = appdata
    env["WP_DATA_DIR"] = data
    root_exe = os.path.join(_BASE, ic._EXE_NAME)
    before = os.path.getmtime(root_exe) if os.path.isfile(root_exe) else None
    try:
        proc = subprocess.run(
            [sys.executable, os.path.join(_SRC, "wallpaper_picker_gui.py"), "--smoke-test"],
            cwd=_BASE, env=env, timeout=20)
        check("隔离 --smoke-test 满 6s 退出 0", proc.returncode == 0, proc.returncode)
        after = os.path.getmtime(root_exe) if os.path.isfile(root_exe) else None
        check("smoke 未改根目录 EXE", before == after)
    finally:
        shutil.rmtree(appdata, ignore_errors=True)
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    print(f"== 收集到 {len(tests)} 个测试函数\n")
    for fn in tests:
        try:
            fn()
        except Exception as e:
            FAILS.append(f"{fn.__name__} 异常: {e!r}")
            print(f"FAIL {fn.__name__} 抛出异常  {e!r}")
    print("\n== RESULT: " + ("ALL PASS" if not FAILS else "FAILED: " + ", ".join(FAILS)))
    sys.exit(0 if not FAILS else 1)
