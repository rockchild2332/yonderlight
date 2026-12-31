# -*- coding: utf-8 -*-
"""wp_scheduler / wp_apply 行为测试。

跑法：python tests/test_scheduler_apply.py
导入项目模块前必须把 WP_DATA_DIR / APPDATA 指到临时目录。
不换真实壁纸、不改注册表、不碰真实用户数据、不发真实网络请求。
wp_history.apply_fitted 用替身；缺省实现若落到 wp_wall 也不得在本测试里被调用。
"""
import io
import os
import sys
import tempfile
import threading
import time
import traceback
import types

# ---- 必须在任何项目模块 import 之前 ----
_TMP = tempfile.mkdtemp(prefix="wp_sched_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_sched_appdata_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

import wp_net as _wp_net_boot  # noqa: E402


def _blocked_http(url, *a, **k):
    raise RuntimeError("test blocked network: %s" % url)


_wp_net_boot.http_get = _blocked_http

FAILS = []
PASSES = []


def check(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("PASS  " + name)
    else:
        FAILS.append(name)
        print("FAIL  " + name + (("  " + str(detail)) if detail else ""))


def _jpeg_bytes(w=32, h=24, color=(20, 80, 160)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _write_jpeg(path, w=32, h=24, color=(20, 80, 160)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(_jpeg_bytes(w, h, color))
    return path


# ---------------------------------------------------------------------------
# 隔离：假 wp_history.apply_fitted，记录调用且不碰桌面
# ---------------------------------------------------------------------------
class FakeHistory:
    def __init__(self):
        self.calls = []
        self.result = None
        self.fail = False
        self.owned = set()

    def apply_fitted(self, data, path):
        self.calls.append((data, path))
        if self.fail:
            return {}
        if self.result is not None:
            return dict(self.result)
        return {"MON1": os.path.abspath(path)}

    def can_overwrite_generated(self, path):
        if not path:
            return False
        if not os.path.exists(path):
            return True
        return os.path.normcase(os.path.abspath(path)) in self.owned

    def snapshot_target(self, path):
        ap = os.path.abspath(path) if path else ""
        existed = bool(ap and os.path.isfile(ap))
        return {"path": ap, "existed": existed, "ours": False}

    def register_generated(self, path, snapshot=None):
        if path:
            self.owned.add(os.path.normcase(os.path.abspath(path)))
        return True


def _install_fake_history(fake):
    mod = types.ModuleType("wp_history")
    mod.apply_fitted = fake.apply_fitted
    mod.can_overwrite_generated = fake.can_overwrite_generated
    mod.snapshot_target = fake.snapshot_target
    mod.register_generated = fake.register_generated
    sys.modules["wp_history"] = mod
    import wp_apply as _ap
    _ap.wp_history = mod
    return mod


def test_no_gui_import():
    import wp_scheduler
    import wp_apply
    src_s = open(wp_scheduler.__file__, encoding="utf-8").read()
    src_a = open(wp_apply.__file__, encoding="utf-8").read()
    check("S0 scheduler 不导入 GUI/Tk",
          "wallpaper_picker_gui" not in src_s and "tkinter" not in src_s
          and "import App" not in src_s)
    check("S0b apply 不导入 GUI/Tk",
          "wallpaper_picker_gui" not in src_a and "tkinter" not in src_a)
    check("S0c 模块加载后未拉起 GUI",
          "wallpaper_picker_gui" not in sys.modules)


def test_sched_match():
    import wp_scheduler as sch

    st_off = {"theme_sched_on": False, "theme_sched_rules": [
        {"from": 0, "to": 24, "query": "风景"}]}
    q, win = sch.sched_rule_match(st_off, hour=10)
    check("M1 时段开关关闭不命中", q is None and win == "", (q, win))

    st = {"theme_sched_on": True, "theme_sched_rules": [
        {"from": 0, "to": 24, "query": "风景"},
        {"from": 9, "to": 12, "query": "上午"},
        {"from": 22, "to": 6, "query": "夜空"},
    ]}
    q, win = sch.sched_rule_match(st, hour=10)
    check("M2 多条命中取最短（白天）", q == "上午" and "09:00" in win, (q, win))

    q, win = sch.sched_rule_match(st, hour=23)
    check("M3 跨午夜 22–6 在 23 点命中夜空", q == "夜空", (q, win))

    q, win = sch.sched_rule_match(st, hour=3)
    check("M4 跨午夜 22–6 在 3 点命中夜空", q == "夜空", (q, win))

    q, win = sch.sched_rule_match(st, hour=7)
    check("M5 未落入短规则时回退全天", q == "风景", (q, win))

    st2 = {"theme_sched_on": True, "theme_sched_rules": [
        {"from": 8, "to": 8, "query": "全天同小时"},
        {"from": "x", "to": 1, "query": "坏规则"},
        {"from": 1, "to": 2, "query": "   "},
        "not-a-dict",
    ]}
    q, win = sch.sched_rule_match(st2, hour=15)
    check("M6 from==to 视为全天，脏规则跳过", q == "全天同小时", (q, win))

    q, win = sch.sched_rule_match({"theme_sched_on": True, "theme_sched_rules": []}, hour=1)
    check("M7 空规则不命中", q is None, (q, win))

    # 边界：from 含、to 不含
    st3 = {"theme_sched_on": True, "theme_sched_rules": [
        {"from": 9, "to": 12, "query": "上午"}]}
    check("M8 9 点命中 [9,12)", sch.sched_rule_match(st3, hour=9)[0] == "上午")
    check("M9 12 点不命中 [9,12)", sch.sched_rule_match(st3, hour=12)[0] is None)


def test_interval():
    import wp_scheduler as sch
    check("I1 默认 60 分钟", sch.interval_seconds({}) == 3600)
    check("I2 下限 10 分钟", sch.interval_seconds({"interval_min": 0}) == 600)
    check("I3 非法值回退 60", sch.interval_seconds({"interval_min": "x"}) == 3600)


def test_clock_wait_and_success():
    import wp_scheduler as sch
    now = 10_000.0
    st = {"auto_rotate": True, "interval_min": 10, "last_rotate": now - 100}
    clock = sch.RotateClock(st, now=now)
    called = []
    r = clock.tick(st, now, lambda: called.append(1) or True, time_fn=lambda: now)
    check("C1 未到间隔不换图", r["action"] == "wait" and not called, r)

    st["last_rotate"] = now - 700
    clock.last = now - 700
    r = clock.tick(st, now, lambda: True, time_fn=lambda: now + 3)
    check("C2 到点成功推进 last_rotate 并清退避",
          r["action"] == "success" and st["last_rotate"] == now + 3
          and "next_rotate_attempt" not in st and clock.fails == 0, (r, st))
    check("C3 成功后 rotate_next_at 指向下一周期",
          st.get("rotate_next_at") == clock.last + 600
          and "rotate_fused" not in st, st)


def test_clock_backoff_and_fuse():
    import wp_scheduler as sch
    now = 20_000.0
    interval_min = 10
    interval = interval_min * 60
    st = {"auto_rotate": True, "interval_min": interval_min,
          "last_rotate": now - interval - 1}
    clock = sch.RotateClock(st, now=now)
    logs = []
    r1 = clock.tick(st, now, lambda: False, log_fn=logs.append, time_fn=lambda: now)
    check("B1 首次失败退避 30s",
          r1["action"] == "fail" and r1.get("backoff") == 30
          and st.get("next_rotate_attempt") == (now - interval + 30) + interval,
          (r1, st.get("next_rotate_attempt")))
    check("B1b 失败不改 last_rotate", st["last_rotate"] == now - interval - 1)

    # 未到退避点
    rwait = clock.tick(st, now + 10, lambda: False, time_fn=lambda: now + 10)
    check("B2 退避窗口内不再打 rotate", rwait["action"] == "wait", rwait)

    backs = [30]
    t = now
    for i, expect in enumerate((60, 120, 300, 600), start=2):
        t = now - interval + backs[-1]  # 刚好到上次退避点：last = now-interval+back
        # 推进到可再次触发：now' - last >= interval  => now' >= last + interval
        t_fire = clock.last + interval
        r = clock.tick(st, t_fire, lambda: False, log_fn=logs.append,
                       time_fn=lambda tf=t_fire: tf)
        backs.append(r.get("backoff"))
        check("B3 第 %d 次失败退避 %ds" % (i, expect),
              r["action"] == "fail" and r.get("backoff") == expect, r)

    t_fire = clock.last + interval
    rf = clock.tick(st, t_fire, lambda: False, log_fn=logs.append,
                    ui_fn=lambda s: logs.append(s), time_fn=lambda: t_fire)
    check("B4 第 6 次失败熔断",
          rf["action"] == "fuse" and clock.fails == 6 and clock.fused, rf)
    check("B5 熔断写入 next_rotate_attempt",
          st.get("next_rotate_attempt") == clock.last + interval, st)
    check("B5b 熔断同步 rotate_fused 与 rotate_next_at",
          st.get("rotate_fused") is True
          and st.get("rotate_next_at") == clock.last + interval, st)
    fuse_logs = [m for m in logs if str(m).startswith("rotate 连续失败")]
    fuse_ui = [m for m in logs if str(m).startswith("⚠ 定时轮换连续失败")]
    check("B6 熔断日志与状态栏各提示一次",
          len(fuse_logs) == 1 and len(fuse_ui) == 1, logs)

    t_fire2 = clock.last + interval
    rf2 = clock.tick(st, t_fire2, lambda: False, log_fn=logs.append,
                     ui_fn=lambda s: logs.append(s), time_fn=lambda: t_fire2)
    fuse_logs2 = [m for m in logs if str(m).startswith("rotate 连续失败")]
    fuse_ui2 = [m for m in logs if str(m).startswith("⚠ 定时轮换连续失败")]
    check("B7 熔断后继续失败不再重复熔断提示",
          rf2["action"] == "fuse" and len(fuse_logs2) == 1 and len(fuse_ui2) == 1,
          (rf2, logs))


def test_clock_lock_busy():
    import wp_scheduler as sch
    now = 30_000.0
    interval = 600
    st = {"auto_rotate": True, "interval_min": 10, "last_rotate": now - 700}
    clock = sch.RotateClock(st, now=now)
    logs = []
    r = clock.tick(st, now, lambda: None, log_fn=logs.append, time_fn=lambda: now)
    check("L1 锁忙返回 busy 且不计失败",
          r["action"] == "busy" and clock.fails == 0
          and "next_rotate_attempt" not in st, (r, clock.fails, st))
    check("L2 锁忙把基准推到 interval-5s 后再试",
          clock.last == now - interval + 5, clock.last)
    check("L3 首次锁忙写 skip 日志",
          any("rotate skip" in m for m in logs), logs)

    # 5 秒后再次到期（busy 把 last 设为 now-interval+5，再过 interval-5 才到）
    now2 = now + 5
    # last = now-interval+5，now2-last = interval，会再次触发
    logs2 = []
    r2 = clock.tick(st, now2, lambda: None, log_fn=logs2.append, time_fn=lambda: now2)
    check("L4 60s 内锁忙日志节流",
          r2["action"] == "busy" and not logs2, (r2, logs2, clock.last_skip_log))

    now3 = now + 60
    # 需要再次 due：把 last 拨回到期
    clock.last = now3 - interval
    logs3 = []
    r3 = clock.tick(st, now3, lambda: None, log_fn=logs3.append, time_fn=lambda: now3)
    check("L5 满 60s 后再记一条 skip",
          r3["action"] == "busy" and any("rotate skip" in m for m in logs3),
          (r3, logs3))
    check("L6 锁忙全程 fails 仍为 0", clock.fails == 0)


def test_clock_manual_reset_and_off():
    import wp_scheduler as sch
    now = 40_000.0
    interval = 600
    st = {"auto_rotate": True, "interval_min": 10, "last_rotate": now - 700}
    clock = sch.RotateClock(st, now=now)
    # 先熔断，局部 last 被推到未来
    clock.fails = 5
    t = now
    clock.tick(st, t, lambda: False, time_fn=lambda: t)
    check("R1 预置：第 6 次后已熔断", clock.fused and clock.fails == 6, clock.fails)
    future_last = clock.last
    check("R2 熔断后 last 在未来一侧", future_last > now, future_last)

    clock.signal_manual_ok()
    st["last_rotate"] = now + 1
    st["next_rotate_attempt"] = now + 999
    r = clock.tick(st, now + 2, lambda: True, time_fn=lambda: now + 2)
    check("R3 手动成功后 fails 清零且 nra 清除",
          clock.fails == 0 and "next_rotate_attempt" not in st, (clock.fails, st, r))
    check("R4 手动成功把 last 拉回 now，不被未来值粘住",
          clock.last == now + 2 or r["action"] in ("wait", "success"),
          (clock.last, r))
    # 手动成功当拍：last 拉回 now+2，interval=600，未到点 → wait
    check("R5 手动复位当拍若未到间隔则 wait（不会立刻再换）",
          r["action"] == "wait", r)

    # 关闭自动轮换
    clock.fails = 4
    clock.last = now + 5000
    st["auto_rotate"] = False
    st["next_rotate_attempt"] = now + 50
    r = clock.tick(st, now + 10, lambda: True, time_fn=lambda: now + 10)
    check("R6 关闭自动轮换清 fails / nra 并拉回 last",
          r["action"] == "off" and clock.fails == 0
          and clock.last == now + 10
          and "next_rotate_attempt" not in st, (r, clock.last, st))
    check("R6b 关闭后弹出 rotate_next_at / rotate_fused",
          "rotate_next_at" not in st and "rotate_fused" not in st, st)


def test_clock_card_apply_clears_fuse():
    """卡片「设为壁纸」推进 last_rotate 后，熔断未来基准须按真实成功时间回拉。"""
    import wp_scheduler as sch
    interval = 600
    fuse_now = 2110.0
    stale = 1410.0
    st = {"auto_rotate": True, "interval_min": 10, "last_rotate": stale}
    clock = sch.RotateClock(st, now=fuse_now)
    clock.fails = 5
    rf = clock.tick(st, fuse_now, lambda: False, time_fn=lambda: fuse_now)
    check("F1 第 6 次失败在 now=2110 熔断",
          rf["action"] == "fuse" and clock.fused and clock.fails == 6, rf)
    check("F2 熔断后 clock.last=3310 且 last_rotate 仍是旧值",
          clock.last == 3310.0 and st["last_rotate"] == stale
          and st.get("next_rotate_attempt") == 3910.0,
          (clock.last, st))

    # 陈旧 last_rotate 不得被当成成功；只清 nra 也不复位熔断。
    st.pop("next_rotate_attempt", None)
    r_stale = clock.tick(st, 2140.0, lambda: True, time_fn=lambda: 2140.0)
    check("F3 陈旧 last_rotate 不误判成功，熔断与未来 last 保持",
          r_stale["action"] == "wait" and clock.fused and clock.fails == 6
          and clock.last == 3310.0, (r_stale, clock.last, clock.fused))

    # 模拟 App._apply_bg：写真实成功时间并清 nra，不发 manual_ok。
    st["next_rotate_attempt"] = 3910.0
    st["last_rotate"] = 2140.0
    st.pop("next_rotate_attempt", None)
    called = []
    r_apply = clock.tick(st, 2145.0, lambda: called.append(1) or True,
                         time_fn=lambda: 2145.0)
    check("F4 卡片成功后下一 tick 清退避/熔断，last 回到真实成功时间 2140",
          r_apply["action"] == "wait" and not called
          and clock.fails == 0 and not clock.fused
          and clock.last == 2140.0
          and "next_rotate_attempt" not in st,
          (r_apply, clock.last, clock.fails, clock.fused, st))
    check("F5 未发立即换信号（A1-6）", clock.manual_ok is False)

    r_early = clock.tick(st, 2739.0, lambda: called.append(1) or True,
                         time_fn=lambda: 2739.0)
    check("F6 成功后未满一个间隔仍 wait，不会拖到 3910",
          r_early["action"] == "wait" and not called and clock.last == 2140.0,
          (r_early, clock.last))

    r_due = clock.tick(st, 2740.0, lambda: True, time_fn=lambda: 2740.0)
    check("F7 真实成功时间 + 间隔（2740）到期触发",
          r_due["action"] == "success" and clock.last == 2740.0, (r_due, clock.last))


def test_gallery_pick_avoids_recent():
    import wp_scheduler as sch
    import wp_apply as ap

    wall = tempfile.mkdtemp(prefix="wp_sched_gal_")
    fav = {"sid": "fav1", "label": "收藏", "full": "x"}
    mine = {"sid": "mine1", "label": "成品", "full": "y"}
    st = {"wall_history": [{"sid": "fav1", "path": "a", "label": "收藏"}]}

    picks = [sch._pick_gallery_item(lambda: [fav, mine], st)["sid"]
             for _ in range(20)]
    check("G1 多个不同 sid 时避开历史上一张",
          picks and all(s == "mine1" for s in picks), picks)

    only = [sch._pick_gallery_item(lambda: [fav], st)["sid"] for _ in range(8)]
    check("G2 仅一张时允许重复上一张",
          only and all(s == "fav1" for s in only), only)

    same = [sch._pick_gallery_item(lambda: [fav, dict(fav)], st)["sid"]
            for _ in range(8)]
    check("G3 池内 sid 全相同则允许重复",
          same and all(s == "fav1" for s in same), same)

    st_mine = {"wall_history": [{"sid": "mine1"}]}
    back = [sch._pick_gallery_item(lambda: [fav, mine], st_mine)["sid"]
            for _ in range(20)]
    check("G4 上一张是成品时仍可抽到收藏，换图库不是仅收藏",
          back and all(s == "fav1" for s in back), back)

    applied = []

    def apply_ok(item, wall_dir, **kw):
        applied.append(item.get("sid"))
        return {"ok": True, "path": os.path.join(wall_dir, "g.jpg"),
                "label": item.get("label"), "sid": item.get("sid"),
                "screens": {"M": "x"}, "generated": [], "note": "", "error": ""}

    choose_hits = []

    def choose(st, wall_dir, *, mode=None, query=None):
        choose_hits.append(1)
        return fav

    ok = sch.rotate_job(st, wall, lock=threading.Lock(), choose_item=choose,
                        apply_fn=apply_ok, from_favs=True,
                        gallery_provider=lambda: [fav, mine])
    check("G5 换图库走收藏∪成品池并避开上一张，不走仅收藏 choose_item",
          ok is True and applied == ["mine1"] and not choose_hits,
          (ok, applied, choose_hits))
    del ap


def test_clock_first_run_last_zero():
    import wp_scheduler as sch
    now = 50_000.0
    st = {"auto_rotate": True, "interval_min": 10, "last_rotate": 0}
    clock = sch.RotateClock(st, now=now)
    called = []
    r = clock.tick(st, now + 10, lambda: called.append(1) or True)
    check("Z1 last_rotate=0 时从启动时刻起算，不会立刻换图",
          r["action"] == "wait" and not called, (r, clock.last))
    check("Z2 首次 RotateClock 写出真实 rotate_next_at",
          st.get("rotate_next_at") == clock.last + 600, st.get("rotate_next_at"))
    import wp_tray as T
    txt = T.tray_status_text(st, now=now + 10)
    check("Z3 首次状态按 rotate_next_at 显示真实倒计时",
          "后换图" in txt and "即将首次换图" not in txt, txt)


def test_rotate_job_three_state():
    import wp_scheduler as sch
    import wp_apply as ap

    lock = threading.Lock()
    st = {"rotation_mode": "online"}
    wall = tempfile.mkdtemp(prefix="wp_sched_wall_")
    picks = []

    def choose(st, wall_dir, *, mode=None, query=None):
        picks.append((mode, query))
        return {"sid": "p1", "label": "随机", "full": "https://example.test/1",
                "author": "A", "w": 10, "h": 10}

    def apply_ok(item, wall_dir, **kw):
        return {"ok": True, "path": os.path.join(wall_dir, "auto_p1_8x8.jpg"),
                "label": item.get("label"), "sid": item.get("sid"),
                "screens": {"M": "x"}, "generated": [], "note": "", "error": ""}

    def apply_fail(item, wall_dir, **kw):
        return {"ok": False, "error": "boom", "path": "", "label": "",
                "sid": "", "screens": {}, "generated": [], "note": ""}

    ok = sch.rotate_job(st, wall, lock=lock, choose_item=choose, apply_fn=apply_ok,
                        time_fn=lambda: 123.0)
    check("J1 成功返回 True 并推进 last_rotate",
          ok is True and st.get("last_rotate") == 123.0
          and "rotate_inflight" not in st, (ok, st))

    st2 = {"rotation_mode": "online", "last_rotate": 1}
    ok = sch.rotate_job(st2, wall, lock=lock, choose_item=choose, apply_fn=apply_fail)
    check("J2 应用失败返回 False 且不推进 last_rotate",
          ok is False and st2.get("last_rotate") == 1
          and "rotate_inflight" not in st2, (ok, st2))

    held = threading.Lock()
    held.acquire()
    logs = []
    st3 = {}
    ok = sch.rotate_job(st3, wall, lock=held, choose_item=choose, apply_fn=apply_ok,
                        log_fn=logs.append)
    check("J3 锁忙返回 None 且不选图",
          ok is None and "rotate_inflight" not in st3
          and any("skip" in m for m in logs), (ok, logs))
    held.release()

    def choose_empty(st, wall_dir, *, mode=None, query=None):
        raise ValueError("收藏为空，先收藏几张壁纸吧")

    ui = []
    ok = sch.rotate_job({}, wall, lock=threading.Lock(), choose_item=choose_empty,
                        apply_fn=apply_ok, ui_fn=ui.append)
    check("J4 空池 ValueError 视为失败",
          ok is False and any("收藏为空" in m for m in ui), (ok, ui))

    ui.clear()
    picks.clear()
    ok = sch.rotate_job({}, wall, lock=threading.Lock(), choose_item=choose,
                        apply_fn=apply_ok, ui_fn=ui.append, from_favs=True,
                        gallery_provider=lambda: [])
    check("J4b 换图库空池失败且不走 choose_item",
          ok is False and not picks and any("图库为空" in m for m in ui), (ok, ui, picks))

    gal = [{"sid": "g9", "label": "库", "full": "x"}]
    ok = sch.rotate_job({}, wall, lock=threading.Lock(), choose_item=choose,
                        apply_fn=apply_ok, from_favs=True,
                        gallery_provider=lambda: gal)
    check("J4c 换图库走 gallery_provider 而非仅收藏",
          ok is True and not picks, (ok, picks))

    picks.clear()
    st_s = {"theme_sched_on": True, "rotation_mode": "schedule",
            "theme_sched_rules": [{"from": 0, "to": 24, "query": "海"}]}
    sch.rotate_job(st_s, wall, lock=threading.Lock(), choose_item=choose,
                   apply_fn=apply_ok, hour=8)
    check("J5 schedule 模式把匹配到的主题词传给 choose_item",
          picks and picks[-1] == ("schedule", "海"), picks)

    # 锁必须释放：成功后再拿应能立刻获得
    check("J6 任务结束后锁已释放", lock.acquire(blocking=False))
    lock.release()
    del ap


def test_fill_template():
    import wp_apply as ap
    check("T1 替换 {w}/{h}",
          ap.fill_size_template("https://x.test/{w}/{h}.jpg", 1920, 1080)
          == "https://x.test/1920/1080.jpg")
    check("T2 仅 {w} 的 Pexels 模板",
          ap.fill_size_template("https://images.pexels.com/p.jpg?w={w}", 800, 600)
          == "https://images.pexels.com/p.jpg?w=800")
    raw = "https://x.test/a{b}c?w={w}&h={h}&fmt={fmt}"
    got = ap.fill_size_template(raw, 10, 20)
    check("T3 其它花括号保持原样（不用 str.format）",
          got == "https://x.test/a{b}c?w=10&h=20&fmt={fmt}", got)
    check("T4 无占位符原样返回",
          ap.fill_size_template("https://x.test/plain.jpg", 1, 2)
          == "https://x.test/plain.jpg")
    local = os.path.join(_TMP, "keep_{w}.jpg")
    item = {"full": local, "sid": "l1"}
    check("T5 本地路径不填模板",
          ap.resolve_download_url(item, 100, 100) == local)


def test_apply_success_and_unsplash():
    import wp_apply as ap
    fake = FakeHistory()
    _install_fake_history(fake)
    wall = tempfile.mkdtemp(prefix="wp_apply_wall_")
    counts = []
    fetches = []
    jpeg = _jpeg_bytes(40, 30)

    def fetch(url, timeout, retries):
        fetches.append((url, timeout, retries))
        return jpeg

    def prepare(data, w, h, path):
        with open(path, "wb") as f:
            f.write(data)
        return path

    item = {"sid": "nabc123", "label": "海", "author": "Ann-Marie",
            "full": "https://images.unsplash.com/x?w={w}&h={h}&ix={id}",
            "w": 4000, "h": 3000}
    r = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda sid: counts.append(sid),
                        screen_size=(1920, 1080))
    check("A1 手动成功返回 path/label/sid/screens/generated",
          r["ok"] and r["sid"] == "nabc123" and r["label"] == "海"
          and r["screens"] and r["generated"] and r["path"], r)
    check("A2 下载 URL 已填 {w}/{h} 且保留其它花括号",
          fetches and fetches[0][0] == "https://images.unsplash.com/x?w=1920&h=1080&ix={id}",
          fetches)
    check("A3 手动超时 60", fetches and fetches[0][1] == 60, fetches)
    check("A4 成功才计数 Unsplash", counts == ["nabc123"], counts)
    check("A5 成品名 pick_ 且作者去掉非字母数字",
          os.path.basename(r["path"]).startswith("pick_nabc123_AnnMarie_1920x1080"),
          r["path"])
    check("A6 apply_fitted 收到原图字节与成品路径",
          fake.calls and fake.calls[0][1] == r["path"] and fake.calls[0][0] == jpeg)

    fetches.clear()
    r2 = ap.apply_auto(item, wall, st={}, fetch=fetch, prepare=prepare,
                       apply_fitted=fake.apply_fitted,
                       count_download=lambda sid: counts.append(sid),
                       screen_size=(800, 600))
    check("A7 自动成品名 auto_ 且超时 45",
          r2["ok"] and os.path.basename(r2["path"]).startswith("auto_nabc123_800x600")
          and fetches[0][1] == 45, (r2["path"], fetches))


def test_apply_fail_no_count():
    import wp_apply as ap
    fake = FakeHistory()
    fake.fail = True
    wall = tempfile.mkdtemp(prefix="wp_apply_fail_")
    counts = []
    jpeg = _jpeg_bytes()

    def fetch(url, timeout, retries):
        return jpeg

    def prepare(data, w, h, path):
        with open(path, "wb") as f:
            f.write(data)

    item = {"sid": "nzzz", "label": "x", "author": "A",
            "full": "https://example.test/a.jpg"}
    r = ap.apply_item(item, wall, fetch=fetch, prepare=prepare,
                      apply_fitted=fake.apply_fitted,
                      count_download=lambda sid: counts.append(sid),
                      screen_size=(100, 80), st={})
    check("F1 应用失败 ok=False", r["ok"] is False and not r["screens"], r)
    check("F2 失败不触发 Unsplash 计数", counts == [], counts)

    def fetch_boom(url, timeout, retries):
        raise OSError("offline")

    counts.clear()
    r = ap.apply_item(item, wall, fetch=fetch_boom, prepare=prepare,
                      apply_fitted=fake.apply_fitted,
                      count_download=lambda sid: counts.append(sid),
                      screen_size=(100, 80), st={})
    check("F3 下载失败不计数", r["ok"] is False and counts == [], (r, counts))

    counts.clear()
    item2 = dict(item, sid="p99")
    fake.fail = False
    r = ap.apply_item(item2, wall, fetch=fetch, prepare=prepare,
                      apply_fitted=fake.apply_fitted,
                      count_download=lambda sid: counts.append(sid),
                      screen_size=(100, 80), st={})
    check("F4 非 Unsplash 成功仍走计数回调（由回调自己过滤）",
          r["ok"] and counts == ["p99"], counts)


def test_no_overwrite_user_history_fav():
    import wp_apply as ap
    fake = FakeHistory()
    _install_fake_history(fake)
    wall = tempfile.mkdtemp(prefix="wp_apply_prot_")
    jpeg = _jpeg_bytes()

    def fetch(url, timeout, retries):
        return jpeg

    def prepare(data, w, h, path):
        with open(path, "wb") as f:
            f.write(b"NEW:" + data[:8])

    item = {"sid": "p6", "label": "t", "author": "Bob",
            "full": "https://example.test/p6.jpg"}
    desired = os.path.join(wall, "pick_p6_Bob_64x48.jpg")
    with open(desired, "wb") as f:
        f.write(b"USER-ORIGINAL")
    r = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(64, 48))
    with open(desired, "rb") as f:
        leftover = f.read()
    check("P1 不覆盖用户已有同名文件",
          leftover == b"USER-ORIGINAL" and r["ok"]
          and os.path.abspath(r["path"]) != os.path.abspath(desired),
          (leftover, r.get("path")))

    # 历史引用
    hist_path = os.path.join(wall, "pick_p6_Bob_32x24.jpg")
    with open(hist_path, "wb") as f:
        f.write(b"HIST")
    fake.owned.add(os.path.normcase(os.path.abspath(hist_path)))
    st = {"wall_history": [{"path": hist_path, "label": "old"}]}
    r = ap.apply_manual(item, wall, st=st, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(32, 24))
    with open(hist_path, "rb") as f:
        hist_left = f.read()
    check("P2 不覆盖历史引用文件",
          hist_left == b"HIST" and os.path.abspath(r["path"]) != os.path.abspath(hist_path),
          (hist_left, r.get("path")))

    fav_path = os.path.join(wall, "pick_p6_Bob_16x12.jpg")
    with open(fav_path, "wb") as f:
        f.write(b"FAV")
    st = {"fav_meta": {"p6": {"full": fav_path}}}
    r = ap.apply_manual(item, wall, st=st, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(16, 12))
    with open(fav_path, "rb") as f:
        fav_left = f.read()
    check("P3 不覆盖收藏引用文件",
          fav_left == b"FAV" and os.path.abspath(r["path"]) != os.path.abspath(fav_path),
          (fav_left, r.get("path")))


def test_reuse_mine_and_secondary_guard():
    import wp_apply as ap
    fake = FakeHistory()
    _install_fake_history(fake)
    wall = tempfile.mkdtemp(prefix="wp_apply_reuse_")
    primary = os.path.join(wall, "holiday.jpg")
    _write_jpeg(primary, 80, 60, (1, 2, 3))
    user_mon = os.path.join(wall, "holiday_mon1_40x30.jpg")
    with open(user_mon, "wb") as f:
        f.write(b"USER-MON")

    fetches = []

    def fetch(url, timeout, retries):
        fetches.append(url)
        with open(url, "rb") as f:
            return f.read()

    written = []

    def prepare(data, w, h, path):
        written.append(path)
        with open(path, "wb") as f:
            f.write(data)

    item = {"sid": "lholiday", "label": "holiday", "author": "",
            "full": primary, "_src": "mine", "w": 80, "h": 60}
    r = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(80, 60))
    with open(user_mon, "rb") as f:
        mon_left = f.read()
    with open(primary, "rb") as f:
        prim_left = f.read()
    check("U1 复用遇同名用户副屏图时不原地套用",
          r["ok"] and r["reused"] is False
          and os.path.abspath(r["path"]) != os.path.abspath(primary),
          r)
    check("U2 用户副屏图内容未被覆盖", mon_left == b"USER-MON", mon_left)
    check("U3 用户主图未被改写", prim_left[:2] == b"\xff\xd8", prim_left[:4])

    # 无副屏冲突时可复用，且不把原图列入 generated
    os.remove(user_mon)
    written.clear()
    fake.calls.clear()
    r = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(80, 60))
    check("U4 无冲突时复用图库成品",
          r["ok"] and r["reused"] is True
          and os.path.abspath(r["path"]) == os.path.abspath(primary), r)
    check("U5 复用时不 prepare 覆盖原图", written == [], written)
    check("U6 复用原图不进入 generated",
          os.path.abspath(primary) not in [os.path.abspath(p) for p in r["generated"]],
          r["generated"])


