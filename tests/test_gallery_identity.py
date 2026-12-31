# -*- coding: utf-8 -*-
"""成品来源身份：扫描 l sid 与 pick_/auto_ 文件名回读必须在展示/换图库/本地轮换一致。

独立脚本。必须先设临时 WP_DATA_DIR / APPDATA，再 import wp_const 并重定向
WALL_DIR_DEFAULT，然后才导入其它项目模块。使用真实合成图片、假桌面、假网络。
不访问真实数据、不换真实壁纸、不打包、不提交。
"""
import io
import os
import sys
import tempfile
import traceback

_TMP = tempfile.mkdtemp(prefix="wp_gid_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_gid_appdata_")
_WALL = tempfile.mkdtemp(prefix="wp_gid_wall_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

import wp_const as C  # noqa: E402

C.WALL_DIR_DEFAULT = _WALL

import wp_settings as WSC  # noqa: E402

WSC.WALL_DIR_DEFAULT = _WALL

import wp_net as NET  # noqa: E402
import wp_library as LIB  # noqa: E402
import wp_gallery as GAL  # noqa: E402
import wp_apply as AP  # noqa: E402
import wp_rotation as ROT  # noqa: E402
import wp_sources as _S  # noqa: E402,F401
import wp_source_pexels  # noqa: E402,F401
import wp_source_unsplash  # noqa: E402,F401
from PIL import Image  # noqa: E402

FAILS = []
NET_CALLS = []
DESKTOP_CALLS = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(info)) if info else ""))
    if not cond:
        FAILS.append(name)


def _jpeg_bytes(color=(20, 80, 160), size=(960, 640)):
    w, h = size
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


