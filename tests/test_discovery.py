# -*- coding: utf-8 -*-
"""发现/搜索路径隔离行为测试（2.15）。

跑法：
    python tests/test_discovery.py

约束：
- 必须在 import 项目模块之前设置临时 WP_DATA_DIR / APPDATA
- 不发真实网络请求、不碰真实用户数据/桌面/自启
- 不依赖 pytest
"""
import json
import os
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

_TMP = tempfile.mkdtemp(prefix="wp_discovery_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _TMP

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _block_network(*_a, **_k):
    raise AssertionError("discovery tests must not issue real HTTP")


import wp_const  # noqa: E402
import wp_settings  # noqa: E402
import wp_net  # noqa: E402
import wp_sources as S  # noqa: E402
import wp_discovery as D  # noqa: E402

wp_net.http_get = _block_network
S.http_get = _block_network

import wallpaper_picker_gui as G  # noqa: E402

G.http_get = _block_network


def _save_src(on=None, weights=None, hidden=None, keys=None):
    st = wp_settings.load_settings()
    if on is not None:
        st["source_on"] = dict(on)
    if weights is not None:
        st["source_weights"] = dict(weights)
    if hidden is not None:
        st["hidden_sids"] = list(hidden)
    if keys is not None:
        st["sources"] = dict(keys)
    assert wp_settings.save_settings(st)
    return st


def _write_bing_catalog(entries):
    S._BING_CAT_MEM = None
    path = S.BING_CATALOG_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False)
    S._BING_CAT_MEM = None


def _item(sid, label="x"):
    return {"sid": sid, "label": label, "author": "", "thumb": "", "full": "", "w": 1920, "h": 1080}


class FakeStatus:
    def __init__(self):
        self.value = ""
        self.history = []

    def set(self, v):
        self.value = v
        self.history.append(v)


def make_app():
    """不建 Tk、不跑自启/托盘，只装配发现/搜索路径需要的状态。"""
    app = G.App.__new__(G.App)
    app.st = wp_settings.load_settings()
    app._tab = "mix"
    app._searching = False
    app._theme_chip = None
    app._search_q = ""
    app._search_page = 1
    app._src_filter = "all"
    app._search_src = "搜索"
    app._seen = []
    app.items = []
    app._last_items = []
    app.busy = False
    app._load_pending = False
    app._busy_lock = threading.Lock()
    app._data_lock = threading.Lock()
    app._load_seq = 0
    app.status_var = FakeStatus()
    app._ui_jobs = []

    def _ui(fn):
        app._ui_jobs.append(fn)

    def flush_ui():
        for _ in range(30):
            if not app._ui_jobs:
                break
            jobs = list(app._ui_jobs)
            app._ui_jobs.clear()
            for fn in jobs:
                fn()

    app._ui = _ui
    app.flush_ui = flush_ui
    app._show_grid_loading = lambda *_a, **_k: None
    app._render_calls = []

    def _render_grid(items, req=None):
        if req is not None and not app._load_req_ok(req):
            return
        if app._tab == "mix":
            items = app._visible_items(items)
        app._render_calls.append(list(items))
        with app._data_lock:
            app._last_items = list(items)
            app.items = list(items)

    app._render_grid = _render_grid
    app._append_card_calls = []

    def _append_cards(items, status_fn):
        items = app._visible_items(items)
        app._append_card_calls.append(list(items))
        with app._data_lock:
            cur = {it["sid"] for it in app._last_items}
            add = [it for it in items if it["sid"] not in cur]
            app._last_items = app._last_items + add
            app.items = app._last_items

    app._append_cards = _append_cards
    return app


def test_chinese_substring_and_english_boundary():
    _write_bing_catalog({
        "b1": {"sid": "b1", "date": "20260101", "id": "OHR.a",
               "label": "海上的灯塔", "cr": "海上的灯塔 (© a)", "w": 3840, "h": 2160},
        "b2": {"sid": "b2", "date": "20260102", "id": "OHR.b",
               "label": "Seals on ice", "cr": "Seals on ice (© b)", "w": 3840, "h": 2160},
        "b3": {"sid": "b3", "date": "20260103", "id": "OHR.c",
               "label": "Calm sea at dusk", "cr": "Calm sea at dusk (© c)", "w": 3840, "h": 2160},
        "b4": {"sid": "b4", "date": "20260104", "id": "OHR.d",
               "label": "Night sky", "cr": "Milky Way over hills (© d)", "w": 3840, "h": 2160},
        "b5": {"sid": "b5", "date": "20260105", "id": "OHR.e",
               "label": "星空下的湖", "cr": "星空下的湖 (© e)", "w": 3840, "h": 2160},
    })
    hits = [it["sid"] for it in S.bing_search_items("灯塔")]
    check("中文子串：灯塔命中海上的灯塔", "b1" in hits, hits)
    hits = [it["sid"] for it in S.bing_search_items("海上的灯塔")]
    check("中文全词：完整标题可命中", hits == ["b1"], hits)
    hits = [it["sid"] for it in S.bing_search_items("sea")]
    check("英文边界：sea 不命中 seals", "b2" not in hits, hits)
    check("英文边界：sea 命中 Calm sea", "b3" in hits, hits)
    ranked = [it["sid"] for it in S.bing_search_items("星空")]
    check("中文精确优先：星空原文排在英文扩展前",
          ranked and ranked[0] == "b5", ranked)