def test_apply_lock_shared():
    import wp_apply as ap
    import wallpaper_picker_gui as G
    src = open(G.__file__, encoding="utf-8").read()
    check("K1 GUI 启动绑定 wp_apply.APPLY_LOCK",
          "_wp_apply.APPLY_LOCK" in src and ap.APPLY_LOCK is not None)


def test_schedule_delegates_match():
    import wp_scheduler as sch
    import wp_rotation as rot
    st = {"theme_sched_on": True, "rotation_mode": "schedule",
          "theme_sched_rules": [
              {"from": 0, "to": 24, "query": "风景"},
              {"from": 9, "to": 12, "query": "上午"}]}
    check("D1 scheduler 时段匹配委托 match_schedule",
          sch.sched_rule_match(st, hour=10) == rot.match_schedule(st, hour=10),
          (sch.sched_rule_match(st, hour=10), rot.match_schedule(st, hour=10)))
    st_off = {"theme_sched_on": False, "rotation_mode": "online",
              "theme_sched_rules": [{"from": 0, "to": 24, "query": "风景"}]}
    check("D2 非 schedule 且开关关闭不命中",
          sch.sched_rule_match(st_off, hour=10) == (None, ""))


def _restore_real_history():
    sys.modules.pop("wp_history", None)
    import wp_history
    import wp_apply as _ap
    _ap.wp_history = wp_history
    return wp_history