def _write_jpeg(path, color=(20, 80, 160), size=(960, 640)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(_jpeg_bytes(color, size))
    return path


def _fake_http(url, *a, **k):
    NET_CALLS.append(url)
    text = str(url or "")
    if text.startswith(("http://", "https://")):
        raise RuntimeError("test blocked network: %s" % text)
    if os.path.isfile(text):
        with open(text, "rb") as f:
            return f.read()
    raise RuntimeError("missing local file: %s" % text)


def _fake_apply_fitted(data, path):
    DESKTOP_CALLS.append(path)
    return {"MON1": os.path.abspath(path)}


def _prepare(data, w, h, path):
    with open(path, "wb") as f:
        f.write(data if data and len(data) >= 10 * 1024 else _jpeg_bytes())
    return path


NET.http_get = _fake_http
LIB.http_get = _fake_http


def _apply_manual(sid, author, src_path):
    item = {
        "sid": sid,
        "author": author,
        "label": author,
        "full": src_path,
        "w": 1600,
        "h": 900,
    }
    jpeg = open(src_path, "rb").read()

    def fetch(url, timeout, retries):
        NET_CALLS.append(url)
        if str(url).startswith(("http://", "https://")):
            raise RuntimeError("apply fetch hit network: %s" % url)
        if os.path.isfile(url):
            with open(url, "rb") as f:
                return f.read()
        return jpeg

    return AP.apply_manual(
        item, _WALL, st={}, fetch=fetch, prepare=_prepare,
        apply_fitted=_fake_apply_fitted, screen_size=(1600, 900),
        count_download=lambda *_a, **_k: None)


def _apply_auto(sid, src_path):
    item = {
        "sid": sid,
        "author": "Auto",
        "label": sid,
        "full": src_path,
        "w": 1600,
        "h": 900,
    }
    jpeg = open(src_path, "rb").read()

    def fetch(url, timeout, retries):
        NET_CALLS.append(url)
        if str(url).startswith(("http://", "https://")):
            raise RuntimeError("apply fetch hit network: %s" % url)
        if os.path.isfile(url):
            with open(url, "rb") as f:
                return f.read()
        return jpeg

    return AP.apply_auto(
        item, _WALL, st={}, fetch=fetch, prepare=_prepare,
        apply_fitted=_fake_apply_fitted, screen_size=(1600, 900),
        count_download=lambda *_a, **_k: None)


def _reload(st):
    check("R0 设置可落盘", WSC.save_settings(st) is True)
    loaded = WSC.load_settings()
    WSC.normalize_settings(loaded, raw=loaded)
    return loaded


def test_identity_roundtrip():
    src = _write_jpeg(os.path.join(_TMP, "src_sea.jpg"), (12, 90, 140), (1600, 900))
    ordinary = _write_jpeg(os.path.join(_WALL, "vacation.jpg"), (80, 20, 20))
    user_named = _write_jpeg(
        os.path.join(_WALL, "pick_vacation_Beach_1600x900.jpg"), (20, 80, 20))
    stamp_auto = _write_jpeg(
        os.path.join(_WALL, "auto_1790000000_1600x900.jpg"), (20, 20, 80))

    applied = _apply_manual("bsea03", "Blue", src)
    check("A1 apply_manual 生成约定成品名",
          applied.get("ok") and os.path.basename(applied.get("path") or "")
          == "pick_bsea03_Blue_1600x900.jpg",
          applied)
    primary = applied["path"]
    check("A2 假桌面被调用且未碰真实屏幕",
          DESKTOP_CALLS and os.path.isfile(primary), DESKTOP_CALLS)

    src2 = _write_jpeg(os.path.join(_TMP, "src_sea2.jpg"), (18, 96, 148), (1600, 900))
    applied2 = _apply_manual("bsea03", "Blue", src2)
    check("A3 同名占满后生成 _2 成品",
          applied2.get("ok") and os.path.basename(applied2.get("path") or "")
          == "pick_bsea03_Blue_1600x900_2.jpg",
          applied2)
    collision = applied2["path"]

    mon = _write_jpeg(
        os.path.join(_WALL, "pick_bsea03_Blue_1600x900_mon1_800x600.jpg"),
        (12, 90, 141), (800, 600))
    mon2 = _write_jpeg(
        os.path.join(_WALL, "pick_bsea03_Blue_1600x900_2_mon1_800x600.jpg"),
        (12, 90, 142), (800, 600))

    src_auto = _write_jpeg(os.path.join(_TMP, "src_auto.jpg"), (40, 50, 160), (1600, 900))
    autoed = _apply_auto("ksea99", src_auto)
    check("A4 apply_auto 生成 auto_ 成品",
          autoed.get("ok") and os.path.basename(autoed.get("path") or "").startswith(
              "auto_ksea99_"),
          autoed)

    mine = LIB.scan_library(_WALL)
    by_full = {os.path.normcase(os.path.abspath(it["full"])): it for it in mine}
    primary_item = by_full.get(os.path.normcase(os.path.abspath(primary)))
    check("S1 scan_library 仍给成品本地 l sid",
          primary_item and str(primary_item.get("sid") or "").startswith("l")
          and primary_item.get("_src") == "mine",
          primary_item)
    check("S2 扫描保留成品真实地址",
          primary_item and os.path.normcase(os.path.abspath(primary_item["full"]))
          == os.path.normcase(os.path.abspath(primary)),
          primary_item)
    local_sid = primary_item["sid"]
    check("S3 dedup_key 能从成品文件名解析 bsea03",
          GAL.dedup_key(primary_item) == "bsea03", GAL.dedup_key(primary_item))
    check("S4 普通本地图保持 l 身份",
          any(os.path.basename(it["full"]) == "vacation.jpg"
              and str(it["sid"]).startswith("l") for it in mine),
          [(it["sid"], os.path.basename(it["full"])) for it in mine])
    user_item = next(it for it in mine if os.path.basename(it["full"]).startswith("pick_vacation_"))
    check("S5 任意用户命名不被误识别成来源 sid",
          GAL.source_sid_from_stem(user_item.get("_stem")) == ""
          and str(user_item.get("sid") or "").startswith("l"),
          user_item)
    stamp_item = next(it for it in mine if os.path.basename(it["full"]).startswith("auto_1790"))
    check("S6 时间戳 auto_ 成品保持本地身份",
          GAL.dedup_key(stamp_item).startswith("file:")
          or str(stamp_item.get("sid") or "").startswith("l"),
          (GAL.dedup_key(stamp_item), stamp_item.get("sid")))

    check("P1 占名 _2 与副屏 _mon / _N_mon 都能回读来源",
          GAL.source_sid_from_stem("pick_bsea03_Blue_1600x900_2") == "bsea03"
          and GAL.source_sid_from_stem("pick_bsea03_Blue_1600x900_mon1_800x600") == "bsea03"
          and GAL.source_sid_from_stem("pick_bsea03_Blue_1600x900_2_mon1_800x600") == "bsea03"
          and GAL.source_sid_from_stem(os.path.basename(autoed["path"])[:-4]) == "ksea99",
          [GAL.source_sid_from_stem(x) for x in (
              "pick_bsea03_Blue_1600x900_2",
              "pick_bsea03_Blue_1600x900_mon1_800x600",
              "pick_bsea03_Blue_1600x900_2_mon1_800x600")])

    raw_merged = GAL.merge_gallery_items([], mine)
    raw_sids = {it["sid"] for it in raw_merged}
    check("M0 底层 merge_gallery_items 仍保留扫描给出的 l sid",
          raw_sids and all(str(s).startswith("l") for s in raw_sids)
          and "bsea03" not in raw_sids,
          sorted(raw_sids))

    st = {
        "favorites": [],
        "fav_meta": {},
        "hidden_sids": [],
        "item_tags": {},
        "wall_dir": _WALL,
        "local_dir": _WALL,
        "source_on": {"l": True, "p": False, "b": False, "k": False, "x": False, "n": False},
    }
    shown = GAL.gallery_display_items(st, mine)
    sea = [it for it in shown if it.get("sid") == "bsea03"]
    check("D1 图库展示对可识别成品使用来源 sid",
          len(sea) == 1 and str(sea[0].get("_local_sid") or "").startswith("l"),
          [(it.get("sid"), os.path.basename(str(it.get("full") or ""))) for it in shown])
    check("D2 展示仍指向本地成品真实地址",
          sea and os.path.isfile(sea[0].get("full") or "")
          and not str(sea[0].get("full") or "").startswith("http"),
          sea[0] if sea else None)
    check("D3 普通本地图展示仍是 l",
          any(os.path.basename(str(it.get("full") or "")) == "vacation.jpg"
              and str(it.get("sid") or "").startswith("l") for it in shown),
          [(it.get("sid"), os.path.basename(str(it.get("full") or ""))) for it in shown])
    pool = GAL.gallery_pool_items(st, mine)
    check("D4 换图库池与展示使用同一来源身份",
          any(it.get("sid") == "bsea03" for it in pool)
          and any(it.get("sid") == "ksea99" for it in pool),
          [it.get("sid") for it in pool])

    GAL.hide_sid(st, "bsea03")
    hidden_shown = GAL.gallery_display_items(st, mine)
    hidden_pool = GAL.gallery_pool_items(st, mine)
    check("H1 隐藏来源 sid 后图库不再显示该成品",
          all(it.get("sid") != "bsea03" for it in hidden_shown),
          [it.get("sid") for it in hidden_shown])
    check("H2 隐藏后换图库池同步排除",
          all(it.get("sid") != "bsea03" for it in hidden_pool),
          [it.get("sid") for it in hidden_pool])
    st = _reload(st)
    mine_re = LIB.scan_library(_WALL)
    check("H3 重新加载后隐藏仍然生效",
          all(it.get("sid") != "bsea03"
              for it in GAL.gallery_display_items(st, mine_re)),
          [it.get("sid") for it in GAL.gallery_display_items(st, mine_re)])
    GAL.unhide_sid(st, "bsea03")

    st["item_tags"] = {local_sid: ["海"]}
    tagged_old = GAL.gallery_display_items(st, mine_re, tag="海")
    check("T1 旧本地 sid 标签在来源身份展示下仍能筛到",
          any(it.get("sid") == "bsea03" for it in tagged_old),
          [(it.get("sid"), it.get("_local_sid")) for it in tagged_old])

    st["favorites"] = ["bsea03"]
    st["fav_meta"] = {
        "bsea03": {
            "label": "sea",
            "full": "https://example.invalid/bsea03.jpg",
            "at": 9,
        }
    }
    tagged_after_fav = GAL.gallery_display_items(st, mine_re, tag="海")
    check("T2 来源收藏出现后，旧 l 标签筛选不丢失",
          len([it for it in tagged_after_fav if it.get("sid") == "bsea03"]) == 1,
          [(it.get("sid"), it.get("full"), it.get("_local_sid")) for it in tagged_after_fav])
    shown_fav = GAL.gallery_display_items(st, mine_re)
    check("T3 来源收藏与成品展示去重为一条",
          len([it for it in shown_fav if it.get("sid") == "bsea03"]) == 1,
          [it.get("sid") for it in shown_fav])
    sea_fav = next(it for it in shown_fav if it.get("sid") == "bsea03")
    check("T4 来源收藏展示优先本地成品地址，避免本地操作变联网",
          os.path.isfile(sea_fav.get("full") or "")
          and not str(sea_fav.get("full") or "").startswith("http"),
          sea_fav)

    st["favorites"] = [local_sid, "bsea03"]
    st["fav_meta"][local_sid] = {
        "label": "local-sea",
        "full": primary,
        "at": 8,
    }
    dual = GAL.gallery_display_items(st, mine_re)
    check("F1 已有双收藏时展示去重",
          len([it for it in dual if it.get("sid") in ("bsea03", local_sid)]) == 1
          and any(it.get("sid") == "bsea03" for it in dual),
          [(it.get("sid"), it.get("_id_keys")) for it in dual])
    check("F2 双收藏去重不删 settings 里的旧 sid",
          local_sid in st["favorites"] and "bsea03" in st["favorites"],
          st["favorites"])
    check("F3 原成品文件都还在，不按名字决定删除",
          os.path.isfile(primary) and os.path.isfile(collision)
          and os.path.isfile(mon) and os.path.isfile(mon2)
          and os.path.isfile(ordinary) and os.path.isfile(user_named)
          and os.path.isfile(stamp_auto),
          os.listdir(_WALL))

    st["hidden_sids"] = [local_sid]
    old_hidden = GAL.gallery_display_items(st, mine_re)
    check("H4 旧本地 sid 隐藏继续生效",
          all(it.get("sid") != "bsea03" for it in old_hidden),
          [it.get("sid") for it in old_hidden])
    st["hidden_sids"] = []

    display_item = next(it for it in GAL.gallery_display_items(st, mine_re)
                        if it.get("sid") == "bsea03")
    NET_CALLS.clear()
    saved = LIB.pin_favorite(display_item)
    check("O1 离线保存走本地成品，不访问 http",
          saved == "bsea03.jpg"
          and os.path.isfile(LIB.saved_copy_path("bsea03", saved))
          and not any(str(u).startswith(("http://", "https://")) for u in NET_CALLS),
          (saved, NET_CALLS))
    st["fav_meta"]["bsea03"]["saved_file"] = saved
    st = _reload(st)
    offline_shown = GAL.gallery_display_items(st, LIB.scan_library(_WALL))
    offline_item = next(it for it in offline_shown if it.get("sid") == "bsea03")
    check("O2 重新加载后离线收藏仍可展示且保持来源身份",
          offline_item.get("_offline") is True
          and os.path.isfile(offline_item.get("full") or ""),
          offline_item)

    st["hidden_sids"] = ["bsea03"]
    try:
        picked = ROT.choose_item(st, _WALL, mode="local")
        local_ok = picked.get("sid") != "bsea03"
        local_info = picked
    except ValueError as e:
        local_ok = "空" in str(e) or "没有" in str(e)
        local_info = str(e)
    check("L1 本地轮换池隐藏来源 sid 后不再选出该成品",
          local_ok, local_info)
    st["hidden_sids"] = [local_sid]
    picked_ids = set()
    empty_ok = False
    try:
        for _ in range(12):
            picked_ids.add(ROT.choose_item(st, _WALL, mode="local").get("sid"))
    except ValueError:
        empty_ok = True
    check("L2 本地轮换也遵守旧本地 sid 隐藏",
          "bsea03" not in picked_ids, (picked_ids, empty_ok))
    st["hidden_sids"] = []
    ordinary_pick = ROT.choose_item(
        dict(st, local_dir=_WALL, source_on={"l": True}), _WALL, mode="local")
    check("L3 本地轮换仍能选出图片且普通本地图保持可用",
          os.path.isfile(ordinary_pick.get("full") or ""),
          ordinary_pick)

    only_local = {
        "favorites": [local_sid],
        "fav_meta": {local_sid: {"label": "old-local", "full": primary, "at": 3}},
        "hidden_sids": [],
        "item_tags": {local_sid: ["旧海"]},
        "wall_dir": _WALL,
        "local_dir": _WALL,
        "source_on": {"l": True, "p": False, "b": False, "k": False, "x": False, "n": False},
        "rotation_mode": "favorites",
    }
    shown_old = GAL.gallery_display_items(only_local, mine_re)
    old_card = next(it for it in shown_old if it.get("sid") == "bsea03")
    check("C1 仅旧 l 收藏时展示 sid 为来源且标记已收藏",
          old_card.get("_fav") is True
          and local_sid in (old_card.get("_id_keys") or [])
          and only_local["favorites"] == [local_sid],
          old_card)
    check("C2 发现页同源 sid 能识别旧 l 收藏",
          "bsea03" in GAL.favorited_keys(only_local),
          sorted(GAL.favorited_keys(only_local)))
    check("C3 编辑旧标签能看到原值",
          GAL.tags_for_item(only_local, old_card) == ["旧海"],
          GAL.tags_for_item(only_local, old_card))

    only_local["hidden_sids"] = ["bsea03"]
    try:
        fav_pick = ROT.choose_item(only_local, _WALL, mode="favorites")
        fav_hidden_ok = fav_pick.get("sid") != "bsea03" and fav_pick.get("sid") != local_sid
        fav_info = fav_pick
    except ValueError as e:
        fav_hidden_ok = True
        fav_info = str(e)
    check("C4 隐藏来源后仅收藏轮换不再选到旧 l 图",
          fav_hidden_ok, fav_info)
    only_local["hidden_sids"] = []
    fav_ok = ROT.choose_item(only_local, _WALL, mode="favorites")
    check("C5 仅收藏轮换能识别旧 l 收藏并用来源身份",
          fav_ok.get("sid") == "bsea03", fav_ok)

    check("N1 全程没有访问真实网络地址",
          not any(str(u).startswith(("http://", "https://"))
                  and "example.invalid" not in str(u)
                  for u in NET_CALLS),
          NET_CALLS[-8:])
    check("N2 数据目录落在临时 WP_DATA_DIR",
          os.path.normcase(os.path.abspath(C.DATA_DIR))
          == os.path.normcase(os.path.abspath(_TMP)),
          C.DATA_DIR)
    check("N3 默认成品目录已重定向到临时目录",
          os.path.normcase(os.path.abspath(C.WALL_DIR_DEFAULT))
          == os.path.normcase(os.path.abspath(_WALL)),
          C.WALL_DIR_DEFAULT)


def test_gui_toggle_and_rollback():
    def _block(*_a, **_k):
        raise RuntimeError("identity gui network stubbed")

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

    wall = tempfile.mkdtemp(prefix="wp_gid_gui_wall_")
    src = _write_jpeg(os.path.join(_TMP, "gui_src.jpg"), (11, 70, 120), (960, 640))
    applied = AP.apply_manual(
        {"sid": "bsea07", "author": "Blue", "label": "Blue", "full": src,
         "w": 960, "h": 640},
        wall, st={}, fetch=lambda url, timeout, retries: open(src, "rb").read(),
        prepare=_prepare, apply_fitted=_fake_apply_fitted, screen_size=(960, 640),
        count_download=lambda *_a, **_k: None)
    check("G0 复核成品名为 pick_bsea07_Blue_960x640.jpg",
          applied.get("ok") and os.path.basename(applied.get("path") or "")
          == "pick_bsea07_Blue_960x640.jpg",
          applied)
    product = applied["path"]
    mine = LIB.scan_library(wall)
    local_sid = next(it["sid"] for it in mine
                     if os.path.normcase(it["full"]) == os.path.normcase(product))
    st = {
        "favorites": [local_sid],
        "fav_meta": {local_sid: {"label": "Blue", "full": product, "at": 4,
                                 "w": 960, "h": 640}},
        "hidden_sids": [],
        "item_tags": {local_sid: ["旧海"]},
        "wall_history": [{"path": "keep.jpg", "label": "h", "ts": 1}],
    }
    shown = next(it for it in GAL.gallery_display_items(st, mine) if it.get("sid") == "bsea07")
    favs = GAL.favorited_keys(st)
    card_fav = bool(shown.get("_fav")) or shown.get("sid") in favs
    check("G1 GUI 卡片收藏态识别旧 l 别名，不再假空心",
          card_fav and shown.get("sid") == "bsea07", (shown.get("_fav"), sorted(favs)))

    from unittest.mock import Mock
    app = gui.App.__new__(gui.App)
    app._tab = "mix"
    app.status_var = type("SV", (), {"set": lambda self, *_a, **_k: None})()
    app._set_status = lambda *_a, **_k: None
    app._settings_block_text = lambda msg: msg
    app._refresh_after_gallery_edit = lambda *_a, **_k: None
    app.st = {
        "favorites": [local_sid],
        "fav_meta": {local_sid: {"label": "Blue", "full": product}},
        "wall_history": [{"path": "keep.jpg", "label": "h", "ts": 1}],
        "item_tags": {local_sid: ["旧海"]},
    }
    queued, cancelled = [], []
    app._enqueue_pin = lambda item, quiet=False: queued.append(item.get("sid")) or True
    app._pin_queue = type("Q", (), {
        "cancel": lambda self, sid: cancelled.append(sid),
    })()
    app.save = Mock(return_value=True)
    gui.App.toggle_fav(app, dict(shown))
    check("G2 点击已收藏卡片是取消而不是再新增",
          app.st.get("favorites") == [] and local_sid not in (app.st.get("fav_meta") or {})
          and "bsea07" not in (app.st.get("favorites") or []),
          app.st.get("favorites"))
    check("G3 取消收藏不排队离线保存",
          queued == [], queued)
    check("G4 取消时撤掉相关 sid 的离线排队",
          local_sid in cancelled or "bsea07" in cancelled, cancelled)
    check("G5 取消收藏不删本地成品",
          os.path.isfile(product), product)

    app.st = {
        "favorites": [local_sid],
        "fav_meta": {local_sid: {"label": "Blue", "full": product}},
        "wall_history": [{"path": "keep.jpg", "label": "h", "ts": 1}],
    }
    app.save = Mock(return_value=False)
    queued.clear()
    gui.App.toggle_fav(app, dict(shown))
    check("G6 取消保存失败回滚旧 l 收藏",
          app.st.get("favorites") == [local_sid]
          and local_sid in (app.st.get("fav_meta") or {}),
          app.st)
    check("G7 保存失败不开始新的离线排队",
          queued == [], queued)

    app.st = {
        "favorites": [local_sid, "bsea07"],
        "fav_meta": {
            local_sid: {"label": "Blue", "full": product},
            "bsea07": {"label": "sea", "full": "https://example.invalid/bsea07.jpg"},
        },
        "item_tags": {local_sid: ["旧海"], "bsea07": ["岸"]},
    }
    dual = next(it for it in GAL.gallery_display_items(app.st, mine) if it.get("sid") == "bsea07")
    check("G8 旧双收藏展示仍去重且设置原值保留",
          app.st["favorites"] == [local_sid, "bsea07"]
          and dual.get("_fav") is True,
          (app.st["favorites"], dual.get("_id_keys")))
    app.save = Mock(return_value=True)
    gui.App.toggle_fav(app, dict(dual))
    check("G9 取消双收藏会去掉该逻辑图的全部关联 sid",
          app.st.get("favorites") == []
          and local_sid not in (app.st.get("fav_meta") or {})
          and "bsea07" not in (app.st.get("fav_meta") or {}),
          app.st)

    app.st = {"favorites": [], "fav_meta": {}, "item_tags": {local_sid: ["旧海"]}}
    app.save = Mock(return_value=True)
    gui.App._save_item_tags(app, "bsea07", ["新岸"], shown)
    check("G10 改标签写到来源 sid 并清掉旧别名键",
          app.st.get("item_tags") == {"bsea07": ["新岸"]},
          app.st.get("item_tags"))
    gui.App._save_item_tags(app, "bsea07", [], shown)
    check("G11 清空标签后旧别名也不再留下",
          not (app.st.get("item_tags") or {}),
          app.st.get("item_tags"))

    ordinary = _write_jpeg(os.path.join(wall, "plain.jpg"), (9, 9, 9))
    mine2 = LIB.scan_library(wall)
    plain = next(it for it in mine2 if os.path.basename(it["full"]) == "plain.jpg")
    st_plain = {"favorites": [plain["sid"]],
                "fav_meta": {plain["sid"]: {"label": "plain", "full": ordinary}}}
    shown_plain = next(it for it in GAL.gallery_display_items(st_plain, mine2)
                       if os.path.basename(str(it.get("full") or "")) == "plain.jpg")
    check("G12 普通本地图仍用 l 身份且可识别为已收藏",
          str(shown_plain.get("sid") or "").startswith("l")
          and shown_plain.get("_fav") is True,
          shown_plain)
    check("G13 成品文件仍在",
          os.path.isfile(product) and os.path.isfile(ordinary), wall)

    app.st = {
        "favorites": ["p1"],
        "fav_meta": {"p1": {"label": "p1", "full": "https://example.invalid/p1.jpg"}},
        "wall_history": [],
    }
    app.save = Mock(return_value=True)
    queued.clear()
    discover = {"sid": "p1", "_fav": True, "full": "https://example.invalid/p1.jpg"}
    gui.App.toggle_fav(app, discover)
    check("G14 图库取消后发现页旧徽章不能挡住再次收藏",
          app.st.get("favorites") == [] and queued == [],
          (app.st.get("favorites"), queued, discover.get("_fav")))
    stale = {"sid": "p1", "_fav": True, "full": "https://example.invalid/p1.jpg"}
    gui.App.toggle_fav(app, stale)
    check("G15 跨页取消后再点收藏会重新加入并入队",
          app.st.get("favorites") == ["p1"] and queued == ["p1"]
          and stale.get("_fav") is True,
          (app.st.get("favorites"), queued, stale.get("_fav")))
    favs_now = GAL.favorited_keys(app.st)
    check("G16 建卡按当前集合判定，不沿用过期 _fav",
          any(k in favs_now for k in GAL.identity_keys(stale))
          and not any(k in GAL.favorited_keys({"favorites": []})
                      for k in GAL.identity_keys({"sid": "p1", "_fav": True})),
          sorted(favs_now))


def main():
    try:
        test_identity_roundtrip()
        test_gui_toggle_and_rollback()
    except Exception:
        traceback.print_exc()
        FAILS.append("UNCAUGHT")
    print("RESULT", "FAIL" if FAILS else "PASS",
          ("%d failed: %s" % (len(FAILS), FAILS)) if FAILS else "")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
