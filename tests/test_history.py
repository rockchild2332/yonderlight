# -*- coding: utf-8 -*-
"""历史 / 多屏成功映射 / 成品登记与清理。

跑法：
    python tests/test_history.py

隔离：WP_DATA_DIR 与 APPDATA 必须在任何项目 import 之前指向临时目录。
COM / 注册表 / SPI 全部 mock，禁止改真实桌面。
"""
import io
import os
import sys
import tempfile
import threading
import time

_TMP_DATA = tempfile.mkdtemp(prefix="wp_hist_data_")
_TMP_APP = tempfile.mkdtemp(prefix="wp_hist_appdata_")
_TMP_WALL = tempfile.mkdtemp(prefix="wp_hist_wall_")
os.environ["WP_DATA_DIR"] = _TMP_DATA
os.environ["APPDATA"] = _TMP_APP

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

from PIL import Image

import wp_wall as W
import wp_history as H

FAILS = []


def chk(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _jpeg_bytes(w=64, h=48, color=(20, 80, 160)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _write_jpeg(path, w=32, h=24, color=(10, 20, 30)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    Image.new("RGB", (w, h), color).save(path, "JPEG", quality=85)
    return path


class FakeDesktop:
    """替换 wp_wall 的系统入口，记录每次按屏设置。"""

    def __init__(self, monitors, fail_ids=None, boom_ids=None):
        self.monitors = list(monitors)
        self.fail_ids = set(fail_ids or [])
        self.boom_ids = set(boom_ids or [])
        self.applied = []
        self.win_calls = []
        self._orig = {}

    def install(self):
        names = ("list_monitors", "set_wallpaper_per_monitor", "set_wallpaper_win",
                 "_desktop_wallpaper", "_set_wallpaper_smart_impl",
                 "set_wallpaper_smart", "prepare_wallpaper")
        # 只备份，按需替换。prepare 默认真跑，用小图。
        for n in ("list_monitors", "set_wallpaper_win", "_desktop_wallpaper"):
            self._orig[n] = getattr(W, n)
        W.list_monitors = lambda: list(self.monitors)
        W._desktop_wallpaper = lambda: None

        def _win(path):
            self.win_calls.append(path)
            W.LAST_PARTIAL_FAIL = []
            return True

        W.set_wallpaper_win = _win

        orig_pm = W.set_wallpaper_per_monitor
        self._orig["set_wallpaper_per_monitor"] = orig_pm

        def _pm(path_map):
            failed = []
            ok_n = 0
            for mid, p in path_map.items():
                if mid in self.boom_ids:
                    failed.append(mid)
                    continue
                if mid in self.fail_ids:
                    failed.append(mid)
                    continue
                ok_n += 1
                self.applied.append((mid, os.path.abspath(p) if p else p))
            W.LAST_PARTIAL_FAIL = list(failed)
            return ok_n

        W.set_wallpaper_per_monitor = _pm
        return self

    def restore(self):
        for n, v in self._orig.items():
            setattr(W, n, v)


def _monitors_primary_second():
    return [
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
    ]


def test_primary_not_first_and_success_map():
    fake = FakeDesktop(_monitors_primary_second()).install()
    try:
        data = _jpeg_bytes(200, 120)
        primary = os.path.join(_TMP_WALL, "pick_main_1920x1080.jpg")
        snap = H.snapshot_target(primary)
        W.prepare_wallpaper(data, 1920, 1080, primary)
        claimed_user = H.register_generated(primary, snap)
        chk("H1 新生成主图可以登记", claimed_user is True)

        applied = W.apply_fitted(data, primary)
        chk("H2 apply_fitted 返回成功映射", isinstance(applied, dict) and len(applied) == 2, applied)
        chk("H3 主屏不是枚举第一项时主图仍给 PRI",
            os.path.normcase(applied.get("PRI", "")) == os.path.normcase(os.path.abspath(primary)),
            applied)
        sec_path = applied.get("SEC", "")
        chk("H4 副屏拿到独立成品", bool(sec_path) and os.path.isfile(sec_path)
            and os.path.normcase(sec_path) != os.path.normcase(os.path.abspath(primary)),
            sec_path)
        chk("H5 副屏成品已登记", H._norm(sec_path) in H.registered_files(), H.registered_files())
        chk("H6 旧 fits API 仍返回 bool",
            W.set_wallpaper_per_monitor_fits(data, primary) is True)
    finally:
        fake.restore()


def test_partial_success_map_and_retry():
    mons = [
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]
    fake = FakeDesktop(mons).install()
    orig_pm = W.set_wallpaper_per_monitor

    def _pm_first_fail(path_map):
        # 副屏专属成品失败，补设主屏图时成功。
        failed = []
        ok_n = 0
        for mid, p in path_map.items():
            ap = os.path.abspath(p) if p else p
            if mid == "SEC" and ap and "_mon" in os.path.basename(ap):
                failed.append(mid)
                continue
            ok_n += 1
            fake.applied.append((mid, ap))
        W.LAST_PARTIAL_FAIL = list(failed)
        return ok_n

    W.set_wallpaper_per_monitor = _pm_first_fail
    try:
        data = _jpeg_bytes()
        primary = os.path.join(_TMP_WALL, "auto_part_1920x1080.jpg")
        W.prepare_wallpaper(data, 64, 48, primary)
        applied = W.apply_fitted(data, primary)
        # 副屏第一次失败，补设主屏图成功 → 映射里 SEC 应为主图路径
        chk("H7 部分失败补设后成功映射含两屏", set(applied) == {"PRI", "SEC"}, applied)
        chk("H8 补设成功的副屏记主屏图路径",
            os.path.normcase(applied.get("SEC", "")) == os.path.normcase(os.path.abspath(primary)),
            applied)
        chk("H9 补设后 LAST_PARTIAL_FAIL 为空", W.LAST_PARTIAL_FAIL == [], W.LAST_PARTIAL_FAIL)
    finally:
        W.set_wallpaper_per_monitor = orig_pm
        fake.restore()

    fake2 = FakeDesktop(mons, fail_ids={"SEC"}).install()
    # 让补设也失败：fail_ids 一直包含 SEC
    try:
        data = _jpeg_bytes()
        primary = os.path.join(_TMP_WALL, "auto_part2_1920x1080.jpg")
        W.prepare_wallpaper(data, 64, 48, primary)
        applied = W.apply_fitted(data, primary)
        chk("H10 补设仍失败则成功映射不含该屏", "SEC" not in applied and "PRI" in applied, applied)
        chk("H11 仍失败屏留在 LAST_PARTIAL_FAIL", "SEC" in W.LAST_PARTIAL_FAIL, W.LAST_PARTIAL_FAIL)
    finally:
        fake2.restore()


def test_user_original_not_claimed():
    user = os.path.join(_TMP_WALL, "holiday.jpg")
    _write_jpeg(user, color=(200, 10, 10))
    snap = H.snapshot_target(user)
    chk("H12 用户原图快照 existed 且非 ours", snap["existed"] is True and snap["ours"] is False, snap)
    ok = H.register_generated(user, snap)
    chk("H13 既有用户原图拒绝认领", ok is False)
    chk("H14 用户原图未进入登记表", H._norm(user) not in H.registered_files())
    ok2 = H.register_generated(user, None)
    chk("H15 无快照也不能认领未登记用户文件", ok2 is False)

    # 传入主图是用户原图：apply_fitted 不得认领
    fake = FakeDesktop([{"id": "PRI", "rect": (0, 0, 800, 600)}]).install()
    try:
        W.apply_fitted(_jpeg_bytes(), user)
        chk("H16 apply_fitted 不认领传入的用户主图",
            H._norm(user) not in H.registered_files())
        chk("H17 用户原图仍在", os.path.isfile(user))
    finally:
        fake.restore()


def test_fingerprint_protects_replacement():
    path = os.path.join(_TMP_WALL, "pick_fp_10x10.jpg")
    snap = H.snapshot_target(path)
    _write_jpeg(path, color=(1, 2, 3))
    chk("H18 新文件登记成功", H.register_generated(path, snap) is True)
    # 用户用另一张图替换同名文件
    _write_jpeg(path, color=(250, 250, 10))
    st = {"wall_history": [], "fav_meta": {}}
    deleted = H.cleanup(_TMP_WALL, st, keep=0)
    chk("H19 同名用户替换后不得删除", os.path.isfile(path) and path not in deleted, deleted)
    chk("H20 指纹不符后取消登记", H._norm(path) not in H.registered_files())


def test_record_compat_and_gui_list():
    st = {"wall_history": [{"path": r"C:\old.jpg", "label": "旧", "ts": 1}]}
    screens = {"PRI": os.path.join(_TMP_WALL, "a.jpg"),
               "SEC": os.path.join(_TMP_WALL, "a_mon1.jpg")}
    H.record(st, screens["PRI"], "新图", "p123", screens)
    hist = st["wall_history"]
    chk("H21 旧条目仍保留", hist[0]["path"] == r"C:\old.jpg" and hist[0]["label"] == "旧")
    last = hist[-1]
    chk("H22 新条目兼容 path/label/ts",
        last.get("path") and last.get("label") == "新图" and last.get("ts"), last)
    chk("H23 新条目含 sid 与 screens",
        last.get("sid") == "p123" and last.get("screens") == screens, last)
    gui = H.history_for_gui(st)
    chk("H24 GUI 列表简洁且含旧字段",
        gui[0]["path"] == r"C:\old.jpg" and gui[0]["screens"] == {}
        and gui[-1]["sid"] == "p123" and "screens" in gui[-1], gui)
    for i in range(25):
        H.record(st, os.path.join(_TMP_WALL, f"n{i}.jpg"), f"L{i}", f"s{i}",
                 {"PRI": os.path.join(_TMP_WALL, f"n{i}.jpg")})
    chk("H25 历史最多 20 组", len(st["wall_history"]) == 20, len(st["wall_history"]))


def test_restore_and_undo_commit():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "g1.jpg"), color=(11, 11, 11))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "g2.jpg"), color=(22, 22, 22))
    s1 = _write_jpeg(os.path.join(_TMP_WALL, "g1_mon1_1280x720.jpg"), color=(12, 12, 12))
    s2 = _write_jpeg(os.path.join(_TMP_WALL, "g2_mon1_1280x720.jpg"), color=(23, 23, 23))
    mons = [
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]
    fake = FakeDesktop(mons).install()
    try:
        st = {"wall_history": []}
        H.record(st, p1, "一组", "a", {"PRI": p1, "SEC": s1})
        H.record(st, p2, "二组", "b", {"PRI": p2, "SEC": s2})
        note = H.restore(st["wall_history"][0])
        chk("H26 restore 成功返回字符串后缀", isinstance(note, str), note)
        applied_ids = {mid for mid, _ in fake.applied}
        chk("H27 按屏恢复到对应路径",
            ("PRI", os.path.abspath(p1)) in fake.applied
            and ("SEC", os.path.abspath(s1)) in fake.applied, fake.applied)

        before = [dict(e) for e in st["wall_history"]]
        # 整组失败：两屏都失败且 smart 也失败
        fake.fail_ids = {"PRI", "SEC"}
        orig_smart = W.set_wallpaper_smart

        def _fail_smart(path):
            return False

        W.set_wallpaper_smart = _fail_smart
        raised = False
        try:
            H.undo(st)
        except Exception:
            raised = True
        chk("H28 整组回退失败抛异常", raised)
        chk("H29 整组回退失败不提交栈",
            [e.get("path") for e in st["wall_history"]] == [e.get("path") for e in before],
            st["wall_history"])
        W.set_wallpaper_smart = orig_smart
        fake.fail_ids = set()
        fake.applied.clear()
        note2 = H.undo(st)
        chk("H30 回退成功才提交，栈顶变为上一组",
            len(st["wall_history"]) == 1 and st["wall_history"][-1]["path"] == os.path.abspath(p1),
            st["wall_history"])
        chk("H31 undo 返回中文后缀字符串", isinstance(note2, str), note2)
    finally:
        fake.restore()