def test_hidden_sids_filtered():
    _save_src(hidden=["b1", "p9"])
    _write_bing_catalog({
        "b1": {"sid": "b1", "date": "20260101", "id": "OHR.a",
               "label": "海上的灯塔", "cr": "灯塔", "w": 3840, "h": 2160},
        "b2": {"sid": "b2", "date": "20260102", "id": "OHR.b",
               "label": "另一座灯塔", "cr": "灯塔", "w": 3840, "h": 2160},
    })
    hits = [it["sid"] for it in S.bing_search_items("灯塔")]
    check("隐藏 sid 不出现在 Bing 搜索", hits == ["b2"], hits)
    dropped = S.drop_hidden_items([_item("b1"), _item("b2"), _item("p9")])
    check("drop_hidden_items 去掉隐藏项", [it["sid"] for it in dropped] == ["b2"], dropped)
    _save_src(hidden=[])


def test_ordinary_search_respects_bing_switch_and_skips_translate():
    _save_src(on={"p": False, "b": False, "k": False, "x": False, "n": False, "l": False},
              keys={})
    check("无搜索源时 search_sources_available=False",
          S.search_sources_available() is False)
    check("无英文下游时 ordinary_search_needs_english=False",
          S.ordinary_search_needs_english() is False)

    called = {"translate": 0, "bing": 0}

    def boom_translate(q):
        called["translate"] += 1
        raise AssertionError("no english downstream, should not translate")

    def fake_bing(q):
        called["bing"] += 1
        return [_item("b9", "should-not-appear")]

    app = make_app()
    app._searching = True
    app._search_q = "灯塔"
    app._theme_chip = None
    orig_t = S.en_via_translate_api
    orig_b = S.bing_search_items
    S.en_via_translate_api = boom_translate
    S.bing_search_items = fake_bing
    try:
        req = app._bump_load_req()
        app._load_page(req)
        app.flush_ui()
    finally:
        S.en_via_translate_api = orig_t
        S.bing_search_items = orig_b
    check("关闭 Bing 后普通搜索不读归档", called["bing"] == 0, called)
    check("无英文下游不发翻译", called["translate"] == 0, called)
    check("无搜索源给出明确提示",
          any("没有可用于搜索的图源" in str(x) for x in app.status_var.history + [app.status_var.value]),
          app.status_var.history)

    _save_src(on={"p": True, "b": True, "k": True, "x": False, "n": False, "l": True})
    check("Bing 打开后搜索源可用", S.search_sources_available() is True)


def test_ordinary_search_does_not_append_random_sky():
    _save_src(on={"p": True, "b": True, "k": True, "x": False, "n": False, "l": True})
    app = make_app()
    app._searching = True
    app._src_filter = "all"
    app._last_items = [_item("b1")]
    sky_called = {"n": 0}

    def fake_sky(n=12, exclude=None):
        sky_called["n"] += 1
        return [_item("kRandom")]

    orig = S.skypixel_random_items
    S.skypixel_random_items = fake_sky
    try:
        req = app._snapshot_load_req()
        G.App._append_skypixel(app, app._last_items, req)
        app.flush_ui()
    finally:
        S.skypixel_random_items = orig
    check("普通搜索不夹随机 SkyPixel", sky_called["n"] == 0 and not app._append_card_calls,
          (sky_called, app._append_card_calls))


