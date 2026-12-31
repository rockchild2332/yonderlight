# -*- coding: utf-8 -*-
"""桌面系统适配层自测：单实例、自启、遗留任务、唤醒、守护、托盘。

跑法：
    python tests/test_desktop.py

隔离约定：
  · 导入任何项目模块之前设置临时 WP_DATA_DIR 与 APPDATA
  · 不 import wallpaper_picker_gui / Tk
  · 注册表、计划任务、schtasks、pystray、壁纸重播全部用替身
  · 不碰真实自启、托盘、用户 data、桌面壁纸
"""
import os
import sys
import tempfile
import threading
import time
import types

_TMP_DATA = tempfile.mkdtemp(prefix="wp_desktop_data_")
_TMP_APPDATA = tempfile.mkdtemp(prefix="wp_desktop_appdata_")
os.environ["WP_DATA_DIR"] = _TMP_DATA
os.environ["APPDATA"] = _TMP_APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

import wp_const as C
import wp_desktop as D
import wp_tray as T

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    KEY_ALL_ACCESS = 983103
    REG_SZ = 1

    def __init__(self):
        self.values = {}
        self.open_access = []

    class _Key:
        def __init__(self, store):
            self.store = store

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def OpenKey(self, root, path, *a, **k):
        if path != D._RUN_KEY:
            raise OSError("unexpected key")
        access = k.get("access") if "access" in k else (a[1] if len(a) >= 2 else None)
        self.open_access.append(access)
        return self._Key(self.values)

    def QueryValueEx(self, key, name):
        if name not in key.store:
            raise OSError("not found")
        return key.store[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, typ, value):
        key.store[name] = value

    def DeleteValue(self, key, name):
        if name not in key.store:
            raise FileNotFoundError(name)
        del key.store[name]


def _install_fake_winreg():
    fake = FakeWinreg()
    D.winreg = fake
    return fake


def test_isolation():
    check("ISO1 DATA_DIR 指向临时目录",
          os.path.normcase(os.path.abspath(C.DATA_DIR))
          == os.path.normcase(os.path.abspath(_TMP_DATA)),
          C.DATA_DIR)
    check("ISO2 APPDATA 指向临时目录",
          os.path.normcase(os.path.abspath(os.environ.get("APPDATA", "")))
          == os.path.normcase(os.path.abspath(_TMP_APPDATA)))
    check("ISO3 未导入 GUI / Tk",
          "wallpaper_picker_gui" not in sys.modules
          and "tkinter" not in sys.modules)
    check("ISO4 新模块不用 import *",
          "from wp_const import *" not in open(
              os.path.join(_SRC, "wp_desktop.py"), encoding="utf-8").read()
          and "from wp_const import *" not in open(
              os.path.join(_SRC, "wp_tray.py"), encoding="utf-8").read())
    desk_src = open(os.path.join(_SRC, "wp_desktop.py"), encoding="utf-8").read()
    tray_src = open(os.path.join(_SRC, "wp_tray.py"), encoding="utf-8").read()
    check("ISO5 系统模块不反向导入 GUI",
          "import wallpaper_picker_gui" not in desk_src
          and "import wallpaper_picker_gui" not in tray_src
          and "from wallpaper_picker_gui" not in desk_src
          and "from wallpaper_picker_gui" not in tray_src
          and "import tkinter" not in desk_src
          and "import tkinter" not in tray_src)
    check("ISO6 开发形态自启脚本是 wallpaper_picker_gui.py",
          D.autostart_entry_script().endswith("wallpaper_picker_gui.py")
          and os.path.basename(D.autostart_entry_script())
          == "wallpaper_picker_gui.py")
    cmd = D._autostart_expected_cmd(False)
    check("ISO7 自启命令不含 wp_desktop.py / wp_tray.py",
          "wp_desktop.py" not in cmd and "wp_tray.py" not in cmd, cmd)
    check("ISO8 开发形态命令含主入口脚本",
          C.IS_FROZEN or "wallpaper_picker_gui.py" in cmd, cmd)


def test_autostart_cmd_and_registry():
    fake = _install_fake_winreg()
    cmd_off = D._autostart_expected_cmd(False)
    cmd_on = D._autostart_expected_cmd(True)
    check("AS-CMD1 startup_show 关 → 带 --minimized",
          "--minimized" in cmd_off, cmd_off)
    check("AS-CMD2 startup_show 开 → 不带 --minimized",
          "--minimized" not in cmd_on, cmd_on)
    check("AS-REG1 未写入时 registered 为 None",
          D._autostart_registered() is None)
    check("AS-REG2 未写入时 state 为 False", D._autostart_state() is False)
    D._autostart_on(False)
    check("AS-REG3 开启后写入假注册表",
          fake.values.get(C.APP_NAME) == cmd_off, fake.values)
    check("AS-REG4 state 为 True", D._autostart_state() is True)
    repaired = []
    D._repair_autostart(True, on_repaired=lambda: repaired.append(1))
    check("AS-REG5 --minimized 与 startup_show 不符时自愈重写",
          fake.values.get(C.APP_NAME) == cmd_on, fake.values.get(C.APP_NAME))
    check("AS-REG6 自愈成功走回调", repaired == [1])
    fake.values[C.APP_NAME] = r'"C:\old\python.exe" "C:\old\wp_desktop.py" --minimized'
    D._repair_autostart(False)
    check("AS-REG7 旧路径/错误脚本被修回主入口",
          "wallpaper_picker_gui.py" in fake.values.get(C.APP_NAME, "")
          or C.IS_FROZEN,
          fake.values.get(C.APP_NAME))
    fake.open_access.clear()
    D._autostart_off()
    check("AS-REG8 关闭后删除假注册表项",
          C.APP_NAME not in fake.values)
    check("AS-REG8b _autostart_off 使用最小权限 KEY_SET_VALUE 而非 KEY_ALL_ACCESS",
          fake.open_access == [FakeWinreg.KEY_SET_VALUE],
          fake.open_access)
    D._autostart_off()
    check("AS-REG9 重复关闭不抛", True)

    _saved_winreg = D.winreg
    try:
        D.winreg = None
        check("AS-REG10 非 Windows(winreg=None) 下 _autostart_on/_off 返回 False",
              D._autostart_on(False) is False and D._autostart_off() is False)
    finally:
        D.winreg = _saved_winreg

    frozen_cmd = None
    _saved_frozen = D.IS_FROZEN
    try:
        D.IS_FROZEN = True
        frozen_cmd = D._autostart_expected_cmd(False)
    finally:
        D.IS_FROZEN = _saved_frozen
    check("AS-CMD3 frozen 形态自启只指向 sys.executable",
          frozen_cmd == f'"{sys.executable}" --minimized', frozen_cmd)
    check("AS-CMD4 开发形态自启脚本仍是 wallpaper_picker_gui.py",
          C.IS_FROZEN or D.autostart_entry_script().endswith(
              os.path.join("src", "wallpaper_picker_gui.py"))
          or D.autostart_entry_script().endswith("wallpaper_picker_gui.py"),
          D.autostart_entry_script())


