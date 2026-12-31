# -*- coding: utf-8 -*-
"""2.18 独立功能门禁：以真实 Tk 实例验证双语与统一控件。
stub 掉网络/托盘/自启/首屏加载，只验证 widget 树能建成 + 设置页 KEY 行正确。
这次漏掉的正是这道门：py_compile 过 ≠ 运行时不炸。

迁移自 _smoke_gui.py（2026-09-27），适配：
- sys.path 改为相对路径（Path(__file__).parent.parent / "src"）
- 设置 WP_DATA_DIR 指向临时目录，避免测试污染真实 src/data 或 EXE data
"""
import sys, os, time, traceback, tempfile, shutil, json, atexit, threading

# ---- 必须在任何项目模块 import 之前设置 ----
_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
sys.path.insert(0, _SRC)
os.environ["TK_SMOOTH_SCROLL"] = "0"
os.environ["WP_UI_LANG"] = "zh"
_SMOKE_DATA = tempfile.mkdtemp(prefix="wp_smoke_data_")
_SMOKE_WALL = tempfile.mkdtemp(prefix="wp_smoke_wall_")
_SMOKE_APPDATA = tempfile.mkdtemp(prefix="wp_smoke_appdata_")
os.environ["WP_DATA_DIR"] = _SMOKE_DATA
os.environ["APPDATA"] = _SMOKE_APPDATA
atexit.register(lambda: shutil.rmtree(_SMOKE_DATA, ignore_errors=True))
atexit.register(lambda: shutil.rmtree(_SMOKE_WALL, ignore_errors=True))
atexit.register(lambda: shutil.rmtree(_SMOKE_APPDATA, ignore_errors=True))

# 未捕获线程 / Tk 回调 / _ui 任务异常一律记账，收尾时让 smoke 失败。
# 故意模拟的失败（如 L 组 http_get 抛错）由产品代码自己接住，不会进这里。
_ASYNC_ERRORS = []
_ASYNC_LOCK = threading.Lock()

def _record_async(kind, detail):
    text = f"{kind}: {detail}"
    with _ASYNC_LOCK:
        _ASYNC_ERRORS.append(text)
    print("ASYNC " + text[:240])

def _thread_excepthook(args):
    _record_async(
        "thread",
        f"{getattr(args.thread, 'name', '?')} "
        f"{getattr(args.exc_type, '__name__', args.exc_type)}: {args.exc_value}")
    traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback)

threading.excepthook = _thread_excepthook
# App.__init__ 会 load_settings → check_wall_dir(wall_dir)。默认目录在本机是
# 原个人版默认目录：会 makedirs、写 .wp_probe、随后 _mine_items 扫描真实成品。预写
# settings 把 wall_dir 指到临时目录，保证冒烟不碰用户壁纸。
os.makedirs(_SMOKE_DATA, exist_ok=True)
with open(os.path.join(_SMOKE_DATA, "settings.json"), "w", encoding="utf-8") as _sf:
    json.dump({"wall_dir": _SMOKE_WALL, "auto_rotate": False, "favorites": []}, _sf)

import wallpaper_picker_gui as gui
import wp_const as _wp_const
import wp_settings as _wp_settings
import wp_sources as _wp_sources
import wp_net as _wp_net
import wp_wall as _wp_wall
# 双保险：即便 settings 未生效，默认目录与回退路径也指向临时壁纸目录
gui.WALL_DIR_DEFAULT = _SMOKE_WALL
_wp_const.WALL_DIR_DEFAULT = _SMOKE_WALL
_wp_settings.WALL_DIR_DEFAULT = _SMOKE_WALL
_wp_sources.WALL_DIR_DEFAULT = _SMOKE_WALL

def _smoke_http_block(*_a, **_k):
    raise RuntimeError("smoke network stubbed")

def _smoke_sys_ok(*_a, **_k):
    return True

# 模拟网络与系统操作：冒烟不打真实 HTTP，不改桌面壁纸/注册表。
gui.http_get = _smoke_http_block
_wp_net.http_get = _smoke_http_block
_wp_sources.http_get = _smoke_http_block
_wp_wall.set_wallpaper_win = _smoke_sys_ok
_wp_wall.set_wallpaper_smart = _smoke_sys_ok
_wp_wall.set_wallpaper_per_monitor = lambda *_a, **_k: 0
_wp_wall.set_wallpaper_per_monitor_fits = _smoke_sys_ok
if hasattr(gui, "set_wallpaper_smart"):
    gui.set_wallpaper_smart = _smoke_sys_ok