def test_skypixel_append_respects_switch_and_weight():
    app = make_app()
    app._searching = False
    app._src_filter = "all"
    app._last_items = [_item("p1")]
    sky_called = {"n": 0}

    def fake_sky(n=12, exclude=None):
        sky_called["n"] += 1
        return [_item("k1")]

    orig = S.skypixel_random_items
    S.skypixel_random_items = fake_sky
    try:
        _save_src(on={"p": True, "b": True, "k": False, "x": False, "n": False, "l": True})
        req = app._bump_load_req()
        G.App._append_skypixel(app, app._last_items, req)
        check("SkyPixel 关闭时补进不请求", sky_called["n"] == 0, sky_called)

        _save_src(on={"p": True, "b": True, "k": True, "x": False, "n": False, "l": True},
                  weights={"k": 0})
        G.App._append_skypixel(app, app._last_items, req)
        check("SkyPixel 权重 0 时补进不请求", sky_called["n"] == 0, sky_called)

        _save_src(on={"p": True, "b": True, "k": True, "x": False, "n": False, "l": True},
                  weights={"k": 8})
        G.App._append_skypixel(app, app._last_items, req)
        app.flush_ui()
        check("SkyPixel 打开且有权重时允许补进", sky_called["n"] == 1, sky_called)
        check("补进结果写入网格", app._append_card_calls and app._append_card_calls[-1][0]["sid"] == "k1",
              app._append_card_calls)
    finally:
        S.skypixel_random_items = orig
        _save_src(weights={})


def test_theme_fast_empty_still_runs_slow():
    _save_src(on={"p": False, "b": False, "k": True, "x": False, "n": False, "l": False})
    app = make_app()
    app._searching = True
    app._theme_chip = "海洋"
    app._search_q = "海"
    app._search_page = 1
    slow_started = {"n": 0}

    orig_theme = S.theme_search_items
    orig_slow = G.App._append_theme_slow

    def fake_theme(q, page=1, include_slow=True):
        return [], "空"

    def fake_append(q, page, base_items, req=None):
        slow_started["n"] += 1
        slow_started["base"] = list(base_items)
        slow_started["req"] = req

    S.theme_search_items = fake_theme
    app._append_theme_slow = fake_append
    try:
        req = app._bump_load_req()
        app._load_page(req)
        app.flush_ui()
    finally:
        S.theme_search_items = orig_theme
        app._append_theme_slow = orig_slow
    check("主题快源为空仍启动慢源", slow_started["n"] == 1, slow_started)
    check("慢源启动时 base_items 为空列表", slow_started.get("base") == [], slow_started)
    check("快源为空时不立刻整页判空",
          not any(call == [] for call in app._render_calls), app._render_calls)


def test_theme_slow_fills_empty_fast_page():
    _save_src(on={"p": False, "b": False, "k": True, "x": False, "n": False, "l": False})
    app = make_app()
    app._searching = True
    app._theme_chip = "海洋"
    app._search_q = "海"
    app._search_page = 1
    req = app._bump_load_req()
    orig_en = S._theme_en_query
    orig_slow = S.theme_slow_search
    S._theme_en_query = lambda q: "ocean"
    S.theme_slow_search = lambda en_q, page=1: ([_item("kSea")], "天镜 1")
    try:
        G.App._append_theme_slow(app, "海", 1, [], req)
        app.flush_ui()
    finally:
        S._theme_en_query = orig_en
        S.theme_slow_search = orig_slow
    check("快源为空时慢源结果整页落地",
          app._render_calls and app._render_calls[-1][0]["sid"] == "kSea",
          app._render_calls)


def test_only_skypixel_browse():
    _save_src(on={"p": False, "b": False, "k": True, "x": False, "n": False, "l": False})
    check("仅开 SkyPixel 时浏览仍有可用源", S.mix_browse_available() is True)
    app = make_app()
    app._searching = False
    app._src_filter = "all"
    orig_mix = S.mixed_pool
    orig_sky = S.skypixel_random_items
    S.mixed_pool = lambda exclude=None: []
    S.skypixel_random_items = lambda n=12, exclude=None: [_item("kOnly")]
    try:
        req = app._bump_load_req()
        app._load_page(req)
        app.flush_ui()
    finally:
        S.mixed_pool = orig_mix
        S.skypixel_random_items = orig_sky
    sids = [it["sid"] for call in app._render_calls for it in call]
    check("仅开 SkyPixel 浏览能单独出图", "kOnly" in sids, app._render_calls)


def test_no_source_browse_prompt():
    _save_src(on={"p": False, "b": False, "k": False, "x": False, "n": False, "l": False})
    check("全关后 mix_browse_available=False", S.mix_browse_available() is False)
    app = make_app()
    req = app._bump_load_req()
    app._load_page(req)
    app.flush_ui()
    text = " ".join(app.status_var.history + [app.status_var.value])
    check("无可用源有明确提示", "没有可用的图源" in text, text)


