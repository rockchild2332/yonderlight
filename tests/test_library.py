# -*- coding: utf-8 -*-
"""数据与图库回归：设置归一化/坏档保护、扫描索引、收藏副本、导入计数。

独立脚本。必须在 import 任何项目模块之前把 WP_DATA_DIR / APPDATA 指到临时目录。
不读写真实设置、不发真实网络请求、不碰桌面。
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="wp_library_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_library_appdata_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

FAILS = []


class _CheckFail(AssertionError):
    pass


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {info}" if info else ""))
    if not cond:
        FAILS.append(name)
        raise _CheckFail(f"{name}  {info}".strip())


import wp_sources as _S          # noqa: E402  注册免 KEY 源，补全 FAV_PREFIXES
import wp_source_pexels         # noqa: E402
import wp_source_unsplash       # noqa: E402
import wp_settings as WSC       # noqa: E402
import wp_library as LIB        # noqa: E402
import wp_const as C            # noqa: E402
from PIL import Image           # noqa: E402


def _jpeg_bytes(color=(20, 80, 160), size=(240, 160)):
    # 纯色小图 JPEG 往往不到扫描门槛 10KB。用带噪声的大图保证体积，
    # 同时保持合法 JPEG，避免往文件尾拼垃圾。
    w, h = max(size[0], 960), max(size[1], 640)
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
        raise RuntimeError(f"synthetic jpeg too small: {len(data)}")
    return data


def _write_jpeg(path, color=(20, 80, 160), size=(240, 160)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = _jpeg_bytes(color, size)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _raw_settings(text):
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write(text)


def _reset_settings_flags():
    WSC._SAVE_BLOCKED = False
    WSC._CORRUPT_HOLD = False
    WSC._CORRUPT_PRESERVED = False
    WSC._RECOVERY_ARMED = False
    WSC._MAIN_CORRUPT = False
    WSC._BAK_WRITE_FAILED = False
    WSC._PRESERVED_COPIES = []


def test_isolation():
    check("ISO1 DATA_DIR 指向测试临时目录", C.DATA_DIR == _TMP, C.DATA_DIR)
    check("ISO2 未把真实 APPDATA 当数据源",
          os.path.abspath(os.environ.get("APPDATA", "")) == os.path.abspath(_APPDATA))
    check("ISO3 收藏目录落在临时 DATA_DIR 内",
          os.path.abspath(LIB.FAV_DIR).startswith(os.path.abspath(_TMP)))
    real_data = os.path.abspath(os.path.join(_SRC, "data"))
    user_legacy = os.path.abspath(os.path.join(os.path.expanduser("~"),
                                               "AppData", "Roaming", "WallpaperPicker"))
    check("ISO4 临时数据目录不落在程序 data 或用户旧目录",
          not os.path.abspath(_TMP).startswith(real_data)
          and os.path.abspath(_TMP) != user_legacy
          and os.path.abspath(C.DATA_DIR) != real_data,
          repr((C.DATA_DIR, real_data, user_legacy)))


def test_old_config_and_normalize():
    _reset_settings_flags()
    old = {
        "favorites": ["p123", "c999", "p123", "../evil", "P123", 12],
        "fav_meta": {
            "p123": {"author": "A", "at": "bad", "saved_file": r"C:\Windows\p123.jpg",
                     "w": "10", "h": None},
            "c999": {"label": "legacy", "at": 100.5},
            "zz": {"label": "bad-prefix"},
        },
        "theme_sched_on": True,
        "interval_min": "x",
        "last_rotate": float("nan"),
        "auto_rotate": "yes",
        "hidden_sids": ["p123", "p123", "??", 3],
        "item_tags": {"p123": ["海", "海", "", "夜空"], "../x": ["x"], "c999": "山"},
        "wall_history": [{"path": "a.jpg", "label": "A", "ts": "nope"}, "junk",
                         {"path": 1, "ts": -5}],
        "custom_keep": {"n": 1},
        "seen": [None, 5, "k1", ""],
    }
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(old, f, ensure_ascii=False)
    s = WSC.load_settings()
    check("N1 旧配置启用时段 → rotation_mode=schedule",
          s.get("rotation_mode") == "schedule" and s.get("theme_sched_on") is True,
          repr((s.get("rotation_mode"), s.get("theme_sched_on"))))
    check("N2 未知键保留", s.get("custom_keep") == {"n": 1})
    check("N3 非法/重复 sid 被清掉且旧收藏保留",
          s["favorites"] == ["p123", "c999"], repr(s["favorites"]))
    check("N3b not-a-sid 这类形态其实是合法 Unsplash sid，不能误伤",
          WSC.is_valid_fav_sid("not-a-sid") is True)
    check("N4 异常收藏时间被丢弃，合法 at 保留",
          "at" not in s["fav_meta"]["p123"] and s["fav_meta"]["c999"]["at"] == 100.5,
          repr(s["fav_meta"]))
    check("N5 外部 saved_file 路径不被信任",
          "saved_file" not in s["fav_meta"]["p123"], repr(s["fav_meta"]["p123"]))
    check("N6 隐藏列表去重且只留合法 sid",
          s["hidden_sids"] == ["p123"], repr(s["hidden_sids"]))
    check("N7 标签归一：去重、字符串转列表、非法 sid 丢弃",
          s["item_tags"].get("p123") == ["海", "夜空"]
          and s["item_tags"].get("c999") == ["山"]
          and "../x" not in s["item_tags"],
          repr(s["item_tags"]))
    check("N8 异常 last_rotate / interval 回落",
          s["last_rotate"] == 0.0 and s["interval_min"] == 60,
          repr((s["last_rotate"], s["interval_min"])))
    check("N9 历史条目类型清洗且保留 path/label/ts 兼容字段",
          isinstance(s["wall_history"], list) and len(s["wall_history"]) == 2
          and s["wall_history"][0]["ts"] == 0.0,
          repr(s["wall_history"]))
    check("N10 seen 清洗仍兼容旧断言口径",
          s["seen"] == ["5", "k1"], repr(s["seen"]))

    fresh = {"favorites": ["p1"], "theme_sched_on": False, "rotation_mode": "mixed",
             "custom_future_key": 7}
    WSC.save_settings(fresh)
    back = WSC.load_settings()
    check("N11 显式 mixed 不被旧开关覆盖",
          back.get("rotation_mode") == "mixed" and back.get("theme_sched_on") is False)
    check("N12 未知键往返仍在", back.get("custom_future_key") == 7)
    WSC.save_settings({"favorites": ["p1"], "rotation_mode": "schedule"})
    back = WSC.load_settings()
    check("N13 schedule 与 theme_sched_on 保持一致",
          back.get("rotation_mode") == "schedule" and back.get("theme_sched_on") is True)


def test_missing_main_restores_bak():
    """专项：主档完全消失时仍须从 .bak 恢复。先复现再作为回归门禁。"""
    _reset_settings_flags()
    good = {"favorites": ["p77", "c12"], "interval_min": 21, "keep_bak": True}
    check("MB0 前置保存好档", WSC.save_settings(good) is True)
    check("MB1 备份存在", os.path.isfile(WSC.BACKUP_FILE))
    os.remove(WSC.SETTINGS_FILE)
    check("MB2 主档已删除", not os.path.exists(WSC.SETTINGS_FILE))
    back = WSC.load_settings()
    check("MB3 主档消失仍从 .bak 恢复收藏",
          back.get("favorites") == good["favorites"], repr(back.get("favorites")))
    check("MB4 主档消失仍保留备份中的未知键",
          back.get("keep_bak") is True, repr(back.get("keep_bak")))

    WSC.save_settings(good)
    os.remove(WSC.SETTINGS_FILE)
    with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
        f.write("{bak-corrupt")
    back_bad = WSC.load_settings()
    bak_before = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    blocked_empty = WSC.save_settings({"favorites": [], "interval_min": 8})
    bak_after = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    check("MB5 仅有损坏备份时返回默认档",
          back_bad.get("favorites") == [], repr(back_bad.get("favorites")))
    check("MB6 仅有损坏备份时禁止空收藏写回",
          blocked_empty is False and bak_after == bak_before
          and not os.path.exists(WSC.SETTINGS_FILE),
          repr((blocked_empty, bak_after)))
    check("MB7 备份坏档后可明确恢复写回",
          WSC.rebuild_settings_after_backup(good) is True)
    _reset_settings_flags()


def test_corrupt_hold_and_bak():
    _reset_settings_flags()
    good = {"favorites": ["p1", "x22"], "interval_min": 47, "keep": True}
    check("C0 前置保存好档", WSC.save_settings(good) is True)
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{corrupt!!!")
    back = WSC.load_settings()
    check("C1 主档损坏回落 .bak，收藏不丢",
          back.get("favorites") == good["favorites"], repr(back.get("favorites")))
    with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
        f.write("[[[bad")
    back2 = WSC.load_settings()
    check("C2 主备皆坏返回默认档不崩", back2.get("favorites") == [])
    before_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    before_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    blocked = WSC.save_settings({"favorites": [], "interval_min": 9})
    after_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    after_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    check("C3 坏档禁止写回空收藏",
          blocked is False and after_main == before_main and after_bak == before_bak,
          repr((blocked, after_main[:20], after_bak[:20])))
    added = WSC.save_settings({"favorites": ["p9"], "interval_min": 12})
    after_add_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    after_add_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    blocked, reason = WSC.settings_write_status()
    check("C4 双档损坏时新增收藏也不得普通写回",
          added is False and after_add_main == before_main and after_add_bak == before_bak
          and blocked is True and reason == "corrupt",
          repr((added, after_add_main[:20], after_add_bak[:20], blocked, reason)))
    check("C4b 明确恢复接口可在备份后放行写回",
          hasattr(WSC, "allow_settings_write_after_backup")
          and hasattr(WSC, "preserve_corrupt_settings"))
    copies_before = [n for n in os.listdir(C.DATA_DIR) if ".corrupt" in n]
    check("C4c 取消恢复则坏档与保护都不变",
          WSC.save_settings({"favorites": ["p9"]}) is False
          and open(WSC.SETTINGS_FILE, encoding="utf-8").read() == before_main
          and [n for n in os.listdir(C.DATA_DIR) if ".corrupt" in n] == copies_before)
    check("C4d 确认恢复会保留坏档",
          WSC.allow_settings_write_after_backup() is True)
    copies = [os.path.join(C.DATA_DIR, n) for n in os.listdir(C.DATA_DIR)
              if n.startswith("settings.json") and ".corrupt" in n]
    copy_text = "".join(open(p, "r", encoding="utf-8").read() for p in copies)
    again = WSC.preserve_corrupt_settings()
    copies2 = [n for n in os.listdir(C.DATA_DIR) if ".corrupt" in n]
    check("C4e 坏档副本已留下且不反复创建",
          bool(copies) and "{corrupt!!!" in copy_text and "[[[bad" in copy_text
          and len(copies2) == len(copies) and again,
          repr((copies, copies2, copy_text[:40])))
    check("C4f 普通写入不能消费重建授权",
          WSC.allow_settings_write_after_backup() is True
          and WSC.save_settings({"favorites": ["p9"], "interval_min": 12}) is False
          and WSC.settings_write_status() == (True, "corrupt"))
    added = WSC.rebuild_settings_after_backup({"favorites": ["p9"], "interval_min": 12})
    check("C4g 确认恢复后允许写回", added is True, repr(added))
    back3 = WSC.load_settings()
    check("C5 重建后收藏可读", back3.get("favorites") == ["p9"], repr(back3.get("favorites")))

    WSC.save_settings(good)
    try:
        r = WSC.save_settings({"favorites": ["p1"], "bad": "\ud800"})
    except Exception as e:
        r = e
    check("C6 写入失败不误报成功", r is False, repr(r))

    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{corrupt!!!")
    with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
        f.write("[[[bad")
    WSC.load_settings()
    before_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    before_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    try:
        r_ser = WSC.save_settings({"favorites": ["p1"], "bad": "\ud800"})
    except Exception as e:
        r_ser = e
    empty_after = WSC.save_settings({"favorites": [], "interval_min": 3})
    after_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    after_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    blocked, reason = WSC.settings_write_status()
    check("C6b 序列化失败不得提前解除坏档暂扣",
          r_ser is False and empty_after is False
          and after_main == before_main and after_bak == before_bak
          and WSC._CORRUPT_HOLD is True and blocked is True and reason == "corrupt",
          repr((r_ser, empty_after, WSC._CORRUPT_HOLD, blocked, reason)))
    check("C6c 明确恢复后写成功才解除暂扣",
          WSC.rebuild_settings_after_backup(good) is True and WSC._CORRUPT_HOLD is False)

    WSC._SAVE_BLOCKED = True
    try:
        r3 = WSC.save_settings({"favorites": []})
        WSC.load_settings()
        still_blocked = WSC._SAVE_BLOCKED is True
        r4 = WSC.save_settings({"favorites": ["p1"]})
    finally:
        _reset_settings_flags()
    check("C7 主档占用保护态仍拒绝写盘",
          r3 is False and WSC.load_settings().get("favorites") == good["favorites"])
    check("C8 重复 load_settings 不得清掉启动锁定",
          still_blocked is True and r4 is False, repr((still_blocked, r4)))


def test_main_permission_keeps_newer_file():
    """主档暂时不可读但备份可读时，必须锁写，避免用旧备份覆盖较新主档。"""
    _reset_settings_flags()
    older = {"favorites": ["p_old"], "interval_min": 20, "from": "bak"}
    newer = {"favorites": ["p_new"], "interval_min": 21, "from": "main", "keep": True}
    check("LK0 先写入较旧备份语义的好档", WSC.save_settings(older) is True)
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(newer, f, ensure_ascii=False)
    main_before = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    bak_before = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    real_read = WSC._read_settings_json

    def _locked(path):
        if os.path.abspath(path) == os.path.abspath(WSC.SETTINGS_FILE):
            raise PermissionError("main locked")
        return real_read(path)

    WSC._read_settings_json = _locked
    try:
        back = WSC.load_settings()
        blocked, reason = WSC.settings_write_status()
        again = WSC.load_settings()
        wrote = WSC.save_settings({"favorites": ["p_hack"], "from": "overwrite"})
    finally:
        WSC._read_settings_json = real_read
    main_after = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
    bak_after = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
    check("LK1 主档占用时仍可从可读备份恢复内存数据",
          back.get("favorites") == older["favorites"]
          and again.get("favorites") == older["favorites"],
          repr(back.get("favorites")))
    check("LK2 即使备份可读也要置本次写保护",
          WSC._SAVE_BLOCKED is True and blocked is True and reason == "occupied",
          repr((WSC._SAVE_BLOCKED, blocked, reason)))
    check("LK3 占用期间保存失败且原主档和备份未改",
          wrote is False and main_after == main_before and bak_after == bak_before,
          repr((wrote, main_after[:40], bak_after[:40])))
    WSC.load_settings()
    check("LK4 重复 load 不清除占用写保护", WSC._SAVE_BLOCKED is True)
    _reset_settings_flags()

    os.remove(WSC.SETTINGS_FILE)
    back_missing = WSC.load_settings()
    check("LK5 主档缺失不算占用",
          WSC._SAVE_BLOCKED is False and back_missing.get("favorites") == older["favorites"],
          repr((WSC._SAVE_BLOCKED, back_missing.get("favorites"))))
    WSC.save_settings(newer)
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{not-json")
    WSC.load_settings()
    check("LK6 单纯 JSON 损坏不算占用",
          WSC._SAVE_BLOCKED is False, repr(WSC._SAVE_BLOCKED))
    _reset_settings_flags()
    WSC.save_settings(newer)


def test_backup_write_fail_and_main_corrupt_preserve():
    _reset_settings_flags()
    good = {"favorites": ["p_keep"], "interval_min": 18, "keep": True}
    check("BK0 前置保存好档", WSC.save_settings(good) is True)
    real_aw = WSC.atomic_write

    @contextlib.contextmanager
    def _bak_boom(path, mode="wb", **kw):
        if os.path.abspath(path) == os.path.abspath(WSC.BACKUP_FILE):
            raise OSError("bak locked")
        with real_aw(path, mode, **kw) as f:
            yield f

    WSC.atomic_write = _bak_boom
    try:
        wrote = WSC.save_settings({"favorites": ["p_new"], "interval_min": 19, "keep": True})
    finally:
        WSC.atomic_write = real_aw
    main_now = json.load(open(WSC.SETTINGS_FILE, encoding="utf-8"))
    bak_now = json.load(open(WSC.BACKUP_FILE, encoding="utf-8"))
    check("BK1 主档成功但备份失败仍返回 True",
          wrote is True and main_now.get("interval_min") == 19,
          repr((wrote, main_now.get("interval_min"))))
    check("BK2 备份失败有可见告警且备份仍是旧档",
          WSC.settings_backup_warning() == "主档已保存，但备份更新失败"
          and bak_now.get("interval_min") == 18,
          repr((WSC.settings_backup_warning(), bak_now.get("interval_min"))))
    back = WSC.load_settings()
    check("BK3 备份失败后再加载仍读主档新数据",
          back.get("favorites") == ["p_new"]
          and WSC.settings_load_status() == "main",
          repr((back.get("favorites"), WSC.settings_load_status())))
    check("BK4 备份再次写成功后清除告警",
          WSC.save_settings(back) is True and WSC.settings_backup_warning() == "")

    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{main-corrupt")
    back_bak = WSC.load_settings()
    check("BK5 主坏备好时标记为备份恢复而非空默认",
          back_bak.get("favorites") == ["p_new"]
          and WSC.settings_load_status() == "backup",
          repr((back_bak.get("favorites"), WSC.settings_load_status())))
    corrupt_main = open(WSC.SETTINGS_FILE, encoding="utf-8").read()
    check("BK6 主坏备好后的普通保存先保留坏主档",
          WSC.save_settings(back_bak) is True)
    copies = [os.path.join(C.DATA_DIR, n) for n in os.listdir(C.DATA_DIR)
              if n.startswith("settings.json") and ".corrupt" in n]
    copy_text = "".join(open(p, encoding="utf-8").read() for p in copies)
    check("BK7 坏主档原文仍可从副本找回",
          corrupt_main == "{main-corrupt" and "{main-corrupt" in copy_text,
          repr(copy_text[:40]))
    _reset_settings_flags()
    WSC.save_settings(good)


def test_rebuild_copy_and_write_failures():
    _reset_settings_flags()
    good = {"favorites": ["p_ok"], "interval_min": 16}
    check("RF0 前置保存好档", WSC.save_settings(good) is True)
    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{corrupt!!!")
    with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
        f.write("[[[bad")
    WSC.load_settings()
    real_copy = WSC.shutil.copy2

    def _copy_boom(*_a, **_k):
        raise OSError("copy denied")

    WSC.shutil.copy2 = _copy_boom
    try:
        copy_ok = WSC.rebuild_settings_after_backup(good)
    finally:
        WSC.shutil.copy2 = real_copy
    check("RF1 复制坏档失败返回失败且保护仍在",
          copy_ok is False and WSC.settings_write_status() == (True, "corrupt")
          and open(WSC.SETTINGS_FILE, encoding="utf-8").read() == "{corrupt!!!",
          repr((copy_ok, WSC.settings_write_status())))

    real_aw = WSC.atomic_write

    @contextlib.contextmanager
    def _main_boom(path, mode="wb", **kw):
        if os.path.abspath(path) == os.path.abspath(WSC.SETTINGS_FILE):
            raise OSError("main write fail")
        with real_aw(path, mode, **kw) as f:
            yield f

    WSC.atomic_write = _main_boom
    try:
        write_ok = WSC.rebuild_settings_after_backup(good)
        armed = WSC._RECOVERY_ARMED
        status = WSC.settings_write_status()
        ordinary = WSC.save_settings({"favorites": ["p_hack"]})
    finally:
        WSC.atomic_write = real_aw
    check("RF2 重建写失败后保护恢复且普通写入仍拒绝",
          write_ok is False and armed is False and status == (True, "corrupt")
          and ordinary is False
          and open(WSC.SETTINGS_FILE, encoding="utf-8").read() == "{corrupt!!!",
          repr((write_ok, armed, status, ordinary)))
    check("RF3 失败后可重试重建",
          WSC.rebuild_settings_after_backup(good) is True
          and WSC.load_settings().get("favorites") == ["p_ok"])
    _reset_settings_flags()


def test_gui_settings_thread_and_rebuild():
    import wallpaper_picker_gui as G

    class _Var:
        def __init__(self, host):
            self.host = host
            self.value = ""

        def set(self, msg):
            self.host.touches.append(("status", msg))
            self.value = msg

        def get(self):
            return "60"

    class _Row:
        def __init__(self, host):
            self.host = host
            self.packed = False

        def pack(self, **_k):
            self.host.touches.append(("pack", True))
            self.packed = True

        def pack_forget(self):
            self.host.touches.append(("forget", True))
            self.packed = False

        def winfo_manager(self):
            return "pack" if self.packed else ""

    class _Lab:
        def __init__(self, host):
            self.host = host
            self.text = ""

        def configure(self, **kw):
            self.host.touches.append(("configure", kw.get("text")))
            if "text" in kw:
                self.text = kw.get("text") or ""

        def cget(self, key):
            return self.text if key == "text" else ""

    class _Host:
        pass

    host = _Host()
    host.touches = []
    host.ui_jobs = []
    host.st = {"favorites": ["p1"], "interval_min": 60, "seen": []}
    host._seen = []
    host.iv = _Var(host)
    host.status_var = _Var(host)
    host._settings_recover_row = _Row(host)
    host._favio_status = _Lab(host)
    host._smoke_test = False
    host._settings_recover_visible = False
    host._ui = lambda fn: host.ui_jobs.append(fn)
    for name in ("save", "_save_then", "_set_status", "_settings_ui",
                 "_apply_bak_warning", "_sync_settings_recovery_ui",
                 "_report_save_fail", "_settings_block_text",
                 "_recover_corrupt_settings"):
        setattr(host, name, getattr(G.App, name).__get__(host, G.App))

    _reset_settings_flags()
    WSC.save_settings(host.st)
    host.touches.clear()
    host.ui_jobs.clear()

    real_aw = WSC.atomic_write

    @contextlib.contextmanager
    def _bak_boom(path, mode="wb", **kw):
        if os.path.abspath(path) == os.path.abspath(WSC.BACKUP_FILE):
            raise OSError("bak fail")
        with real_aw(path, mode, **kw) as f:
            yield f

    WSC.atomic_write = _bak_boom
    err = []

    def _bg():
        try:
            host.save()
        except Exception as e:
            err.append(e)

    t = threading.Thread(target=_bg)
    t.start()
    t.join()
    WSC.atomic_write = real_aw
    check("GT1 后台 save 成功且备份失败时零 Tk 触碰",
          not err and host.touches == [] and len(host.ui_jobs) >= 1,
          repr((err, host.touches, len(host.ui_jobs))))
    for job in list(host.ui_jobs):
        job()
    check("GT2 主线程泵回后数据区保持备份告警",
          host._favio_status.text == "主档已保存，但备份更新失败",
          repr(host._favio_status.text))

    host.touches.clear()
    host.ui_jobs.clear()
    host.save()
    pack_ops = [x for x in host.touches if x[0] in ("pack", "forget")]
    check("GT3 正常保存不反复 pack 恢复行",
          pack_ops == [], repr(host.touches))

    with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
        f.write("{corrupt!!!")
    with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
        f.write("[[[bad")
    WSC.load_settings()
    host._sync_settings_recovery_ui()
    real_copy = WSC.shutil.copy2
    WSC.shutil.copy2 = lambda *_a, **_k: (_ for _ in ()).throw(OSError("copy denied"))
    G.messagebox.askyesno = lambda *_a, **_k: True
    raised = None
    try:
        host._recover_corrupt_settings()
    except Exception as e:
        raised = e
    finally:
        WSC.shutil.copy2 = real_copy
    check("GT4 复制失败不冒泡且保护仍在",
          raised is None and WSC.settings_write_status() == (True, "corrupt")
          and host._settings_recover_row.packed is True,
          repr((raised, WSC.settings_write_status(), host._settings_recover_row.packed)))

    @contextlib.contextmanager
    def _main_boom(path, mode="wb", **kw):
        if os.path.abspath(path) == os.path.abspath(WSC.SETTINGS_FILE):
            raise OSError("main write fail")
        with real_aw(path, mode, **kw) as f:
            yield f

    WSC.atomic_write = _main_boom
    try:
        host._recover_corrupt_settings()
    finally:
        WSC.atomic_write = real_aw
    check("GT5 重建写失败后按钮仍在且普通写入拒绝",
          WSC.settings_write_status() == (True, "corrupt")
          and WSC._RECOVERY_ARMED is False
          and host._settings_recover_row.packed is True
          and WSC.save_settings({"favorites": ["p_x"]}) is False,
          repr((WSC.settings_write_status(), WSC._RECOVERY_ARMED,
                host._settings_recover_row.packed)))
    host.st = {"favorites": ["p_ok"], "interval_min": 60, "seen": []}
    host._recover_corrupt_settings()
    check("GT6 重试重建成功后恢复行收起并清掉旧备份告警",
          WSC.settings_write_status() == (False, "")
          and host._settings_recover_row.packed is False
          and host._favio_status.text == ""
          and host.status_var.value == "已按当前可用配置重建"
          and "找回" not in host.status_var.value,
          repr((WSC.settings_write_status(), host._settings_recover_row.packed,
                host._favio_status.text, host.status_var.value)))
    _reset_settings_flags()
    WSC.save_settings({"favorites": ["p1"], "interval_min": 60})


def test_gui_theme_rebuild_keeps_recover_row():
    import tkinter as tk
    import wallpaper_picker_gui as G

    root = tk.Tk()
    root.withdraw()
    host = G.App.__new__(G.App)
    host.root = root
    host._ui = lambda fn: fn()
    host.status_var = tk.StringVar(value="")
    host._settings_ui = G.App._settings_ui.__get__(host, G.App)
    host._set_status = G.App._set_status.__get__(host, G.App)
    real_status = G.wp_settings.settings_write_status
    real_warn = G.wp_settings.settings_backup_warning
    G.wp_settings.settings_write_status = lambda: (True, "corrupt")
    G.wp_settings.settings_backup_warning = lambda: "主档已保存，但备份更新失败"
    try:
        managers = []
        for _ in range(2):
            host._settings_recover_row = tk.Frame(root)
            host._favio_status = tk.Label(root, text="")
            G.App._sync_settings_recovery_ui(host)
            G.App._apply_bak_warning(host)
            managers.append(host._settings_recover_row.winfo_manager())
            warn = host._favio_status.cget("text")
            host._settings_recover_row.destroy()
            host._favio_status.destroy()
        check("GR1 换肤重建两次后恢复行仍 pack",
              managers == ["pack", "pack"], repr(managers))
        check("GR2 换肤重建后数据区仍显示备份失败告警",
              warn == "主档已保存，但备份更新失败", repr(warn))
    finally:
        G.wp_settings.settings_write_status = real_status
        G.wp_settings.settings_backup_warning = real_warn
        root.destroy()


def test_scan_index_and_dedup():
    lib = os.path.join(_TMP, "walllib")
    os.makedirs(lib, exist_ok=True)
    a = _write_jpeg(os.path.join(lib, "a.jpg"), (10, 20, 30))
    b = _write_jpeg(os.path.join(lib, "sub", "b.jpg"), (40, 50, 60))
    dup = os.path.join(lib, "copy_of_a.jpg")
    shutil.copy2(a, dup)
    tiny = os.path.join(lib, "tiny.jpg")
    with open(tiny, "wb") as f:
        f.write(b"\xff\xd8\xff" + b"0" * 100)
    items = LIB.scan_library(lib)
    sids = {it["sid"] for it in items}
    check("S1 扫描返回独立 mine 条目且含约定字段",
          items and all(it.get("_src") == "mine" and it.get("_stem")
                        and "full" in it and "_at" in it and "_mtime" in it
                        and "w" in it and "h" in it for it in items),
          repr([{k: it.get(k) for k in ("sid", "_stem", "_src", "w", "h")} for it in items]))
    check("S2 同内容去重后只展示一条",
          len(items) == 2, repr([(it["sid"], it.get("_aliases")) for it in items]))
    aliases = []
    for it in items:
        aliases.extend(it.get("_aliases") or [])
    check("S3 重复路径保留在 aliases 且原文件都还在",
          os.path.isfile(a) and os.path.isfile(dup) and os.path.isfile(b)
          and a in aliases and dup in aliases,
          repr(aliases))
    check("S4 过小文件不进图库",
          all(os.path.basename(it["full"]) != "tiny.jpg" for it in items))
    check("S5 索引已持久化到 DATA_DIR", os.path.isfile(LIB.INDEX_FILE))

    digest_calls = {"n": 0}
    real_digest = LIB._file_digest

    def _spy(path):
        digest_calls["n"] += 1
        return real_digest(path)

    LIB._file_digest = _spy
    try:
        items2 = LIB.scan_library(lib)
    finally:
        LIB._file_digest = real_digest
    check("S6 再次扫描按 path/mtime_ns/size 复用，不再重算摘要",
          digest_calls["n"] == 0 and len(items2) == 2, repr(digest_calls))

    time.sleep(0.05)
    os.utime(b, None)
    digest_calls["n"] = 0
    LIB._file_digest = _spy
    try:
        LIB.scan_library(lib)
    finally:
        LIB._file_digest = real_digest
    check("S7 文件变化后只重算变化项",
          digest_calls["n"] == 1, repr(digest_calls))

    rec = LIB.lookup_library_path(dup)
    check("S8 收藏可按重复路径回查索引",
          isinstance(rec, dict) and rec.get("digest") and rec.get("path") == os.path.abspath(dup),
          repr(rec))

    many = os.path.join(_TMP, "walllib40")
    os.makedirs(many, exist_ok=True)
    for i in range(40):
        _write_jpeg(os.path.join(many, f"p{i:02d}.jpg"),
                    ((i * 17) % 255, (i * 31) % 255, (i * 47) % 255),
                    (320, 200))
    first = LIB.scan_library(many)
    second = LIB.scan_library(many)
    check("S9 40 张合成图库扫描与再次打开数量稳定",
          len(first) == 40 and len(second) == 40, repr((len(first), len(second))))

    fake = os.path.join(lib, "not_image.jpg")
    with open(fake, "wb") as f:
        f.write(b"<html>not-an-image</html>" + b"0" * (12 * 1024))
    skipped = LIB.scan_library(lib)
    check("S10 无效图片跳过且原文件保留",
          os.path.isfile(fake)
          and all(os.path.basename(it["full"]) != "not_image.jpg" for it in skipped),
          repr([it["full"] for it in skipped]))

    with open(LIB.INDEX_FILE, "r", encoding="utf-8") as f:
        idx = json.load(f)
    lib_abs = os.path.abspath(lib)
    files = ((idx.get("dirs") or {}).get(lib_abs) or {}).get("files") or {}
    check("S11 索引里确有可破坏的缓存条目", bool(files), repr(list(files)[:3]))
    for rec in files.values():
        rec.pop("w", None)
        rec.pop("h", None)
        rec.pop("stem", None)
    with open(LIB.INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(idx, f)
    digest_calls["n"] = 0
    LIB._file_digest = _spy
    try:
        rebuilt = LIB.scan_library(lib)
    finally:
        LIB._file_digest = real_digest
    check("S12 缓存缺字段时安全重建且宽高恢复",
          digest_calls["n"] >= 1
          and rebuilt
          and all(int(it.get("w") or 0) > 0 and it.get("_stem") for it in rebuilt),
          repr((digest_calls, [(it.get("w"), it.get("_stem")) for it in rebuilt])))

    with open(LIB.INDEX_FILE, "r", encoding="utf-8") as f:
        idx = json.load(f)
    files = ((idx.get("dirs") or {}).get(lib_abs) or {}).get("files") or {}
    paths = [p for p in files if os.path.basename(p) != "not_image.jpg"]
    check("S13 至少两张有效图可供单项重建", len(paths) >= 2, repr(paths))
    bad_path, good_path = paths[0], paths[1]
    files[bad_path]["w"] = "invalid"
    files[good_path]["digest"] = ["unhashable"]
    files[good_path]["sid"] = {"bad": 1}
    files[good_path]["stem"] = ["x"]
    with open(LIB.INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(idx, f)
    hashed = []

    def _spy_paths(path):
        hashed.append(os.path.abspath(path))
        digest_calls["n"] += 1
        return real_digest(path)

    digest_calls["n"] = 0
    LIB._file_digest = _spy_paths
    threw = None
    try:
        repaired = LIB.scan_library(lib)
    except Exception as e:
        repaired = []
        threw = e
    finally:
        LIB._file_digest = real_digest
    intact = [p for p in paths if p not in (bad_path, good_path)]
    check("S14 异常缓存字段只重建单项且整库仍可打开",
          threw is None and len(repaired) >= 2
          and all(int(it.get("w") or 0) > 0 for it in repaired),
          repr((threw, len(repaired), digest_calls, hashed)))
    check("S15 其余完好缓存项保持增量复用",
          intact and all(os.path.abspath(p) not in hashed for p in intact)
          and os.path.abspath(bad_path) in hashed
          and os.path.abspath(good_path) in hashed,
          repr((intact, hashed)))


def test_pin_favorite_local_and_network():
    src = _write_jpeg(os.path.join(_TMP, "local_src.jpg"), (90, 10, 10))
    sid_local = "l" + "abcd123456"
    name = LIB.pin_favorite({"sid": sid_local, "full": src, "w": 240, "h": 160})
    dest = LIB.saved_copy_path(sid_local, name)
    check("P1 本地 pin 返回与 sid 绑定的文件名",
          name == sid_local + ".jpg" and os.path.isfile(dest), repr(name))
    check("P2 副本内容与原图一致",
          open(dest, "rb").read() == open(src, "rb").read())

    jpeg = _jpeg_bytes((1, 2, 3))
    calls = []

    def _fake_get(url, timeout=20, retries=2, headers=None, _dns_retry=3):
        calls.append(url)
        if url.startswith("http://") or url.startswith("https://"):
            return jpeg
        raise OSError("unexpected local fetch in network case")

    real_get = LIB.http_get
    LIB.http_get = _fake_get
    try:
        net_sid = "p4242"
        net_name = LIB.pin_favorite({
            "sid": net_sid,
            "full": "https://example.invalid/wall.jpg",
            "w": 1920, "h": 1080,
        })
    finally:
        LIB.http_get = real_get
    check("P3 网络 pin 走 http_get 且不发真实请求",
          net_name == net_sid + ".jpg" and calls == ["https://example.invalid/wall.jpg"],
          repr((net_name, calls)))
    check("P4 网络副本落在私有目录",
          os.path.isfile(LIB.saved_copy_path(net_sid, net_name)))

    evil = LIB.saved_copy_path("p4242", r"..\..\p4242.jpg")
    check("P5 不信任外部路径", evil == "")
    check("P6 文件名必须与 sid 绑定",
          LIB.saved_copy_path("p4242", "other.jpg") == ""
          and WSC.safe_saved_file("p4242", "p4242.jpg") == "p4242.jpg")

    def _boom(*_a, **_k):
        raise OSError("offline")

    LIB.http_get = _boom
    raised = False
    try:
        LIB.pin_favorite({"sid": "p7", "full": "https://example.invalid/x.jpg"})
    except LIB.PinFavoriteError as e:
        raised = "重试" in str(e) or "未离线保存" in str(e)
    finally:
        LIB.http_get = real_get
    check("P7 网络失败抛可重试错误且不假装成功", raised)
    check("P8 失败后没有写出半截副本",
          not os.path.isfile(os.path.join(LIB.FAV_DIR, "p7.jpg")))

    keep_sid = "p8080"
    keep_name = LIB.pin_favorite({"sid": keep_sid, "full": src})
    keep_path = LIB.saved_copy_path(keep_sid, keep_name)
    keep_bytes = open(keep_path, "rb").read()

    def _html(*_a, **_k):
        return b"<html><body>not an image</body></html>"

    LIB.http_get = _html
    html_raised = False
    try:
        LIB.pin_favorite({"sid": keep_sid, "full": "https://example.invalid/html.jpg"})
    except LIB.PinFavoriteError:
        html_raised = True
    finally:
        LIB.http_get = real_get
    check("P9 HTML 等内容不得标记离线成功", html_raised)
    check("P10 坏内容拒绝后旧副本保留",
          os.path.isfile(keep_path) and open(keep_path, "rb").read() == keep_bytes)

    picsum_calls = []

    def _track(url, timeout=20, retries=2, headers=None, _dns_retry=3):
        picsum_calls.append(url)
        return jpeg

    LIB.http_get = _track
    missing_full = False
    try:
        LIB.pin_favorite({"sid": "x999", "w": 1920, "h": 1080})
    except LIB.PinFavoriteError:
        missing_full = True
    finally:
        LIB.http_get = real_get
    check("P11 非 Picsum 收藏缺少 full 时不得拼成 Picsum",
          missing_full and picsum_calls == [], repr(picsum_calls))


def test_favorite_items_filter_merge_metadata():
    src = _write_jpeg(os.path.join(_TMP, "fav_src.jpg"), (8, 8, 8))
    sid = "x555"
    name = LIB.pin_favorite({"sid": sid, "full": src})
    st = {
        "favorites": ["p1", sid, "c9"],
        "fav_meta": {
            "p1": {"label": "net", "full": "https://example.invalid/p1.jpg",
                   "at": 10, "saved_file": r"D:\cache\p1.jpg"},
            sid: {"label": "local-fav", "full": src, "saved_file": name, "at": 20},
            "c9": {"label": "old", "full": "https://example.invalid/c9.jpg"},
        },
        "hidden_sids": ["p1"],
        "item_tags": {sid: ["海", "夜"], "c9": ["山"]},
        "theme_sched_on": False,
    }
    items = LIB.favorite_items(st)
    by_sid = {it["sid"]: it for it in items}
    check("F1 收藏列表新条目在前且旧收藏可回退时间",
          [it["sid"] for it in items] == ["c9", sid, "p1"],
          repr([it["sid"] for it in items]))
    check("F2 真实存在的私有副本优先于原始 full",
          by_sid[sid]["full"] == LIB.saved_copy_path(sid, name)
          and by_sid[sid]["_offline"] is True,
          repr(by_sid[sid]))
    check("F2b 离线副本的 thumbnail 也指向本地",
          by_sid[sid]["thumb"] == by_sid[sid]["full"]
          and not str(by_sid[sid]["thumb"]).startswith("http"),
          repr(by_sid[sid]))
    check("F3 导入带来的外部 saved_file 不会被当成副本",
          by_sid["p1"]["_offline"] is False
          and by_sid["p1"]["full"].startswith("https://"),
          repr(by_sid["p1"]))

    hidden = LIB.filter_items(items, st)
    check("F4 隐藏条目被滤掉且原对象仍在",
          [it["sid"] for it in hidden] == ["c9", sid]
          and hidden[0] is items[0],
          repr([it["sid"] for it in hidden]))
    tagged = LIB.filter_items(items, st, tag="海")
    check("F5 标签过滤只留匹配 sid",
          [it["sid"] for it in tagged] == [sid], repr([it["sid"] for it in tagged]))
    check("F6 空标签不过滤分类",
          len(LIB.filter_items(items, st, tag="")) == 2)

    payload = {
        "favorites": ["p1", "nAbC_12", "bad sid", "p1", "kzz"],
        "fav_meta": {
            "nAbC_12": {"label": "unsplash", "saved_file": "nAbC_12.jpg",
                        "full": "https://example.invalid/n.jpg"},
            "kzz": {"label": "sky"},
        },
        "item_tags": {"kzz": ["新"]},
        "hidden_sids": ["kzz"],
    }
    cand, added, dup, invalid = LIB.merge_favorites(st, payload)
    check("M1 导入计数：新增/重复/无效分开",
          (added, dup, invalid) == (2, 2, 1), repr((added, dup, invalid)))
    check("M2 候选配置不改原 st",
          st["favorites"] == ["p1", sid, "c9"] and "nAbC_12" in cand["favorites"])
    check("M3 导入不信任外部 saved_file",
          "saved_file" not in cand["fav_meta"].get("nAbC_12", {}),
          repr(cand["fav_meta"].get("nAbC_12")))
    check("M4 大小写混合 Unsplash sid 可导入",
          "nAbC_12" in cand["favorites"])

    exported = LIB.export_metadata(cand)
    check("X1 导出标记为 metadata 且含标签/隐藏",
          exported.get("kind") == "favorites-metadata"
          and "favorites" in exported and "item_tags" in exported)
    empty = {"favorites": [], "fav_meta": {}, "hidden_sids": [], "item_tags": {}}
    back, a2, d2, i2 = LIB.import_metadata(empty, exported)
    check("X2 metadata 可再导入且计数正确",
          a2 == len(exported["favorites"]) and d2 == 0 and i2 == 0
          and back["favorites"] == exported["favorites"],
          repr((a2, d2, i2, back["favorites"])))
    again, a3, d3, i3 = LIB.import_metadata(back, exported)
    check("X3 重复导入全部计为重复",
          a3 == 0 and d3 == len(exported["favorites"]) and i3 == 0,
          repr((a3, d3, i3)))
    check("X4 再导入后即使剔除 saved_file 仍能按 sid 命中本地副本",
          "saved_file" not in (back.get("fav_meta") or {}).get(sid, {})
          and any(it["sid"] == sid and it.get("_offline")
                  and it.get("thumb") == it.get("full")
                  for it in LIB.favorite_items(back)))


def test_favorite_items_batch_copy_index():
    favs = [f"p{1000+i}" for i in range(500)]
    st = {
        "favorites": list(favs),
        "fav_meta": {sid: {"label": sid, "full": f"https://example.invalid/{sid}.jpg"}
                     for sid in favs},
    }
    spies = {"isfile": 0, "scandir": 0, "makedirs": 0}
    real_isfile = LIB.os.path.isfile
    real_scandir = LIB.os.scandir
    real_makedirs = LIB.os.makedirs

    def _isfile(path):
        spies["isfile"] += 1
        return real_isfile(path)

    def _scandir(path):
        spies["scandir"] += 1
        return real_scandir(path)

    def _makedirs(*a, **k):
        spies["makedirs"] += 1
        return real_makedirs(*a, **k)

    LIB.os.path.isfile = _isfile
    LIB.os.scandir = _scandir
    LIB.os.makedirs = _makedirs
    try:
        items = LIB.favorite_items(st)
    finally:
        LIB.os.path.isfile = real_isfile
        LIB.os.scandir = real_scandir
        LIB.os.makedirs = real_makedirs
    check("B1 无副本时批量收藏只扫一次目录且不逐张 isfile",
          len(items) == 500 and spies["scandir"] == 1
          and spies["isfile"] == 0 and spies["makedirs"] == 0
          and all(not it.get("_offline") and str(it.get("full", "")).startswith("https://")
                  for it in items),
          repr(spies))

    old_sid = "p1999"
    old_name = LIB.pin_favorite({
        "sid": old_sid,
        "full": _write_jpeg(os.path.join(_TMP, "old_copy_src.jpg"), (3, 4, 5)),
    })
    old_st = {
        "favorites": [old_sid],
        "fav_meta": {old_sid: {"label": "old", "full": "https://example.invalid/old.jpg"}},
    }
    hit = LIB.favorite_items(old_st)
    check("B2 实际存在的旧副本即使没有 saved_file 也能命中",
          hit and hit[0]["sid"] == old_sid and hit[0].get("_offline") is True
          and os.path.basename(hit[0]["full"]) == old_name,
          repr(hit[0] if hit else None))

    real_scandir = LIB.os.scandir
    LIB.os.scandir = lambda *_a, **_k: (_ for _ in ()).throw(OSError("scan denied"))
    try:
        degraded = LIB.favorite_items(old_st)
    finally:
        LIB.os.scandir = real_scandir
    check("B3 批量读目录失败时回落原链接",
          degraded and degraded[0].get("_offline") is False
          and degraded[0].get("full") == "https://example.invalid/old.jpg",
          repr(degraded[0] if degraded else None))


def test_static_compat():
    src = open(os.path.join(_SRC, "wp_settings.py"), encoding="utf-8").read()
    check("T1 仍保留 FAV_PREFIXES 默认白名单含 x/n",
          'FAV_PREFIXES = ("p", "b", "o", "c", "l", "k", "x", "n")' in src)
    check("T2 sid 正则仍允许大写且用 \\Z",
          r'[a-z][A-Za-z0-9_.\-]{0,63}\Z' in src)
    check("T3 保存仍走 atomic_write 与 .bak",
          "atomic_write(SETTINGS_FILE" in src and "atomic_write(BACKUP_FILE" in src)
    lib_src = open(os.path.join(_SRC, "wp_library.py"), encoding="utf-8").read()
    check("T4 图库模块不反向导入 GUI",
          "wallpaper_picker_gui" not in lib_src)
    check("T5 网络取图使用 full_url/http_get",
          "full_url" in lib_src and "http_get" in lib_src)
    check("T6 副本与索引落盘走 atomic_write",
          "atomic_write" in lib_src)


def test_hot_cold_storage_split():
    _reset_settings_flags()
    d = os.path.join(_TMP, "hot_cold_split")
    os.makedirs(d, exist_ok=True)
    orig_s, orig_b = WSC.SETTINGS_FILE, WSC.BACKUP_FILE
    orig_c, orig_cb = WSC.LIBRARY_STATE_FILE, WSC.LIBRARY_BACKUP_FILE
    orig_aw = WSC.atomic_write
    try:
        WSC.SETTINGS_FILE = os.path.join(d, "settings.json")
        WSC.BACKUP_FILE = WSC.SETTINGS_FILE + ".bak"
        WSC.LIBRARY_STATE_FILE = os.path.join(d, "library_state.json")
        WSC.LIBRARY_BACKUP_FILE = WSC.LIBRARY_STATE_FILE + ".bak"

        st = WSC._default_settings()
        st["favorites"] = [f"p{i}" for i in range(200)]
        st["fav_meta"] = {f"p{i}": {"label": f"wall-{i}", "w": 1920, "h": 1080} for i in range(200)}
        st["seen"] = [f"p{i}" for i in range(300)]
        st["interval_min"] = 60
        st["ui_scheme"] = "parchment"
        ok = WSC.save_settings(st)
        hot_size = os.path.getsize(WSC.SETTINGS_FILE)
        hot_raw = json.load(open(WSC.SETTINGS_FILE, "r", encoding="utf-8"))
        cold_raw = json.load(open(WSC.LIBRARY_STATE_FILE, "r", encoding="utf-8"))
        loaded = WSC.load_settings()
        check("HC1 热配置瘦身(<2KB)且不含冷键，冷档与回读完整",
              ok and hot_size < 2048
              and not any(k in hot_raw for k in ("favorites", "fav_meta", "seen"))
              and len(cold_raw.get("favorites", [])) == 200
              and len(cold_raw.get("seen", [])) == 300
              and len(loaded["favorites"]) == 200
              and len(loaded["seen"]) == 300,
              repr((hot_size, list(hot_raw.keys()))))

        written = []
        def _spy_aw(path, mode="wb", **kw):
            written.append(os.path.abspath(path))
            return orig_aw(path, mode, **kw)

        WSC.atomic_write = _spy_aw
        st["interval_min"] = 30
        st["ui_scheme"] = "vinyl"
        ok2 = WSC.save_settings(st)
        WSC.atomic_write = orig_aw
        cold_abs = os.path.abspath(WSC.LIBRARY_STATE_FILE)
        cold_bak_abs = os.path.abspath(WSC.LIBRARY_BACKUP_FILE)
        check("HC2 仅改热配置时零重写冷档",
              ok2 and os.path.abspath(WSC.SETTINGS_FILE) in written
              and cold_abs not in written and cold_bak_abs not in written,
              repr(written))

        for p in (WSC.LIBRARY_STATE_FILE, WSC.LIBRARY_BACKUP_FILE):
            if os.path.exists(p):
                os.remove(p)
        legacy = {
            "interval_min": 45,
            "favorites": ["p901", "p902"],
            "fav_meta": {"p901": {"label": "legacy"}},
            "seen": ["p901", "p902", "p903"],
        }
        with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        mig = WSC.load_settings()
        ok3 = WSC.save_settings(mig)
        hot_after = json.load(open(WSC.SETTINGS_FILE, "r", encoding="utf-8"))
        cold_after = json.load(open(WSC.LIBRARY_STATE_FILE, "r", encoding="utf-8"))
        check("HC3 2.15 混合旧档自动无感迁移并冷热分家",
              ok3 and mig["favorites"] == ["p901", "p902"]
              and "favorites" not in hot_after
              and cold_after.get("favorites") == ["p901", "p902"]
              and len(cold_after.get("seen", [])) == 3,
              repr((mig["favorites"], hot_after, cold_after)))

        # HC4 冷档双损坏锁写保护：热档正常，人为写坏冷档与冷档 .bak
        _reset_settings_flags()
        bad_cold_raw = "{corrupt_cold"
        with open(WSC.LIBRARY_STATE_FILE, "w", encoding="utf-8") as f:
            f.write(bad_cold_raw)
        with open(WSC.LIBRARY_BACKUP_FILE, "w", encoding="utf-8") as f:
            f.write("[[bad")
        st_bad = WSC.load_settings()
        blocked, reason = WSC.settings_write_status()
        save_blocked = WSC.save_settings(st_bad)
        cold_still_intact = open(WSC.LIBRARY_STATE_FILE, "r", encoding="utf-8").read() == bad_cold_raw
        check("HC4a 冷档双损坏触发锁写且普通保存不覆写坏档",
              (blocked, reason) == (True, "corrupt")
              and save_blocked is False
              and cold_still_intact,
              repr((blocked, reason, save_blocked, cold_still_intact)))
        rebuilt_ok = WSC.rebuild_settings_after_backup(st_bad)
        corrupt_baks = [n for n in os.listdir(d) if n.startswith("library_state.json.corrupt")]
        cold_rebuilt = json.load(open(WSC.LIBRARY_STATE_FILE, "r", encoding="utf-8"))
        check("HC4b 重建后生成 .corrupt 备份且新冷档恢复正常",
              rebuilt_ok and bool(corrupt_baks) and isinstance(cold_rebuilt, dict)
              and WSC.settings_write_status() == (False, ""),
              repr((rebuilt_ok, corrupt_baks, WSC.settings_write_status())))

        # HC5 启动后首次改热设置零写放大：冷档 mtime_ns 完全不变
        _reset_settings_flags()
        st_boot = WSC.load_settings()
        mtime_before = os.stat(WSC.LIBRARY_STATE_FILE).st_mtime_ns
        time.sleep(0.02)
        st_boot["theme_mode"] = "dark"
        ok5 = WSC.save_settings(st_boot)
        mtime_after = os.stat(WSC.LIBRARY_STATE_FILE).st_mtime_ns
        check("HC5 启动后首次仅改热设置零重写冷档（mtime_ns 不变）",
              ok5 and mtime_after == mtime_before,
              repr((ok5, mtime_before, mtime_after)))
    finally:
        WSC.atomic_write = orig_aw
        WSC.SETTINGS_FILE, WSC.BACKUP_FILE = orig_s, orig_b
        WSC.LIBRARY_STATE_FILE, WSC.LIBRARY_BACKUP_FILE = orig_c, orig_cb


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    print(f"== 收集到 {len(tests)} 个测试函数\n")
    try:
        for t in tests:
            try:
                t()
            except _CheckFail:
                pass
            except Exception as e:
                FAILS.append(f"{t.__name__} 异常: {e!r}"[:160])
                print(f"FAIL {t.__name__} 抛出异常  {e!r}"[:220])
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
        shutil.rmtree(_APPDATA, ignore_errors=True)
    print(f"\n== RESULT: {'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
    sys.exit(0 if not FAILS else 1)