def test_finalize_records_before_cleanup():
    import wp_apply as ap
    hist = _restore_real_history()
    wall = tempfile.mkdtemp(prefix="wp_fin_wall_")
    path = os.path.join(wall, "pick_x.jpg")
    with open(path, "wb") as f:
        f.write(b"abc")
    st = {"wall_history": []}
    called = {"cleanup": 0}
    orig = hist.cleanup

    def wrapped(wall_dir, st, keep=40):
        called["cleanup"] += 1
        raise RuntimeError("cleanup boom")

    hist.cleanup = wrapped
    try:
        result = {"ok": True, "path": path, "label": "t", "sid": "p1",
                  "screens": {"M": path}, "generated": [], "snapshots": {}}
        ap.finalize_success(result, st, wall)
        check("H2 记账阶段不清理", called["cleanup"] == 0, called)
        ap.cleanup_after_save(wall, st)
    finally:
        hist.cleanup = orig
    check("H1 cleanup 失败仍已写入历史",
          st["wall_history"] and st["wall_history"][-1]["path"] == os.path.abspath(path),
          st.get("wall_history"))
    check("H2b 保存成功后才清理", called["cleanup"] == 1, called)


def test_gui_wiring_and_tk_view():
    """隔离 Tk：只建轮换视图控件，不创建完整 App，不设真实壁纸。"""
    import tkinter as tk
    import wp_rotation_view as view
    hist = _restore_real_history()

    root = tk.Tk()
    root.withdraw()
    try:
        st = {"rotation_mode": "favorites", "auto_rotate": False,
              "theme_sched_on": False}
        status = tk.StringVar(value="")
        picked = []
        parent = tk.Frame(root)
        _c, _s, buttons = view.build_mode_section(
            parent, st, lambda m: picked.append(m), status)
        check("U1 五种模式按钮齐全",
              set(buttons) == {"online", "favorites", "local", "mixed", "schedule"},
              list(buttons))
        buttons["mixed"]._command()
        check("U2 模式按钮回调可切换", "mixed" in picked, picked)
        view.build_history_section(parent, lambda: None)
        items = hist.history_for_gui({"wall_history": [
            {"path": "a.jpg", "label": "A", "ts": 1, "sid": "p1", "screens": {}}]})
        restored = []
        win = view.show_history_dialog(root, items, lambda e: restored.append(e))
        check("U3 历史对话框可打开", win is not None and win.winfo_exists())
        win.destroy()
        check("U4 show_wall_history 所需无参入口由视图提供",
              callable(view.show_history_dialog))
    finally:
        try:
            root.destroy()
        except Exception:
            pass

    # GUI 方法存在且委托真实模块（导入 GUI 但不建 App）
    import wallpaper_picker_gui as G
    check("G1 App.show_wall_history 无参方法存在",
          hasattr(G.App, "show_wall_history"))
    src_apply = open(G.__file__, encoding="utf-8").read()
    check("G2 GUI 不再调用 _gc_auto_walls", "_gc_auto_walls(" not in src_apply)
    check("G3 手动应用走 apply_manual", "apply_manual" in src_apply)
    check("G4 GUI 轮换委托 rotate_job", "rotate_job" in src_apply
          and "run_rotate_loop" in src_apply)
    src_rot = open(__import__("wp_rotation_view").__file__, encoding="utf-8").read()
    check("G5 历史回退走 wp_history.undo", "_wp_history.undo" in src_rot)


