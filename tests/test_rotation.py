# -*- coding: utf-8 -*-
"""wp_rotation.choose_item 行为测试。

跑法：python tests/test_rotation.py
导入项目模块前必须把 WP_DATA_DIR / APPDATA 指到临时目录。
图源抓取打桩；wp_library 按用例替换约定函数。导入失败必须直接报错。
不换桌面、不改自启、不碰真实用户数据、不发真实网络请求。
"""
import os
import sys
import tempfile
import traceback

# ---- 必须在任何项目模块 import 之前 ----
_TMP = tempfile.mkdtemp(prefix="wp_rot_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_rot_appdata_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

import wp_net as _wp_net_boot  # noqa: E402


def _blocked_http(url, *a, **k):
    raise RuntimeError("test blocked network: %s" % url)


_wp_net_boot.http_get = _blocked_http

import wp_library  # noqa: E402
import wp_rotation as R  # noqa: E402
import wp_sources as ws  # noqa: E402
import wp_source_pexels  # noqa: E402,F401
import wp_source_unsplash  # noqa: E402,F401

ws.http_get = _blocked_http

FAILS = []
PASSES = []


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("PASS  " + name)
    else:
        FAILS.append(name)
        print("FAIL  " + name + (("  " + detail) if detail else ""))


def _item(sid, **kw):
    d = {"sid": sid, "label": sid, "full": kw.pop("full", "https://example.test/" + sid),
         "thumb": "", "author": "", "w": 1920, "h": 1080}
    d.update(kw)
    return d


class Harness:
    """替换注册表行为函数，记录每个源被请求的次数。"""

    def __init__(self):
        self.calls = []
        self.payloads = {}
        self.page_payloads = {}
        self.fail = set()
        self.empty = set()
        self._orig = {}
        self._install()

    def _install(self):
        for prefix, src in list(ws.SOURCES.items()):
            self._orig[prefix] = {
                "search_fn": src.get("search_fn"),
                "random_fn": src.get("random_fn"),
                "enabled": src.get("enabled"),
                "status_fn": src.get("status_fn"),
            }
            src["search_fn"] = self._make_search(prefix)
            src["random_fn"] = self._make_random(prefix)
            src["enabled"] = (lambda p=prefix: True)
            src["status_fn"] = (lambda: "就绪")
        self._orig_status = ws.source_status
        ws.source_status = lambda prefix: "就绪"
        self._orig_theme_en = ws._theme_en_query
        ws._theme_en_query = lambda q: q
        self._orig_http = _wp_net_boot.http_get
        _wp_net_boot.http_get = _blocked_http
        ws.http_get = _blocked_http

    def restore(self):
        for prefix, saved in self._orig.items():
            src = ws.SOURCES.get(prefix)
            if src:
                src.update(saved)
        ws.source_status = self._orig_status
        ws._theme_en_query = self._orig_theme_en
        _wp_net_boot.http_get = self._orig_http
        ws.http_get = self._orig_http

    def _record(self, prefix, kind, query=None, page=None):
        self.calls.append((prefix, kind, query, page))

    def _make_search(self, prefix):
        def search(query="", n=12, page=1):
            self._record(prefix, "search", query, page)
            if prefix in self.fail:
                raise RuntimeError("stub fail " + prefix)
            if prefix in self.empty:
                return []
            pages = self.page_payloads.get(prefix)
            if isinstance(pages, dict):
                items = pages.get(page, [])
            else:
                items = self.payloads.get(prefix)
                if items is None:
                    items = [_item(prefix + "search1"), _item(prefix + "search2")]
            return [dict(x) for x in items]
        if prefix == "b":
            def bing_search(query):
                return search(query, page=1)
            return bing_search
        return search

    def _make_random(self, prefix):
        def rnd(n=12, exclude=None):
            self._record(prefix, "random", None)
            if prefix in self.fail:
                raise RuntimeError("stub fail " + prefix)
            if prefix in self.empty:
                return []
            items = self.payloads.get(prefix)
            if items is None:
                items = [_item(prefix + "rand1"), _item(prefix + "rand2")]
            exclude = set(exclude or [])
            out = [dict(x) for x in items if x.get("sid") not in exclude]
            return out or [dict(x) for x in items]
        return rnd

    def requested(self):
        return [c[0] for c in self.calls]

    def search_pages(self, prefix=None):
        out = []
        for c in self.calls:
            if c[1] != "search":
                continue
            if prefix is not None and c[0] != prefix:
                continue
            out.append(c[3])
        return out


class LibraryPatch:
    """按用例替换 wp_library 约定函数，结束后还原。"""

    def __init__(self, fav_items=None, scan_items=None, scan_fn=None, filter_fn=None):
        self.fav_items = fav_items
        self.scan_items = scan_items
        self.scan_fn = scan_fn
        self.filter_fn = filter_fn
        self._saved = {}

    def __enter__(self):
        self._saved = {
            "favorite_items": wp_library.favorite_items,
            "scan_library": wp_library.scan_library,
            "filter_items": wp_library.filter_items,
        }
        if self.fav_items is not None:
            wp_library.favorite_items = lambda st: [dict(x) for x in self.fav_items]
        if self.scan_fn is not None:
            wp_library.scan_library = self.scan_fn
        elif self.scan_items is not None:
            wp_library.scan_library = lambda directory: [dict(x) for x in self.scan_items]
        if self.filter_fn is not None:
            wp_library.filter_items = self.filter_fn
        return self

    def __exit__(self, exc_type, exc, tb):
        wp_library.favorite_items = self._saved["favorite_items"]
        wp_library.scan_library = self._saved["scan_library"]
        wp_library.filter_items = self._saved["filter_items"]
        return False


def _base_st(**kw):
    st = {
        "rotation_mode": "online",
        "source_on": {"p": True, "b": True, "k": True, "x": True, "n": True, "l": True},
        "source_weights": {"p": 1, "b": 1, "k": 1, "x": 1, "n": 1},
        "sources": {"x": {"key": "px-test"}, "n": {"key": "us-test"}},
        "favorites": [],
        "fav_meta": {},
        "hidden_sids": [],
        "wall_history": [],
        "seen": [],
        "theme_sched_on": False,
        "theme_sched_rules": [],
        "local_dir": "",
    }
    st.update(kw)
    return st


def test_modes_and_errors():
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        h.payloads = {
            "p": [_item("p10"), _item("p11")],
            "b": [_item("b20260101"), _item("b20260102")],
            "k": [_item("kslugone"), _item("kslugtwo")],
            "x": [_item("x100"), _item("x101")],
            "n": [_item("nAbc"), _item("nDef")],
        }
        st = _base_st()
        it = R.choose_item(st, wall, mode="online")
        check("R1 online 返回带 sid 的 item", isinstance(it, dict) and it.get("sid"),
              repr(it))
        check("R1b online 只请求了一个源", len(set(h.requested())) == 1,
              "calls=%s" % h.calls)

        fav = [_item("p88", full=os.path.join(wall, "fav.jpg"), _src="fav")]
        with LibraryPatch(fav_items=fav):
            stf = _base_st(rotation_mode="favorites", favorites=["p88"],
                           fav_meta={"p88": {"label": "fav", "full": "https://x/p88"}})
            itf = R.choose_item(stf, wall, mode="favorites")
            check("R2 favorites 走独立收藏池", itf.get("sid") == "p88", repr(itf))
            before = list(h.calls)
            R.choose_item(stf, wall, mode="favorites")
            check("R2b favorites 不请求在线源", h.calls == before, "calls=%s" % h.calls)

        local_dir = tempfile.mkdtemp(prefix="wp_rot_local_")
        lp = os.path.join(local_dir, "mine.jpg")
        with open(lp, "wb") as f:
            f.write(b"\xff\xd8" + b"x" * 12000)
        with LibraryPatch(scan_items=[_item("labc1234567", full=lp, _src="mine")]):
            stl = _base_st(local_dir=local_dir)
            itl = R.choose_item(stl, wall, mode="local")
            check("R3 local 返回本地图",
                  itl.get("sid") == "labc1234567" and itl.get("full") == lp, repr(itl))
            check("R3b local 不请求在线源", h.calls == before, "calls=%s" % h.calls)

            stl_off = _base_st(local_dir=local_dir, source_on={"l": False, "p": True})
            try:
                R.choose_item(stl_off, wall, mode="local")
                check("R3c 本地开关关闭应失败", False)
            except ValueError as e:
                check("R3c 本地开关关闭抛中文 ValueError", "本地" in str(e), str(e))

        with LibraryPatch(fav_items=[]):
            h.calls.clear()
            itm = R.choose_item(_base_st(favorites=[]), wall, mode="mixed")
            check("R4 mixed 收藏空回落在线", bool(itm.get("sid")), repr(itm))
            check("R4b mixed 回落在线时仍只打一个源", len(set(h.requested())) == 1,
                  "calls=%s" % h.calls)

        with LibraryPatch(fav_items=[_item("b20251212", _src="fav")]):
            h.calls.clear()
            stm2 = _base_st(
                favorites=["b20251212"],
                source_on={"p": False, "b": False, "k": False, "x": False, "n": False,
                           "l": True},
            )
            itm2 = R.choose_item(stm2, wall, mode="mixed")
            check("R4c mixed 在线不可用回落收藏", itm2.get("sid") == "b20251212", repr(itm2))
            check("R4d mixed 回落收藏时不请求在线源", h.calls == [], "calls=%s" % h.calls)

        with LibraryPatch(fav_items=[_item("pfavmix", _src="fav")]):
            saw_fav_only = 0
            saw_online = 0
            stm3 = _base_st(favorites=["pfavmix"])
            for _ in range(24):
                h.calls.clear()
                itx = R.choose_item(stm3, wall, mode="mixed")
                if itx.get("sid") == "pfavmix":
                    saw_fav_only += 1
                    if h.calls:
                        check("R4e mixed 抽中收藏时仍请求了在线源", False,
                              "calls=%s" % h.calls)
                        break
                else:
                    saw_online += 1
            else:
                check("R4e mixed 两池都有时能抽到收藏且不抓网", saw_fav_only >= 1,
                      "fav=%s online=%s" % (saw_fav_only, saw_online))
                check("R4f mixed 两池都有时也能抽到在线", saw_online >= 1,
                      "fav=%s online=%s" % (saw_fav_only, saw_online))

        h.calls.clear()
        sts = _base_st(theme_sched_on=True, rotation_mode="schedule")
        its = R.choose_item(sts, wall, mode="schedule", query="星空")
        check("R5 schedule 用上层 query 取图", bool(its.get("sid")), repr(its))
        check("R5b schedule 主题路径只打一个源", len(set(h.requested())) == 1,
              "calls=%s" % h.calls)
        check("R5c schedule 把匹配词传给源",
              any(c[1] == "search" and c[2] == "星空" for c in h.calls),
              "calls=%s" % h.calls)
        check("R5d 主题选图不请求 Picsum", "p" not in h.requested(),
              "calls=%s" % h.calls)

        h.calls.clear()
        old_match = R.match_schedule
        R.match_schedule = lambda st, hour=None: (None, "")
        try:
            itu = R.choose_item(_base_st(), wall, mode="schedule")
            check("R5e 时段未命中回落在线池", bool(itu.get("sid")), repr(itu))
            check("R5f 未命中走 random 而非 search",
                  h.calls and all(c[1] == "random" for c in h.calls),
                  "calls=%s" % h.calls)
        finally:
            R.match_schedule = old_match
    finally:
        h.restore()


def test_switches_weights_keys_ready():
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        h.payloads = {p: [_item(p + "ok1"), _item(p + "ok2")] for p in "pbkxn"}

        st = _base_st(source_on={"p": False, "b": False, "k": False, "x": False, "n": False})
        try:
            R.choose_item(st, wall, mode="online")
            check("R6 在线全关应失败", False)
        except ValueError as e:
            check("R6 在线全关抛中文 ValueError", "关闭" in str(e) or "没有" in str(e), str(e))
        check("R6b 全关不请求任何源", h.calls == [], "calls=%s" % h.calls)

        h.calls.clear()
        st = _base_st(source_on={"p": False, "b": True, "k": False, "x": False, "n": False})
        it = R.choose_item(st, wall, mode="online")
        check("R7 只开 Bing 时取到 Bing 图", str(it.get("sid", "")).startswith("b"), repr(it))
        check("R7b 禁用源一次都没请求", set(h.requested()) == {"b"}, "calls=%s" % h.calls)

        h.calls.clear()
        st = _base_st(source_weights={"p": 0, "b": 0, "k": 0, "x": 0, "n": 0})
        try:
            R.choose_item(st, wall, mode="online")
            check("R8 全零权重应失败", False)
        except ValueError as e:
            check("R8 全零权重抛中文 ValueError", "权重" in str(e) or "没有" in str(e), str(e))
        check("R8b 零权重源不被请求", h.calls == [], "calls=%s" % h.calls)

        h.calls.clear()
        st = _base_st(source_weights={"p": 0, "b": 5, "k": 0, "x": 0, "n": 0})
        it = R.choose_item(st, wall, mode="online")
        check("R8c 仅 Bing 非零权重", str(it.get("sid", "")).startswith("b"), repr(it))
        check("R8d 零权重的 p/k/x/n 未请求", set(h.requested()) == {"b"},
              "calls=%s" % h.calls)

        h.calls.clear()
        st = _base_st(
            source_on={"p": False, "b": False, "k": False, "x": True, "n": True},
            sources={"x": {"key": ""}, "n": {"key": ""}},
        )
        try:
            R.choose_item(st, wall, mode="online")
            check("R9 未配 KEY 应失败", False)
        except ValueError as e:
            check("R9 未配 KEY 抛中文 ValueError", "KEY" in str(e) or "没有" in str(e), str(e))
        check("R9b 未配 KEY 不请求 x/n", h.calls == [], "calls=%s" % h.calls)

        h.calls.clear()
        ws.source_status = lambda prefix: ("冷却中" if prefix == "p" else "就绪")
        st = _base_st(source_on={"p": True, "b": True, "k": False, "x": False, "n": False})
        it = R.choose_item(st, wall, mode="online")
        check("R10 冷却中的 Picsum 被跳过", str(it.get("sid", "")).startswith("b"), repr(it))
        check("R10b 冷却源未被请求", "p" not in h.requested() and "b" in h.requested(),
              "calls=%s" % h.calls)
        ws.source_status = lambda prefix: "就绪"

        h.fail = {"p"}
        st = _base_st(source_on={"p": True, "b": True, "k": False, "x": False, "n": False},
                      source_weights={"p": 100, "b": 1, "k": 0, "x": 0, "n": 0})
        ok = 0
        saw_fallback = 0
        for _ in range(12):
            h.calls.clear()
            it = R.choose_item(st, wall, mode="online")
            req = h.requested()
            if it.get("sid"):
                ok += 1
            if req and req[0] == "p" and "b" in req:
                saw_fallback += 1
            if len(set(req)) > 2:
                check("R11 单次选择请求源数量异常", False, "calls=%s" % h.calls)
                break
        check("R11 首选失败可回落到同池其他源", ok == 12, "ok=%s" % ok)
        check("R11b 至少出现过失败后改试另一源", saw_fallback >= 1,
              "saw_fallback=%s" % saw_fallback)
        h.fail = set()
    finally:
        h.restore()


def test_hidden_history_sid():
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        h.payloads = {"b": [_item("bkeep"), _item("bhide"), _item("blast")]}
        st = _base_st(
            source_on={"p": False, "b": True, "k": False, "x": False, "n": False},
            hidden_sids=["bhide"],
            wall_history=[{"sid": "blast", "path": "x", "label": "old"}],
        )
        seen = set()
        for _ in range(20):
            it = R.choose_item(st, wall, mode="online")
            seen.add(it.get("sid"))
        check("R12 隐藏 sid 不会被选出", "bhide" not in seen, "seen=%s" % seen)
        check("R12b 有替代时避开历史上紧邻的 sid", "blast" not in seen, "seen=%s" % seen)
        check("R12c 仍能选出未隐藏项", "bkeep" in seen, "seen=%s" % seen)

        h.payloads = {"b": [_item("bonly")]}
        st2 = _base_st(
            source_on={"p": False, "b": True, "k": False, "x": False, "n": False},
            wall_history=[{"sid": "bonly"}],
        )
        it = R.choose_item(st2, wall, mode="online")
        check("R12d 池中只剩上一张时仍返回该 sid", it.get("sid") == "bonly", repr(it))

        seen_filter = []

        def _filter(items, st, tag=""):
            seen_filter.append(True)
            return [it for it in items if it.get("sid") != "bkeep"]

        h.payloads = {"b": [_item("bkeep"), _item("bother")]}
        with LibraryPatch(filter_fn=_filter):
            it = R.choose_item(
                _base_st(source_on={"p": False, "b": True, "k": False, "x": False, "n": False}),
                wall, mode="online")
            check("R12e 过滤只走 wp_library.filter_items",
                  seen_filter and it.get("sid") == "bother", repr(it))
    finally:
        h.restore()


def test_midnight_shortest():
    rules = [
        {"from": 22, "to": 6, "query": "夜空"},
        {"from": 23, "to": 1, "query": "星空"},
        {"from": 0, "to": 24, "query": "全天"},
        {"from": 8, "to": 8, "query": "全天同点"},
    ]
    st = _base_st(theme_sched_rules=rules)
    q, win = R.match_schedule(st, hour=23)
    check("R13 跨午夜 23 点命中更短的 23–1", q == "星空", "q=%s win=%s" % (q, win))
    q, win = R.match_schedule(st, hour=0)
    check("R13b 跨午夜 0 点仍命中最短", q == "星空", "q=%s win=%s" % (q, win))
    q, win = R.match_schedule(st, hour=3)
    check("R13c 凌晨 3 点只剩较长跨午夜规则", q == "夜空", "q=%s win=%s" % (q, win))
    q, win = R.match_schedule(st, hour=10)
    check("R13d 白天走 0 到 24 全天规则", q == "全天", "q=%s" % q)

    q, win = R.match_schedule(_base_st(theme_sched_rules=[
        {"from": 21, "to": 24, "query": "夜里"},
    ]), hour=22)
    check("R13e to=24 表示到次日 0 点", q == "夜里", "q=%s win=%s" % (q, win))
    q, _ = R.match_schedule(_base_st(theme_sched_rules=[
        {"from": 21, "to": 24, "query": "夜里"},
    ]), hour=10)
    check("R13f 白天不命中 21 到 24", q is None, "q=%s" % q)

    dirty = _base_st(theme_sched_rules=[
        {"from": "x", "to": 2, "query": "坏"},
        {"from": 25, "to": 2, "query": "越界开始"},
        {"from": 9, "to": 30, "query": "越界结束"},
        {"from": -1, "to": 8, "query": "负小时"},
        {"from": 9, "to": 12, "query": "山"},
        "not-a-dict",
    ])
    q, _ = R.match_schedule(dirty, hour=10)
    check("R13g 无效时段丢弃，合法规则仍命中", q == "山", "q=%s" % q)
    q, _ = R.match_schedule(dirty, hour=24)
    check("R13h 非法当前小时不匹配", q is None, "q=%s" % q)
    q, _ = R.match_schedule(_base_st(theme_sched_rules=[
        {"from": 25, "to": 2, "query": "越界"},
    ]), hour=1)
    check("R13i 仅含无效时段时不命中", q is None, "q=%s" % q)


def test_favorites_prefer_copy_and_local_guard():
    from wp_const import DATA_DIR
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    fav_dir = os.path.join(DATA_DIR, "favorites")
    os.makedirs(fav_dir, exist_ok=True)
    copy_path = os.path.join(fav_dir, "p77.jpg")
    with open(copy_path, "wb") as f:
        f.write(b"\xff\xd8" + b"y" * 100)

    st = _base_st(
        favorites=["p77"],
        fav_meta={"p77": {"label": "sea", "full": "https://example.test/p77",
                          "saved_file": "p77.jpg"}},
    )
    it = R.choose_item(st, wall, mode="favorites")
    check("R14 收藏模式能选出原 sid", it.get("sid") == "p77", repr(it))
    check("R14b 私有副本存在则优先本地路径", it.get("full") == copy_path, repr(it))

    st2 = _base_st(
        favorites=["p77"],
        fav_meta={"p77": {"full": "https://example.test/p77",
                          "saved_file": "..\\secret.jpg"}},
    )
    it2 = R.choose_item(st2, wall, mode="favorites")
    full2 = str(it2.get("full") or "")
    check("R14c 非法 saved_file 不会被当成路径",
          "secret.jpg" not in full2 and ".." not in full2, repr(it2))
    st3 = _base_st(
        favorites=["p66"],
        fav_meta={"p66": {"full": "https://example.test/p66",
                          "saved_file": "..\\secret.jpg"}},
    )
    it3 = R.choose_item(st3, wall, mode="favorites")
    check("R14d 无副本时非法 saved_file 保留原 full",
          it3.get("sid") == "p66" and it3.get("full") == "https://example.test/p66",
          repr(it3))

    local_dir = tempfile.mkdtemp(prefix="wp_rot_local_")
    outside = tempfile.mkdtemp(prefix="wp_rot_out_")
    out_file = os.path.join(outside, "escape.jpg")
    with open(out_file, "wb") as f:
        f.write(b"\xff\xd8" + b"z" * 12000)
    inside = os.path.join(local_dir, "ok.jpg")
    with open(inside, "wb") as f:
        f.write(b"\xff\xd8" + b"z" * 12000)
    with LibraryPatch(scan_items=[
        _item("loutside0001", full=out_file),
        _item("linside00001", full=inside),
    ]):
        got = set()
        for _ in range(10):
            got.add(R.choose_item(_base_st(local_dir=local_dir), wall, mode="local").get("sid"))
        check("R15 本地模式不采用目录外文件", got == {"linside00001"}, "got=%s" % got)

    wall2 = tempfile.mkdtemp(prefix="wp_rot_wall2_")
    wp = os.path.join(wall2, "done.jpg")
    with open(wp, "wb") as f:
        f.write(b"\xff\xd8" + b"z" * 12000)
    with LibraryPatch(scan_items=[_item("lwall0000001", full=wp)]):
        itw = R.choose_item(_base_st(local_dir=""), wall2, mode="local")
        check("R15b 未设本地目录时使用成品目录", itw.get("sid") == "lwall0000001", repr(itw))

    from PIL import Image
    real_dir = tempfile.mkdtemp(prefix="wp_rot_realib_")
    real_path = os.path.join(real_dir, "real.jpg")
    Image.new("RGB", (64, 48), (20, 40, 60)).save(real_path, "JPEG", quality=85)
    with open(real_path, "ab") as f:
        f.write(b"\0" * 12000)
    itr = R.choose_item(_base_st(local_dir=real_dir), wall, mode="local")
    check("R15c 真实 wp_library 能从本地目录选出图",
          str(itr.get("sid", "")).startswith("l") and os.path.isfile(itr.get("full") or ""),
          repr(itr))
    check("R15d 真实扫描结果落在允许目录内",
          os.path.abspath(itr.get("full")).startswith(os.path.abspath(real_dir)),
          repr(itr))

    called = []
    orig_local = ws.local_scan

    def _boom(directory):
        raise RuntimeError("scan_library failed")

    def _local_scan(*a, **k):
        called.append(1)
        return [_item("lfallback001", full=real_path)]

    ws.local_scan = _local_scan
    try:
        with LibraryPatch(scan_fn=_boom):
            try:
                R.choose_item(_base_st(local_dir=real_dir), wall, mode="local")
                check("R15e scan_library 异常应向上抛", False)
            except RuntimeError as e:
                check("R15e scan_library 异常应向上抛", "scan_library failed" in str(e), str(e))
        check("R15f 扫描异常后不落回 local_scan", called == [], "called=%s" % called)
    finally:
        ws.local_scan = orig_local


def test_empty_and_mode_resolve():
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        with LibraryPatch(fav_items=[]):
            try:
                R.choose_item(_base_st(favorites=[]), wall, mode="favorites")
                check("R16 空收藏应失败", False)
            except ValueError as e:
                check("R16 空收藏抛中文 ValueError", "收藏" in str(e), str(e))

        try:
            R.choose_item(_base_st(), wall, mode="nope")
            check("R16b 未知模式应失败", False)
        except ValueError as e:
            check("R16b 未知模式抛 ValueError", "模式" in str(e), str(e))

        st = _base_st(rotation_mode="", theme_sched_on=True)
        check("R16c 老配置启用时段映射 schedule",
              R._resolve_mode(st, None) == "schedule")
        st = _base_st(rotation_mode="", theme_sched_on=False)
        check("R16d 老配置未启用时段映射 online",
              R._resolve_mode(st, None) == "online")

        empty_dir = tempfile.mkdtemp(prefix="wp_rot_empty_")
        with LibraryPatch(scan_items=[]):
            try:
                R.choose_item(_base_st(local_dir=empty_dir), wall, mode="local")
                check("R16e 空本地库应失败", False)
            except ValueError as e:
                check("R16e 空本地库抛中文 ValueError", "本地" in str(e), str(e))
    finally:
        h.restore()


def test_bing_signature_and_no_fetch_all():
    import inspect
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        real_sig = str(inspect.signature(h._orig["b"]["search_fn"]))
        check("R17 真实 Bing search_fn 仅接收 query",
              "n=" not in real_sig and "page" not in real_sig, "sig=%s" % real_sig)

        h.payloads = {"b": [_item("btheme1"), _item("btheme2")]}
        h.calls.clear()
        st = _base_st(source_on={"p": False, "b": True, "k": False, "x": False, "n": False})
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R17b Bing 主题搜索按真实签名取到图",
              str(it.get("sid", "")).startswith("b"), repr(it))
        check("R17c 主题搜索只请求 Bing", h.requested() == ["b"], "calls=%s" % h.calls)

        h.calls.clear()
        h.payloads = {p: [_item(p + "z1"), _item(p + "z2")] for p in "pbkxn"}
        R.choose_item(_base_st(), wall, mode="online")
        check("R18 全源开启时一次 online 仍只打一个源",
              len(h.requested()) == 1, "calls=%s" % h.calls)
    finally:
        h.restore()