def test_stale_request_does_not_overwrite():
    app = make_app()
    app._searching = True
    app._search_q = "海洋"
    req1 = app._bump_load_req()
    app._search_q = "雪山"
    req2 = app._bump_load_req()
    # 模拟 UI 排队：旧请求的渲染任务晚到
    app._render_grid([_item("bOcean")], req=req1)
    check("过期搜索不得覆盖新搜索", app._render_calls == [], app._render_calls)
    app._render_grid([_item("bSnow")], req=req2)
    check("当前请求可以落地", app._last_items and app._last_items[0]["sid"] == "bSnow",
          app._last_items)

    app._tab = "gallery"
    app._searching = False
    app._bump_load_req()
    app._render_grid([_item("bLate")], req=req2)
    check("切到图库后过期发现结果不得回填",
          not any(it.get("sid") == "bLate" for call in app._render_calls for it in call),
          app._render_calls)

    # 首 sid 相同也不能靠猜：新请求换了关键词
    app._tab = "mix"
    app._searching = True
    app._search_q = "海"
    req_a = app._bump_load_req()
    app._last_items = [_item("same")]
    app._search_q = "山"
    req_b = app._bump_load_req()
    G.App._append_theme_slow  # keep name referenced
    app._append_cards = G.App._append_cards.__get__(app, G.App)
    # 直接走真实 _append_cards 需要更多 UI；这里只验证请求核对
    check("关键词变化后旧请求失效", app._load_req_ok(req_a) is False)
    check("新请求仍有效", app._load_req_ok(req_b) is True)


def test_ui_queue_delay_drops_stale_append():
    """后台结果先入队，UI 稍后才执行：期间发了新搜索，旧补进不得落地。"""
    _save_src(on={"p": True, "b": True, "k": True, "x": False, "n": False, "l": True},
              weights={"k": 8})
    app = make_app()
    app._searching = False
    app._src_filter = "all"
    app._last_items = [_item("p1")]
    req = app._bump_load_req()
    orig = S.skypixel_random_items
    S.skypixel_random_items = lambda n=12, exclude=None: [_item("kLate")]
    try:
        G.App._append_skypixel(app, app._last_items, req)
        # 任务已排队但尚未执行
        check("补进任务已进入 UI 队列", len(app._ui_jobs) == 1, len(app._ui_jobs))
        app._searching = True
        app._search_q = "雪山"
        app._bump_load_req()
        app.flush_ui()
    finally:
        S.skypixel_random_items = orig
    check("UI 排队延迟后过期补进不得落地", app._append_card_calls == [],
          app._append_card_calls)


def test_bing_archive_skipped_when_off():
    _save_src(on={"b": False, "p": True, "k": True, "l": True})
    called = {"window": 0, "update": 0, "rotator": 0}

    app = make_app()
    app._minimized_launch = False
    app.rotator = lambda: called.__setitem__("rotator", called["rotator"] + 1)
    app._wake_watch = lambda: None
    app._boot_wallpaper_guard = lambda: None
    app._theme_watch = lambda: None
    app._rearm_theme_watch = lambda: None

    orig_win = G.bing_api_window
    orig_upd = G.bing_archive_update
    G.bing_api_window = lambda n=8: called.__setitem__("window", called["window"] + 1) or []
    G.bing_archive_update = lambda recent: called.__setitem__("update", called["update"] + 1) or (0, 0)
    try:
        G.App._bing_archive_job(app)
        time.sleep(0.05)
    finally:
        G.bing_api_window = orig_win
        G.bing_archive_update = orig_upd
    check("关闭 Bing 时启动不拉归档窗口", called["window"] == 0, called)
    check("关闭 Bing 时启动不写归档", called["update"] == 0, called)
    check("关闭 Bing 时仍启动轮换线程入口", called["rotator"] == 1, called)


def test_discovery_module_snapshot_and_stale():
    req1 = D.snapshot_load_req({
        "id": 1, "searching": True, "theme": None, "tab": "mix",
        "src": "all", "page": 1, "q": "海洋"})
    req2 = D.snapshot_load_req({
        "id": 2, "searching": True, "theme": None, "tab": "mix",
        "src": "all", "page": 1, "q": "雪山"})
    check("无窗口快照记录关键词", req1["q"] == "海洋" and req1["mode"] == "search", req1)
    check("无窗口过期判断：旧请求失效", D.load_req_ok(req1, req2) is False)
    check("无窗口过期判断：当前请求有效", D.load_req_ok(req2, req2) is True)
    gallery = D.snapshot_load_req({
        "id": 3, "searching": False, "theme": None, "tab": "gallery",
        "src": "all", "page": 1, "q": ""})
    check("切到图库后旧发现请求失效", D.load_req_ok(req2, gallery) is False)