def test_external_mine_not_reused_and_local_unsplash():
    import wp_apply as ap
    fake = FakeHistory()
    _install_fake_history(fake)
    wall = tempfile.mkdtemp(prefix="wp_apply_ext_")
    outside = tempfile.mkdtemp(prefix="wp_user_pics_")
    primary = os.path.join(outside, "holiday.jpg")
    _write_jpeg(primary, 80, 60)
    jpeg = _jpeg_bytes(80, 60)

    def fetch(url, timeout, retries):
        if os.path.isfile(url):
            with open(url, "rb") as f:
                return f.read()
        return jpeg

    def prepare(data, w, h, path):
        with open(path, "wb") as f:
            f.write(data)

    item = {"sid": "lholiday", "label": "holiday", "author": "",
            "full": primary, "_src": "mine", "w": 80, "h": 60}
    r = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(80, 60))
    check("X1 外部本地图不复用为 wall_dir 外主路径",
          r["ok"] and r["reused"] is False
          and _inside(r["path"], wall)
          and os.path.abspath(r["path"]) != os.path.abspath(primary),
          r)
    leftover = os.listdir(outside)
    check("X2 用户原图目录未写入副屏文件",
          leftover == ["holiday.jpg"], leftover)

    counts = []
    fav = os.path.join(_TMP, "nlocal.jpg")
    _write_jpeg(fav, 40, 30)
    item2 = {"sid": "nabc999", "label": "fav", "full": fav, "_src": "fav",
             "_offline": True, "w": 40, "h": 30}
    r2 = ap.apply_manual(item2, wall, st={}, fetch=fetch, prepare=prepare,
                         apply_fitted=fake.apply_fitted,
                         count_download=lambda s: counts.append(s),
                         screen_size=(40, 30))
    check("X3 离线 Unsplash 本地副本不触发计数",
          r2["ok"] and counts == [], (r2, counts))