def test_restore_missing_screen_image_and_topology():
    p = _write_jpeg(os.path.join(_TMP_WALL, "topo.jpg"), color=(3, 4, 5))
    gone = os.path.join(_TMP_WALL, "missing_mon.jpg")
    fake = FakeDesktop([{"id": "PRI", "rect": (0, 0, 1920, 1080)}]).install()
    try:
        entry = {"path": p, "label": "t", "ts": 1, "sid": "x",
                 "screens": {"PRI": p, "OLDSEC": gone}}
        note = H.restore(entry)
        chk("H32 缺屏有中文降级提示", "缺少" in note and "显示器" in note, note)
        chk("H33 仍在的屏被恢复", ("PRI", os.path.abspath(p)) in fake.applied, fake.applied)
    finally:
        fake.restore()

    fake2 = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "NEW", "rect": (1920, 0, 1024, 768)},
    ]).install()
    try:
        entry = {"path": p, "label": "t", "screens": {"PRI": p}}
        note = H.restore(entry)
        chk("H34 拓扑新增屏有提示", "新增" in note, note)
        chk("H35 新屏套用本组主图",
            ("NEW", os.path.abspath(p)) in fake2.applied, fake2.applied)
    finally:
        fake2.restore()

    fake3 = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    try:
        missing = os.path.join(_TMP_WALL, "no_such.jpg")
        entry = {"path": p, "screens": {"PRI": p, "SEC": missing}}
        note = H.restore(entry)
        chk("H36 缺图有中文降级提示", "缺少" in note and "图片" in note, note)
        chk("H37 缺图时至少主屏仍恢复", ("PRI", os.path.abspath(p)) in fake3.applied, fake3.applied)
        chk("H37b 缺图副屏已实际降级到本组主图",
            ("SEC", os.path.abspath(p)) in fake3.applied, fake3.applied)
    finally:
        fake3.restore()

    raised = False
    try:
        H.restore({"path": os.path.join(_TMP_WALL, "absent.jpg"), "screens": {}})
    except Exception:
        raised = True
    chk("H38 旧条目主图缺失则 restore 抛异常", raised)


