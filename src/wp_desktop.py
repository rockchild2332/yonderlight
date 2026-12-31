# -*- coding: utf-8 -*-
"""桌面系统适配层：单实例/唤醒、登录自启、遗留计划任务与开机壁纸守护。"""
import os
import socket
import sys
import threading
import time

from wp_const import (
    APP_NAME,
    DATA_DIR,
    IS_FROZEN,
    WAKE_FILE,
)
from wp_net import log

try:
    import winreg
except ImportError:
    winreg = None


_ITASK_DISPID_STOP = 0x11
_E_ACCESSDENIED = 0x80070005
_E_FILE_NOT_FOUND = 0x80070002
_COM_HRESULTS_OF_INTEREST = (_E_ACCESSDENIED, _E_FILE_NOT_FOUND)

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_ENTRY_SCRIPT_NAME = "wallpaper_picker_gui.py"
_LEGACY_TASK_NAME = "YonderlightPublicStartup"
_BOOT_GUARD_DELAYS = (2, 4, 8, 15, 25, 40)

_LOCK_PORT_BASE = 48776
_LOCK_FILE = os.path.join(DATA_DIR, "instance.lock")
_single_instance_keepalive = []
_cleanup_legacy_task_done = False


def autostart_entry_script():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, _ENTRY_SCRIPT_NAME)


def _com_hresult(exc):
    for _wanted in _COM_HRESULTS_OF_INTEREST:
        excepinfo = getattr(exc, "excepinfo", None)
        if isinstance(excepinfo, (tuple, list)):
            for sub in excepinfo:
                if isinstance(sub, int) and (sub & 0xFFFFFFFF) == _wanted:
                    return _wanted
        args = getattr(exc, "args", ())
        if args:
            cand = args[0]
            if isinstance(cand, int):
                if (cand & 0xFFFFFFFF) == _wanted:
                    return _wanted
            elif isinstance(cand, (tuple, list)):
                for sub in cand:
                    if isinstance(sub, int) and (sub & 0xFFFFFFFF) == _wanted:
                        return _wanted
        hr = getattr(exc, "hresult", None)
        if isinstance(hr, int) and (hr & 0xFFFFFFFF) == _wanted:
            return _wanted
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], int):
        return args[0] & 0xFFFFFFFF
    hr = getattr(exc, "hresult", None)
    if isinstance(hr, int):
        return hr & 0xFFFFFFFF
    return None


def _is_access_denied(exc):
    if _com_hresult(exc) == _E_ACCESSDENIED:
        return True
    try:
        return "拒绝访问" in str(exc)
    except Exception:
        return False


def _is_task_not_found(exc):
    return _com_hresult(exc) == _E_FILE_NOT_FOUND


def _acquire_instance_file_lock():
    """获取实例文件锁：返回文件对象（成功）/ None（已占用）/ False（不可用）。"""
    try:
        import msvcrt
    except ImportError as ie:
        log(f"single_instance msvcrt 不可用（{ie}），跳过文件锁")
        return False
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(_LOCK_FILE) or os.path.getsize(_LOCK_FILE) < 1:
            with open(_LOCK_FILE, "wb") as f:
                f.write(b"\0")
        fh = open(_LOCK_FILE, "r+b")
    except (OSError, IOError) as _e:
        log(f"single_instance 文件锁不可用（{type(_e).__name__}: {_e}），"
            f"降级为仅端口锁模式继续启动")
        return False

    try:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except (OSError, IOError):
        try:
            fh.close()
        except Exception:
            pass
        return None
    try:
        fh.seek(0)
        fh.write(b"\0" + str(os.getpid()).encode("ascii"))
        fh.truncate()
        fh.flush()
    except Exception:
        pass
    return fh


def _wake_existing_and_exit():
    """唤醒已有活实例（写 WAKE_FILE 并尝试直连监听端口），随后退出。"""
    log("single_instance 已有实例在运行（文件锁被占用），请求唤醒")
    try:
        with open(WAKE_FILE, "w") as f:
            f.write(str(time.time()))
    except Exception as we:
        log(f"single_instance 写 WAKE_FILE 失败: {we}")
    try:
        with open(_LOCK_FILE, "rb") as f:
            f.seek(1)
            raw = f.read(64).decode("ascii", "ignore").strip("\x00 \r\n\t")
            if not raw:
                f.seek(0)
                raw = f.read(64).decode("ascii", "ignore").strip("\x00 \r\n\t")
        if ":" in raw:
            port = int(raw.rsplit(":", 1)[1])
            if 1 <= port <= 65535:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    pass
    except Exception:
        pass
    sys.exit(0)


class _InstanceLock:
    def __init__(self, sock, fh, port=None):
        self.sock = sock
        self.fh = fh
        self.port = port

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        if self.fh:
            try:
                self.fh.close()
            except Exception:
                pass
            self.fh = None
        try:
            _single_instance_keepalive.remove(self)
        except ValueError:
            pass