def test_com_hresult_and_legacy_cleanup():
    class _Err(Exception):
        def __init__(self, hr, excepinfo=None):
            super().__init__(hr)
            self.args = (hr, "x", None, None)
            self.hresult = hr
            if excepinfo is not None:
                self.excepinfo = excepinfo

    direct = _Err(0x80070002)
    wrapped = _Err(0x80020009, (0, None, None, None, 0, -2147024894))
    denied = _Err(0x80070005)
    check("COM1 未包裹 FILE_NOT_FOUND", D._is_task_not_found(direct))
    check("COM2 包裹形态 FILE_NOT_FOUND", D._is_task_not_found(wrapped),
          hex(D._com_hresult(wrapped) or 0))
    check("COM3 权限不足不误判为不存在",
          D._is_access_denied(denied) and not D._is_task_not_found(denied))

    schtasks_calls = []

    class _FakeFolder:
        def __init__(self, mode):
            self.mode = mode
            self.deleted = []
            self.stopped = []

        def GetTask(self, name):
            if self.mode == "missing":
                raise wrapped
            if self.mode == "denied":
                raise denied
            task = types.SimpleNamespace()
            task.State = 3 if self.mode == "running" else 2
            ole = types.SimpleNamespace()

            def _invoke(a, dispid, b, c):
                self.stopped.append(dispid)
            ole.Invoke = _invoke
            task._oleobj_ = ole
            return task

        def DeleteTask(self, name, flags):
            self.deleted.append((name, flags))

    folders = {}

    def _install_com(mode):
        folder = _FakeFolder(mode)
        folders["cur"] = folder

        class _Svc:
            def Connect(self):
                pass

            def GetFolder(self, _):
                return folder

        fake_client = types.ModuleType("win32com.client")
        fake_client.Dispatch = lambda *_a, **_k: _Svc()
        fake_pkg = types.ModuleType("win32com")
        fake_pkg.client = fake_client
        sys.modules["win32com"] = fake_pkg
        sys.modules["win32com.client"] = fake_client
        return folder

    import subprocess as _sp
    real_run = _sp.run

    def _fake_run(*a, **k):
        schtasks_calls.append(a)
        return types.SimpleNamespace(returncode=1, stderr=b"blocked")

    _sp.run = _fake_run
    try:
        D._cleanup_legacy_task_done = False
        _install_com("missing")
        D._cleanup_legacy_task()
        check("LEG1 任务不存在时不跑 schtasks", not schtasks_calls,
              schtasks_calls)
        check("LEG2 幂等：第二次直接返回",
              D._cleanup_legacy_task_done is True)
        D._cleanup_legacy_task()

        D._cleanup_legacy_task_done = False
        schtasks_calls.clear()
        folder = _install_com("running")
        D._cleanup_legacy_task()
        check("LEG3 运行中任务先 Stop DISPID 0x11 再 Delete",
              folder.stopped == [0x11] and folder.deleted == [
                  ("EchoWallpaperStartup", 0)],
              f"stop={folder.stopped} del={folder.deleted}")
        check("LEG4 COM 成功删除后不跑 schtasks", not schtasks_calls)

        D._cleanup_legacy_task_done = False
        schtasks_calls.clear()
        _install_com("denied")
        D._cleanup_legacy_task()
        check("LEG5 权限不足不落入 schtasks", not schtasks_calls)

        D._cleanup_legacy_task_done = False
        schtasks_calls.clear()

        class _BoomFolder:
            def GetTask(self, name):
                raise RuntimeError("COM unavailable")

        class _BoomSvc:
            def Connect(self):
                raise RuntimeError("COM unavailable")

            def GetFolder(self, _):
                return _BoomFolder()

        fake_client = types.ModuleType("win32com.client")
        fake_client.Dispatch = lambda *_a, **_k: _BoomSvc()
        sys.modules["win32com.client"] = fake_client
        sys.modules["win32com"] = types.SimpleNamespace(client=fake_client)
        D._cleanup_legacy_task()
        check("LEG6 COM 不可用时走 schtasks 兜底（已被 mock）",
              len(schtasks_calls) == 1
              and schtasks_calls[0][0][:3] == ["schtasks", "/Delete", "/TN"],
              schtasks_calls)
    finally:
        _sp.run = real_run
        D._cleanup_legacy_task_done = False