def test_discovery_module_key_weight_and_dedupe():
    _save_src(on={"p": False, "b": False, "k": False, "x": True, "n": True, "l": False},
              weights={"x": 0, "n": 12},
              keys={"x": {"key": "xk"}, "n": {"key": "nk"}})
    called = []

    def fake_search(prefix, query="", n=12, page=1):
        called.append((prefix, n))
        return [_item(prefix + "1")]

    orig = S.source_search
    S.source_search = fake_search
    try:
        srcs = D.key_search_sources()
        check("KEY 源按各自权重过滤，权重 0 的 x 不入列",
              [s["prefix"] for s, _w in srcs] == ["n"], srcs)
        got = D.fetch_ordinary_search("ocean", page=1)
        check("普通搜索不抓权重 0 的 KEY 源",
              called == [("n", 12)], called)
        check("普通搜索徽标只含真实出图源",
              "Unsplash" in (got.get("search_src") or "")
              and "Pexels" not in (got.get("search_src") or ""),
              got.get("search_src"))
    finally:
        S.source_search = orig
        _save_src(weights={}, keys={})

    merged = D.merge_append([_item("a"), _item("b")], [_item("b"), _item("c")])
    check("慢源去重合并保留先出现条目",
          [it["sid"] for it in merged] == ["a", "b", "c"], merged)


def test_discovery_module_chinese_search_plan():
    _save_src(on={"p": False, "b": True, "k": False, "x": False, "n": False, "l": False},
              keys={})
    _write_bing_catalog({
        "b1": {"sid": "b1", "date": "20260101", "id": "OHR.a",
               "label": "海上的灯塔", "cr": "海上的灯塔 (© a)", "w": 3840, "h": 2160},
    })
    req = D.snapshot_load_req({
        "id": 1, "searching": True, "theme": None, "tab": "mix",
        "src": "all", "page": 1, "q": "灯塔"})
    plan = D.plan_page_load(req)
    check("无窗口普通搜索计划命中中文子串",
          plan.get("kind") == "search" and plan.get("items")
          and plan["items"][0]["sid"] == "b1", plan)


def test_load_page_releases_busy_when_placeholder_fails():
    app = make_app()
    app._show_grid_loading = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("skel boom"))
    req = app._bump_load_req()
    app._load_page(req)
    app.flush_ui()
    check("加载占位异常后 busy 必须释放", app.busy is False, app.busy)


def test_search_src_not_written_before_ui_commit():
    _save_src(on={"p": False, "b": True, "k": False, "x": False, "n": False, "l": False})
    _write_bing_catalog({
        "b1": {"sid": "b1", "date": "20260101", "id": "OHR.a",
               "label": "海上的灯塔", "cr": "灯塔", "w": 3840, "h": 2160},
    })
    app = make_app()
    app._searching = True
    app._search_q = "灯塔"
    app._search_src = "搜索"
    req = app._bump_load_req()
    app._load_page(req)
    check("后台取数后、UI 提交前不改 _search_src", app._search_src == "搜索", app._search_src)
    app._search_q = "雪山"
    app._bump_load_req()
    app.flush_ui()
    check("过期搜索提交不得改写 _search_src", app._search_src == "搜索", app._search_src)


def test_single_source_fetched_once_and_stale_skeleton_keeps_gallery():
    """复核：单源只抓一次；切图库后旧骨架/提交不得清空图库或写入 _seen。"""
    app = make_app()
    app._tab = "mix"
    app._src_filter = "b"
    app._searching = False
    jobs = app._ui_jobs
    app._ui = jobs.append
    app._show_grid_loading = G.App._show_grid_loading.__get__(app, G.App)
    skel = {"n": 0}
    app._stop_skeleton = lambda: None
    app.anim = Mock()
    app._release_all_cards = lambda: None
    app._paint_skeleton = lambda: skel.__setitem__("n", skel["n"] + 1)
    app._card_gen = 0

    fetch = Mock(return_value={"items": [{"sid": "b1"}], "status": "test"})
    orig = D.fetch_single_source
    D.fetch_single_source = fetch
    try:
        req = app._bump_load_req()
        app._load_page(req)
        check("单源入口只抓一次", fetch.call_count == 1, fetch.call_count)
        check("UI 提交前不把未展示图标进 _seen", "b1" not in app._seen, app._seen)

        app._tab = "gallery"
        app._last_items = app.items = [{"sid": "l3"}]
        app._bump_load_req()
        for job in list(jobs):
            job()
        jobs.clear()
    finally:
        D.fetch_single_source = orig

    check("过期骨架不得清空图库",
          app._last_items == [{"sid": "l3"}] and app.items == [{"sid": "l3"}],
          (app._last_items, app.items))
    check("过期骨架不得重画", skel["n"] == 0, skel)
    check("过期任务不得把未看过的图标进 _seen", "b1" not in app._seen, app._seen)


def test_load_req_ok_compares_theme_value():
    a = D.snapshot_load_req({
        "id": 4, "searching": True, "theme": "山岳", "tab": "mix",
        "src": "山岳", "page": 1, "q": "山"})
    b = D.snapshot_load_req({
        "id": 4, "searching": True, "theme": "海洋", "tab": "mix",
        "src": "山岳", "page": 1, "q": "山"})
    check("load_req_ok 比较主题值本身", D.load_req_ok(a, b) is False)
    check("主题相同则请求仍有效", D.load_req_ok(a, a) is True)