def test_restore_partial_fail_suffix():
    p = _write_jpeg(os.path.join(_TMP_WALL, "pf.jpg"))
    s = _write_jpeg(os.path.join(_TMP_WALL, "pf_mon.jpg"))
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ], fail_ids={"SEC"}).install()
    try:
        note = H.restore({"path": p, "screens": {"PRI": p, "SEC": s}})
        chk("H39 部分失败 restore 返回含失败提示的后缀",
            isinstance(note, str) and ("未能应用" in note or "SEC" in str(W.LAST_PARTIAL_FAIL)),
            note)
        chk("H39b 部分失败用结构化标记而非文案",
            H.restore_incomplete() is True and "SEC" in H.LAST_RESTORE_FAIL,
            (H.LAST_RESTORE_FAIL, note))
    finally:
        fake.restore()


def test_cleanup_protects_refs_and_legacy():
    wall = tempfile.mkdtemp(prefix="wp_hist_clean_")
    # 旧包未登记产物
    legacy = _write_jpeg(os.path.join(wall, "auto_legacy_1x1.jpg"), color=(9, 9, 9))
    user = _write_jpeg(os.path.join(wall, "my_photo.jpg"), color=(8, 8, 8))

    generated = []
    for i in range(5):
        p = os.path.join(wall, f"auto_g{i}_10x10.jpg")
        snap = H.snapshot_target(p)
        _write_jpeg(p, color=(i, i, i))
        H.register_generated(p, snap)
        generated.append(p)
        time.sleep(0.02)

    sec = os.path.join(wall, "auto_g0_10x10_mon1_8x8.jpg")
    snap = H.snapshot_target(sec)
    _write_jpeg(sec, color=(7, 7, 7))
    H.register_generated(sec, snap)

    fav = os.path.join(wall, "fav_keep.jpg")
    snap = H.snapshot_target(fav)
    _write_jpeg(fav, color=(6, 6, 6))
    H.register_generated(fav, snap)

    st = {
        "wall_history": [{
            "path": generated[0],
            "label": "h",
            "ts": 1,
            "screens": {"PRI": generated[0], "SEC": sec},
        }],
        "fav_meta": {"p1": {"full": fav, "saved_file": os.path.basename(fav)}},
        "favorites": ["p1"],
    }
    deleted = H.cleanup(wall, st, keep=1)
    chk("H40 历史主图受保护", os.path.isfile(generated[0]))
    chk("H41 历史副屏受保护", os.path.isfile(sec))
    chk("H42 收藏路径受保护", os.path.isfile(fav))
    chk("H43 旧包未登记产物不删", os.path.isfile(legacy))
    chk("H44 用户原图不删", os.path.isfile(user))
    chk("H45 未引用登记成品可按阈值清理",
        any(not os.path.isfile(p) for p in generated[1:]), deleted)
    chk("H46 清理未误删受保护文件",
        generated[0] not in deleted and sec not in deleted and fav not in deleted, deleted)


def test_cleanup_path_escape():
    wall = tempfile.mkdtemp(prefix="wp_hist_esc_")
    outside_dir = tempfile.mkdtemp(prefix="wp_hist_out_")
    outside = _write_jpeg(os.path.join(outside_dir, "secret.jpg"), color=(1, 9, 1))
    snap = H.snapshot_target(outside)
    # 即便误登记了目录外文件，cleanup 也不得删
    H.register_generated(outside, snap)
    escaped = os.path.join(wall, "..", os.path.basename(outside_dir), "secret.jpg")
    st = {"wall_history": [{"path": escaped, "screens": {"PRI": escaped}}],
          "fav_meta": {"z": {"full": os.path.join(wall, "..", "secret.jpg")}}}
    deleted = H.cleanup(wall, st, keep=0)
    chk("H47 设置路径越界不得删除目录外文件", os.path.isfile(outside), deleted)
    chk("H48 cleanup 不把越界路径当成本目录候选删除", outside not in deleted, deleted)

    inside = os.path.join(wall, "auto_in.jpg")
    snap = H.snapshot_target(inside)
    _write_jpeg(inside)
    H.register_generated(inside, snap)
    H.cleanup(wall, {"wall_history": [], "fav_meta": {}}, keep=0)
    chk("H49 目录内未引用登记文件在 keep=0 时可删", not os.path.isfile(inside))


def test_secondary_does_not_overwrite_user_file():
    wall = tempfile.mkdtemp(prefix="wp_hist_sec_")
    primary = os.path.join(wall, "pick_u_100x80.jpg")
    data = _jpeg_bytes(120, 90)
    snap = H.snapshot_target(primary)
    W.prepare_wallpaper(data, 100, 80, primary)
    H.register_generated(primary, snap)
    # 占用默认副屏名的用户文件
    user_sec = os.path.join(wall, "pick_u_100x80_mon1_50x40.jpg")
    _write_jpeg(user_sec, 50, 40, color=(255, 0, 0))
    before = H.file_fingerprint(user_sec)
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 100, 80)},
        {"id": "SEC", "rect": (100, 0, 50, 40)},
    ]).install()
    try:
        applied = W.apply_fitted(data, primary)
        after = H.file_fingerprint(user_sec)
        chk("H50 副屏默认名被用户占用时不覆盖用户文件", before == after, (before, after))
        chk("H51 副屏改写到备用成品路径",
            applied.get("SEC") and os.path.normcase(applied["SEC"]) != os.path.normcase(user_sec),
            applied)
        chk("H52 用户占用文件仍未登记", H._norm(user_sec) not in H.registered_files())
    finally:
        fake.restore()