def test_single_instance_and_wake_file():
    import socket
    orig_base = D._LOCK_PORT_BASE
    orig_lock = D._LOCK_FILE
    tmp_dir = tempfile.mkdtemp(prefix="wp_si_")
    try:
        lock_dir = os.path.join(tmp_dir, "lock_is_a_dir")
        os.makedirs(lock_dir, exist_ok=True)
        D._LOCK_FILE = lock_dir
        r = D._acquire_instance_file_lock()
        check("SL12 锁路径是目录时返回 False 而非 None", r is False, r)

        D._LOCK_PORT_BASE = 50110
        D._LOCK_FILE = os.path.join(tmp_dir, "instance.lock")
        D._single_instance_keepalive.clear()
        lock = D.single_instance()
        check("SL8 首次启动拿到锁", lock is not None)
        woke = {"n": 0}
        try:
            D.single_instance()
            check("SL9 第二实例应 SystemExit", False, "未退出")
        except SystemExit:
            check("SL9 第二实例退出", True)
            woke["n"] = 1
        check("SL9b 第二实例写下 WAKE_FILE",
              os.path.exists(C.WAKE_FILE), C.WAKE_FILE)
        lock.close()
        D._single_instance_keepalive.clear()

        lock2 = D.single_instance()
        check("SL10 释放后新实例可接手", lock2 is not None)
        lock2.close()
        D._single_instance_keepalive.clear()

        D._LOCK_PORT_BASE = 50120
        D._LOCK_FILE = os.path.join(tmp_dir, "instance2.lock")
        sq = socket.socket()
        try:
            sq.bind(("127.0.0.1", 50120))
            sq.listen(1)
        except OSError as e:
            print(f"     （SL11 跳过：端口 50120 不可用 {e}）")
            sq.close()
        else:
            try:
                lock3 = D.single_instance()
                check("SL11 端口被外部占用时文件锁仍允许启动",
                      lock3 is not None)
                lock3.close()
                D._single_instance_keepalive.clear()
            finally:
                sq.close()
        src = open(os.path.join(_SRC, "wp_desktop.py"), encoding="utf-8").read()
        check("SL4 端口路径不含 connect 探活",
              ".connect(" not in src.split("def single_instance")[1].split("def _autostart")[0])

        D._LOCK_PORT_BASE = 50210
        D._LOCK_FILE = os.path.join(tmp_dir, "instance5.lock")
        busy = []
        bind_err = None
        try:
            for i in range(5):
                s = socket.socket()
                s.bind(("127.0.0.1", 50210 + i))
                s.listen(1)
                busy.append(s)
        except OSError as e:
            bind_err = e
            for s in busy:
                try:
                    s.close()
                except Exception:
                    pass
            busy = []
        check("SL14 五个端口均可被测试占用", bind_err is None and len(busy) == 5,
              bind_err)
        if bind_err is None:
            try:
                lock5 = D.single_instance()
                check("SL14 文件锁已持有且 5 端口全忙仍继续启动",
                      lock5 is not None and lock5.fh is not None, lock5)
                check("SL14b 端口全忙时不占用端口套接字",
                      lock5 is not None and lock5.sock is None,
                      getattr(lock5, "sock", "missing"))
                try:
                    D.single_instance()
                    check("SL14c 文件锁仍挡住第二实例", False, "未退出")
                except SystemExit:
                    check("SL14c 文件锁仍挡住第二实例", True)
                lock5.close()
                D._single_instance_keepalive.clear()
                lock6 = D.single_instance()
                check("SL14d close 后释放文件锁，端口仍忙也可再启动",
                      lock6 is not None and lock6.fh is not None)
                lock6.close()
                D._single_instance_keepalive.clear()
            finally:
                for s in busy:
                    try:
                        s.close()
                    except Exception:
                        pass
    finally:
        D._LOCK_PORT_BASE = orig_base
        D._LOCK_FILE = orig_lock
        D._single_instance_keepalive.clear()
        try:
            if os.path.exists(C.WAKE_FILE):
                os.remove(C.WAKE_FILE)
        except OSError:
            pass


def test_wake_watch():
    hits = []
    stop = threading.Event()
    boot = time.time()
    with open(C.WAKE_FILE, "w") as f:
        f.write("stale")
    os.utime(C.WAKE_FILE, (boot - 10, boot - 10))
    t = threading.Thread(
        target=D._wake_watch,
        args=(lambda: hits.append("wake"),),
        kwargs={"boot_ts": boot, "poll_interval": 0.05, "stop_event": stop},
        daemon=True)
    t.start()
    time.sleep(0.2)
    check("WK1 启动前残留 WAKE_FILE 被清理",
          not os.path.exists(C.WAKE_FILE))
    check("WK2 清理残留不触发唤醒", hits == [])
    with open(C.WAKE_FILE, "w") as f:
        f.write(str(time.time()))
    deadline = time.time() + 1.5
    while time.time() < deadline and not hits:
        time.sleep(0.05)
    stop.set()
    t.join(1.0)
    check("WK3 启动后写入 WAKE_FILE 触发 on_wake 回调",
          hits == ["wake"], hits)

    hits2 = []
    stop2 = threading.Event()
    boot2 = time.time()
    time.sleep(0.02)
    with open(C.WAKE_FILE, "w") as f:
        f.write("later")
    os.utime(C.WAKE_FILE, (boot2 + 2, boot2 + 2))
    t2 = threading.Thread(
        target=D._wake_watch,
        args=(lambda: hits2.append("wake"),),
        kwargs={"boot_ts": boot2, "poll_interval": 0.05, "stop_event": stop2},
        daemon=True)
    t2.start()
    deadline = time.time() + 1.5
    while time.time() < deadline and not hits2:
        time.sleep(0.05)
    stop2.set()
    t2.join(1.0)
    check("WK4 启动后写入的 wake 不被当残留删掉",
          hits2 == ["wake"] and os.path.exists(C.WAKE_FILE), hits2)
    try:
        os.remove(C.WAKE_FILE)
    except OSError:
        pass

    # WK5：启动前残留 WAKE_FILE 删除抛 PermissionError 时绝不误触发唤醒
    hits3 = []
    stop3 = threading.Event()
    boot3 = time.time()
    with open(C.WAKE_FILE, "w") as f:
        f.write("locked_stale")
    os.utime(C.WAKE_FILE, (boot3 - 15, boot3 - 15))
    real_remove = D.os.remove
    rm_attempts = []

    def _deny_remove(path):
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(
                os.path.abspath(C.WAKE_FILE)):
            rm_attempts.append(path)
            raise PermissionError("file locked by av")
        return real_remove(path)

    D.os.remove = _deny_remove
    t3 = threading.Thread(
        target=D._wake_watch,
        args=(lambda: hits3.append("wake"),),
        kwargs={"boot_ts": boot3, "poll_interval": 0.04, "stop_event": stop3},
        daemon=True)
    try:
        t3.start()
        time.sleep(0.18)
        check("WK5a 残留 WAKE_FILE 删除抛 PermissionError 时不误触发唤醒",
              len(rm_attempts) == 1 and hits3 == [],
              (len(rm_attempts), hits3))
        # 启动后写入新时间戳，应正常唤醒
        with open(C.WAKE_FILE, "w") as f:
            f.write(str(time.time()))
        new_t = max(time.time(), boot3 + 1.0)
        os.utime(C.WAKE_FILE, (new_t, new_t))
        deadline = time.time() + 1.5
        while time.time() < deadline and not hits3:
            time.sleep(0.04)
        check("WK5b 启动后写入新时间戳仍正常触发唤醒",
              hits3 == ["wake"], hits3)
    finally:
        stop3.set()
        t3.join(1.0)
        D.os.remove = real_remove
        try:
            os.remove(C.WAKE_FILE)
        except OSError:
            pass