def test_visible_items_uses_memory_hidden_sids():
    app = make_app()
    app.st["hidden_sids"] = ["b1"]
    got = app._visible_items([_item("b1"), _item("b2")])
    check("主线程按内存 hidden_sids 过滤",
          [it["sid"] for it in got] == ["b2"], got)
    bare = G.App.__new__(G.App)
    got2 = bare._visible_items([_item("p1")])
    check("无 st 测试桩仍可过滤/回退",
          [it["sid"] for it in got2] == ["p1"], got2)


class FakeQ:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def _wire_search_ui(app, query=""):
    app.q_var = FakeQ(query)
    app._ph_active = False
    app._ph_off = lambda: None
    app._ph_on = lambda: None
    app._apply_tab_chrome = lambda *_a, **_k: None
    app._paint_chips = lambda: None
    app.save = lambda: True
    app._spawn_calls = []
    app._spawn_load_page = lambda req=None: app._spawn_calls.append(req)
    app.CHIP_QUERY = G.App.CHIP_QUERY
    app.Q_PLACEHOLDER = G.App.Q_PLACEHOLDER
    app.st["search_history"] = []
    return app


def test_bing_ordinary_search_pages_by_36():
    _save_src(on={"p": False, "b": True, "k": False, "x": False, "n": False, "l": False},
              keys={})
    hits = [_item(f"b{i}") for i in range(78)]
    orig = S.bing_search_items
    S.bing_search_items = lambda q: list(hits)
    try:
        p1 = D.fetch_ordinary_search("海", page=1)
        p2 = D.fetch_ordinary_search("海", page=2)
        p3 = D.fetch_ordinary_search("海", page=3)
        p4 = D.fetch_ordinary_search("海", page=4)
    finally:
        S.bing_search_items = orig
    check("Bing 78 命中第 1 页 36 张", len(p1["items"]) == 36, len(p1["items"]))
    check("Bing 78 命中第 2 页 36 张", len(p2["items"]) == 36, len(p2["items"]))
    check("Bing 78 命中第 3 页 6 张", len(p3["items"]) == 6, len(p3["items"]))
    check("Bing 第 4 页耗尽", p4["items"] == [], p4["items"])
    check("Bing 分页不混随机图",
          [it["sid"] for it in p2["items"]] == [f"b{i}" for i in range(36, 72)],
          [it["sid"] for it in p2["items"][:3]])


def test_key_search_keeps_page_argument():
    _save_src(on={"p": False, "b": False, "k": False, "x": False, "n": True, "l": False},
              keys={"n": {"key": "nk"}}, weights={"n": 12})
    seen = []

    def fake_search(prefix, query="", n=12, page=1):
        seen.append((prefix, page, n))
        return [_item("n1")]

    orig = S.source_search
    S.source_search = fake_search
    try:
        D.fetch_ordinary_search("ocean", page=3)
    finally:
        S.source_search = orig
        _save_src(weights={}, keys={})
    check("KEY 翻页参数保持不变", seen == [("n", 3, 12)], seen)


def test_theme_chip_single_load_without_history():
    app = _wire_search_ui(make_app(), "")
    app._tab = "gallery"
    switched = {"n": 0}
    app.switch_tab = lambda key: switched.__setitem__("n", switched["n"] + 1)
    G.App._chip_search(app, "山岳")
    check("主题 chip 不先 switch_tab 抢跑", switched["n"] == 0, switched)
    check("主题 chip 只发起一次加载", len(app._spawn_calls) == 1, app._spawn_calls)
    check("主题 chip 不写手输历史", app.st.get("search_history") == [],
          app.st.get("search_history"))
    check("主题 chip 进入主题搜索",
          app._searching is True and app._theme_chip == "山岳" and app._search_q == "山",
          (app._searching, app._theme_chip, app._search_q))
    check("主题 chip 高亮为山岳", app._src_filter == "山岳", app._src_filter)


def test_sidebar_mix_resets_theme_search_state():
    app = _wire_search_ui(make_app(), "山")
    app._tab = "mix"
    app._searching = True
    app._theme_chip = "山岳"
    app._src_filter = "山岳"
    app._search_q = "山"
    app._search_page = 3
    app._show_gallery = lambda **_k: None
    chrome = {"n": 0}
    app._apply_tab_chrome = lambda *_a, **_k: chrome.__setitem__("n", chrome["n"] + 1)
    G.App.switch_tab(app, "mix")
    check("侧栏重选全部只布局一次", chrome["n"] == 1, chrome)
    check("侧栏重选全部退出搜索", app._searching is False)
    check("侧栏重选全部清掉主题", app._theme_chip is None)
    check("侧栏重选全部复位分页", app._search_page == 1)
    check("侧栏重选全部高亮回到 all", app._src_filter == "all")
    check("侧栏重选全部回到融合加载", len(app._spawn_calls) == 1, app._spawn_calls)