def _inside(path, directory):
    try:
        return os.path.commonpath([
            os.path.abspath(directory), os.path.abspath(path)
        ]) == os.path.abspath(directory)
    except ValueError:
        return False


def test_allocate_never_blind_timestamp():
    import wp_apply as ap
    fake = FakeHistory()
    _install_fake_history(fake)
    wall = tempfile.mkdtemp(prefix="wp_apply_names_")
    desired = os.path.join(wall, "pick_x.jpg")
    with open(desired, "wb") as f:
        f.write(b"U0")
    for i in range(2, 1001):
        with open(os.path.join(wall, "pick_x_%d.jpg" % i), "wb") as f:
            f.write(b"U")
    got = ap.allocate_output_path(desired, set())
    check("X4 1000 个同名后仍落到未占用且已核实路径",
          got != desired and not os.path.exists(got)
          and os.path.dirname(got) == wall, got)
    with open(desired, "rb") as f:
        check("X5 原用户文件未被时间戳回落覆盖", f.read() == b"U0")


def test_restore_group_stack():
    hist = _restore_real_history()
    st = {"wall_history": [
        {"path": "a.jpg", "label": "A", "ts": 1.0, "sid": "", "screens": {}},
        {"path": "b.jpg", "label": "B", "ts": 2.0, "sid": "", "screens": {}},
        {"path": "c.jpg", "label": "C", "ts": 3.0, "sid": "", "screens": {}},
    ]}
    orig = hist.restore

    def boom(entry):
        raise RuntimeError("restore fail")

    hist.restore = boom
    try:
        try:
            hist.restore_group(st, st["wall_history"][1])
            failed = False
        except RuntimeError:
            failed = True
        check("X6 restore_group 失败不动栈",
              failed and [e["path"] for e in st["wall_history"]] == ["a.jpg", "b.jpg", "c.jpg"],
              st["wall_history"])
    finally:
        hist.restore = orig

    hist.restore = lambda entry: "ok"
    try:
        note = hist.restore_group(st, st["wall_history"][1])
        check("X7 restore_group 成功截到该组",
              [e["path"] for e in st["wall_history"]] == ["a.jpg", "b.jpg"]
              and note == "ok",
              (st["wall_history"], note))
    finally:
        hist.restore = orig