def test_boot_guard():
    calls = []
    sleeps = []

    def refresh_ok():
        calls.append("ok")
        return True, "mocked"

    def refresh_fail_then_ok():
        calls.append("try")
        if len(calls) < 2:
            return False, "not ready"
        return True, "ready"

    def sleeper(d):
        sleeps.append(d)

    ok = D._boot_wallpaper_guard(
        refresh_fn=refresh_ok, sleep_fn=sleeper, delays=(2, 4, 8))
    check("BG1 首次成功即结束", ok is True and calls == ["ok"] and sleeps == [2])

    calls.clear()
    sleeps.clear()
    ok2 = D._boot_wallpaper_guard(
        refresh_fn=refresh_fail_then_ok, sleep_fn=sleeper, delays=(2, 4, 8))
    check("BG2 失败后继续退避，成功即停",
          ok2 is True and calls == ["try", "try"] and sleeps == [2, 4],
          f"ok={ok2} calls={calls} sleeps={sleeps}")

    def boom():
        raise RuntimeError("spi down")

    calls.clear()
    sleeps.clear()
    ok3 = D._boot_wallpaper_guard(
        refresh_fn=boom, sleep_fn=sleeper, delays=(1, 1))
    check("BG3 重播抛异常被吞掉且继续",
          ok3 is False and sleeps == [1, 1])

    started = D.start_boot_wallpaper_guard(False, refresh_fn=refresh_ok)
    check("BG4 非 minimized 不启动守护", started is None)

    src = open(os.path.join(_SRC, "wp_desktop.py"), encoding="utf-8").read()
    check("BG5 默认退避序列仍是 2/4/8/15/25/40",
          "_BOOT_GUARD_DELAYS = (2, 4, 8, 15, 25, 40)" in src)

    # BG6：should_abort 为真时立即停止守护，不再重播
    calls.clear()
    sleeps.clear()
    aborted_flag = {"v": False}

    def _fail_once_then_abort():
        calls.append("try")
        aborted_flag["v"] = True
        return False, "wait"

    ok4 = D._boot_wallpaper_guard(
        refresh_fn=_fail_once_then_abort,
        sleep_fn=sleeper,
        delays=(2, 4, 8),
        should_abort=lambda: aborted_flag["v"])
    check("BG6 should_abort 返回 True 后立即中止不再重播",
          ok4 is True and calls == ["try"] and sleeps == [2, 4],
          f"ok={ok4} calls={calls} sleeps={sleeps}")

    # BG7：默认路径检测到 wp_wall.LAST_SCREEN_MAP 非空时立即中止不覆写多屏
    import wp_wall as _W
    orig_refresh = _W.refresh_current_wallpaper
    orig_map = dict(_W.LAST_SCREEN_MAP)
    default_calls = []
    sleeps.clear()
    try:
        _W.refresh_current_wallpaper = lambda: (default_calls.append(1), (True, "x"))[1]
        _W.LAST_SCREEN_MAP = {"mon1": "a.jpg", "mon2": "b.jpg"}
        ok5 = D._boot_wallpaper_guard(sleep_fn=sleeper, delays=(2, 4))
        check("BG7 默认路径 LAST_SCREEN_MAP 非空时直接中止不重播单屏壁纸",
              ok5 is True and default_calls == [] and sleeps == [2],
              f"ok={ok5} calls={default_calls} sleeps={sleeps}")
    finally:
        _W.refresh_current_wallpaper = orig_refresh
        _W.LAST_SCREEN_MAP = orig_map