def test_lock_consistency():
    order = []
    orig_pm = W.set_wallpaper_per_monitor
    orig_lm = W.list_monitors
    orig_prep = W.prepare_wallpaper
    orig_smart = W._set_wallpaper_smart_impl
    orig_win = W.set_wallpaper_win

    def slow_pm(path_map):
        order.append(("enter", threading.current_thread().name))
        time.sleep(0.25)
        order.append(("exit", threading.current_thread().name))
        W.LAST_PARTIAL_FAIL = []
        return len(path_map)

    try:
        W.list_monitors = lambda: [
            {"id": "PRI", "rect": (0, 0, 100, 80)},
            {"id": "SEC", "rect": (100, 0, 50, 40)},
        ]
        W.set_wallpaper_per_monitor = slow_pm
        W.prepare_wallpaper = lambda *a, **k: None
        W._set_wallpaper_smart_impl = lambda p, *a, **k: True
        W.set_wallpaper_win = lambda p: (_ for _ in ()).throw(
            AssertionError("test touched real set_wallpaper_win"))
        t1 = threading.Thread(target=lambda: W.apply_fitted(b"x", os.path.join(_TMP_WALL, "lk1.jpg")),
                              name="ap-1")
        t1.start()
        deadline = time.time() + 2
        while not order and time.time() < deadline:
            time.sleep(0.02)
        t2 = threading.Thread(target=lambda: W.apply_fitted(b"x", os.path.join(_TMP_WALL, "lk2.jpg")),
                              name="ap-2")
        t2.start()
        t1.join(5)
        t2.join(5)
        seq_ok = (len(order) == 4
                  and order[0][0] == "enter" and order[1][0] == "exit"
                  and order[2][0] == "enter" and order[3][0] == "exit"
                  and order[0][1] == order[1][1] and order[2][1] == order[3][1])
        chk("H53 apply_fitted 与设壁纸共用锁，跨线程不交错", seq_ok, order)
        chk("H54 _SET_LOCK 仍是 RLock", isinstance(W._SET_LOCK, type(threading.RLock())))
    finally:
        W.set_wallpaper_per_monitor = orig_pm
        W.list_monitors = orig_lm
        W.prepare_wallpaper = orig_prep
        W._set_wallpaper_smart_impl = orig_smart
        W.set_wallpaper_win = orig_win


def test_secondary_never_overwrites_existing():
    wall = tempfile.mkdtemp(prefix="wp_hist_sec2_")
    primary = os.path.join(wall, "pick_keep_100x80.jpg")
    data = _jpeg_bytes(120, 90)
    snap = H.snapshot_target(primary)
    W.prepare_wallpaper(data, 100, 80, primary)
    H.register_generated(primary, snap)
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 100, 80)},
        {"id": "SEC", "rect": (100, 0, 50, 40)},
    ]).install()
    try:
        first = W.apply_fitted(data, primary)
        sec1 = first.get("SEC")
        chk("H57 首次副屏成品存在", bool(sec1) and os.path.isfile(sec1), first)
        fp1 = H.file_fingerprint(sec1)
        H.record({"wall_history": []}, primary, "keep", "p", first)
        st = {"wall_history": [{"path": primary, "screens": first}]}
        second = W.apply_fitted(data, primary)
        sec2 = second.get("SEC")
        chk("H58 已在历史中的副屏成品不被覆盖",
            H.file_fingerprint(sec1) == fp1 and os.path.isfile(sec1), (sec1, sec2))
        chk("H59 再次生成使用新的唯一副屏名",
            sec2 and os.path.normcase(sec2) != os.path.normcase(sec1)
            and os.path.isfile(sec2), (sec1, sec2))
        chk("H60 唯一名仍以 _monN_WxH.jpg 结尾",
            str(sec2).lower().endswith("_mon1_50x40.jpg"), sec2)
        H.cleanup(wall, st, keep=40)
        chk("H61 历史引用的旧副屏清理后仍在", os.path.isfile(sec1))
    finally:
        fake.restore()


def test_secondary_unique_after_many_collisions():
    wall = tempfile.mkdtemp(prefix="wp_hist_many_")
    primary = os.path.join(wall, "pick_many_100x80.jpg")
    data = _jpeg_bytes(120, 90)
    snap = H.snapshot_target(primary)
    W.prepare_wallpaper(data, 100, 80, primary)
    H.register_generated(primary, snap)
    occupied = []
    default = os.path.join(wall, "pick_many_100x80_mon1_50x40.jpg")
    _write_jpeg(default, 50, 40, color=(1, 1, 1))
    occupied.append(default)
    for n in range(1, 56):
        p = os.path.join(wall, f"pick_many_100x80_{n}_mon1_50x40.jpg")
        _write_jpeg(p, 50, 40, color=(2, 2, 2))
        occupied.append(p)
    before = {p: H.file_fingerprint(p) for p in occupied}
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 100, 80)},
        {"id": "SEC", "rect": (100, 0, 50, 40)},
    ]).install()
    try:
        applied = W.apply_fitted(data, primary)
        sec = applied.get("SEC", "")
        chk("H62 超过 50 个同名占用后仍选出未占用路径",
            sec and os.path.isfile(sec)
            and os.path.normcase(sec) not in {os.path.normcase(p) for p in occupied},
            sec)
        chk("H63 碰撞后文件名仍以 _mon1_50x40.jpg 结尾",
            str(sec).lower().endswith("_mon1_50x40.jpg"), sec)
        chk("H64 已占用文件均未被覆盖",
            all(H.file_fingerprint(p) == before[p] for p in occupied))
    finally:
        fake.restore()


def test_secondary_degrade_when_history_unavailable():
    wall = tempfile.mkdtemp(prefix="wp_hist_nohist_")
    primary = os.path.join(wall, "pick_noh_100x80.jpg")
    data = _jpeg_bytes(120, 90)
    W.prepare_wallpaper(data, 100, 80, primary)
    user_sec = os.path.join(wall, "pick_noh_100x80_mon1_50x40.jpg")
    _write_jpeg(user_sec, 50, 40, color=(9, 0, 0))
    before = H.file_fingerprint(user_sec)
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 100, 80)},
        {"id": "SEC", "rect": (100, 0, 50, 40)},
    ]).install()
    import builtins
    real_import = builtins.__import__

    def boom_import(name, *a, **k):
        if name == "wp_history":
            raise ImportError("simulated history unavailable")
        return real_import(name, *a, **k)

    builtins.__import__ = boom_import
    try:
        applied = W.apply_fitted(data, primary)
        after = H.file_fingerprint(user_sec)
        chk("H65 历史模块不可用时不覆盖已有副屏名", before == after, (before, after))
        sec = applied.get("SEC", "")
        chk("H66 历史模块不可用时仍写到唯一新文件",
            sec and os.path.isfile(sec)
            and os.path.normcase(sec) != os.path.normcase(user_sec)
            and str(sec).lower().endswith("_mon1_50x40.jpg"), applied)
    finally:
        builtins.__import__ = real_import
        fake.restore()