def test_default_weights_and_picsum_theme():
    check("R20 DEFAULT_WEIGHTS 与界面默认一致",
          R.DEFAULT_WEIGHTS == {"p": 24, "b": 14, "k": 36, "x": 18, "n": 18},
          repr(R.DEFAULT_WEIGHTS))
    st = _base_st()
    st.pop("source_weights", None)
    check("R20b 未设置权重时 Picsum 默认 24", R._weight_of(st, "p") == 24)
    check("R20c 未设置权重时 Bing 默认 14", R._weight_of(st, "b") == 14)
    check("R20d 未设置权重时 SkyPixel 默认 36", R._weight_of(st, "k") == 36)
    check("R20e 未设置权重时 Pexels 默认 18", R._weight_of(st, "x") == 18)
    check("R20f 未设置权重时 Unsplash 默认 18", R._weight_of(st, "n") == 18)
    check("R20g default_weight 可被 UI 复用",
          R.default_weight("p") == 24 and R.default_weight("n") == 18)

    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    try:
        h.payloads = {
            "p": [_item("p10"), _item("p11")],
            "b": [_item("b20260101"), _item("b20260102")],
        }
        h.calls.clear()
        st = _base_st(source_on={"p": True, "b": True, "k": False, "x": False, "n": False})
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R21 主题选图跳过 Picsum", "p" not in h.requested(), "calls=%s" % h.calls)
        check("R21b 主题选图走 Bing 检索",
              str(it.get("sid", "")).startswith("b") and h.requested() == ["b"],
              "item=%s calls=%s" % (it, h.calls))

        h.calls.clear()
        h.empty = {"b"}
        saw_picsum = 0
        for _ in range(16):
            h.calls.clear()
            it = R.choose_item(st, wall, mode="schedule", query="海洋")
            if "p" in h.requested() and str(it.get("sid", "")).startswith("p"):
                saw_picsum += 1
                check("R21c 主题回退随机时 Picsum 走 random",
                      all(c[1] == "random" for c in h.calls if c[0] == "p"),
                      "calls=%s" % h.calls)
                break
        else:
            check("R21c 主题池无图回退在线随机时可选用 Picsum", saw_picsum >= 1,
                  "calls=%s" % h.calls)
        h.empty = set()

        h.calls.clear()
        h.payloads = {"p": [_item("ponly1"), _item("ponly2")]}
        st_p = _base_st(source_on={"p": True, "b": False, "k": False, "x": False, "n": False})
        it = R.choose_item(st_p, wall, mode="schedule", query="海洋")
        check("R21d 仅 Picsum 可用时主题检索不打它，回退随机才用",
              str(it.get("sid", "")).startswith("p")
              and h.calls
              and all(c[0] == "p" and c[1] == "random" for c in h.calls),
              "item=%s calls=%s" % (it, h.calls))
    finally:
        h.restore()