def test_timer_success_saves_once_without_manual_flag():
    """真实接线：定时成功只保存一次，且不置手动成功信号。"""
    import wp_apply as ap
    import wp_scheduler as sch
    import wallpaper_picker_gui as G

    app = G.App.__new__(G.App)
    app._apply_lock = ap.APPLY_LOCK
    app.st = {"auto_rotate": True, "interval_min": 10,
              "last_rotate": 1000.0, "rotation_mode": "online",
              "wall_history": []}
    app.wall_dir = tempfile.mkdtemp(prefix="wp_wire_wall_")
    app._rotate_manual_ok = False
    app._ui = lambda fn: fn()
    app.status_var = type("S", (), {"set": lambda self, s: None})()
    saves = []
    app.save = lambda: saves.append(1) or True
    app._gallery_items = lambda: []

    def fake_choose(st, wall_dir, *, mode=None, query=None):
        return {"sid": "p1", "label": "t", "full": "https://example.test/1",
                "author": "A", "w": 8, "h": 8}

    def fake_apply(item, wall_dir, **kw):
        return {"ok": True, "path": os.path.join(wall_dir, "auto.jpg"),
                "label": "t", "sid": "p1", "screens": {"M": "p"},
                "generated": [], "snapshots": {}, "note": "", "error": ""}

    import wp_rotation as rot
    orig_choose = rot.choose_item
    orig_apply = ap.apply_item
    orig_fin = ap.finalize_success
    rot.choose_item = fake_choose
    ap.apply_item = fake_apply
    ap.finalize_success = lambda *a, **k: None
    try:
        clock = sch.RotateClock(app.st, now=2000.0)
        clock.last = 1000.0
        r = clock.tick(
            app.st, 2000.0, app._rotate_job,
            save_fn=app.save, time_fn=lambda: 2000.0)
        check("W3 定时成功 tick 返回 success", r["action"] == "success", r)
        check("W4 定时成功不置手动信号", app._rotate_manual_ok is False,
              app._rotate_manual_ok)
        check("W5 定时成功只保存一次", saves == [1], saves)
        last_after = app.st.get("last_rotate")
        r2 = clock.tick(
            app.st, 2005.0, app._rotate_job,
            save_fn=app.save, time_fn=lambda: 2005.0)
        check("W6 下个 tick 不因手动信号把基准再后推",
              r2["action"] == "wait" and app.st.get("last_rotate") == last_after,
              (r2, app.st.get("last_rotate"), last_after))

        saves.clear()
        app._rotate_manual_ok = False
        ok = app._rotate_job(manual=True)
        check("W7 立即换成功置手动信号并自行保存",
              ok is True and app._rotate_manual_ok is True and saves == [1],
              (ok, app._rotate_manual_ok, saves))
    finally:
        rot.choose_item = orig_choose
        ap.apply_item = orig_apply
        ap.finalize_success = orig_fin