def test_register_snapshot_strict():
    a = os.path.join(_TMP_WALL, "snap_a.jpg")
    b = os.path.join(_TMP_WALL, "snap_b.jpg")
    snap_a = H.snapshot_target(a)
    snap_b = H.snapshot_target(b)
    _write_jpeg(a, color=(4, 5, 6))
    _write_jpeg(b, color=(7, 8, 9))
    chk("H67 空字典快照不能认领", H.register_generated(a, {}) is False)
    chk("H68 其他路径快照不能认领", H.register_generated(a, snap_b) is False)
    chk("H69 缺字段快照不能认领",
        H.register_generated(a, {"path": a, "existed": False}) is False)
    chk("H70 完整同路径快照可以认领", H.register_generated(a, snap_a) is True)


def test_registry_rejects_bad_entries():
    good = os.path.join(_TMP_WALL, "reg_good.jpg")
    snap = H.snapshot_target(good)
    _write_jpeg(good)
    H.register_generated(good, snap)
    bad_path = os.path.join(_TMP_WALL, "reg_bad.jpg")
    _write_jpeg(bad_path, color=(1, 2, 3))
    payload = {
        "files": {
            good: {
                "path": good,
                "size": H.file_fingerprint(good)["size"],
                "sha256": H.file_fingerprint(good)["sha256"],
                "ts": 1,
            },
            os.path.join(_TMP_WALL, "mismatch.jpg"): {
                "path": bad_path,
                "size": 1,
                "sha256": "abc",
                "ts": 1,
            },
            os.path.join(_TMP_WALL, "badtype.jpg"): {
                "path": os.path.join(_TMP_WALL, "badtype.jpg"),
                "size": "12",
                "sha256": 123,
                "ts": "x",
            },
        }
    }
    import json
    with open(H._registry_path(), "w", encoding="utf-8") as f:
        json.dump(payload, f)
    loaded = H._load_registry()
    chk("H71 合法登记项可加载", H._norm(good) in loaded, loaded)
    chk("H72 key/path 不符的登记项被拒绝",
        H._norm(os.path.join(_TMP_WALL, "mismatch.jpg")) not in loaded
        and H._norm(bad_path) not in loaded, loaded)
    chk("H73 错误类型登记项被拒绝",
        H._norm(os.path.join(_TMP_WALL, "badtype.jpg")) not in loaded, loaded)


def test_collect_refs_skips_urls():
    wall = tempfile.mkdtemp(prefix="wp_hist_url_")
    local = os.path.join(wall, "keep_local.jpg")
    snap = H.snapshot_target(local)
    _write_jpeg(local)
    H.register_generated(local, snap)
    seen = []
    real = os.path.realpath

    def spy(p, *a, **k):
        seen.append(str(p))
        return real(p, *a, **k)

    orig = os.path.realpath
    os.path.realpath = spy
    try:
        st = {
            "wall_history": [],
            "favorites": ["p1"],
            "fav_meta": {
                "p1": {
                    "full": "https://images.example/a.jpg",
                    "thumb": "http://cdn.example/t.jpg",
                    "wall": "https://images.example/a.jpg",
                    "saved_file": os.path.basename(local),
                }
            },
        }
        refs = H._collect_refs(st, wall)
        H.cleanup(wall, st, keep=40)
    finally:
        os.path.realpath = orig
    chk("H74 在线地址不会进入 realpath",
        not any(str(x).lower().startswith(("http://", "https://")) for x in seen),
        seen[:8])
    chk("H75 本地收藏文件名仍受保护", os.path.isfile(local), refs)


def test_cleanup_sha_only_on_overflow():
    wall = tempfile.mkdtemp(prefix="wp_hist_sha_")
    files = []
    for i in range(3):
        p = os.path.join(wall, f"auto_sha{i}.jpg")
        snap = H.snapshot_target(p)
        _write_jpeg(p, color=(i + 1, i + 1, i + 1))
        H.register_generated(p, snap)
        files.append(p)
        time.sleep(0.02)
    calls = []
    orig = H.file_fingerprint

    def spy(path):
        calls.append(path)
        return orig(path)

    H.file_fingerprint = spy
    try:
        H.cleanup(wall, {"wall_history": [], "fav_meta": {}}, keep=40)
        chk("H76 未超额时清理不做全量 SHA", calls == [], calls)
        H.cleanup(wall, {"wall_history": [], "fav_meta": {}}, keep=1)
        chk("H77 超额时只校验淘汰候选", len(calls) >= 1, calls)
        chk("H78 超额后仍保留阈值内文件",
            sum(1 for p in files if os.path.isfile(p)) == 1,
            [p for p in files if os.path.isfile(p)])
    finally:
        H.file_fingerprint = orig

    # 用户替换后即使超额也不得删除
    victim = os.path.join(wall, "auto_sha_user.jpg")
    snap = H.snapshot_target(victim)
    _write_jpeg(victim, color=(3, 3, 3))
    H.register_generated(victim, snap)
    extra = os.path.join(wall, "auto_sha_extra.jpg")
    snap = H.snapshot_target(extra)
    _write_jpeg(extra, color=(4, 4, 4))
    H.register_generated(extra, snap)
    _write_jpeg(victim, color=(250, 1, 1))
    deleted = H.cleanup(wall, {"wall_history": [], "fav_meta": {}}, keep=0)
    chk("H79 超额淘汰前仍拦截用户替换文件",
        os.path.isfile(victim) and victim not in deleted, deleted)