def test_tray_status_text():
    now = 1_700_000_000.0
    on = {"auto_rotate": True, "interval_min": 60}
    check("TS6a 自动换图关闭",
          T.tray_status_text({"auto_rotate": False}, now=now)
          == "运行中 · 自动换图已关")
    check("TS6b 从未换过",
          T.tray_status_text({**on, "last_rotate": None}, now=now)
          == "运行中 · 即将首次换图")
    r = T.tray_status_text({**on, "last_rotate": now - 1}, now=now)
    check("TS6c 刚换过走分钟档", "分钟后换图" in r, r)
    r2 = T.tray_status_text(
        {**on, "last_rotate": now - 10, "next_rotate_attempt": now + 90},
        now=now)
    check("TS6d 退避倒计时", "分钟后重试换图" in r2, r2)
    r3 = T.tray_status_text(
        {**on, "last_rotate": now - 4000, "rotate_inflight": now - 5},
        now=now)
    check("TS6e inflight 显示正在换图", r3 == "运行中 · 正在换图…", r3)
    r4 = T.tray_status_text(
        {**on, "last_rotate": True}, now=now)
    check("TS6f bool 时间戳不当合法值",
          r4 == "运行中 · 即将首次换图", r4)
    r5 = T.tray_status_text(
        {**on, "last_rotate": now - 4000, "run_started_at": now - 10},
        now=now)
    check("TS6g 启动宽限内不报失败", r5 == "运行中 · 正在换图…", r5)
    r6 = T.tray_status_text(
        {**on, "last_rotate": now - 4000, "run_started_at": now - 1000},
        now=now)
    check("TS6h 超期且无宽限 → 失败退避",
          r6 == "运行中 · 换图失败，退避重试中", r6)
    check("TS6i 宽限已收紧到 15 秒",
          T._ROTATE_LATE_GRACE == 15 and T._ROTATE_BOOT_GRACE == 15,
          (T._ROTATE_LATE_GRACE, T._ROTATE_BOOT_GRACE))
    r7 = T.tray_status_text(
        {**on, "interval_min": 120, "last_rotate": now - (120 * 60 - 5390)},
        now=now)
    check("TS6j 5390 秒显示 1 小时 29 分钟",
          r7 == "运行中 · 1 小时 29 分钟后换图", r7)
    r8 = T.tray_status_text(
        {**on, "interval_min": 120, "last_rotate": now},
        now=now)
    check("TS6k 整 2 小时不带余分钟",
          r8 == "运行中 · 2 小时后换图", r8)
    r9 = T.tray_status_text(
        {**on, "last_rotate": 0, "rotate_next_at": now + 42 * 60},
        now=now)
    check("TS6l 首次无 last_rotate 时用 rotate_next_at 真实倒计时",
          r9 == "运行中 · 42 分钟后换图", r9)
    r10 = T.tray_status_text(
        {**on, "last_rotate": now - 7200, "next_rotate_attempt": now + 300,
         "rotate_fused": True},
        now=now)
    check("TS6m 熔断且退避未到 → 暂停并给出重试倒计时",
          r10 == "运行中 · 连续失败已暂停（5 分钟后重试）", r10)
    r11 = T.tray_status_text(
        {**on, "last_rotate": now - 4000, "run_started_at": now - 1000,
         "rotate_fused": True},
        now=now)
    check("TS6n 熔断超期 → 提示手动换图或检查网络",
          r11 == "运行中 · 连续失败已暂停，请手动换图或检查网络", r11)
    r12 = T.tray_status_text(
        {"auto_rotate": False, "rotate_inflight": now - 3}, now=now)
    check("TS6o 自动换图关闭但手动 inflight 仍显示正在换图",
          r12 == "运行中 · 正在换图…", r12)
    tip_on = T.tray_tooltip_text(
        {**on, "last_rotate": now - 18 * 60, "rotation_mode": "online"},
        now=now)
    check("TS6p tooltip 含倒计时与模式且不超过 120 字",
          "42 分钟后换图" in tip_on and "在线随机" in tip_on
          and len(tip_on) <= 120, tip_on)
    tip_off = T.tray_tooltip_text({"auto_rotate": False}, now=now)
    check("TS6q 关闭自动换图的 tooltip",
          tip_off == f"{T.APP_DISPLAY} · 自动换图已关" and len(tip_off) <= 120,
          tip_off)
    check("TS6r 倒计时格式 5390/7200",
          T._fmt_countdown(5390) == "1 小时 29 分钟"
          and T._fmt_countdown(7200) == "2 小时"
          and T._fmt_countdown(90) == "1 分钟"
          and T._fmt_countdown(45) == "45 秒")


class _FakeItem:
    def __init__(self, *a, **k):
        self.args = a
        self.kwargs = k


class _FakeMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


class _FakeIcon:
    created = []

    def __init__(self, name, icon, tip, menu):
        self.name = name
        self.icon = icon
        self.tip = tip
        self.menu = menu
        self.ran = False
        self.detached = False
        self.stopped = False
        self.updated = 0
        _FakeIcon.created.append(self)

    def run(self):
        self.ran = True

    def run_detached(self):
        self.detached = True

    def stop(self):
        self.stopped = True

    def update_menu(self):
        self.updated += 1

    def __call__(self):
        pass


def _fake_pystray():
    mod = types.SimpleNamespace()
    mod.MenuItem = _FakeItem
    mod.Menu = _FakeMenu
    mod.Icon = _FakeIcon
    return mod


class _ImmediateTimer:
    def __init__(self, delay, fn):
        self.delay = delay
        self.fn = fn
        self.started = False
        self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.fn()