def current_instance_socket():
    if _single_instance_keepalive:
        return _single_instance_keepalive[-1].sock
    return None


def single_instance():
    """单实例锁（先文件锁后端口锁），返回需保活的锁对象。"""
    _lock_fh = _acquire_instance_file_lock()
    if _lock_fh is None:
        _wake_existing_and_exit()
    if _lock_fh is False:
        log("single_instance 文件锁不可用，仅靠端口层防重复（可能双实例）")
    else:
        log("single_instance 文件锁获取成功（权威判活）")

    for attempt in range(5):
        port = _LOCK_PORT_BASE + attempt
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.listen(1)
            if attempt:
                log(f"single_instance 使用备用端口 {port}（默认 {_LOCK_PORT_BASE} 被残留占用）")
            if _lock_fh:
                try:
                    _lock_fh.seek(0)
                    _lock_fh.write(b"\0" + f"{os.getpid()}:{port}".encode("ascii"))
                    _lock_fh.truncate()
                    _lock_fh.flush()
                except Exception:
                    pass
            lock_obj = _InstanceLock(s, _lock_fh if _lock_fh else None, port=port)
            _single_instance_keepalive.append(lock_obj)
            return lock_obj
        except OSError:
            s.close()
            if _lock_fh is False:
                log(f"single_instance 端口 {port} 占用，且文件锁不可用 → 假定为已有活实例，触发唤醒")
                _wake_existing_and_exit()
            log(f"single_instance 端口 {port} 被占用，但文件锁已确认本进程是"
                f"唯一活实例（不探活、不误判），尝试下一个端口")
            continue
    log("single_instance 连续 5 个端口均被占用，无法获取端口锁（文件锁仍持有，下次启动会判定为活实例）")
    if _lock_fh:
        lock_obj = _InstanceLock(None, _lock_fh)
        _single_instance_keepalive.append(lock_obj)
        return lock_obj
    sys.exit(0)


def _autostart_expected_cmd(startup_show=False):
    tail = "" if startup_show else " --minimized"
    if IS_FROZEN:
        return f'"{sys.executable}"{tail}'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(os.path.abspath(exe)), "pythonw.exe")
    if os.path.isfile(pyw):
        exe = pyw
    script = autostart_entry_script()
    return f'"{exe}" "{script}"{tail}'


def _autostart_registered():
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            v, _ = winreg.QueryValueEx(k, APP_NAME)
            return v
    except OSError:
        return None


def _autostart_on(startup_show=False):
    if winreg is None:
        return False
    cmd = _autostart_expected_cmd(startup_show)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY,
                        0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, cmd)
    return True


def _autostart_off():
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY,
                            0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, APP_NAME)
        return True
    except FileNotFoundError:
        return True
    except OSError as e:
        log(f"autostart off fail {e}")
        return False


def _autostart_state():
    return _autostart_registered() is not None


def _repair_autostart(startup_show=False, on_repaired=None):
    """启动时自愈过期的注册表自启项。"""
    reg = _autostart_registered()
    if reg is None:
        return False
    expected = _autostart_expected_cmd(startup_show)
    cur = sys.executable if IS_FROZEN else autostart_entry_script()
    stale_flag = ("--minimized" in reg) != ("--minimized" in expected)
    stale_exe = (not IS_FROZEN) and reg.strip().lower() != expected.strip().lower()
    if cur.lower() not in reg.lower() or stale_flag or stale_exe:
        try:
            _autostart_on(startup_show)
            log("autostart entry repaired")
            if on_repaired is not None:
                on_repaired()
            return True
        except Exception as e:
            log(f"autostart repair fail {e}")
            return False
    return False


def _cleanup_legacy_task():
    global _cleanup_legacy_task_done
    if _cleanup_legacy_task_done:
        return
    _cleanup_legacy_task_done = True
    name = _LEGACY_TASK_NAME
    try:
        import win32com.client as _wc
        svc = _wc.Dispatch("Schedule.Service")
        svc.Connect()
        task = svc.GetFolder("\\").GetTask(name)
        if task.State == 3:
            try:
                task._oleobj_.Invoke(0, _ITASK_DISPID_STOP, 2, 0)
                log("legacy startup task stop issued (DISPID=0x11)")
            except Exception as e:
                log(f"legacy task stop fail {e}")
        svc.GetFolder("\\").DeleteTask(name, 0)
        log("legacy startup task removed")
        return
    except Exception as e:
        if _is_task_not_found(e):
            log("legacy startup task 本就不存在，无需清理")
            return
        if _is_access_denied(e):
            log("legacy task delete: access denied (0x80070005) —— "
                "该任务需管理员权限才能删除，重复自启仍存在")
            return
        log(f"legacy task COM path fail hresult="
            f"{_com_hresult(e)} {e}")

    try:
        import subprocess
        r = subprocess.run(
            ["schtasks", "/Delete", "/TN", name, "/F"],
            capture_output=True, creationflags=0x08000000)
        if r.returncode == 0:
            log("legacy startup task removed via schtasks")
        else:
            log(f"legacy task cleanup rc={r.returncode} "
                f"{r.stderr.decode('mbcs', 'replace')[:120]}")
    except Exception as e:
        log(f"legacy task cleanup fail {e}")