def test_success_map_matches_com_throw():
    mons = [
        {"id": "mon-a", "rect": (0, 0, 100, 80)},
        {"id": "mon-b", "rect": (100, 0, 50, 40)},
        {"id": "mon-c", "rect": (0, 80, 40, 30)},
    ]
    orig = {k: getattr(W, k) for k in
            ("_desktop_wallpaper", "_dw_call", "list_monitors",
             "prepare_wallpaper", "set_wallpaper_win", "log")}

    class FakePtr:
        pass

    state = {"n": 0}

    def dw_call(ptr, idx, argtypes, args):
        if idx == 3:
            state["n"] += 1
            if state["n"] == 1:
                return 0
            raise RuntimeError("COM outer boom")
        return 0

    real_abs = os.path.abspath
    abs_n = {"n": 0}

    def boom_abs(p):
        # 第一屏 abspath 成功，第二屏触发外层异常，第三屏未尝试。
        if str(p).endswith(("b.jpg", "c.jpg")) or "mon" in str(p):
            abs_n["n"] += 1
            if abs_n["n"] >= 1 and state["n"] >= 1:
                raise RuntimeError("abspath boom")
        return real_abs(p)

    try:
        W._desktop_wallpaper = lambda: FakePtr()
        W._dw_call = dw_call
        W.list_monitors = lambda: mons
        W.log = lambda *a, **k: None
        W.prepare_wallpaper = lambda *a, **k: None
        W.set_wallpaper_win = lambda p: (_ for _ in ()).throw(
            AssertionError("touched real set_wallpaper_win"))
        pmap = {"mon-a": "a.jpg", "mon-b": "b.jpg", "mon-c": "c.jpg"}
        W.os.path.abspath = boom_abs
        n = W.set_wallpaper_per_monitor(pmap)
        failed = list(W.LAST_PARTIAL_FAIL)
        smap = W._success_map(pmap, failed, n)
        chk("H80 COM 外层抛错后成功数与失败名单互补",
            n + len(failed) == len(pmap) and n == len(smap),
            (n, failed, smap))
        chk("H81 未尝试屏记入失败且不进入成功映射",
            "mon-b" in failed and "mon-c" in failed
            and "mon-b" not in smap and "mon-c" not in smap,
            (failed, smap))
    finally:
        W.os.path.abspath = real_abs
        for k, v in orig.items():
            setattr(W, k, v)


def test_old_entry_restore_without_screens():
    p = _write_jpeg(os.path.join(_TMP_WALL, "legacy_hist.jpg"))
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    try:
        note = H.restore({"path": p, "label": "旧格式", "ts": 1})
        chk("H55 旧 path/label/ts 条目可回退", isinstance(note, str), note)
        chk("H56 旧条目恢复到当前各屏",
            ("PRI", os.path.abspath(p)) in fake.applied
            and ("SEC", os.path.abspath(p)) in fake.applied, fake.applied)
    finally:
        fake.restore()


def _bind_history_gui(app_like):
    import wallpaper_picker_gui as G
    names = (
        "_copy_wall_history", "_set_wall_history", "_history_status",
        "_history_save_fail_text", "_history_stack_keys",
        "_retry_history_save", "_commit_history_save",
        "_restore_history_bg", "undo_wallpaper",
    )
    for name in names:
        setattr(app_like, name, getattr(G.App, name).__get__(app_like, G.App))
    return app_like


class _Status:
    def __init__(self):
        self.text = ""

    def set(self, value):
        self.text = value


def _gui_stub(st, save_fn, block_reason=""):
    app = type("HistApp", (), {})()
    app.st = st
    app.status_var = _Status()
    app._apply_lock = threading.Lock()
    app._ui = lambda fn: fn()
    app.save = save_fn
    app._settings_block_text = lambda fallback: block_reason or fallback
    app._history_save_pending = None
    app._refresh_tray_status = lambda: None
    return _bind_history_gui(app)


def test_partial_fail_does_not_commit_stack():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "pf_g1.jpg"), color=(11, 21, 31))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "pf_g2.jpg"), color=(12, 22, 32))
    s1 = _write_jpeg(os.path.join(_TMP_WALL, "pf_g1_mon.jpg"), color=(13, 23, 33))
    s2 = _write_jpeg(os.path.join(_TMP_WALL, "pf_g2_mon.jpg"), color=(14, 24, 34))
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ], fail_ids={"SEC"}).install()
    try:
        st = {"wall_history": []}
        H.record(st, p1, "一组", "a", {"PRI": p1, "SEC": s1})
        H.record(st, p2, "二组", "b", {"PRI": p2, "SEC": s2})
        before = [e.get("path") for e in st["wall_history"]]
        raised = False
        try:
            H.undo(st)
        except Exception as e:
            raised = "可重试" in str(e)
        chk("H82 undo 部分失败不截栈且提示可重试",
            raised and [e.get("path") for e in st["wall_history"]] == before,
            st["wall_history"])
        raised = False
        try:
            H.restore_group(st, st["wall_history"][0])
        except Exception as e:
            raised = "可重试" in str(e)
        chk("H83 restore_group 部分失败不截栈且提示可重试",
            raised and [e.get("path") for e in st["wall_history"]] == before,
            st["wall_history"])

        # 计数不足但失败名单为空：仍视为实际失败，不截栈。
        orig_pm = W.set_wallpaper_per_monitor

        def _short_count(path_map):
            W.LAST_PARTIAL_FAIL = []
            return 1

        W.set_wallpaper_per_monitor = _short_count
        raised = False
        try:
            H.undo(st)
        except Exception:
            raised = True
        chk("H84 成功计数不足时不截栈",
            raised and [e.get("path") for e in st["wall_history"]] == before,
            (raised, st["wall_history"]))
        W.set_wallpaper_per_monitor = orig_pm

        # 旧 LAST_PARTIAL_FAIL 不得污染一次实际全成功的回退。
        fake.fail_ids = set()
        W.LAST_PARTIAL_FAIL = ["OLD"]
        note = H.undo(st)
        chk("H85 旧失败名单不阻止全成功截栈",
            len(st["wall_history"]) == 1 and isinstance(note, str),
            st["wall_history"])
    finally:
        fake.restore()

    # 缺图但已真实降级成功，仍应截栈。
    p = _write_jpeg(os.path.join(_TMP_WALL, "deg_ok.jpg"), color=(5, 6, 7))
    fake2 = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    try:
        st = {"wall_history": []}
        H.record(st, p, "降级组", "d",
                 {"PRI": p, "SEC": os.path.join(_TMP_WALL, "missing_deg.jpg")})
        H.record(st, p2, "当前", "e", {"PRI": p2, "SEC": s2})
        note = H.undo(st)
        chk("H86 缺图降级成功仍截栈",
            len(st["wall_history"]) == 1 and H.restore_incomplete() is False,
            (st["wall_history"], note))
    finally:
        fake2.restore()