def test_tray_menu_and_clicks():
    _FakeIcon.created.clear()
    hits = []
    queued = []

    def enqueue(fn):
        queued.append(fn)
        fn()

    cb = T.TrayCallbacks(
        on_show=lambda: hits.append("show"),
        on_next=lambda: hits.append("next"),
        on_undo=lambda: hits.append("undo"),
        on_quit=lambda: hits.append("quit"),
        on_toggle_autostart=lambda: hits.append("auto"),
        autostart_checked=lambda: True,
        status_text=lambda: T.tray_status_text({"auto_rotate": False}),
        enqueue=enqueue,
    )
    timers = []

    def timer_factory(delay, fn):
        t = _ImmediateTimer(delay, fn)
        timers.append(t)
        return t

    class _Gap:
        def GetDoubleClickTime(self):
            return 400

    svc = T.TrayService(
        cb, icon_image=None, pystray_mod=_fake_pystray(),
        win32_icon_cls=_FakeIcon, user32_mod=_Gap(),
        start=False, timer_factory=timer_factory)
    icon = svc.setup()
    check("TR1 假 pystray 装配成功且未真正 run",
          icon is not None and icon.ran is False and icon.detached is False)
    items = icon.menu.items
    first = items[0]
    check("TR2 首行是 disabled 状态项且 text= 关键字",
          first.kwargs.get("enabled") is False
          and first.kwargs.get("action") is None
          and callable(first.kwargs.get("text")),
          first.kwargs)
    status_fn = first.kwargs.get("text")
    check("TR3 status_line 接受 pystray 的 text(icon) 调用",
          status_fn(icon) == "运行中 · 自动换图已关")
    labels = []
    for it in items:
        if it is _FakeMenu.SEPARATOR:
            labels.append("|")
        elif it.args:
            labels.append(it.args[0])
        else:
            labels.append("status")
    check("TR4 菜单顺序与原文案一致",
          labels == ["status", "|", "打开主界面", "换一张壁纸", "上一张壁纸",
                     "|", "开机自启", "|", "退出"],
          labels)
    open_item = items[2]
    check("TR5 打开主界面是 default",
          open_item.kwargs.get("default") is True)
    open_item.args[1](icon, open_item)
    items[3].args[1](icon, items[3])
    items[4].args[1](icon, items[4])
    items[8].args[1](icon, items[8])
    items[6].args[1](icon, items[6])
    check("TR6 菜单动作全部经 enqueue 回调",
          hits == ["show", "next", "undo", "quit", "auto"]
          and len(queued) == 5, hits)
    check("TR7 自启项 checked 读回调",
          items[6].kwargs.get("checked")(items[6]) is True)
    check("TR8 切换自启后刷新菜单", icon.updated == 1)
    icon._on_notify(0, 0x0205)
    check("TR8b 右键抬起先刷新菜单", icon.updated == 2, icon.updated)
    svc.refresh_menu()
    check("TR8c refresh_menu 安全触发", icon.updated == 3, icon.updated)
    svc.refresh_tooltip()

    hits.clear()
    queued.clear()
    svc.handle_click()
    check("TR9 单击先挂起定时器，不立刻开窗",
          hits == [] and timers and timers[-1].started)
    timers[-1].fire()
    check("TR10 单击超时后打开主界面", hits == ["show"], hits)

    hits.clear()
    svc.handle_click()
    pending = timers[-1]
    svc.handle_click()
    check("TR11 双击取消单击并换壁纸",
          pending.cancelled and hits == ["next"],
          f"cancelled={pending.cancelled} hits={hits}")

    src = open(os.path.join(_SRC, "wp_tray.py"), encoding="utf-8").read()
    check("TR12 托盘模块含 run_detached 与 IS_MAC 分支",
          "run_detached" in src and "IS_MAC" in src)
    check("TR13 Item(text=status_line 关键字传入",
          "Item(text=status_line, action=None, enabled=False)" in src)
    svc.stop()
    check("TR14 stop 只停假图标", icon.stopped is True)
    check("TR14b stop 后 icon 置空且标记已停止",
          svc.icon is None and svc._stopped is True)

    # TR14c：[gap, gap + 0.01) 窗口期内二次点击必须取消旧 Timer，不触发两次 on_show
    hits_win = []
    timers_win = []

    def tf_win(delay, fn):
        t = _ImmediateTimer(delay, fn)
        timers_win.append(t)
        return t

    cb_win = T.TrayCallbacks(
        on_show=lambda: hits_win.append("show"),
        on_next=lambda: hits_win.append("next"),
        on_undo=lambda: None,
        on_quit=lambda: None,
        on_toggle_autostart=lambda: None,
        autostart_checked=lambda: False,
        status_text=lambda: "ok",
        tooltip_text=lambda: "tip",
        enqueue=lambda fn: fn(),
    )
    svc_win = T.TrayService(
        cb_win, icon_image=None, pystray_mod=_fake_pystray(),
        win32_icon_cls=_FakeIcon, user32_mod=_Gap(),
        start=False, timer_factory=tf_win)
    icon_win = svc_win.setup()
    orig_mono = T.time.monotonic
    fake_clock = [100.0]
    try:
        T.time.monotonic = lambda: fake_clock[0]
        svc_win.handle_click()
        first_t = timers_win[-1]
        # 间隔 = 0.405s，恰好落在 [0.40, 0.42) 窗口期
        fake_clock[0] = 100.405
        svc_win.handle_click()
        second_t = timers_win[-1]
        # 即使模拟旧回调在锁外刚醒来并强行执行 fn()，也不应触发第二次 on_show
        first_t.fn()
        second_t.fire()
        check("TR14c 窗口期 [gap, gap+0.02) 二次点击取消旧 Timer 且只触发一次 on_show",
              first_t.cancelled is True and second_t is not first_t
              and hits_win == ["show"],
              (first_t.cancelled, hits_win))

        # TR14d：stop() 后点击、refresh_tooltip、refresh_menu 安全无异常且不触发回调
        hits_win.clear()
        svc_win.handle_click()
        pending_before_stop = timers_win[-1]
        svc_win.stop()
        pending_before_stop.fn()
        svc_win.handle_click()
        svc_win.refresh_tooltip()
        svc_win.refresh_menu()
        check("TR14d stop 后取消挂起 Timer 且后续点击/刷新安静返回无副作用",
              pending_before_stop.cancelled is True
              and hits_win == []
              and icon_win.stopped is True
              and svc_win.icon is None,
              (pending_before_stop.cancelled, hits_win, icon_win.stopped))
    finally:
        T.time.monotonic = orig_mono

    _FakeIcon.created.clear()
    hits2 = []
    undo_ok = {"v": False}
    rotate_on = {"v": True}
    cb2 = T.TrayCallbacks(
        on_show=lambda: hits2.append("show"),
        on_next=lambda: hits2.append("next"),
        on_undo=lambda: hits2.append("undo"),
        on_quit=lambda: hits2.append("quit"),
        on_toggle_autostart=lambda: hits2.append("auto"),
        autostart_checked=lambda: False,
        status_text=lambda: T.tray_status_text({"auto_rotate": True,
                                                "interval_min": 60,
                                                "last_rotate": time.time()}),
        enqueue=lambda fn: fn(),
        on_toggle_rotate=lambda: hits2.append("rotate") or rotate_on.__setitem__(
            "v", not rotate_on["v"]),
        rotate_checked=lambda: rotate_on["v"],
        can_undo=lambda: undo_ok["v"],
        tooltip_text=lambda: T.tray_tooltip_text(
            {"auto_rotate": True, "interval_min": 60,
             "last_rotate": time.time() - 60, "rotation_mode": "online"}),
    )
    svc2 = T.TrayService(
        cb2, icon_image=None, pystray_mod=_fake_pystray(),
        win32_icon_cls=_FakeIcon, user32_mod=_Gap(),
        start=False, timer_factory=timer_factory)
    icon2 = svc2.setup()
    labels2 = []
    for it in icon2.menu.items:
        if it is _FakeMenu.SEPARATOR:
            labels2.append("|")
        elif it.args:
            labels2.append(it.args[0])
        else:
            labels2.append("status")
    check("TR15 可选回调时菜单含自动换壁纸且顺序正确",
          labels2 == ["status", "|", "打开主界面", "换一张壁纸", "上一张壁纸",
                      "|", "自动换壁纸", "开机自启", "|", "退出"],
          labels2)
    undo_item = icon2.menu.items[4]
    check("TR16 无历史时上一张置灰",
          callable(undo_item.kwargs.get("enabled"))
          and undo_item.kwargs["enabled"](undo_item) is False)
    undo_ok["v"] = True
    check("TR16b 有历史时上一张可用",
          undo_item.kwargs["enabled"](undo_item) is True)
    rot_item = icon2.menu.items[6]
    check("TR17 自动换壁纸勾选读回调",
          rot_item.kwargs.get("checked")(rot_item) is True)
    rot_item.args[1](icon2, rot_item)
    check("TR18 托盘切换自动换壁纸",
          hits2 == ["rotate"] and rotate_on["v"] is False, (hits2, rotate_on))
    check("TR19 动态 tooltip 写入假图标",
          "分钟后换图" in (icon2.tip or "") and len(icon2.tip) <= 120,
          icon2.tip)
    svc2.refresh_tooltip()
    svc2.stop()