if hasattr(gui, "set_wallpaper_per_monitor_fits"):
    gui.set_wallpaper_per_monitor_fits = _smoke_sys_ok

# 只保留 _build_ui 路径，隔离副作用。
# _load_page/_load_source 现由 Thread(..., args=(req,)) 启动，桩必须吃掉多余参数。
gui.App._load_first = lambda self, *a, **k: None
gui.App._bing_archive_job = lambda self, *a, **k: None
gui.App._setup_tray = lambda self, *a, **k: None
_startup_mutations=[]
gui.App._repair_autostart = lambda self, *a, **k: _startup_mutations.append("repair")
gui.App._cleanup_legacy_task = lambda self, *a, **k: _startup_mutations.append("cleanup")   # 跑 schtasks，测试不碰
gui.App._update_save_dir_btn = lambda self, *a, **k: None
gui.App._load_page = lambda self, req=None, *a, **k: None
gui.App._load_source = lambda self, key=None, req=None, *a, **k: None
gui.App._wake_watch = lambda self, *a, **k: None
gui.App.rotator = lambda self, *a, **k: None

fail = []
def chk(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail)[:120] if detail else ""))
    if not cond:
        fail.append(name)

import tkinter as tk
root = tk.Tk()
root.withdraw()

def _tk_callback_exception(exc, val, tb):
    _record_async("tk", "".join(traceback.format_exception(exc, val, tb)).strip())

root.report_callback_exception = _tk_callback_exception

try:
    app = gui.App(root)          # ← 这里会同步跑 _build_ui（崩溃复现点）
    chk("App() constructed", True)
    chk("D219R ordinary launch does not transfer startup or clean system task", not _startup_mutations)
    chk("wall_dir 指向临时隔离目录（不碰真实壁纸）",
        os.path.normcase(os.path.abspath(app.wall_dir))
        == os.path.normcase(os.path.abspath(_SMOKE_WALL)),
        app.wall_dir)
except Exception as e:
    chk("App() constructed", False, repr(e)[:200])
    traceback.print_exc()
    print("\n== RESULT: CONSTRUCT CRASH")
    sys.exit(1)