def test_undo_save_fail_keeps_stack():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "sv_u1.jpg"), color=(31, 31, 31))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "sv_u2.jpg"), color=(32, 32, 32))
    s1 = _write_jpeg(os.path.join(_TMP_WALL, "sv_u1_mon.jpg"), color=(33, 33, 33))
    s2 = _write_jpeg(os.path.join(_TMP_WALL, "sv_u2_mon.jpg"), color=(34, 34, 34))
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    saves = {"n": 0, "ok": False}

    def _save():
        saves["n"] += 1
        return saves["ok"]

    try:
        st = {"wall_history": []}
        H.record(st, p1, "一组", "a", {"PRI": p1, "SEC": s1})
        H.record(st, p2, "二组", "b", {"PRI": p2, "SEC": s2})
        before = [e.get("path") for e in st["wall_history"]]
        app = _gui_stub(st, _save, block_reason="配置被占用，解除后请重启")
        app.undo_wallpaper()
        applied_after = len(fake.applied)
        chk("H87 undo 保存失败保留原栈",
            [e.get("path") for e in st["wall_history"]] == before, st["wall_history"])
        chk("H88 undo 保存失败提示桌面已变更且保留占用原因",
            "桌面已经变更" in app.status_var.text
            and "历史没有保存" in app.status_var.text
            and "占用" in app.status_var.text
            and "可重试" in app.status_var.text,
            app.status_var.text)
        app.undo_wallpaper()
        chk("H89 undo 重试保存不再次设置桌面",
            len(fake.applied) == applied_after
            and [e.get("path") for e in st["wall_history"]] == before,
            (len(fake.applied), applied_after, st["wall_history"]))
        saves["ok"] = True
        app.undo_wallpaper()
        chk("H90 undo 重试保存成功后才截栈",
            len(st["wall_history"]) == 1
            and len(fake.applied) == applied_after,
            (st["wall_history"], len(fake.applied)))
    finally:
        fake.restore()


def test_restore_group_save_fail_keeps_stack():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "sv_r1.jpg"), color=(41, 41, 41))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "sv_r2.jpg"), color=(42, 42, 42))
    s1 = _write_jpeg(os.path.join(_TMP_WALL, "sv_r1_mon.jpg"), color=(43, 43, 43))
    s2 = _write_jpeg(os.path.join(_TMP_WALL, "sv_r2_mon.jpg"), color=(44, 44, 44))
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    saves = {"ok": False}

    def _save():
        return saves["ok"]

    try:
        st = {"wall_history": []}
        H.record(st, p1, "一组", "a", {"PRI": p1, "SEC": s1})
        H.record(st, p2, "二组", "b", {"PRI": p2, "SEC": s2})
        before = [e.get("path") for e in st["wall_history"]]
        entry = dict(st["wall_history"][0])
        app = _gui_stub(st, _save, block_reason="配置损坏，原文件受保护")
        app._restore_history_bg(entry)
        applied_after = len(fake.applied)
        chk("H91 restore_group 保存失败保留原栈",
            [e.get("path") for e in st["wall_history"]] == before, st["wall_history"])
        chk("H92 restore_group 保存失败提示桌面已变更且保留损坏原因",
            "桌面已经变更" in app.status_var.text
            and "历史没有保存" in app.status_var.text
            and "损坏" in app.status_var.text
            and "可重试" in app.status_var.text,
            app.status_var.text)
        app._restore_history_bg(entry)
        chk("H93 restore_group 重试保存不再次设置桌面",
            len(fake.applied) == applied_after
            and [e.get("path") for e in st["wall_history"]] == before,
            (len(fake.applied), applied_after))
        saves["ok"] = True
        app._restore_history_bg(entry)
        chk("H94 restore_group 重试保存成功后才截栈",
            len(st["wall_history"]) == 1
            and len(fake.applied) == applied_after,
            (st["wall_history"], len(fake.applied)))
    finally:
        fake.restore()


def test_stale_pending_after_new_apply():
    files = []
    screens = []
    for i, color in enumerate(((51, 1, 1), (52, 2, 2), (53, 3, 3), (54, 4, 4)), 1):
        p = _write_jpeg(os.path.join(_TMP_WALL, f"stale_{i}.jpg"), color=color)
        s = _write_jpeg(os.path.join(_TMP_WALL, f"stale_{i}_mon.jpg"), color=color)
        files.append(p)
        screens.append(s)
    fake = FakeDesktop([
        {"id": "PRI", "rect": (0, 0, 1920, 1080)},
        {"id": "SEC", "rect": (1920, 0, 1280, 720)},
    ]).install()
    saves = {"ok": False}

    def _save():
        return saves["ok"]

    try:
        st = {"wall_history": []}
        for i in range(3):
            H.record(st, files[i], str(i + 1), str(i + 1),
                     {"PRI": files[i], "SEC": screens[i]})
        app = _gui_stub(st, _save)
        app.undo_wallpaper()
        chk("H95 保存失败后栈仍是 [1,2,3]",
            [e.get("label") for e in st["wall_history"]] == ["1", "2", "3"],
            st["wall_history"])
        H.record(st, files[3], "4", "4", {"PRI": files[3], "SEC": screens[3]})
        chk("H96 新应用后栈为 [1,2,3,4]",
            [e.get("label") for e in st["wall_history"]] == ["1", "2", "3", "4"],
            st["wall_history"])
        saves["ok"] = True
        fake.applied.clear()
        app.undo_wallpaper()
        labels = [e.get("label") for e in st["wall_history"]]
        chk("H97 过期 pending 不得把新栈截成旧目标",
            labels == ["1", "2", "3"], labels)
        chk("H98 过期后 undo 实际回到 3",
            ("PRI", os.path.abspath(files[2])) in fake.applied, fake.applied)
    finally:
        fake.restore()


def test_stale_pending_honors_new_group_choice():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "pick1.jpg"), color=(61, 1, 1))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "pick2.jpg"), color=(62, 2, 2))
    p3 = _write_jpeg(os.path.join(_TMP_WALL, "pick3.jpg"), color=(63, 3, 3))
    fake = FakeDesktop([{"id": "PRI", "rect": (0, 0, 800, 600)}]).install()
    saves = {"ok": False}

    def _save():
        return saves["ok"]

    try:
        st = {"wall_history": []}
        H.record(st, p1, "e1", "1", {"PRI": p1})
        H.record(st, p2, "e2", "2", {"PRI": p2})
        H.record(st, p3, "e3", "3", {"PRI": p3})
        e1 = dict(st["wall_history"][0])
        e2 = dict(st["wall_history"][1])
        app = _gui_stub(st, _save)
        app._restore_history_bg(e2)
        saves["ok"] = True
        fake.applied.clear()
        app._restore_history_bg(e1)
        labels = [e.get("label") for e in st["wall_history"]]
        chk("H99 改选另一条历史时丢弃旧 pending",
            labels == ["e1"], labels)
        chk("H100 实际恢复的是新选择 entry1",
            ("PRI", os.path.abspath(p1)) in fake.applied, fake.applied)
    finally:
        fake.restore()