def _menu_item_text(hmenu, pos=0):
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    n = ctypes.windll.user32.GetMenuStringW(int(hmenu), int(pos), buf, 512, 0x0400)
    return buf.value if n else ""


def test_tray_win32_hmenu_refresh():
    """真实 pystray._win32 HMENU：右键前刷新首行，不 run、不挂系统托盘。"""
    if not C.IS_WIN:
        check("TW0 非 Windows 跳过真实 HMENU", True)
        return
    import ctypes
    from ctypes import wintypes
    try:
        import pystray._win32 as psw
        import pystray._util.win32 as win32
    except Exception as e:
        check("TW0 可导入真实 pystray._win32", False, e)
        return

    st = {
        "auto_rotate": True,
        "interval_min": 60,
        "last_rotate": time.time() - 3600,
        "rotate_inflight": time.time(),
        "rotation_mode": "online",
    }
    cb = T.TrayCallbacks(
        on_show=lambda: None,
        on_next=lambda: None,
        on_undo=lambda: None,
        on_quit=lambda: None,
        on_toggle_autostart=lambda: None,
        autostart_checked=lambda: False,
        status_text=lambda: T.tray_status_text(st),
        tooltip_text=lambda: T.tray_tooltip_text(st),
    )
    svc = T.TrayService(cb, icon_image=None, start=False)
    icon = svc.setup()
    hmenu = None
    orig_track = win32.TrackPopupMenuEx
    orig_fg = win32.SetForegroundWindow
    orig_cur = win32.GetCursorPos
    try:
        check("TW1 装配真实 TrayIcon 且未 run",
              icon is not None and getattr(icon, "_hwnd", None) in (None, 0),
              type(icon).__name__)
        icon._update_menu()
        handle = getattr(icon, "_menu_handle", None)
        check("TW2 已构建 HMENU", bool(handle and handle[0]), handle)
        hmenu = handle[0]
        first = _menu_item_text(hmenu, 0)
        check("TW3 刷新前首行是正在换图",
              "正在换图" in first, first)

        st.pop("rotate_inflight", None)
        st["last_rotate"] = time.time() - 18 * 60

        def _fake_track(*_a, **_k):
            return 0

        def _fake_fg(*_a, **_k):
            return 1

        def _fake_cur(pref):
            try:
                pref.contents.x = 0
                pref.contents.y = 0
            except Exception:
                try:
                    point = ctypes.cast(pref, ctypes.POINTER(wintypes.POINT))
                    point.contents.x = 0
                    point.contents.y = 0
                except Exception:
                    pass
            return 1

        win32.TrackPopupMenuEx = _fake_track
        win32.SetForegroundWindow = _fake_fg
        win32.GetCursorPos = _fake_cur
        psw.win32.TrackPopupMenuEx = _fake_track
        psw.win32.SetForegroundWindow = _fake_fg
        psw.win32.GetCursorPos = _fake_cur

        icon._on_notify(0, win32.WM_RBUTTONUP)
        handle2 = getattr(icon, "_menu_handle", None)
        check("TW4 右键后仍持有 HMENU", bool(handle2 and handle2[0]), handle2)
        hmenu = handle2[0]
        refreshed = _menu_item_text(hmenu, 0)
        check("TW5 右键刷新后首行是精确分钟倒计时",
              "分钟后换图" in refreshed and "正在换图" not in refreshed,
              refreshed)
        check("TW6 倒计时落在 41–42 分钟档",
              "42 分钟后换图" in refreshed or "41 分钟后换图" in refreshed,
              refreshed)
    finally:
        win32.TrackPopupMenuEx = orig_track
        win32.SetForegroundWindow = orig_fg
        win32.GetCursorPos = orig_cur
        try:
            psw.win32.TrackPopupMenuEx = orig_track
            psw.win32.SetForegroundWindow = orig_fg
            psw.win32.GetCursorPos = orig_cur
        except Exception:
            pass
        try:
            handle = getattr(icon, "_menu_handle", None) if icon is not None else None
            if handle and handle[0]:
                win32.DestroyMenu(handle[0])
                icon._menu_handle = None
            elif hmenu:
                win32.DestroyMenu(hmenu)
        except Exception:
            pass
        try:
            if icon is not None and getattr(icon, "_atom", None):
                icon._unregister_class(icon._atom)
        except Exception:
            pass