def _drain_ui(timeout=2.0):
    """泵到 _ui_queue 排空。_pump_ui 每 tick 最多 8 个任务，单次 update 不够。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        root.update_idletasks()
        root.update()
        q = getattr(app, "_ui_queue", None)
        if q is None or q.empty():
            root.update()
            if q is None or q.empty():
                return True
        time.sleep(0.01)
    return False


# D218: run original code, not reconstructed algorithms.
from types import SimpleNamespace
import wp_i18n as il
import wp_controls as controls
import wp_caption_view as capview
from wp_search_view import q_placeholder, is_placeholder_text
from wp_util import set_window_scale
from wp_widgets import FloatingToast

def all_widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from all_widgets(child)

def visible_text(widget):
    out=[]
    for w in all_widgets(widget):
        try:
            val=w.cget("text")
            if val:out.append(str(val))
        except tk.TclError:
            pass
    return out

try:
    # Main settings/rotation/about language paths and actual forced rebuild.
    app.switch_tab("settings")
    root.update_idletasks()
    app.set_ui_lang("zh")
    old=app._language_segment
    theme=app.theme_mode
    app._language_segment.set_value("en", notify=True)
    _drain_ui()
    chk("D218-1a English forced same-theme rebuild", il.current_lang()=="en" and app.theme_mode==theme and app._language_segment is not old and "Preferences" in visible_text(app.page_settings))
    with open(_wp_const.SETTINGS_FILE, encoding="utf-8") as f:
        disk_lang=json.load(f).get("ui_lang")
    chk("D218-1b persisted English on disk", app.st.get("ui_lang")=="en" and disk_lang=="en")
    chk("D218-1c English playback/about", "Playback" in visible_text(app.page_rotate) and "Keyboard shortcuts" in visible_text(app.page_about))
    app.switch_tab("mix")
    app.q_var.set(q_placeholder());app._ph_active=True
    app.set_ui_lang("zh")
    _drain_ui()
    chk("D218-2a placeholder does not become search", il.current_lang()=="zh" and app.q_var.get()=="" and app._ph_active and app._search_hint_lbl.cget("text")==q_placeholder())
    app.q_var.set("mountain");app._ph_active=False
    if getattr(app,"_search_ctrl",None):app._search_ctrl._ph_active=False
    app.set_ui_lang("en")
    _drain_ui()
    chk("D218-2b valid query retained", app.q_var.get()=="mountain")
    app.set_ui_lang("auto")
    _drain_ui()
    chk("D218-2c Auto follows locale", il.current_lang()=="zh" and app.st.get("ui_lang")=="auto")
    app.set_ui_lang("en")
    app.set_theme_mode("dark")
    _drain_ui()
    chk("D218-3a same navigation in dark English", "EXHIBITION" in visible_text(app.titlebar) and getattr(app._vinyl_ctrl,"_caption",None) is not None)
    app.set_theme_mode("light")
    _drain_ui()
    chk("D218-3b light caption wired", callable(app._set_parchment_caption) and app._parchment_caption_bar is not None)
    # New controls use actual Tk objects; no duplicate side effects after a callback raises.
    holder=tk.Frame(root)
    calls=[]
    def bad(v=None):
        calls.append(v)
        raise TypeError("body error")
    try: controls._call_cb(bad,42)
    except TypeError: pass
    chk("D218-4a TypeError callback invoked once", calls==[42],str(calls))
    button=controls.RoundedButton(holder,text="Apply",command=lambda:calls.append("apply"));button.pack();button.invoke()
    chk("D218-4b rounded button one invoke", calls.count("apply")==1)
    variable=tk.IntVar(root,value=6)
    step=controls.MiniStepper(holder,variable=variable,from_=0,to=10,step=2,on_commit=lambda v:calls.append(v));step.pack()
    step._step_by(2);step._step_by(20);step._step_by(20)
    chk("D218-4c stepper clamps/commits only changes", variable.get()==10 and calls[-2:]==[8,10],str(calls))
    step.set(4);before_count=len(calls);step._entry_var.set("10");step._step_by(2)
    chk("D219R typed upper limit followed by arrow commits", variable.get()==10 and len(calls)==before_count+1 and calls[-1]==10)
    step.set(4);before_count=len(calls);step._entry_var.set("0");step._step_by(-2)
    chk("D219R typed lower limit followed by arrow commits", variable.get()==0 and len(calls)==before_count+1 and calls[-1]==0)
    switch=controls.CompactSwitch(holder,command=lambda k="source":calls.append(k));switch.pack();switch.toggle()
    chk("D218-4d legacy command default key not overwritten", calls[-1]=="source" and switch.get())
    seg=controls.SegmentedControl(holder,[("auto","Auto"),("zh","中文"),("en","English")],on_change=lambda v:calls.append(v));seg.pack();seg.set_value("en",notify=True);seg.set_value("en",notify=True)
    chk("D218-4e segmented change once", calls.count("en")==1)
    for scale in (1.0,1.75,2.0):
        for w in (button,step,switch,seg):w.rescale(scale)
        root.update_idletasks()
        chk(f"D218-5 scale {scale} valid geometry", all(w.winfo_reqwidth()>0 and w.winfo_reqheight()>0 for w in (button,step,switch,seg)))
    # Caption generation: isolate scheduling, then simulate out of order responses.
    captured=[]
    old_resolve=capview.resolve_item_caption_async
    capview.resolve_item_caption_async=lambda item, cb, **kwargs:captured.append(cb)
    cap=capview.CaptionLine(SimpleNamespace(_ui=lambda fn:fn()),holder)
    cap.set_item({"sid":"bold","desc":"Old artwork"});cap.set_item({"sid":"bnew","desc":"New artwork"})
    captured[0]("STALE");captured[1]("NEW")
    chk("D218-6a stale caption ignored", cap.label.cget("text")=="NEW")
    il.set_lang("zh");captured[1]("WRONG LANGUAGE")
    chk("D218-6b stale-language caption ignored", cap.label.cget("text")=="NEW")
    capview.resolve_item_caption_async=old_resolve
    chk("D218-6c local caption never submitted", il.resolve_item_caption_async({"sid":"lprivate","desc":"私密本地描述"},lambda _x:None,lang="en") is False)
    holder.destroy()
    chk("D218-7 English warnings recognized", FloatingToast._is_startup_warning("Settings save failed"))
except Exception as e:
    chk("D218 new feature regression",False,repr(e));traceback.print_exc()
finally:
    try:app._quitting=True;app._pump_pause()
    except Exception:pass
    try:root.destroy()
    except Exception:pass
chk("D218 no uncaught async errors",not _ASYNC_ERRORS,"; ".join(_ASYNC_ERRORS)[:300])
print("\n== RESULT: "+("ALL PASS" if not fail else f"FAILURES: {fail}"))
sys.exit(1 if fail else 0)
