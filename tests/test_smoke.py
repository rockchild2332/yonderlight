# -*- coding: utf-8 -*-
"""GUI 冒烟测试：真实实例化 App → 跑 _build_ui（P0 崩溃发生地）。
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
_SMOKE_DATA = tempfile.mkdtemp(prefix="wp_smoke_data_")
_SMOKE_WALL = tempfile.mkdtemp(prefix="wp_smoke_wall_")
_SMOKE_APPDATA = tempfile.mkdtemp(prefix="wp_smoke_appdata_")
os.environ["WP_DATA_DIR"] = _SMOKE_DATA
os.environ["APPDATA"] = _SMOKE_APPDATA
os.environ["WP_TRIAL_WALL_DIR"] = _SMOKE_WALL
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
# %USERPROFILE%\Pictures\WallpaperPicker：会 makedirs、写 .wp_probe、随后 _mine_items 扫描真实成品。预写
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
gui.App._repair_autostart = lambda self, *a, **k: None
gui.App._cleanup_legacy_task = lambda self, *a, **k: None   # 跑 schtasks，测试不碰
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

_orig_ui = app._ui
def _ui_guard(fn):
    def _wrapped():
        try:
            return fn()
        except Exception as e:
            _record_async("ui", repr(e))
            raise
    return _orig_ui(_wrapped)
app._ui = _ui_guard

# 全脚本桩掉 _load_page：do_search/refresh/switch_tab 会起真实网络线程，晚到的
# _render_grid 随时覆盖网格内容——曾让 E 组空态按钮在断言瞬间被真实结果清掉（随机 FAIL）。
# 签名必须兼容 _spawn_load_page 传入的 req。
app._load_page = lambda req=None, *a, **k: None
app._load_source = lambda key=None, req=None, *a, **k: None

try:
    root.update_idletasks()
    root.update()
    chk("root.update()", True)
except Exception as e:
    chk("root.update()", False, repr(e)[:200])

# Cold-start English gate runs the actual App with synthetic data and no HTTP.
if "--english-smoke" in sys.argv:
    import wp_i18n as _I_en
    import wp_sources as _S_en
    import wp_pages_view as _P_en
    import wp_theme as _T_en
    import re as _re_en

    def _texts_en(widget):
        texts = []
        try:
            texts.append(str(widget.cget("text")))
        except (tk.TclError, AttributeError):
            pass
        for child in widget.winfo_children():
            texts.extend(_texts_en(child))
        return texts

    def _dialog_en(open_dialog, expected):
        before = set(root.winfo_children())
        open_dialog()
        root.update_idletasks(); root.update()
        created = [w for w in root.winfo_children() if w not in before and isinstance(w, tk.Toplevel)]
        labels = sum((_texts_en(w) for w in created), [])
        chk("English dialog: " + expected, expected in labels, labels[:10])
        for w in created:
            w.destroy()

    chk("English cold-start language", _I_en.current_lang() == "en")
    saved = app.st.get("sources")
    source = _S_en.SOURCES["x"]
    old_status = source.get("status_fn")
    try:
        app.st["sources"] = {"x": {"key": "test-only-synthetic-alpha"}}
        source["status_fn"] = lambda: "就绪 45/50"
        for scheme in ("vinyl", "parchment"):
            _P_en.set_ui_scheme(app, scheme, toggle_tone=True)
            chk(scheme + " English UI queue drained", _drain_ui())
            root.update_idletasks(); root.update()
            app._refresh_key_summary()
            summary = str(app._key_summary.cget("text"))
            chk(scheme + " English settings summary translated and masked",
                "Ready 45/50" in summary and "Not configured" in summary
                and not _re_en.search(r"[\u4e00-\u9fff：]", summary)
                and "test-only-synthetic-alpha" not in summary, summary)
            chk(scheme + " scheme constructed", _T_en.current_palette().scheme == scheme)
        for raw, translated in (("冷却中", "Cooldown"), ("限流(1h)", "Rate limit(1h)"),
                                ("就绪 配额已用尽", "Ready Quota exhausted")):
            source["status_fn"] = lambda status=raw: status
            app._refresh_key_summary()
            summary = str(app._key_summary.cget("text"))
            chk("English status: " + translated, translated in summary
                and not _re_en.search(r"[\u4e00-\u9fff：]", summary), summary)
        _dialog_en(lambda: app._open_key_dialog("x"), "Test connection")
        _dialog_en(app.sched_rule_add, "Save")
        ok, msg = _S_en.verify_key("x", "")
        chk("English API-key validation", not ok and msg == "Enter an API key", msg)
        old_http = _wp_net.http_get
        class _Fake401(Exception):
            code = 401
        try:
            def _unauthorized(*_a, **_kw):
                raise _Fake401()
            _wp_net.http_get = _unauthorized
            ok, msg = _S_en.verify_key("x", "test-only")
            chk("English API-key rejected", not ok and "Invalid or expired API key" in msg, msg)
            _wp_net.http_get = lambda *_a, **_kw: b"{}"
            ok, msg = _S_en.verify_key("x", "test-only")
            chk("English API-key connected", ok and "Connected" in msg, msg)
        finally:
            _wp_net.http_get = old_http
    finally:
        source["status_fn"] = old_status
        app.st["sources"] = saved
    chk("English final UI queue drained", _drain_ui())
    chk("English no async exceptions", not _ASYNC_ERRORS, _ASYNC_ERRORS)
    root.destroy()
    print("\n== ENGLISH RESULT: " + ("ALL PASS" if not fail else "FAILED: " + ", ".join(fail)))
    sys.exit(0 if not fail else 1)

# 设置页 KEY 行正确性（P0 修复目标）
chk("settings page exists", hasattr(app, "page_settings"))
chk("行内 KEY 输入框已随弹窗化移除（_key_rows 为空）",
    not getattr(app, "_key_rows", {}),
    str(getattr(app, "_key_rows", {})))
chk("status labels 已随弹窗化移除（无行内标签）",
    not getattr(app, "_src_status_labels", {}),
    str(list(getattr(app, "_src_status_labels", {}))))
# v2.11：KEY 改为弹窗配置，设置页只留"已配置状态"摘要行
import wp_sources as ws
app._refresh_key_summary()
_summary = app._key_summary.cget("text")
chk("KEY 摘要行已填充", bool(_summary.strip()), _summary.replace("\n", " | "))
chk("摘要行含两个 KEY 源（Pexels/Unsplash）",
    "Pexels" in _summary and "Unsplash" in _summary,
    _summary.replace("\n", " | "))
# 摘要内容应与实际配置一致（未配则"未配置"）
_expect_fav = "未配置" if not ws._source_key("x") else None
chk("摘要行 Pexels 状态与配置一致",
    (_expect_fav is not None and "Pexels：未配置" in _summary) or _expect_fav is None,
    _summary.replace("\n", " | "))
# 弹窗可打开且结构完整
try:
    app._open_key_dialog()
    root.update_idletasks()
    _dlg = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
    chk("KEY 配置弹窗可打开", len(_dlg) == 1, f"Toplevel={len(_dlg)}")
    if _dlg:
        _d = _dlg[0]
        _txt = []
        def _collect(x):
            for c in x.winfo_children():
                try:
                    _t = c.cget("text")
                    if _t:
                        _txt.append(str(_t))
                except Exception:
                    pass
                _collect(c)
        _collect(_d)
        chk("弹窗标题为「配置图源 API KEY」", _d.title() == "配置图源 API KEY", _d.title())
        chk("弹窗含测试连接/取消/保存三按钮",
            "测试连接" in _txt and "取消" in _txt and "保存" in _txt, str(_txt))
        try:
            _d.grab_release()
        except Exception:
            pass
        _d.destroy()
except Exception as e:
    chk("KEY 配置弹窗可打开", False, repr(e)[:120])
# chips 含 Pexels/Unsplash；Openverse(o) 与维基(c) 已下线
chip_keys = list(getattr(app, "_chip_widgets", {}))
chk("chips incl x n", ("x" in chip_keys and "n" in chip_keys), str(chip_keys))
chk("chips 无 o（Openverse 下线）", "o" not in chip_keys, str(chip_keys))
chk("chips 无 c（维基 2.10 下线）", "c" not in chip_keys, str(chip_keys))

# A3 图源开关卡片：6 源（p/b/k/l/x/n）齐全，开关+状态标签一一对应
# 维基 "c" 于 2.10 下线，移入 LEGACY_PREFIXES（保旧收藏，不再出现在源管理）
sw_keys = list(getattr(app, "_src_switches", {}))
st_keys = list(getattr(app, "_src_switch_status", {}))
chk("src switches 6 源（维基已下线）", set(sw_keys) == {"p", "b", "k", "l", "x", "n"}, str(sw_keys))
chk("src switches 与状态标签一一对应", set(st_keys) == set(sw_keys),
    f"sw={sw_keys} st={st_keys}")

# B1 权重 Spinbox：进自动池的 5 源有权重输入，本地 l 无；初值=现行为默认
w_keys = list(getattr(app, "_src_weight_vars", {}))
chk("权重 Spinbox 5 源（无 l）", set(w_keys) == {"p", "b", "k", "x", "n"}, str(w_keys))
_wv = getattr(app, "_src_weight_vars", {})
_exp = {"p": 24, "b": 14, "k": 36, "x": 18, "n": 18}
_got = {p: _wv[p].get() for p in _wv}
chk("Spinbox 初值=各消费点默认", _got == _exp, f"{_got} vs {_exp}")

# 图库合并（2026-09-22）：fav+mine 合成 gallery 单页，内部 收藏/成品 筛选
nav_keys = set(getattr(app, "nav_items", {}))
chk("导航含 gallery", "gallery" in nav_keys, str(nav_keys))
chk("导航无独立 fav/mine", not ({"fav", "mine"} & nav_keys), str(nav_keys))

# 搜索库并入全部页（2026-09-23）：侧栏无 search 项；mix 页内搜索模式可进入/退出
chk("导航无独立 search 项", "search" not in nav_keys, str(nav_keys))
def _mgr(w):
    try:
        return w.winfo_manager()
    except tk.TclError:
        return ""
chk("浏览态（2.16 羊皮纸纯净墙）：旧横幅不占位", _mgr(app.hero_wrap) == "", _mgr(app.hero_wrap))
chk("浏览态：搜索提示条隐藏", _mgr(app.search_hint_row) == "")
chk("浏览态：chips 微词条显示", _mgr(app.chips_row) == "pack")
# 进入搜索模式（模拟用户回车 do_search）：_searching 置位、横幅保持隐藏、微词条仍在
app._tab = "mix"
app._focus_search()          # 实际聚焦：移除占位符
app._q_hist_hide()
app.q_var.set("海岸")
app.do_search(None)
_drain_ui()
chk("搜索模式：_searching 置位", getattr(app, "_searching", False) is True)
chk("搜索模式：旧横幅保持隐藏", _mgr(app.hero_wrap) == "", _mgr(app.hero_wrap))
chk("搜索模式：chips 微词条仍显示", _mgr(app.chips_row) == "pack")
# 退出搜索模式（点来源 chip「全部」）：_searching 复位、微词条正常显示
app._exit_search_mode()
_drain_ui()
chk("退出搜索：_searching 复位", getattr(app, "_searching", True) is False)
chk("退出搜索：chips 微词条正常显示", _mgr(app.chips_row) == "pack", _mgr(app.chips_row))
chk("退出搜索：搜索提示条隐藏", _mgr(app.search_hint_row) == "")
chk("退出搜索：src_filter 归 all", getattr(app, "_src_filter") == "all")
# 空白/占位不进入搜索：真实 Tk 输入框状态
app.do_search(None)
_drain_ui()
chk("占位符搜索不进入搜索", getattr(app, "_searching", True) is False)
app._ph_off()
app.q_var.set("")
app.do_search(None)
_drain_ui()
chk("空词搜索不进入搜索", getattr(app, "_searching", True) is False)
app._ph_on()
# v2.11：图库「收藏/成品」双筛选已合并为单列表（见 _gallery_items）
chk("图库筛选条已移除（无 _gal_filter_widgets）",
    not hasattr(app, "_gal_filter_widgets"))
chk("图库筛选状态已移除（无 _gallery_filter）",
    not hasattr(app, "_gallery_filter"))
# 合并后 _gallery_items 直接返回「收藏+成品按时间倒序」的混合列表
try:
    gal = app._gallery_items()
    chk("_gallery_items 返回合并列表", isinstance(gal, list), f"共 {len(gal)} 条")
    chk("合并列表每条都带 _at 排序键与 _src 来源",
        all("_at" in it and "_src" in it for it in gal),
        str(sorted({it.get("_src") for it in gal})))
    chk("合并列表按 _at 倒序（新的在上）",
        all(gal[i].get("_at", 0) >= gal[i + 1].get("_at", 0)
            for i in range(len(gal) - 1)),
        str([it.get("_at") for it in gal][:5]))
except Exception as e:
    chk("_gallery_items 返回合并列表", False, repr(e)[:120])

# B2 配额显示：quota_suffix 读 wp_net.RATE_LIMITS（未探测时为空串，不报错）
import wp_net as _n
_n.RATE_LIMITS["api.unsplash.com"] = {"limit": 50, "remaining": 49, "reset": 0, "at": 0}
chk("quota_suffix 格式化", ws.quota_suffix("api.unsplash.com") == " 49/50",
    ws.quota_suffix("api.unsplash.com"))
chk("quota_suffix 无数据返回空串", ws.quota_suffix("nonexistent.host") == "")
del _n.RATE_LIMITS["api.unsplash.com"]

# 「上一张」仅私藏图库页头展示，在 mix 页不显示在主视口；换一批通过顶栏 MinimalIconBtn 与 shuffle_batch 触发
import wp_widgets as _W_smk
app.switch_tab("mix")
root.update_idletasks(); root.update()
_mix_undo_in_viewport = bool(app.undo_btn.winfo_ismapped())
chk("上一张在「全部」页不显示在主视口", not _mix_undo_in_viewport)
app.switch_tab("gallery")
root.update_idletasks(); root.update()
chk("上一张在「图库」页头挂载显示", app.undo_btn.winfo_manager() == "pack")
chk("换一批行为 shuffle_batch 可调用", callable(getattr(app, "shuffle_batch", None)))
def _collect_min_icons(w):
    out = []
    if isinstance(w, _W_smk.MinimalIconBtn):
        out.append(w)
    for c in w.winfo_children():
        out.extend(_collect_min_icons(c))
    return out
_top_icons = _collect_min_icons(root)
chk("顶栏 MinimalIconBtn 工具图标齐全", len(_top_icons) >= 3, f"count={len(_top_icons)}")

# ================= 新功能回归（#59-#62，2026-09-24） =================
import time as _time

# ---- M 组：卡片右键菜单（#62）。拦截 Menu.tk_popup 记录菜单项，不真弹 ----
try:
    import tkinter as _tk
    _popped = []
    _orig_popup = _tk.Menu.tk_popup
    def _fake_popup(self, x, y, **kw):
        # 注意：index("end") 是最后一项的索引，项数 = end + 1（漏 +1 恒丢最后一项）
        _n = (self.index("end") or 0) + 1 if self.index("end") != "none" else 0
        _popped.append([self.entrycget(i, "label") for i in range(_n)])
    _tk.Menu.tk_popup = _fake_popup
    class _Ev:
        x_root, y_root = 120, 120
    # 在线源项（x=Pexels）：应有 设为壁纸/收藏/打开来源页/复制链接
    _it_x = {"sid": "x1234567", "label": "t", "author": "a",
             "full": "https://x.example/probe.jpg"}
    app.card_menu(_Ev(), _it_x)
    _m1 = _popped[-1] if _popped else []
    chk("右键菜单-在线源四项",
        "设为壁纸" in _m1 and "♥ 收藏" in _m1 and "打开来源页 ↗" in _m1
        and "复制图片链接" in _m1, str(_m1))
    _it_bad = dict(_it_x, sid="x_probe1")
    app.card_menu(_Ev(), _it_bad)
    chk("右键菜单-非法源ID不提供来源跳转", "打开来源页 ↗" not in _popped[-1])
    # 本地项（l 前缀，full=本地路径）：应显示"打开本地文件目录"而非来源页
    _it_l = {"sid": "l_probe", "label": "L", "full": __file__}
    app.card_menu(_Ev(), _it_l)
    _m2 = _popped[-1] if _popped else []
    chk("右键菜单-本地项", "打开本地文件目录" in _m2 and "打开来源页 ↗" not in _m2,
        str(_m2))
    # 已收藏项：收藏按钮文案变"取消收藏"（以 favorites 实时判断，不只看 _fav）
    _it_f = dict(_it_x); _it_f["_fav"] = True
    app.st.setdefault("favorites", [])
    if _it_f["sid"] not in app.st["favorites"]:
        app.st["favorites"].append(_it_f["sid"])
    app.card_menu(_Ev(), _it_f)
    chk("右键菜单-已收藏文案", "取消收藏" in (_popped[-1] if _popped else []),
        str(_popped[-1] if _popped else []))
    _tk.Menu.tk_popup = _orig_popup
except Exception as e:
    chk("右键菜单可调用", False, repr(e)[:150])

# ---- H 组：搜索历史（#60）。纯内存，不 save 不碰真实 settings.json ----
_orig_hist = app.st.get("search_history")
try:
    app.st["search_history"] = []
    app._record_search_history("风景")
    app._record_search_history("海洋")
    app._record_search_history("风景")
    _h = app.st["search_history"]
    chk("历史去重置顶", _h == ["风景", "海洋"], str(_h))
    app._record_search_history("")
    app._record_search_history("   ")
    chk("空词不入史", app.st["search_history"] == ["风景", "海洋"],
        str(app.st["search_history"]))
    for i in range(12):
        app._record_search_history(f"q{i}")
    _h2 = app.st["search_history"]
    chk("历史上限 10", len(_h2) == 10 and _h2[0] == "q11", str(_h2))
finally:
    if _orig_hist is None:
        app.st.pop("search_history", None)
    else:
        app.st["search_history"] = _orig_hist

# ---- S 组：seen 去重池落盘（#61）。monkeypatch save_settings 捕获、不落盘 ----
_orig_ss = gui.save_settings
try:
    _captured = {}
    gui.save_settings = lambda s: (_captured.update(seen=s.get("seen")), True)[1]
    app._seen = [f"k{i}" for i in range(450)]
    app.save()
    _cs = _captured.get("seen") or []
    chk("seen 400 截断落盘", len(_cs) == 400, f"len={len(_cs)}")
    chk("seen 保留最新尾部", bool(_cs) and _cs[-1] == "k449" and _cs[0] == "k50",
        f"first={_cs[:1]} last={_cs[-1:]}")
finally:
    gui.save_settings = _orig_ss

# ---- L 组：光箱翻图（#59）。stub http_get 必失败 → "加载失败"文本可观察 ----
_orig_http = gui.http_get
try:
    def _http_fail(url, **kw):
        raise RuntimeError("net stubbed")
    gui.http_get = _http_fail

    def _wait(pred, secs=3.0):
        t0 = _time.time()
        while _time.time() - t0 < secs:
            _drain_ui(0.08)
            if pred():
                return True
            _time.sleep(0.02)
        return False

    def _lb_canvas():
        # 窗口创建有竞态：最多等 1s，每轮 pump 事件循环
        t0 = _time.time()
        while _time.time() - t0 < 1.0:
            root.update()
            tops = [w for w in root.winfo_children()
                    if isinstance(w, tk.Toplevel) and w.winfo_exists()]
            for t in tops:
                for c in t.winfo_children():
                    if isinstance(c, tk.Canvas):
                        return t, c
            _time.sleep(0.03)
        return None, None

    def _load_txt(c):
        for i in c.find_all():
            try:
                txt = c.itemcget(i, "text")
            except tk.TclError:
                continue
            if txt:
                return i, txt
        return None, ""

    # L1：item 不在当前页 _last_items → idx None → ←/→ 无效（hero 语义）
    # 先排空搜索/骨架留下的 _ui 任务，再用固定夹具，避免晚到的
    # _show_grid_loading 把 _last_items 清成 []。
    _drain_ui()
    _LB_FIXTURE = [{"sid": "x_probeA", "label": "A", "author": "",
                    "full": "https://x.example/A.jpg"},
                   {"sid": "x_probeB", "label": "B", "author": "",
                    "full": "https://x.example/B.jpg"}]
    app._tab = "mix"
    app._last_items = list(_LB_FIXTURE)
    app.items = list(_LB_FIXTURE)
    _it_hero = {"sid": "x_hero_not_in_page", "label": "H", "author": "",
                "full": "https://x.example/H.jpg"}
    app.preview(_it_hero)
    _wait(lambda: getattr(app, "_lb_open", False)
          and getattr(app, "_lb_nav_items", None) == _LB_FIXTURE)
    _lb1, _cv1 = _lb_canvas()
    chk("光箱可打开", _lb1 is not None and getattr(app, "_lb_open", False))
    chk("翻图上下文 _lb_nav_items 已设",
        app._lb_nav_items == app._last_items)
    _wait(lambda: _load_txt(_cv1)[1].startswith("加载失败"))
    _id0, _txt0 = _load_txt(_cv1)
    _lb1.event_generate("<Left>")
    root.update(); _time.sleep(0.1); root.update()
    _id1, _txt1 = _load_txt(_cv1)
    chk("hero 图（无 idx）左键不翻图", _id1 == _id0 and _txt1.startswith("加载失败"),
        f"id {_id0}->{_id1}")
    # 关闭 hero 光箱
    _lb1.event_generate("<Escape>")
    root.update()
    _wait(lambda: not getattr(app, "_lb_open", True))

    # L2：item 在页内（第 2 张，idx=1）→ <Left> 翻到 idx=0：
    # nav_to 会 cv.delete("all") 重建 loading → 文本 item id 必变
    _drain_ui()
    app._last_items = list(_LB_FIXTURE)
    app.items = list(_LB_FIXTURE)
    app.preview(app._last_items[1])
    root.update()
    _lb2, _cv2 = _lb_canvas()
    chk("光箱二次打开", _lb2 is not None and _lb2 is not _lb1)
    _wait(lambda: _load_txt(_cv2)[1].startswith("加载失败"))
    _idA, _ = _load_txt(_cv2)
    _lb2.event_generate("<Left>")
    _ok = _wait(lambda: (_load_txt(_cv2)[0] != _idA) and _idA != 0)
    _idB, _txtB = _load_txt(_cv2)
    chk("←键翻图触发 nav_to（画布重建）", _ok and _idB and _idB != _idA,
        f"id {_idA}->{_idB} txt={_txtB[:30]}")
    # nav 后新代数在途线程若晚到不得覆盖：再等其失败文本落到"新" loading 上
    _wait(lambda: _txtB and _load_txt(_cv2)[1].startswith("加载失败"))
    chk("翻图后新 loading 正常报错（gen 匹配）",
        _load_txt(_cv2)[1].startswith("加载失败"), _load_txt(_cv2)[1][:40])
    _lb2.event_generate("<Escape>")
    root.update()
    _wait(lambda: not getattr(app, "_lb_open", True))
    app._last_items = []
except Exception as e:
    chk("光箱翻图链路", False, repr(e)[:200])
    traceback.print_exc()
finally:
    gui.http_get = _orig_http

# ================= polish 分支新功能回归（#65-#68，2026-09-24） =================
import types as _types

def _pump(ms=300):
    t0 = _time.time()
    while _time.time() - t0 < ms / 1000.0:
        root.update(); _time.sleep(0.02)

# K/SK/E 组共用的隔离桩：do_search/_exit_search_mode 会 save() 全量落盘 +
# 起 _load_page 网络线程——本段断言只看内存状态，落盘和真实渲染都必须挡掉，
# 否则会污染真实 settings.json / 竞态改坏 grid_frame。
_orig_save = app.save
_orig_lp = getattr(type(app), "_load_page")
app.save = lambda: None
app._load_page = lambda req=None, *a, **k: None
app._load_source = lambda key=None, req=None, *a, **k: None

class _KE:
    """模拟键盘事件：只带 _on_kb 读的 keysym/state 两个字段"""
    def __init__(self, keysym, state=0):
        self.keysym, self.state = keysym, state

# ---- K 组：全局键盘流（#65） ----
try:
    _tab_before = app._tab
    # withdraw 窗口下前序测试可能让焦点滞留在 q_entry；非打字态段落显式固定无焦点
    app.root.focus_get = lambda: None
    # K1 '/' 聚焦搜索：占位符清除 = _focus_search 生效的直接证据。
    # focus_set 在 withdraw 窗口上不可靠 → 桩掉，断言聚焦动作本身发生。
    app._q_hist_hide()
    _orig_ph = getattr(app, "_ph_active", False)
    app._ph_active = True; app._ph_on()
    app.q_entry.focus_set = lambda: None          # 实例属性遮蔽方法
    r = app._on_kb(_KE("slash"))
    chk("K1 /聚焦搜索（占位符清除）", r == "break" and app._ph_active is False)
    del app.q_entry.focus_set
    # K2 Esc 退出搜索模式：do_search 置位（save/_load_page 已桩掉）→
    # Esc 后 _searching 复位。_exit_search_mode 经 _ui 投递 _show_grid_loading，
    # 先 pump 排空（顺带给 SK 组预热一条骨架）。
    app._tab = "mix"
    app._focus_search()
    app._q_hist_hide()
    app.q_var.set("海岸")
    app.do_search(None)
    chk("K2 前置：进入搜索", app._searching is True)
    app._on_kb(_KE("Escape"))
    chk("K2 Esc退出搜索模式", app._searching is False)
    _drain_ui()
    _pump(120)
    # K3 'g' 跳图库（非打字态 focus_get()=None）
    r = app._on_kb(_KE("g"))
    chk("K3 g跳图库", r == "break" and app._tab == "gallery", app._tab)
    # K4 Ctrl+Right 按侧栏顺序翻页：gallery → rotate
    app._on_kb(_KE("Right", 0x4))
    chk("K4 Ctrl+→切页", app._tab == "rotate", app._tab)
    app._on_kb(_KE("Left", 0x4))
    chk("K4b Ctrl+←回页", app._tab == "gallery", app._tab)
    # K5 'r' 换一批：桩掉 shuffle_batch 计数（只测分发，不测网络）
    _calls = []
    app.shuffle_batch = lambda: _calls.append(1)
    app._tab = "mix"
    app._on_kb(_KE("r"))
    chk("K5 r换一批", len(_calls) == 1)
    del app.shuffle_batch
    # K6 焦点在 Entry 时单字母放行（打字不误触）：桩 focus_get 返回搜索框
    app.root.focus_get = lambda: app.q_entry
    r = app._on_kb(_KE("g"))
    chk("K6 entry打字时g放行", r is None and app._tab == "mix", f"{r} {_tab_before}")
    r = app._on_kb(_KE("slash"))
    chk("K6b entry打字时/放行", r is None)
    r = app._on_kb(_KE("Escape"))
    chk("K6c entry里Esc仍响应", r == "break")
    # 恢复非打字态焦点测 K7/K8
    app.root.focus_get = lambda: None
    # K7 光箱打开时键盘让位：_lb_open=True → 一切键 break 且不分发
    app._lb_open = True
    _tab_snap = app._tab
    r = app._on_kb(_KE("g"))
    chk("K7 光箱打开g让位", r == "break" and app._tab == _tab_snap)
    app._lb_open = False
    # K8 Ctrl+K 聚焦搜索（同 K1 判据）
    app._ph_active = True; app._ph_on()
    app.q_entry.focus_set = lambda: None
    r = app._on_kb(_KE("k", 0x4))
    chk("K8 Ctrl+K聚焦搜索", r == "break" and app._ph_active is False)
    del app.q_entry.focus_set
    app._tab = _tab_before
    app._q_hist_hide()
except Exception as e:
    chk("K 键盘流链路", False, repr(e)[:200])
    traceback.print_exc()
finally:
    if "focus_get" in app.root.__dict__:
        del app.root.focus_get
# 注：save/_load_page 桩由末尾 T 组 finally 统一解除（K/SK/E/T 全程依赖它隔离副作用）

# ---- SK 组：单 Canvas 骨架屏加载态（#66） ----
try:
    app._tab = "mix"
    app._show_grid_loading("骨架测试")
    _pump(400)                       # 等 _ui 队列 + animator 起播
    vis_kids = [w for w in app.grid_frame.winfo_children() if w.winfo_manager()]
    _skel_cv = vis_kids[0] if (len(vis_kids) == 1 and type(vis_kids[0]) is tk.Canvas) else None
    _n_bar_cells = (len(_skel_cv.find_withtag("skel_bar")) // 2) if _skel_cv else 0
    chk("SK1 单画布骨架卡铺出（≥cols*2）",
        _skel_cv is not None and _n_bar_cells >= app.cols * 2,
        f"vis={len(vis_kids)} cells={_n_bar_cells} cols={app.cols}")
    chk("SK2 网格可见区仅 1 个骨架 Canvas（无文字占位Label）",
        len(vis_kids) == 1 and type(vis_kids[0]) is tk.Canvas,
        str([type(w).__name__ for w in vis_kids]))
    _n_shine = len(_skel_cv.find_withtag("skel_shine")) if _skel_cv else 0
    _n_base = len(_skel_cv.find_withtag("skel_base")) if _skel_cv else 0
    chk("SK3 单画布铺齐扫光带与底块",
        _skel_cv is not None and _n_shine >= app.cols * 2 and _n_base >= app.cols * 2,
        f"shine={_n_shine} base={_n_base} cols={app.cols}")
    # SK4 轮询等：tween 用 on_done 链式续播，上一帧弹出与下一帧注册之间存在空窗，
    # 单次快照可能正好落在空窗里假阴性；动画真挂了则轮询到超时仍 False，不放水。
    _t4 = _time.time()
    while _time.time() - _t4 < 2.0 and not (
            app.anim.is_animating("skel_sweep") and app.anim.is_animating("skel_breathe")):
        root.update(); _time.sleep(0.02)
    chk("SK4 扫光+呼吸 tween 都在播",
        app.anim.is_animating("skel_sweep") and app.anim.is_animating("skel_breathe"))
    app._stop_skeleton()
    vis_after = [w for w in app.grid_frame.winfo_children() if w.winfo_manager()]
    chk("SK5 stop销毁骨架画布",
        len(vis_after) == 0 and app._grid_ctrl._skel_cv is None,
        f"vis={len(vis_after)} cv={app._grid_ctrl._skel_cv}")
    chk("SK6 stop后tween摘除", not app.anim.is_animating("skel_sweep")
        and not app.anim.is_animating("skel_breathe"))
    for w in list(app.grid_frame.winfo_children()):
        if not w.winfo_manager():
            continue
        w.destroy()
except Exception as e:
    chk("SK 骨架屏链路", False, repr(e)[:200])
    traceback.print_exc()

# ---- E 组：空态引导（#67） ----
def _find_buttons(rootw, want):
    from wp_controls import RoundedButton
    out = []
    def _walk(w):
        for c in w.winfo_children():
            if isinstance(c, (gui.FlatButton, RoundedButton)) and want in c.cget("text"):
                out.append(c)
            _walk(c)
    _walk(rootw)
    return out
try:
    _orig_fav = app.st.get("favorites")
    # E1 图库空态（v2.11 合并后只有一个）：按两库实际数量给对应引导
    app.st["favorites"] = []
    app._tab = "gallery"
    app._render_grid([])
    # 空态是 _render_grid 内部 job() **延迟渲染**的，固定 _pump(300) 预算在
    # 机器繁忙/Configure 事件多时不够，E1 会间歇转红（实测同一份代码 3 连绿
    # 之后又红）。产品侧空态确实会渲染（单独复现与插桩均已确认），故这里改为
    # 轮询等待到出现为止——锁的是"最终会渲染"，不是"300 次 update 内渲染"。
    _pump(300)
    _t0 = time.time()
    btns = _find_buttons(app.grid_frame, "去逛「全部壁纸」")
    while time.time() - _t0 < 3.0 and not btns:
        root.update()
        time.sleep(0.01)
        btns = _find_buttons(app.grid_frame, "去逛「全部壁纸」")
    chk("E1 图库空态引导按钮", len(btns) == 1, str([b.cget("text") for b in btns]))
    # 按钮命令指向 switch_tab("mix")：直接执行看页签切走
    if btns:
        btns[0]._command()
        chk("E1b 空态按钮点击切页", app._tab == "mix", app._tab)
    # E2 合并后：空态按钮按两库实际数量给——"两边都空"才给双出口；
    # 有一类时不误导用户（"只有成品没收藏"不该让他去开轮换）。
    app._tab = "gallery"
    app._render_grid([])
    _pump(300)
    _b_mix = _find_buttons(app.grid_frame, "去逛「全部壁纸」")
    _b_rot = _find_buttons(app.grid_frame, "去开自动轮换")
    _n_fav = len(app.st.get("favorites") or [])
    _n_mine = len(app._mine_items())
    chk("E2 图库空态按钮随两库实际情况给",
        len(_b_mix) == 1 and (len(_b_rot) == 1) if (_n_fav and _n_mine)
        else len(_b_mix) == 1,
        f"fav={_n_fav} mine={_n_mine} 按钮={len(_b_mix)}+{len(_b_rot)}")
    # E3 搜索零结果：退出搜索按钮
    app._tab = "mix"; app._searching = True; app._search_q = "不存在的词"
    app._render_grid([])
    _pump(300)
    eb = _find_buttons(app.grid_frame, "退出搜索")
    chk("E3 搜索零结果退出按钮", len(eb) == 1)
    if eb:
        # _exit_search_mode 被 _load_page/save 桩包住，可安全直调
        eb[0]._command()
        chk("E3b 按钮命令退出搜索模式", app._searching is False)
    app._searching = False
    # E4 通用空态（all 筛选离线导流私藏图库；单源筛选保留「回『全部壁纸』」）
    app._tab = "mix"
    app._src_filter = "all"
    app._render_grid([])
    _pump(300)
    chk("E4 通用空态双按钮（all 筛选离线导流私藏图库）",
        len(_find_buttons(app.grid_frame, "换一批")) == 1
        and len(_find_buttons(app.grid_frame, "打开私藏图库（离线可用）")) == 1)
    app._src_filter = "p"
    app._render_grid([])
    _pump(300)
    chk("E4b 单源筛选空态次按钮为回「全部壁纸」",
        len(_find_buttons(app.grid_frame, "换一批")) == 1
        and len(_find_buttons(app.grid_frame, "回「全部壁纸」")) == 1)
    app._src_filter = "all"
    for w in list(app.grid_frame.winfo_children()):
        w.destroy()
finally:
    if _orig_fav is not None:
        app.st["favorites"] = _orig_fav
    # v2.11 起无 _gallery_filter 状态（图库已合并成单列表）

# ---- T 组：2.16 极简黑白双模式（"light" 白色·羊皮纸 / "dark" 暗黑·黑胶） ----
try:
    import wp_theme as _th
    chk("T1 注册表精确为 light/dark 双生色板",
        set(_th._PALETTES) == {"light", "dark"},
        str(set(_th._PALETTES)))
    chk("T2 下拉标签精确包含 light/dark",
        set(_th.THEME_MODE_LABELS) == {"light", "dark"}
        and "白色" in _th.THEME_MODE_LABELS["light"]
        and "暗黑" in _th.THEME_MODE_LABELS["dark"],
        str(_th.THEME_MODE_LABELS))
    chk("T3 主题解析与旧配置兼容归一",
        _th._resolve_theme("dark") == "dark"
        and _th._resolve_theme("light") == "light"
        and _th._resolve_theme("graphite") == "dark"
        and all(_th._resolve_theme(k) == "light"
                for k in ("pine", "sand", "auto", "time")),
        str({k: _th._resolve_theme(k)
             for k in ("dark", "light", "graphite", "pine", "sand", "auto", "time")}))
    chk("T4 未注册名回落有效色板", _th._resolve_theme("bogus") in _th._PALETTES,
        _th._resolve_theme("bogus"))
    # 在 ("light", "dark") 之间调用 apply_theme，断言不抛异常且色值确实变化生效
    _th.apply_theme("dark")
    _apply_err = []
    _no_op = []
    for _pn in ("light", "dark"):
        _before_bg = _th.C_BG
        try:
            _th.apply_theme(_pn)
        except Exception as e:
            _apply_err.append(f"{_pn}: {type(e).__name__}: {e}")
            continue
        if _th.C_BG == _before_bg:
            _no_op.append(_pn)
    chk("T5 黑白双模式 apply 不抛", not _apply_err, "; ".join(_apply_err))
    chk("T5b apply 后色值确实生效（静默 no-op 也算失败）", not _no_op,
        f"这些色板 apply 后 C_BG 没变化：{_no_op}")
    # 叠层豁免色恒保持暗底（照片白字可读性护栏）——任一浅系/暗系都不得覆盖
    _th.apply_theme("dark")
    chk("T6 叠层色不跟主题",
        _th.C_HERO_RIDGE == _th._THEME_DARK["C_HERO_RIDGE"]
        and _th.C_TB_CLOSE == _th._THEME_DARK["C_TB_CLOSE"])
    # 完整 set_theme_mode / rebuild 链路：切入暗黑黑胶 (#141414) 再切回羊皮纸 (#F7F4ED)
    app._q_hist_hide()
    _th0 = app._cur_theme
    app._tab = "gallery"
    app.set_theme_mode("dark")
    root.update()
    chk("T7 切 dark 暗黑黑胶生效",
        app._cur_theme == "dark" and _th.C_BG.upper() == "#141414",
        f"theme={app._cur_theme} bg={_th.C_BG}")
    app.set_theme_mode("light")
    root.update()
    chk("T8 切回 light 羊皮纸不粘色",
        app._cur_theme == "light" and _th.C_BG.upper() == "#F7F4ED",
        f"theme={app._cur_theme} bg={_th.C_BG}")
    if _th0 != app._cur_theme:
        app.rebuild_ui(_th0)
        root.update()
    app._tab = "mix"
except Exception as e:
    chk("T 主题扩展链路", False, repr(e)[:200])
    traceback.print_exc()
finally:
    # 恢复真实 save/_load_page（rebuild 后 app.save 桩随树重建仍是实例属性，
    # 但为保险显式删除实例桩，回到类方法）
    for attr in ("save", "_load_page", "_load_source"):
        if attr in app.__dict__:
            delattr(app, attr)
    # 类级桩仍在，避免 T 组之后真实 _load_page(req) 再被拉起
    _th.apply_theme(app._cur_theme)   # 广播复位到当前主题（T5/T6 apply 过别的）

# ---- U 组：关于页快捷键小抄 + 设置页主题色板预览（#70/#71，2026-09-26） ----
try:
    _labels = set()
    def _walk_labels(w):
        for c in w.winfo_children():
            if isinstance(c, tk.Label):
                try:
                    _labels.add(str(c.cget("text")))
                except tk.TclError:
                    pass
            _walk_labels(c)
    _walk_labels(app.page_about)   # 注意：card() 每次调用新建空卡，必须遍历整页
    chk("U1 关于页快捷键标题", "键盘快捷键" in _labels)
    chk("U2 小抄条目齐全",
        all(any(k in t for t in _labels) for k in
            ("聚焦搜索框", "私藏", "换一批", "灯箱")),
        str([t for t in _labels if any(ch in t for ch in "搜索私藏图库灯箱")])[:150])
    # 2.16 设置页外观模式卡片选项精确为 {"light", "dark"}
    _tc = getattr(app, "_theme_cards", {})
    chk("U3 主题色板选项精确为 light/dark", set(_tc) == {"light", "dark"}, str(sorted(_tc)))
    chk("U4 当前 theme_mode 在色板选项中", app.theme_mode in _tc,
        f"mode={app.theme_mode} keys={sorted(_tc)}")
except Exception as e:
    chk("U 小抄/色板预览链路", False, repr(e)[:200])
    traceback.print_exc()

# ---- V 组：开机自启 UX（#73，2026-09-26）：startup_show 开关 + 命令形态映射 ----
try:
    chk("V1 设置页「开机显示主界面」SwitchPill 在", hasattr(app, "startup_show_sw"))
    _prev = app.st.get("startup_show")
    app.st["startup_show"] = False
    _cmd_off = app._autostart_expected_cmd()
    chk("V2 startup_show 关 → 命令带 --minimized", "--minimized" in _cmd_off, _cmd_off)
    app.st["startup_show"] = True
    _cmd_on = app._autostart_expected_cmd()
    chk("V3 startup_show 开 → 命令不带 --minimized", "--minimized" not in _cmd_on, _cmd_on)
    app.st["startup_show"] = _prev   # 复位，不污染真实 settings
except Exception as e:
    chk("V 自启开关链路", False, repr(e)[:200])
    traceback.print_exc()

# ---- V4 组：2.16 去框化设置页图源开关与权重数据契约 ----
try:
    _sws = getattr(app, "_src_switches", {})
    chk("V4 6 大图源开关齐全", set(_sws) == {"p", "b", "k", "l", "x", "n"}, str(sorted(_sws)))
    chk("V4 图源开关状态与 wp_sources.source_on 一致",
        all(bool(_sws[p].get()) == bool(ws.source_on(p)) for p in _sws))
    _wvs = getattr(app, "_src_weight_vars", {})
    _def_w = {"p": 24, "b": 14, "k": 36, "x": 18, "n": 18}
    chk("V4 自动池 5 源权重与 wp_sources.source_weight 一致",
        all(int(_wvs[p].get()) == int(ws.source_weight(p, _def_w[p])) for p in _wvs))
except Exception as e:
    chk("V4 设置页图源契约链路", False, repr(e)[:200])
    traceback.print_exc()

# ---- P0 防复发：托盘态事件驱动零空转 UI 泵 ----
try:
    class _FakeTray:
        pass
    _orig_event_ready = app._event_pump_ready
    app._event_pump_ready = True
    app._tray_icon = _FakeTray()
    app.on_close()
    _tray_ms = app._pump_interval
    chk("TR1 生产托盘态 UI 泵停表零空转", _tray_ms == 400 and app._pump_job is None,
        f"interval={_tray_ms} job={app._pump_job}")
    _hit = []
    app._ui(lambda: _hit.append(1))
    _t0 = time.time()
    while time.time() - _t0 < 6.0 and not _hit:
        root.update()
        time.sleep(0.01)
    chk("TR2 托盘态 _ui 任务经事件唤醒立即可执行", _hit == [1], str(_hit))
    app._event_pump_ready = _orig_event_ready
    app._tray_icon = None
    app._pump_resume()
    chk("TR3 恢复窗口后心跳回到 60ms", app._pump_interval == 60,
        str(app._pump_interval))
except Exception as e:
    chk("TR 托盘态 UI 泵链路", False, repr(e)[:200])
    traceback.print_exc()

# ---- 2.13 GC-1：时段规则弹窗必须真的建出「保存」按钮（混用 grid/pack 曾让它永远不出现）----
try:
    _before = set(root.winfo_children())
    app.sched_rule_add()
    root.update()
    _new = [w for w in root.winfo_children() if w not in _before and isinstance(w, tk.Toplevel)]
    def _texts(w):
        out = []
        try:
            out.append(str(w.cget("text")))
        except Exception:
            pass
        for c in w.winfo_children():
            out += _texts(c)
        return out
    _tx = sum((_texts(w) for w in _new), [])
    chk("R213 时段规则弹窗含「保存」按钮（GC-1）", "保存" in _tx, str(_tx)[:120])
    for w in _new:
        w.destroy()
except Exception as e:
    chk("R213 时段规则弹窗可建成（GC-1）", False, repr(e)[:200])
    traceback.print_exc()

# ---- 2.16 双生高定主题切换冒烟（parchment <-> vinyl 黑胶主舞台）----
try:
    import wp_theme as _T_smk
    import wp_pages_view as _PV_smk
    _PV_smk.set_ui_scheme(app, "vinyl", toggle_tone=True)
    _drain_ui()
    root.update_idletasks(); root.update()
    chk("D216-1 切到 vinyl 后 palette.scheme == 'vinyl'",
        _T_smk.current_palette().scheme == "vinyl",
        _T_smk.current_palette().scheme)
    _vstage = getattr(app, "_vinyl_stage", None)
    chk("D216-2 黑胶主舞台 _vinyl_stage 已挂载显示",
        _vstage is not None and _vstage.winfo_manager() == "pack",
        f"stage={type(_vstage).__name__} mgr={_vstage.winfo_manager() if _vstage else ''}")
    _vctrl = getattr(app, "_vinyl_ctrl", None)
    chk("D216-3 黑胶控制器 _vinyl_ctrl 存在", _vctrl is not None)
    if _vctrl is not None:
        _sample_items = [
            {"sid": "v_s1", "label": "静夜黑胶 A", "author": "Echo", "full": ""},
            {"sid": "v_s2", "label": "静夜黑胶 B", "author": "Echo", "full": ""},
        ]
        _vctrl.set_items(_sample_items)
        _vctrl.step(1)
        _vctrl.step(-1)
        root.update_idletasks(); root.update()
        chk("D216-4 黑胶舞台接收样本并翻片零报错", True)
    _PV_smk.set_ui_scheme(app, "parchment", toggle_tone=True)
    _drain_ui()
    root.update_idletasks(); root.update()
    chk("D216-5 切回 parchment 后羊皮纸照片墙恢复",
        _T_smk.current_palette().scheme == "parchment"
        and getattr(app, "grid_frame", None) is not None,
        _T_smk.current_palette().scheme)

    # D216-6 「← 返回灵感墙」点击真切换
    app.switch_tab("about")
    _drain_ui()
    root.update_idletasks(); root.update()
    _back_btn = getattr(app, "_back_wall_btn", None)
    chk("D216-6a 进入 about 后 _back_wall_btn 显示",
        app._tab == "about" and _back_btn is not None and _back_btn.winfo_manager() == "pack",
        f"tab={app._tab} mgr={_back_btn.winfo_manager() if _back_btn else ''}")
    if _back_btn is not None:
        root.deiconify()
        root.update_idletasks(); root.update()
        _back_btn.event_generate("<Button-1>", x=5, y=5)
        root.update_idletasks(); root.update()
        root.withdraw()
    chk("D216-6b 点击「← 返回灵感墙」真切回 mix",
        app._tab == "mix", f"tab={app._tab}")

    # D216-7 最大化动态字号放大（先排空 D216-6b deiconify 留下的 50ms _scale_job 防抖）
    import wp_util as _U_smk
    _pump(90)
    _U_smk.set_window_scale(1.0, root, force=True)
    _font_ref = _U_smk.dyn_font(14)
    _f0 = abs(int(_font_ref.cget("size")))
    _expected_scale = _U_smk.compute_win_scale(2560, 1440, maxed=True)
    _U_smk.set_window_scale(_expected_scale, root, force=True)
    # set_window_scale updates named fonts synchronously. Do not pump physical
    # Configure events for the real (non-maximized) test window before observing it.
    _sc_max = _U_smk.current_win_scale()
    _f1 = abs(int(_font_ref.cget("size")))
    _U_smk.set_window_scale(1.0, root, force=True)
    root.update_idletasks(); root.update()
    chk("D216-7 最大化 2560x1440 动态缩放与字号放大生效",
        _sc_max == _expected_scale and _sc_max >= 1.25 and _f1 > _f0,
        f"scale={_sc_max:.2f} f0={_f0} f1={_f1}")
except Exception as e:
    chk("D216 双生高定主题切换冒烟", False, repr(e)[:200])
    traceback.print_exc()

# ---- 2.17 四大特性回归门禁（FloatingToast / 4K 预烘焙 / 黑胶微环境光 / 全仓 <950 行守卫）----
try:
    import ast as _ast217
    import glob as _glob217
    from PIL import Image as _Img217
    import wp_theme as _T217
    import wp_widgets as _W217
    import wp_render as _R217
    import wp_hero_view as _H217

    # D217-1：FloatingToast 浮现 / 过滤「就绪」/ 托盘不可见跳过 / 语义分类 / 收起
    _toast = getattr(app, "_toast", None)
    chk("D217-1a FloatingToast 已挂载且默认零占位",
        isinstance(_toast, _W217.FloatingToast) and _toast.winfo_manager() == "",
        f"type={type(_toast).__name__} mgr={_toast.winfo_manager() if _toast else ''}")
    if isinstance(_toast, _W217.FloatingToast):
        _pal_cur = _T217.current_palette()
        chk("D217-1b FloatingToast 过滤空文本与「就绪」",
            _toast.show("", force=True) is False
            and _toast.show("   ", force=True) is False
            and _toast.show("就绪", force=True) is False
            and _toast.winfo_manager() == "")
        root.withdraw()
        root.update_idletasks()
        chk("D217-1c 窗口不可见（托盘态）非 force 静默跳过",
            _toast.show("后台静默测试", force=False) is False
            and _toast.winfo_manager() == "")
        _ok_show = _toast.show("已设为桌面壁纸", duration_ms=1500, force=True)
        root.update_idletasks()
        _trect = _toast.popup_rect()
        _ry0 = root.winfo_rooty()
        _rh0 = max(root.winfo_height(), 400)
        chk("D217-1d FloatingToast 独立无框 Toplevel 顶置浮现（不压底部胶片带且不污染 root 子窗）",
            _ok_show is True and _toast._visible is True
            and _toast._last_text == "已设为桌面壁纸"
            and isinstance(_toast._win, tk.Toplevel)
            and _toast._win not in root.winfo_children()
            and _trect is not None and _trect[2] > 60 and _trect[3] > 20
            and (_trect[1] - _ry0) < (_rh0 * 0.45),
            f"ok={_ok_show} rect={_trect} ry={_ry0} rh={_rh0}")
        _c_warn = _W217.FloatingToast._classify("⚠ 网络请求失败", _pal_cur)
        _c_ok = _W217.FloatingToast._classify("✓ 已珍藏至图库", _pal_cur)
        _c_ing = _W217.FloatingToast._classify("正在切换壁纸…", _pal_cur)
        chk("D217-1e FloatingToast 三档语义圆点与停留时长准确",
            _c_warn == (_pal_cur.warn, 3600)
            and _c_ok == (_pal_cur.ok, 2300)
            and _c_ing == (_pal_cur.brass, 2600),
            f"warn={_c_warn} ok={_c_ok} ing={_c_ing}")
        _toast.hide()
        root.update_idletasks()
        chk("D217-1f FloatingToast 收起后隐藏并销毁子窗、清空定时器",
            _toast._visible is False and _toast._hide_job is None
            and _toast._win is None and _toast.popup_rect() is None)

        # D217-1g 启动告警在窗口未映射态暂存，首次 <Map> 后自动补弹
        root.withdraw()
        root.update_idletasks()
        _warn_msg = "⚠ 原壁纸目录不可用，已切换默认目录"
        _r_unmap = _toast.show(_warn_msg, duration_ms=1200, force=False)
        chk("D217-1g1 未映射态启动告警暂存 _pending_text 不丢失",
            _r_unmap is False and _toast._pending_text == _warn_msg,
            f"ret={_r_unmap} pending={_toast._pending_text!r}")
        root.deiconify()
        root.update_idletasks(); root.update()
        _toast._on_owner_map()
        _t_map = time.time()
        while time.time() - _t_map < 1.5 and _toast._pending_text is not None:
            root.update()
            time.sleep(0.015)
        chk("D217-1g2 窗口首次映射后延迟自动补弹并消费 _pending_text",
            _toast._visible is True and _toast._pending_text is None
            and "不可用" in _toast._last_text,
            f"vis={_toast._visible} pending={_toast._pending_text!r} last={_toast._last_text!r}")
        _toast.hide()
        root.withdraw()
        root.update_idletasks()

    # D217-2：CardView 后台悬停帧预烘焙（子线程 0 调 after）+ 错配帧防护 + prebaked_enter 首屏不闪彩图 + LRU 清理
    chk("D217-2a 帧数常量为 7 悬停 / 5 入场",
        _R217._CARD_HOVER_N == 7 and _R217._CARD_ENTER_N == 5,
        f"hover={_R217._CARD_HOVER_N} enter={_R217._CARD_ENTER_N}")
    _skin217 = _R217.CardSkin(120, 72)
    _pil217 = _Img217.new("RGB", (120, 72), (64, 128, 192))
    _pre_enter = [
        _R217.build_card_enter_frame(_skin217, _pil217, k, _R217._CARD_ENTER_N)
        for k in range(_R217._CARD_ENTER_N)
    ]
    _card217 = _R217.CardView(root, _skin217, anim=app.anim)
    # 错配尺寸 prebaked_enter 必须安全丢弃，绝不硬贴切毁卡片
    _bad_pre = [_Img217.new("RGB", (200, 140), (10, 200, 10)) for _ in range(5)]
    _card217.set_images(_pil217, label="错配测试", author="Echo", prebaked_enter=_bad_pre)
    chk("D217-2a2 错配尺寸 prebaked_enter 被安全丢弃不切毁卡片",
        _card217._enter_frames is None)

    _enter_build_hits = []
    _orig_enter_fn = _R217.build_card_enter_frame
    def _spy_enter(*a, **kw):
        _enter_build_hits.append(1)
        return _orig_enter_fn(*a, **kw)
    _R217.build_card_enter_frame = _spy_enter
    try:
        _pasted_first = []
        _orig_paste = _card217._photo.paste
        def _spy_paste(im, *a, **kw):
            _pasted_first.append(im.getpixel((im.width // 2, im.height // 2)))
            return _orig_paste(im, *a, **kw)
        _card217._photo.paste = _spy_paste
        try:
            _card217.set_images(_pil217, label="极光夜色", author="Echo",
                                prebaked_enter=_pre_enter, defer_enter=True)
        finally:
            _card217._photo.paste = _orig_paste
        _bg_rgb217 = _T217.current_palette().win_bg_rgb
        chk("D217-2b0 首屏 set_images(defer_enter=True) 先贴空白底帧不闪彩图",
            _card217._idx is None
            and isinstance(_card217._enter_frames, list)
            and len(_card217._enter_frames) == len(_pre_enter)
            and bool(_pasted_first) and _pasted_first[0] == _bg_rgb217,
            f"idx={_card217._idx} pasted={_pasted_first[:1]} bg={_bg_rgb217}")
        _card217.play_enter(delay=0.0)
        _t_ent = time.time()
        while time.time() - _t_ent < 2.0 and app.anim.is_animating(_card217._enter_key):
            root.update()
            time.sleep(0.01)
        root.update()
        chk("D217-2b prebaked_enter 入场主线程 0 次 PIL 合成且完成后释放帧表",
            len(_enter_build_hits) == 0 and _card217._enter_frames is None,
            f"hits={len(_enter_build_hits)} enter_frames={_card217._enter_frames is not None}")
    finally:
        _R217.build_card_enter_frame = _orig_enter_fn

    # P0-1 线程红线探针：后台 _HoverBakePool 子线程严禁调用 card.after()
    _off_thread_after = []
    _orig_card_after = _card217.after
    def _spy_card_after(*a, **kw):
        if threading.current_thread() is not threading.main_thread():
            _off_thread_after.append(threading.current_thread().name)
        return _orig_card_after(*a, **kw)
    _card217.after = _spy_card_after
    try:
        _card217._on_enter()
        _t_hov = time.time()
        while time.time() - _t_hov < 3.0 and _card217._hover_frames is None:
            root.update()
            time.sleep(0.015)
        root.update()
    finally:
        _card217.after = _orig_card_after
    chk("D217-2c CardView 后台异步预烘焙 7 帧登记 LRU 且子线程 0 次调 after",
        _card217._hover_frames is not None
        and len(_card217._hover_frames) == _R217._CARD_HOVER_N
        and id(_card217) in _R217._HOVER_CACHE_CARDS
        and not _off_thread_after,
        f"frames={len(_card217._hover_frames) if _card217._hover_frames else None} off={_off_thread_after}")
    _hover_build_hits = []
    _orig_frame_fn = _R217.build_card_frame
    def _spy_frame(*a, **kw):
        _hover_build_hits.append(1)
        return _orig_frame_fn(*a, **kw)
    _R217.build_card_frame = _spy_frame
    try:
        _card217._blit(3, force=True)
        chk("D217-2d 悬停帧就绪后 _blit 主线程 0 次 PIL 合成",
            len(_hover_build_hits) == 0, f"hits={len(_hover_build_hits)}")
    finally:
        _R217.build_card_frame = _orig_frame_fn
    _cid217 = id(_card217)
    _card217.destroy()
    chk("D217-2e CardView 销毁即时清理帧缓存与全局 LRU",
        _card217._hover_frames is None and _cid217 not in _R217._HOVER_CACHE_CARDS)

    # D217-3：VinylShowcaseController.extract_ambient_tint 冷暖色提取与 AAA 对比度 > 7.0
    _extract = _H217.VinylShowcaseController.extract_ambient_tint
    _warm_hex = _extract(_Img217.new("RGB", (32, 32), (235, 130, 36)))
    _cool_hex = _extract(_Img217.new("RGB", (32, 32), (24, 110, 220)))
    _wr, _wg, _wb = _H217._hex2rgb(_warm_hex)
    _cr, _cg, _cb = _H217._hex2rgb(_cool_hex)
    chk("D217-3a extract_ambient_tint 准确区分冷暖色调",
        _warm_hex != _cool_hex and _warm_hex.lower() != "#141414"
        and _cool_hex.lower() != "#141414" and _wr > _wb and _cb > _cr,
        f"warm={_warm_hex} cool={_cool_hex}")
    _samples217 = [
        ("warm", (235, 130, 36)), ("cool", (24, 110, 220)),
        ("emerald", (32, 180, 96)), ("magenta", (255, 40, 200)),
        ("dark_blue", (6, 12, 24)), ("pure_black", (0, 0, 0)),
        ("pure_white", (255, 255, 255)),
    ]
    _low_cr = []
    for _sname, _rgb in _samples217:
        _hx = _extract(_Img217.new("RGB", (24, 24), _rgb))
        _cr_ink = _T217.contrast_ratio("#F2F0EB", _hx)
        _cr_mut = _T217.contrast_ratio("#A8A59E", _hx)
        if _cr_ink <= 7.0 or _cr_mut <= 7.0:
            _low_cr.append((_sname, _hx, round(_cr_ink, 2), round(_cr_mut, 2)))
    chk("D217-3b 全部冷暖及极值展画主/次文字 AAA 对比度恒 > 7.0",
        not _low_cr and _extract(None) == "#141414",
        f"low={_low_cr}")

    # D217-4：全仓 src/*.py 单文件行数严格 < 950 行与静态架构纯净度守卫
    _src_files217 = sorted(_glob217.glob(os.path.join(_SRC, "*.py")))
    _over_files = []
    _bad_ast = []
    _ban_fonts = ("Georgia", "Consolas", "Segoe UI")
    for _fp in _src_files217:
        _bn = os.path.basename(_fp)
        with open(_fp, "r", encoding="utf-8") as _f:
            _code = _f.read()
        _nlines = len(_code.splitlines())
        if _nlines >= 950:
            _over_files.append((_bn, _nlines))
        _tree = _ast217.parse(_code, filename=_fp)
        for _nd in _ast217.walk(_tree):
            if isinstance(_nd, _ast217.ImportFrom):
                if any(a.name == "*" for a in _nd.names):
                    _bad_ast.append(f"{_bn}:{_nd.lineno} import*")
            elif isinstance(_nd, _ast217.ExceptHandler) and _nd.type is None:
                _bad_ast.append(f"{_bn}:{_nd.lineno} bare-except")
            elif isinstance(_nd, _ast217.Attribute):
                if _nd.attr == "add_consumer" and _bn != "wp_anim.py":
                    _bad_ast.append(f"{_bn}:{_nd.lineno} add_consumer")
                if (_nd.attr == "platform" and isinstance(_nd.value, _ast217.Name)
                        and _nd.value.id == "sys" and _bn != "wp_const.py"):
                    _bad_ast.append(f"{_bn}:{_nd.lineno} sys.platform")
            elif isinstance(_nd, _ast217.Constant) and isinstance(_nd.value, str):
                for _fb in _ban_fonts:
                    if _fb in _nd.value:
                        _bad_ast.append(f"{_bn}:{_nd.lineno} font:{_fb}")
    chk("D217-4a 全仓 src/*.py 每个文件行数严格 < 950 行",
        bool(_src_files217) and not _over_files,
        f"files={len(_src_files217)} over={_over_files}")
    chk("D217-4b 全仓静态架构守卫（0 import*/裸 except/外部 add_consumer/越界 sys.platform/禁用字体）",
        not _bad_ast,
        f"ver={_wp_const.APP_VERSION} bad={_bad_ast[:5]}")

    # D217-5：P0 修复 App.rotate_now(from_favs=True, manual=True) 准确透传 _rotate_job
    _rot_calls = []
    _orig_rot_job = app._rotate_job
    app._rotate_job = lambda *a, **kw: _rot_calls.append((a, kw))
    try:
        app.rotate_now(from_favs=True, manual=True)
        chk("D217-5 App.rotate_now(from_favs=True, manual=True) 完整透传不降级",
            len(_rot_calls) == 1
            and _rot_calls[0][1].get("from_favs") is True
            and _rot_calls[0][1].get("manual") is True,
            str(_rot_calls))
    finally:
        app._rotate_job = _orig_rot_job

    # D217-6：P0 修复 open_hidden_dialog 底部「关闭」按钮高 DPI 下 100% 视口内可见
    import wp_dialogs as _DLG217
    root.deiconify()
    root.update_idletasks(); root.update()
    _hdlg = _DLG217.open_hidden_dialog(
        root, [{"sid": f"p_hid_{i}", "label": f"隐藏测试图 {i}"} for i in range(15)],
        lambda _s: True,
    )
    root.update_idletasks(); root.update()
    _close_btns = _find_buttons(_hdlg, "关闭")
    _cb_ok = False
    _cb_detail = f"btns={len(_close_btns)}"
    if _close_btns:
        _cb = _close_btns[0]
        _cb_h = int(_cb.winfo_height() or 0)
        _cb_bottom = int(_cb.winfo_rooty() or 0) + _cb_h
        _win_bottom = int(_hdlg.winfo_rooty() or 0) + int(_hdlg.winfo_height() or 0)
        _cb_ok = (bool(_cb.winfo_ismapped()) and _cb.winfo_manager() == "pack"
                  and _cb_h >= 20 and _cb_bottom <= _win_bottom + 2)
        _cb_detail = (f"mapped={_cb.winfo_ismapped()} mgr={_cb.winfo_manager()} "
                      f"h={_cb_h} btn_b={_cb_bottom} win_b={_win_bottom}")
    chk("D217-6 open_hidden_dialog 底部「关闭」按钮完整可见不被裁扁", _cb_ok, _cb_detail)
    try:
        _hdlg.grab_release()
    except Exception:
        pass
    _hdlg.destroy()
    root.withdraw()
    root.update_idletasks()

    # D217-7：搜索栏稳居照片墙上方 + 黑胶键盘 <Left>/<Right> 翻片 + 右键 0 孤儿 Menu
    import wp_pages_view as _PV217
    app.switch_tab("about"); _drain_ui(); root.update_idletasks()
    app.switch_tab("mix"); _drain_ui(); root.update_idletasks()
    _sbox = getattr(app, "_parchment_search_box", None)
    _gslaves = app.gallery.pack_slaves() if hasattr(app, "gallery") else []
    chk("D217-7a 羊皮纸搜索栏切页返回 mix 稳居照片墙正上方且带放大镜",
        _sbox is not None and _sbox.winfo_manager() == "pack"
        and bool(_gslaves) and _gslaves[0] is _sbox
        and getattr(app, "_search_icon_lbl", None) is not None,
        f"mgr={_sbox.winfo_manager() if _sbox else ''} first={_gslaves[0] is _sbox if _gslaves else False}")

    _PV217.set_ui_scheme(app, "vinyl", toggle_tone=True)
    _drain_ui(); root.update_idletasks(); root.update()
    _vc217 = getattr(app, "_vinyl_ctrl", None)
    _left_bound = bool(root.bind_all("<Left>")) and bool(root.bind_all("<Right>"))
    _kb_step_ok = False
    if _vc217 is not None:
        _vc217.set_items([
            {"sid": "vk1", "label": "黑胶一", "author": "E", "full": ""},
            {"sid": "vk2", "label": "黑胶二", "author": "E", "full": ""},
            {"sid": "vk3", "label": "黑胶三", "author": "E", "full": ""},
        ])
        app._tab = "mix"
        app.root.focus_get = lambda: None
        try:
            _r_rt = app._on_kb(_KE("Right"))
            _idx1 = getattr(_vc217, "_idx", -1)
            _r_lt = app._on_kb(_KE("Left"))
            _idx0 = getattr(_vc217, "_idx", -1)
            _kb_step_ok = (_r_rt == "break" and _idx1 == 1 and _r_lt == "break" and _idx0 == 0)
        finally:
            if "focus_get" in app.root.__dict__:
                del app.root.focus_get
    chk("D217-7b 暗黑黑胶模式 <Left>/<Right> 键盘绑定并真实翻片",
        _left_bound and _kb_step_ok, f"bound={_left_bound} step={_kb_step_ok}")
    _PV217.set_ui_scheme(app, "parchment", toggle_tone=True)
    _drain_ui(); root.update_idletasks(); root.update()

    _orig_mpop = tk.Menu.tk_popup
    tk.Menu.tk_popup = lambda self, x, y, **kw: None
    try:
        _menus_before = sum(1 for w in app.root.winfo_children() if isinstance(w, tk.Menu))
        class _MEv217:
            x_root, y_root = 100, 100
        for _mi in range(5):
            app.card_menu(_MEv217(), {"sid": f"p_m{_mi}", "label": "t", "full": "https://x.example/m.jpg"})
        _menus_after = sum(1 for w in app.root.winfo_children() if isinstance(w, tk.Menu))
        chk("D217-7c 卡片右键连续 5 次复用单 Menu 不产生孤儿控件",
            (_menus_after - _menus_before) <= 1,
            f"before={_menus_before} after={_menus_after}")
    finally:
        tk.Menu.tk_popup = _orig_mpop

    # ---- D217-8：全仓终审 7 大 P0 终极回归门禁 ----
    import inspect as _insp217
    import subprocess as _sub217
    import urllib.error as _uerr217
    import wp_util as _U217p0
    import wp_source_skypixel as _SK217
    import wp_source_unsplash as _US217
    import wp_library as _LIB217

    # P0-1：点击最小化/还原走异步 ShowWindowAsync（杜绝 Python 3.14 GIL Fatal Crash）
    _min_src = _insp217.getsource(_U217p0._win_minimize)
    _rst_src = _insp217.getsource(_U217p0._win_restore)
    _p01_async = ("ShowWindowAsync" in _min_src and "ShowWindowAsync" in _rst_src
                  and "ShowWindow(" not in _min_src and "ShowWindow(" not in _rst_src)
    _p01_ok = False
    if _p01_async and getattr(app, "hwnd", None):
        root.deiconify(); root.update_idletasks(); root.update()
        _m_ok = _U217p0._win_minimize(app.hwnd)
        root.update()
        _r_ok = _U217p0._win_restore(app.hwnd)
        root.update()
        root.withdraw(); root.update_idletasks()
        _p01_ok = bool(_m_ok and _r_ok)
    chk("D217-8a [P0-1] 最小化/还原改用 ShowWindowAsync 且真窗调用零 GIL 崩溃",
        _p01_async and _p01_ok, f"async={_p01_async} call_ok={_p01_ok}")

    # P0-2：Windows 单实例 instance.lock 字节 0 哨兵 + 双进程字节 1 唤醒
    _p02_dir = tempfile.mkdtemp(prefix="wp_p02_lock_")
    try:
        _p02_code = (
            "import os, sys, time, threading, subprocess; "
            "sys.path.insert(0, sys.argv[1]); "
            "import wp_desktop as D; "
            "lock = D.single_instance(); "
            "ev = threading.Event(); stop = threading.Event(); "
            "t = threading.Thread(target=D._wake_watch, kwargs={'on_wake': ev.set, "
            "'poll_interval': 0.1, 'stop_event': stop, 'wake_sock': lock.sock}, daemon=True); "
            "t.start(); time.sleep(0.05); "
            "f = open(D._LOCK_FILE, 'rb'); f.seek(1); tail = f.read(64); f.close(); "
            "p2 = subprocess.run([sys.executable, '-c', "
            "\"import sys; sys.path.insert(0, sys.argv[1]); import wp_desktop as D; D.single_instance()\", "
            "sys.argv[1]], env=os.environ.copy(), timeout=10); "
            "woken = ev.wait(3.0); stop.set(); lock.close(); "
            "assert b':' in tail, f'bad lock tail {tail!r}'; "
            "assert p2.returncode == 0 and woken, f'rc={p2.returncode} woken={woken}'; "
            "print('P02_OK')"
        )
        _p02_env = os.environ.copy()
        _p02_env["WP_DATA_DIR"] = _p02_dir
        _p02_res = _sub217.run(
            [sys.executable, "-c", _p02_code, _SRC],
            env=_p02_env, capture_output=True, text=True, timeout=15,
        )
        chk("D217-8b [P0-2] 单实例字节 0 哨兵锁 + 双进程字节 1 真实唤醒",
            _p02_res.returncode == 0 and "P02_OK" in _p02_res.stdout,
            (_p02_res.stdout + _p02_res.stderr).strip()[:160])
    finally:
        shutil.rmtree(_p02_dir, ignore_errors=True)

    # P0-3：auto_rotate=True 慢定时态下主线程 _ui() 立即重排（< 300ms 不卡 15s）
    _orig_ar = app.st.get("auto_rotate")
    _orig_pi = getattr(app, "_pump_interval", 60)
    try:
        app.st["auto_rotate"] = True
        if getattr(app, "_pump_job", None) is not None:
            try:
                root.after_cancel(app._pump_job)
            except Exception:
                pass
            app._pump_job = None
        app._pump_fast = False
        app._pump_interval = 15000
        app._pump_job = root.after(15000, app._pump_ui)
        _p03_done = []
        _t_p03 = time.monotonic()
        app._ui(lambda: _p03_done.append(time.monotonic() - _t_p03))
        while not _p03_done and (time.monotonic() - _t_p03) < 1.0:
            root.update()
            time.sleep(0.01)
        chk("D217-8c [P0-3] auto_rotate 慢定时下主线程 _ui() 立即执行（不卡 15s）",
            bool(_p03_done) and _p03_done[0] < 0.3,
            f"dt={round(_p03_done[0]*1000, 1) if _p03_done else 'timeout'}ms")
    finally:
        app.st["auto_rotate"] = _orig_ar
        app._pump_interval = _orig_pi
        app._pump_resume()

    # P0-4：极速连划 20 张 CardView 0 永久高亮残影、反向重进 0 熄灭、离开 0 突闪
    _skin_p04 = _R217.CardSkin(100, 60)
    _pil_p04 = _Img217.new("RGB", (100, 60), (48, 96, 160))
    _cards_p04 = []
    try:
        for _ci in range(20):
            _c = _R217.CardView(root, _skin_p04, anim=app.anim)
            _c.set_images(_pil_p04, label=f"划卡{_ci}", author="Echo")
            _cards_p04.append(_c)
        for _c in _cards_p04:
            _c._on_enter()
            _c._on_leave()
        _pump(350)
        _stuck = [i for i, c in enumerate(_cards_p04)
                  if c._p > 0.01 or (c._idx not in (None, 0))]
        # 反向重进：离开中立刻再进入，最终应稳达高亮态
        _c0 = _cards_p04[0]
        _c0._on_enter()
        _t_re = time.time()
        while time.time() - _t_re < 2.5 and (_c0._hover_frames is None or _c0._p < 0.98):
            root.update(); time.sleep(0.015)
        _re_ok = (_c0._hovering is True and _c0._p >= 0.98 and _c0._hover_frames is not None)
        chk("D217-8d [P0-4] 极速划过 20 卡 0 永久高亮残影且反向重进正常高亮",
            not _stuck and _re_ok, f"stuck={_stuck[:5]} re_ok={_re_ok}")
    finally:
        for _c in _cards_p04:
            _c.destroy()

    # P0-5：冷热迁移先写冷档，冷档写盘失败绝不覆写/抹除热档旧数据
    _p05_dir = tempfile.mkdtemp(prefix="wp_p05_settings_")
    try:
        _p05_code = "\n".join([
            "import json, os, sys",
            "sys.path.insert(0, sys.argv[1])",
            "import wp_settings as S",
            "orig_hot = {'interval_min': 45, 'favorites': ['p_keep1', 'p_keep2'], 'wall_dir': sys.argv[2]}",
            "with open(S.SETTINGS_FILE, 'w', encoding='utf-8') as f: json.dump(orig_hot, f)",
            "before_raw = open(S.SETTINGS_FILE, 'r', encoding='utf-8').read()",
            "st = S.load_settings()",
            "st['interval_min'] = 120",
            "st['favorites'] = ['p_keep1', 'p_keep2', 'p_new3']",
            "real_aw = S.atomic_write",
            "cold_p = os.path.abspath(S._resolve_cold_paths()[0])",
            "def _fail_cold(path, *a, **kw):",
            "    if os.path.abspath(path) == cold_p: raise OSError('mock cold write fail')",
            "    return real_aw(path, *a, **kw)",
            "S.atomic_write = _fail_cold",
            "ok = S.save_settings(st)",
            "after_raw = open(S.SETTINGS_FILE, 'r', encoding='utf-8').read()",
            "assert ok is False and after_raw == before_raw, f'ok={ok} changed={after_raw != before_raw}'",
            "print('P05_OK')",
        ])
        _p05_env = os.environ.copy()
        _p05_env["WP_DATA_DIR"] = _p05_dir
        _p05_res = _sub217.run(
            [sys.executable, "-c", _p05_code, _SRC, _SMOKE_WALL],
            env=_p05_env, capture_output=True, text=True, timeout=15,
        )
        chk("D217-8e [P0-5] 冷热迁移写冷档失败时不覆写/抹除热档旧数据",
            _p05_res.returncode == 0 and "P05_OK" in _p05_res.stdout,
            (_p05_res.stdout + _p05_res.stderr).strip()[:160])
    finally:
        shutil.rmtree(_p05_dir, ignore_errors=True)

    # P0-6：远程 HTTP 读限幅防 OOM + SkyPixel/Unsplash 拦截非 http(s) URL
    class _FakeLimitResp:
        def __init__(self, cl=None, chunks=()):
            self.headers = {"Content-Length": str(cl)} if cl is not None else {}
            self._it = iter(chunks)
        def read1(self, n):
            return next(self._it, b"")
        def read(self, n):
            return next(self._it, b"")
    _lim_cl_err = _lim_stream_err = False
    try:
        _wp_net._read_bounded(_FakeLimitResp(cl=2048), time.monotonic() + 5.0, max_bytes=1024)
    except _uerr217.URLError:
        _lim_cl_err = True
    try:
        _wp_net._read_bounded(
            _FakeLimitResp(chunks=[b"a" * 600, b"b" * 600]),
            time.monotonic() + 5.0, max_bytes=1024,
        )
    except _uerr217.URLError:
        _lim_stream_err = True
    _orig_sk_http = ws.http_get
    try:
        _sk_payload = json.dumps({"data": {"items": [
            {"slug": "evil1", "width": 3840, "height": 2160, "title": "bad",
             "image": {"large": "file:///C:/Windows/win.ini", "medium": "file:///C:/Windows/win.ini"}},
            {"slug": "evil2", "width": 3840, "height": 2160, "title": "js",
             "image": {"large": "javascript:alert(1)"}},
            {"slug": "good1", "width": 3840, "height": 2160, "title": "ok",
             "image": {"large": "https://cdn.skypixel.com/ok.jpg", "medium": "https://cdn.skypixel.com/ok_m.jpg"}},
        ]}}).encode("utf-8")
        ws.http_get = lambda *a, **k: _sk_payload
        _sk_got = _SK217.skypixel_search("mountain", n=5)
    finally:
        ws.http_get = _orig_sk_http
    _us_bad1 = _US217._us_to_item({"id": "bad1", "width": 3840, "height": 2160,
                                   "urls": {"raw": "file:///C:/Windows/win.ini", "small": "file:///C:/Windows/win.ini"}})
    _us_bad2 = _US217._us_to_item({"id": "bad2", "width": 3840, "height": 2160,
                                   "urls": {"raw": "https:///nohost.jpg", "small": "https:///nohost.jpg"}})
    _us_good = _US217._us_to_item({"id": "good1", "width": 3840, "height": 2160,
                                   "urls": {"raw": "https://images.unsplash.com/photo-1", "small": "https://images.unsplash.com/photo-1?w=400"}})
    chk("D217-8f [P0-6] HTTP 响应限幅防 OOM 且拦截非 http(s) 本地文件 URL",
        _lim_cl_err and _lim_stream_err
        and [x["sid"] for x in _sk_got] == ["kgood1"]
        and _us_bad1 is None and _us_bad2 is None and _us_good is not None,
        f"cl={_lim_cl_err} st={_lim_stream_err} sk={[x['sid'] for x in _sk_got]} us={(bool(_us_bad1), bool(_us_bad2), bool(_us_good))}")

    # P0-7：wp_library.scan_library 遇到 NTFS Junction 自环目录剪枝不死循环
    _p07_dir = tempfile.mkdtemp(prefix="wp_p07_junc_")
    _p07_junc = os.path.join(_p07_dir, "loop_junction")
    try:
        _Img217.new("RGB", (240, 160), (30, 120, 90)).save(os.path.join(_p07_dir, "ok.bmp"), "BMP")
        _mk = _sub217.run(["cmd", "/c", "mklink", "/J", _p07_junc, _p07_dir],
                          capture_output=True, text=True, encoding="oem", errors="replace", timeout=10)
        _t_p07 = time.monotonic()
        _scanned = _LIB217.scan_library(_p07_dir)
        _dt_p07 = time.monotonic() - _t_p07
        chk("D217-8g [P0-7] scan_library 遇 NTFS Junction 自环剪枝不死循环",
            _mk.returncode == 0 and _dt_p07 < 3.0 and len(_scanned) == 1,
            f"mk={_mk.returncode} dt={round(_dt_p07*1000, 1)}ms n={len(_scanned)}")
    finally:
        if os.path.exists(_p07_junc):
            try:
                os.rmdir(_p07_junc)
            except OSError:
                pass
        shutil.rmtree(_p07_dir, ignore_errors=True)
except Exception as e:
    chk("D217 2.17 四大特性回归门禁", False, repr(e)[:200])
    traceback.print_exc()

_drain_ui()
try:
    app._quitting = True
    app._pump_pause()
except Exception:
    pass
_drain_ui()
chk("无未捕获线程/Tk回调/UI任务异常", not _ASYNC_ERRORS,
    "; ".join(_ASYNC_ERRORS)[:200])

root.destroy()

# ---- 清理临时数据目录、壁纸目录与 APPDATA ----
try:
    shutil.rmtree(os.environ.get("WP_DATA_DIR", ""), ignore_errors=True)
except Exception:
    pass
try:
    shutil.rmtree(_SMOKE_WALL, ignore_errors=True)
except Exception:
    pass
try:
    shutil.rmtree(_SMOKE_APPDATA, ignore_errors=True)
except Exception:
    pass

print("\n== RESULT: " + ("ALL PASS" if not fail else f"FAILURES: {fail}"))
sys.exit(1 if fail else 0)