def test_clock_interval_change_and_callbacks():
    import wp_scheduler as sch
    now = 60_000.0
    st = {"auto_rotate": True, "interval_min": 60, "last_rotate": now - 100}
    clock = sch.RotateClock(st, now=now)
    r = clock.tick(st, now, lambda: True, time_fn=lambda: now)
    check("N1 改间隔前按 60 分钟写 rotate_next_at",
          r["action"] == "wait" and st.get("rotate_next_at") == clock.last + 3600,
          (r, st.get("rotate_next_at"), clock.last))
    st["interval_min"] = 10
    r2 = clock.tick(st, now, lambda: True, time_fn=lambda: now)
    check("N2 改小 interval_min 后按新间隔重算 rotate_next_at",
          r2["action"] == "wait" and st.get("rotate_next_at") == clock.last + 600,
          (r2, st.get("rotate_next_at"), clock.last))

    hits = []
    stf = {"auto_rotate": True, "interval_min": 10, "last_rotate": now - 700}
    clockf = sch.RotateClock(stf, now=now)
    rf = clockf.tick(stf, now, lambda: False, time_fn=lambda: now,
                     on_state_change=lambda: hits.append("fail"))
    check("N3 失败 tick 通知 on_state_change",
          rf["action"] == "fail" and hits == ["fail"], (rf, hits))

    job_hits = []
    wall = tempfile.mkdtemp(prefix="wp_sched_cb_")

    def choose(st, wall_dir, *, mode=None, query=None):
        return {"sid": "p1", "label": "t", "full": "x", "author": "A",
                "w": 8, "h": 8}

    def apply_ok(item, wall_dir, **kw):
        return {"ok": True, "path": wall_dir + "/a.jpg", "label": "t",
                "sid": "p1", "screens": {"M": "p"}, "generated": [],
                "note": "", "error": ""}

    ok = sch.rotate_job({}, wall, lock=threading.Lock(), choose_item=choose,
                        apply_fn=apply_ok,
                        on_state_change=lambda: job_hits.append(1))
    check("N4 rotate_job inflight 起止与成功会通知回调",
          ok is True and len(job_hits) >= 2, (ok, job_hits))

    loop_hits = []
    ticks = {"n": 0}

    def stop():
        ticks["n"] += 1
        return ticks["n"] > 3

    stl = {"auto_rotate": True, "interval_min": 10, "last_rotate": now - 700}
    clockl = sch.RotateClock(stl, now=now)
    sch.run_rotate_loop(
        clockl, lambda: stl, lambda: False,
        sleep_fn=lambda _s: None, time_fn=lambda: now,
        stop_fn=stop, on_state_change=lambda: loop_hits.append(1),
        tick_sec=0)
    check("N5 run_rotate_loop 把 on_state_change 传给失败 tick",
          loop_hits, loop_hits)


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
    with open(WSC.SETTINGS_FILE, encoding="utf-8") as f:
        disk = json.load(f)
    leaked = {"next_rotate_attempt", "run_started_at", "rotate_inflight",
              "rotate_next_at", "rotate_fused"} & set(disk)
    check("SK1 纯内存换图字段不落盘",
          ok is True and not leaked, (ok, leaked, sorted(disk)))


def _mode_app(mode="online"):
    import wallpaper_picker_gui as G
    app = G.App.__new__(G.App)
    app.st = {"rotation_mode": mode, "theme_sched_on": mode == "schedule",
              "theme_sched_rules": []}
    app._mode_before_schedule = "online"
    app._mode_buttons = {}
    app.mode_status_var = type("V", (), {"set": lambda self, s: None})()
    status = {"msg": ""}
    app.status_var = type("S", (), {"set": lambda self, s: status.__setitem__("msg", s)})()
    app._set_status = lambda m: status.__setitem__("msg", m)
    app._refresh_mode_status = lambda: None
    app._refresh_sched_list = lambda: None
    sw = type("Sw", (), {"_on": mode == "schedule",
                         "get": lambda self: self._on,
                         "set": lambda self, v: setattr(self, "_on", bool(v))})()
    app.sched_switch = sw
    saves = []
    app.save = lambda: saves.append(1) or True
    app._status = status
    app._saves = saves
    return app