def test_smart_partial_after_full_per_monitor_fail():
    p1 = _write_jpeg(os.path.join(_TMP_WALL, "sm_a.jpg"), color=(71, 1, 1))
    p2 = _write_jpeg(os.path.join(_TMP_WALL, "sm_b.jpg"), color=(72, 2, 2))
    orig = {k: getattr(W, k) for k in
            ("list_monitors", "set_wallpaper_per_monitor", "set_wallpaper_win",
             "set_wallpaper_smart", "_set_wallpaper_smart_impl")}
    calls = {"n": 0}

    def _pm(path_map):
        calls["n"] += 1
        if calls["n"] == 1:
            W.LAST_PARTIAL_FAIL = list(path_map)
            return 0
        W.LAST_PARTIAL_FAIL = ["B"]
        return 1

    def _poison(path, *a, **k):
        raise AssertionError("smart partial path touched SPI")

    try:
        W.list_monitors = lambda: [
            {"id": "A", "rect": (0, 0, 1920, 1080)},
            {"id": "B", "rect": (1920, 0, 1280, 720)},
        ]
        W.set_wallpaper_per_monitor = _pm
        W.set_wallpaper_win = _poison
        st = {"wall_history": []}
        H.record(st, p1, "旧", "1", {"A": p1, "B": p1})
        H.record(st, p2, "新", "2", {"A": p2, "B": p2})
        note = H.restore(st["wall_history"][0])
        chk("H101 smart 二次逐屏部分失败要留下失败名单",
            H.restore_incomplete() is True and "B" in H.LAST_RESTORE_FAIL,
            (H.LAST_RESTORE_FAIL, note, calls))
        chk("H102 部分失败后缀不能被清空",
            isinstance(note, str) and note != "" and "未能应用" in note, note)
        raised = False
        try:
            H.undo({"wall_history": [dict(st["wall_history"][0]),
                                     dict(st["wall_history"][1])]})
        except Exception:
            raised = True
        chk("H103 smart 部分失败不得把历史 2 截成 1",
            raised and len(st["wall_history"]) == 2, st["wall_history"])
        chk("H104 该路径未触发 SPI", calls["n"] >= 2, calls)
    finally:
        for k, v in orig.items():
            setattr(W, k, v)


def test_cleanup_skips_locked_file():
    """最旧成品被占用时应跳过继续清理后续旧文件，并保留被占用文件登记。"""
    wall = tempfile.mkdtemp(prefix="wp_hist_lock_")
    files = []
    base_t = time.time() - 100
    for i in range(5):
        p = os.path.join(wall, f"auto_lk{i}_10x10.jpg")
        snap = H.snapshot_target(p)
        _write_jpeg(p, color=(10 + i, 20 + i, 30 + i))
        os.utime(p, (base_t + i * 10, base_t + i * 10))
        H.register_generated(p, snap)
        files.append(p)

    locked_norm = os.path.normcase(os.path.abspath(files[0]))
    real_remove = os.remove

    def _remove_first_locked(path, *a, **k):
        if os.path.normcase(os.path.abspath(path)) == locked_norm:
            raise PermissionError("file locked by external process")
        return real_remove(path, *a, **k)

    os.remove = _remove_first_locked
    try:
        st = {"wall_history": [], "fav_meta": {}}
        deleted = H.cleanup(wall, st, keep=2)
        del_norms = [os.path.normcase(os.path.abspath(p)) for p in deleted]
        exp_norms = [os.path.normcase(os.path.abspath(p)) for p in files[1:4]]
        chk("H105 单文件被占用不阻塞整轮清理，继续删后续 3 个旧文件",
            del_norms == exp_norms, (deleted, files))
        chk("H106 清理后恰好保留被占用文件与最新文件",
            os.path.isfile(files[0]) and os.path.isfile(files[4])
            and all(not os.path.isfile(p) for p in files[1:4]),
            [os.path.isfile(p) for p in files])
        reg_now = H.registered_files()
        chk("H107 被占用文件仍保留在登记表中",
            H._norm(files[0]) in reg_now and H._norm(files[4]) in reg_now
            and all(H._norm(p) not in reg_now for p in files[1:4]),
            reg_now)

        # 全部被占用时自然退出不死循环
        def _remove_all_locked(path, *a, **k):
            raise PermissionError("all locked")

        os.remove = _remove_all_locked
        deleted2 = H.cleanup(wall, st, keep=0)
        chk("H108 全部被占用时自然退出不死循环",
            deleted2 == [] and os.path.isfile(files[0]) and os.path.isfile(files[4]),
            deleted2)
    finally:
        os.remove = real_remove


def main():
    tests = [
        test_primary_not_first_and_success_map,
        test_partial_success_map_and_retry,
        test_user_original_not_claimed,
        test_fingerprint_protects_replacement,
        test_record_compat_and_gui_list,
        test_restore_and_undo_commit,
        test_restore_missing_screen_image_and_topology,
        test_restore_partial_fail_suffix,
        test_cleanup_protects_refs_and_legacy,
        test_cleanup_path_escape,
        test_secondary_does_not_overwrite_user_file,
        test_lock_consistency,
        test_secondary_never_overwrites_existing,
        test_secondary_unique_after_many_collisions,
        test_secondary_degrade_when_history_unavailable,
        test_register_snapshot_strict,
        test_registry_rejects_bad_entries,
        test_collect_refs_skips_urls,
        test_cleanup_sha_only_on_overflow,
        test_success_map_matches_com_throw,
        test_old_entry_restore_without_screens,
        test_partial_fail_does_not_commit_stack,
        test_undo_save_fail_keeps_stack,
        test_restore_group_save_fail_keeps_stack,
        test_stale_pending_after_new_apply,
        test_stale_pending_honors_new_group_choice,
        test_smart_partial_after_full_per_monitor_fail,
        test_cleanup_skips_locked_file,
    ]
    for fn in tests:
        try:
            fn()
        except Exception as e:
            chk(fn.__name__ + " 未捕获异常", False, repr(e))
            import traceback
            traceback.print_exc()
    print("\n== RESULT:", "ALL PASS" if not FAILS else f"{len(FAILS)} FAIL: {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