def test_theme_pages_seen_history_and_path_case():
    h = Harness()
    wall = tempfile.mkdtemp(prefix="wp_rot_wall_")
    only_x = {"p": False, "b": False, "k": False, "x": True, "n": False}
    try:
        # 正常单次：第一页已有未见过的新图，不请求第二页
        h.page_payloads = {"x": {
            1: [_item("xold1"), _item("xnew1")],
            2: [_item("xpage2")],
        }}
        h.calls.clear()
        st = _base_st(source_on=only_x, seen=["xold1"])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22 第一页有新图时优先未见过的结果", it.get("sid") == "xnew1", repr(it))
        check("R22b 第一页有合适结果只请求一次",
              h.search_pages("x") == [1], "pages=%s calls=%s" % (h.search_pages("x"), h.calls))

        # 旧图：第一页全在 seen，最多再补一次第二页
        h.page_payloads = {"x": {
            1: [_item("xseen1"), _item("xseen2")],
            2: [_item("xfresh2")],
        }}
        h.calls.clear()
        st = _base_st(source_on=only_x, seen=["xseen1", "xseen2"])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22c 第一页看尽后用第二页新图", it.get("sid") == "xfresh2", repr(it))
        check("R22d 看尽时最多一次下一页补充",
              h.search_pages("x") == [1, 2], "pages=%s" % h.search_pages("x"))

        # 历史同样算近期看过
        h.page_payloads = {"x": {
            1: [_item("xhist1")],
            2: [_item("xhist2")],
        }}
        h.calls.clear()
        st = _base_st(source_on=only_x,
                      wall_history=[{"sid": "xhist1", "path": "a", "label": "old"}])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22e 历史中的图视为已看，改取下一页", it.get("sid") == "xhist2", repr(it))
        check("R22f 历史看尽也只补一页",
              h.search_pages("x") == [1, 2], "pages=%s" % h.search_pages("x"))

        # 隐藏不算可见合适结果；可见旧图看尽才翻页
        h.page_payloads = {"x": {
            1: [_item("xhide1"), _item("xseen3")],
            2: [_item("xafterhide")],
        }}
        h.calls.clear()
        st = _base_st(source_on=only_x, hidden_sids=["xhide1"], seen=["xseen3"])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22g 隐藏图不会被选中", it.get("sid") == "xafterhide", repr(it))
        check("R22h 可见结果看尽才翻页",
              h.search_pages("x") == [1, 2], "pages=%s" % h.search_pages("x"))

        # 两页都无新图：非隐藏旧池兜底，并避开紧邻重复
        h.page_payloads = {"x": {
            1: [_item("xkeep"), _item("xlast")],
            2: [_item("xkeep"), _item("xlast")],
        }}
        h.calls.clear()
        st = _base_st(source_on=only_x, seen=["xkeep", "xlast"],
                      wall_history=[{"sid": "xlast", "path": "b", "label": "prev"}])
        got = set()
        for _ in range(12):
            got.add(R.choose_item(st, wall, mode="schedule", query="海洋").get("sid"))
        check("R22i 都无新图时回落非隐藏旧池", got <= {"xkeep", "xlast"} and got,
              "got=%s" % got)
        check("R22j 旧池兜底避开紧邻重复", got == {"xkeep"}, "got=%s" % got)
        check("R22k 兜底翻页仍不超过一次补充",
              h.search_pages("x")[-2:] == [1, 2] and h.search_pages("x").count(2) == 12,
              "pages=%s" % h.search_pages("x"))

        # 空池：第一页完全为空，不盲目请求第二页
        h.page_payloads = {"x": {1: [], 2: [_item("xshouldnot")]}}
        h.calls.clear()
        try:
            R.choose_item(_base_st(source_on=only_x), wall, mode="online", query="海洋")
            check("R22l 主题第一页为空应失败", False)
        except ValueError:
            check("R22l 主题第一页为空不取到图", True)
        check("R22m 第一页为空不请求第二页",
              h.search_pages("x") == [1], "pages=%s calls=%s" % (h.search_pages("x"), h.calls))

        # Bing 本地全量，不翻页
        h.calls.clear()
        h.page_payloads = {}
        h.payloads = {"b": [_item("bold1"), _item("bold2")]}
        st = _base_st(source_on={"p": False, "b": True, "k": False, "x": False, "n": False},
                      seen=["bold1", "bold2"])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22n Bing 全看过后仍从本地池兜底",
              str(it.get("sid", "")).startswith("b"), repr(it))
        check("R22o Bing 不翻页",
              h.requested() == ["b"] and h.search_pages("b") == [1],
              "calls=%s" % h.calls)

        # 限流后不继续翻页
        h.page_payloads = {"x": {
            1: [_item("xrate1")],
            2: [_item("xrate2")],
        }}
        h.calls.clear()

        def _search_then_limit(query="", n=12, page=1):
            h._record("x", "search", query, page)
            if page == 1:
                ws.source_status = lambda prefix: "限流(1h)"
                return [_item("xrate1")]
            return [_item("xrate2")]

        ws.SOURCES["x"]["search_fn"] = _search_then_limit
        ws.source_status = lambda prefix: "就绪"
        st = _base_st(source_on=only_x, seen=["xrate1"])
        it = R.choose_item(st, wall, mode="schedule", query="海洋")
        check("R22p 限流后不请求第二页",
              h.search_pages("x") == [1] and it.get("sid") == "xrate1",
              "item=%s pages=%s" % (it, h.search_pages("x")))
        ws.source_status = lambda prefix: "就绪"
        ws.SOURCES["x"]["search_fn"] = h._make_search("x")

        # 补页失败：保留第 1 页可用结果，不改走随机
        h.calls.clear()
        h.payloads = {"x": []}

        def _search_page2_timeout(query="", n=12, page=1):
            h._record("x", "search", query, page)
            if page == 1:
                return [_item("x1"), _item("x2")]
            raise TimeoutError("page2 timeout")

        def _random_empty(n=12, exclude=None):
            h._record("x", "random", None)
            return []

        ws.SOURCES["x"]["search_fn"] = _search_page2_timeout
        ws.SOURCES["x"]["random_fn"] = _random_empty
        st = _base_st(
            source_on=only_x,
            seen=["x1", "x2"],
            wall_history=[{"sid": "x1", "path": "c", "label": "prev"}],
        )
        it = R.choose_item(st, wall, mode="schedule", query="sea")
        kinds = [(c[1], c[3]) for c in h.calls]
        check("R22t 补页超时仍用第 1 页未紧邻的旧图",
              it.get("sid") == "x2", repr(it))
        check("R22u 补页失败不丢第 1 页、不改走随机",
              kinds == [("search", 1), ("search", 2)],
              "calls=%s" % h.calls)

        # 第 1 页异常仍切源
        ws.SOURCES["x"]["search_fn"] = h._make_search("x")
        ws.SOURCES["x"]["random_fn"] = h._make_random("x")
        h.calls.clear()
        h.fail = {"x"}
        h.payloads = {"b": [_item("bnext1"), _item("bnext2")]}
        h.page_payloads = {}
        st = _base_st(
            source_on={"p": False, "b": True, "k": False, "x": True, "n": False},
            source_weights={"p": 0, "b": 1, "k": 0, "x": 100, "n": 0},
        )
        switched = False
        last = None
        for _ in range(16):
            h.calls.clear()
            last = R.choose_item(st, wall, mode="schedule", query="sea")
            if ("x" in h.requested() and "b" in h.requested()
                    and str(last.get("sid", "")).startswith("b")):
                switched = True
                break
        check("R22v 第 1 页异常仍切换到其他许可源", switched,
              "item=%s calls=%s" % (last, h.calls))
        h.fail = set()

        # 续请前权重已变 0：不继续第 2 页
        h.calls.clear()
        st = _base_st(source_on=only_x, seen=["xwt1"],
                      source_weights={"p": 0, "b": 0, "k": 0, "x": 18, "n": 0})

        def _search_then_zero(query="", n=12, page=1):
            h._record("x", "search", query, page)
            if page == 1:
                st["source_weights"]["x"] = 0
                return [_item("xwt1")]
            return [_item("xwt2")]

        ws.SOURCES["x"]["search_fn"] = _search_then_zero
        it = R.choose_item(st, wall, mode="schedule", query="sea")
        check("R22w 续请前权重变 0 不请求第二页",
              h.search_pages("x") == [1] and it.get("sid") == "xwt1",
              "item=%s pages=%s" % (it, h.search_pages("x")))
        ws.SOURCES["x"]["search_fn"] = h._make_search("x")
    finally:
        h.restore()

    # 仅收藏：无副本仍可用已有在线地址
    itf = R.choose_item(
        _base_st(favorites=["p55"],
                 fav_meta={"p55": {"full": "https://example.test/p55", "label": "sea"}}),
        wall, mode="favorites")
    check("R22q 收藏无副本仍用已有在线地址",
          itf.get("sid") == "p55" and itf.get("full") == "https://example.test/p55",
          repr(itf))

    # Windows 大小写：目录与文件路径大小写不同仍视为在目录内
    local_dir = tempfile.mkdtemp(prefix="wp_rot_case_")
    real = os.path.join(local_dir, "Case.JPG")
    with open(real, "wb") as f:
        f.write(b"\xff\xd8" + b"c" * 12000)
    swapped_dir = local_dir.swapcase()
    swapped_file = real.swapcase()
    check("R22r _is_under 忽略 Windows 大小写",
          R._is_under(swapped_file, local_dir) and R._is_under(real, swapped_dir),
          "file=%s dir=%s" % (swapped_file, swapped_dir))
    with LibraryPatch(scan_items=[_item("lcase000001", full=swapped_file)]):
        itl = R.choose_item(_base_st(local_dir=local_dir), wall, mode="local")
        check("R22s 本地模式接受大小写不同的目录内路径",
              itl.get("sid") == "lcase000001", repr(itl))


def test_network_guard():
    try:
        _wp_net_boot.http_get("https://picsum.photos/v2/list?page=1&limit=1")
        check("R19 测试中 http_get 应被拦截", False)
    except Exception as e:
        check("R19 测试中 http_get 被拦截", "blocked network" in str(e), str(e))
    check("R19b 测试模块没有 settings 降级桩函数",
          "_settings_compiles" not in globals()
          and "_install_settings_stub" not in globals())


def main():
    tests = [
        test_modes_and_errors,
        test_switches_weights_keys_ready,
        test_hidden_history_sid,
        test_midnight_shortest,
        test_favorites_prefer_copy_and_local_guard,
        test_empty_and_mode_resolve,
        test_bing_signature_and_no_fetch_all,
        test_default_weights_and_picsum_theme,
        test_theme_pages_seen_history_and_path_case,
        test_network_guard,
    ]
    for fn in tests:
        try:
            fn()
        except Exception:
            FAILS.append(fn.__name__)
            print("FAIL  %s  crashed\n%s" % (fn.__name__, traceback.format_exc()))
    print("")
    print("RESULT  pass=%d  fail=%d" % (len(PASSES), len(FAILS)))
    if FAILS:
        print("FAILED: " + ", ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