def _wake_watch(on_wake, boot_ts=None, poll_interval=1.0, stop_event=None,
                wake_sock=None):
    """单实例唤醒监听：优先阻塞 accept(wake_sock)，无 socket 时回落 WAKE_FILE 轮询。"""
    _boot_t = boot_ts if boot_ts is not None else time.time()
    last_mtime = 0
    try:
        if os.path.exists(WAKE_FILE):
            _mt = os.path.getmtime(WAKE_FILE)
            if _mt < _boot_t:
                try:
                    os.remove(WAKE_FILE)
                    log("wake: 清理启动前残留的 WAKE_FILE（否则开机立即弹窗）")
                except Exception as e:
                    last_mtime = _mt
                    log(f"wake: 清理残留 WAKE_FILE 失败，记录 mtime 防误唤醒: {e}")
            else:
                log("wake: WAKE_FILE 为启动后写入（第二实例唤醒），保留待轮询")
    except Exception as e:
        log(f"wake: 检查残留 WAKE_FILE 失败 {e}")
    if wake_sock is not None:
        try:
            wake_sock.settimeout(0.5 if stop_event is not None else None)
        except OSError:
            return
        while True:
            if stop_event is not None and stop_event.is_set():
                return
            try:
                conn, _ = wake_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                conn.close()
            except Exception:
                pass
            try:
                if os.path.exists(WAKE_FILE):
                    os.remove(WAKE_FILE)
            except OSError:
                pass
            try:
                on_wake()
            except Exception as e:
                log(f"wake callback fail: {e}")
    err_logged = False
    while True:
        if stop_event is not None and stop_event.is_set():
            return
        if stop_event is not None:
            if stop_event.wait(poll_interval):
                return
        else:
            time.sleep(poll_interval)
        if stop_event is not None and stop_event.is_set():
            return
        try:
            if os.path.exists(WAKE_FILE):
                m = os.path.getmtime(WAKE_FILE)
                if m < _boot_t:
                    last_mtime = m
                elif m != last_mtime:
                    last_mtime = m
                    on_wake()
            err_logged = False
        except Exception as e:
            if not err_logged:
                err_logged = True
                log(f"wake watch fail (唤醒轮询异常): {e}")


def _boot_guard_should_abort():
    try:
        import wp_wall as _ww
        return bool(getattr(_ww, "LAST_SCREEN_MAP", None))
    except Exception:
        return False


def _boot_wallpaper_guard(refresh_fn=None, sleep_fn=None, delays=None,
                          should_abort=None):
    """开机黑屏守护：按退避序列重播当前壁纸，成功或已换新图即止。"""
    use_default_refresh = refresh_fn is None
    if use_default_refresh:
        from wp_wall import refresh_current_wallpaper as refresh_fn
    if sleep_fn is None:
        sleep_fn = time.sleep
    if delays is None:
        delays = _BOOT_GUARD_DELAYS
    apply_lock = None
    try:
        import wp_apply as _wa
        apply_lock = getattr(_wa, "APPLY_LOCK", None)
    except Exception:
        apply_lock = None
    for i, d in enumerate(delays):
        sleep_fn(d)
        abort = False
        if should_abort is not None:
            try:
                abort = bool(should_abort())
            except Exception as e:
                log(f"boot wallpaper guard abort check fail: {e}")
        elif use_default_refresh:
            abort = _boot_guard_should_abort()
        if abort:
            log(f"boot wallpaper guard #{i+1}/{len(delays)} "
                f"after {d}s: aborted (new wallpaper already applied)")
            return True
        locked = False
        if apply_lock is not None:
            locked = bool(apply_lock.acquire(blocking=False))
            if not locked:
                log(f"boot wallpaper guard #{i+1}/{len(delays)} "
                    f"after {d}s: aborted (wallpaper apply in progress)")
                return True
        try:
            if use_default_refresh and should_abort is None and _boot_guard_should_abort():
                log(f"boot wallpaper guard #{i+1}/{len(delays)} "
                    f"after {d}s: aborted (new wallpaper already applied)")
                return True
            try:
                ok, detail = refresh_fn()
            except Exception as e:
                ok, detail = False, f"{e!r}"
        finally:
            if locked:
                try:
                    apply_lock.release()
                except Exception:
                    pass
        log(f"boot wallpaper guard #{i+1}/{len(delays)} "
            f"after {d}s: {detail}")
        if ok:
            return True
    return False


def start_boot_wallpaper_guard(minimized, refresh_fn=None, should_abort=None):
    if not minimized:
        return None
    t = threading.Thread(
        target=_boot_wallpaper_guard,
        kwargs={"refresh_fn": refresh_fn, "should_abort": should_abort},
        daemon=True)
    t.start()
    return t