def test_blank_or_placeholder_search_does_nothing():
    app = _wire_search_ui(make_app(), "")
    G.App.do_search(app, None)
    check("空词不发搜索请求", app._spawn_calls == [] and app._searching is False,
          (app._spawn_calls, app._searching))
    app.q_var.set(app.Q_PLACEHOLDER)
    app._ph_active = True
    G.App.do_search(app, None)
    check("占位符不发搜索请求", app._spawn_calls == [] and app._searching is False,
          (app._spawn_calls, app._searching))
    app._ph_active = False
    app.q_var.set("海岸")
    G.App.do_search(app, None)
    check("正常关键词仍搜索", app._searching is True and len(app._spawn_calls) == 1,
          (app._searching, app._spawn_calls))
    check("手输词写入历史", app.st.get("search_history") == ["海岸"],
          app.st.get("search_history"))
    app._theme_chip = None
    app._src_filter = "山岳"
    app._searching = False
    app.q_var.set("snow")
    G.App.do_search(app, None)
    check("手输普通搜索清掉主题 chip 残留高亮",
          app._theme_chip is None and app._src_filter == "all",
          (app._theme_chip, app._src_filter))


def test_helpers_and_compat_strings():
    check("english_word_hit 保留边界", S.english_word_hit("seals on ice", "sea") is False)
    check("english_word_hit 命中独立单词", S.english_word_hit("calm sea", "sea") is True)
    check("query_has_cjk 识别中文", S.query_has_cjk("灯塔") and not S.query_has_cjk("sea"))
    dsrc = open(os.path.join(_SRC, "wp_discovery.py"), encoding="utf-8").read()
    usrc = open(os.path.join(_SRC, "wallpaper_picker_gui.py"), encoding="utf-8").read()
    check("兼容：搜索徽标仍逐源统计", "srcs.append" in dsrc and "search_src" in dsrc)
    check("兼容：空结果提示仍在", "暂无结果，换个词或点「换一批」" in (dsrc + usrc))


def test_snapshot_cache_avoids_repeated_disk_reads():
    """2.16：单次页面加载/混池浏览期间，settings.json 底层读盘次数 <= 1。"""
    _save_src(on={"p": True, "b": True, "k": False, "x": False, "n": False, "l": True},
              weights={"p": 6, "b": 6}, hidden=["b_hide"], keys={})
    _write_bing_catalog({
        "b1": {"sid": "b1", "date": "20260101", "id": "OHR.a",
               "label": "海上的灯塔", "cr": "海上的灯塔 (© a)", "w": 3840, "h": 2160},
        "b2": {"sid": "b2", "date": "20260102", "id": "OHR.b",
               "label": "Calm sea", "cr": "Calm sea (© b)", "w": 3840, "h": 2160},
    })
    reads = {"n": 0}
    orig_read = wp_settings._read_settings_json
    orig_pic = S.picsum_discover

    def counted_read(path):
        reads["n"] += 1
        return orig_read(path)

    # 模拟冷缓存：先清空进程内快照
    wp_settings._SNAPSHOT_CACHE = None
    wp_settings._SNAPSHOT_KEY = None
    wp_settings._read_settings_json = counted_read
    S.picsum_discover = lambda n=36, exclude=None: [_item("p1"), _item("p2")]
    try:
        req = D.snapshot_load_req({
            "id": 10, "searching": False, "theme": None, "tab": "mix",
            "src": "all", "page": 1, "q": ""})
        plan = D.plan_page_load(req)
        browse = D.fetch_mix_browse(seen=[])
        first_reads = reads["n"]
        # 缓存已热，再次完整加载应零读盘
        D.plan_page_load(req)
        second_reads = reads["n"] - first_reads
    finally:
        wp_settings._read_settings_json = orig_read
        S.picsum_discover = orig_pic
        _save_src(weights={}, hidden=[])
    check("单次 plan_page_load + fetch_mix_browse 读盘次数 <= 1",
          first_reads <= 1 and bool(plan.get("items")) and bool(browse.get("items")),
          (first_reads, len(plan.get("items") or []), len(browse.get("items") or [])))
    check("热缓存后再次 plan_page_load 零读盘", second_reads == 0, second_reads)