def test_sched_mode_roundtrip_and_rule_save():
    import wp_rotation_view as view
    labels = view.MODE_LABEL
    for mode in ("online", "favorites", "local", "mixed"):
        app = _mode_app(mode)
        app.sched_switch._on = True
        G = __import__("wallpaper_picker_gui")
        G.App.on_sched_toggle(app)
        check("S-%s 开启时段进入 schedule" % mode,
              app.st["rotation_mode"] == "schedule"
              and app._mode_before_schedule == mode
              and app.sched_switch.get() is True
              and app._saves == [1],
              (app.st, app._mode_before_schedule, app._saves))
        app.sched_switch._on = False
        app._saves.clear()
        G.App.on_sched_toggle(app)
        check("S-%s 关闭时段回到原模式并提示实际名称" % mode,
              app.st["rotation_mode"] == mode
              and labels[mode] in app._status["msg"]
              and "纯随机" not in app._status["msg"]
              and app.sched_switch.get() is False
              and app._saves == [1],
              (app.st["rotation_mode"], app._status, app._saves))

    app = _mode_app("favorites")
    backup = []
    app.st["theme_sched_rules"] = [{"from": 21, "to": 24, "query": "夜空"}]
    ok = app._apply_rotation_mode("schedule", rules_backup=backup)
    check("S-add 新增规则后进入时段且只保存一次",
          ok and app.st["rotation_mode"] == "schedule"
          and app._mode_before_schedule == "favorites"
          and app.sched_switch.get() is True
          and app._saves == [1]
          and app.st["theme_sched_rules"][0]["query"] == "夜空",
          (app.st, app._saves))

    app = _mode_app("local")
    app.save = lambda: False
    app.sched_switch._on = True
    G = __import__("wallpaper_picker_gui")
    G.App.on_sched_toggle(app)
    check("S-fail 开启保存失败恢复原模式与开关",
          app.st["rotation_mode"] == "local"
          and app.sched_switch.get() is False
          and "已切换" not in app._status["msg"],
          (app.st, app.sched_switch.get(), app._status))

    app = _mode_app("mixed")
    app.st["theme_sched_rules"] = []
    backup = []
    app.st["theme_sched_rules"] = [{"from": 8, "to": 10, "query": "晨"}]
    app.save = lambda: False
    ok = app._apply_rotation_mode("schedule", rules_backup=backup)
    check("S-addfail 新增规则保存失败恢复规则与模式",
          ok is False and app.st["rotation_mode"] == "mixed"
          and app.st["theme_sched_rules"] == []
          and app.sched_switch.get() is False,
          (ok, app.st))

    src = open(__import__("wp_rotation_view").__file__, encoding="utf-8").read()
    check("S-src 新增规则走共用入口并带规则备份",
          '_set_rotation_mode("schedule", rules_backup=backup)' in src)

    # SwitchPill.set 不回调，避免同步开关时递归
    import tkinter as tk
    from wp_widgets import SwitchPill
    root = tk.Tk()
    root.withdraw()
    hits = []
    try:
        pill = SwitchPill(root, value=False, command=lambda: hits.append(1))
        pill.set(True)
        check("S-set 开关 set 不触发 command", hits == [] and pill.get() is True, hits)
    finally:
        root.destroy()


def test_save_fail_restart_and_failed_ownership():
    import wp_apply as ap
    import wp_scheduler as sch
    hist = _restore_real_history()
    wall = tempfile.mkdtemp(prefix="wp_savefail_wall_")
    jpeg = _jpeg_bytes(32, 24)

    def fetch(url, timeout, retries):
        return jpeg

    def prepare(data, w, h, path):
        with open(path, "wb") as f:
            f.write(b"ROUND1:" + data[:4])

    item = {"sid": "p88", "label": "a", "author": "Ann",
            "full": "https://example.test/a.jpg"}
    fake_screens = {}

    def fit_ok(data, path):
        fake_screens["p"] = path
        return {"M": os.path.abspath(path)}

    r1 = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                         apply_fitted=fit_ok, count_download=lambda s: None,
                         screen_size=(32, 24))
    check("F5 首次生成成功", r1["ok"] and os.path.isfile(r1["path"]), r1)
    st = {"wall_history": []}
    ap.finalize_success(r1, st, wall)
    first = r1["path"]
    with open(first, "rb") as f:
        old = f.read()

    # 模拟保存失败后重启：历史未落盘，同名已登记文件仍在
    st_restart = {"wall_history": []}
    r2 = ap.apply_manual(item, wall, st=st_restart, fetch=fetch, prepare=prepare,
                         apply_fitted=fit_ok, count_download=lambda s: None,
                         screen_size=(32, 24))
    with open(first, "rb") as f:
        kept = f.read()
    check("F6 重启后同名已登记主成品不被原地覆盖",
          r2["ok"] and os.path.abspath(r2["path"]) != os.path.abspath(first)
          and kept == old, (r2.get("path"), first, kept, old))

    def fit_fail(data, path):
        return {}

    r3 = ap.apply_manual(item, wall, st={}, fetch=fetch, prepare=prepare,
                         apply_fitted=fit_fail, count_download=lambda s: None,
                         screen_size=(40, 30))
    check("F7 应用失败仍登记本轮主成品",
          r3["ok"] is False and r3.get("generated")
          and hist.can_overwrite_generated(r3["generated"][0]),
          r3)

    ui = []
    saves = []
    stj = {"rotation_mode": "online", "last_rotate": 1}

    def choose(st, wall_dir, *, mode=None, query=None):
        return item

    ok = sch.rotate_job(stj, wall, lock=__import__("threading").Lock(),
                        choose_item=choose, apply_fn=lambda *a, **k: r1,
                        save_fn=lambda: False, ui_fn=ui.append)
    check("F8 保存失败不报已换上成功",
          ok is True and ui and "未能保存" in ui[-1] and "已换上" not in ui[-1],
          (ok, ui))


def test_real_prepare_temp_only():
    """用真实 prepare_wallpaper 写临时目录，apply_fitted 仍是替身。"""
    import wp_apply as ap
    fake = FakeHistory()
    wall = tempfile.mkdtemp(prefix="wp_apply_prep_")
    jpeg = _jpeg_bytes(64, 48, (9, 8, 7))

    def fetch(url, timeout, retries):
        return jpeg

    item = {"sid": "p77", "label": "prep", "author": "Zed",
            "full": "https://example.test/z.jpg"}
    r = ap.apply_manual(item, wall, st={}, fetch=fetch,
                        apply_fitted=fake.apply_fitted,
                        count_download=lambda s: None,
                        screen_size=(40, 30))
    check("W1 真实裁剪写入临时成品",
          r["ok"] and os.path.isfile(r["path"]) and os.path.getsize(r["path"]) > 0, r)
    from PIL import Image
    im = Image.open(r["path"])
    check("W2 成品尺寸等于目标屏", im.size == (40, 30), im.size)


def main():
    tests = [
        test_no_gui_import,
        test_sched_match,
        test_interval,
        test_clock_wait_and_success,
        test_clock_backoff_and_fuse,
        test_clock_lock_busy,
        test_clock_manual_reset_and_off,
        test_clock_card_apply_clears_fuse,
        test_gallery_pick_avoids_recent,
        test_clock_first_run_last_zero,
        test_rotate_job_three_state,
        test_fill_template,
        test_apply_success_and_unsplash,
        test_apply_fail_no_count,
        test_no_overwrite_user_history_fav,
        test_reuse_mine_and_secondary_guard,
        test_apply_lock_shared,
        test_schedule_delegates_match,
        test_finalize_records_before_cleanup,
        test_gui_wiring_and_tk_view,
        test_external_mine_not_reused_and_local_unsplash,
        test_allocate_never_blind_timestamp,
        test_restore_group_stack,
        test_timer_success_saves_once_without_manual_flag,
        test_sched_mode_roundtrip_and_rule_save,
        test_save_fail_restart_and_failed_ownership,
        test_real_prepare_temp_only,
        test_clock_interval_change_and_callbacks,
        test_runtime_keys_not_saved,
    ]
    for fn in tests:
        try:
            fn()
        except Exception:
            FAILS.append(fn.__name__)
            print("FAIL  %s  EXC\n%s" % (fn.__name__, traceback.format_exc()))
    print("")
    print("RESULT  pass=%d  fail=%d" % (len(PASSES), len(FAILS)))
    if FAILS:
        print("FAILED:")
        for n in FAILS:
            print("  - " + n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