def test_runtime_keys_not_saved():
    import json
    import wp_settings as WSC
    payload = {
        "favorites": ["p1"],
        "next_rotate_attempt": 11,
        "run_started_at": 22,
        "rotate_inflight": 33,
        "rotate_next_at": 44,
        "rotate_fused": True,
    }
    ok = WSC.save_settings(payload)
    disk = {}
    try:
        with open(WSC.SETTINGS_FILE, encoding="utf-8") as f:
            disk = json.load(f)
    except Exception as e:
        disk = {"_err": str(e)}
    leaked = {"next_rotate_attempt", "run_started_at", "rotate_inflight",
              "rotate_next_at", "rotate_fused"} & set(disk)
    check("SK1 纯内存换图字段不落盘",
          ok is True and not leaked, (ok, leaked, sorted(disk)))


def test_bing_archive_starts_services_before_block():
    """Bing 请求阻塞前，轮换/唤醒/守护/主题排期必须已启动，且只启动一次。"""
    started = {"rotator": 0, "wake": 0, "guard": 0, "theme": 0}
    entered = threading.Event()
    release = threading.Event()

    import wallpaper_picker_gui as G

    class _Host(G.App):
        def __init__(self):
            pass

        _minimized_launch = True
        status_var = type("SV", (), {"set": lambda self, *_a, **_k: None})()

        def rotator(self):
            started["rotator"] += 1

        def _wake_watch(self):
            started["wake"] += 1

        def _boot_wallpaper_guard(self):
            started["guard"] += 1

        def _rearm_theme_watch(self):
            started["theme"] += 1

        def _ui(self, fn):
            fn()

    def _block_window(n=8):
        entered.set()
        release.wait(5)
        return []

    host = _Host()
    orig_on = G._wp_sources.source_on
    orig_win = G.bing_api_window
    orig_upd = G.bing_archive_update
    G._wp_sources.source_on = lambda _p: True
    G.bing_api_window = _block_window
    G.bing_archive_update = lambda _recent: (0, 0)
    worker = threading.Thread(
        target=lambda: G.App._bing_archive_job(host), daemon=True)
    try:
        worker.start()
        check("BA1 Bing 请求已进入阻塞", entered.wait(2), started)
        deadline = time.time() + 2
        while time.time() < deadline and (
                started["rotator"] < 1 or started["wake"] < 1
                or started["guard"] < 1 or started["theme"] < 1):
            time.sleep(0.01)
        check("BA2 Bing 阻塞前独立服务已启动",
              started == {"rotator": 1, "wake": 1, "guard": 1, "theme": 1},
              started)
        check("BA3 断言时 Bing 仍在阻塞", not release.is_set())
        release.set()
        worker.join(2)
        G.App._bing_archive_job(host)
        time.sleep(0.05)
        check("BA4 再次进入归档任务不重复启动服务",
              started == {"rotator": 1, "wake": 1, "guard": 1, "theme": 1},
              started)
    finally:
        release.set()
        G._wp_sources.source_on = orig_on
        G.bing_api_window = orig_win
        G.bing_archive_update = orig_upd


def test_repair_callback_boundary():
    hits = []
    fake = _install_fake_winreg()
    fake.values[C.APP_NAME] = "stale-command --minimized"
    D._repair_autostart(False, on_repaired=lambda: hits.append("repaired"))
    check("DS1 修复成功走回调且不依赖 App",
          hits == ["repaired"], hits)
    check("DS2 修复后的开发形态命令指向主入口",
          C.IS_FROZEN
          or "wallpaper_picker_gui.py" in fake.values.get(C.APP_NAME, ""),
          fake.values.get(C.APP_NAME))
    check("DS3 手动启动不拉守护线程",
          D.start_boot_wallpaper_guard(False) is None)


def main():
    test_isolation()
    test_autostart_cmd_and_registry()
    test_com_hresult_and_legacy_cleanup()
    test_single_instance_and_wake_file()
    test_bing_archive_starts_services_before_block()
    test_wake_watch()
    test_boot_guard()
    test_tray_status_text()
    test_tray_menu_and_clicks()
    test_tray_win32_hmenu_refresh()
    test_runtime_keys_not_saved()
    test_repair_callback_boundary()
    print("")
    if FAILS:
        print(f"RESULT FAIL {len(FAILS)}: {FAILS}")
        return 1
    print("RESULT ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(_TMP_DATA, ignore_errors=True)
        shutil.rmtree(_TMP_APPDATA, ignore_errors=True)
    sys.exit(rc)