def test_snapshot_read_preserves_corrupt_recovery_state():
    """2.16：双档损坏并武装恢复后，只读快照查询不得破坏恢复武装状态。"""
    import shutil
    iso = tempfile.mkdtemp(prefix="wp_disc_corrupt_")
    orig_sf = wp_settings.SETTINGS_FILE
    orig_bf = wp_settings.BACKUP_FILE
    saved_flags = (
        wp_settings._SAVE_BLOCKED,
        wp_settings._CORRUPT_HOLD,
        wp_settings._CORRUPT_PRESERVED,
        wp_settings._RECOVERY_ARMED,
        wp_settings._MAIN_CORRUPT,
        wp_settings._LOAD_SOURCE,
        list(wp_settings._PRESERVED_COPIES),
    )
    try:
        wp_settings.SETTINGS_FILE = os.path.join(iso, "settings.json")
        wp_settings.BACKUP_FILE = wp_settings.SETTINGS_FILE + ".bak"
        wp_settings._SAVE_BLOCKED = False
        wp_settings._CORRUPT_HOLD = False
        wp_settings._CORRUPT_PRESERVED = False
        wp_settings._RECOVERY_ARMED = False
        wp_settings._MAIN_CORRUPT = False
        wp_settings._PRESERVED_COPIES = []
        wp_settings._SNAPSHOT_CACHE = None
        wp_settings._SNAPSHOT_KEY = None

        with open(wp_settings.SETTINGS_FILE, "w", encoding="utf-8") as f:
            f.write("{corrupt_main!!!")
        with open(wp_settings.BACKUP_FILE, "w", encoding="utf-8") as f:
            f.write("[[[corrupt_bak")

        wp_settings.load_settings()
        check("双档损坏后 _CORRUPT_HOLD 置位", wp_settings._CORRUPT_HOLD is True)
        armed = wp_settings.allow_settings_write_after_backup()
        check("武装恢复成功", armed is True and wp_settings._RECOVERY_ARMED is True)

        # 模拟后台线程高频只读查询
        _ = S.source_on("b")
        _ = S.source_weight("b", 14)
        _ = S.hidden_sid_set()
        _ = S._source_key("x")

        check("只读快照查询不破坏 _CORRUPT_HOLD / _RECOVERY_ARMED / _LOAD_SOURCE",
              wp_settings._CORRUPT_HOLD is True
              and wp_settings._RECOVERY_ARMED is True
              and wp_settings._LOAD_SOURCE == "corrupt",
              (wp_settings._CORRUPT_HOLD, wp_settings._RECOVERY_ARMED, wp_settings._LOAD_SOURCE))

        ok = wp_settings.save_settings({"favorites": ["p1"], "interval_min": 30}, recover=True)
        check("只读查询后 save_settings(recover=True) 仍能正常恢复",
              ok is True and wp_settings.load_settings().get("favorites") == ["p1"],
              ok)
    finally:
        wp_settings.SETTINGS_FILE = orig_sf
        wp_settings.BACKUP_FILE = orig_bf
        (wp_settings._SAVE_BLOCKED,
         wp_settings._CORRUPT_HOLD,
         wp_settings._CORRUPT_PRESERVED,
         wp_settings._RECOVERY_ARMED,
         wp_settings._MAIN_CORRUPT,
         wp_settings._LOAD_SOURCE,
         wp_settings._PRESERVED_COPIES) = saved_flags
        wp_settings._SNAPSHOT_CACHE = None
        wp_settings._SNAPSHOT_KEY = None
        shutil.rmtree(iso, ignore_errors=True)


def test_snapshot_cache_invalidates_on_external_overwrite():
    """2.16：外部直接覆写 SETTINGS_FILE 后，source_on 等立即读到新值（不粘滞）。"""
    _save_src(on={"p": True, "b": True}, hidden=[])
    check("覆写前 source_on('b') 为 True", S.source_on("b") is True)
    payload = {
        "source_on": {"p": True, "b": False},
        "hidden_sids": ["b99"],
        "interval_min": 45,
        "_pad": "external_overwrite_marker_for_size_change",
    }
    with open(wp_settings.SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    # 显式推进 mtime 避免极少数文件系统时间粒度相同
    st = os.stat(wp_settings.SETTINGS_FILE)
    os.utime(wp_settings.SETTINGS_FILE, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    check("外部覆写后 source_on('b') 立即变为 False", S.source_on("b") is False)
    check("外部覆写后 hidden_sid_set 立即包含 b99", "b99" in S.hidden_sid_set())
    _save_src(on={"p": True, "b": True}, hidden=[])


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    print(f"== 收集到 {len(tests)} 个发现/搜索测试\n")
    for t in tests:
        try:
            t()
        except Exception as e:
            check(t.__name__ + " 未抛异常", False, repr(e))
    print()
    if FAILS:
        print(f"RESULT: {len(FAILS)} FAIL -> {FAILS}")
        sys.exit(1)
    print("RESULT: ALL PASS")
