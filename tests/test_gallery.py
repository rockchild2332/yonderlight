# -*- coding: utf-8 -*-
"""图库 UI 与业务联调：合并去重、异步索引、收藏离线、导入导出、标签隐藏。

独立脚本。必须在 import 任何项目模块之前把 WP_DATA_DIR / APPDATA 指到临时目录。
禁用网络、托盘、自启、旧任务清理和真实桌面。不打包、不碰用户真实数据。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

_TMP = tempfile.mkdtemp(prefix="wp_gallery_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_gallery_appdata_")
_WALL = tempfile.mkdtemp(prefix="wp_gallery_wall_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA
os.environ["TK_SMOOTH_SCROLL"] = "0"

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

FAILS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {info}" if info else ""))
    if not cond:
        FAILS.append(name)


import wp_sources as _S          # noqa: E402
import wp_source_pexels         # noqa: E402
import wp_source_unsplash       # noqa: E402
import wp_library as LIB        # noqa: E402
import wp_gallery as GAL        # noqa: E402
import wp_settings as WSC       # noqa: E402
import wp_const as C            # noqa: E402
import wp_net as NET            # noqa: E402
from PIL import Image           # noqa: E402


def _jpeg_bytes(color=(20, 80, 160)):
    w, h = 960, 640
    im = Image.new("RGB", (w, h), color)
    px = im.load()
    r, g, b = color
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            px[x, y] = ((r + x) % 256, (g + y) % 256, (b + x + y) % 256)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    data = buf.getvalue()
    if len(data) < 10 * 1024:
        raise RuntimeError("synthetic jpeg too small")
    return data


def _write_jpeg(path, color=(20, 80, 160)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(_jpeg_bytes(color))
    return path


def test_merge_filter_tags_hide():
    favs = [
        {"sid": "x123", "_at": 9.0, "_src": "fav", "full": "https://example.invalid/x.jpg"},
        {"sid": "lFAV0000001", "_at": 8.0, "_src": "fav", "full": os.path.join(_WALL, "fav.jpg")},
    ]
    mine = [
        {"sid": "lA", "_stem": "pick_x123_JohnDoeLongAutho_2560x1440",
         "label": "pick_x123_JohnDoeLongAutho_2560", "full": os.path.join(_WALL, "a.jpg"),
         "_at": 5, "_mtime": 5, "_src": "mine",
         "_aliases": [os.path.join(_WALL, "a.jpg"), os.path.join(_WALL, "a-copy.jpg")]},
        {"sid": "lB", "_stem": "pick_x123_JohnDoeLongAutho_2560x1440_mon1_1920x1080",
         "label": "mon", "full": os.path.join(_WALL, "b.jpg"),
         "_at": 5, "_mtime": 5, "_src": "mine"},
        {"sid": "lC", "_stem": "auto_x123_2560x1440",
         "label": "auto", "full": os.path.join(_WALL, "c.jpg"),
         "_at": 4, "_mtime": 4, "_src": "mine"},
        {"sid": "lD", "_stem": "auto_1790000000_2560x1440",
         "label": "auto2", "full": os.path.join(_WALL, "d.jpg"),
         "_at": 3, "_mtime": 3, "_src": "mine"},
        {"sid": "lE", "_stem": "auto_1790000000_2560x1440_mon1_1920x1080",
         "label": "auto2m", "full": os.path.join(_WALL, "e.jpg"),
         "_at": 3, "_mtime": 3, "_src": "mine"},
        {"sid": "lFAV0000001", "_stem": "pick_l0000000000_x_2560x1440",
         "label": "favmine", "full": os.path.join(_WALL, "fav.jpg"),
         "_at": 2, "_mtime": 2, "_src": "mine"},
    ]
    merged = GAL.merge_gallery_items(favs, mine)
    got = [it["sid"] for it in merged]
    check("M1 长文件名/副屏/auto_/已收藏成品去重",
          sorted(got) == sorted(["x123", "lFAV0000001", "lD"]), repr(got))
    check("M2 合并按 _at 倒序",
          all(merged[i].get("_at", 0) >= merged[i + 1].get("_at", 0)
              for i in range(len(merged) - 1)),
          repr([it.get("_at") for it in merged]))

    st = {
        "favorites": ["x123", "p9"],
        "fav_meta": {
            "x123": {"label": "sea", "full": "https://example.invalid/x.jpg", "at": 9},
            "p9": {"label": "old", "full": "https://example.invalid/p9.jpg"},
        },
        "hidden_sids": ["p9"],
        "item_tags": {"x123": ["海", "夜"], "lD": ["山"]},
    }
    shown = GAL.gallery_display_items(st, mine, tag="")
    check("M3 隐藏条目不进展示列表",
          all(it["sid"] != "p9" for it in shown), repr([it["sid"] for it in shown]))
    tagged = GAL.gallery_display_items(st, mine, tag="海")
    check("M4 标签筛选只留匹配项",
          [it["sid"] for it in tagged] == ["x123"], repr([it["sid"] for it in tagged]))
    GAL.set_item_tags(st, "x123", ["海", "岸", "海"])
    check("M5 多标签去重写入",
          GAL.tags_of(st, "x123") == ["海", "岸"], repr(GAL.tags_of(st, "x123")))
    GAL.hide_sid(st, "x123")
    check("M6 隐藏不删收藏",
          "x123" in st["favorites"] and "x123" in st["hidden_sids"])
    GAL.unhide_sid(st, "x123")
    check("M7 恢复后离开隐藏列表", "x123" not in st["hidden_sids"])
    check("M8 空隐藏列表也能枚举", GAL.hidden_entries({"hidden_sids": []}) == [])


def test_snapshot_pin_queue_and_import():
    live = {"sid": "p42", "full": "https://example.invalid/p42.jpg",
            "_card": object(), "_lbl": object(), "label": "n"}
    snap = GAL.item_snapshot(live)
    check("P1 快照不含控件",
          "_card" not in snap and "_lbl" not in snap and snap["sid"] == "p42")

    src = _write_jpeg(os.path.join(_TMP, "pin_src.jpg"), (9, 9, 9))
    done = {}
    ev = threading.Event()

    def on_done(sid, name, err, cancelled):
        done.update(sid=sid, name=name, err=err, cancelled=cancelled)
        ev.set()

    q = GAL.PinQueue(workers=1, maxsize=4)
    q.enqueue({"sid": "p42", "full": src, "_card": object()}, on_done)
    check("P2 后台任务拿到的是无控件快照",
          q.jobs and "_card" not in q.jobs[0])
    ev.wait(5)
    check("P3 本地 pin 成功", bool(done.get("name")) and not done.get("err"), repr(done))

    st = {"favorites": ["p42"], "fav_meta": {"p42": {"label": "n", "full": src}}}
    check("P4 仍收藏才回填 saved_file",
          GAL.apply_pin_result(st, "p42", done.get("name")))
    st2 = {"favorites": [], "fav_meta": {}}
    check("P5 取消收藏后过期任务不回填",
          GAL.apply_pin_result(st2, "p42", done.get("name")) is False
          and "p42" not in (st2.get("fav_meta") or {}))

    payload = {
        "favorites": ["p1", "nAbC_12", "bad sid", "p1"],
        "fav_meta": {"nAbC_12": {"label": "u", "full": "https://example.invalid/n.jpg"}},
        "item_tags": {"nAbC_12": ["新"]},
        "hidden_sids": ["nAbC_12"],
    }
    base = {"favorites": ["p1"], "fav_meta": {"p1": {"label": "old"}},
            "wall_history": [{"path": "keep.jpg", "label": "h", "ts": 1}],
            "theme_mode": "dark"}
    cand, added, dup, invalid = GAL.prepare_import(base, payload)
    check("I1 导入计数新增/重复/无效",
          (added, dup, invalid) == (1, 2, 1), repr((added, dup, invalid)))
    check("I2 候选不改原配置", base["favorites"] == ["p1"] and "nAbC_12" in cand["favorites"])
    GAL.apply_import_fields(base, cand)
    check("I3 提交导入字段时保留历史与其它设置",
          base.get("wall_history") == [{"path": "keep.jpg", "label": "h", "ts": 1}]
          and base.get("theme_mode") == "dark"
          and "nAbC_12" in base["favorites"])
    exported = LIB.export_metadata(base)
    check("I4 导出是 metadata 且不含图片二进制承诺",
          exported.get("kind") == "favorites-metadata"
          and "favorites" in exported)


def _pump(root, app, timeout=3.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            root.update_idletasks()
            root.update()
        except Exception:
            break
        q = getattr(app, "_ui_queue", None)
        if q is None or q.empty():
            try:
                root.update()
            except Exception:
                break
            if q is None or q.empty():
                return True
        time.sleep(0.01)
    return False


def test_tk_gallery_flow():
    wall_a = _write_jpeg(os.path.join(_WALL, "pick_p11_Alpha_960x640.jpg"), (30, 90, 40))
    wall_b = _write_jpeg(os.path.join(_WALL, "auto_1780000001_960x640.jpg"), (80, 20, 20))
    settings = {
        "wall_dir": _WALL,
        "auto_rotate": False,
        "favorites": ["p11", "c9"],
        "fav_meta": {
            "p11": {"label": "fav-p11", "full": wall_a, "at": 50, "w": 960, "h": 640},
            "c9": {"label": "old-wiki", "full": "https://example.invalid/c9.jpg"},
        },
        "hidden_sids": [],
        "item_tags": {},
        "theme_mode": "dark",
        "wall_history": [{"path": wall_a, "label": "keep-hist", "ts": 1}],
    }
    os.makedirs(_TMP, exist_ok=True)
    with open(os.path.join(_TMP, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(settings, f)

    def _block(*_a, **_k):
        raise RuntimeError("gallery test network stubbed")

    NET.http_get = _block
    import wp_wall as WALL
    WALL.set_wallpaper_win = lambda *_a, **_k: True
    WALL.set_wallpaper_smart = lambda *_a, **_k: True
    WALL.set_wallpaper_per_monitor = lambda *_a, **_k: 0
    WALL.set_wallpaper_per_monitor_fits = lambda *_a, **_k: True

    import wallpaper_picker_gui as gui
    gui.WALL_DIR_DEFAULT = _WALL
    C.WALL_DIR_DEFAULT = _WALL
    WSC.WALL_DIR_DEFAULT = _WALL
    gui.http_get = _block
    gui.App._load_first = lambda self, *a, **k: None
    gui.App._bing_archive_job = lambda self, *a, **k: None
    gui.App._setup_tray = lambda self, *a, **k: None
    gui.App._repair_autostart = lambda self, *a, **k: None
    gui.App._cleanup_legacy_task = lambda self, *a, **k: None
    gui.App._wake_watch = lambda self, *a, **k: None
    gui.App.rotator = lambda self, *a, **k: None
    gui.App._load_page = lambda self, req=None, *a, **k: None
    gui.App._load_source = lambda self, key=None, req=None, *a, **k: None

    scan_threads = []
    real_scan = LIB.scan_library

    def _guard_scan(directory):
        scan_threads.append(threading.current_thread().name)
        if threading.current_thread() is threading.main_thread():
            raise AssertionError("Tk main thread scanned library")
        return real_scan(directory)

    LIB.scan_library = _guard_scan
    GAL.scan_library = _guard_scan

    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    app = gui.App(root)
    app._load_page = lambda req=None, *a, **k: None
    app._load_source = lambda key=None, req=None, *a, **k: None
    _pump(root, app, 1.0)

    check("T0 数据目录隔离",
          os.path.abspath(C.DATA_DIR) == os.path.abspath(_TMP), C.DATA_DIR)
    check("T0b 成品目录指向临时壁纸目录",
          os.path.normcase(os.path.abspath(app.wall_dir))
          == os.path.normcase(os.path.abspath(_WALL)), app.wall_dir)

    app.switch_tab("gallery")
    _pump(root, app, 1.0)
    check("T1 切图库立即能看到收藏（不等扫描）",
          any(it.get("sid") == "p11" for it in (app._last_items or [])),
          repr([it.get("sid") for it in (app._last_items or [])]))
    t0 = time.time()
    while time.time() - t0 < 4.0 and app._gallery_index.cached_mine() is None:
        _pump(root, app, 0.2)
    _pump(root, app, 1.0)
    check("T2 后台索引完成后成品进入图库",
          any(it.get("_src") == "mine" for it in (app._last_items or [])),
          repr([(it.get("sid"), it.get("_src")) for it in (app._last_items or [])]))
    check("T3 扫描未发生在主线程",
          scan_threads and all(n != threading.main_thread().name for n in scan_threads),
          repr(scan_threads))
    check("T4 图库工具条在图库页可见",
          app._gallery_toolbar is not None
          and app._gallery_toolbar.frame.winfo_manager() == "pack")

    # 慢扫描：切走后过期结果不得盖掉当前页
    slow_started = threading.Event()

    def _slow_scan(directory):
        slow_started.set()
        time.sleep(0.6)
        return real_scan(directory)

    LIB.scan_library = _slow_scan
    GAL.scan_library = _slow_scan
    app.switch_tab("gallery")
    app.refresh()
    slow_started.wait(2)
    app.switch_tab("mix")
    app._last_items = [{"sid": "mixkeep", "label": "mix", "_src": "mix"}]
    app.items = list(app._last_items)
    time.sleep(0.8)
    _pump(root, app, 1.0)
    check("T5 慢扫描切页后过期图库结果不回填",
          app._tab == "mix"
          and all(it.get("sid") != "l" for it in (app._last_items or []))
          and any(it.get("sid") == "mixkeep" for it in (app._last_items or [])),
          repr((app._tab, [it.get("sid") for it in (app._last_items or [])])))

    LIB.scan_library = _guard_scan
    GAL.scan_library = _guard_scan
    app.switch_tab("gallery")
    t0 = time.time()
    while time.time() - t0 < 4.0 and not any(
            it.get("_src") == "mine" for it in (app._last_items or [])):
        _pump(root, app, 0.2)

    # 标签
    app._save_item_tags("p11", ["海", "夜"])
    _pump(root, app, 0.5)
    app._on_gallery_tag("海")
    _pump(root, app, 0.5)
    check("T6 按标签筛选只留匹配卡片",
          [it.get("sid") for it in (app._last_items or [])] == ["p11"],
          repr([it.get("sid") for it in (app._last_items or [])]))
    app._on_gallery_tag("")
    _pump(root, app, 0.5)

    # 隐藏后立刻从网格消失，收藏仍在
    app._hide_item({"sid": "p11", "label": "fav-p11"})
    _pump(root, app, 0.5)
    check("T7 隐藏后立即离开当前网格",
          all(it.get("sid") != "p11" for it in (app._last_items or [])),
          repr([it.get("sid") for it in (app._last_items or [])]))
    check("T8 隐藏不破坏收藏", "p11" in (app.st.get("favorites") or []))
    check("T9 空态/工具条仍可打开隐藏列表",
          app._gallery_toolbar.hidden_btn.cget("text").startswith("隐藏列表"))

    # 全部可见项都藏起来，空图库仍能恢复
    for it in list(app._gallery_display_items()):
        app._hide_item(it)
    _pump(root, app, 0.8)
    check("T10 全部隐藏后图库可为空",
          not (app._last_items or []),
          repr(app._last_items))
    app._restore_hidden_sid("p11")
    _pump(root, app, 0.5)
    check("T11 空图库也能恢复隐藏项",
          any(it.get("sid") == "p11" for it in (app._last_items or [])),
          repr([it.get("sid") for it in (app._last_items or [])]))
    for sid in list(app.st.get("hidden_sids") or []):
        app._restore_hidden_sid(sid)
    _pump(root, app, 0.5)

    # 取消收藏不在主线程扫描
    before_scans = list(scan_threads)
    app.toggle_fav({"sid": "p11", "label": "fav-p11", "full": wall_a})
    _pump(root, app, 0.5)
    check("T12 取消收藏后主线程仍不扫描",
          all(n != threading.main_thread().name for n in scan_threads),
          repr(scan_threads[len(before_scans):]))
    app.toggle_fav({"sid": "p11", "label": "fav-p11", "full": wall_a,
                    "w": 960, "h": 640})
    _pump(root, app, 1.5)

    # 离线：网络收藏 pin 失败应保留记录并给出重试入口
    app.toggle_fav({"sid": "x77", "label": "net", "full": "https://example.invalid/x77.jpg",
                    "w": 960, "h": 640})
    t0 = time.time()
    while time.time() - t0 < 3.0:
        _pump(root, app, 0.2)
        fav = next((x for x in LIB.favorite_items(app.st) if x["sid"] == "x77"), None)
        if fav and not fav.get("_offline"):
            break
    check("T13 离线失败仍保留收藏",
          "x77" in (app.st.get("favorites") or []))
    app._refresh_gallery_toolbar()
    check("T14 未离线保存显示重试入口",
          app._gallery_toolbar.retry_btn.winfo_manager() == "pack"
          or "未离线" in (app._gallery_toolbar._offline_lbl.cget("text") or ""),
          app._gallery_toolbar._offline_lbl.cget("text"))

    # 导入失败不报已保存
    bad = os.path.join(_TMP, "bad.json")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("{not json")
    gui.filedialog.askopenfilename = lambda **_k: bad
    app.import_favorites()
    check("T15 导入坏文件不报已保存",
          "已保存" not in (app.status_var.get() or "")
          and "失败" in (app.status_var.get() or ""),
          app.status_var.get())

    good = os.path.join(_TMP, "good.json")
    with open(good, "w", encoding="utf-8") as f:
        json.dump({
            "favorites": ["p11", "b88", "??"],
            "fav_meta": {"b88": {"label": "bing", "full": "https://example.invalid/b88.jpg"}},
        }, f)
    hist_before = list(app.st.get("wall_history") or [])
    gui.filedialog.askopenfilename = lambda **_k: good
    app.import_favorites()
    _pump(root, app, 0.5)
    stxt = app._favio_status.cget("text") or ""
    check("T16 导入成功展示新增/重复/无效",
          "新增" in stxt and "重复" in stxt and "无效" in stxt, stxt)
    check("T17 导入不覆盖历史",
          (app.st.get("wall_history") or []) == hist_before,
          repr(app.st.get("wall_history")))

    # 保存失败不得报已保存
    orig_save = app.save
    app.save = lambda: False
    gui.filedialog.askopenfilename = lambda **_k: good
    app.import_favorites()
    check("T18 导入保存失败不报已保存",
          "已保存" not in ((app.status_var.get() or "") + (app._favio_status.cget("text") or "")),
          app.status_var.get())
    app.save = orig_save

    outp = os.path.join(_TMP, "export.json")
    gui.filedialog.asksaveasfilename = lambda **_k: outp
    app.export_favorites()
    exported = json.load(open(outp, encoding="utf-8"))
    note = (app.status_var.get() or "") + (app._favio_status.cget("text") or "")
    check("T19 导出 metadata 并说明不含图片",
          exported.get("kind") == "favorites-metadata" and "不含图片" in note, note)

    # 主题重建仍停在图库且不在主线程扫描
    app.rebuild_ui("pine")
    _pump(root, app, 1.0)
    check("T20 主题重建后仍在图库且工具条还在",
          app._tab == "gallery"
          and app._gallery_toolbar is not None
          and app._gallery_toolbar.frame.winfo_manager() == "pack")
    check("T21 重建过程主线程未扫描",
          all(n != threading.main_thread().name for n in scan_threads),
          repr(scan_threads[-5:]))

    # 右键菜单含标签与隐藏
    popped = []
    orig_popup = tk.Menu.tk_popup

    def _fake_popup(self, x, y, **kw):
        n = (self.index("end") or 0) + 1 if self.index("end") != "none" else 0
        popped.append([self.entrycget(i, "label") for i in range(n)])

    tk.Menu.tk_popup = _fake_popup
    class _Ev:
        x_root, y_root = 80, 80
    app.card_menu(_Ev(), {"sid": "p11", "label": "t", "full": wall_a, "_fav": True})
    tk.Menu.tk_popup = orig_popup
    labels = popped[-1] if popped else []
    check("T22 右键含标签与隐藏",
          "标签 / 分类" in labels and "不喜欢 / 隐藏" in labels, repr(labels))

    try:
        root.destroy()
    except Exception:
        pass
    LIB.scan_library = real_scan


def test_acceptance_rollback_and_pool():
    from unittest.mock import Mock
    import wallpaper_picker_gui as gui

    app = gui.App.__new__(gui.App)
    app._tab = "mix"
    app.status_var = type("SV", (), {"set": lambda self, *_a, **_k: None})()
    app.st = {"favorites": [], "fav_meta": {},
              "wall_history": [{"path": "keep.jpg", "label": "h", "ts": 1}]}
    app.save = Mock(return_value=False)
    item = {"sid": "n123", "full": "https://example.invalid/a.jpg"}
    gui.App.toggle_fav(app, item)
    check("A1 保存失败不得留下新收藏",
          app.st.get("favorites") == [] and item.get("_fav") is not True,
          repr((app.st.get("favorites"), item.get("_fav"))))
    check("A2 保存失败不改并行历史",
          app.st.get("wall_history") == [{"path": "keep.jpg", "label": "h", "ts": 1}])

    app.save = Mock(return_value=None)
    item2 = {"sid": "n123", "full": "https://example.invalid/a.jpg"}
    gui.App.toggle_fav(app, item2)
    check("A3 旧 mock 返回 None 与 False 区分，收藏可留下",
          app.st.get("favorites") == ["n123"] and item2.get("_fav") is True,
          repr((app.st.get("favorites"), item2.get("_fav"))))

    app.st = {"favorites": ["n123"], "fav_meta": {"n123": {"label": "n"}},
              "hidden_sids": ["n123"]}
    app._gallery_index = GAL.GalleryIndex()
    app.wall_dir = _WALL
    shown = gui.App._gallery_display_items(app)
    pool = gui.App._gallery_items(app)
    check("A4 隐藏后展示列表为空", shown == [], repr(shown))
    check("A5 快捷换图库池也排除隐藏收藏",
          all(it.get("sid") != "n123" for it in pool), repr(pool))

    app.st["hidden_sids"] = []
    app.st["item_tags"] = {"n123": ["海"]}
    app._gallery_tag = "山"
    pool2 = gui.App._gallery_items(app)
    check("A6 快捷换图库忽略当前临时标签",
          any(it.get("sid") == "n123" for it in pool2), repr(pool2))

    app.save = Mock(return_value=False)
    app.st["favorites"] = ["n123"]
    app.st["fav_meta"] = {"n123": {"label": "n"}}
    item3 = {"sid": "n123", "_fav": True}
    gui.App.toggle_fav(app, item3)
    check("A7 取消收藏保存失败回滚且保持徽章",
          app.st.get("favorites") == ["n123"] and item3.get("_fav") is True,
          repr((app.st.get("favorites"), item3.get("_fav"))))

    app.st["item_tags"] = {"n123": ["海"]}
    gui.App._save_item_tags(app, "n123", ["夜"])
    check("A8 标签保存失败回滚",
          GAL.tags_of(app.st, "n123") == ["海"], repr(app.st.get("item_tags")))
    gui.App._hide_item(app, {"sid": "n123"})
    check("A9 隐藏保存失败回滚",
          "n123" not in (app.st.get("hidden_sids") or []),
          repr(app.st.get("hidden_sids")))
    app.st["hidden_sids"] = ["n123"]
    gui.App._restore_hidden_sid(app, "n123")
    check("A10 恢复保存失败回滚",
          app.st.get("hidden_sids") == ["n123"], repr(app.st.get("hidden_sids")))


def test_settings_block_status_text():
    """占用/损坏时保存失败必须说清原因，且不得报成功。"""
    import wallpaper_picker_gui as gui

    class _SV:
        def __init__(self, value="60"):
            self.v = value

        def set(self, msg):
            self.v = msg

        def get(self):
            return self.v

    app = gui.App.__new__(gui.App)
    app.st = {"interval_min": 60, "favorites": [], "seen": []}
    app.iv = _SV("60")
    app._seen = []
    app.status_var = _SV("")
    app._ui = lambda fn: fn()

    WSC._SAVE_BLOCKED = True
    WSC._CORRUPT_HOLD = False
    WSC._RECOVERY_ARMED = False
    try:
        ok = gui.App.save(app)
        check("SB1 占用时保存失败", ok is False, ok)
        check("SB2 占用时状态栏说明需重启",
              app.status_var.get() == "配置被占用，解除后请重启",
              app.status_var.get())
        check("SB3 占用时不得报成功",
              "已" not in app.status_var.get() and "成功" not in app.status_var.get(),
              app.status_var.get())
    finally:
        WSC._SAVE_BLOCKED = False

    WSC._CORRUPT_HOLD = True
    WSC._RECOVERY_ARMED = False
    try:
        ok = gui.App.save(app)
        check("SB4 损坏时保存失败", ok is False, ok)
        check("SB5 损坏时状态栏说明原文件受保护",
              app.status_var.get() == "配置损坏，原文件受保护",
              app.status_var.get())
        switched = gui.App._save_then(app, "轮换模式已切换为：仅收藏")
        check("SB6 损坏时切换模式不报成功",
              switched is False
              and app.status_var.get() == "配置损坏，原文件受保护",
              (switched, app.status_var.get()))
    finally:
        WSC._CORRUPT_HOLD = False
        WSC._RECOVERY_ARMED = False
        WSC._SAVE_BLOCKED = False


def test_pin_generation_queue_and_index():
    src = _write_jpeg(os.path.join(_TMP, "pin_gen.jpg"), (11, 22, 33))
    started = threading.Event()
    release = threading.Event()
    real_pin = LIB.pin_favorite
    writes = []

    def _slow_pin(item):
        writes.append(("start", item.get("sid"), threading.current_thread().name))
        started.set()
        release.wait(3)
        name = real_pin(item)
        writes.append(("done", item.get("sid"), name))
        return name

    GAL.pin_favorite = _slow_pin
    results = []
    ev = threading.Event()

    def on_done(sid, name, err, cancelled, gen=None):
        results.append((sid, name, err, cancelled, gen))
        ev.set()

    q = GAL.PinQueue(workers=1, maxsize=2)
    q.enqueue({"sid": "p55", "full": src}, on_done)
    started.wait(2)
    q.cancel("p55")
    started.clear()
    ev.clear()
    q.enqueue({"sid": "p55", "full": src}, on_done)
    release.set()
    t0 = time.time()
    while time.time() - t0 < 4 and len(results) < 2:
        time.sleep(0.05)
    GAL.pin_favorite = real_pin
    stale = [r for r in results if r[3]]
    fresh = [r for r in results if not r[3] and r[1]]
    check("Q1 取消后旧任务不得提交成功",
          stale and all(r[1] in (None, "") for r in stale), repr(results))
    check("Q2 重新入队的新代数可以完成",
          bool(fresh), repr(results))

    q2 = GAL.PinQueue(workers=1, maxsize=1)
    hold = threading.Event()
    GAL.pin_favorite = lambda item: hold.wait(2) or real_pin(item)
    q2.enqueue({"sid": "p56", "full": src}, lambda *a: None)
    time.sleep(0.05)
    q2.enqueue({"sid": "p57", "full": src}, lambda *a: None)
    blocked = []

    def _try_full():
        t0 = time.time()
        ok = q2.enqueue({"sid": "p58", "full": src}, lambda *a: None)
        blocked.append((ok, time.time() - t0, q2.last_reject))

    th = threading.Thread(target=_try_full)
    th.start()
    th.join(1.0)
    hold.set()
    GAL.pin_favorite = real_pin
    check("Q3 队列满立即返回且不阻塞",
          blocked and blocked[0][0] is False and blocked[0][1] < 0.5
          and blocked[0][2] in ("full", "deferred"),
          repr(blocked))

    q3 = GAL.PinQueue(workers=1, maxsize=8)
    for i in range(40):
        q3.enqueue({"sid": f"p{100+i}", "full": src}, lambda *a: None)
    check("Q4 jobs 记录有上限", len(q3.jobs) <= 32, len(q3.jobs))

    idx = GAL.GalleryIndex()
    gate = threading.Event()
    calls = {"n": 0}

    def _slow_scan(directory):
        calls["n"] += 1
        gate.wait(2)
        return []

    seq1 = idx.bump()
    idx.start_scan(_WALL, seq1, lambda *a: None, scan_fn=_slow_scan)
    time.sleep(0.05)
    for _ in range(8):
        seq = idx.bump()
        idx.start_scan(_WALL, seq, lambda *a: None, scan_fn=_slow_scan)
    check("Q5 连续刷新合并待办，不堆积扫描线程",
          calls["n"] == 1, calls["n"])
    gate.set()
    t0 = time.time()
    while time.time() - t0 < 3 and calls["n"] < 2:
        time.sleep(0.05)
    check("Q6 在途结束后只再跑合并后的最新一次",
          calls["n"] == 2, calls["n"])
    check("Q7 scan_threads 记录有上限",
          len(idx.scan_threads) <= 16, len(idx.scan_threads))

    idx.set_cached_mine([{"sid": "lOLD", "full": "x"}], wall_dir=_WALL)
    other = tempfile.mkdtemp(prefix="wp_gallery_wall2_")
    try:
        idx.invalidate(other)
        check("Q8 换目录后旧缓存不可再用",
              idx.cached_mine(other) is None and idx.cached_mine(_WALL) is None)
    finally:
        shutil.rmtree(other, ignore_errors=True)


def test_offline_thumb_local_path():
    import wallpaper_picker_gui as gui
    import wp_grid_view

    jpg = _write_jpeg(os.path.join(_TMP, "offline_full.jpg"), (40, 50, 60))
    seen = {"local": 0, "http": 0}
    real_mlt = wp_grid_view.load_local_preview_rgb
    old_cached = wp_grid_view.load_cached_thumb
    old_write = wp_grid_view.atomic_write

    def _mlt(path):
        seen["local"] += 1
        return real_mlt(path)

    def _not_local(*_a, **_k):
        seen["shared_cache"] = seen.get("shared_cache", 0) + 1
        raise RuntimeError("offline local image must not access remote cache")

    def _http(*_a, **_k):
        seen["http"] += 1
        raise RuntimeError("network stubbed")

    class _Card:
        _bind_gen = 1
        _destroyed = False
        _grid_idx = None

    class _Fake:
        _card_gen = 1
        cols = 4
        _row_h = 0
        _vis_r0 = 0
        _vis_r1 = 0
        card_w, card_h = 80, 40
        _thumb_still_wanted = gui.App._thumb_still_wanted

        def _ui(self, fn):
            pass

    wp_grid_view.load_local_preview_rgb = _mlt
    wp_grid_view.load_cached_thumb = wp_grid_view.atomic_write = _not_local
    old_http = wp_grid_view.http_get
    wp_grid_view.http_get = _http
    try:
        gui.App._load_thumb(
            _Fake(),
            {"sid": "n999", "full": jpg, "_offline": True, "thumb": "", "label": "o"},
            _Card(), 0.0, gen=1)
    finally:
        wp_grid_view.load_local_preview_rgb = real_mlt
        wp_grid_view.load_cached_thumb, wp_grid_view.atomic_write = old_cached, old_write
        wp_grid_view.http_get = old_http
    check("L1 离线收藏直接解码本地像素", seen["local"] == 1, repr(seen))
    check("L2 本地图不访问共享 SID 缩略缓存", not seen.get("shared_cache"), repr(seen))
    check("L3 离线非 l 前缀冷缩略不走网络大图",
          seen["local"] == 1 and seen["http"] == 0, repr(seen))


def test_import_tags_fill_and_validate():
    local_sid = "lmine000001"
    st = {
        "favorites": ["p1"],
        "fav_meta": {"p1": {"label": "keep-label", "full": "https://example.invalid/old.jpg",
                            "saved_file": "p1.jpg"}},
        "item_tags": {"p1": ["旧"]},
        "hidden_sids": [],
    }
    payload = {
        "favorites": ["p1", "nNew_1"],
        "fav_meta": {
            "p1": {"label": "overwrite", "full": "https://example.invalid/new.jpg",
                   "thumb": "https://example.invalid/t.jpg", "saved_file": "evil.jpg"},
            "nNew_1": {"label": "n", "full": "https://example.invalid/n.jpg",
                       "saved_file": "nNew_1.jpg"},
        },
        "item_tags": {local_sid: ["成品"], "p1": ["新"], "nNew_1": ["海"], "../x": ["坏"]},
        "hidden_sids": [local_sid],
    }
    check("V1 合法导入文件通过校验", LIB.validate_import_payload(payload) == "")
    check("V2 非法根对象被拒绝", "对象" in LIB.validate_import_payload(["x"]))
    cand, added, dup, invalid = LIB.merge_favorites(st, payload)
    check("V3 重复计数照旧且新增一张",
          (added, dup, invalid) == (1, 1, 0), repr((added, dup, invalid)))
    meta = cand["fav_meta"]["p1"]
    check("V4 重复 sid 只补缺失字段且不覆盖已有值",
          meta.get("label") == "keep-label"
          and meta.get("full") == "https://example.invalid/old.jpg"
          and meta.get("thumb") == "https://example.invalid/t.jpg"
          and meta.get("saved_file") == "p1.jpg",
          repr(meta))
    check("V5 非收藏本地成品标签可导入且已有标签不丢",
          cand["item_tags"].get(local_sid) == ["成品"]
          and cand["item_tags"].get("p1") == ["旧"]
          and cand["item_tags"].get("nNew_1") == ["海"]
          and "../x" not in cand["item_tags"],
          repr(cand.get("item_tags")))
    check("V6 新导入不信任外部 saved_file",
          "saved_file" not in cand["fav_meta"].get("nNew_1", {}))
    exported = LIB.export_metadata({
        "favorites": ["p1"],
        "fav_meta": {"p1": {"label": "a", "full": "https://example.invalid/a.jpg"}},
        "item_tags": {local_sid: ["成品"], "p1": ["旧"]},
        "hidden_sids": [local_sid],
    })
    back, a2, d2, i2 = LIB.merge_favorites(
        {"favorites": [], "fav_meta": {}, "item_tags": {}, "hidden_sids": []}, exported)
    check("V7 非收藏标签可往返保留",
          back.get("item_tags", {}).get(local_sid) == ["成品"]
          and local_sid in (back.get("hidden_sids") or []),
          repr((back.get("item_tags"), back.get("hidden_sids"))))
    bad = dict(payload)
    bad["fav_meta"] = {
        "nNew_1": {"full": "javascript:alert(1)", "thumb": "https://ok.example/t.jpg"},
    }
    cand2, _, _, _ = LIB.merge_favorites(
        {"favorites": [], "fav_meta": {}, "item_tags": {}, "hidden_sids": []},
        {"favorites": ["nNew_1"], "fav_meta": bad["fav_meta"]})
    check("V8 非法图片地址不会写入",
          "full" not in cand2["fav_meta"].get("nNew_1", {})
          and cand2["fav_meta"]["nNew_1"].get("thumb") == "https://ok.example/t.jpg",
          repr(cand2["fav_meta"].get("nNew_1")))


def test_pin_capacity_deferred_refill():
    src = _write_jpeg(os.path.join(_TMP, "pin_cap.jpg"), (12, 34, 56))
    hold = threading.Event()
    real_pin = LIB.pin_favorite
    started = {"n": 0}

    def _slow(item):
        started["n"] += 1
        hold.wait(3)
        return real_pin(item)

    GAL.pin_favorite = _slow
    done = []
    lock = threading.Lock()

    def on_done(sid, name, err, cancelled, gen=None):
        with lock:
            done.append(sid)

    q = GAL.PinQueue(workers=1, maxsize=2)
    accepted = deferred = rejected = 0
    for i in range(12):
        ok = q.enqueue({"sid": f"p{200+i}", "full": src}, on_done)
        if ok:
            accepted += 1
        elif q.last_reject == "deferred":
            deferred += 1
        else:
            rejected += 1
    check("C1 容量压测时立即入队数不超过队列上限附近",
          accepted <= 3, repr((accepted, deferred, rejected, q.deferred_count())))
    check("C2 超出部分进入有界待补位而不是丢光",
          deferred >= 1 and q.deferred_count() == deferred,
          repr((accepted, deferred, q.deferred_count())))
    threads_before = threading.active_count()
    hold.set()
    t0 = time.time()
    while time.time() - t0 < 6 and len(done) < 12:
        time.sleep(0.05)
    GAL.pin_favorite = real_pin
    check("C3 补位后 12 张都能完成且不靠无限加线程",
          len(done) == 12 and threading.active_count() <= threads_before + 1,
          repr((len(done), threading.active_count(), threads_before)))
    check("C4 待补位最终排空", q.deferred_count() == 0, q.deferred_count())

    q2 = GAL.PinQueue(workers=1, maxsize=1)
    hold2 = threading.Event()
    GAL.pin_favorite = lambda item: hold2.wait(2) or real_pin(item)
    q2.enqueue({"sid": "p301", "full": src}, lambda *a: None)
    time.sleep(0.05)
    q2.enqueue({"sid": "p302", "full": src}, lambda *a: None)
    q2.enqueue({"sid": "p303", "full": src}, lambda *a: None)
    before = q2.deferred_count()
    q2.cancel("p303")
    check("C5 取消会从待补位移除",
          q2.deferred_count() == max(0, before - 1),
          repr((before, q2.deferred_count())))
    hold2.set()
    GAL.pin_favorite = real_pin
    time.sleep(0.3)


def test_pin_batch_stats_and_save_hint():
    src = _write_jpeg(os.path.join(_TMP, "pin_batch.jpg"), (22, 44, 66))
    hold = threading.Event()
    real_pin = LIB.pin_favorite
    GAL.pin_favorite = lambda item: hold.wait(3) or real_pin(item)
    old_max = GAL._PIN_DEFER_MAX
    GAL._PIN_DEFER_MAX = 3
    q = GAL.PinQueue(workers=1, maxsize=1)
    try:
        first_ok = q.enqueue({"sid": "p401", "full": src}, lambda *a: None)
        time.sleep(0.05)
        queued = deferred = rejected = 0
        for i in range(7):
            ok = q.enqueue({"sid": f"p{402+i}", "full": src}, lambda *a: None)
            if ok:
                queued += 1
            elif q.last_reject == "deferred":
                deferred += 1
            elif q.last_reject == "full":
                rejected += 1
        check("B1 阻塞后 7 张分成立即/补位/拒绝",
              first_ok and queued == 1 and deferred == 3 and rejected == 3,
              repr((first_ok, queued, deferred, rejected, q.deferred_count())))
        note = GAL.pin_batch_note({"queued": 1, "deferred": 3, "rejected": 3})
        check("B2 统计同时报出等补位与未接收",
              "等补位 3 张" in note and "3 张未接收" in note and "重试离线保存" in note,
              note)
        q.enqueue({"sid": "p401", "full": src}, lambda *a: None)
        check("B3 重复投递已在队列的不算未接收",
              q.last_reject == "pending", q.last_reject)
        already = GAL.pin_batch_note({"already": 1})
        check("B4 已在队列单独计数", "已在队列 1 张" in already, already)
    finally:
        hold.set()
        GAL.pin_favorite = real_pin
        GAL._PIN_DEFER_MAX = old_max
        time.sleep(0.2)

    import wallpaper_picker_gui as gui
    app = gui.App.__new__(gui.App)
    app._tab = "gallery"
    app.st = {"favorites": ["p501"], "fav_meta": {"p501": {"label": "x"}}}
    app.status_var = type("SV", (), {"set": lambda self, v: setattr(self, "v", v), "v": ""})()
    app._pin_queue = None
    app._save_ok = lambda: False
    app._settings_block_text = lambda s: s
    app._refresh_gallery_toolbar = lambda: None
    rendered = {"n": 0}
    app._gallery_display_items = lambda: []
    app._render_grid = lambda *_a, **_k: rendered.__setitem__("n", rendered["n"] + 1)
    gui.App._on_pin_done(app, "p501", "p501.jpg", None, False, 1)
    check("B5 保存失败保留提示且不重绘盖掉",
          "保存失败" in (getattr(app.status_var, "v", "") or "") and rendered["n"] == 0,
          repr((getattr(app.status_var, "v", ""), rendered)))
    app.status_var.v = ""
    gui.App._on_pin_done(app, "p501", None, "offline", False, 1)
    check("B6 下载失败仍提示可重试",
          "可重试" in (getattr(app.status_var, "v", "") or ""),
          getattr(app.status_var, "v", ""))


def main():
    check("ISO DATA_DIR 指向临时目录", os.path.abspath(C.DATA_DIR) == os.path.abspath(_TMP))
    try:
        test_merge_filter_tags_hide()
        test_snapshot_pin_queue_and_import()
        test_acceptance_rollback_and_pool()
        test_settings_block_status_text()
        test_pin_generation_queue_and_index()
        test_offline_thumb_local_path()
        test_import_tags_fill_and_validate()
        test_pin_capacity_deferred_refill()
        test_pin_batch_stats_and_save_hint()
        test_tk_gallery_flow()
    except Exception:
        traceback.print_exc()
        FAILS.append("UNCAUGHT")
    print("RESULT", "FAIL" if FAILS else "PASS", "fails=", FAILS)
    try:
        shutil.rmtree(_TMP, ignore_errors=True)
        shutil.rmtree(_APPDATA, ignore_errors=True)
        shutil.rmtree(_WALL, ignore_errors=True)
    except Exception:
        pass
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
