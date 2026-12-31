# -*- coding: utf-8 -*-
"""把已验收的候选 onedir 安装到本项目根目录。只替换 EXE 与 _internal。

用法：
    python tools/install_candidate.py src/dist/candidate_<时间戳>/Echo's Wallpaper

不备份旧版。同卷暂存后重命名切换：先放好新 _internal，最后放新 EXE。
失败精确回滚。旧程序占用或探测失败则拒绝，绝不杀进程。不改 data/。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_PROJECT = os.path.dirname(_TOOLS)
_APP_NAME = "Echo's Wallpaper"
_EXE_NAME = _APP_NAME + ".exe"
_DIST = os.path.join(_PROJECT, "src", "dist")

if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import verify_release as vr  # noqa: E402


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def _is_link(path):
    if not os.path.lexists(path):
        return False
    if os.path.islink(path):
        return True
    if os.name == "nt":
        try:
            import ctypes
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
            return attrs != -1 and bool(attrs & 0x400)
        except Exception as e:
            raise RuntimeError(f"无法判断是否为链接目录: {path}") from e
    return False


def _reject_links(*paths):
    for path in paths:
        if _is_link(path):
            raise RuntimeError(f"拒绝链接路径: {path}")


def _overlaps(a, b):
    a, b = _norm(a), _norm(b)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def _reject_overlap(candidate_dir, root):
    cand = _norm(candidate_dir)
    dest = _norm(root)
    if cand == dest:
        raise RuntimeError("候选目录与安装根目录相同，拒绝互相覆盖")
    # 安装根若落在候选程序目录内，替换会毁掉候选自身
    if dest.startswith(cand + os.sep):
        raise RuntimeError("安装根目录位于候选程序内，拒绝互相覆盖")
    cand_exe = os.path.join(candidate_dir, _EXE_NAME)
    cand_internal = os.path.join(candidate_dir, "_internal")
    root_exe = os.path.join(root, _EXE_NAME)
    root_internal = os.path.join(root, "_internal")
    # 只比较将被替换的根 EXE/_internal 与候选程序文件，允许候选位于项目根下
    for left in (cand_exe, cand_internal, candidate_dir):
        for right in (root_exe, root_internal):
            if _overlaps(left, right):
                raise RuntimeError("候选与安装目标路径重叠，拒绝互相覆盖")


def running_exe(exe_path):
    """精确检测目标 EXE 是否在运行。探测失败抛异常，不打印其它进程路径。"""
    want = _norm(exe_path)
    if not os.path.isfile(exe_path):
        return False
    if os.name != "nt":
        raise RuntimeError("占用探测失败：仅支持 Windows")
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        raise RuntimeError("占用探测失败：无法创建进程快照")
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            raise RuntimeError("占用探测失败：无法枚举进程")
        target_name = os.path.basename(exe_path).lower()
        while True:
            if entry.szExeFile.lower() == target_name:
                handle = kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION, False, entry.th32ProcessID)
                if not handle:
                    raise RuntimeError("占用探测失败：无法打开同名进程")
                try:
                    buf = ctypes.create_unicode_buffer(32768)
                    size = wintypes.DWORD(len(buf))
                    ok = kernel32.QueryFullProcessImageNameW(
                        handle, 0, buf, ctypes.byref(size))
                    if not ok:
                        raise RuntimeError("占用探测失败：无法读取同名进程路径")
                    if _norm(buf.value) == want:
                        return True
                finally:
                    kernel32.CloseHandle(handle)
            if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return False


def _rename(src, dst):
    for i in range(5):
        try:
            os.rename(src, dst)
            return
        except (PermissionError, OSError):
            if i == 4:
                raise
            time.sleep(0.1 * (i + 1))


def _file_meta(path):
    if not os.path.isfile(path):
        return None
    st = os.stat(path)
    return (st.st_size, getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))


def _data_snapshot(data_dir):
    """只看 data 是否存在、第一层名字，以及冷热主备配置的大小与时间。"""
    exists = os.path.isdir(data_dir)
    if not exists:
        return (False, (), None, None, None, None)
    names = tuple(sorted(os.listdir(data_dir)))
    settings = _file_meta(os.path.join(data_dir, "settings.json"))
    bak = _file_meta(os.path.join(data_dir, "settings.json.bak"))
    lib = _file_meta(os.path.join(data_dir, "library_state.json"))
    lib_bak = _file_meta(os.path.join(data_dir, "library_state.json.bak"))
    return (True, names, settings, bak, lib, lib_bak)


def _rollback(state):
    """按已完成步骤精确回滚。回滚失败时保留唯一可恢复文件。"""
    errors = []
    root_exe = state["root_exe"]
    root_internal = state["root_internal"]
    stage = state["stage"]
    try:
        if state["placed_exe"] and os.path.lexists(root_exe):
            failed_exe = os.path.join(stage, "failed_new.exe")
            if os.path.lexists(failed_exe):
                os.remove(failed_exe)
            _rename(root_exe, failed_exe)
            state["placed_exe"] = False
    except Exception as e:
        errors.append(f"移走新 EXE 失败: {e}")
    try:
        if state["placed_internal"] and os.path.isdir(root_internal):
            failed_internal = os.path.join(stage, "failed_new_internal")
            if os.path.isdir(failed_internal):
                shutil.rmtree(failed_internal)
            _rename(root_internal, failed_internal)
            state["placed_internal"] = False
    except Exception as e:
        errors.append(f"移走新 _internal 失败: {e}")
    try:
        old_internal = os.path.join(stage, "old_internal")
        if state["moved_old_internal"]:
            if os.path.isdir(root_internal):
                raise RuntimeError("回滚时根目录 _internal 仍被新文件占用")
            _rename(old_internal, root_internal)
            state["moved_old_internal"] = False
    except Exception as e:
        errors.append(f"恢复旧 _internal 失败: {e}")
    try:
        old_exe = os.path.join(stage, "old.exe")
        if state["moved_old_exe"]:
            if os.path.lexists(root_exe):
                raise RuntimeError("回滚时根目录 EXE 仍被新文件占用")
            _rename(old_exe, root_exe)
            state["moved_old_exe"] = False
    except Exception as e:
        errors.append(f"恢复旧 EXE 失败: {e}")
    if errors:
        raise RuntimeError("回滚失败，已保留可恢复文件: " + "; ".join(errors))
    # 旧文件已回到原位后，尽最大努力清理暂存的新文件（占用不视为回滚失败）
    for name in ("new.exe", "failed_new.exe"):
        path = os.path.join(stage, name)
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    for name in ("new_internal", "failed_new_internal"):
        path = os.path.join(stage, name)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)


def install(candidate_dir, root, check_version=True, fail_at=None):
    """内部安装入口。测试可传入临时目录；fail_at 仅用于注入阶段失败。"""
    candidate_dir = os.path.abspath(candidate_dir)
    root = os.path.abspath(root)
    cand_exe = os.path.join(candidate_dir, _EXE_NAME)
    cand_internal = os.path.join(candidate_dir, "_internal")
    root_exe = os.path.join(root, _EXE_NAME)
    root_internal = os.path.join(root, "_internal")
    data_dir = os.path.join(root, "data")

    if not os.path.isfile(cand_exe) or not os.path.isdir(cand_internal):
        raise RuntimeError(f"候选目录缺少 EXE 或 _internal: {candidate_dir}")
    _reject_overlap(candidate_dir, root)
    _reject_links(candidate_dir, cand_exe, cand_internal, root, root_exe, root_internal)

    if check_version:
        src_ver = vr.read_source_app_version()
        frozen_ver = vr.read_frozen_app_version(cand_exe)
        print(f"源码 APP_VERSION={src_ver}")
        print(f"候选内嵌 APP_VERSION={frozen_ver}")
        if frozen_ver != src_ver:
            raise RuntimeError(
                f"候选版本与源码不一致: frozen={frozen_ver!r} source={src_ver!r}")

    try:
        occupied = running_exe(root_exe)
    except Exception as e:
        raise RuntimeError(f"占用探测失败，拒绝安装: {e}") from e
    if occupied:
        raise RuntimeError(
            "旧程序仍在运行。请从托盘图标退出后再安装，本工具不会结束进程。")

    data_before = _data_snapshot(data_dir)

    stage = tempfile.mkdtemp(prefix="wp_stage_", dir=root)
    state = {
        "stage": stage,
        "root_exe": root_exe,
        "root_internal": root_internal,
        "moved_old_exe": False,
        "moved_old_internal": False,
        "placed_internal": False,
        "placed_exe": False,
    }
    try:
        shutil.copy2(cand_exe, os.path.join(stage, "new.exe"))
        shutil.copytree(cand_internal, os.path.join(stage, "new_internal"))
        if fail_at == "staged":
            raise RuntimeError("injected fail_at=staged")

        if os.path.isfile(root_exe):
            _rename(root_exe, os.path.join(stage, "old.exe"))
            state["moved_old_exe"] = True
        if fail_at == "moved_exe":
            raise RuntimeError("injected fail_at=moved_exe")

        if os.path.isdir(root_internal):
            _rename(root_internal, os.path.join(stage, "old_internal"))
            state["moved_old_internal"] = True
        if fail_at == "moved_internal":
            raise RuntimeError("injected fail_at=moved_internal")

        _rename(os.path.join(stage, "new_internal"), root_internal)
        state["placed_internal"] = True
        if fail_at == "placed_internal":
            raise RuntimeError("injected fail_at=placed_internal")

        _rename(os.path.join(stage, "new.exe"), root_exe)
        state["placed_exe"] = True
        if fail_at == "placed_exe":
            raise RuntimeError("injected fail_at=placed_exe")

        if not os.path.isfile(root_exe) or not os.path.isdir(root_internal):
            raise RuntimeError("替换后根目录 EXE 或 _internal 缺失")
        if _data_snapshot(data_dir) != data_before:
            raise RuntimeError("安装过程改动了 data/，已视为失败")
    except Exception:
        try:
            _rollback(state)
        except Exception as rb:
            raise RuntimeError(f"安装失败且回滚失败: {rb}") from rb
        shutil.rmtree(stage, ignore_errors=True)
        raise

    try:
        shutil.rmtree(stage)
    except Exception as e:
        print(f"[OK] 已更新到 {root}，但暂存清理失败，有残留: {stage} ({e})")
        raise RuntimeError(f"已更新，但暂存清理失败，有残留: {stage}") from e
    print(f"[OK] 已安装到 {root}")
    return stage


def _cli_candidate_ok(candidate_dir):
    cand = os.path.abspath(candidate_dir)
    try:
        rel = os.path.relpath(cand, _DIST)
    except ValueError:
        return False
    parts = rel.split(os.sep)
    return (len(parts) == 2 and parts[0].startswith("candidate_")
            and parts[1] == _APP_NAME and ".." not in parts)


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="安装本项目候选程序到项目根目录，仅替换 EXE 与 _internal。")
    p.add_argument("candidate", help="必须是 src/dist/candidate_*/Echo's Wallpaper")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        if not _cli_candidate_ok(args.candidate):
            raise RuntimeError(
                "CLI 只允许本项目 src/dist/candidate_*/Echo's Wallpaper")
        install(args.candidate, _PROJECT, check_version=True)
    except Exception as e:
        print(f"[FAIL] {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
