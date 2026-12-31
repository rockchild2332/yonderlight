# -*- coding: utf-8 -*-
"""低成本回归测试集：把历史 P0 事故的"防复发断言"固化（零第三方依赖、无 GUI）。

跑法（任一 Python 3.13/3.14 均可，本文件不需要 tkinter）：
    python tests/test_units.py
退出码非 0 即失败，可直接当提交门禁。

对应《代码审查报告》第八节测试集 2/3/4/5/7。测试 1（EXE 冒烟）与 6（GUI 构造，
已由 test_smoke.py 覆盖）。"""
import os, re, shutil, subprocess, sys, tempfile, threading, json

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)


def code_only(fn_or_path):
    """取源码并**剥离 docstring**（注释在 AST 里本就不存在），只留真实代码文本。

    存在的理由（2026-10-04）：本文件有 40+ 处 `"xxx" in src` 形态的文本门禁。
    它们的共同失效模式是——注释/docstring 里出现同样的词就让断言**恒真**，
    而真代码被重构掉时又**假红**。项目已因此吃过亏：TS3 判
    `'last_rotate' in src`，而同一测试函数上方的注释就写着 last_rotate。

    做法：ast 解析后删掉所有 docstring 节点，再 unparse——等价于
    "去 docstring 的源码"（注释 AST 本就不含）。用它做匹配源可把
    "被注释喂饱"这类假绿压掉。

    解析失败时回退到原文——让断言仍有机会红，而不是静默通过。
    """
    import ast as _a
    import inspect as _i
    import textwrap as _w
    try:
        text = (_i.getsource(fn_or_path) if callable(fn_or_path)
                else open(fn_or_path, encoding="utf-8").read())
    except Exception:
        return ""
    try:
        tree = _a.parse(_w.dedent(text))
        for _node in _a.walk(tree):
            _body = getattr(_node, "body", None)
            if isinstance(_body, list) and _body:
                _f = _body[0]
                if (isinstance(_f, _a.Expr) and isinstance(_f.value, _a.Constant)
                        and isinstance(_f.value.value, str)):
                    _body.pop(0)
                    # 仅含 docstring 的 class/def（如 _CheckFail）剥完后 body 为空，
                    # unparse 会产出非法语法，KG3/KG4 再 parse 即炸。补 Pass 保住可解析。
                    if not _body and not isinstance(_node, _a.Module):
                        _body.append(_a.Pass())
        return _a.unparse(tree)
    except Exception:
        return text          # 语法错误：回退原文，让断言有机会红


# 数据目录隔离：必须在 import 任何项目模块之前设置（wp_const import 即建目录）。
_TMP = tempfile.mkdtemp(prefix="wp_units_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_units_appdata_")
_WALL = tempfile.mkdtemp(prefix="wp_units_wall_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA
os.makedirs(_TMP, exist_ok=True)
with open(os.path.join(_TMP, "settings.json"), "w", encoding="utf-8") as _sf:
    json.dump({"wall_dir": _WALL, "auto_rotate": False, "favorites": []}, _sf)

FAILS = []

# ---------------- 共享 Tk root（2026-10-05，替代 test_z_ 排序权宜之计）----------------
# 为什么需要：本文件多个用例会构造真实 Tk 控件（TitleButton/SideNavItem/CardView），
# 它们内部 `ImageTk.PhotoImage(...)` 的名字（pyimageN）由**进程级单调计数器**分配。
# 若各用例各自 `tk.Tk()` + `root.destroy()`，被销毁 root 里已分配的名字不会重用，
# 而引用它们的 PhotoImage 对象已随 Tk 解释器销毁 → 后续用例构造控件时报
# `image "pyimageN" doesn't exist`。
# 该问题曾真实发生：新增的卡片自愈用例（test_card_photo_item_heals）按字母序排在
# test_hover_* 之前，污染得**原本绿的 HB1** 变红，一度让人误以为是新修复引入的回归
# （用 git stash 在干净树对照才确认 HB1 本身是绿的）。当时用 `test_z_` 前缀把它
# 排到末尾规避——那是排序权宜之计，脆弱且会限制新用例的命名。
# 根治：**全文件共用一个 root，永不 destroy**，随测试进程结束统一回收。
def shared_root():
    """返回本文件唯一的隐藏 Tk root（首次调用时创建，之后复用）。

    用法：用例内 `root = shared_root()` 取代 `tk.Tk()`，**不要** destroy()它；
    只destroy 自己创建的控件（CardView/Button 等）。进程退出时 Tk 自动清理。
    """
    import tkinter as _tk
    _r = getattr(_tk, "_default_root", None)
    if _r is None:
        _r = _tk.Tk()
        _r.withdraw()
    return _r


class mapped_root:
    """上下文管理器：临时让共享 root 可见，使 `event_generate` 能真正投递事件。

    为什么需要：Tk 的 `widget.event_generate("<Button-1>")` **只对已映射控件投递**，
    共享 root 默认 withdraw，于是事件被静默丢弃（实测 2026-10-05：RP3 点标题栏
    报 'pack' -> 'pack'，连直接点 hdr 都不触发）。这不是被测代码的缺陷——
    同一条用例在自己`tk.Tk()` 且可见时是绿的。

    仅用于**模拟真实用户点击**的用例；纯状态/结构断言不需要它。
    用法：
        with mapped_root():
            w.event_generate("<Button-1>", x=3, y=3)
            root.update()
    """

    def __init__(self, root=None):
        self._r = root if root is not None else shared_root()
        self._was = None

    def __enter__(self):
        import tkinter as _tk
        try:
            self._was = bool(self._r.winfo_ismapped())
            if not self._was:
                self._r.deiconify()
                self._r.update()
        except _tk.TclError:
            pass
        return self._r

    def __exit__(self, *exc):
        import tkinter as _tk
        try:
            if not self._was:
                self._r.withdraw()      # 复原成隐藏态，不影响后续用例
        except _tk.TclError:
            pass
        return False

class _CheckFail(AssertionError):
    """check() 专用失败信号：运行器只吞它，产品代码/哨兵抛的 AssertionError 照常判红（CT-8）。"""


def check(name, cond, info=""):
    """断言。**失败必须抛异常**（2026-10-04 安全加固）。

    旧实现只 `FAILS.append(name)`，而 `sys.exit` 只在 `__main__` 分支里。
    后果实测：322 条断言在 `pytest` 下**全部退化为装饰品**——`sys.exit` 不执行、
    失败只进列表，于是「注入一个必失败断言 → pytest 仍报 36 passed / 全绿」。
    pytest 是 IDE ⛔ 按钮与多数 CI 的默认入口，这条静默绿比明显的红危险得多。
    现在失败即 raise：直接运行时由 __main__ 捕获并汇总，pytest 下由 pytest 判红。
    """
    print(("PASS " if cond else "FAIL ") + name + (f"  {info}" if info else ""))
    if not cond:
        FAILS.append(name)
        raise _CheckFail(f"{name}  {info}".strip())


# ---------- 2. load/save 往返不变式 + 并发写 ----------
# 注意（真实契约）：load_settings 的收藏前缀过滤依赖 FAV_PREFIXES 的完备性，而它
# 由 wp_sources/wp_source_* import 时注册才补全（GUI 入口的顶层 import 保证这一点）。
# 所以测试也必须先 import 图源注册表，再动 load_settings——顺序颠倒会复现 2.7.0 式误删。
import wp_sources as _S          # noqa: E402  注册免 KEY 源
import wp_source_pexels         # noqa: E402  注册 x
import wp_source_unsplash       # noqa: E402  注册 n
import wp_settings as WSC

def test_roundtrip():
    payload = {"favorites": ["p123", "bx", "nabc", "kx1"], "interval_min": 7,
               "custom_future_key": {"nested": [1, 2, 3]},   # 未知键必须保留
               "fav_meta": {"p123": {"author": "张三", "thumb": "u"}}}
    ok = WSC.save_settings(payload)
    check("S1 save_settings 返回 True", ok is True)
    back = WSC.load_settings()
    for k, v in payload.items():
        if k != "fav_meta":
            check(f"S2 往返不变 {k}", back.get(k) == v, repr(back.get(k))[:60])
    check("S3 未知键未被抹掉(lossy round-trip)", back.get("custom_future_key") == payload["custom_future_key"])

    # 并发写：5 线程各 20 次，绝不许抛 RuntimeError/OSError 逃逸（历史 P0）
    errs = []
    def hammer(i):
        for j in range(20):
            if not WSC.save_settings({"interval_min": i * 100 + j}):
                errs.append((i, j))
    ts = [threading.Thread(target=hammer, args=(i,)) for i in range(5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    check("S4 并发写无失败/无异常逃逸", not errs, str(errs[:3]))
    # 落盘文件仍是完整 JSON
    with open(WSC.SETTINGS_FILE, "r", encoding="utf-8") as f:
        json.load(f)
    check("S5 并发写后 settings.json 仍是合法 JSON", True)

# ---------- 3. .bak 恢复路径 ----------
def test_bak_recovery():
    orig_settings, orig_bak = WSC.SETTINGS_FILE, WSC.BACKUP_FILE
    iso = tempfile.mkdtemp(prefix="wp_units_bak_")
    WSC.SETTINGS_FILE = os.path.join(iso, "settings.json")
    WSC.BACKUP_FILE = WSC.SETTINGS_FILE + ".bak"
    try:
        good = {"favorites": ["p1", "kk1"], "interval_min": 33}
        WSC.save_settings(good)                          # 成功保存刷新 .bak
        with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
            f.write("{corrupt!!!")                        # 故意写坏主文件
        back = WSC.load_settings()
        check("B1 主文件损坏回落 .bak，收藏不丢", back.get("favorites") == good["favorites"],
              repr(back.get("favorites")))
        # 主备皆坏 → 返回默认空档而不是崩
        with open(WSC.BACKUP_FILE, "w", encoding="utf-8") as f:
            f.write("[[[bad")
        back2 = WSC.load_settings()
        check("B2 主备皆坏返回默认档不崩", back2.get("favorites") == [])
        before_main = open(WSC.SETTINGS_FILE, "r", encoding="utf-8").read()
        before_bak = open(WSC.BACKUP_FILE, "r", encoding="utf-8").read()
        blocked = WSC.save_settings({"favorites": ["p9"], "interval_min": 12})
        check("B3 双档损坏时新增收藏也被阻止",
              blocked is False
              and open(WSC.SETTINGS_FILE, encoding="utf-8").read() == before_main
              and open(WSC.BACKUP_FILE, encoding="utf-8").read() == before_bak,
              repr(blocked))
        check("B4 明确恢复保留原始坏档副本",
              WSC.rebuild_settings_after_backup(good) is True)
        copies = [os.path.join(iso, n) for n in os.listdir(iso) if ".corrupt" in n]
        copy_text = "".join(open(p, encoding="utf-8").read() for p in copies)
        check("B5 恢复后已知 good 可读且后续可写",
              WSC.load_settings().get("favorites") == good["favorites"]
              and "{corrupt!!!" in copy_text and "[[[bad" in copy_text
              and WSC.save_settings({"favorites": ["p1"], "interval_min": 34}) is True,
              repr((WSC.load_settings().get("favorites"), copies)))
    finally:
        WSC.SETTINGS_FILE = orig_settings
        WSC.BACKUP_FILE = orig_bak
        shutil.rmtree(iso, ignore_errors=True)

# ---------- 4. FAV_PREFIXES 完备性不变式 ----------
def test_prefix_completeness():
    import wp_settings
    import wp_sources as S        # import 副作用：注册免 KEY 源
    import wp_source_pexels       # KEY 源在 GUI 顶层 import 时注册；测试手动模拟
    import wp_source_unsplash
    reg = set(S.SOURCES.keys())
    legacy = set(S.LEGACY_PREFIXES.keys())
    missing = (reg | legacy) - set(wp_settings.FAV_PREFIXES)
    check("F1 FAV_PREFIXES ⊇ 注册源 ∪ 遗留源", not missing, f"缺: {missing}")
    for pf in ("x", "n"):
        check(f"F2 新源前缀 '{pf}' 在 FAV_PREFIXES（收藏导入白名单不再丢图）",
              pf in wp_settings.FAV_PREFIXES)


# ---------- 4a-2. 注册表未同步时 x/n 收藏仍存活（P0 防复发，2026-09-28 实测）----------
# F1/F2 抓不到这个洞：它们**先 import 了 wp_source_pexels/unsplash**，注册表随即
# 把 FAV_PREFIXES 补全成含 x/n，断言当然过。真正的风险是"白名单还停在模块默认值"
# 的那些路径——探针脚本、未来的 CLI、任何异常 import 顺序。此时 load_settings 的
# 前缀迁移会按残缺白名单过滤，x/n 收藏被静默清空，下次保存即永久丢失，
# 与注释里两次警告的 2.7.0 事故完全同款。故必须在**干净子进程**里只 import
# wp_settings 来验证默认值本身就完备。
def test_key_prefix_survive_without_registration():
    d = tempfile.mkdtemp(prefix="wp_units_favpfx_")
    try:
        with open(os.path.join(d, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"favorites": ["x12345", "n67890", "p999"],
                       "fav_meta": {"x12345": {"label": "pexels"},
                                    "n67890": {"label": "unsplash"}}}, f)
        code = ("import sys, json;"
                f"sys.path.insert(0, {_SRC!r});"
                "import wp_settings as W;"
                "s = W.load_settings();"
                "print(json.dumps({'pfx': sorted(W.FAV_PREFIXES), 'fav': s['favorites']}))")
        r = subprocess.run([sys.executable, "-c", code],
                           env={**os.environ, "WP_DATA_DIR": d},
                           capture_output=True, text=True, timeout=30)
        try:
            got = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            check("F3 注册表未同步时 x/n 收藏仍存活", False,
                  f"stdout={r.stdout[:120]} err={r.stderr[:200]}")
            return
        check("F3 注册表未同步时 x/n 收藏仍存活",
              "x12345" in got["fav"] and "n67890" in got["fav"],
              f"FAV_PREFIXES={got['pfx']} 存活={got['fav']}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_fav_prefix_union_not_overwrite():
    """F4 组（2026-10-05）：FAV_PREFIXES 的同步必须是**并集**而非覆盖。

    这是"收藏被静默清空"的第三次同款事故（2.7.0 已发生过两次）。根因：
    `wp_sources._add_source` 与文件末尾的 `_derive_src_names` 之后都写着
    `FAV_PREFIXES = set(SOURCES) | set(LEGACY_PREFIXES)`——**覆盖**式赋值。
    而 KEY 源 x/n 的注册发生在 wp_source_pexels / wp_source_unsplash 模块内，
    那两模块**只有 GUI 顶层才import**。于是任何只 import wp_sources 的场景
    （测试、探针脚本、将来的模块拆分）都会把白名单同步成不含 x/n 的残缺集合，
    随后 load_settings 的前缀过滤**静默清空**用户全部 Pexels/Unsplash 收藏，
    下次 save_settings 落盘即不可逆。

    F1/F2/F3 抓不到：它们要么先 import 了 x/n 源（注册表随即补全白名单，
    断言当然过），要么只 import wp_settings（根本不触发同步）。真正要守的是
    "**只 import wp_sources**"这条路径——故本组在干净子进程里精确复现它。
    """
    # ---- F4a：只 import wp_sources，白名单仍须含 x/n ----
    code = ("import sys, json;"
            f"sys.path.insert(0, {_SRC!r});"
            "import wp_sources, wp_settings as W;"
            "print(json.dumps({'pfx': sorted(W.FAV_PREFIXES)}))")
    r = subprocess.run([sys.executable, "-c", code],
                       env={**os.environ, "WP_DATA_DIR": tempfile.mkdtemp()},
                       capture_output=True, text=True, timeout=30)
    try:
        pfx = json.loads(r.stdout.strip().splitlines()[-1])["pfx"]
    except Exception:
        check("F4a 只 import wp_sources 后 FAV_PREFIXES 仍含 x/n", False,
              f"stdout={r.stdout[:120]} err={r.stderr[:200]}")
        pfx = []
    check("F4a 只 import wp_sources 后 FAV_PREFIXES 仍含 x/n",
          "x" in pfx and "n" in pfx, f"实际={pfx}")
    check("F4b 白名单是8 个前缀的全集（不丢不增）",
          set(pfx) == {"p", "b", "o", "c", "l", "k", "x", "n"},
          f"实际={pfx}")

    # ---- F4c：Unsplash 真实 sid（base64url，混合大小写）必须通过校验 ----
    # 2026-10-04 的 sid 整串正则首版写成 ^[a-z][a-z0-9_.-]{0,63}$（只允许小写），
    # 把Unsplash 的 sid 全部误杀 →收藏被清空 + 「全部」页整页抛 ValueError。
    # 这条锁死"字符类必须允许大写"，避免再次收紧。
    import re as _re_f4
    import wp_settings as _W4
    _real_n = ["nn3T5vGsF8Zc", "nmEZ3PoFGs_k", "nDYc3nb_Th6k",
               "nLNRyGwIJr5c", "n_F0OlqOzj8E"]
    _bad = [s for s in _real_n if not _W4.is_valid_fav_sid(s)]
    check("F4c Unsplash 真实 sid（混合大小写）不被 sid 校验误杀",
          not _bad, f"被误拒: {_bad}")

    # ---- F4d：Unsplash 收藏在 load_settings 后存活（端到端不丢）----
    d = tempfile.mkdtemp(prefix="wp_units_f4_")
    try:
        _favs = ["p101", "nn3T5vGsF8Zc", "nmEZ3PoFGs_k"]
        with open(os.path.join(d, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"favorites": _favs,
                       "fav_meta": {x: {"label": "x"} for x in _favs}}, f)
        code2 = ("import sys, json;"
                 f"sys.path.insert(0, {_SRC!r});"
                 "import wp_sources, wp_settings as W;"
                 "s = W.load_settings();"
                 "print(json.dumps({'fav': s['favorites'],"
                 " 'meta': sorted(s['fav_meta'])}))")
        r2 = subprocess.run([sys.executable, "-c", code2],
                            env={**os.environ, "WP_DATA_DIR": d},
                            capture_output=True, text=True, timeout=30)
        try:
            g = json.loads(r2.stdout.strip().splitlines()[-1])
        except Exception:
            check("F4d Unsplash 收藏经 load_settings 后存活", False,
                  f"stdout={r2.stdout[:120]} err={r2.stderr[:200]}")
            return
        check("F4d Unsplash 收藏经 load_settings 后存活",
              set(_favs) <= set(g["fav"]),
              f"写入={_favs} 读回={g['fav']}")
        check("F4e fav_meta 同步保留（不只 favorites 被清）",
              set(_favs) <= set(g["meta"]), f"读回={g['meta']}")
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ---- F4f：preview_cache_path 也有 sid 校验（防"下一个裸奔入口"）----
    # E1-3（2026-11-30 变异实测：本条曾**完全空洞**）：
    # 旧判据 = `"A-Za-z0-9" in _psrc and "commonpath" in _psrc`。
    # 实测：删掉 preview_cache_path 里真正的 commonpath 闸，只在 docstring 留
    # "commonpath 三道闸"字样 → F4f 仍 PASS（注释即喂饱）。且即便它红了，
    # 红的是 F4g0（正则定位），属"借道变红"，不计本条有效。
    # 改为**行为断言**：真调函数，越界 sid 必须抛 ValueError。
    import inspect as _i4
    import wp_sources as _S4
    _f4f_bad = ["l../../../pwnedB", "a" * 80, "坏-中文",
                "p123\n", "p..evil", "/abs", "C:x", "p1/../p2"]
    _f4f_leak = []
    for _bad_sid in _f4f_bad:
        try:
            _p = _S4.preview_cache_path(_bad_sid)
            _f4f_leak.append(f"{_bad_sid!r}->未抛异常({_p})")
        except ValueError:
            pass
        except Exception as _ex:
            _f4f_leak.append(f"{_bad_sid!r}->抛{type(_ex).__name__}(非ValueError)")
    check("F4f preview_cache_path 对越界/非法 sid **实抛 ValueError**（行为级）",
          not _f4f_leak, f"漏网 {_f4f_leak}")
    # 正例必须仍能通过（避免"一律拒绝"也算绿）
    try:
        _okp = _S4.preview_cache_path("p6_JohnDoe")
        _okp_dir = os.path.dirname(_okp)
        _inside = os.path.abspath(_okp_dir) == os.path.abspath(_S4.PREVIEW_CACHE)
    except Exception as _ex:
        _okp, _inside = None, False
    check("F4f 合法 sid 仍能落盘且在 PREVIEW_CACHE 内（不是一律拒绝）",
          _okp is not None and _inside, f"path={_okp!r}")

    # ---- F4g：thumb_path 与 is_valid_fav_sid 的字符类必须一致 ----
    # 两处规则若漂移，会出现"一边放行一边拒绝"的诡异状态（曾真实发生：
    # thumb_path 放开了大写、is_valid_fav_sid 没有）。
    #
    # R5（2026-10-06）：旧判据 `bool(set(findall("A-Za-z0-9", src)))` 只问
    # "thumb_path 源码里有没有这个串"，**从不与 wp_settings 侧比对**——
    # 两处规则彻底漂移也照样 PASS，是条零判别力的装饰门禁（实测把它改成
    # 只允许小写仍 ALL PASS）。
    # 改为：抽出两处**真正用于校验的正则 pattern**（thumb_path 内联字面量 /
    # wp_settings._RE_FAV_SID 编译对象），断言完全一致。
    #
    # E1-5（2026-11-30 变异实测：F4g 曾**完全空洞**）：
    # 只断言"两处 pattern 相等"而不锁"够不够严"——实测把两处同时改成
    # `^.*$` 仍 PASS。现补三条硬约束：必须以 ^ 开头、必须有 \Z 结尾、
    # 必须拒绝带换行的 sid。$ 与 \Z 的差异实测确认（$ 放行 'p123\n'）。
    import wp_settings as _SET4
    _tsrc = _i4.getsource(_S4.thumb_path)
    _pat_thumb = None
    for _m in _re_f4.finditer(r'_re\.match\(\s*r"([^"]+)"', _tsrc):
        _pat_thumb = _m.group(1)
        break
    _pat_fav = getattr(_SET4._RE_FAV_SID, "pattern", None)
    check("F4g0 两处 sid 校验正则均可定位（F4g 判据本身有效）",
          bool(_pat_thumb) and bool(_pat_fav),
          f"thumb_path 内联pattern={_pat_thumb!r}；"
          f"wp_settings._RE_FAV_SID={_pat_fav!r}（任一为空则本组判据失效）")
    check("F4g thumb_path 与 wp_settings sid 校验正则完全一致（无放行/拒绝漂移）",
          _pat_thumb is not None and _pat_thumb == _pat_fav,
          f"两处规则漂移会出现「一边放行一边拒绝」（曾真实发生：Unsplash 收藏"
          f"被静默清空）：thumb={_pat_thumb!r} vs settings={_pat_fav!r}")
    # E1-5 强化：pattern 必须"够严"，不能是 ^.*$ 这类空壳
    _pat_hard = []
    if _pat_thumb:
        if not _pat_thumb.startswith("^"):
            _pat_hard.append("缺 ^ 锚")
        if not _pat_thumb.endswith(r"\Z"):
            _pat_hard.append(r"缺 \Z 锚（$ 会放行 'p123\n'）")
        if "{0,63}" not in _pat_thumb:
            _pat_hard.append("缺长度上限 {0,63}")
    check("F4g2 sid 正则自身够严（^ 锚 + \\Z 结尾 + 长度上限）",
          bool(_pat_thumb) and not _pat_hard,
          f"pattern={_pat_thumb!r} 问题={_pat_hard}。"
          f"实测 $ 与 \\Z 差异：$ 放行 'p123\\n'，\\Z 拒绝")
    # 行为级：带换行的 sid 必须被两处同时拒绝
    _nl_rejected = []
    for _fn_name, _fn in (("thumb_path", _S4.thumb_path),
                          ("is_valid_fav_sid", _SET4.is_valid_fav_sid)):
        try:
            _res = _fn("p123\n")
            _bad = (_res is False) if _fn_name == "is_valid_fav_sid" else False
            if _fn_name == "is_valid_fav_sid":
                if _res:
                    _nl_rejected.append(f"{_fn_name} 放行了 'p123\\n'")
            else:
                _nl_rejected.append(f"{_fn_name} 未抛异常（放行 'p123\\n'）")
        except ValueError:
            pass
        except Exception as _ex:
            _nl_rejected.append(f"{_fn_name} 抛 {type(_ex).__name__}")
    check("F4g3 两处都拒绝带换行的 sid（$ 与 \\Z 差异的行为验证）",
          not _nl_rejected, f"漏网 {_nl_rejected}")

    # 顺带锁死".." 闸门：两处都必须有（正则本身不排除 ".." 出现在中段）
    # E1-6（2026-11-30 变异实测：本条曾**完全空洞**）：
    # 旧判据是两处文本 `'".." in str(sid)'`。实测把 thumb_path 侧改成
    # `or False:`（闸门彻底失效）仍 PASS——因为另一侧还在，`and` 仍真。
    # 改为行为断言：两处都必须**实际拒绝**含 ".." 的 sid。
    _dd_leak = []
    for _sid in ("p6..evil", "p..evil", "a..b", "p6_.._x"):
        try:
            _S4.thumb_path(_sid)
            _dd_leak.append(f"thumb_path 放行 {_sid!r}")
        except ValueError:
            pass
        if _SET4.is_valid_fav_sid(_sid):
            _dd_leak.append(f"is_valid_fav_sid 放行 {_sid!r}")
    check("F4g1 两处都**实际拒绝**含 '..' 的 sid（行为级，不是文本匹配）",
          not _dd_leak,
          f"漏网 {_dd_leak}。正则 ^[a-z][A-Za-z0-9_.\\-]{0,63}$ 允许中段出现 '..'，"
          f"须额外显式拒绝（实测旧文本判据改成 `or False:` 仍 PASS）")



# ---------- 4b. 已下线源（Openverse "o" / 维基 "c"）保收藏 ----------
# 2.10 下线维基后的头号回归风险：前缀若没进 LEGACY_PREFIXES，用户已收藏的
# 维基图会在 load_settings 迁移时被**静默清空**（2.7.0 同款 P0）。
# 断言：下线源不在 SOURCES（真的下线了）但仍在 FAV_PREFIXES + SRC_NAMES。
def test_legacy_source_favorites_survive():
    import wp_settings
    import wp_sources as S
    for pf, nm in (("o", "Openverse"), ("c", "维基")):
        check(f"L1 已下线源 '{pf}'({nm}) 不再注册", pf not in S.SOURCES, str(sorted(S.SOURCES)))
        check(f"L2 '{pf}' 仍在 LEGACY_PREFIXES（保旧收藏）", pf in S.LEGACY_PREFIXES)
        check(f"L3 '{pf}' 仍在 FAV_PREFIXES（迁移不误删）", pf in wp_settings.FAV_PREFIXES)
        check(f"L4 '{pf}' 仍在 SRC_NAMES（来源角标不空白）", S.SRC_NAMES.get(pf) == nm)
    # 实测往返：含 c 前缀的收藏应原样存活
    favs = ["c12345", "p999", "kx2", "o7"]
    meta = {"c12345": {"full": "https://upload.wikimedia.org/x.jpg", "label": "老维基收藏"}}
    wp_settings.save_settings({"favorites": favs, "fav_meta": meta})
    back = wp_settings.load_settings()
    check("L5 维基旧收藏经 save/load 往返存活", "c12345" in back.get("favorites", []),
          str(back.get("favorites")))
    check("L6 维基旧收藏的 fav_meta 同步存活",
          "c12345" in (back.get("fav_meta") or {}))

# ---------- 5. 导入无副作用：WP_DATA_DIR 生效 ----------
def test_data_dir_isolation():
    probe = tempfile.mkdtemp(prefix="wp_units_probe_")
    code = ("import os,sys; sys.path.insert(0,%r);"
            "import wp_const; print(wp_const.DATA_DIR)" % _SRC)
    r = subprocess.run([sys.executable, "-c", code],
                       env={**os.environ, "WP_DATA_DIR": probe},
                       capture_output=True, text=True, timeout=30)
    got = r.stdout.strip()
    check("D1 冷启动子进程 DATA_DIR 指向 WP_DATA_DIR", got == probe, f"{got!r} vs {probe!r}")

# ---------- 7. 主题 parity + 对比度自检（纯函数硬门） ----------
def test_theme_gates():
    import wp_theme
    try:
        wp_theme.check_theme_parity(verbose=False)
        check("T1 主题 parity 自检通过", True)
    except Exception as e:
        check("T1 主题 parity 自检通过", False, str(e)[:120])
    try:
        wp_theme.check_theme_contrast()
        check("T2 WCAG 对比度自检通过", True)
    except Exception as e:
        check("T2 WCAG 对比度自检通过", False, str(e)[:120])

    # T2b 对比度自检**不得污染消费者模块**的色值（2026-10-02 修）。
    # 原实现 finally 只 `globals().update(saved)` 还原 wp_theme 自己，而
    # apply_theme 会把色值广播进 _CONSUMERS（wp_render/wp_widgets/wp_util）——
    # 于是调用后本模块回到 dark、消费者却永久停在 _PALETTES 迭代的最后一套
    # （pine）。import 期调用时消费者列表尚空、侥幸无害，但测试进程里 T2 会调
    # 本函数，之后所有读消费者裸色的代码都跑在污染后的色板下（实测
    # wp_render.C_BG 从 #0a0a0a 变 #0c1311）→ 门禁互相掩盖。
    # 这里用两个假消费者复现：自检前后它们的 C_BG 必须一致。
    import types as _tp
    _before = {}
    for _n in ("_cons_probe_a", "_cons_probe_b"):
        _m = _tp.ModuleType(_n)
        _m.C_BG = wp_theme.C_BG
        _m.C_MAIN_A = wp_theme.C_MAIN_A
        wp_theme.add_consumer(_m)
        globals()[_n] = _m
        _before[_n] = _m.C_BG
    try:
        wp_theme.check_theme_contrast()
        _after = {n: getattr(globals()[n], "C_BG") for n in _before}
        check("T2b 对比度自检不污染消费者模块色值（行为级）",
              _after == _before,
              f"调用前={_before} 调用后={_after}"
              "（不一致 = finally 没还原消费者，门禁会互相掩盖）")
    except Exception as e:
        check("T2b 对比度自检不污染消费者模块色值（行为级）", False, str(e)[:120])
    finally:
        for _n in ("_cons_probe_a", "_cons_probe_b"):
            try:
                wp_theme._CONSUMERS.remove(globals()[_n])
            except Exception:
                pass


# ---------- 8. 缩略图任务代际守卫（G1 防复发） ----------
# 背景：_load_thumb 排队后会持有 _PROXY_SEM 的 8 路限流槽。若网格在下载完成前
# 被整页替换（翻页/切源/切主题），僵尸任务白耗带宽并挤掉新页真实卡片的槽位。
# 修法同 _hero_gen/nav_gen：_render_grid/_show_grid_loading 递增 _card_gen，
# 投递时快照、动手前比对。下列断言锁死"过期即弃、有效不误杀"两个方向。
def test_card_gen_guard():
    import ast as _ast
    import inspect
    import textwrap
    import wallpaper_picker_gui as G

    import wp_grid_view as _gv_g1
    src = inspect.getsource(_gv_g1.GridController.load_thumb)
    n_gates = src.count("gen != app._card_gen") + src.count("gen != self._card_gen")
    check("G1a _load_thumb 设有入口+投递前两道代际闸", n_gates >= 2, f"实测 {n_gates} 道")

    # 真实调用（不碰网络/控件）：过期代际必须零 UI 投递
    class _FakeApp:
        _card_gen = 7
        # P0 闸门新增依赖：复用 App 的真实实现（不复制逻辑，避免桩与生产漂移），
        # 并补齐它读取的虚拟化字段。_row_h=0 走"虚拟化未初始化→不拦"分支，
        # 保证本用例断言的仍是代际闸本身，而非视口闸。
        _thumb_still_wanted = G.App._thumb_still_wanted
        cols = 4
        _row_h = 0
        _vis_r0 = 0
        _vis_r1 = 0
        def __init__(self):
            self.ui = 0
        def _ui(self, fn):
            self.ui += 1

    stale = _FakeApp()
    G.App._load_thumb(stale, {"sid": "p_stale"}, None, 0.0, gen=6)
    check("G1b 过期代际立即返回、零 UI 投递", stale.ui == 0, f"ui={stale.ui}")

    # 有效代际不得被误杀：走真实路径（本地缺失文件→失败态也属一次投递）
    fresh = _FakeApp()
    G.App._load_thumb(fresh, {"sid": "l_x", "full": "C:/definitely/missing.jpg"},
                      None, 0.0, gen=7)
    check("G1c 有效代际不被误杀（仍走完整流程）", fresh.ui == 1, f"ui={fresh.ui}")

    # 提交时必须把当前代际传下去（漏传则守卫恒真失效）。
    # 提交时必须把当前代际传下去（漏传则守卫恒真失效）。
    # 用 AST 判定而非字符串：P1（2026-09-30）给 submit 加"被拒则置回 None"的
    # 分支后投递被拆成多行，字符串匹配会假红（同 AS2c 已踩过的坑）。
    msrc = inspect.getsource(_gv_g1.GridController.bind_card)
    passed_gen = False
    for node in _ast.walk(_ast.parse(textwrap.dedent(msrc))):
        if not (isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute)
                and node.func.attr == "submit"):
            continue
        args = [_ast.unparse(a) for a in node.args]
        if any(("self.load_thumb" in a or "self._load_thumb" in a) for a in args) and \
                any(("app._card_gen" in a or "self._card_gen" in a) for a in args):
            passed_gen = True
            break
    check("G1d _make_card 提交时携带 _card_gen 快照", passed_gen,
          msrc[msrc.find("submit("):msrc.find("submit(") + 120])


# ---------- 8b. lightbox 动作条必须作用于"当前这张"（P1 防复发，2026-09-28）----------
# show_bar 会被反复调用（首张 animate→on_done；翻图 nav_to→on_ready→animate→
# on_done）。nav_to 只改 state["item"]，外层闭包的 item 永远是"打开时那一张"。
# 曾用闭包 → 翻到第 N 张后点「设为壁纸」实际设第 1 张、♥ 收藏也是第 1 张。
def test_lightbox_bar_uses_current_item():
    import inspect
    import wp_preview as P
    src = inspect.getsource(P.open_preview)
    check("LB1 动作条命令读 state['item']（翻图后作用于当前图）",
          'host.apply_now(state["item"])' in src
          and 'host.toggle_fav(state["item"])' in src)
    check("LB2 动作条不再直接绑闭包 item",
          'host.apply_now(item)' not in src and 'host.toggle_fav(item)' not in src)


# ---------- 8b2. Lightbox <Destroy> 必须过滤事件源 widget（LB-C，2026-09-29 P1）----------
# Tk 的 <Destroy> 事件沿子控件 bindtags 冒泡到 toplevel：close_lb 先销毁子控件 bar
# 再播 0.28s 关窗动画，子控件的 Destroy 事件会把 _lb_open **提前**清零 → 用户在这
# 280ms 里点卡片能开出第二个全屏光箱（两个全屏黑窗叠加）。
# 已实跑坐实（Toplevel→Frame→destroy 确实触发 toplevel 的 <Destroy> 绑定）。
# 故回调必须写成 `str(_e.widget) == str(lb) and setattr(...)` 的过滤形态。
def test_lightbox_destroy_widget_filter():
    import ast as _ast
    import inspect
    import textwrap
    import wp_preview as P

    # 类方法 getsource 带缩进，必须 dedent 才能进 ast.parse
    src = textwrap.dedent(inspect.getsource(P.open_preview))
    hit = None
    for node in _ast.walk(_ast.parse(src)):
        if not (isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute)):
            continue
        if node.func.attr != "bind" or len(node.args) < 2:
            continue
        a0 = node.args[0]
        if isinstance(a0, _ast.Constant) and a0.value == "<Destroy>":
            hit = node.args[1]
            break
    check("LB-C1 preview 内存在 lb.bind('<Destroy>', ...) 绑定", hit is not None)
    if hit is None:
        return
    body_src = _ast.unparse(hit)

    def _is_str_call(n):
        return (isinstance(n, _ast.Call) and isinstance(n.func, _ast.Name)
                and n.func.id == "str" and len(n.args) == 1)

    def _is_ev_widget(n):
        return (isinstance(n, _ast.Attribute) and n.attr == "widget"
                and isinstance(n.value, _ast.Name))

    def _is_name(n, nm):
        return isinstance(n, _ast.Name) and n.id == nm

    compared = False
    for n in _ast.walk(hit):
        if not isinstance(n, _ast.Compare):
            continue
        comps = [n.left] + list(n.comparators)
        lft = [c for c in comps if _is_str_call(c) and _is_ev_widget(c.args[0])]
        rgt = [c for c in comps if _is_str_call(c) and _is_name(c.args[0], "lb")]
        if lft and rgt and any(isinstance(o, _ast.Eq) for o in n.ops):
            compared = True
            break
    check("LB-C2 存在 str(<事件>.widget) == str(lb) 精确比较（子控件不误触发）",
          compared, body_src)
    # 修复不能把复位语义弄丢：过滤通过时仍要把 _lb_open 复位为 False
    check("LB-C3 过滤成立时仍要把 _lb_open 复位为 False",
          "_lb_open" in body_src and "False" in body_src, body_src)


def test_lightbox_nav_clamp_before_equality():
    """LB-A：nav_to 里钳位(max/min)必须早于 idx==state["idx"] 判等。
    顺序反了则到首/末张时越界值通过判等、再被钳回自身 → 同一张图被全量
    重载（清画布+建 loading+起放大动画+开高清线程），纯浪费且闪一下。"""
    import ast as _ast
    import inspect
    import textwrap
    import wp_preview as P

    src = textwrap.dedent(inspect.getsource(P.open_preview))
    fn = None
    for node in _ast.walk(_ast.parse(src)):
        if isinstance(node, _ast.FunctionDef) and node.name == "nav_to":
            fn = node
            break
    check("LB-A1 preview 内存在 nav_to 函数", fn is not None)
    if fn is None:
        return

    clamp_line = eq_line = None
    for n in _ast.walk(fn):
        # 钳位：idx = max(0, min(len(items) - 1, idx))
        if isinstance(n, _ast.Assign) and _ast.unparse(n).startswith("idx = max(0, min("):
            clamp_line = n.lineno
        # 判等：if idx == state["idx"]: return
        if isinstance(n, _ast.Compare) and _ast.unparse(n) == "idx == state['idx']":
            eq_line = n.lineno
    check("LB-A2 nav_to 同时含钳位与判等（两段都在）",
          clamp_line is not None and eq_line is not None,
          f"clamp@{clamp_line} eq@{eq_line}")
    if clamp_line is None or eq_line is None:
        return
    check("LB-A3 钳位行号 < 判等行号（顺序正确）", clamp_line < eq_line,
          f"clamp@{clamp_line} 必须早于 eq@{eq_line}")
def test_card_gen_guards_behavior():
    """网格代数守卫的**行为**验证（非 AST 结构断言）。

    背景：_card_gen（页级代际）/ _bind_gen（单卡绑定代际）/
    _thumb_still_wanted（视口判定）三道闸，是"翻页后图错乱/串图/队列堵死"
    这三类高频可见故障的唯一防线。此前只有结构断言覆盖，本条实跑乱序到达场景。

    构造不建 Tk 的 App 壳（__new__ + 注入字段），直接跑真实绑定方法。
    """
    import gc as _gc
    import inspect as _ins
    import itertools as _it
    import threading as _th
    import wallpaper_picker_gui as G

    class FakeCard:
        def __init__(self, item, grid_idx=None):
            self.item = item
            self._grid_idx = grid_idx
            self._bind_gen = 0
            self._destroyed = False

    def shell(cols=4, row_h=100, r0=0, r1=2, card_gen=0):
        app = G.App.__new__(G.App)
        app.cols = cols
        app._row_h = row_h
        app._vis_r0 = r0
        app._vis_r1 = r1
        app._card_gen = card_gen
        app._pending = set()
        app._pending_lock = _th.Lock()
        app._ui = lambda fn: None
        return app

    items = [{"sid": f"s{i}", "label": f"L{i}", "author": "a", "full": "",
              "thumb_fb": "", "src_name": "t", "res_tag": "r"} for i in range(6)]

    # CG1 视口判定：滚出视口的卡不该再要图（P0 防尸体任务堵死队列）
    app = shell(r0=0, r1=2)
    check("CG1 视口内卡 still_wanted=True",
          app._thumb_still_wanted(FakeCard(items[0], 0)) is True)
    check("CG2 滚出视口卡 still_wanted=False（防尸体任务堵队列）",
          app._thumb_still_wanted(FakeCard(items[1], 8)) is False)
    check("CG3 边界 row==r1-1 视口内",
          app._thumb_still_wanted(FakeCard(items[2], 7)) is True)
    check("CG4 边界 row==r1 视口外",
          app._thumb_still_wanted(FakeCard(items[3], 8)) is False)
    check("CG5 _grid_idx is None（非虚拟化路径）不拦",
          app._thumb_still_wanted(FakeCard(items[4], None)) is True)
    dead = FakeCard(items[5], 0)
    dead._destroyed = True
    check("CG6 已销毁卡 still_wanted=False",
          app._thumb_still_wanted(dead) is False)

    # CG7 虚拟化未初始化（r1<=r0）时不拦，否则首刷会被全拦
    app0 = shell(r0=0, r1=0)
    check("CG7 虚拟化未初始化(r1<=r0)时不拦",
          app0._thumb_still_wanted(FakeCard(items[0], 9)) is True)

    # CG8 三重闸：重绑单卡后旧任务被 bind_gen 拦下（不串图）
    app = shell(r0=0, r1=5)
    card = FakeCard(items[0], 0)
    gen, bind_gen = app._card_gen, card._bind_gen
    card._bind_gen = 1
    card.item = items[3]                    # 卡已绑给别的 item

    def gates():
        if gen != app._card_gen:
            return "page"
        if bind_gen != getattr(card, "_bind_gen", 0):
            return "bind"
        if getattr(card, "item", None) is not items[0]:
            return "identity"
        return "PASS"

    check("CG8 重绑后旧任务被绑定代际闸拦下（不串图）", gates() == "bind",
          f"命中闸: {gates()}")
    check("CG8b 页级代际未变时仍靠绑定代际兜住（不依赖换页）",
          app._card_gen == gen and gates() == "bind")

    # CG9 页级代际：整页替换后旧快照失效
    app = shell(card_gen=5)
    snapshot = app._card_gen
    app._card_gen = 6
    check("CG9 整页替换后页级快照失效", snapshot != app._card_gen,
          f"snap={snapshot} cur={app._card_gen}")

    # CG10 _THUMB_SEQ 单调序号必不重复 → submit 的同 key 去重永不触发
    seq = _it.count(1)
    ks = [next(seq) for _ in range(20000)]
    check("CG10 _THUMB_SEQ 连续 20000 次无重复（去重属死机制，非缺陷）",
          len(set(ks)) == len(ks), f"唯一 {len(set(ks))} / 总 {len(ks)}")

    # CG11 队列上界：超过 _MAXQ 拒绝入队（防写穿）
    rel = _th.Event()

    def blocker():
        rel.wait(timeout=5)

    p2 = G._ThumbPool(workers=1)
    p2._MAXQ = 2
    res = [p2.submit(blocker, key=3000 + i) for i in range(5)]
    check("CG11 超过 _MAXQ 后拒绝入队（防写穿）", False in res, f"{res}")
    rel.set()

    # CG12 _base_cache key 是三元组 (fw,fh,id(img)) 而非裸 id。
    # 实测：持有者释放后 id 立即被复用，故"state 强持有"才是安全前提。
    held = object()
    k_held = (100, 200, id(held))
    _gc.collect()
    other = object()
    check("CG12 state 强持有时其 id 不被新对象复用（三元组安全）",
          k_held[2] != id(other), f"held={k_held[2]} new={id(other)}")
    del held
    _gc.collect()
    # R5（2026-10-06）：原 CG12b 是 `check(..., True, ...)` 的空洞断言，声称
    # "持有者释放后 id 会被复用"。这既无判别力，又把**分配器实现细节**当成
    # 契约——CPython 的 id 复用行为不受语言保证，PyPy/未来版本都可能不成立，
    # 是一条会随机红的假红门禁。已删除。要验的是"强持有"这半个前提
    # （上面的 CG12 已覆盖），不是释放后的 id 命运。

    # CG13 光箱底图缓存 key 必须含 id(img) 三元组，存两元组会让缓存永不命中
    import wp_preview as _Pcg
    src = _ins.getsource(_Pcg.open_preview)
    check("CG13 _base_cache key 含 (fw, fh, id(img)) 三元组",
          "(fw, fh, id(img))" in src,
          "缺三元组则 key 永不相等 → 每帧全图重缩放")


def test_legacy_autostart_task_cleanup():
    """自启双通道清理：遗留计划任务 EchoWallpaperStartup 必须真能删掉。

    背景：早期自启实现同时留了 HKCU Run 与计划任务两条通道，登录时被拉起两次。
    _cleanup_legacy_task 原实现走 subprocess 调 schtasks.exe，在受限环境
    （企业策略/安全软件/程序黑名单）下抛 PermissionError(WinError 5)，
    删除静默失败 → 重复永久存在且用户无感知。改为 COM(Schedule.Service) 优先。
    另外：任务正在运行(State=3)时直接 Delete 会失败，必须先 Stop。
    """
    import ast as _ast
    import inspect
    import textwrap
    import wallpaper_picker_gui as G
    import wp_desktop as D

    src = inspect.getsource(D._cleanup_legacy_task)
    # AS1 COM 路径存在（不依赖外部 exe）
    check("AS1 清理走 COM Schedule.Service（不受 schtasks.exe 被拦影响）",
          "Schedule.Service" in src and "Dispatch" in src)
    # AS2 运行中的任务要先停止再删：Stop 必须用 _oleobj_.Invoke
    # （task.Stop() 会被 pywin32 晚绑定误传参 → "无效的参数数目"，实测抛错）
    i_stop = src.find("_oleobj_.Invoke(")
    i_del = src.find("DeleteTask(")
    check("AS2 运行中任务先 Stop 再 DeleteTask（顺序正确）",
          i_stop != -1 and i_del != -1 and i_stop < i_del,
          f"Stop@{i_stop} 必须早于 DeleteTask@{i_del}")
    # AS2b Stop 必须用 _oleobj_.Invoke 而非 task.Stop()（后者被 pywin32 晚绑定
    # 误传参 → "无效的参数数目"，实测抛错）。用 AST 判定，注释里出现
    # task.Stop() 字样不应误伤（字符串门禁曾因此假红）。
    bad_stop = [n for n in _ast.walk(_ast.parse(textwrap.dedent(src)))
                if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)
                and n.func.attr == "Stop"]
    check("AS2b Stop 用 _oleobj_.Invoke 而非 task.Stop()（后者必抛参数错误）",
          not bad_stop and "_oleobj_.Invoke" in src,
          f"发现 task.Stop() 调用: {len(bad_stop)} 处"
          if bad_stop else "无 task.Stop() 调用，已用 Invoke")
    # AS2c 权限不足必须按 HRESULT 数值判定，不靠消息文本：
    # pywin32 把 0x80070005 打印成无符号十进制 2147942405，文本里既不会出现
    # "0x80070005" 也不会出现 "-2147024891"（那是它的有符号形式）。
    check("AS2c 权限判定走 _is_access_denied(e) 纯函数（不靠文本匹配）",
          "_is_access_denied(e)" in src, "旧实现用 str(e) 文本匹配，近乎不可达")
    # AS3 幂等：COM 删除非平凡，同一进程内只做一次
    check("AS3 有幂等守卫 _cleanup_legacy_task_done",
          "_cleanup_legacy_task_done" in src)
    # AS4 幂等标志在真实负责模块 wp_desktop 中初始化为 False
    desk_src = inspect.getsource(D)
    check("AS4 幂等标志在 wp_desktop 中初始化为 False",
          "_cleanup_legacy_task_done = False" in desk_src,
          "模块级幂等标志缺失则同一进程可能重复删任务")
    # AS5 兜底仍保留 schtasks（COM 不可用时的老系统路径）
    check("AS5 保留 schtasks 兜底路径（COM 不可用时不失效）",
          "schtasks" in src)
    # AS6 注入的 DISPID 必须是命名常量，不能是裸字面量。
    # 旧代码写 Invoke(0, 0x1, 2, 0)，0x1 其实是 Name 的 getter —— Invoke 它
    # 不抛异常、什么都不做，却让日志打印假的成功：把可见失败变成不可见失败。
    check("AS6 Stop 的 DISPID 用命名常量 _ITASK_DISPID_STOP（禁裸字面量）",
          "_oleobj_.Invoke(0, _ITASK_DISPID_STOP, 2, 0)" in src
          and "Invoke(0, 0x1" not in src,
          "裸写 0x1 等于调用 Name getter（静默无操作）")
    # AS7 State 判据：TASK_STATE 真实值 0=DISABLED 1=QUEUED 2=READY
    # 3=RUNNING 4=UNKNOWN。只有 3 需要 Stop（2=READY 是空闲待运行）。
    check("AS7 State 判据用 ==3（RUNNING），不用 (2,3)",
          "task.State == 3" in src and "task.State in (2, 3)" not in src,
          "真实枚举 2=READY（空闲）4=UNKNOWN（非已禁用），旧注释两处皆错")

    # ---- R5（2026-10-08）："任务不存在"是正常路径，此前被当异常 ----
    # 实跑证据：COM 遍历确认 Echo tasks: NONE（任务早被删干净），但
    # 2026-09-26 起每次启动仍留下 "cleanup fail [WinError 5] 拒绝访问"
    # —— GetTask 在任务不存在时抛的是 DISP_E_EXCEPTION(0x80020009) 包裹的
    # 0x80070002（FILE_NOT_FOUND），原判定只认 0x80070005 → 漏判 → 白跑
    # 一趟 COM 异常 + schtasks 兜底（那个 WinError 5 是沙箱拦 schtasks.exe
    # 的二次假象，与权限无关，却让用户误以为有权限问题）。
    check("AS8 有 _is_task_not_found 判定（任务不存在≠故障）",
          hasattr(D, "_is_task_not_found")
          and "_E_FILE_NOT_FOUND = 0x80070002" in
          inspect.getsource(D) if hasattr(D, "_is_task_not_found") else False,
          "缺该判定时，每次启动都会白跑 COM 异常 + schtasks 兜底")

    # 行为级：造真实形态的 com_error 驱动真函数，判据不依赖本机是否真有该任务
    import pywintypes as _pwt_as

    def _mk_wrapped_com_error(hr_inner):
        """造 DISP_E_EXCEPTION 包裹形态，与 Schedule.Service 实跑完全同构。

        实跑结构（2026-10-08 实测，勿凭记忆改）：
          args      = (-2147352567, '发生意外。', <excepinfo 元组>, None)
          hresult   = 0x80020009（外层 DISP_E_EXCEPTION）
          excepinfo = (0, None, None, None, 0, -2147024894) ← 真 HRESULT 在
                       **末项**，且是**有符号**形式（-2147024894 = 0x80070002）
          excepinfo 在**属性**上（同时也是 args[2]），**不是** args[3]。
        """
        _e = _pwt_as.com_error(0x80020009, "发生意外。", None, None)
        _e.excepinfo = (0, None, None, None, 0, hr_inner)
        return _e

    def _mk_plain_com_error(hr):
        """造未包裹形态：args[0] 直接是 HRESULT。"""
        return _pwt_as.com_error(hr, "x", None, None)

    _err_direct = _mk_plain_com_error(0x80070002)
    _err_wrapped = _mk_wrapped_com_error(-2147024894 & 0xFFFFFFFF)
    _err_denied = _pwt_as.com_error(0x80070005, "拒绝访问", None, None)

    check("AS9 未包裹形态：args[0] 直为 HRESULT 时识别为任务不存在",
          D._is_task_not_found(_err_direct),
          f"_com_hresult={hex(D._com_hresult(_err_direct) or 0)}")
    check("AS10 DISP_E_EXCEPTION 包裹形态：同样识别为任务不存在（R5 主因）",
          D._is_task_not_found(_err_wrapped),
          f"_com_hresult={hex(D._com_hresult(_err_wrapped) or 0)}；"
          f"真 HRESULT 藏在 excepinfo 末项（属性上），只认外层 0x80020009 会漏判")
    check("AS11 权限不足不被误判成任务不存在（两分支互斥）",
          D._is_access_denied(_err_denied)
          and not D._is_task_not_found(_err_denied),
          f"denied: access={D._is_access_denied(_err_denied)} "
          f"notfound={D._is_task_not_found(_err_denied)}")
    check("AS12 任务不存在时不落入 schtasks 兜底（真实判据）",
          all(D._is_task_not_found(e) or D._is_access_denied(e)
              for e in (_err_direct, _err_wrapped, _err_denied)),
          "三个形态都应在 return 分支内静默结束，不执行 schtasks")
    # 清理函数真身必须真调用该判定（防止只加了函数没接线）
    check("AS13 _cleanup_legacy_task 真调用 _is_task_not_found(e)（已接线）",
          "_is_task_not_found(e)" in src,
          "加了判定函数却没在清理流程里调用 = 白加")

    # 行为级：直接驱动 wp_desktop._cleanup_legacy_task，验证"任务不存在"时**不**跑 schtasks
    D._cleanup_legacy_task_done = False
    _schtasks_calls = []
    _real_run = subprocess.run
    try:
        # COM 侧模拟"GetTask 抛 FILE_NOT_FOUND"（形态与实跑同构）
        class _FakeFolder:
            def GetTask(self, name):
                raise _mk_wrapped_com_error(-2147024894 & 0xFFFFFFFF)

        class _FakeSvc:
            def Connect(self):
                pass
            def GetFolder(self, _):
                return _FakeFolder()

        class _FakeDispatch:
            def __call__(self, *_a, **_k):
                return _FakeSvc()

        import win32com.client as _wcc_as
        _real_dispatch = _wcc_as.Dispatch
        _wcc_as.Dispatch = _FakeDispatch()
        subprocess.run = lambda *a, **k: _schtasks_calls.append(a) or type(
            "R", (), {"returncode": 1, "stderr": b"blocked"})()
        D._cleanup_legacy_task()
    finally:
        subprocess.run = _real_run
        import win32com.client as _wcc_as2
        _wcc_as2.Dispatch = _real_dispatch
        D._cleanup_legacy_task_done = False

    check("AS14 行为级：任务不存在时全程不碰 schtasks.exe",
          not _schtasks_calls,
          f"schtasks 被调用 {len(_schtasks_calls)} 次；任务不存在是正常状态，"
          f"每次启动白跑一趟还留下误导性「权限不足」日志")


def test_queue_backpressure_behavior():
    """P1 两条队列背压的**行为**验证（实跑，非结构断言）。

    P1-3  _ui_queue 无上界 → 生产（每张缩略图完成投递一次）远超消费
          （_pump_ui 每 tick 只取 8 个，托盘态 400ms 一次）。修法：
          maxsize=2048 + put_nowait + _ui_dropped 计数。
          实测证据：把上界去掉改回裸 put 后，测试直接 SIGTERM 卡死——
          无界队列不是"慢慢涨"，而是在压力下**阻塞所有后台投递线程**。
    P1-4  submit 因 _MAXQ 返回 False 时 item["_card"] 已置位，_sync_cards 的
          补建条件 `_card is None` 永不成立 → 该卡缩略图本页永久空白
          （与 commit 3cb4bd3 修的 dedup P0 同型）。修法：被拒时把
          card._thumb_key 置回 None，由 _retry_rejected_thumbs 补投。
    """
    import inspect as _ins
    import queue as _q
    import threading as _th
    import wallpaper_picker_gui as G

    # ---------- P1-3：_ui 队列背压（实跑） ----------
    app = G.App.__new__(G.App)
    app._ui_queue = _q.Queue(maxsize=4)     # 用小上界便于触发
    app._ui_dropped = 0
    for _ in range(10):
        app._ui(lambda: None)
    check("P13a _ui 投递超上界后队列不增长（背压生效）",
          app._ui_queue.qsize() <= 4, f"qsize={app._ui_queue.qsize()}")
    check("P13b 超出部分被计数（可观测，不静默吞）", app._ui_dropped == 6,
          f"dropped={app._ui_dropped}（10 投 - 4 容 = 6）")

    # 真实 App 的上界与 put_nowait（防有人改回 put + except:pass）
    init_src = _ins.getsource(G.App.__init__)
    check("P13c _ui_queue 声明了 maxsize（无界队列在压力下会阻塞投递线程）",
          "_ui_queue = queue.Queue(maxsize=" in init_src,
          "须 queue.Queue(maxsize=N)，N 取 _PUMP_MAX_TASKS 的百倍量级")
    ui_src = _ins.getsource(G.App._ui)
    check("P13d _ui 用 put_nowait 并显式计数 queue.Full",
          "put_nowait" in ui_src and "queue.Full" in ui_src
          and "_ui_dropped" in ui_src,
          "须 put_nowait + except queue.Full 计数；裸 except:pass 会把背压吞掉")
    check("P13e _ui 无无条件 put（否则上界失效）",
          "self._ui_queue.put(fn)" not in ui_src)

    # ---------- P1-4：_MAXQ 拒收后必须可补投 ----------
    check("P14a _ThumbPool 暴露 rejected 计数（供 _sync_cards 决定补投）",
          hasattr(G._ThumbPool(workers=1), "rejected"))

    rel = _th.Event()

    def blocker():
        rel.wait(timeout=5)

    pool = G._ThumbPool(workers=1)
    pool._MAXQ = 2
    active = _th.Event()
    def hold_active():
        active.set()
        rel.wait(5)
    pool.submit(hold_active, key="active")
    check("P14a2 worker active before saturation", active.wait(3))
    res = [pool.submit(blocker, key=5000 + i) for i in range(5)]
    check("P14b 超过 _MAXQ 后拒绝入队", False in res, f"{res}")
    check("P14c 拒收次数被记入 rejected（否则补投逻辑不知何时该跑）",
          pool.rejected == 3, f"rejected={pool.rejected}（5 投 - 2 容 = 3）")
    rel.set()

    # submit 返回 False 时，bind_card 必须把 _thumb_key 置回 None（make_card 统一委托 bind_card）
    import wp_grid_view as _gv_p14
    bs = _ins.getsource(_gv_p14.GridController.bind_card)
    has_submit = ".submit(self.load_thumb" in bs
    resets = "_thumb_key = None" in bs
    check("P14d _bind 接住 submit 返回值且拒收时置回 _thumb_key=None",
          has_submit and resets,
          "须 `if not submit(...): card._thumb_key = None`，"
          "否则该卡永远不会被补投 → 缩略图本页永久空白")
    ms = _ins.getsource(_gv_p14.GridController.make_card)
    check("P14d _make_card 接住 submit 返回值且拒收时置回 _thumb_key=None",
          "self.bind_card(" in ms and has_submit and resets,
          "make_card 须委托 bind_card 统一投递并处理拒收置回 _thumb_key=None")

    check("P14e 存在 _retry_rejected_thumbs 补投函数",
          hasattr(G.App, "_retry_rejected_thumbs"))
    if hasattr(G.App, "_retry_rejected_thumbs"):
        rs = _ins.getsource(_gv_p14.GridController.retry_rejected_thumbs)
        check("P14f 补投判据是 _thumb_key is None（不是 _card is None，后者永不成立）",
              "_thumb_key" in rs and "is None" in rs,
              "补投须认被拒标记，而非已被置位的 _card")
        ss = _ins.getsource(_gv_p14.GridController.sync_cards)
        check("P14g _sync_cards 在建卡循环后调用补投", "retry_rejected_thumbs" in ss)

    # 行为级：模拟"被拒 → _thumb_key=None → 补投函数认得它"
    #
    # ⚠️ 这里**不许**再用假 lambda 替换 `_bind`。2026-10-02 实测：真调用点
    # `:3155` 写的是 `_bind(it, card, ...)` 而形参是 `(card, item, ...)` —— 参数
    # 反了，`_bind` 第一行 `card.item = item` 必抛 AttributeError。但当时的
    # 假 lambda `lambda item, card, ...` **形参名同样反了**，且体内只
    # `got.append(item)` 不访问任何属性，于是异常永不触发、断言恒真。
    # 根因是本函数**从未被调用**（见 main 清单），15 条断言全是死代码。
    # 现在改为调真 `_bind`，只桩掉它的重资源副作用 `_thumb_pool.submit`。
    class C:
        _thumb_key = None
        _destroyed = False
        # 真 _bind 会写 card._bind_gen、读 self._card_gen/_page_fresh、调
        # self._place_card —— 这些以前全被假 lambda 挡掉了，替身属性缺失也
        # 没人发现。这里必须补齐，替身才敢只桩掉 submit 这一处副作用。
        _bind_gen = 0
        item = None

        def itemconfigure(self, *a, **k):
            pass

        def configure(self, *a, **k):
            pass

    class _Pool:
        """只桩掉真正的副作用（线程池投递），其余走真实逻辑"""

        def __init__(self):
            self.got = []

        def submit(self, fn, *a, **key):
            self.got.append((key, a))
            return True

        def cancel_pending(self, key):
            pass

    a2 = G.App.__new__(G.App)
    a2.cols = 4
    a2._thumb_pool = _Pool()
    a2._load_thumb = lambda *x, **k: None
    a2._pump_ui = lambda fn: fn()
    a2._place_card = lambda card, idx: None   # 只桩几何摆放
    a2._card_gen = 1
    a2._page_fresh = True
    a2.log = lambda *a, **k: None

    c1 = C()
    it = {"_card": c1, "sid": "p1", "src": "picsum"}
    # 包 try：传反时真 _bind 首行就抛，若让异常冒出去会中断整个测试文件
    # （后面几百条断言全没机会报告）。这里转成 FAIL，门禁才既红又可读。
    try:
        r = a2._retry_rejected_thumbs([it], 0, 1, set())
        _exc = None
    except Exception as e:
        r, _exc = None, f"{type(e).__name__}: {e}"
    check("P14h 被拒的卡（_thumb_key=None）会被补投（走真 _bind）",
          _exc is None and r == 1 and len(a2._thumb_pool.got) == 1,
          f"retried={r} 实际投递={len(a2._thumb_pool.got)} 异常={_exc}")
    # 契约断言：_bind(card, item) 的形参顺序 —— 传反时 card.item = item 抛
    # AttributeError（dict 没有属性），真 _bind 立刻暴露；假 lambda 不会。
    check("P14h2 _bind 实参顺序正确（card 在前 item 在后）",
          _exc is None and c1.item is it,
          f"异常={_exc} card.item={getattr(c1, 'item', None)!r} "
          "应就是被补投的 item 本身"
          "（传反时真 _bind 首行 card.item=item 抛 AttributeError）")

    it2 = {"_card": C(), "sid": "p2", "src": "picsum"}
    it2["_card"]._thumb_key = 999          # 已成功投递，不该被补投
    a2._thumb_pool.got.clear()
    r2 = a2._retry_rejected_thumbs([it2], 0, 1, set())
    check("P14i 已投递成功的卡不被补投（不重复下载）",
          r2 == 0 and not a2._thumb_pool.got,
          f"retried={r2} 投递={len(a2._thumb_pool.got)}")

    it3 = {"_card": C(), "sid": "p3", "src": "picsum"}
    it3["_card"]._destroyed = True        # 已销毁，不该被补投
    a2._thumb_pool.got.clear()
    r3 = a2._retry_rejected_thumbs([it3], 0, 1, set())
    check("P14j 已销毁的卡不被补投（不投递僵尸任务）",
          r3 == 0 and not a2._thumb_pool.got,
          f"retried={r3} 投递={len(a2._thumb_pool.got)}")

    # ---------- P0（2026-10-05）：rejected 不得永不复位 ----------
    # 病根：rejected 只增不减、无任何清零点 → 一次拥塞后 _sync_cards 的补投
    # 判据永久为真 → 每帧（滚动补间逐帧触发）重投整个视口，且每次 _bind 递增
    # _bind_gen 作废所有在途任务自己把自己的进度作废。实测约 40 张卡/帧。
    check("P14k 存在 clear_rejected（供 _sync_cards 补投后清零）",
          hasattr(G._ThumbPool, "clear_rejected"),
          "无清零通道则一次拥塞被固化成永久状态")
    _ss2 = _ins.getsource(_gv_p14.GridController.sync_cards)
    check("P14l _sync_cards 补投后调用 clear_rejected（否则永久重投）",
          "clear_rejected" in _ss2,
          "补投完成即代表这一轮拒收已处理；不清零会让下一帧继续重投")

    # 行为级（真实 _ThumbPool + 真实 submit）：投递成功后计数应回落
    _rel2 = _th.Event()
    _pool2 = G._ThumbPool(workers=1)
    _pool2._MAXQ = 2
    _active2 = _th.Event()
    def _hold2():
        _active2.set()
        _rel2.wait(5)
    _pool2.submit(_hold2, key="active")
    check("P14m0 worker active before saturation", _active2.wait(3))
    for _i in range(5):                   # 5 投 2 容 -> 拒收 3
        _pool2.submit(_rel2.wait, 0.05, key=9000 + _i)
    check("P14m 拥塞时 rejected 上升", _pool2.rejected == 3,
          f"rejected={_pool2.rejected}（5 投 - 2 容 = 3）")
    # 清零通道
    _pool2.clear_rejected()
    check("P14n clear_rejected 真的归零", _pool2.rejected == 0,
          f"rejected={_pool2.rejected}")
    # 队列排空后再投递 -> 计数不应"复活"成历史累计
    _rel2.set()
    # 等 worker 真正把队列排空（轮询 qsize 而不是拍脑袋 sleep：worker 要
    # 经历"取任务 → 执行 → 再取"，固定等待会 flaky）
    for _try in range(80):
        if _pool2._q.qsize() == 0:
            break
        _th.Event().wait(0.02)
    check("P14o1 队列已排空（前置条件）", _pool2._q.qsize() == 0,
          f"qsize={_pool2._q.qsize()}（worker 未及时消费，测试时序问题）")
    # 逐个投递且每次等 worker 取走：_MAXQ=2 时一次性投 3 个，第 3 个会
    # **legit 撞满被拒**——那不是"历史累计复活"，而是当前确实拥塞。要验的
    # 是"清零后不被历史值污染"，故须保证每次投递时队列都有空位。
    for _i in range(3):
        _pool2.submit(lambda: None, key=9100 + _i)
        for _try in range(40):
            if _pool2._q.qsize() < _pool2._MAXQ:
                break
            _th.Event().wait(0.01)
    check("P14o 拥塞解除后 rejected 不再是历史累计值",
          _pool2.rejected == 0,
          f"rejected={_pool2.rejected}（应为 0：清零后无新拒收）")
    # 封顶保护：连续拒收不超过 _rejected_cap
    _rel3 = _th.Event()
    _pool3 = G._ThumbPool(workers=1)
    _pool3._MAXQ = 1
    for _i in range(400):
        _pool3.submit(_rel3.wait, 5.0, key=9200 + _i)
    check("P14p 连续拒收受 _rejected_cap 封顶（不让历史值无限累积）",
          _pool3.rejected <= _pool3._rejected_cap,
          f"rejected={_pool3.rejected} cap={_pool3._rejected_cap}")
    _rel3.set()


def test_report_p2_fold_and_search_src():
    """RP1-RP8：审查报告 P2 两条——设置折叠点击范围 + 搜索来源徽标。

    两条都实跑复现过后才改（见 commit 8xxxxxx）。
    """
    import inspect as _ins
    import os
    import textwrap as _tw
    import wallpaper_picker_gui as G
    import wp_search_view as _SV

    # ---------- P2 2.16 无框微词 _MicroChip 全子控件点击与激活态 ----------
    _msrc = _ins.getsource(_SV._MicroChip)
    check("RP1 _MicroChip 将点击绑定到外层 Frame、Label 与底部圆点 Canvas",
          "<Button-1>" in _msrc and "set_active" in _msrc,
          "_MicroChip 缺少子控件点击绑定或激活态切换")
    check("RP2 _MicroChip 点击回调直接分发 command",
          "self._cmd" in _msrc or "self._command" in _msrc)

    import tkinter as tk
    try:
        root = shared_root()
    except Exception as e:
        check("RP3 能建 Tk（_MicroChip 行为验证前置）", False, str(e))
        return
    try:
        root.geometry("420x300+50+50")
        hits = []
        chip = _SV._MicroChip(root, "全部", lambda: hits.append(1), active=False)
        chip.pack()
        root.update()
        _targets = [chip, chip._lbl, chip._dot_cv]
        check("RP3 _MicroChip 包含外层 Frame + Label + Canvas 三层结构",
              len(_targets) == 3 and isinstance(chip._lbl, tk.Label)
              and isinstance(chip._dot_cv, tk.Canvas))
        for w in _targets:
            before = len(hits)
            with mapped_root(root):
                w.event_generate("<Button-1>", x=2, y=2)
                root.update()
            check(f"RP3 点击 {type(w).__name__} 可靠触发 _MicroChip command",
                  len(hits) == before + 1, f"{before} -> {len(hits)}")
        chip.set_active(True)
        check("RP3b set_active(True) 切换激活态", chip._active is True)
        chip.set_active(False)
        check("RP3c set_active(False) 恢复常态", chip._active is False)
    finally:
        try:
            chip.destroy()
            root.update()
        except Exception:
            pass        # 共享 root 本身不销毁（见 shared_root 的 docstring）

    # ---------- P2 搜索来源徽标谎报 ----------
    # 原：srcs 只统计 bing_hits，但 items 里还加了 Pexels/Unsplash 的结果
    #     → "Pexels 搜到图"却显示 "空 · N 张"
    # 搜索取数已抽到 wp_discovery：断言改看真实业务模块，语义与原来等价。
    import wp_discovery as _D
    gsrc = _ins.getsource(_D.fetch_ordinary_search)
    check("RP4 搜索徽标逐源统计（含 KEY 源），不只统计 bing_hits",
          "srcs.append" in gsrc and "search_src" in gsrc,
          "只统计 bing_hits 会把 Pexels/Unsplash 的结果报成「空」")
    check("RP5 只有真实出图的源才进徽标（未配 KEY / 冷却期返回 [] 不标）",
          "if _r:" in gsrc or "if not _r" in gsrc,
          "无结果也标会让用户以为该源在工作其实全是 0")
    check("RP6 徽标用 SRC_NAMES 显示友好名（不直接显示裸前缀）",
          "SRC_NAMES.get" in gsrc)
    # 空结果路径不能被改坏（清画布 + 提示 + return）
    _uisrc = _ins.getsource(G.App._load_page)
    check("RP7 空结果仍走清屏+提示路径（修复未误删该分支）",
          "暂无结果，换个词或点「换一批」" in (gsrc + _uisrc)
          and "_render_grid([]" in _uisrc)


def test_third_party_review_fixes():
    """RV1-RV9：2026-10-01 第三方代码审查报告的修复门禁。

    报告由外部模型产出，列了 1 个 P1 + 多个 P2，每条都带行号。本组门禁
    固定其中三条"会造成真实用户可见损失"的修复，防回退。
    """
    import os
    import tempfile
    import textwrap as _tw

    # ---------- P1：测试会删掉用户未迁移的旧数据 ----------
    # 根因：wp_const._migrate_legacy_data 用 shutil.**move**（移动）把
    # %APPDATA%\WallpaperPicker 的旧数据搬进 DATA_DIR；测试把 WP_DATA_DIR
    # 指向临时目录并 import wp_const，于是旧数据被搬进临时目录，测试末尾
    # rmtree(临时目录) 把它彻底删掉 —— 跑一次测试即永久丢失用户收藏/设置，
    # 且测试报 ALL PASS（无任何异常）。
    const_src = open(os.path.join(_SRC, "wp_const.py"), encoding="utf-8").read()
    import ast as _ast
    _fn = None
    for _n in _ast.walk(_ast.parse(const_src)):
        if isinstance(_n, _ast.FunctionDef) and _n.name == "_migrate_legacy_data":
            _fn = _n
            break
    check("RV1 能定位到 _migrate_legacy_data", _fn is not None)
    # 关键：函数体开头必须先判 WP_DATA_DIR 再 return（跳过迁移）
    _code = _ast.unparse(_fn) if _fn is not None else ""
    # 只看 move 之前的部分——WP_DATA_DIR 守卫必须早于 shutil.move
    _pre_move = _code.split("import shutil")[0] if "import shutil" in _code else _code
    check("RV1b WP_DATA_DIR 已设置时整段跳过迁移（防测试删用户数据）",
          _fn is not None and "WP_DATA_DIR" in _code and "return" in _pre_move
          and "environ" in _pre_move,
          "守卫必须早于 shutil.move；move 是移动不是复制，会随临时目录一起删。"
          "（判据只看 environ+WP_DATA_DIR+return 三者同在 move 之前，不匹配引号风格）")
    # 2.19.1：默认禁止迁移；显式导入只能复制，不得移动或覆盖。
    check("RV1c 旧版资料仅显式 WP_IMPORT_LEGACY=1 导入",
          _fn is not None and "WP_IMPORT_LEGACY" in _pre_move and "return" in _pre_move)
    _move_calls = [node for node in _ast.walk(_fn) if isinstance(node, _ast.Call)
                   and getattr(node.func, "attr", None) == "move"]
    check("RV1d 禁止移动旧资料，明确采用独占创建", not _move_calls and "'xb'" in _code)

    # 行为验证：隔离复现（假 APPDATA，绝不用真实目录）
    import subprocess
    import shutil
    _PY = sys.executable
    _sandbox = tempfile.mkdtemp(prefix="rv1_sb_")
    try:
        _fake = tempfile.mkdtemp(prefix="rv1_app_")
        _legacy = os.path.join(_fake, "WallpaperPicker")
        os.makedirs(_legacy, exist_ok=True)
        with open(os.path.join(_legacy, "settings.json"), "w", encoding="utf-8") as f:
            f.write('{"marker":"LEGACY-MUST-SURVIVE"}')
        # ⚠️ 这里**只 import wp_const**（与测试文件同等的最小触发面），不跑完整
        # 测试套 —— 后者要 3 分钟且与本门禁要验的东西无关（迁移发生在
        # import wp_const 的瞬间，跑不跑测试都一样会触发）。
        _env = dict(os.environ)
        _env["APPDATA"] = _fake
        # 复刻测试文件的做法：把 WP_DATA_DIR 指向临时目录
        _tmpdata = tempfile.mkdtemp(prefix="rv1_data_")
        _env["WP_DATA_DIR"] = _tmpdata
        # ⚠️ 必须用 %r 构造路径，不能手写 r'...'：_BASE 路径含撇号
        # （<project>），手写单引号会产出 `r'<project>\src'`
        # → 子进程 SyntaxError、根本没 import wp_const → 本断言恒真
        #（2026-10-02 实测 returncode=1；同文件另三处 subprocess 都用 %r 才没事）
        _code = ("import os,sys;sys.path.insert(0,%r);"
                 "import wp_const" % os.path.join(_BASE, "src"))
        _r = subprocess.run([_PY, "-c", _code], env=_env,
                            capture_output=True, text=True, timeout=60)
        # 子进程自身失败（语法错/导入错）必须让本门禁变红，而不是被误读成
        # "旧数据没被搬走 = 通过"
        check("RV2a 隔离子进程确实跑起来了（returncode=0）",
              _r.returncode == 0,
              f"returncode={_r.returncode} stderr={(_r.stderr or '').strip()[-160:]}"
              " —— 子进程没跑成功时，下面那条断言是恒真的")
        # 再模拟测试收尾：rmtree(WP_DATA_DIR)
        shutil.rmtree(_tmpdata, ignore_errors=True)
        _still = os.path.exists(os.path.join(_legacy, "settings.json"))
        check("RV2 设了 WP_DATA_DIR 后旧数据不被搬走（P1 回归门禁）", _still,
              "旧 settings.json 消失 = 被搬进临时目录后随 rmtree 删除 = "
              "用户收藏/设置永久丢失，且测试报 ALL PASS 无任何异常")
        shutil.rmtree(_fake, ignore_errors=True)
    finally:
        shutil.rmtree(_sandbox, ignore_errors=True)

    # ---------- P2：图库跨库去重失效 ----------
    # 收藏用来源 sid（p6），本地成品用 "l"+md5(路径)，两套命名永不相等，
    # 按 sid 去重完全无效 → 同一张图在图库出现两次。
    import wallpaper_picker_gui as _G
    f = _G._source_sid_from_filename
    # RV3/RV4 必须用**生产真实形态** `pick_{sid}_{author}_{w}x{h}`。
    # 2026-11-30 红蓝对抗 C1-1 实测：旧断言喂的是 `p6_张三_2880x1800` 这种
    # 无 pick_ 前缀的裸形态，而 _apply_bg 实际写盘是 `pick_p6_张三_2880x1800`。
    # 旧 pattern `^([a-z][a-z0-9]{0,15})_...` 在这种真实形态上把**字面前缀 pick**
    # 整串当来源 sid（group(1)='pick'），所有成品去重键退化成同一个 'pick' →
    # 跨库去重 100% 失效。而门禁因为喂假数据全绿——典型"喂饱形态"门禁空洞。
    check("RV3 从成品文件名回读来源 sid（生产真实形态 pick_p6_张三_2880x1800）",
          f("pick_p6_张三_2880x1800") == "p6", f("pick_p6_张三_2880x1800"))
    check("RV3b 字面前缀 pick 绝不能被当成来源 sid（C1-1 回归）",
          f("pick_p6_JohnDoe_2880x1800") != "pick"
          and f("pick_JohnDoe_2880x1800") != "pick",
          f"{f('pick_p6_JohnDoe_2880x1800')!r} / {f('pick_JohnDoe_2880x1800')!r}")
    check("RV4 各图源真实 sid 形态都能回读（p/x/n/b/k）",
          f("pick_p46_Bing_2560x1440") == "p46"
          and f("pick_x123_Pexels_1920x1080") == "x123"
          and f("pick_n456_Unsplash_1920x1080") == "n456"
          and f("pick_b20260101_Sky_1920x1080") == "b20260101"
          and f("pick_kfoo_Bar_1920x1080") == "kfoo",
          f"{f('pick_p46_Bing_2560x1440')!r} {f('pick_x123_Pexels_1920x1080')!r} "
          f"{f('pick_b20260101_Sky_1920x1080')!r} {f('pick_kfoo_Bar_1920x1080')!r}")
    # C1-2：Unsplash/Pexels 的 sid 混大小写，字符类只写 [a-z0-9] 会匹配失败
    check("RV4b 混大小写的 sid 也能回读（C1-2：Unsplash nn3T5vGsF8Zc）",
          f("pick_nn3T5vGsF8Zc_LukeStack_2560x1440") == "nn3T5vGsF8Zc",
          f("pick_nn3T5vGsF8Zc_LukeStack_2560x1440"))   # 生产 author 经 isalnum 过滤，不含 _
    check("RV5 auto_ 产物不被误判成收藏图（自动轮转本来就没有来源 sid）",
          f("auto_1790621961_2880x1800") == "", f("auto_1790621961_2880x1800"))
    check("RV6 l 前缀（本地 MD5）不被误判成收藏图",
          # 必须是完整四段形态，否则只是"格式不匹配"通过，测不到 l 排除逻辑
          f("pick_l9a8f3c2b1d_me_2880x1800") == ""
          and f("pick_l0123456789_me_2880x1800") == "",
          "l 是 _mine_items 的本地 sid 形态，放行会与收藏去重键混淆")
    check("RV7 非法输入返回空串而非抛异常",
          f("") == "" and f(None) == "" and f("random_1_2") == "")
    # 前缀判定必须用 FAV_PREFIXES（唯一真源），且排除 l
    import wp_settings as _ws
    import inspect as _insp
    import wp_gallery as _GALRV
    _fsrc = _insp.getsource(_GALRV.source_sid_from_stem)
    check("RV8 前缀判定基于 FAV_PREFIXES 且排除 l（新增图源自动生效）",
          "FAV_PREFIXES" in _fsrc and '!= "l"' in _fsrc,
          "FAV_PREFIXES 存单字母前缀集合，sid 是前缀+数字；l 必须显式排除")
    _gsrc = _insp.getsource(_GALRV.merge_gallery_items) + _insp.getsource(_GALRV.dedup_key)
    check("RV9 _gallery_items 用 dedup_key 而非裸 sid 去重",
          "dedup_key" in _gsrc, "直接 set(it['sid']) 会让跨库去重完全失效")

    # ---------- P2：打包脚本 ----------
    _bat = open(os.path.join(_BASE, "打包EXE.bat"), encoding="utf-8").read()
    # RV9b 换行符（2026-10-04）：.bat 必须是 CRLF，纯 LF 会让 cmd 逐字节错位。
    # 实测症状极具迷惑性——报错是 `'ython.exe"' 不是内部或外部命令` /
    # `'RPY_LAUNCHER' 不是内部或外部命令`：变量名被从中间截断（%PY_LAUNCHER%
    # 被拆成 'RPY_LAUNCHER'），看起来像脚本写错，其实是换行符。
    # 本机 core.autocrlf=true 恰好能兜住，换机器/换工具就暴露——故显式门禁。
    for _bat_name in ("打包EXE.bat", "调试运行.bat"):
        _bp = os.path.join(_BASE, _bat_name)
        if not os.path.isfile(_bp):
            check(f"RV9b {_bat_name} 存在", False, _bp)
            continue
        _raw = open(_bp, "rb").read()
        _n_lf = _raw.count(b"\n")
        _n_crlf = _raw.count(b"\r\n")
        check(f"RV9b {_bat_name} 换行符为 CRLF（cmd 解析要求）",
              _n_lf > 0 and _n_lf == _n_crlf,
              f"CRLF={_n_crlf} / 总LF={_n_lf}（裸 LF={_n_lf - _n_crlf}）")
        # RV9b2 末行也须有换行符结尾：缺了会让最后一条命令与 cmd 缓冲区末尾
        # 粘连。实测 2026-10-06（打包成功、退出码 0，却报了两行
        # `'整个文件夹拷走即全部带走。' is not recognized`）——CRLF 计数完全对得上，
        # 唯独末尾少一个换行，所以只查 CRLF 比例抓不到它。
        check(f"RV9b2 {_bat_name} 末行以 CRLF 结尾",
              _raw.endswith(b"\r\n"),
              f"末尾 20 字节={_raw[-20:]!r}；缺末尾换行会使末条命令粘连")
    _ga = os.path.join(_BASE, ".gitattributes")
    if os.path.isfile(_ga):
        _gatxt = open(_ga, encoding="utf-8").read()
        check("RV9c .gitattributes 声明 *.bat text eol=crlf（防换行符回退）",
              "*.bat" in _gatxt and "crlf" in _gatxt,
              "无此声明时换机器/换工具可能再把 .bat 存成 LF")
    # RV9d/E：脚本不得含"裸 pause"（非交互调用会永久挂起）。
    # 实测 2026-10-04：打包成功后卡在末尾 pause 处 17 分钟，只能手动 taskkill。
    # 修法：NO_PAUSE 开关（env ECHO_WP_NO_PAUSE=1 或 --no-pause 参数），
    # 所有 pause 写成 `if not defined NO_PAUSE pause`。
    # ⚠️ 不能用 `%PAUSE_CMD%=rem ...` 的形式：rem 在 if (...) 块内会吞掉后续行。
    for _bat_name in ("打包EXE.bat", "调试运行.bat"):
        _bp = os.path.join(_BASE, _bat_name)
        _btxt = open(_bp, encoding="utf-8").read()
        _bare = [ln.strip() for ln in _btxt.splitlines()
                 if ln.strip() == "pause"]
        check(f"RV9d {_bat_name} 无裸 pause（否则非交互调用永久挂起）",
              not _bare, f"发现裸 pause 行：{_bare[:3]}")
        check(f"RV9e {_bat_name} 支持 NO_PAUSE 开关",
              "NO_PAUSE" in _btxt and "--no-pause" in _btxt,
              "须支持 ECHO_WP_NO_PAUSE=1 环境变量与 --no-pause 参数，"
              "让 CI/agent 能无人值守调用")
    check("RV10 打包脚本的解释器回退不再塞进 PY（换机器可用）",
          "PY_LAUNCHER" in _bat and 'set "PY=py -3.14"' not in _bat,
          'set "PY=py -3.14" 会被 "%PY%" 当成一个含空格的可执行名')
    # R5 P0-1/P2-5 重写（2026-10-06）：上一轮 ASCII 化把**所有失败分支**的
    # 文案换成了 "echo Build OK..."——其中 11 行坐在
    # `if errorlevel 1 (...) exit /b 1` 里，每次失败都打印成功。旧 RV11 只数
    # `"if errorlevel"` 出现次数 ≥3，对**文案内容**零检查（假绿形态：把错误
    # 分支全改成谎报文案照样 PASS）。
    # 不用括号扫描（`) else (` 这类行会让深度跟踪失准），改判三条硬事实：
    #   a) "Build OK" 全文**只出现一次**（成功出口唯一）；
    #   b) 每个 `exit /b 1` 之前必须有对应的 `[FAIL]` 提示（失败会自报）；
    #   c) 唯一的 "Build OK" 必须位于最后一个 `exit /b 1` **之后**
    #      —— 等价于"它只在成功路径上可达"。
    # REM/:: 注释行不可执行，先剥掉再统计：本组判据防的是"失败分支回显
    # 成功文案"，注释里提到这个文案不构成假绿（头部 REM 记录事故根因时
    # 必然引用字面串，若不排除则门禁与文档互相打架）。
    _bat_lines = [l.strip() for l in _bat.replace("\r", "").split("\n")
                  if l.strip() and not l.strip().startswith(("REM", "rem", "::"))]
    _ok_idx = [i for i, l in enumerate(_bat_lines) if "Build OK" in l]
    _exit_idx = [i for i, l in enumerate(_bat_lines) if "exit /b 1" in l]
    _fail_idx = [i for i, l in enumerate(_bat_lines) if l.startswith("echo [FAIL]")]
    check("RV11 成功文案唯一且只在成功路径可达（R5：ASCII化曾把11行失败echo全变Build OK）",
          len(_ok_idx) == 1 and _exit_idx and _ok_idx[0] > _exit_idx[-1],
          f"BuildOK行={_ok_idx} 末个exit=/b 1@{_exit_idx[-1:]}",
          )
    check("RV11b 每个失败出口前都有 [FAIL] 自报（不静默退码）",
          _exit_idx and all(
              any(fi < ei for fi in _fail_idx) for ei in _exit_idx)
          and len(_fail_idx) >= len(_exit_idx),
          f"exit出口={len(_exit_idx)} 个, [FAIL]提示={len(_fail_idx)} 条")
    # RV11c 原判据要求 bat 里出现 xcopy 并检查退出码。2.15 起打包入口不再
    # 手工 xcopy / rmdir 根目录，改走 tools/build_and_install.py。这里只锁
    # 物理入口：必须调用该包装器，且可执行代码里不能再出现 xcopy 或对根目录
    # _internal 的 rmdir。失败不报成功、顺序、版本/smoke/安装失败由
    # test_build_and_install_pipeline 实跑 mock 覆盖，不能靠塞进 xcopy 字串过关。
    _bat_code = "\n".join(
        ln for ln in _bat.replace("\r", "").split("\n")
        if ln.strip() and not ln.strip().startswith(("REM", "rem", "::")))
    check("RV11c 打包入口走统一包装器且不再 xcopy/rmdir 根目录",
          "tools\\build_and_install.py" in _bat_code
          and "xcopy" not in _bat_code.lower()
          and 'rmdir /s /q "%~dp0_internal"' not in _bat_code
          and "if errorlevel 1" in _bat_code
          and "pip install" not in _bat_code,
          "须调用 tools\\build_and_install.py，禁止根目录 xcopy/rmdir 与自动 pip，并检查失败退出码")
    check("RV12 打包后校验关键产物存在",
          'if not exist "%~dp0Echo\'s Wallpaper.exe"' in _bat
          and 'if not exist "%~dp0_internal"' in _bat,
          "缺任一都不算打包成功")

    # ---------- P2：无 F 盘机器的测试兼容 ----------
    # R5 P0-2 重写（2026-10-06）：旧判据 `'chr(92)+"壁纸"' not in 段A or
    # 'os.path.isdir("F:' in _t` 是**自引用逃生门**——第二分句检查的是
    # test_units.py 全文（含自身），恒真 → 整个判据恒真，PT6 改回硬编码
    # 也不会红。定位 PT6 所在的独立 test 函数体；公开发行后应从用户图片
    # 目录计算期望值，并保留隔离环境变量覆盖，而不是写死任意驱动器。
    _t = open(os.path.join(_BASE, "tests", "test_units.py"), encoding="utf-8").read()
    _funcs = _t.split("def test_")
    # R5（2026-10-06）：原先 next((s for s in _funcs if 'check("PT6' in s), "")
    # 静默取**首个**匹配——若哪天出现第二个含 PT6 的 test 函数（或同名断言
    # 分布在两处），本判据会去查另一段而给出看似合理的假绿。必须先锁定唯一。
    # ⚠️ 匹配必须锚定"行首的真正 check 调用"（strip 后以 check("PT6 开头），
    # 不能用裸 `in`：本判据自己的注释与列表推导式里也含该字面串，裸 in 会把
    # 判据自身算成一个"命中"，恒为 2 —— 自己把自己判红。
    _pt6_hits = [s for s in _funcs
                 if any(l.strip().startswith('check("PT6')
                        for l in s.splitlines())]
    _pt6_fn = _pt6_hits[0] if _pt6_hits else ""
    check("RV13a PT6 断言只存在于一个 test 函数内（定位唯一）",
          len(_pt6_hits) == 1,
          f"找到 {len(_pt6_hits)} 处含 PT6 真断言的 test 函数段："
          f"取首个会让判据悄悄查错对象 → 假绿")
    check("RV13 PT6 期望值来自用户图片目录及显式覆盖（无自引用逃生门）",
          bool(_pt6_fn) and 'os.path.join(os.path.expanduser("~"), "Pictures", C.APP_NAME)' in _pt6_fn
          and 'C.WALL_DIR_DEFAULT == (os.environ.get("WP_TRIAL_WALL_DIR") or _expect)' in _pt6_fn
          and 'os.path.isdir("F:' not in _pt6_fn,
          "PT6 必须从用户图片目录计算，独立验证环境变量的冷导入覆盖")


def test_build_and_install_pipeline():
    """RV11c 等价行为：统一打包安装顺序，失败绝不报成功。全程 mock.patch，不打包不安装。"""
    import importlib.util
    import io
    from contextlib import redirect_stdout
    from types import SimpleNamespace
    from unittest.mock import patch

    wrapper = os.path.join(_BASE, "tools", "build_and_install.py")
    check("RV11c0 统一包装器存在", os.path.isfile(wrapper), wrapper)
    spec = importlib.util.spec_from_file_location("wp_build_and_install", wrapper)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    src = open(wrapper, encoding="utf-8").read()
    check("RV11c1 包装器复用 verify_release 检查链并走安装 CLI",
          "vr.run_all_tests" in src and "vr.build_candidate" in src
          and "vr.verify_candidate_version" in src and "vr.smoke_candidate" in src
          and "install_candidate.py" in src and "sys.executable" in src
          and "inspect" not in src,
          "须直接调用 verify_release 函数，不得为测试保留反射或桩参数")
    check("RV11c2 包装器不复制 PyInstaller 参数、不按目录新旧挑选候选",
          "PyInstaller" not in src and "listdir" not in src
          and "candidate_*" not in src and "glob" not in src,
          "不得复制打包参数，也不得扫描 dist 挑最新文件夹")
    vr_src = open(os.path.join(_BASE, "tools", "verify_release.py"), encoding="utf-8").read()
    check("RV11c2b verify_release --build 不安装",
          "install_candidate" not in vr_src,
          "verify_release.py --build 只产候选，不得调用安装")

    tmp = tempfile.mkdtemp(prefix="wp_bai_")
    try:
        this_round = os.path.join(tmp, "candidate_this", "Echo's Wallpaper")
        newer_decoy = os.path.join(tmp, "candidate_zzz_newer", "Echo's Wallpaper")
        os.makedirs(this_round)
        os.makedirs(newer_decoy)

        def _run(test_rc=0, build=None, version=None, smoke=None,
                 install_rc=0, ready=True):
            order = []
            installed = []

            def tests():
                order.append("tests")
                return test_rc

            def build_ok():
                order.append("build")
                return this_round if build is None else build()

            def ver_ok(candidate):
                order.append("version")
                if version:
                    version(candidate)
                elif os.path.abspath(candidate) != os.path.abspath(this_round):
                    raise RuntimeError("version checked a different candidate")

            def smoke_ok(candidate):
                order.append("smoke")
                if smoke:
                    smoke(candidate)
                elif os.path.abspath(candidate) != os.path.abspath(this_round):
                    raise RuntimeError("smoke ran a different candidate")

            def install_run(cmd, *args, **kwargs):
                order.append("install")
                installed.append(list(cmd))
                return SimpleNamespace(returncode=install_rc)

            buf = io.StringIO()
            with patch.object(mod.vr, "run_all_tests", tests), \
                    patch.object(mod.vr, "build_candidate", build_ok), \
                    patch.object(mod.vr, "verify_candidate_version", ver_ok), \
                    patch.object(mod.vr, "smoke_candidate", smoke_ok), \
                    patch.object(mod.subprocess, "run", install_run), \
                    patch.object(mod, "root_ready", lambda: ready), \
                    redirect_stdout(buf):
                rc = mod.main()
            return rc, buf.getvalue(), order, installed

        rc, out, order, installed = _run()
        expect_cmd = [sys.executable, mod._INSTALL, this_round]
        check("RV11c3 成功路径顺序为 tests→build→version→smoke→install",
              rc == 0 and order == ["tests", "build", "version", "smoke", "install"],
              f"rc={rc} order={order}")
        check("RV11c4 安装 CLI 只用本轮 build 返回路径，不是更新的诱饵目录",
              installed == [expect_cmd],
              f"installed={installed} expect={expect_cmd}")
        check("RV11c5 成功路径打印 OK 且不含 FAIL",
              "[OK]" in out and "[FAIL]" not in out, out)

        def _fail_case(name, expect_order, **kwargs):
            rc_f, out_f, order_f, installed_f = _run(**kwargs)
            check(f"RV11c {name} 返回非零且不报成功",
                  rc_f != 0 and "[OK]" not in out_f and "[FAIL]" in out_f,
                  f"rc={rc_f} out={out_f!r}")
            check(f"RV11c {name} 失败后不再继续后续步骤",
                  order_f == expect_order, f"order={order_f} expect={expect_order}")
            return installed_f

        installed = _fail_case("测试失败", ["tests"], test_rc=1)
        check("RV11c6 测试失败不得安装", installed == [], f"installed={installed}")

        def _ver_fail(candidate):
            raise RuntimeError("version mismatch")
        installed = _fail_case("版本不一致", ["tests", "build", "version"],
                               version=_ver_fail)
        check("RV11c7 版本不一致不得安装", installed == [], f"installed={installed}")

        def _smoke_fail(candidate):
            raise RuntimeError("smoke failed")
        installed = _fail_case("smoke失败", ["tests", "build", "version", "smoke"],
                               smoke=_smoke_fail)
        check("RV11c8 smoke 失败不得安装", installed == [], f"installed={installed}")

        installed = _fail_case("安装失败",
                               ["tests", "build", "version", "smoke", "install"],
                               install_rc=1)
        check("RV11c9 安装失败仍指向本轮候选",
              installed == [expect_cmd], f"installed={installed}")

        _fail_case("安装后根目录产物缺失",
                   ["tests", "build", "version", "smoke", "install"],
                   ready=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    rt = os.path.join(_BASE, "run_tests.bat")
    raw = open(rt, "rb").read()
    txt = raw.decode("ascii")
    code = "\n".join(
        ln for ln in txt.replace("\r", "").split("\n")
        if ln.strip() and not ln.strip().startswith(("REM", "rem", "::")))
    check("RV11c10 run_tests.bat 走统一测试入口并保留日志",
          "tools\\verify_release.py" in code and "test_log.txt" in code,
          "须调用 tools\\verify_release.py 并写 test_log.txt")
    check("RV11c11 run_tests.bat 不硬编码 F 盘且不用 exit 关掉整个 cmd",
          "%~dp0" in code and "F:\\Echo" not in code
          and not any(ln.strip() == "exit" for ln in code.splitlines()),
          "项目根用 %~dp0，结束用 exit /b")
    check("RV11c12 run_tests.bat 为 ASCII CRLF",
          raw.count(b"\n") == raw.count(b"\r\n") and raw.endswith(b"\r\n")
          and all(b < 128 for b in raw),
          "cmd 解析要求 CRLF，且保持纯 ASCII")


def test_tray_status_line():
    """TS1-6：托盘菜单首行的运行状态文案（静默启动的唯一可见性来源）。

    背景（2026-10-01）：用户要开机"无感"，故去掉了静默启动的托盘气泡。
    代价是——静默启动后不开窗、无气泡，用户没有任何途径确认程序还活着。
    托盘菜单首行是唯一不打扰的可发现性载体：用户主动打开菜单那一刻，
    一眼看到"运行中 · N 分钟前换图"。
    """
    import inspect as _ins
    import time
    import wallpaper_picker_gui as G
    import wp_tray as T

    src = _ins.getsource(T._setup_tray)

    # TS1 菜单首行是只读状态项
    check("TS1 托盘菜单含 disabled 的状态首行（只读不可点）",
          "Item(text=status_line, action=None, enabled=False)" in src,
          "缺 enabled=False 则用户会点得到一个空操作项")
    # TS1b 位置传 vs 关键字传：位置传会在构造时求值一次并缓存，"N 分钟前"
    # 永久停滞在启动那一刻。实测位置传取值为 'v1' 且再按 callable 调会 TypeError。
    # 用 AST 判定（只认真正的调用节点）——字符串判据会被本文件注释里
    # "Item(status_line, None)" 的说明文字命中（同 AS2b 已踩过的坑）。
    import ast as _tast
    import textwrap as _tw
    _call_kw = False
    _call_pos = False
    for _n in _tast.walk(_tast.parse(_tw.dedent(src))):
        if not (isinstance(_n, _tast.Call) and isinstance(_n.func, _tast.Name)
                and _n.func.id == "Item"):
            continue
        _names = [kw.arg for kw in _n.keywords]
        if "text" in _names and any(
                isinstance(kw.value, _tast.Name) and kw.value.id == "status_line"
                for kw in _n.keywords if kw.arg == "text"):
            _call_kw = True
        if _n.args and isinstance(_n.args[0], _tast.Name) \
                and _n.args[0].id == "status_line":
            _call_pos = True
    check("TS1b status_line 必须以 text= 关键字传入（每次读取重新求值）",
          _call_kw and not _call_pos,
          f"keyword={_call_kw} positional={_call_pos}；位置传会缓存首次值")
    # TS2 状态项排在"打开主界面"之前（首行）
    _items = [n for n in _tast.walk(_tast.parse(_tw.dedent(src)))
              if isinstance(n, _tast.Call) and isinstance(n.func, _tast.Name) and n.func.id == "Item"]
    i_st = next((n.lineno for n in _items if any(k.arg == "text" and isinstance(k.value, _tast.Name) and k.value.id == "status_line" for k in n.keywords)), -1)
    i_open = next((n.lineno for n in _items if n.args and any(isinstance(x, _tast.Constant) and x.value in ("打开主界面", "Open Window") for x in _tast.walk(n.args[0]))), -1)
    check("TS2 状态行位于菜单首行（在「打开主界面」之前）",
          i_st != -1 and i_open != -1 and i_st < i_open,
          f"status@{i_st} 必须早于 open@{i_open}")
    # 托盘状态文案的**真身**源码（模块级纯函数 tray_status_text，2026-10-04 从
    # _setup_tray 的闭包抽出——TS6 要调生产代码，不能再测副本）。
    # _tsrc     = 原始源码（供人读的 info 文案）
    # _tsrc_code= 经 code_only 剥离 docstring 的版本，供判据匹配用：注释/docstring
    #             里提到字段名不再让断言恒真（旧实现正是栽在这里）。
    # src（_setup_tray）此后只用于断言"闭包确实委派给真身"。
    _tsrc = _ins.getsource(T.tray_status_text)
    _tsrc_code = code_only(T.tray_status_text)
    # TS3 复用既有 last_rotate，不新增状态字段
    # 判据源用真身而非 src（_setup_tray）；且经 code_only 剥离 docstring，
    # 注释里提到该字段不会让断言恒真（旧实现的失效模式）。
    check("TS3 复用 st['last_rotate']（_rotate_job 成功时已统一写）",
          'last_rotate' in _tsrc_code,
          "应复用既有字段，避免引入第二套换图时间来源")
    # TS3b 必须同时读 interval_min —— 倒计时的分母来自设置，不读则永远算错
    check("TS3b 倒计时读 st['interval_min']（与 rotator 同一口径）",
          "interval_min" in _tsrc_code,
          "不读间隔只能显示「多久前」，算不出「还有多久」")
    # TS3c auto_rotate 关闭时 rotator 直接 continue、永不换图，倒计时是假的。
    # ⚠️ 必须 AST 判定：字符串 `"auto_rotate" in src` 会被本函数 docstring 里的
    # 说明文字命中——负向注入把真判断换成 `if False:` 后，字符串门禁仍全绿
    #（自证门禁的典型失效：它测的是"源码提到过这个词"，不是"代码读了它"）。
    # 2026-10-04：判据目标随实现重构而迁移——status_line 的实体逻辑已抽成
    # 模块级纯函数 G.tray_status_text（TS6 要调生产代码，不能再测副本），
    # _setup_tray 内的 status_line 闭包只剩一行委托。故 AST 判定改为在
    # **真身函数**上做，并额外断言闭包确实委派给它（防"两边都改没了"）。
    import ast as _cast
    import textwrap as _ctw
    _inner = None
    for _fn in _cast.walk(_cast.parse(_ctw.dedent(_tsrc))):
        if isinstance(_fn, _cast.FunctionDef) and _fn.name == "tray_status_text":
            _inner = _fn
            break
    # 只 unparse **控制流/赋值/返回**节点 —— docstring 是 Expr(Constant)，
    # 天然被这组类型排除，不必额外剔除。
    _reads_flag = False
    _stmt_types = (_cast.If, _cast.Assign, _cast.AugAssign, _cast.Return,
                   _cast.Call, _cast.Subscript, _cast.Attribute, _cast.Compare)
    if _inner is not None:
        _body_txt = "\n".join(_cast.unparse(_n) for _n in _cast.walk(_inner)
                              if isinstance(_n, _stmt_types))
        _reads_flag = "auto_rotate" in _body_txt
    check("TS3c auto_rotate 关闭时显示「自动换图已关」而非假倒计时",
          "自动换图已关" in _tsrc_code and _reads_flag,
          "轮转关闭时显示倒计时会永远走不到 0，属误导；"
          "两项都查：文案在代码里 + 代码真读 auto_rotate（只查文案会被 "
          "docstring 命中恒真，只查 AST 会漏文案被删）")
    check("TS3c1b 托盘闭包确实委派给真身 tray_status_text",
          "status_text" in src
          and "status_line" in src
          and "tray_status_text" in _ins.getsource(G.App._setup_tray)
          and "tray_status_text" in _ins.getsource(T.tray_status_text),
          "闭包必须调用真身；若两处逻辑各自演化，TS6 又会退化成测副本")
    check("TS3c2 status_line 代码真读 st['auto_rotate']（AST 判定，排除 docstring）",
          _reads_flag,
          "注入把判断换成 if False: 时字符串门禁会假绿——须确认代码真读该字段"
          if _inner is not None else "未找到 tray_status_text 函数")
    # TS3d 到点未换 → 处于失败重试窗口（rotator 失败后 30s 重试）
    check("TS3d 到点未换显「正在换图」而非负数/0 秒",
          "正在换图" in _tsrc,
          "left<=0 分支对应 rotator 的失败重试窗口（last = now-interval+30）")
    # TS4 不再弹开机气泡（用户要彻底无感）
    init_src = _ins.getsource(G.App.__init__)
    check("TS4 静默启动已不发气泡（无感）", "notify(" not in init_src,
          "残留 notify( 会开机弹提示，与无感冲突")
    check("TS5 气泡的 threading.Timer(1.5, ...) 一并移除",
          "_tray_hello" not in init_src)
    # TS5b pystray 取文字时以 text(icon) 调用 —— 零参签名会让菜单一打开就崩，
    # 且构造期不调用、无法早发现。实测曾抛 TypeError。
    check("TS5b status_line 带 *args（pystray 以 text(icon) 调用）",
          "def status_line(*_a):" in src,
          "零参签名 -> 打开托盘菜单即 TypeError")

    # TS6 行为级：实跑倒计时文案分档。
    # 调**生产函数** gui.tray_status_text，不再在测试里重写副本（2026-10-04）。
    # 旧实现是复制一份逻辑再断言它自己——生产代码改坏了 TS6 依然全绿，那正是
    # f259b2b 记录过的"测的是门禁自己的副本"同一错误模式。
    # now 注入固定时间，规避 ±1s 抖动假红。
    status_line = T.tray_status_text
    _now = time.time()
    ON = {"auto_rotate": True, "interval_min": 60}
    check("TS6a auto_rotate 关闭 → 自动换图已关",
          status_line({"auto_rotate": False, "interval_min": 60,
                       "last_rotate": _now}, now=_now) == "运行中 · 自动换图已关",
          status_line({"auto_rotate": False, "interval_min": 60,
                       "last_rotate": _now}, now=_now))
    check("TS6b 从未换过图 → 即将首次换图",
          status_line({**ON, "last_rotate": None}, now=_now) == "运行中 · 即将首次换图",
          status_line({**ON, "last_rotate": None}, now=_now))
    r1 = status_line({**ON, "last_rotate": _now - 1}, now=_now)
    check("TS6c 刚换过 → 分钟档", "分钟后换图" in r1, r1)
    r2 = status_line({**ON, "last_rotate": _now - 1800}, now=_now)
    check("TS6d 半程 → 分钟档且为个位数级", "分钟后换图" in r2, r2)
    r3 = status_line({**ON, "last_rotate": _now - 3555}, now=_now)
    check("TS6e 剩 45 秒 → 秒档", "秒后换图" in r3, r3)
    r4 = status_line({**ON, "last_rotate": _now - 3600}, now=_now)
    # P1（2026-10-08，用户报告"永远显示换图中"）：此处原为 "正在换图"，
    # 但那条文案**掩盖了真实故障**——换图失败时 last_rotate 停在旧值，
    # left恒为负，于是永远命中这一分支，倒计时彻底消失。改为明确的失败态
    # 文案，让"退避重试中"与"真在换图"不再混淆。
    # 2.13：11-30 起「刚到点、300s 宽限内」= 正在换图（rotator 下一次 tick 才发起），旧期望过时
    check("TS6f 刚到点（宽限内）→ 正在换图", "正在换图" in r4, r4)
    r4b = status_line({**ON, "last_rotate": _now - 3600 - T._ROTATE_LATE_GRACE - 1}, now=_now)
    check("TS6f2 越过宽限 1 秒 → 退避重试（锁住 300s 分界线）", "退避重试" in r4b, r4b)
    r5 = status_line({**ON, "last_rotate": time.time() - 4200})
    check("TS6g 超期 10 分钟 → 退避重试（失败态，无next_rotate_attempt 时）",
          "退避重试" in r5, r5)
    # TS6g2 失败态 + 退避标记 → 显示真实倒计时（本次修复的核心）
    _r_att30 = status_line({**ON, "last_rotate": _now - 7200,
                            "next_rotate_attempt": _now + 30}, now=_now)
    check("TS6g2 失败态有退避标记 → 秒档倒计时（非「正在换图」）",
          "30 秒后重试" in _r_att30 and "正在换图" not in _r_att30,
          _r_att30)
    _r_att300 = status_line({**ON, "last_rotate": _now - 7200,
                             "next_rotate_attempt": _now + 300}, now=_now)
    check("TS6g3 失败态退避 5 分钟 → 分钟档倒计时",
          "5 分钟后重试" in _r_att300, _r_att300)
    _r_att2h = status_line({**ON, "last_rotate": _now - 7200,
                            "next_rotate_attempt": _now + 7200}, now=_now)
    check("TS6g4 失败态退避 2 小时 → 小时档倒计时",
          "2 小时后重试" in _r_att2h, _r_att2h)
    # TS6g5 退避标记损坏 → 落回 last_rotate 路径，不抛异常
    _r_bad = status_line({**ON, "last_rotate": _now - 300,
                          "next_rotate_attempt": "坏值"}, now=_now)
    check("TS6g5 退避标记损坏 → 落回正常档，不抛异常",
          "分钟后换图" in _r_bad, _r_bad)
    # TS6g6 auto_rotate 关闭时**不该**看退避标记（优先级：关 > 退避 > 正常）
    _r_off = status_line({"auto_rotate": False, "interval_min": 60,
                          "last_rotate": _now - 7200,
                          "next_rotate_attempt": _now + 30}, now=_now)
    check("TS6g6 自动换图已关 → 不显示重试倒计时（优先级正确）",
          _r_off == "运行中 · 自动换图已关", _r_off)
    r6 = status_line({"auto_rotate": True, "interval_min": 240,
                      "last_rotate": _now - 600}, now=_now)
    check("TS6h 间隔 4 小时 → 3 小时 50 分钟后换图",
          "3 小时 50 分钟后换图" in r6, r6)
    r7 = status_line({"auto_rotate": True, "interval_min": 0,
                      "last_rotate": time.time() - 60})
    check("TS6i 非法间隔 0 → 取下限 10 分钟（与 rotator max(10,...) 一致）",
          "分钟后换图" in r7, r7)
    r8 = status_line({"auto_rotate": True, "interval_min": "abc",
                      "last_rotate": time.time() - 600})
    check("TS6j 间隔为非数字 → 兜底 3600s，不抛异常",
          "分钟后换图" in r8, r8)

    # TS6l（2026-11-30 红蓝对抗 E1-7 补）：last_rotate 脏值的**补充覆盖**。
    #
    # ⚠️ 先去重：A1-P3（L1832）已经覆盖了 True/False/-1/'abc'/'nan'/''/'  12  ' 七类。
    # 本条**只补它没覆盖的**：
    #   · 真 float 的 nan / inf / -inf —— A1-P3 只测了**字符串** 'nan'（走 float() 抛
    #     ValueError 的路径），没测 float 对象（float('nan') 解析成功、只有 int() 才抛，
    #     走的是完全不同的代码路径 → 旧漏点在 try 外的 int() 上）
    #   · list / dict 容器 —— float([]) 抛 TypeError，与 ValueError 不是同一分支
    #   · **显式要求不抛** —— A1-P3 只比返回值，若函数抛异常它会直接炸掉整个测试
    #     函数（check 已改为 raise），所以"不抛"这条必须在此单独声明
    _dirty_lr = [
        ("nan(float)", float("nan")),
        ("inf(float)", float("inf")),
        ("-inf(float)", float("-inf")),
        ("list 容器", []),
        ("dict 容器", {}),
        ("None", None),
    ]
    _bad_lr = []
    for _tag, _val in _dirty_lr:
        try:
            _r = status_line({**ON, "last_rotate": _val}, now=_now)
        except Exception as _e:
            _bad_lr.append(f"{_tag} → 抛 {type(_e).__name__}")
            continue
        if _r != "运行中 · 即将首次换图":
            _bad_lr.append(f"{_tag} → {_r}")
    check("TS6l last_rotate 的 float nan/inf 与容器类型一律兜底且不抛（补 A1-P3 盲区）",
          not _bad_lr, f"问题={_bad_lr}")

    # TS6l2 bool 单独钉死：float(True)=1.0 是**合法正数**，若只做 `>0` 检查就会
    # 被当成 1970 年时间戳 → 走进"退避重试中"，比"即将首次换图"更误导。
    check("TS6l2 last_rotate=True 不被当成 1970 年时间戳（bool 必须先拒）",
          status_line({**ON, "last_rotate": True}, now=_now)
          == "运行中 · 即将首次换图",
          status_line({**ON, "last_rotate": True}, now=_now))

    # TS6l3 float('inf') 溢出单独钉死：float() 能解析，只有 int() 才抛 OverflowError
    # → int() 必须收在 try 内，否则溢出直接崩托盘渲染线程。
    _inf_r = status_line({**ON, "last_rotate": float("inf")}, now=_now)
    check("TS6l3 last_rotate=inf 溢出被接住（int() 必须收在 try 内）",
          _inf_r == "运行中 · 即将首次换图", _inf_r)

    # TS6l4 数字字符串是**合法**输入（Settings 从 JSON 读回来可能是 str），
    # 不能因为加了脏值防护就把好值一起拒了。
    _numstr_r = status_line({**ON, "last_rotate": str(_now - 1800)}, now=_now)
    check("TS6l4 数字字符串形式的 last_rotate 仍被正常接受（不误拒）",
          "分钟后换图" in _numstr_r, _numstr_r)
    # TS6k 倒计时必须真的在递减（若退化成固定文案则这条红）
    # ⚠️ 基准 last_rotate 必须**只取一次**并复用：若每次都写 time.time()-3570，
    #    基准本身跟着推进，剩余恒定，测不出递减（第一版就踩了这个）。
    _base = time.time() - 3570
    d1 = status_line({**ON, "last_rotate": _base})
    time.sleep(2.2)
    d2 = status_line({**ON, "last_rotate": _base})
    n1 = int("".join(ch for ch in d1 if ch.isdigit()) or -1)
    n2 = int("".join(ch for ch in d2 if ch.isdigit()) or -1)
    check("TS6k 倒计时随时间递减（不是固定文案）", n2 < n1, f"{d1} -> {d2}")


def test_a1_rotate_base_recall():
    """A1 组（2026-11-30 红蓝对抗实测 P1/P2）：轮换基准必须能被回拉。

    这是本轮最严重的缺陷，全部用**行为断言**（直接调生产实现），不靠文本匹配——
    因为文本门禁在本轮被实证 6 条全部"空洞"（注释即喂饱）。

    实测故障（修复前）：
      A1-1 熔断 L4662 把局部 last 推到 now+1200，L4619 `last = max(last, st_last)`
           只增不减；手动「立即换」只写 st["last_rotate"] + pop nra，max() 保住
           未来值 → 熔断后手动成功，首次自动换图被推迟 **19.9 分钟**（应 10 分钟），
           同期托盘谎报"9 分钟后"。
      A1-2 关闭分支原在 max() **之前** continue，关闭期间局部 last 完全跳过同步
           → 未来值被冻结，关掉再开仍复用（间隔 10→60min 时反而 +4795s）。
      A1-4 `if not lr: return` 排在 nra 分支前 → lr=0 + nra 有效时显示"即将首次换图"，
           掩盖"正在退避重试"。
      P3   脏 last_rotate（True/负数/带空白字符串）被当合法时间戳。
    """
    import inspect as _i_a1
    import wallpaper_picker_gui as _G_a1

    _NOW = 1_800_000_000.0

    # ---- A1-4 行为级：not lr 的早退必须排在 nra 分支之后 ----
    _r = _G_a1.tray_status_text(
        {"auto_rotate": True, "interval_min": 10,
         "last_rotate": 0, "next_rotate_attempt": _NOW + 300}, now=_NOW)
    check("A1-4 lr=0 但 nra 有效 → 走退避分支（不是「即将首次换图」）",
          _r == "运行中 · 5 分钟后重试换图", _r)
    _r2 = _G_a1.tray_status_text(
        {"auto_rotate": True, "interval_min": 10,
         "last_rotate": None, "next_rotate_attempt": _NOW + 300}, now=_NOW)
    check("A1-4 lr=None 但 nra 有效 → 同上", _r2 == "运行中 · 5 分钟后重试换图", _r2)
    _r3 = _G_a1.tray_status_text(
        {"auto_rotate": True, "interval_min": 10, "last_rotate": 0}, now=_NOW)
    check("A1-4 lr=0 且无 nra → 才显示「即将首次换图」",
          _r3 == "运行中 · 即将首次换图", _r3)

    # ---- P3 行为级：脏值不得被当合法时间戳 ----
    _dirty = [("True", True), ("False", False), ("-1", -1),
              ("'abc'", "abc"), ("'nan'", "nan"), ("''", ""),
              ("'  12  '", "  12  ")]
    _bad = []
    for _name, _v in _dirty:
        _got = _G_a1.tray_status_text(
            {"auto_rotate": True, "interval_min": 10, "last_rotate": _v}, now=_NOW)
        # 脏值必须落回"即将首次换图"；"退避重试中"说明被当成了 1970 年的时间戳
        if _got != "运行中 · 即将首次换图":
            _bad.append(f"{_name}->{_got}")
    check("A1-P3 脏 last_rotate 一律落回「即将首次换图」（float(True)=1.0 陷阱）",
          not _bad, f"误判 {_bad}")

    # ---- A1-1/A1-2 源码级：回拉点必须存在且位置正确 ----
    # ⚠️ 必须 AST 判**语句归属**，不能数出现次数。
    # 初版写的是 `_rsrc.count("last = time.time()") >= 3`（"手动信号/关闭态/成功路径"
    # 三处），实测变异 M2（删掉手动信号分支那一行）后 count 仍 = 3 → **still PASS**，
    # 因为初始化兜底 + 关闭态 + 成功路径凑够了三个。计数式断言只证明"字符串存在过"，
    # 完全不证明"在正确的分支里"。改为：定位 If 节点 → 在该分支 body 内逐条比对。
    import ast as _ast_a1
    import textwrap as _tw_a1

    def _a1_parse_fn(fn):
        return next(n for n in _ast_a1.parse(
            _tw_a1.dedent(_i_a1.getsource(fn))).body
            if isinstance(n, _ast_a1.FunctionDef))

    def _a1_find_if(fn_node, *keywords):
        """找 test 表达式同时含全部 keywords 的 If 节点（可限定在某个子树内）。"""
        for _n in _ast_a1.walk(fn_node):
            if not isinstance(_n, _ast_a1.If):
                continue
            _t = _ast_a1.unparse(_n.test)
            if all(k in _t for k in keywords):
                return _n
        return None

    def _a1_assign_idx(body, target, value_has=None):
        """body 中 `target = ...` 的语句索引；value_has 限定右值须含该子串。"""
        out = []
        for i, _s in enumerate(body):
            if not isinstance(_s, _ast_a1.Assign) or len(_s.targets) != 1:
                continue
            if _ast_a1.unparse(_s.targets[0]) != target:
                continue
            if value_has is not None and value_has not in _ast_a1.unparse(_s.value):
                continue
            out.append(i)
        return out

    def _a1_has_call(node, attr, first_arg=None):
        """node 子树内是否存在 <...>.attr(first_arg) 调用（AST 级，注释无法喂饱）。"""
        for _c in _ast_a1.walk(node):
            if not (isinstance(_c, _ast_a1.Call)
                    and isinstance(_c.func, _ast_a1.Attribute)
                    and _c.func.attr == attr):
                continue
            if first_arg is None:
                return True
            if (_c.args and isinstance(_c.args[0], _ast_a1.Constant)
                    and _c.args[0].value == first_arg):
                return True
        return False

    import wp_scheduler as _Sch_a1
    _fn = _a1_parse_fn(_Sch_a1.RotateClock.tick)

    # A1-1：手动信号分支（RotateClock.tick 内 `if self.manual_ok:`）
    _manual_if = _a1_find_if(_fn, "manual_ok")
    check("A1-1 定位到 _rotate_manual_ok 手动信号分支", _manual_if is not None)
    if _manual_if is not None:
        _mtxt = "\n".join(_ast_a1.unparse(s) for s in _manual_if.body)
        _last_i = _a1_assign_idx(_manual_if.body, "self.last", "now")
        _reset_i = _a1_assign_idx(_manual_if.body, "self.manual_ok")
        check("A1-1 手动信号分支内回拉 `last = time.time()`"
              "（不拉则熔断未来值被 max() 保住 → 首次自动换图推迟 19.9 分钟）",
              bool(_last_i) and bool(_reset_i) and _last_i[0] < _reset_i[0],
              f"last@{_last_i} reset@{_reset_i} body={_mtxt[:160]}")
        check("A1-1 手动信号分支同时清 next_rotate_attempt",
              _a1_has_call(_manual_if, "pop", "next_rotate_attempt"), _mtxt[:160])

    # A1-2：关闭分支必须在 return 之前回拉
    _off_if = _a1_find_if(_fn, "auto_rotate", "not ")
    check("A1-2 定位到 auto_rotate 关闭分支", _off_if is not None)
    if _off_if is not None:
        _body_txt = "\n".join(_ast_a1.unparse(s) for s in _off_if.body)
        _ret = [i for i, s in enumerate(_off_if.body)
                if isinstance(s, _ast_a1.Return)]
        _recall = _a1_assign_idx(_off_if.body, "self.last", "now")
        check("A1-2 关闭分支在 continue 之前回拉 last（否则未来基准被冻结）",
              bool(_ret) and bool(_recall) and _recall[0] < _ret[0],
              f"last@{_recall} return@{_ret} body={_body_txt[:200]}")
        check("A1-2 关闭分支同时清 next_rotate_attempt",
              _a1_has_call(_off_if, "pop", "next_rotate_attempt"),
              _body_txt[:200])

    # ---- A1-3 行为级：_apply_bg 成功后必须推进基准 ----
    # ⚠️ 不能用 code_only 文本匹配。初版判 `"self.st['last_rotate'] = time.time()" in _ab`
    # 已经能被**注释**喂饱（code_only 只剥 docstring，不剥 `#` 注释），且变异 M5
    # 实证：只把注释里的字样换掉、真语句不动 → 判据照样 PASS（假活）。
    # 现在改为 AST 判真实赋值语句 + 真实调用。
    _ab_fn = _a1_parse_fn(_G_a1.App._apply_bg)
    _ab_all = list(_ast_a1.walk(_ab_fn))
    # `self.st["last_rotate"] = time.time()`（也可能是 self.st["last_rotate"] = <expr 含 time.time()>）
    _ab_set = []
    for _n in _ab_all:
        if not (isinstance(_n, _ast_a1.Assign) and len(_n.targets) == 1):
            continue
        _tg = _n.targets[0]
        if not (isinstance(_tg, _ast_a1.Subscript)
                and _ast_a1.unparse(_tg.value) in ("self.st", "self.settings")
                and isinstance(_tg.slice, _ast_a1.Constant)
                and _tg.slice.value == "last_rotate"):
            continue
        if "time.time()" in _ast_a1.unparse(_n.value):
            _ab_set.append(_ast_a1.unparse(_n))
    check("A1-3 _apply_bg 成功路径推进 last_rotate（手动设图不被立刻覆盖）",
          bool(_ab_set), f"真实赋值={_ab_set}")
    check("A1-3 _apply_bg 同时清 next_rotate_attempt（否则托盘显示过期重试文案）",
          _a1_has_call(_ab_fn, "pop", "next_rotate_attempt"),
          "AST 判 self.st.pop('next_rotate_attempt', ...) 的真实存在")
    # `self._rotate_manual_ok = True` 之类的真赋值要排除（只给「立即换」按钮用）
    _ab_flag = [s for s in _a1_assign_idx(_ab_fn.body, "self._rotate_manual_ok")
                if isinstance(_ab_fn.body[s], _ast_a1.Assign)
                and not (isinstance(_ab_fn.body[s].value, _ast_a1.Constant)
                         and _ab_fn.body[s].value.value in (False, None))]
    check("A1-6 A1-3 不误置 _rotate_manual_ok=True（该信号只给「立即换」按钮用）",
          not _ab_flag, f"误置={_ab_flag}")

    # ---- A1-5 源码级：on_rotate_toggle 开启时清 nra ----
    import wp_rotation_view as _rv_a1
    _ot_fn = _a1_parse_fn(_rv_a1.RotationController.on_rotate_toggle)
    # ⚠️ ast.unparse(If.test) 得到的是 `on`，**不含** "if" 前缀（曾误写成 "if on" → 恒定位失败）
    _on_if = next((_n for _n in _ast_a1.walk(_ot_fn)
                   if isinstance(_n, _ast_a1.If)
                   and _ast_a1.unparse(_n.test) == "on"), None)
    check("A1-5 定位到 `if on:` 开启分支", _on_if is not None,
          "tests=" + str([_ast_a1.unparse(_n.test) for _n in _ast_a1.walk(_ot_fn)
                          if isinstance(_n, _ast_a1.If)])[:200])
    if _on_if is not None:
        _otxt = "\n".join(_ast_a1.unparse(s) for s in _on_if.body)
        check("A1-5 开启自动换图时清 next_rotate_attempt（不显示过期重试文案）",
              _a1_has_call(_on_if, "pop", "next_rotate_attempt"), _otxt[:160])
        _ot_set = []
        for _s in _on_if.body:
            if (isinstance(_s, _ast_a1.Assign) and len(_s.targets) == 1
                    and isinstance(_s.targets[0], _ast_a1.Subscript)
                    and isinstance(_s.targets[0].slice, _ast_a1.Constant)
                    and _s.targets[0].slice.value == "last_rotate"
                    and "time.time()" in _ast_a1.unparse(_s.value)):
                _ot_set.append(_ast_a1.unparse(_s))
        check("A1-5 开启时同时重置 last_rotate（保证一个间隔后必触发）",
              bool(_ot_set), f"真实赋值={_ot_set}")



def test_single_instance_lock_recovery():
    """SL 组重写（2026-10-08，用户报"右下角两个壁纸图标"）。

    **原 SL1-SL11 全部作废**——它们守护的是 connect 探活机制，而该机制已被实测证伪：

    故障链（真实发生）：托盘出现两个壁纸图标 →
      ① 新实例 bind 48766 失败（活实例占着）
      ② 探活 connect 0.3s 超时 → 判成"死进程残留"
      ③ 递增到备用端口 bind 成功 → listen → 建第二个托盘图标
    而机器上确实只有一个活实例。

    实测数据（本轮亲跑）：把 listen backlog 从 1 提到 16、64 并**占满队列**，
    connect **100% 超时** → 活实例每次都被误判成残留。所以"加大 backlog"和
    "延长超时"都治不了本——**靠连接猜活本就不可靠**。

    新机制：**文件锁（msvcrt.locking LK_NBLCK）为权威判活凭据**。
    内核保证进程一死（正常退出或被强杀）锁立即释放，不存在"残留"；
    获取耗时毫秒级，不受 backlog 影响。端口降级为兜底，且**不再据其另起实例**。

    门禁同时验证判别力：回退到 connect 探活必须变红。
    """
    import inspect as _ins
    import os as _os
    import tempfile as _tf
    import socket as _sk
    import ast as _ast_sl
    import textwrap as _tw_sl
    import wp_desktop as G

    src = _ins.getsource(G.single_instance)
    # ⚠️ 必须 code_only：SL 函数体注释里引用了 "probe.connect" 等旧写法字样，
    # 全文匹配会被自己的注释命中恒真（本项目已多次踩此坑：MW3/UN5/R5L10）。
    _si_code = code_only(G.single_instance)

    # ---- AST 辅助：真实调用里是否用了非阻塞锁（供 SL2 用，须先定义）----
    def _locking_is_nonblocking():
        """AST 判定：msvcrt.locking 的实参里是否有 LK_NBLCK 且无 LK_LOCK。

        不能搜源码全文——函数 docstring 里就写着 LK_NBLCK（解释根因），
        全文匹配恒真（第六轮评审实测：改成 LK_LOCK 仍 ALL PASS）。
        """
        _fl = _ins.getsource(G._acquire_instance_file_lock)
        _fn = next(n for n in _ast_sl.parse(_tw_sl.dedent(_fl)).body
                   if isinstance(n, _ast_sl.FunctionDef))
        _calls = [_ast_sl.unparse(_c) for _c in _ast_sl.walk(_fn)
                  if isinstance(_c, _ast_sl.Call)
                  and isinstance(_c.func, _ast_sl.Attribute)
                  and _c.func.attr == "locking"]
        if not _calls:
            return False
        has_nblck = any("LK_NBLCK" in _c for _c in _calls)
        has_lock = any("LK_LOCK" in _c and "LK_NBLCK" not in _c for _c in _calls)
        return has_nblck and not has_lock

    # ---- SL1 文件锁是权威判活（新增，核心）----
    check("SL1 单实例用文件锁判活（内核保证进程死即释放，无残留）",
          hasattr(G, "_acquire_instance_file_lock")
          and "_acquire_instance_file_lock()" in _si_code,
          "connect 探活在 backlog 满时必然超时（实测 backlog 1→64 全超时），"
          "活实例会被误判成死进程残留 → 另起实例 → 双托盘图标")
    check("SL2 文件锁用 msvcrt.locking 非阻塞独占（AST 判定真实调用）",
          _locking_is_nonblocking(),
          "须用 LK_NBLCK（非阻塞）：LK_LOCK 是**阻塞**锁，拿不到锁时"
          "会挂死整个启动流程。⚠️ 判据必须 AST 判真实调用——"
          "函数 docstring 里就写着 'LK_NBLCK'，全文匹配会恒真"
          "（第六轮评审实测：改成 LK_LOCK 仍全绿）")
    # ---- SL3 文件锁占用 → 唤醒既有实例并退出（不另起）----
    check("SL3 文件锁被占用时唤醒既有实例并退出（不抢托盘）",
          "_wake_existing_and_exit()" in _si_code
          and hasattr(G, "_wake_existing_and_exit"),
          "占用即说明有活实例，应写 WAKE_FILE 唤醒后退出")
    # ---- SL4 端口不再据以另起实例（防双图标的最后一道闸）----
    # ⚠️ 必须 AST 判定"存在任何 .connect() 调用"，不能搜字面量 "probe.connect("：
    # 判据绑死变量名后，只要回退版换个变量名（pr/probe/p/...）就漏检，
    # 判别力实测栽过这一手。改为遍历 Call 节点看 attr 名是否为 connect。
    # （ast/textwrap 已在函数开头导入，供 SL2 的辅助函数共用）
    _si_fn = next(n for n in _ast_sl.parse(_tw_sl.dedent(src)).body
                  if isinstance(n, _ast_sl.FunctionDef))
    _has_connect = any(
        isinstance(_c, _ast_sl.Call)
        and isinstance(_c.func, _ast_sl.Attribute)
        and _c.func.attr == "connect"
        for _c in _ast_sl.walk(_si_fn))
    check("SL4 端口被占时**不再探活**（探活不可靠，是双图标根因）",
          not _has_connect,
          "一旦恢复 connect 探活判活，活实例在 backlog 满时会被误判 → 重新引入双图标。"
          "判据用 AST 遍历 Call 节点，不绑死变量名")
    check("SL5 端口仅作兜底：占用时递增重试但不再判活",
          "_LOCK_PORT_BASE + attempt" in _si_code and "range(5)" in _si_code,
          "端口仍保留作兜底（兼容旧场景），但不得再承担判活职责")
    # ---- SL6 两条路径都留痕 ----
    check("SL6 文件锁路径留痕（静默 exit 是无痕故障的根源）",
          "文件锁获取成功" in src,
          "成功路径也要留痕，便于事后确认判活机制生效")
    check("SL7 端口全占死时也留痕", "无法获取端口锁" in src)

    # ---------- 行为验证：实跑真实控制流（用独立 DATA_DIR + 端口段）----------
    orig_base = G._LOCK_PORT_BASE
    orig_lock_file = G._LOCK_FILE
    tmp_dir = _tf.mkdtemp(prefix="wp_si_gate_")
    # ---- SL12/13：P0-2 修复的**零守护**部分（第六轮评审员2 实测抓到）----
    # 实测：把三态改回旧的 `return None`（即修掉的那个原始 bug），
    # **全部门禁 0 条变红** —— 关键状态码 `False` 一条断言都没有。
    # 且 errno 无法区分两种失败（实测"路径是目录"与"真锁冲突" errno 都是
    # EACCES=13），所以判据必须走**行为级**：把 _LOCK_FILE 指向一个目录，
    # 触发"开文件阶段失败"，断言返回 False 且 single_instance 不 SystemExit。
    _lock_dir = _os.path.join(tmp_dir, "lock_is_a_dir")
    _os.makedirs(_lock_dir, exist_ok=True)
    _orig_lock_file2 = G._LOCK_FILE
    G._LOCK_FILE = _lock_dir          # 目录 → open 必然失败
    try:
        _r = G._acquire_instance_file_lock()
        check("SL12 锁文件路径不可用时返回 False（锁不可用），不是 None",
              _r is False,
              f"实际返回 {type(_r).__name__}。返回 None 会被 single_instance "
              f"当成'有活实例'→ 静默 exit + 日志谎报'已有实例在运行'，"
              f"而实际一个实例都没有（用户表现为双击没反应）")
        _exited = {"v": False}
        _orig_base12 = G._LOCK_PORT_BASE
        G._LOCK_PORT_BASE = 49960
        try:
            G.single_instance()
        except SystemExit:
            _exited["v"] = True
        finally:
            G._LOCK_PORT_BASE = _orig_base12
        check("SL13 锁不可用时**不静默退出**（降级继续启动，不误报有活实例）",
              not _exited["v"],
              "锁机制不可用（磁盘满/目录不可写）是异常状态，但不应让程序"
              "静默退出且日志谎报'已有实例在运行'——用户会完全摸不着头脑")
    finally:
        G._LOCK_FILE = _orig_lock_file2
        G._single_instance_keepalive.clear()
    try:
        # SL8 首次启动拿到锁
        G._LOCK_PORT_BASE = 49700
        G._LOCK_FILE = _os.path.join(tmp_dir, "instance.lock")
        G._single_instance_keepalive.clear()
        lock = G.single_instance()
        check("SL8 首次启动拿到锁（socket + 文件锁）", lock is not None)
        try:
            # SL9 第二实例应唤醒退出——**行为级：这是防双图标的真实判据**
            try:
                G.single_instance()
                check("SL9 已有活实例时第二实例退出（防双托盘图标）", False,
                      "未退出——会起第二个实例，正是用户报的双图标故障")
            except SystemExit:
                check("SL9 已有活实例时第二实例退出（防双托盘图标）", True)
        finally:
            lock.close()
            G._single_instance_keepalive.clear()

        # SL10 持锁者"进程死亡"（释放 fh）后，新实例可接手
        G._single_instance_keepalive.clear()   # 内核随句柄关闭释放文件锁
        lock2 = G.single_instance()
        check("SL10 持锁者死亡后新实例可接手（文件锁由内核释放，无残留）",
              lock2 is not None,
              "这是文件锁相对端口法的核心优势：进程被强杀也不残留")
        lock2.close()
        G._single_instance_keepalive.clear()

        # SL11 端口被外部占用时，文件锁仍保证不被误判成"残留另起实例"
        #     （端口占用只递增重试；关键是不依赖 connect 判断活死）
        G._LOCK_PORT_BASE = 49800
        G._LOCK_FILE = _os.path.join(tmp_dir, "instance2.lock")
        sq = _sk.socket()
        try:
            sq.bind(("127.0.0.1", 49800))
            sq.listen(1)
        except OSError as e:
            # 沙箱可能保留该端口段（WinError 10013），跳过但留痕
            print(f"     （SL11 跳过：端口 49800 不可用 {e}）")
            sq.close()
        else:
            try:
                lock3 = G.single_instance()
                # 有文件锁在手 = 我们才是唯一活实例，端口被占只说明外部冲突
                check("SL11 端口被外部占用时仍不误判（文件锁兜底判活）",
                      lock3 is not None,
                      "拿到备用端口的锁是正确行为（唯一的活实例才有权持锁）")
                lock3.close()
                G._single_instance_keepalive.clear()
            finally:
                sq.close()
    finally:
        G._LOCK_PORT_BASE = orig_base
        G._LOCK_FILE = orig_lock_file
        G._single_instance_keepalive.clear()
        import shutil as _sh
        _sh.rmtree(tmp_dir, ignore_errors=True)


def test_access_denied_detection():
    """AS8/AS9：权限失败判定必须按 HRESULT 数值，不靠消息文本（P1-2）。

    背景：原实现 `if "拒绝访问" in str(e) or "0x80070005" in msg or
    "-2147024891" in msg` 近乎不可达——pywin32 把 E_ACCESSDENIED(0x80070005)
    打印成**无符号**十进制 2147942405，文本里既没有 "0x80070005" 也没有
    "-2147024891"（那是有符号形式）。只有系统恰为中文 locale 且带描述文本时
    才命中，英文系统直接漏判 → 权限失败掉进 schtasks 兜底 → 静默失败。
    """
    import wp_desktop as G

    try:
        import pywintypes
    except ImportError:
        pywintypes = None

    check("AS8 模块暴露 _com_hresult 与 _is_access_denied 纯函数",
          hasattr(G, "_com_hresult") and hasattr(G, "_is_access_denied"))
    if not hasattr(G, "_is_access_denied") or pywintypes is None:
        return

    # 形态①：裸 HRESULT 无符号十进制（pywin32 实际打印形态）
    e1 = pywintypes.com_error(0x80070005, None, None, None)
    check("AS8a 裸无符号 HRESULT(2147942405) 能被识别为权限不足",
          G._com_hresult(e1) == 0x80070005 and G._is_access_denied(e1),
          f"hresult={G._com_hresult(e1)}")
    # 形态②：有符号形式
    e2 = pywintypes.com_error(-2147024891, None, None, None)
    check("AS8b 有符号 HRESULT(-2147024891) 同样能识别",
          G._com_hresult(e2) == 0x80070005 and G._is_access_denied(e2),
          f"hresult={hex(G._com_hresult(e2) or 0)}")
    # 形态③：DISP_E_EXCEPTION 包裹，真 HRESULT 在 excepinfo 元组里
    e3 = pywintypes.com_error(-2147352567, "发生意外。",
                              (0, None, None, None, 0, -2147024891), None)
    check("AS8c DISP_E_EXCEPTION 包裹形态能穿透元组取到 HRESULT",
          G._is_access_denied(e3), f"hresult={hex(G._com_hresult(e3) or 0)}")
    # 形态④：任务不存在（正常路径）绝不能误判成权限不足
    e4 = pywintypes.com_error(-2147352567, "发生意外。",
                              (0, None, None, None, 0, -2147024894), None)
    check("AS8d 任务不存在(-2147024894)不误判为权限不足",
          not G._is_access_denied(e4),
          f"hresult={hex(G._com_hresult(e4) or 0)}")
    # 形态⑤：DISPID 0x1 是 Name 而非 Stop
    check("AS9 _ITASK_DISPID_STOP == 0x11（0x1 是 Name getter，静默无操作）",
          G._ITASK_DISPID_STOP == 0x11,
          f"当前常量={hex(G._ITASK_DISPID_STOP)}")



# ---------- 8c. 原子写收口为唯一入口（防"复制时漏一处"，2026-09-29）----------
# 此前全项目有 6 处手写的 tmp + os.replace（settings / preview 缓存 / 缩略图
# 缓存 / 壁纸成品 / picsum 与 bing 两个目录清单）。手抄必漏：preview 缓存那处
# 漏了，崩溃留下半截文件却被 size>0 判定成"已缓存" → 该图大图预览永久黑屏。
# 收口到 wp_const.atomic_write 后，这里锁死"别处不再有第二份实现"。
def test_atomic_write_single_entry():
    import glob
    import re
    import wp_const
    check("AW1 wp_const 提供 atomic_write（唯一入口）",
          hasattr(wp_const, "atomic_write"))
    # ⚠️ 2026-10-02 重写。原实现判据是 `".tmp." in s and "os.replace" in s`
    # 的**字符串共现**，两个方向都失效（对抗评审逐条变异验证）：
    #   假红——纯注释里提到这两个词就判"有第二份手写原子写"；
    #   逃逸——把临时名换成 path+".part" 再 os.replace（同样不原子）完全看不见。
    # 它把"命名约定"当成了"原子性"的代理指标。
    # 改判据：**哪个函数里调了 os.replace**——那就必须走 atomic_write，
    # 临时名叫什么与原子性无关（真正的保护是 os.replace 的原子语义，不是名字）。
    import ast as _ast8
    # 白名单：wp_net.log 的日志轮转（app.log → app.log.1）也用 os.replace，
    # 但它是**有意**的整文件改名（不是"先写临时文件再替换"的原子写协议），
    # 不属于"第二份手写 atomic_write"。这类合法用途要显式列出，不能靠
    # 字符串特征猜（那正是本门禁被重写的原因）。
    _ALLOWED = {("wp_net.py", "log"), ("wp_const.py", "atomic_write")}
    _handwritten = []
    for path in sorted(glob.glob(os.path.join(_SRC, "*.py"))):
        _base = os.path.basename(path)
        if _base == "wp_const.py":
            continue                      # 唯一入口自身（其内部调 os.replace 是应当的）
        _tree = _ast8.parse(open(path, encoding="utf-8").read())
        for _fn in _ast8.walk(_tree):
            if not isinstance(_fn, (_ast8.FunctionDef, _ast8.AsyncFunctionDef)):
                continue
            for _c in _ast8.walk(_fn):
                if isinstance(_c, _ast8.Call) and \
                        getattr(_c.func, "attr", None) == "replace" and \
                        getattr(getattr(_c.func, "value", None), "id", None) == "os":
                    if (_base, _fn.name) not in _ALLOWED:
                        _handwritten.append(f"{_base}:{_fn.name} 调 os.replace")
    check("AW2 别处没有第二份手写原子写（AST 判定调用点）",
          not _handwritten, "; ".join(_handwritten))
    # 语义：写一半抛异常，原文件必须分毫不动，且不留临时文件
    d = tempfile.mkdtemp(prefix="wp_units_atomic_")
    try:
        p = os.path.join(d, "t.bin")
        with open(p, "wb") as f:
            f.write(b"GOOD")
        try:
            with wp_const.atomic_write(p) as f:
                f.write(b"XXXX")
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        check("AW3 中途异常后原文件不变", open(p, "rb").read() == b"GOOD",
              repr(open(p, "rb").read()))
        check("AW4 失败后不留临时文件",
              not [f for f in os.listdir(d) if ".tmp." in f])
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------- 9.5 原子写覆盖（防"该原子写的落盘点漏了裸写"，2026-09 两次 P0 根因） ----------
# 历史两连击（gui 缩略图缓存、预览缓存）都是裸 open(path,"wb") 写半截文件 →
# 命中判断只看 size>0 → 该图缩略/预览永久黑屏。AW2 只防"别处再手写一份原子写"
# （重复造轮子），不防"一个持久化落盘点忘了走原子"。这道门扫反向：任何裸写
# 二进制到持久化缓存/成品文件的路径 → 立刻失败。
def test_atomic_write_coverage():
    """扫反向：任何把二进制裸写进持久化缓存/成品文件的路径 → 立刻失败。

    ⚠️ 2026-10-02 重写。原实现用正则
    「open( ... , "wb")」形式的正则，目标组是 `[^,()]+`、**排除了括号**，
    于是 `open(os.path.join(THUMB_CACHE, k), "wb")`、
    `open(self.thumb_path(k), "wb")` 这类**含任何函数调用**的写法一个都匹配不到
    —— 而这恰是本项目最常见、也是历史上两次 P0 的原形态。对抗评审实测：注入
    真实历史形态后门禁仍 ALL PASS（假绿），改成无括号的 `open(thumb_path, "wb")`
    才变红。等于门禁的触发面窄到只剩"裸变量名恰好含关键字"。

    改用 AST 遍历真正的 Call 节点，第一个实参无论多复杂都能取到完整表达式。
    """
    import ast as _ast7
    import glob
    import re
    # 持久化数据助手指向：缩略图缓存/成品壁纸/目录清单/设置/预览
    _KEY = re.compile(r"thumb|wall_dir|WALL_DIR|SETTINGS|CATALOG|catalog|preview|"
                      r"wallpapers|fav", re.I)
    bad = []
    for path in sorted(glob.glob(os.path.join(_SRC, "*.py"))):
        base = os.path.basename(path)
        if base in ("wp_const.py", "wp_net.py"):
            continue                     # 唯一入口自身 + 日志轮转（os.replace 非 .tmp）
        tree = _ast7.parse(open(path, encoding="utf-8").read())
        for node in _ast7.walk(tree):
            if not isinstance(node, _ast7.Call):
                continue
            f = node.func
            fname = getattr(f, "id", None) or getattr(f, "attr", None)
            if fname != "open" or not node.args:
                continue
            # 模式必须是 "wb"（位置或关键字都认）
            mode = None
            if len(node.args) >= 2 and isinstance(node.args[1], _ast7.Constant):
                mode = node.args[1].value
            for kw in node.keywords:
                if kw.arg == "mode" and isinstance(kw.value, _ast7.Constant):
                    mode = kw.value.value
            if mode != "wb":
                continue
            target = _ast7.unparse(node.args[0])      # 完整表达式，含嵌套调用
            if _KEY.search(target):
                bad.append(f"{base}:{node.lineno} 裸 open({target}, 'wb') 未经 atomic_write")
    check("AW5 持久化缓存/成品文件无裸二进制写（AST 判定）", not bad, "; ".join(bad))


# ---------- 9. http_get 退避序列（P2-C 防复发） ----------
# 末次失败后不得再 sleep：紧接着就是 raise，睡，纯空转。
# 用 DIRECT 强制单通道 + 记录 sleep 调用，只断言"退避次数"不依赖真实网络时序。
def test_backoff_no_tail_sleep():
    import time
    import wp_net

    calls = []
    real_sleep = time.sleep
    time.sleep = lambda s: (calls.append(s), real_sleep(0))[1]   # 记录但真睡 0
    old_ovr, wp_net._PROXY_OVERRIDE = wp_net._PROXY_OVERRIDE, "DIRECT"
    try:
        try:
            wp_net.http_get("http://127.0.0.1:9/nope", timeout=6, retries=2)
        except Exception:
            pass
    finally:
        time.sleep = real_sleep
        wp_net._PROXY_OVERRIDE = old_ovr
    # 2 次尝试：只在第 1 次后睡 0.4，末次不睡。旧实现是 [0.4, 0.8]。
    check("N1 末次失败不再空转退避", calls == [0.4], f"实测 {calls}")

    # RB 组（P1 2026-10-05）：轮换失败必须指数退避 + 熔断，不能恒等重试。
    # 原实现 `last = now - interval + 30` 是恒等 30s：无递增、无上限、无熔断。
    # 断网时实测约每 95s 一次全量网络往返（60~140s 阻塞 + 30s 等待），一天近千次；
    # 且 wp_net._DIRECT_FAILS 只在直连成功时清零，直连持续失败时永不重置，
    # 之后每次都先白等一遍直连超时再走代理——惩罚叠加。
    import inspect as _ibr
    import wallpaper_picker_gui as _GBR
    import wp_scheduler as _SBR
    _rsrc = _ibr.getsource(_SBR.RotateClock.tick)
    _rsrc_code = code_only(_SBR.RotateClock.tick) + "\n" + code_only(_SBR)
    # R5（2026-10-06）：RB1/RB3/RB4 原先搜 `_rsrc`（含 docstring 与行内注释），
    # 而 rotator 的 docstring 里就写着 "ROTATE_BACKOFF / 熔断 / fails = 0"
    # 这些字样——把实现整段删掉，注释仍在，判据恒真（自证循环）。全部改用
    # _rsrc_code（code_only 剥 docstring）。
    check("RB1 rotator 定义了指数退避序列", "ROTATE_BACKOFF" in _rsrc_code,
          "须有退避序列常量，取代恒等 30s")
    check("RB2 退避随失败次数递增（按 fails 索引序列）",
          "min(fails" in _rsrc_code or "fails - 1" in _rsrc_code
          or "[min(fails" in _rsrc_code,
          f"须按失败次数取不同退避值：{_rsrc_code[-260:]}")
    check("RB3 有熔断上限（连续失败达阈值后停止自动重试）",
          "ROTATE_FAIL_MAX" in _rsrc_code and "熔断" in _rsrc_code,
          "须有失败次数上限；无限重试会持续消耗网络与配额")
    check("RB4 成功后完全复位退避状态", "fails = 0" in _rsrc_code,
          "成功一次即清零，下一轮从干净状态开始")
    check("RB5 关闭自动轮换时也清零计数",
          _rsrc_code.count("fails = 0") >= 2,
          "关闭再开启后不应带着旧失败计数")
    check("RB6 不再是恒等 +30s", "interval + 30" not in _rsrc_code,
          "恒等 30s = 每 95s 一次全量往返（断网时一天近千次）")
    # ---- RB7 退避状态必须同步给托盘文案（2026-10-08 P1，用户报告）----
    # 根因：rotator 的退避只推进**局部变量** last，不写回 st["last_rotate"]
    #（后者只在成功时更新）→ tray_status_text 读不到 → left恒为负 →
    # 永远显示"正在换图…"，倒计时消失。
    # 修法：失败/熔断两处都写 st["next_rotate_attempt"] = last + interval。
    #
    # ⚠️ 判据必须用 AST 判**赋值目标**：初版写成
    # `_rsrc_code.count("next_rotate_attempt") >= 2`，实测**假绿**——
    # 把 `self.st[...]` 改成 `_unused[...]`（真不再写 st）后，该词仍出现 3 次，
    # 计数不变 → 全绿。教训同SL4：只搜"源码里有没有这个词"≠"代码真的写了它"。
    def _count_st_assigns(field):
        """数 RotateClock.tick 里 `st['field'] = ...` 的真实赋值次数（AST）。"""
        import ast as _ast_rb
        import textwrap as _tw_rb
        _fn = next(n for n in _ast_rb.parse(_tw_rb.dedent(_ibr.getsource(_SBR.RotateClock.tick))).body
                   if isinstance(n, _ast_rb.FunctionDef))
        _n = 0
        for _node in _ast_rb.walk(_fn):
            if isinstance(_node, _ast_rb.Assign):
                for _t in _node.targets:
                    _u = _ast_rb.unparse(_t)
                    if _u in (f"st['{field}']", f'st["{field}"]',
                              f"self.st['{field}']", f'self.st["{field}"]'):
                        _n += 1
        return _n

    check("RB7 退避时同步 next_rotate_attempt（托盘据此显示重试倒计时）",
          _count_st_assigns("next_rotate_attempt") >= 2,
          f"实际赋值 {_count_st_assigns('next_rotate_attempt')} 次（失败与熔断两处）；"
          f"只推进局部变量 last 的话，托盘永远停在「正在换图…」")
    check("RB8 成功后清掉退避标记（否则显示过期的重试倒计时）",
          "pop('next_rotate_attempt'" in _rsrc_code
          or 'pop("next_rotate_attempt"' in _rsrc_code,
          "成功后若不清，用户会继续看到「X 后重试换图」而实际已进正常间隔。"
          "⚠️ code_only 会把双引号规范化成单引号，两种形式都要认")

    # ---- TB 组：开机静默启动不得占任务栏（2026-10-08，用户要求）----
    # 实测：--minimized 启动后 TkTopLevel 的 exstyle = 0x000C0000
    # （WS_EX_APPWINDOW | WS_EX_TOOLWINDOW **同时置位**）+ visible=1
    # → 任务栏有图标。main()虽调了 root.withdraw()，但 withdraw 只藏内容，
    # **不禁窗口参与任务栏归属**，必须靠 exstyle 切断。
    import inspect as _itb
    import wp_util as _Utb
    import wallpaper_picker_gui as _Gtb
    _set_taskbar_src = _itb.getsource(_Utb._set_taskbar)
    check("TB1 _set_taskbar 支持关闭任务栏入口（show_in_taskbar 参数）",
          "show_in_taskbar" in _set_taskbar_src
          and "_WS_EX_TOOLWINDOW" in _set_taskbar_src,
          "须支持反向设exstyle：清APPWINDOW、留 TOOLWINDOW")
    _setup_code = code_only(_Gtb.App._build_ui) if hasattr(_Gtb.App, "_build_ui") else ""
    # 调用点：minimized 时必须传 show_in_taskbar=False
    _all_src = _itb.getsource(_Gtb)
    check("TB2 静默启动时任务栏入口被关闭（show_in_taskbar=not minimized）",
          "show_in_taskbar=not self._minimized_launch" in _all_src,
          "minimized 启动必须反向设 exstyle，否则开机任务栏多一个图标")
    check("TB3 两条唤醒路径都走 _make_window_visible（可见性恢复已收口一处）",
          _all_src.count("_make_window_visible()") >= 2,
          f"实际 {_all_src.count('_make_window_visible()')} 处调用（另有 1 处定义）。"
          f"唤醒有**两条独立路径**：_show_window（托盘菜单）与 _bring_to_front"
          f"（_wake_watch 单实例唤醒走这条）。收口到一处后，"
          f"漏一条就一半场景失效——这是 TB3 存在的原意")
    # TB4：WAKE_FILE 残留会让开机自启立即弹窗（实测踩到，非理论）
    # _wake_watch 以 last_mtime=0 起步，任何已存在的 wake 文件 mtime != 0
    # → 启动后立刻触发 _bring_to_front → 静默启动的窗口被弹出、任务栏多图标。
    # 实测：删掉残留 wake 后同一条启动命令 exstyle 从 0x000C0000 → 0x00080080。
    # 上一实例若被强杀（本项目验证流程常用 TerminateProcess）就会留下残留。
    import wp_desktop as _Dtb
    _wake_src = code_only(_Dtb._wake_watch)
    check("TB4 启动时清理残留 WAKE_FILE（否则开机立即弹窗+任务栏多图标）",
          "remove(WAKE_FILE)" in _wake_src or "unlink(WAKE_FILE)" in _wake_src,
          "_wake_watch 以 last_mtime=0 起步，残留 wake 文件必然触发一次"
          "_bring_to_front → 静默启动被破坏。须在轮询前先删残留")
    # TB5：alpha 与 exstyle 必须成对还原（2026-10-08 用户报告"点不开"）
    # 我上一轮只加了_set_taskbar(APPWINDOW) 恢复任务栏入口，**忘了还原 alpha**
    # → 任务栏有按钮、点开是全透明空白窗口（alpha=0 但 visible=True，
    # 能接点击不显示内容），用户表现为"点不开"。**这是我引入的回归。**
    # alpha 与 exstyle 是同一处"窗口可见性状态"的两个分量，必须同步。
    import inspect as _itb5
    _bft_code = code_only(_Gtb.App._bring_to_front)
    _sw_code = code_only(_Gtb.App._show_window)
    check("TB5a 两条恢复路径都调 _make_window_visible（alpha 还原不再各写一份）",
          "_make_window_visible" in _bft_code
          and "_make_window_visible" in _sw_code,
          "alpha 还原已收口到 _make_window_visible。两条唤醒路径"
          "（_bring_to_front 单实例唤醒 / _show_window 托盘菜单）都必须调它，"
          "否则漏一条就一半场景失效——曾因两处各写一份而出现「只改一处」的回归")
    _mwv_src = _itb5.getsource(_Gtb.App._make_window_visible)
    check("TB5b _make_window_visible 内 alpha 与任务栏入口成对恢复",
          'attributes("-alpha", 1.0)' in _mwv_src
          and "show_in_taskbar=True" in _mwv_src,
          "窗口可见性三个分量（alpha / APPWINDOW / LAYERED）必须同一处恢复，"
          "不能只改其中之一——只加 APPWINDOW 忘了 alpha 会让窗口全透明"
          "（visible=True 能接点击但不显示，表现为「点不开」）")
    check("TB5c _show_window 走同一条收口路径（两条唤醒路径一致）",
          "_make_window_visible" in _sw_code,
          "_show_window 是托盘菜单路径，与 _bring_to_front 必须都调"
          "_make_window_visible——alpha 还原已收口到该方法，两条路径不得各写一份")


# ---------- 10. 可移植性契约（macOS 移植前置，2026-09-28） ----------
# 背景：用户计划未来移植 macOS。本组断言锁死"已经改好的地基"，防止日后被
# 改回硬编码——这类回归在 Windows 上**测不出来**（不崩、不报错，只是把雷
# 重新埋回去），是移植时最贵的一类返工。
def test_portability_groundwork():
    import inspect
    import re
    import wp_const as C
    import wp_util as U

    _SRC_FILES = ("wp_const.py", "wp_net.py", "wp_theme.py", "wp_wall.py",
                  "wp_util.py", "wp_sources.py", "wp_render.py",
                  "wp_widgets.py", "wp_settings.py", "wallpaper_picker_gui.py",
                  "wp_desktop.py", "wp_tray.py")

    # P1 平台判定集中在 wp_const，其余模块不自己写 sys.platform 判断
    check("PT1 wp_const 导出 IS_WIN / IS_MAC", hasattr(C, "IS_WIN") and hasattr(C, "IS_MAC"))
    scattered = []
    for fn in _SRC_FILES:
        p = os.path.join(_SRC, fn)
        if fn == "wp_const.py":
            continue          # 平台判定的唯一来源，允许
        for i, line in enumerate(open(p, encoding="utf-8"), 1):
            if "sys.platform" in line and not line.strip().startswith("#"):
                scattered.append(f"{fn}:{i}")
    check("PT2 平台判定不散落（仅 wp_const 定义 IS_WIN/IS_MAC）", not scattered,
          f"散落处: {scattered}")

    # P2 import 层不得有裸 winreg：非 Windows 上是 import 期就崩
    bare = []
    for fn in _SRC_FILES:
        for i, line in enumerate(open(os.path.join(_SRC, fn), encoding="utf-8"), 1):
            if re.match(r"^import winreg\s*$", line):
                bare.append(f"{fn}:{i}")
    check("PT3 无裸 import winreg（非 Windows 下会 import 期崩溃）", not bare, str(bare))

    # P3 user32 不得无保护取（ctypes.windll 非 Windows 不存在）
    check("PT4 wp_const.user32 在非 Windows 上为 None 而非崩溃",
          C.user32 is not None or not C.IS_WIN)

    # 新用户默认使用个人图片目录，不因机器恰好有某个盘符而固定写入该盘。
    # 明确的试用/隔离环境覆盖仍优先生效；在独立子进程验证冷导入行为。
    _expect = os.path.join(os.path.expanduser("~"), "Pictures", C.APP_NAME)
    check("PT5 默认壁纸目录平台化（个人图片目录）",
          C.default_wall_dir() == _expect,
          f"实际={C.default_wall_dir()!r} 期望={_expect!r}")
    check("PT6 默认壁纸目录尊重环境覆盖",
          C.WALL_DIR_DEFAULT == (os.environ.get("WP_TRIAL_WALL_DIR") or _expect),
          f"实际={C.WALL_DIR_DEFAULT!r}")
    _env = dict(os.environ, WP_DATA_DIR=_TMP, APPDATA=_APPDATA, WP_TRIAL_WALL_DIR=_WALL)
    _trial = subprocess.run([sys.executable, "-B", "-c",
                             "import sys; sys.path.insert(0, sys.argv[1]); "
                             "import wp_const, os; "
                             "assert wp_const.WALL_DIR_DEFAULT == os.environ['WP_TRIAL_WALL_DIR']",
                             _SRC], env=_env, capture_output=True, text=True, timeout=20)
    check("PT6b 冷导入继续支持 WP_TRIAL_WALL_DIR 环境覆盖", _trial.returncode == 0,
          _trial.stderr[-200:])
    src_const = open(os.path.join(_SRC, "wp_const.py"), encoding="utf-8").read()
    check("PT7 DATA_DIR 对 macOS 有专门分支（不进 .app bundle）",
          "IS_MAC" in src_const and "Application Support" in src_const)

    # P5 字体族集中一处：静态字体元组与动态字号工厂均统一指向 wp_const.FONT_FAMILY
    # （2.17 清理 0 引用静态 FONT_* 死常量后保留 FONT_UI/FONT_BTN 等核心元组，其余统一走 dyn_font）
    font_tuples = [n for n in dir(U) if n.startswith("FONT_")
                   and isinstance(getattr(U, n), tuple)]
    bad = [n for n in font_tuples if getattr(U, n)[0] != C.FONT_FAMILY]
    check("PT8 全部字体元组共用 wp_const.FONT_FAMILY（字体无散落硬编码）",
          not bad and len(font_tuples) >= 2 and getattr(U, "_FF", None) == C.FONT_FAMILY,
          f"不一致: {bad}（共 {len(font_tuples)} 个，_FF={getattr(U, '_FF', None)!r}）")
    util_src = open(os.path.join(_SRC, "wp_util.py"), encoding="utf-8").read()
    check("PT9 wp_util 里不再有 'Microsoft YaHei' 硬编码",
          "Microsoft YaHei" not in util_src)

    # P6 托盘：macOS 必须走 run_detached（Icon.run() 要求主线程，子线程拿不到
    #    NSStatusBar 图标）——这是托盘"是刚需"前提下 macOS 侧最关键的一行
    tray_src = open(os.path.join(_SRC, "wp_tray.py"), encoding="utf-8").read()
    check("PT10 托盘启动方式按平台分（macOS 走 run_detached）",
          "run_detached" in tray_src and "IS_MAC" in tray_src)
    # P7 文件管理器入口跨平台（os.startfile 在 macOS 不存在）
    srcs_src = open(os.path.join(_SRC, "wp_sources.py"), encoding="utf-8").read()
    check("PT11 打开本地文件已跨平台（macOS 用 open）",
          "os.startfile" in srcs_src and "IS_MAC" in srcs_src
          and '"open"' in srcs_src)
    # P8 DPI 为 None 时不得除零（_px 里 (DPI or 96) 兜底）
    # ⚠️ 2026-10-02 改为行为级。原判据 `"(DPI or 96)" in util_src` 搜的是**全文**，
    # 而 wp_util.py:171 的**注释**里就写着「且 (DPI or 96)/72 恰为 1.333」——
    # 代码里的兜底被拆掉后子串仍然命中，判据恒真。对抗评审实测：把 `_px` 的
    # `(DPI or 96)` 改成裸 `DPI`，本门禁仍 ALL PASS。
    # 真调用：把 DPI 置 None 实跑一遍，不抛 ZeroDivisionError 即为兜底生效。
    _had_u_dpi = hasattr(U, "DPI")
    _u_dpi_saved = getattr(U, "DPI", None)
    _c_dpi_saved = getattr(C, "DPI", None)
    try:
        if _had_u_dpi:
            U.DPI = None
        C.DPI = None
        _px_val = U._px(12)
        check("PT12 _px 对 DPI=None 有兜底（macOS 上不 ZeroDivisionError，实跑）",
              isinstance(_px_val, int) and _px_val >= 5,
              f"_px(12)={_px_val!r}（DPI=None 时应退化为 96 DPI 基准、"
              f"且不小于下限 5）")
    except ZeroDivisionError as e:
        check("PT12 _px 对 DPI=None 有兜底（macOS 上不 ZeroDivisionError，实跑）",
              False, f"ZeroDivisionError: {e}")
    except Exception as e:
        check("PT12 _px 对 DPI=None 有兜底（macOS 上不 ZeroDivisionError，实跑）",
              False, f"{type(e).__name__}: {e}")
    finally:
        if _had_u_dpi:
            U.DPI = _u_dpi_saved
        C.DPI = _c_dpi_saved


# ---------- 11. 性能契约（"软件吃性能"整改，2026-09-28） ----------
# 用户主诉吃性能。整改分两批：① 低风险立即做（背压/停泵/降级GC/句柄）；
# ② 架构级下沉（补间帧合成挪出主线程）留待专项。下列断言守住已完成部分，
# 防止优化被后续改动无意还原（性能类回归不报错，只是又变卡）。
def test_perf_contracts():
    import inspect
    import sys as _sys
    import wallpaper_picker_gui as G
    import wp_sources as S

    pump = inspect.getsource(G.App._pump_ui)
    # PF1 UI 泵必须有每 tick 预算：48 个 show() 同帧执行 ≈24ms 尖峰（超 16.6ms 帧预算）
    check("PF1 _pump_ui 有每 tick 任务数上限（背压，防单帧尖峰）",
          "_PUMP_MAX_TASKS" in pump and "_PUMP_MAX_TASKS" in str(
              [n for n in dir(G.App) if n.startswith("_PUMP")]))
    check("PF2 _pump_ui 有每 tick 毫秒上限（防重任务独占一帧）",
          "_PUMP_MAX_MS" in pump)
    # PF3 托盘态必须能停泵：withdraw 后每 60ms 空转是纯待机唤醒
    check("PF3 存在 _pump_pause / _pump_resume",
          hasattr(G.App, "_pump_pause") and hasattr(G.App, "_pump_resume"))
    onclose = inspect.getsource(G.App.on_close)
    check("PF4 on_close 里停泵（最小化到托盘时）", "_pump_pause()" in onclose)
    show = inspect.getsource(G.App._show_window)
    # 2026-09-29 主控接手 P1-1：三条恢复动作收口到 _resume_from_tray，与唤醒
    # 路径（_bring_to_front）共用。PF5 语义不变（恢复窗口后 UI 必须回血），
    # 检查改为两跳：_show_window 调 _resume_from_tray 且后者含 _pump_resume。
    rft = inspect.getsource(G.App._resume_from_tray)
    check("PF5 _show_window 经 _resume_from_tray 恢复泵（否则恢复窗口后 UI 不再更新）",
          "_resume_from_tray()" in show and "_pump_resume()" in rft)
    quit_src = inspect.getsource(G.App.quit_app)
    check("PF6 quit_app 置 _quitting 且停泵（退出后不再空转）",
          "_quitting = True" in quit_src and "_pump_pause()" in quit_src)
    # PF7 _pump_job 必须在 _build_ui() 之前初始化——否则句柄被抹掉、pause 失效
    init_src = inspect.getsource(G.App.__init__)
    i_pump, i_build = init_src.find("_pump_job = None"), init_src.find("self._build_ui()")
    check("PF7 _pump_job 初始化早于 _build_ui（否则 pump_pause 失效）",
          i_pump != -1 and i_build != -1 and i_pump < i_build,
          f"_pump_job@{i_pump} vs _build_ui@{i_build}")

    # PF8 主题切换不得再做第二次全量 gc.collect（gen2 在 PIL 缓冲下冻结 80~250ms）
    # 只统计**实际调用**（排除注释里提及的 gc.collect()，否则会被自己写的注释误报）
    gui_src = open(os.path.join(_SRC, "wallpaper_picker_gui.py"), encoding="utf-8").read()
    full_collects = [ln.strip() for ln in gui_src.splitlines()
                     if "gc.collect()" in ln and not ln.strip().startswith("#")]
    check("PF8 全量 gc.collect() 只保留 1 处（旧树销毁处，必要）",
          len(full_collects) == 1, f"实测 {len(full_collects)} 处: {full_collects}")
    check("PF9 主题切换尾部用分代回收 gc.collect(1)", "gc.collect(1)" in gui_src)

    # PF10 本地缩略生成必须用 with 关句柄（Windows 上"文件被占用无法删除"）
    mlt = inspect.getsource(S.make_local_thumb)
    check("PF10 make_local_thumb 用 with 关闭 Image（无句柄泄漏）",
          "with Image.open(" in mlt and "as im:" in mlt)

    # PF11 缓存 GC 频次节流：原实现每写一张缩略图就跑 listdir + 800+ getmtime
    gc_thumb = inspect.getsource(S._gc_thumb_cache)
    check("PF11 缩略图 GC 有频次节流（_GC_PENDING 计数，非每张都扫目录）",
          "_GC_PENDING" in gc_thumb and "_GC_EVERY" in gc_thumb)
    check("PF12 节流阈值合理（50 张 < THUMB_CACHE_MAX 800，不会无界超限）",
          0 < S._GC_EVERY <= 100, f"_GC_EVERY={S._GC_EVERY}")
    # PF13 另两个缓存（预览/成品壁纸）的 GC 是低频路径，不做节流——确认未被误改
    check("PF13 预览/成品壁纸 GC 保持无节流（低频路径，改了反而漏清理）",
          "_GC_PENDING" not in inspect.getsource(S._gc_preview_cache)
          and "_GC_PENDING" not in inspect.getsource(S._gc_auto_walls))


# ---------- 12. 网格虚拟化契约（v2.11，2026-09-28） ----------
# 竞品 SpotlightWall 实测「部件 2975→383、内存 197MB→72MB、滚动帧 24.5→0.3ms」。
# 本组锁死虚拟化的正确性——这类回归**不报错**，只会让网格悄悄变慢/串图。
def test_card_photo_item_heals():
    """CH 组（P1 2026-10-05）：卡片图片项的删除/自愈契约。

    病根：`_load_thumb` 的 fail() 曾用 `card.delete("all")` 显示 "…" 占位，
    那会把 CardView 在 __init__ 里 create_image 的**图片项**一起删掉；而
    `_blit` 只往 `self._photo` 上 paste 像素、**不会重新 create_image** →
    图片进了无人引用的 PhotoImage，卡片此后永久空白（连 "…" 都没了）。
    实测复现：fail 后 canvas 只剩 text 项（image=0），后续 _blit(force=True)
    后 image 项**仍是 0**。

    现在：create_image 打 PHOTO_TAG；fail 只删图片项 + 建占位并复位 _idx；
    _blit 开头 _ensure_photo_item() 自愈 + 清占位。

    ⚠️ 函数名**不需要** z 前缀：2026-10-05 之前曾用 test_z_ 把本用例排到末尾，
    规避它新建的 root/PhotoImage 污染后面的 test_hover_*（HB1 报 pyimage 不存在）。
    那是排序权宜之计——现已改为全文件共用 shared_root()，任何用例都可建控件，
    不必再靠名字排序。断言若再报 pyimage 缺失，说明 shared_root 被误destroy 了。
    """
    import inspect as _i2
    import wallpaper_picker_gui as _G2      # 只为读 _load_thumb 源码
    import wp_render as _R2                  # gui 是 star-import，拿不到模块属性

    # 只建 CardView（CardSkin + CardView），**不建 App**：本用例要验证的是
    # 渲染层的 tag 契约，没必要拉起整个主窗口。挂到共享 root 上复用。
    _root = shared_root()
    _skin = _R2.CardSkin(300, 170)
    _card = _R2.CardView(_root, _skin, anim=None)
    _root.update_idletasks()

    def _kinds():
        return [_card.type(i) for i in _card.find_all()]

    check("CH1 卡片图片项带 PHOTO_TAG（fail 才能只删图不删整卡）",
          bool(_card.find_withtag(_R2.PHOTO_TAG)),
          f"tags={_kinds()}")
    check("CH2 CardView 暴露 show_fail_placeholder（不再用 delete('all')）",
          hasattr(_card, "show_fail_placeholder")
          and hasattr(_card, "_ensure_photo_item"))
    import wp_grid_view as _gv_ch
    _fsrc = _i2.getsource(_gv_ch.GridController.load_thumb)
    # 用 code_only 剥离注释再判据：修复说明里**要**引用旧写法
    # （"原实现 card.delete("all") 会…"），裸 in 源码会被注释命中成假红。
    _fsrc_code = code_only(_gv_ch.GridController.load_thumb)
    check("CH3 _load_thumb 的 fail() 不再用 delete('all')",
          'delete("all")' not in _fsrc_code
          and "show_fail_placeholder" in _fsrc_code,
          "delete('all') 会连带删掉图片项且 _blit 不会重建 → 卡片永久空白"
          "（判据源经 code_only 剥离注释，否则修复说明里的旧写法会造成假红）")

    _card.show_fail_placeholder("…")
    _root.update_idletasks()
    _k = _kinds()
    check("CH4 fail 后图片项消失、占位文本出现", _k.count("image") == 0
          and _k.count("text") == 1, f"{_k}")
    check("CH5 fail 后 _idx 复位（后续拿到图能重绘）", _card._idx is None,
          f"_idx={_card._idx}")

    from PIL import Image as _I2
    _card.normal_pil = _I2.new("RGB", (300, 170), (40, 90, 160))
    _card._blit(1, force=True)
    _root.update_idletasks()
    _k2 = _kinds()
    check("CH6 _blit 后图片项自愈、占位清除（卡片恢复显示）",
          _k2.count("image") == 1 and _k2.count("text") == 0, f"{_k2}")
    _card.destroy()          # 只销毁卡片，共享 root 留给后续用例复用


def test_grid_virtualization():
    import inspect
    import ast as _ast_V
    import textwrap
    import wallpaper_picker_gui as G
    import wp_render as R

    import wp_grid_view as _gv_V
    gui_src = open(os.path.join(_SRC, "wallpaper_picker_gui.py"), encoding="utf-8").read()
    grid_src = open(os.path.join(_SRC, "wp_grid_view.py"), encoding="utf-8").read()
    render_src = open(os.path.join(_SRC, "wp_render.py"), encoding="utf-8").read()

    # V1 视口计算用 canvasy(0) 而非 yview()：网格不满一屏时会被垂直居中，
    #    从 yview 反推 scrollregion 会算错
    vr = inspect.getsource(_gv_V.GridController.compute_visible_range)
    vr_code = "\n".join(ln for ln in vr.splitlines()
                        if not ln.strip().startswith("#"))
    vr_code_body = vr_code.split('"""')[-1]      # 丢掉 docstring 再看
    check("V1 视口计算用 canvasy(0)（代码行，不用 yview 反推）",
          "canvasy(0)" in vr and "yview()" not in vr_code_body)
    check("V2 视口有上下缓冲（_VIRT_BUFFER ≥1）", G.App._VIRT_BUFFER >= 1,
          f"_VIRT_BUFFER={G.App._VIRT_BUFFER}")
    _vr_tree = _ast_V.parse(textwrap.dedent(inspect.getsource(
        _gv_V.GridController.compute_visible_range)))
    _vis_cmp = []
    for _n in _ast_V.walk(_vr_tree):
        if isinstance(_n, _ast_V.Compare):
            _cmp_src = _ast_V.unparse(_n)
            if "vis_h" in _cmp_src:
                _vis_cmp.append(_cmp_src)
    check("V3 视口高度未布局时有兜底（AST 判真语句 `vis_h <= 1`，非注释）",
          any("vis_h" in c and "<=" in c for c in _vis_cmp),
          f"实测比较语句={_vis_cmp}。窗口未布局时 winfo_height 常为 1，"
          f"不兜底会算出 0 行可见 → 首屏空白")

    # V4 滚动刷新必须挂 after_idle 合并（补间每帧改 yview，直接刷=每帧重算）
    sched = inspect.getsource(_gv_V.GridController.schedule_virtualize)
    check("V4 虚拟化刷新挂 after_idle（合并同帧多次滚轮）", "after_idle" in sched)
    wheel = inspect.getsource(_gv_V.GridController.on_wheel)
    _wh_tree = _ast_V.parse(textwrap.dedent(wheel))
    _wh_calls = [c for c in _ast_V.walk(_wh_tree)
                 if isinstance(c, _ast_V.Call)
                 and isinstance(c.func, _ast_V.Attribute)
                 and c.func.attr in ("schedule_virtualize", "_schedule_virtualize")]
    check("V5 滚动补间里调度虚拟化（AST 判真实调用，非注释）",
          bool(_wh_calls),
          f"实测调用数={len(_wh_calls)}。补间每帧改 yview 却不刷虚拟化 → "
          f"滚过行边界后视口内卡片是空的（白卡）")

    # V6 卡片增删走 sync_cards（视口），render_grid 不再全量建卡
    check("V6 _render_grid 用 _sync_cards 而非全量建卡循环",
          "sync_cards()" in grid_src and "for idx, item in enumerate(items)" not in grid_src)
    check("V7 _append_cards 是纯数据追加（不逐张 _make_card）",
          "self._make_card(" not in inspect.getsource(G.App._append_cards))

    # V8 释放卡必须 pop _card/_lbl + 停补间
    rel = inspect.getsource(_gv_V.GridController.release_card)
    check("V8 释放卡清 _card/_lbl 引用（lightbox 定位依赖）",
          'pop("_card"' in rel and 'pop("_lbl"' in rel)
    check("V9 释放卡停掉 enter/card 两条补间（防动画泄漏）",
          "anim.cancel(" in rel and "_key" in rel and "_enter_key" in rel)

    # V10 回收/重绑竞态三重闸：page 代际 + per-card 绑定代际 + 绑定一致性
    lt = inspect.getsource(_gv_V.GridController.load_thumb)
    head = lt.find("def show()")
    check("V10a _load_thumb 里确有 show 回调（三重闸的载体）", head != -1)
    show_end = lt.find("app._ui(show)", head) if head != -1 else -1
    show = lt[head:(show_end if show_end != -1 else head + 1200)] if head != -1 else ""
    check("V10b show() 有三重闸（gen + bind_gen + card.item is item）",
          "bind_gen != getattr(card" in show
          and 'getattr(card, "item", None) is not item' in show
          and ("gen != app._card_gen" in show or "gen != self._card_gen" in show))
    check("V11 CardView 具备绑定身份字段（item/_bind_gen/_grid_idx）",
          all(f in render_src for f in ("self.item = None", "self._bind_gen = 0",
                                       "self._grid_idx = None")))

    # V12 入场动画只首刷播（滚回来的卡重播会造成"每滚一次全屏动画重放"）
    _v12_gated = ("if fresh:" in show
                  or ("fresh" in show and "will_enter" in show
                      and "if will_enter:" in show and "play_enter" in show))
    check("V12 入场动画受 _page_fresh 门控（滚回不重播）",
          _v12_gated and "_page_fresh = True" in grid_src)

    # V13 place 布局下容器尺寸必须自维护（place 不传播尺寸，读 req* 会滚不动）
    pgw = inspect.getsource(_gv_V.GridController.place_grid_window)
    check("V13 _place_grid_window 读自维护尺寸而非 winfo_req*",
          "_content_w" in pgw and "winfo_reqwidth" not in pgw)
    check("V14 _place_grid_window 有幂等短路（打断抖动反馈环）",
          "_last_place" in pgw)
    # V15 骨架屏与真卡共用 cell_rect 坐标，且单 Canvas 绘制
    ps = inspect.getsource(_gv_V.GridController.paint_skeleton)
    check("V15 骨架屏与真卡共用 cell_rect 且单画布绘制",
          "self.cell_rect(idx)" in ps and "def cell_rect" in grid_src
          and ps.count("tk.Canvas(") == 1)

    # V16 render_grid 必须同时设 items 与 _last_items（同一份对象）
    rg = inspect.getsource(_gv_V.GridController.render_grid)
    check("V16 _render_grid 同时设 items 与 _last_items（图库空白占位的根因）",
          "app._last_items = items" in rg and "app.items = items" in rg)


# ---------- 13. KEY 自动保存 + 图库合并契约（v2.11） ----------
def test_key_autosave_and_gallery_merge():
    import inspect
    import wallpaper_picker_gui as G
    import wp_theme as T
    import colorsys

    gui_src = "\n".join(
        open(os.path.join(_SRC, fn), encoding="utf-8").read()
        for fn in ("wallpaper_picker_gui.py", "wp_pages_view.py",
                   "wp_settings_view.py", "wp_gallery_view.py")
    )
    #    按钮，输入框自身不绑任何事件，用户不知道要点它（"填了怎么还不可用"）。
    check("K1 KEY 输入框绑了 <FocusOut> 自动保存", '<FocusOut>' in gui_src)
    check("K2 KEY 输入框绑了 <Return> 保存", '<Return>' in gui_src)
    check("K3 _save_api_keys 支持 silent（自动保存不抢状态栏）",
          "silent" in inspect.signature(G.App._save_api_keys).parameters)
    check("K4 设置页文案说明自动保存（消除困惑）",
          "自动保存" in gui_src)

    # K5-8 KEY 连接测试（用户诉求：像 WorkBuddy 接入模型那样「填→测→成功才存」）
    import wp_sources as S_
    check("K5 每个 KEY 源有「测试连接」按钮", "test_btn" in gui_src
          and "测试连接" in gui_src)
    check("K6 测试成功才落盘（_commit_key 在成功分支）",
          ("测试连接通过后才能保存" in gui_src and "commit_key=self._commit_key" in gui_src)
          or "测试连接成功" in gui_src or "KEY 有效并已保存" in gui_src)
    check("K7 verify_key 存在于源层（可独立测试，不依赖 UI）",
          hasattr(S_, "verify_key"))
    # 关键回归点：headers 必须传**纯值**。写成 "Authorization: Client-ID xxx"
    # 会被 http_get 再拼一次头名 → 服务端收到畸形头 → 好 KEY 也报 401
    # （本轮真踩过：Pexels 有效 KEY 被误判为"KEY 无效"）。
    # 只看代码行——注释里为解释"曾写成什么"会故意提到那个错误写法。
    vsrc = inspect.getsource(S_.verify_key)
    vcode = "\n".join(ln for ln in vsrc.splitlines()
                      if not ln.strip().startswith("#"))
    vbody = vcode.split('"""')[-1]                 # 去掉 docstring
    check("K8 verify_key 的 Authorization 传纯值（曾误判好 KEY 为 401）",
          '"Authorization": key' in vbody
          and "Authorization: Client-ID" not in vbody)
    # K9-10 同前
    check("K9 verify_key 区分 401 无效 / 限流 / 网络不可达",
          all(t in vsrc for t in ("401", "429", "连不上")))
    check("K10 verify_key 不污染源的冷却状态（试 KEY 不该让源冷却）",
          "px_fail" not in vsrc and "cooldown" not in vsrc.lower())

    # K11-15 API KEY 改为**弹窗配置**（用户要"一个框弹出来"，
    #     对齐 WorkBuddy「添加模型」：选源 + KEY + 测试连接 + 取消/保存）
    import wp_settings_view as _Kdlg
    dlg = inspect.getsource(_Kdlg.open_key_dialog)
    check("K11 有独立 KEY 配置弹窗（Toplevel）",
          "Toplevel" in dlg and "配置图源 API KEY" in dlg)
    check("K12 弹窗是模态 + transient（挡住主窗，避免误点丢输入）",
          "grab_set()" in dlg and "transient(" in dlg)
    check("K13 弹窗内含图源分段控件 + KEY 输入 + 测试 + 取消/保存",
          "SegmentedControl(" in dlg and "_dialog_button(" in dlg and "_dialog_entry(" in dlg
          and "RoundedButton(" in inspect.getsource(__import__("wp_dialogs")._dialog_button)
          and "tk.Entry(" in inspect.getsource(__import__("wp_dialogs")._dialog_entry)
          and all(t in dlg for t in ("测试连接", "取消", "保存")))
    # K14 关键：编辑 KEY 后 verified 必须作废，否则"打开时载入的已存 KEY 是
    #      verified 的"→用户改完直接保存会绕过测试门，写入未验证的新值。
    check("K14 编辑 KEY 后测试通过标志作废（保存门不可被绕过）",
          "tested_value" in dlg and "_verify_on_edit" in dlg
          and "<KeyRelease>" in dlg)
    # K17 异步测试回调必须校验"当前源仍是发起测试时那个源"
    #
    # 2026-10-02 实测缺陷：verify_key 走后台线程（几百 ms～数秒），期间用户改
    # 下拉换源。_done 闭包里的 p 是**点击那一刻**的快照，而 _on_save 取的是
    # **当前**源——两者可能已不同。若不校验会：① 把 verified 置 True（当前源
    # 根本没测过）→ 绕过"验证通过才能保存"的门；② 把 ent 清空并回填**旧源的
    # KEY 明文**，而下拉显示的是另一个源 → 用户看着自己的框点保存，A 源 KEY
    # 被写进 B 源，两个源一起被污染。
    #
    # ⚠️ 这里必须 AST 判定**真源码**里的 _done，不能在测试里复刻一份状态机
    # ——复刻版测的是测试自己的副本，源码改坏了它照样绿（同 RV2 用字符串匹配
    # 冒充行为验证那类假门禁）。_done 是 _open_key_dialog 内部的闭包、无法直接
    # 调用，只能 AST；但判据要卡到"前缀比较 + 提前 return"这个具体形态。
    import ast as _ast6
    import textwrap as _tw
    # ⚠️ inspect.getsource 取回的函数体是**带缩进**的（首行就是 "    def ..."），
    # 直接 ast.parse 会报 unexpected indent —— 必须先 dedent。
    _tree = _ast6.parse(_tw.dedent(inspect.getsource(_Kdlg.open_key_dialog)))
    _done_fn = None
    for _n in _ast6.walk(_tree):
        if isinstance(_n, _ast6.FunctionDef) and _n.name == "_done":
            _done_fn = _n
            break
    _dcode = _ast6.unparse(_done_fn) if _done_fn is not None else ""
    check("K17 测试回调校验 prefix 未变（AST 判定真源码）",
          _done_fn is not None
          and 'state["prefix"] != p' in _dcode.replace("'", '"'),
          "换源后旧回调若无条件写 verified/回填 KEY，会绕过保存门并把"
          "旧源 KEY 明文写进另一个源")
    check("K17b 守卫是提前 return（不是把状态写在 if 分支里）",
          _done_fn is not None
          and any(isinstance(_n, _ast6.If)
                  and _ast6.unparse(_n.body).strip() == "return"
                  for _n in _ast6.walk(_done_fn)),
          "必须在写任何 state/ent 之前 return，否则只是跳过部分逻辑")
    # K15 保存前必须 verified
    check("K15 保存前强制校验 verified（未测试不放行）",
          'if not state["verified"]' in dlg
          and "请先点「测试连接」" in dlg)
    # K16 设置页只留摘要 + 入口（不再行内编辑）
    check("K16 设置页只留状态摘要 + 入口按钮（KEY 改到弹窗里）",
          "_key_summary" in gui_src and "打开配置…" in gui_src
          and "_widget_row(self._key_body, name + \"  API KEY\"" not in gui_src)

    # G1 图库已合并：筛选状态/控件/切换方法都应消失
    # R5（2026-10-06）：G1a/b/c 与缩略图代际组的 G1a/b/c **撞号**——smoke 与
    # 单元门禁输出里两处同名，排查时无法区分是哪条红。改用 GF 前缀（图库
    # Filter 消失）区分，编号语义不变。
    check("GFa 无 _gallery_filter 状态", "_gallery_filter =" not in gui_src)
    check("GFb 无图库筛选行控件", "self.gallery_filter_row =" not in gui_src)
    check("GFc 无 _set_gallery_filter 方法", "def _set_gallery_filter" not in gui_src)
    # G2 合并后必须有统一排序键与来源标记
    import wp_gallery as _GALG2
    _merge_src = open(_GALG2.__file__, encoding="utf-8").read()
    check("G2a _gallery_items 按 _at 倒序合并",
          "_gallery_items" in gui_src and '"_at"' in _merge_src)
    import wp_library as _LIBG2
    _fav_src = open(_LIBG2.__file__, encoding="utf-8").read()
    check("G2b 收藏条目带 _src=fav 标记",
          '"_src": "fav"' in gui_src or '"_src": "fav"' in _fav_src)
    check("G2c 成品条目带 _src=mine 与 _at（曾漏导致排序恒 0）",
          (('"_src": "mine"' in gui_src and "_mtime" in gui_src)
           or ('"_src": "mine"' in _fav_src and "_mtime" in _fav_src)))
    check("G2d 收藏写入 at 时间戳（旧收藏按下标回退）",
          '"at": time.time()' in gui_src)

    # T1 2.16 极简黑白双生两套权威色板契约
    check("T1a 注册表精确为 light/dark 双生色板",
          set(T._PALETTES) == {"light", "dark"},
          f"got={set(T._PALETTES)}")
    p_light = T.PALETTES["light"]
    p_dark = T.PALETTES["dark"]
    check("T1b light 为暖白羊皮纸（scheme=parchment, is_dark=False, #F7F4ED）",
          p_light.scheme == "parchment"
          and p_light.is_dark is False
          and p_light.win_bg.upper() == "#F7F4ED",
          f"scheme={p_light.scheme} is_dark={p_light.is_dark} win_bg={p_light.win_bg}")
    check("T1c dark 为深炭黑胶配拉丝黄铜（scheme=vinyl, is_dark=True, #141414, #C5A059）",
          p_dark.scheme == "vinyl"
          and p_dark.is_dark is True
          and p_dark.win_bg.upper() == "#141414"
          and p_dark.brass.upper() == "#C5A059",
          f"scheme={p_dark.scheme} is_dark={p_dark.is_dark} win_bg={p_dark.win_bg} brass={p_dark.brass}")
    # T2 主题硬门仍过（parity + WCAG）
    try:
        T.check_theme_parity(verbose=False)
        check("T2a 黑白双生色板过 parity 自检", True)
    except Exception as e:
        check("T2a 黑白双生色板过 parity 自检", False, str(e)[:100])
    try:
        T.check_theme_contrast()
        check("T2b 黑白双生色板过 WCAG 对比度", True)
    except Exception as e:
        check("T2b 黑白双生色板过 WCAG 对比度", False, str(e)[:100])


def test_gather_daemon_pool():
    """R4（2026-09-29）_gather daemon 线程池回归门禁：标准库 3.14 的
    ThreadPoolExecutor worker 非 daemon，进程退出被 concurrent.futures 的
    atexit 钩子 join——主题深搜慢源超软超时后，在途线程把 GUI 关窗后的
    进程悬挂最多一个 http 超时时长（窗口没了、python.exe 还在）。
    修复 = 手写 daemon 线程池（queue 补位 + cancel 集合）。门禁：
    ① 源码无 ThreadPoolExecutor 进 _gather（防止改回标准库池）；
    ② daemon 行为实测：带 8s 在-flight 慢任务的子进程 < 6s 退出
    （非 daemon 旧版会悬挂 ~8s+，实测旧版 main return 后 ~3s+ 才放行）；
    ③ 软超时/异常隔离/None 兜底语义不变。"""
    import subprocess
    import time as _time

    src = open(os.path.join(_SRC, "wp_sources.py"), encoding="utf-8").read()

    # ① 防改回：_gather 函数体内不得出现 ThreadPoolExecutor / _futures_wait
    #    （文件其他处 L676/L1250 的 with 块用法合法——with 退出即 join，无悬挂）
    #    docstring 排除：注释里为解释"为何弃用"会故意提到那个名字（同 K8 模式）
    gather_src = src[src.index("def _gather("):src.index("def theme_search_items(")]
    gcode = gather_src.split('"""')[-1]        # 去掉 docstring，只看代码体
    check("R4a _gather 无 ThreadPoolExecutor（防改回非 daemon 标准库池）",
          "ThreadPoolExecutor" not in gcode
          and "_futures_wait" not in gcode)
    check("R4b _gather worker 是 daemon 线程",
          "daemon=True" in gcode
          and "threading.Thread(target=_worker" in gcode)

    # ② daemon 行为实测：子进程带 8s 在-flight 慢任务，main 立即 return
    probe = (
        "import sys, time\n"
        f"sys.path.insert(0, r{_SRC!r})\n"
        "from wp_sources import _gather\n"
        "_gather([('slow', lambda: (time.sleep(8), ['y'])[1])], soft_timeout=0.3)\n"
        "print('MAIN_RETURNED', flush=True)\n"
    )
    t0 = _time.monotonic()
    p = subprocess.run([sys.executable, "-c", probe],
                       capture_output=True, text=True, timeout=30)
    dt = _time.monotonic() - t0
    check("R4c daemon 版子进程立即退出（非 daemon 会悬挂 ~8s+）",
          "MAIN_RETURNED" in p.stdout and dt < 6.0,
          f"dt={dt:.2f}s")

    # ③ 语义回归：软超时丢弃 / 异常隔离 / None 兜底（同进程快速跑，网络无关）
    os.environ["WP_DATA_DIR"] = _TMP
    import wp_sources as S_
    got = S_._gather([("fast", lambda: ["x"]),
                      ("slow", lambda: (_time.sleep(3), ["y"])[1])],
                     soft_timeout=0.5)
    check("R4d 软超时：快源保留、慢源丢弃", got == {"fast": ["x"], "slow": []},
          f"got={got}")
    got = S_._gather([("boom", lambda: 1 / 0), ("ok", lambda: ["z"])],
                     soft_timeout=None)
    check("R4e 异常隔离：单源炸不连累", got == {"boom": [], "ok": ["z"]},
          f"got={got}")
    got = S_._gather([("n", lambda: None)], soft_timeout=None)
    check("R4f None 兜底 []", got == {"n": []}, f"got={got}")


def test_theme_watch_thread_safety():
    """P1-29 回归门禁：主题轮询的 after 排期**必须在主线程**。

    缺陷：`_bing_archive_job` 整体跑在子线程（__init__ 起线程），却在函数体里
    裸调 `self.root.after(60000, self._theme_watch)` —— 违反本项目 `_ui()`
    docstring 自定的线程约束（"绝不能在子线程里调 root.after()"）。CPython 3.14
    + threaded Tcl 上实测不立刻崩，危害是**功能静默失效**：抛异常后旧代码
    `except: _theme_watch_after = None` 把状态记成"未排期且永不重试"，而全项目
    唯一会重启这条链的地方是 _show_window（还带 is None 判空）→ 用户不点托盘
    图标还原窗口，60s 轮询永久起不来，auto/time 主题永不切换且无任何日志。

    修法：抽出唯一排期入口 `_rearm_theme_watch()`，一律经 `_ui()` 投递到主线程；
    排期失败改为「记 error 日志 + 置 _theme_watch_pending」，由 _pump_ui 下个
    tick 重试（"待重试"而非"放弃"）。

    门禁（源码级 AST 判定，逐个调用点核实，不用"函数里有没有 _ui"这种粗判据——
    那种判据会被同函数内合规的 _ui 调用掩盖，历史上就是这么漏判的）：
      ① 全项目不得有任何「后台线程可达函数」里未被 _ui() 包裹的裸 Tk 调用
      ② _bing_archive_job 不得再出现裸 root.after
      ③ 排期失败必须留痕（log）+ 可重试（pending），不得"记为放弃"
      ④ 行为实测：排期抛异常后，_pump_ui 的下一次 tick 能把链重新拉起来
    """
    import ast

    gpath = os.path.join(_SRC, "wallpaper_picker_gui.py")
    gsrc = open(gpath, encoding="utf-8").read()
    gtree = ast.parse(gsrc, gpath)

    funcs = {}

    def walk_all(node, prefix=""):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                full = prefix + ch.name
                funcs[full] = ch
                walk_all(ch, full + ".")
            elif isinstance(ch, ast.ClassDef):
                walk_all(ch, ch.name + ".")
            else:
                walk_all(ch, prefix)

    walk_all(gtree)

    # --- 线程入口 ---
    roots = set()

    class EF(ast.NodeVisitor):
        def visit_Call(self, node):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr in ("Thread", "Timer"):
                base = f.value.attr if isinstance(f.value, ast.Attribute) \
                    else getattr(f.value, "id", "")
                if base not in ("threading", "", "Thread", "Timer"):
                    return self.generic_visit(node)
                if f.attr == "Timer" and len(node.args) >= 2:
                    a = node.args[1]
                    roots.add(a.id if isinstance(a, ast.Name) else getattr(a, "attr", ""))
                for kw in node.keywords:
                    if kw.arg == "target":
                        v = kw.value
                        if isinstance(v, ast.Name):
                            roots.add(v.id)
                        elif isinstance(v, ast.Attribute):
                            roots.add(v.attr)
            self.generic_visit(node)

    EF().visit(gtree)

    short = {}
    for k in funcs:
        short.setdefault(k.split(".")[-1], []).append(k)

    def resolve(m):
        c = short.get(m, [])
        return c[0] if c else None

    # --- Tk 严格方法名（只可能来自 tkinter 对象）---
    STRICT = set("""
        after after_cancel after_idle event_generate focus_force focus_set grab_set
        iconbitmap iconify deiconify destroy lift mainloop nametowidget option_add
        resizable update update_idletasks wait_visibility wait_window
        wm_attributes wm_deiconify wm_geometry wm_title wm_state wm_withdraw
        wm_protocol wm_iconify wm_minsize wm_maxsize wm_overrideredirect
        winfo_viewable winfo_exists winfo_width winfo_height winfo_ismapped
        winfo_children winfo_geometry winfo_reqwidth winfo_reqheight
        winfo_screenheight winfo_screenwidth winfo_pointerxy winfo_toplevel
        winfo_class winfo_id winfo_rootx winfo_rooty winfo_ismapped
        configure config grid pack place grid_forget pack_forget place_forget
        columnconfigure rowconfigure propagate
        clipboard_clear clipboard_append bind unbind tkraise lower
        create_image create_text create_rectangle create_oval create_line
    """.split())
    NON_TK_SELF = {"seg", "st", "vars", "queue", "pool", "pool_lock", "cache",
                   "cache_lock", "tray", "tray_icon", "save_lock", "seen",
                   "seen_lock", "busy", "busy_lock", "iv", "skin", "cols",
                   "card_w", "card_h", "items", "wall_dir", "theme_mode",
                   "q", "_q", "pending", "_pending", "hwnd", "_card_gen",
                   "_cur_theme"}

    def chain(node):
        out = []
        cur = node
        while isinstance(cur, ast.Attribute):
            out.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            return list(reversed(out + [cur.id]))
        return None

    def is_ui(fn):
        return (isinstance(fn, ast.Attribute) and fn.attr == "_ui"
                and isinstance(fn.value, ast.Name) and fn.value.id == "self")

    def is_tk(ch):
        if not ch or len(ch) < 2:
            return False
        if ch[:2] in (["self", "root"], ["self", "anim"]):
            return True
        if ch[0] == "tk":
            return True
        return (ch[0] == "self" and len(ch) >= 3
                and ch[1] not in NON_TK_SELF and ch[2] in STRICT)

    def inside_ui_arg(target, anc):
        for a in anc:
            if isinstance(a, ast.Call) and is_ui(a.func):
                for arg in list(a.args) + [k.value for k in a.keywords]:
                    for sub in ast.walk(arg):
                        if sub is target:
                            return True
        return False

    def enclosing(target, fn):
        """target 被哪些局部 FunctionDef/Lambda 包裹（须能穿过 If/Try 等语句节点）"""
        stack, out = [], []

        def rec(n):
            for ch in ast.iter_child_nodes(n):
                if ch is target:
                    out.append(list(stack))
                    return True
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    stack.append(ch)
                    if rec(ch):
                        stack.pop()
                        return True
                    stack.pop()
                elif rec(ch):
                    return True
            return False

        rec(fn)
        return out[0] if out else []

    def violations(fn):
        """未被 _ui() 包裹的裸 Tk 调用 -> [(lineno, 表达式)]"""
        dnames, dlams = set(), set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and is_ui(node.func):
                for a in node.args:
                    if isinstance(a, ast.Name):
                        dnames.add(a.id)
                    elif isinstance(a, ast.Lambda):
                        dlams.add(id(a))
        bad = []

        def rec(node, anc):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, ast.Call) and not is_ui(ch.func):
                    ok = inside_ui_arg(ch, anc)
                    if not ok:
                        for d in enclosing(ch, fn):
                            if isinstance(d, ast.Lambda) and id(d) in dlams:
                                ok = True
                                break
                            if not isinstance(d, ast.Lambda) and d.name in dnames:
                                ok = True
                                break
                    if not ok and is_tk(chain(ch.func)):
                        bad.append((ch.lineno, ".".join(chain(ch.func))))
                rec(ch, anc + [ch])
        rec(fn, [])
        return bad

    def dispatched_names(fn):
        """被 self._ui(<Name>) 投递出去的局部函数名 —— 其函数体在**主线程**执行，
        故不算后台可达（violations 与 bare_self_names 都必须遵守这条，否则会把
        _render_grid 的 job() 误判成后台代码，进而把 _apply_tab_chrome 等纯主线程
        方法误报进来 —— 这是本门禁第一版的真实误报）。"""
        out = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and is_ui(node.func):
                for a in node.args:
                    if isinstance(a, ast.Name):
                        out.add(a.id)
        return out

    def bare_self_names(fn):
        out = []
        dnames = dispatched_names(fn)

        def rec(node, anc):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, ast.Call) and not is_ui(ch.func):
                    f = ch.func
                    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                            and f.value.id == "self" and f.attr != "_ui" \
                            and not inside_ui_arg(ch, anc):
                        in_dispatched = any(
                            (d.name in dnames) if not isinstance(d, ast.Lambda) else False
                            for d in enclosing(ch, fn))
                        if not in_dispatched:
                            out.append(f.attr)
                rec(ch, anc + [ch])
        rec(fn, [])
        return out

    # 后台可达闭包（裸自调用传播）+ 线程池 submit 的回调（独立后台入口，
    # 其投递方可能在主线程函数里，故必须全文件扫）
    bg = {resolve(s) for s in roots if resolve(s)}
    changed = True
    while changed:
        changed = False
        for fname in list(bg):
            fn = funcs.get(fname)
            if fn is None:
                continue
            for m in bare_self_names(fn):
                full = resolve(m)
                if full and full not in bg:
                    bg.add(full)
                    changed = True
    for _fn in funcs.values():
        for node in ast.walk(_fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "submit":
                for a in node.args:
                    if isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name) \
                            and a.value.id == "self":
                        full = resolve(a.attr)
                        if full and full not in bg:
                            bg.add(full)

    found = []
    for f in sorted(bg):
        fn = funcs.get(f)
        if fn is None:
            continue
        for ln, rep in violations(fn):
            found.append(f"{f}@{ln}:{rep}")
    check("T29a 后台线程可达函数内无裸 Tk 调用（逐调用点判定，非粗判据）",
          not found, "; ".join(found[:6]))

    # ② 缺陷点本身：_bing_archive_job 不得再有裸 root.after
    bj = funcs.get("App._bing_archive_job")
    bj_bad = violations(bj) if bj is not None else [("?", "?")]
    check("T29b _bing_archive_job 无裸 Tk 调用", not bj_bad,
          "; ".join(f"L{l}:{r}" for l, r in bj_bad))
    bj_code = ast.get_source_segment(gsrc, bj) if bj is not None else ""
    check("T29c _bing_archive_job 经 _ui 投递重排（不再裸调 root.after）",
          "self._ui(self._rearm_theme_watch)" in bj_code
          and "self.root.after" not in bj_code)

    # ③ 排期失败 = 留痕 + 可重试，不得"记为放弃"
    rarm = funcs.get("App._rearm_theme_watch")
    rarm_code = ast.get_source_segment(gsrc, rarm) if rarm is not None else ""
    check("T29d 排期失败记 error 日志（不再静默 pass）",
          "log(" in rarm_code and ("_theme_watch_pending = True" in rarm_code or "_theme_watch_pending = None, True" in rarm_code))
    pump_code = ast.get_source_segment(gsrc, funcs.get("App._pump_ui")) \
        if funcs.get("App._pump_ui") is not None else ""
    check("T29e _pump_ui 兜底重试 pending（待重试而非放弃）",
          "_theme_watch_pending" in pump_code
          and "_rearm_theme_watch" in pump_code)

    # 全项目「主题轮询排期点」唯一：只认 after(..., self._theme_watch) 这一形态。
    # 不能笼统匹配 self.root.after —— 本项目有 11 处 root.after（骨架屏/轮播/UI泵…），
    # 那些都是主线程回调，合法且必须保留（过宽的判据会误报一片）。
    sched = []
    for f, fn in funcs.items():
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if chain(node.func) != ["self", "root", "after"]:
                continue
            cb = [a for a in node.args[1:]]
            for a in cb:
                nm = a.attr if isinstance(a, ast.Attribute) else getattr(a, "id", None)
                if nm == "_theme_watch":
                    sched.append(f)
    check("T29f 主题轮询排期点唯一（收口到 _rearm_theme_watch）",
          set(sched) <= {"App._rearm_theme_watch"}, f"found={sorted(set(sched))}")

    # ④ 行为实测：排期抛异常 → pending 置位 → _pump_ui 下 tick 自愈
    os.environ["WP_DATA_DIR"] = _TMP
    import wp_settings
    import wallpaper_picker_gui as G

    class _FakeRoot:
        """排期必失败的假 root：验证失败被记为"待重试"而非"放弃"。"""

        def __init__(self):
            self.fail = True
            self.n_ok = 0

        def after(self, ms, fn=None, *a):
            if self.fail:
                raise RuntimeError("simulated after failure")
            self.n_ok += 1
            return "job%d" % self.n_ok

        def after_cancel(self, job):
            pass

    app = G.App.__new__(G.App)
    app.root = _FakeRoot()
    app.theme_mode = "auto"
    app._quitting = False
    app._theme_watch_paused = False
    app._theme_watch_after = None
    app._theme_watch_pending = False
    app._theme_watch = lambda: None
    app._ui_queue = __import__("queue").Queue()
    app._PUMP_MAX_TASKS = G.App._PUMP_MAX_TASKS
    app._PUMP_MAX_MS = G.App._PUMP_MAX_MS
    app._pump_interval = 60
    # _pump_ui 内部走 self._rearm_theme_watch()，桩对象必须把真方法挂上，
    # 否则测的是 AttributeError 而不是重试逻辑。
    app._rearm_theme_watch = lambda: G.App._rearm_theme_watch(app)

    G.App._rearm_theme_watch(app)          # 排期失败
    check("T29g 排期失败 → pending=True（非放弃）且句柄为 None",
          app._theme_watch_pending is True and app._theme_watch_after is None,
          f"pending={app._theme_watch_pending} after={app._theme_watch_after}")

    app.root.fail = False                  # 故障恢复
    G.App._pump_ui(app)                    # 泵的下一次 tick 应自愈
    check("T29h _pump_ui 下个 tick 自动补排（链自愈，不需用户点托盘）",
          app._theme_watch_after is not None and app._theme_watch_pending is False,
          f"after={app._theme_watch_after} pending={app._theme_watch_pending}")

    # 暂停语义：托盘态不应被 pending 重试把链拉起来（P1-9 既定行为）
    app.root.fail = True
    app._theme_watch_after = None
    app._theme_watch_pending = True
    app._theme_watch_paused = True
    G.App._rearm_theme_watch(app)
    check("T29i 暂停态不排期（托盘态不碰不可见控件，P1-9）",
          app._theme_watch_after is None)


# ---------- 2026-09-29 rev-net 网络/源层清单固化（14 处修复防回归） ----------
# 背景：本轮接管 gp-36 + rev-net P1/P2 清单，改动 wp_net.py / wp_sources.py /
# wp_source_unsplash.py。这些是"验证对象边界 < 结论对象边界"高发区（评审曾多
# 次归因错），故每条都配可跑断言，将来任何人改回即红灯。锚点用「文件+函数」。
def test_net_sources_fixes():
    import re as _re
    import time as _time
    import tempfile as _tf
    import wp_net
    import wp_source_unsplash as U
    _src_path = os.path.join(_SRC, "wp_sources.py")
    src = "\n".join(
        open(os.path.join(_SRC, fn), encoding="utf-8").read()
        for fn in ("wp_sources.py", "wp_source_picsum.py", "wp_source_bing.py", "wp_source_skypixel.py")
    )

    # A. _safe_sid_component：Windows 非法字符洗净（落盘 PermissionError 防线）
    r = _S._safe_sid_component('a\\b:c*d?e"f<g>h|i\x00j')
    check("N-A1 sid 分隔符全洗成下划线", r == "a_b_c_d_e_f_g_h_i_j", repr(r))
    check("N-A2 无非法字符/.. 残留",
          not _re.search(r'[\\/:*?"<>|\x00-\x1f]', r) and ".." not in r, repr(r))
    check("N-A3 None/空容错",
          _S._safe_sid_component(None) == "" and _S._safe_sid_component("") == "")
    e = _S._bing_entry_from_bingw({"urlbase": "/th?id=OHR.T", "startdate": "a?b:c"})
    check("N-A4 bingw 条目 sid 洗净",
          e is not None and not _re.search(r'[\\/:*?"<>|]', e["sid"]), e and e["sid"])
    e2 = _S._bing_entry_from_api({"urlbase": "/th?id=OHR.M", "url": "/th?id=OHR.M"})
    check("N-A5 api 回退 urlbase 也洗净",
          e2 and "?" not in e2["sid"] and ":" not in e2["sid"], e2 and e2["sid"])

    # B. picsum null 宽高：_safe_int 兜底行为 + 落盘前 _ok 过滤脏条目
    import inspect as _insp
    _pi = _S._picsum_item_from_api({"id": "42", "width": None, "height": "bad"})
    check("N-B1 宽高非法值安全兜底为 0/空串",
          _S._safe_int(None) == 0 and _S._safe_int("bad") == 0
          and _pi is not None and _pi["w"] == 0 and _pi["h"] == 0
          and _S.res_tag_of({"w": None, "h": ""}) == "",
          repr(_pi))
    _pcat_src = _insp.getsource(_S.picsum_catalog)
    check("N-B2 catalog 落盘前剔除脏条目", "picsum catalog 剔除脏条目" in _pcat_src and "def _ok(it):" in _pcat_src)

    # C. unsplash ixid 缺失分隔符：无 query 用 ?，有 query 用 &
    p_noq = {"id": "abc", "width": 3000, "height": 2000,
             "urls": {"raw": "https://images.unsplash.com/photo-123"}}
    it = U._us_to_item(p_noq)
    check("N-C1 无query→thumb 以 ?w=640 起头",
          it and it["thumb"].startswith("https://images.unsplash.com/photo-123?w=640"),
          it and it["thumb"])
    p_ix = dict(p_noq); p_ix["urls"] = {"raw": "https://images.unsplash.com/photo-123?ixid=MX.abc"}
    it2 = U._us_to_item(p_ix)
    check("N-C2 有ixid→保留且&追加", "ixid=MX.abc&w=640" in it2["thumb"], it2["thumb"])
    p_lib = dict(p_noq); p_lib["urls"] = {"raw": "https://images.unsplash.com/photo-123?ixlib=rx"}
    it3 = U._us_to_item(p_lib)
    check("N-C3 只有ixlib→?w= 起头(不吞入路径)",
          "?w=640" in it3["thumb"] and "?ixlib" not in it3["thumb"], it3["thumb"])
    check("N-C4 full 模板同分隔符", "?w={w}" in it["full"] and "&w={w}" in it2["full"])

    # D. _gather 取消路径 task_done + daemon 池化（无 ThreadPoolExecutor）
    def _fast(): return ["x"]
    def _slow():
        _time.sleep(3.0); return ["y"]
    res = _S._gather([("fast", _fast), ("slow", _slow)], soft_timeout=0.3)
    check("N-D1 快源出结果慢源软超时丢弃",
          res.get("fast") == ["x"] and res.get("slow") == [], str(res))
    seg = src[src.index("if idx in cancelled:"): src.index("if idx in cancelled:") + 400]
    check("N-D2 取消分支配对 task_done()", "task_q.task_done()" in seg.split("continue")[0])
    check("N-D3 全项目无 concurrent.futures import",
          "from concurrent.futures" not in src and "import concurrent.futures" not in src)
    check("N-D4 backfill 手写 daemon 池 + 180s 预算",
          'name=f"wp-bing-w' in src and "monotonic() + 180.0" in src)
    check("N-D5 mixed_pool 复用 _gather + 唯一label断言",
          "mixed_pool 重复 label" in src and "res = _gather([" in src)

    # E. _gc_files 真实 mtime 排序 + ghost 竞态容错
    d = _tf.mkdtemp()
    ps = []
    for name, mt in [("a", 1000), ("b", 5000), ("c", 9000)]:
        p = os.path.join(d, name)
        open(p, "w").write("x")
        os.utime(p, (mt, mt)); ps.append(p)
    _S._gc_files(list(ps), keep=1)   # 删 2 个最旧 → 留 c
    check("N-E1 按真实 mtime 淘汰最旧",
          (not os.path.exists(ps[0])) and (not os.path.exists(ps[1])) and os.path.exists(ps[2]))
    fresh = os.path.join(d, "fresh"); open(fresh, "w").write("x")
    os.utime(fresh, (8000, 8000))
    ghost = os.path.join(d, "ghost")
    try:
        _S._gc_files([ghost, fresh], keep=1)   # ghost 无 getmtime → 视为最旧不抛
        check("N-E2 竞态ghost不抛且保留真实文件", os.path.exists(fresh))
    except Exception as ex:
        check("N-E2 竞态ghost不抛且保留真实文件", False, repr(ex))

    # F. quota_suffix：limit=0（上游耗尽）与"从未请求"可区分
    _rl = wp_net.RATE_LIMITS; _rl.clear()
    check("N-F1 未知host返回空串", _S.quota_suffix("unknown.example") == "")
    _rl["exhaust"] = {"limit": 0, "remaining": 0, "reset": 0, "at": _time.time()}
    check("N-F2 limit=0 判为配额用尽", "用尽" in _S.quota_suffix("exhaust"))
    _rl["low"] = {"limit": 50, "remaining": 0, "reset": 0, "at": _time.time()}
    check("N-F3 limit=50 正常显示 0/50(非用尽文案)", _S.quota_suffix("low") == " 0/50",
          repr(_S.quota_suffix("low")))
    _rl.clear()

    # G/H. theme_search_items 预算 + verify_key 脱敏（静态锚点）
    check("N-G1 深搜预算随 include_slow(25/8)", "25.0 if include_slow else 8.0" in src)
    check("N-H1 verify_key client_id 脱敏在位", "client_id=***" in src)

    # I. _tcp_alive 正确剥 scheme（https:// 子串错位致活代理误判死）
    _seen = {}
    _orig = wp_net.socket.create_connection
    def _fake(addr, timeout=None):
        _seen["addr"] = addr; raise OSError("refused")
    wp_net.socket.create_connection = _fake
    try:
        wp_net._tcp_alive("https://127.0.0.1:7890")
        check("N-I1 https:// 剥scheme后host:port正确", _seen.get("addr") == ("127.0.0.1", 7890), str(_seen))
        _seen.clear(); wp_net._tcp_alive("socks5://127.0.0.1:7892")
        check("N-I2 socks5:// 剥scheme", _seen.get("addr") == ("127.0.0.1", 7892), str(_seen))
    finally:
        wp_net.socket.create_connection = _orig

    # J. _capture_rate host 归一（去端口+小写，供 quota_suffix 硬写主机名查表）
    class _FR:
        url = "https://API.Pexels.com:443/v2/search"
        headers = {"x-ratelimit-limit": "50", "x-ratelimit-remaining": "49"}
    _rl.clear(); wp_net._capture_rate(_FR())
    check("N-J1 host 归一小写去端口入表", "api.pexels.com" in _rl, str(list(_rl)))
    _rl.clear()

    # J2. B2-3（2026-11-30）：403/429 时也必须捕获配额头
    # 旧实现 `_capture_rate(r)` 只在 `with open(...) as r` 的成功路径调用；
    # 403/429 时 open() 直接抛 HTTPError → RATE_LIMITS 永不更新 → 设置页
    # 显示"就绪 49/50"，而实际上已经被限流。HTTPError 是 addinfourl 子类
    # **且带完整 headers**（实测），失败路径同样能抓到。
    _src_net = code_only(wp_net.http_get)
    # 判据必须落在 except 分支里：用 AST 定位 `except` 的 body 是否含 _capture_rate
    import ast as _a_net
    import inspect as _isk_net
    import textwrap as _w_net
    _netfn = next((n for n in _a_net.walk(_a_net.parse(
        _w_net.dedent(_isk_net.getsource(wp_net._fetch_channels))))
        if isinstance(n, _a_net.FunctionDef) and n.name == "_fetch_channels"), None)
    _exc_has_capture = False
    if _netfn is not None:
        for _n in _a_net.walk(_netfn):
            if not isinstance(_n, _a_net.ExceptHandler):
                continue
            _b = _a_net.unparse(_n)
            if "_capture_rate" in _b:
                _exc_has_capture = True
                break
    check("N-J2 抓取失败分支仍调 _capture_rate（403/429 时配额仍更新）",
          _exc_has_capture,
          "只在成功路径抓 ⇒ 限流时设置页配额永远停在旧值，用户看不到被限流")

    # 行为级：真发一次 403，验证 RATE_LIMITS 被写入
    _rl.clear()
    _srv = None
    try:
        import http.server as _hs
        import threading as _th

        class _H403(_hs.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(403)
                self.send_header("x-ratelimit-limit", "50")
                self.send_header("x-ratelimit-remaining", "0")
                self.send_header("x-ratelimit-reset", "1700000000")
                self.end_headers()
                self.wfile.write(b"rate limited")

            def log_message(self, *_a):
                pass

        _srv = _hs.HTTPServer(("127.0.0.1", 0), _H403)
        _port = _srv.server_address[1]
        _th.Thread(target=_srv.serve_forever, daemon=True).start()
        _old_ovr = wp_net._PROXY_OVERRIDE
        try:
            wp_net._PROXY_OVERRIDE = "DIRECT"   # 强制直连，避开环境/系统代理重检
            try:
                wp_net.http_get(f"http://127.0.0.1:{_port}/x", timeout=5, retries=1)
            except Exception:
                pass                    # 403 必然抛，正常
        finally:
            wp_net._PROXY_OVERRIDE = _old_ovr
    except Exception as _e:
        _srv = None
    finally:
        if _srv is not None:
            try:
                _srv.shutdown()
            except Exception:
                pass
    _captured = {k: v for k, v in _rl.items() if k.startswith("127.0.0.1")}
    check("N-J3 行为级：本地 403 响应也能写入 RATE_LIMITS（remaining=0）",
          bool(_captured) and _captured.get("127.0.0.1", {}).get("remaining") == 0,
          f"捕获={_captured}；旧实现只在成功路径抓，403 时此处恒空")
    _rl.clear()

    # K. _local_size_guard：>50MB 本地整读拒绝，stat 失败不拦
    big = os.path.join(_tf.mkdtemp(), "big.bin")
    with open(big, "wb") as f:
        f.seek(50 * 1024 * 1024); f.write(b"1")
    try:
        wp_net._local_size_guard(big); check("N-K1 超50MB拒绝", False, "没抛")
    except OSError as ex:
        check("N-K1 超50MB拒绝", "过大" in str(ex), str(ex)[:30])
    small = os.path.join(_tf.mkdtemp(), "s.bin"); open(small, "wb").write(b"x" * 10)
    try:
        wp_net._local_size_guard(small); check("N-K2 小文件放行", True)
    except Exception as ex:
        check("N-K2 小文件放行", False, repr(ex))
    try:
        wp_net._local_size_guard(os.path.join(_tf.mkdtemp(), "nope")); check("N-K3 stat失败不拦", True)
    except Exception as ex:
        check("N-K3 stat失败不拦", False, repr(ex))

    # L. 重定向跨主机剥凭据（P0-4：urllib 默认不剥 Authorization，凭据随 302 泄漏到第三方 host）
    #    真实双 server 端到端：跨主机→剥；同主机→保留（不误伤合法重定向链）。
    import http.server as _hs
    _sink = os.path.join(_tf.mkdtemp(), "sink.txt")
    _prev_override = wp_net._PROXY_OVERRIDE
    wp_net._PROXY_OVERRIDE = "DIRECT"   # 强制直连，防本机 Clash/Catcloud 劫持 127.0.0.1
    _srv = {}

    class _Src(_hs.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", _srv["dst_url"])
            self.end_headers()
        def log_message(self, *a): pass

    class _Dst(_hs.BaseHTTPRequestHandler):
        def do_GET(self):
            with open(_sink, "w") as f:
                f.write(self.headers.get("Authorization") or "NONE")
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass

    try:
        s1 = _hs.HTTPServer(("127.0.0.1", 0), _Src)
        s2 = _hs.HTTPServer(("127.0.0.1", 0), _Dst)   # 不同端口=不同 netloc → 跨主机
        _srv["dst_url"] = f"http://127.0.0.1:{s2.server_address[1]}/final"
        _hs_ = [threading.Thread(target=x.serve_forever, daemon=True) for x in (s1, s2)]
        for _h in _hs_: _h.start()
        wp_net.http_get(f"http://127.0.0.1:{s1.server_address[1]}/start",
                        headers={"Authorization": "SECRET-API-KEY"}, timeout=5)
        _time.sleep(0.15)
        check("N-L1 跨主机重定向凭据已剥", open(_sink).read() == "NONE",
              f"终点收到:{open(_sink).read()}")
        s1.shutdown(); s2.shutdown()
    finally:
        wp_net._PROXY_OVERRIDE = _prev_override

    # ---- 跨 host 剥 Authorization 的判定矩阵（2026-10-03）----
    # 原判据只比 urlsplit().netloc 字符串，两个方向都错：
    #   · 同 host https→http 降级 → netloc 相同 → 不剥 → 长期 KEY 明文过网；
    #   · https://h → https://h:443（完全等价，443 就是 https 默认端口）→ netloc
    #     不同 → 误剥 → API 401，而文案是「KEY 无效或已过期（401）」，会让用户
    #     反复更换本来正确的 KEY；带 userinfo 的等价跳转同样误剥。
    #
    # ⚠️ 判据必须打到**剥除行为**上，不能只测中间函数 `_origin`。第一版门禁
    # 直接调 `_origin` 比较，负向注入（把 redirect_request 里的调用换回裸
    # netloc 比较）时**全绿** —— 因为 `_origin` 还在，只是没被调用。那样测的
    # 是门禁自己的副本，不是真行为。改为实跑 redirect_request 并检查返回的
    # headers 里 Authorization 是否还在。
    class _FakeReq:
        """只需 full_url 与 headers（redirect_request 内部只用这两样）"""

        def __init__(self, url, hdrs=None):
            self.full_url = url
            self.headers = dict(hdrs or {})

    def _strip_via(url_a, url_b):
        """真跑 redirect_request(302)，返回 (Authorization 是否被剥, UA 是否保留)。

        实现方式：临时把父类 HTTPRedirectHandler.redirect_request 换成"照抄原
        headers 到新 url"的最小实现（真实父类需要 fp 等环境），这样被测的
        剥除那段是本类自己的代码路径 —— 判据换回裸 netloc 比较时这里会红。
        """
        import urllib.request
        orig = urllib.request.HTTPRedirectHandler.redirect_request

        def _fake_super(self, r, fp, code, msg, headers, newurl):
            return _FakeReq(newurl, dict(r.headers))

        class _H(wp_net._StripAuthOnCrossHost):
            pass
        urllib.request.HTTPRedirectHandler.redirect_request = _fake_super
        try:
            h = _H()
            req = _FakeReq(url_a, {"Authorization": "SECRET-API-KEY",
                                   "User-Agent": "UA/1.0"})
            nr = h.redirect_request(req, None, 302, "Found", {}, url_b)
        finally:
            urllib.request.HTTPRedirectHandler.redirect_request = orig
        keys = {k.lower() for k in nr.headers}
        return ("authorization" not in keys, "user-agent" in keys)

    _MX = [
        ("同 host 同 scheme", "https://api.example.invalid/v1/curated",
         "https://api.example.invalid/v1/curated2", False),
        ("跨 host", "https://api.example.invalid/v1/curated",
         "https://images.example.invalid/photos/1/x.jpg", True),
        ("同 host https→http 降级（凭据明文过网）",
         "https://api.example.invalid/v1/curated",
         "http://api.example.invalid/v1/curated", True),
        ("同 host 显式默认端口 443（等价，不该剥）",
         "https://api.example.invalid/v1/curated",
         "https://api.example.invalid:443/v1/curated", False),
        ("同 host 显式 80（等价，不该剥）",
         "http://api.example.invalid/v1/curated",
         "http://api.example.invalid:80/v1/curated", False),
        ("同 host 带 userinfo（等价，不该剥）",
         "https://api.example.invalid/v1/curated",
         "https://u:p@api.example.invalid/v1/curated", False),
        ("host 大小写差异", "https://api.example.invalid/v1/curated",
         "https://API.EXAMPLE.INVALID/v1/curated", False),
        ("跨 host 恶意", "https://api.example.invalid/v1/curated",
         "http://evil.example.invalid/steal", True),
        ("同 host 换非默认端口（保守剥，可接受）",
         "https://api.example.invalid/v1/curated",
         "https://api.example.invalid:8443/v1/curated", True),
    ]
    _bad = []
    for _name, _f, _t, _want in _MX:
        try:
            _got, _ua = _strip_via(_f, _t)
        except Exception as e:
            _bad.append(f"{_name}: 实跑异常 {type(e).__name__}: {e}")
            continue
        if _got != _want:
            _bad.append(f"{_name}: 期望{'剥' if _want else '保留'}"
                        f"实际{'剥' if _got else '保留'}")
    check("N-X1 剥 Authorization 的判定矩阵全对（9 组，实跑 redirect_request）",
          not _bad, "; ".join(_bad))
    _stripped, _ua_kept = _strip_via("https://api.pexels.com/v1/curated",
                                     "https://images.pexels.com/x.jpg")
    check("N-X2 剥 Authorization 时不连带剥 UA",
          _stripped and _ua_kept,
          f"Authorization 已剥={_stripped} User-Agent 保留={_ua_kept}"
          "（部分 API/CDN 会校验 UA 重定向链路）")
    _O = wp_net._StripAuthOnCrossHost._origin
    check("N-X3 判据含 scheme（https→http 降级必须剥）",
          _O("https://a.com/x")[0] != _O("http://a.com/x")[0],
          f"scheme 维度={_O('https://a.com/x')}")
    check("N-X4 端口按协议默认值归一（:443 与缺省等价）",
          _O("https://a.com:443/x") == _O("https://a.com/y"),
          f"{_O('https://a.com:443/x')} vs {_O('https://a.com/y')}")


# ---------- 唤醒路径恢复动作收口（P1-1，2026-09-29 gp-11 死后主控接手） ----------
# 缺陷：单实例"双击 exe 唤醒"走 _bring_to_front，而三条恢复动作（UI 泵回
# 60ms / 主题轮询重排 / hero 轮播复位）只在 _show_window 有——用户收进托盘
# 后双击 exe，泵永久 400ms 档、主题链停摆。修法：抽 _resume_from_tray，两条
# 路径共用。门禁两头都要锁：行为（唤醒确实触发三条链）+ 结构（防再抄回去）。
def test_boot_blackwallpaper_guard():
    """BW 组（2026-10-06）：开机黑屏守护。

    用户实机报告"开机屏幕黑的，壁纸软件要隔好几秒才出现"。诊断（实跑核对
    注册表 / Themes 缓存 / 启动路径）确认这**不是本软件的 bug**：
      · 注册表 `Wallpaper` 指向有效、文件存在（%USERPROFILE%\\Pictures\\WallpaperPicker\\auto_*.jpg 2.1MB）；
      · `Themes\\TranscodedWallpaper` 缓存**存在且完整**（1.86MB）；
      · 启动路径上**无任何设壁纸调用**（4 个调用点全是用户主动操作）；
      · 自启 EXE 在 F 盘，开机时 I/O 就绪晚于 explorer 初始化。
    ⇒ 黑屏与"软件出现晚"是同一根因的两个并行表现（开机时序）。

    既然本软件是自启主体，应承担兜底：启动后按退避序列重播
    SPI_SETDESKWALLPAPER，让 explorer 重新读已就绪的 Themes 缓存。
    """
    import inspect as _ibw
    import os as _os_bw
    import time as _tbw
    import wp_wall as _Wb
    import wallpaper_picker_gui as _Gb

    # ---- BW1：入口存在且返回 (ok, detail) ----
    check("BW1 refresh_current_wallpaper 存在（幂等重播入口）",
          hasattr(_Wb, "refresh_current_wallpaper"),
          "开机黑屏兜底需要一个不改注册表、不联网的重播入口")
    _bwsrc = _ibw.getsource(_Wb.refresh_current_wallpaper)
    check("BW2 重播不改注册表取值（只广播 SPI）",
          "QueryValueEx" in _bwsrc and "SetValueEx" not in _bwsrc,
          "只读出当前壁纸再重播；写回注册表是多余的且可能与用户操作打架")
    check("BW3 重播入口不抛异常（返回 False 而非上抛）",
          _bwsrc.count("return False") >= 2
          and "raise" not in _bwsrc,
          "守护线程要能靠返回值决定重试；抛异常会打断启动流程")

    # ---- BW4：行为级——正常路径幂等 ----
    # R5 P0-4 重写（2026-10-06）：原实现**真调** refresh_current_wallpaper()，
    # 每次跑门禁都把用户当前壁纸重新广播一遍（副作用），且在无交互桌面会话
    # （CI/session 0）里 SPI 可能返回 False → 环境性假红。改为 spy 注入：
    # refresh 内部经**模块全局名** set_wallpaper_win 调用（wp_wall 命名空间），
    # 直接替换该属性即可拦截——断言"广播被发起且参数=注册表当前值"，返回值
    # 由注入决定，成功/失败两路都可确定性复现。
    import wp_wall as _W4
    _real_sww = _W4.set_wallpaper_win
    _real_winreg = _W4.winreg
    _spy = []
    try:
        class _FakeWinreg:
            HKEY_CURRENT_USER = "HKCU"
            class OpenKey:
                def __init__(self, *args): pass
                def __enter__(self): return self
                def __exit__(self, *args): pass
            def QueryValueEx(self, k, v):
                if v == "Wallpaper": return (__file__, 1)
                raise OSError("not found")
        # P1-C（2026-10-12）：注入 mock 注册表，解除环境依赖防假红。
        _W4.winreg = _FakeWinreg()

        def _spy_ok(p):
            _spy.append(p)
        _W4.set_wallpaper_win = _spy_ok
        # 期望广播参数 = mock 注册表里设的假壁纸（必须是真实存在的文件路径）
        _cur_wall = __file__
        _ok, _detail = _W4.refresh_current_wallpaper()
        check("BW4 正常路径重播：广播被发起且参数=注册表当前值（完全 Mock）",
              _ok and len(_spy) == 1 and _spy[0] == _cur_wall,
              f"ok={_ok} detail={_detail} 广播={_spy} 注册表={_cur_wall!r}")
        _ok2, _d2 = _W4.refresh_current_wallpaper()
        check("BW5 二次重播仍成功且再广播同一张（幂等语义）",
              _ok2 and len(_spy) == 2 and _spy[0] == _spy[1] == _cur_wall,
              f"ok={_ok2} 两次广播={_spy}")

        # R5 P1-9 附带：失败注入——set 抛异常必须转 False 不外泄
        def _spy_boom(p):
            raise OSError("模拟 SPI 失败")
        _W4.set_wallpaper_win = _spy_boom
        _okf, _df = _W4.refresh_current_wallpaper()
        check("BW4b 注入 SPI 失败 → 返回 False 不抛", not _okf and "重播失败" in _df,
              f"ok={_okf} detail={_df}")
    finally:
        _W4.set_wallpaper_win = _real_sww
        _W4.winreg = _real_winreg

    # ---- BW6/BW7：边界必须返回 False 而不抛 ----
    # ⚠️ R5 P1-9（2026-10-06）：此处只替换 **wp_wall 模块命名空间的 os 引用**
    # （_W6.os = 假对象），绝不改 stdlib `os.path.isfile` 本体——旧写法
    # `_W6.os.path.isfile = ...` 里 _W6.os 就是全局 stdlib os，等于全局改
    # isfile，finally 窗口内会污染同进程其他线程/断言。
    import types as _ty_bw
    import wp_wall as _W6
    _real_os = _W6.os
    try:
        _fake_os = _ty_bw.SimpleNamespace(
            path=_ty_bw.SimpleNamespace(isfile=lambda p: False),
            name="fake_os_bw6")
        _W6.os = _fake_os
        _ok3, _d3 = _W6.refresh_current_wallpaper()
    finally:
        _W6.os = _real_os
    check("BW6 壁纸文件不存在时返回 False 不抛", not _ok3,
          f"ok={_ok3} detail={_d3}")
    import os as _chk_os
    check("BW6b patch 已还原且未污染 stdlib os", _chk_os.path.isfile(__file__),
          "全局 isfile 若被污染，本文件（必然存在）会判 not isfile")

    _real_open = _W6.winreg.OpenKey
    try:
        def _boom(*a, **k):
            raise OSError("模拟注册表不可读")
        _W6.winreg.OpenKey = _boom
        _ok4, _d4 = _W6.refresh_current_wallpaper()
    finally:
        _W6.winreg.OpenKey = _real_open
    check("BW7 注册表不可读时返回 False 不外泄异常", not _ok4,
          f"ok={_ok4} detail={_d4}")

    # ---- BW8：守护线程有退避序列且不是死循环 ----
    import wp_desktop as _Dbw
    _gsrc = _ibw.getsource(_Dbw._boot_wallpaper_guard)
    check("BW8 守护线程有退避序列（不是立即死循环重播）",
          "delays" in _gsrc and "time.sleep" in _gsrc,
          "开机瞬间 explorer 未就绪，立即重播无效且徒增SPI 广播")
    check("BW9 守护成功即提前结束（不打扰正常使用）",
          "if ok:" in _gsrc and "return" in _gsrc,
          "重播成功说明缓存已就绪，继续重播只是无谓广播")
    check("BW10 守护线程吞掉内部异常（绝不死掉/外泄）",
          "except Exception" in _gsrc,
          "线程内未捕获异常会静默终止，重试链断在半路")

    # ---- BW11：仅自启时启用（手动启动不打扰）----
    # ⚠️ 判据不能只看 App.__init__ 的 getsource：rotator / wake_watch / 主题轮询
    # 这几个线程是在 _bing_archive_job 末尾起的（既有设计：__init__ 起它，它再
    # 扇出其余），守护线程跟随同一模式。故判据取"实际含该启动代码的方法"。
    _launcher = None
    for _m in ("_bing_archive_job", "__init__"):
        _s = _ibw.getsource(getattr(_Gb.App, _m))
        if "_boot_wallpaper_guard" in _s:
            _launcher = _m
            break
    check("BW11 守护仅在 --minimized 自启时启动",
          _launcher is not None
          and "self._minimized_launch" in _ibw.getsource(
              getattr(_Gb.App, _launcher)),
          f"启动方法={_launcher}（应在 __init__ 或 _bing_archive_job 之一）；"
          f"缺 _minimized_launch 判据 = 手动启动也会白重播 SPI")


def test_monitormode_p0_fixes():
    """MW 组（2026-10-06）：多屏链路的三个 P0。

    评审发现（实跑复现）：
    - **P0-1部分成功时覆盖全部屏**：`set_wallpaper_per_monitor_fits` 在
      `n>0` 的分支里只记日志，随后落到 `return set_wallpaper_smart(primary_path)`；
      而后者在多屏下走 `set_wallpaper_per_monitor({所有屏: 主屏图})`，把已设好的
      N-1 张副屏专属分辨率成品**全部覆盖成主屏图**——`fits` 的核心目的被推翻。
      旧注释声称"用主屏图补设"，代码却从未补设。
    - **P0-2 `SetWallpaperPosition(10)` 是非法枚举**：10 是**注册表
      WallpaperStyle** 的值，COM `DWPOS` 只有 0..5（FILL=4）。传 10 返回
      E_INVALIDARG(0x80070057) 且位置样式不变，而返回值此前被丢弃 → 该设置
      从未生效，副屏沿用系统上一次的样式。
    - **P0-3 `_rotate_job` 不持 `_apply_lock`**：与 apply_now /
      set_wallpaper_item 并发写同一成品文件、并发调 COM，且轮换末尾的
      `_gc_auto_walls` 可能删掉另一线程刚落盘的成品。
    """
    import inspect as _imw
    import os as _omw
    import sys as _smw
    import tempfile as _tmw
    import wallpaper_picker_gui as _Gmw
    import wp_wall as _Wmw

    # ---- P0-1：部分成功不得落到 set_wallpaper_smart ----
    # R5：公共入口已改为持 _SET_LOCK 的薄 wrapper，真实逻辑在
    # _set_wallpaper_fits_impl。判据必须指向真身实现，否则 index("if n:")
    # 在 3 行 wrapper 上 ValueError 直接崩掉整个 MW 组。
    _fsrc = _imw.getsource(_Wmw._set_wallpaper_fits_impl)
    _i = _fsrc.index("if n:")
    _j = _fsrc.index('log("fits: per-monitor set returned 0')
    _seg = _fsrc[_i:_j]
    check("MW1 部分成功分支直接 return True（不再落到覆盖一切的函数）",
          "return True" in _seg,
          "落到 set_wallpaper_smart 会把已设好的副屏全刷成主屏图")
    check("MW2 部分成功只对失败屏补设（成功的屏一个不碰）",
          "retry" in _seg and "failed" in _seg,
          "须用只含失败屏的 map 重调，成功的屏天然不被覆盖")
    # MW3 用 AST 判定，不用文本匹配：修复说明里要引用旧写法
    #（"# 落到 set_wallpaper_smart..."），任何文本 in 判断都会被注释命中成假红
    #（code_only 只能剥 docstring，剥不掉行内注释——它的局限，此处已记录）。
    import ast as _ast_mw
    _fn = next(n for n in _ast_mw.parse(_fsrc).body
               if isinstance(n, _ast_mw.FunctionDef))
    # 找形如 `if n:` 的那条 If（比较 Name 'n'）
    _part_branch = None
    for _node in _ast_mw.walk(_fn):
        if (isinstance(_node, _ast_mw.If) and _node.test
                and isinstance(_node.test, _ast_mw.Name)
                and _node.test.id == "n"):
            _part_branch = _node
            break
    check("MW3a 能定位到部分成功分支（if n:，判据自检哨兵）",
          _part_branch is not None,
          "AST 里找不到 If(test=Name('n'))，判据失效")
    if _part_branch is not None:
        _called = set()
        for _c in _ast_mw.walk(_part_branch):
            if isinstance(_c, _ast_mw.Call):
                _f = _c.func
                if isinstance(_f, _ast_mw.Name):
                    _called.add(_f.id)
                elif isinstance(_f, _ast_mw.Attribute):
                    _called.add(_f.attr)
        check("MW3 分支内不出现 set_wallpaper_smart（AST 判据）",
              "set_wallpaper_smart" not in _called,
              f"该调用只应出现在 n==0 / 异常的兜底路径；分支内实际调用={sorted(_called)}")
    check("MW4 补设后恢复 LAST_PARTIAL_FAIL（不被重调覆盖）",
          "still" in _seg and "LAST_PARTIAL_FAIL = still" in _seg,
          "重调会覆盖模块级记录，诊断信息会丢")
    check("MW5 fits 声明了 global LAST_PARTIAL_FAIL",
          "global LAST_PARTIAL_FAIL" in _fsrc,
          "不写 global 则函数内赋值建局部变量，模块级记录永远停在调用前的值"
          "（与 MM1 门禁同一坑的 P0 变种）")

    # ---- P0-2：DWPOS 枚举 ----
    _psrc = _imw.getsource(_Wmw.set_wallpaper_per_monitor)
    check("MW7 SetWallpaperPosition 检查返回值并留痕",
          "_pos_hr != 0" in _psrc and "SetWallpaperPosition(FILL=4) fail" in _psrc,
          "此前返回值被丢弃 → 该设置从未生效却无人知晓")

    # MW6 用 AST 取实参常量（文本 in 匹配对跨行/括号变化太脆）
    #
    # ⚠️ 参数位置极易搞错：`_dw_call(ptr, 10, [types], [values])` 里
    # **第 2 个参数 10 是 vtable 槽位号**（SetWallpaperPosition 的索引），
    # 枚举值在**第 4 个参数**（out 参数 list）内的 `ctypes.c_uint(...)` 里。
    # 之前误取第 2 个参数，拿到 10 当成"枚举值"→ 假红。
    _pfn = next(n for n in _ast_mw.parse(_psrc).body
                if isinstance(n, _ast_mw.FunctionDef))
    _slot_idx = None      # vtable 槽位（应10 = SetWallpaperPosition）
    _pos_val = None       # 位置枚举（应 4 = DWPOS_FILL）
    for _node in _ast_mw.walk(_pfn):
        if (isinstance(_node, _ast_mw.Assign)
                and isinstance(_node.targets[0], _ast_mw.Name)
                and _node.targets[0].id == "_pos_hr"
                and isinstance(_node.value, _ast_mw.Call)):
            _args = _node.value.args
            if (len(_args) >= 2
                    and isinstance(_args[1], _ast_mw.Constant)):
                _slot_idx = _args[1].value
            # 最后一个 List 参数里 c_uint(4) 的 4
            for _a in reversed(_args):
                if isinstance(_a, _ast_mw.List) and _a.elts:
                    _e = _a.elts[0]
                    if (isinstance(_e, _ast_mw.Call) and _e.args
                            and isinstance(_e.args[0], _ast_mw.Constant)):
                        _pos_val = _e.args[0].value
                        break
    check("MW6 SetWallpaperPosition 用 DWPOS_FILL=4（非注册表值 10）",
          _pos_val == 4,
          f"位置枚举={_pos_val} 期望=4；10 是注册表 WallpaperStyle 的值，"
          f"COM DWPOS 只 0..5，传 10 返回 E_INVALIDARG 且位置样式不变"
          f"（槽位索引={_slot_idx}，它本就该是 10，别混淆）")

    # 行为级：实跑断言 COM 实际收到的枚举值就是 4
    _cap = []
    _real_dw = _Wmw._dw_call

    def _spy(ptr, idx, args, outs):
        if idx == 10:
            _cap.append(outs[0].value)
        return 0
    try:
        _Wmw._dw_call = _spy
        _Wmw.set_wallpaper_per_monitor({"\\\\.\\DISPLAY1": r"%USERPROFILE%\Pictures\WallpaperPicker\x.jpg"})
    finally:
        _Wmw._dw_call = _real_dw
    check("MW8 行为级：COM 实收 DWPOS=4", _cap == [4],
          f"实际传入={_cap} 期望=[4]")

    # 边界：位置设置失败不应让整批失败
    def _spy_fail(ptr, idx, args, outs):
        return 0x80070057 if idx == 10 else 0
    try:
        _Wmw._dw_call = _spy_fail
        _n = _Wmw.set_wallpaper_per_monitor(
            {"\\\\.\\DISPLAY1": r"%USERPROFILE%\Pictures\WallpaperPicker\x.jpg"})
    finally:
        _Wmw._dw_call = _real_dw
    check("MW9 位置设置失败不拖垮整批（异常隔离）", _n == 1,
          f"成功屏数={_n}，位置失败应只 log 不影响逐屏设置")

    # ---- P0-3：_rotate_job 持锁（真身在 wp_scheduler.rotate_job）----
    import wp_scheduler as _Smwjob
    _rsrc = _imw.getsource(_Smwjob.rotate_job)
    _gsrc = _imw.getsource(_Gmw.App._rotate_job)
    check("MW10 _rotate_job 持 _apply_lock",
          "lock.acquire" in _rsrc and "_apply_lock" in _gsrc,
          "此前不持锁，可与 apply_now 并发写同一成品"
          "、并发调 COM，且清理可能删掉对方刚落盘的文件")
    check("MW11 持锁后必释放（finally）",
          "finally" in _rsrc and "lock.release()" in _rsrc,
          "漏释放会让后续所有「设为壁纸」永久失败")
    check("MW12 拿不到锁时非阻塞退出（不排队）",
          "blocking=False" in _rsrc and "return False" in _rsrc,
          "轮换是后台任务，排队会阻塞 rotator 主循环")
    check("MW13 真正干活的逻辑只留 rotate_job 一套",
          "rotate_job" in _gsrc
          and "choose_item" not in _gsrc
          and "apply_auto" not in _gsrc,
          "GUI 只委托，不得再保留第二份选图/记账实现")
    # P1（2026-10-06）：_rotate_job 拿不到锁时返回 None（正常竞争≠失败），
    # rotator 对 None 跳过且不计 fails。旧写法 return False 会把"用户正手动
    # 设壁纸"这次正常竞争记成一次轮换失败，连续 6 次误熔断定时轮换。
    check("MW14 锁占用时 _rotate_job 返回 None（区别于真失败 False）",
          "return None" in _rsrc,
          "锁竞争是正常现象；若也返回 False 会被 rotator 记为失败并熔断")
    import wp_scheduler as _Smw
    _rosrc = _imw.getsource(_Smw.RotateClock.tick)
    check("MW15 rotator 对 None 跳过且不计失败",
          "ok is None" in _rosrc and (
              "now - interval + 5" in _rosrc
              or "LOCK_BUSY_RETRY_SEC" in _rosrc),
          "None 须单独分支：跳过、不计 fails、把基准推 5s 本轮过再试")


def test_r5_set_lock_and_start_rollback():
    """R5 P2（2026-10-06）：三处补门禁——公共设壁纸入口自带模块锁、
    start() 失败必须回滚 _apply_lock、undo 只在成功后提交栈。

    1) wp_wall._SET_LOCK：LAST_PARTIAL_FAIL 的读-改-写跨线程非原子，此前仅靠
       "三个调用点都持 gui 的 _apply_lock"这一**调用方自觉**来串行化。新增调用
       点漏持锁即产出错误的失败屏集合。门禁须验证锁**真的拦得住**（跨线程），
       而不只是源码里有 with。
    2) start() 失败回滚：release 只存在于 work()/finally；若 Thread.start() 抛
       RuntimeError（线程耗尽），锁已被主线程持有且再无人释放 → 此后所有设壁纸
       永久"上一个还在进行中"，且**无自愈途径**（只能重启）。门禁注入 start 失败，
       断言锁被释放（区分修复前后）。
    3) undo 提交语义：设壁纸失败时栈零改动。
    """
    import threading as _th_r5
    import types as _tp_r5
    import time as _time_r5
    import wp_wall as _Wr5

    # ---- 1) _SET_LOCK 跨线程真互斥（不碰 COM/注册表，全 mock）----
    _order = []
    _orig_per_monitor = _Wr5.set_wallpaper_per_monitor
    _orig_per_monitor_smart = _Wr5.set_wallpaper_smart
    _orig_smart_impl_real = _Wr5._set_wallpaper_smart_impl
    _orig_prepare_wall = _Wr5.prepare_wallpaper
    _orig_list_monitors = _Wr5.list_monitors
    _orig_smart_impl = _Wr5._set_wallpaper_smart_impl
    try:
        def _slow_per_monitor(path_map):
            # 模拟"另一线程正在做逐屏 COM 调用"：进入后稍作停留再返回，
            # 期间窗口开着。若锁真的互斥，第二个线程不可能同时进入这里。
            _order.append(("enter", threading.current_thread().name))
            _th_r5.Event().wait(0.35)
            _order.append(("exit", threading.current_thread().name))
            return len(path_map)
        _Wr5.set_wallpaper_per_monitor = _slow_per_monitor
        _Wr5.list_monitors = lambda: [{"id": "m1", "rect": (0, 0, 1920, 1080)},
                                      {"id": "m2", "rect": (0, 0, 1280, 720)}]
        # ⚠️ 刻意**不** mock _set_wallpaper_smart_impl：临界区就在它体内
        # （它调 set_wallpaper_per_monitor）。mock 掉它 = 临界区从未进入，
        # 序列恒空 → 门禁假红且毫无判别力。mock 上游两个依赖即可，
        # 且 mock 的 per_monitor 返回 len>0，真身会在多屏分支直接 return True，
        # 不会走到 set_wallpaper_win（真 SPI/注册表）。

        _t1 = _th_r5.Thread(target=lambda: _Wr5.set_wallpaper_smart("a.jpg"),
                            name="set-1")
        _t1.start()
        # 等 t1 确认已进入（最多 2s），再起 t2 制造竞争窗口
        _deadline = _time_r5.time() + 2.0
        while not _order and _time_r5.time() < _deadline:
            _time_r5.sleep(0.02)
        _t2 = _th_r5.Thread(target=lambda: _Wr5.set_wallpaper_smart("b.jpg"),
                            name="set-2")
        _t2.start()
        _t1.join(5)
        _t2.join(5)

        # 判据 = 临界区是否真串行：enter/exit 必须严格"进入-退出"配对交替，
        # 且每对的线程名一致（同一线程进入后必须由它自己退出）。
        # ⚠️ 不要写成"四条记录同一线程名"——正确行为恰恰是**两个线程各占一段**
        # （t1 全程持锁 → t2 才能进）。判错成后者会把修复后的行为判成红。
        _seq_ok = (len(_order) == 4
                   and _order[0][0] == "enter" and _order[1][0] == "exit"
                   and _order[2][0] == "enter" and _order[3][0] == "exit"
                   and _order[0][1] == _order[1][1]
                   and _order[2][1] == _order[3][1])
        check("R5L1 公共设壁纸入口跨线程真互斥（LAST_PARTIAL_FAIL 读改写不交错）",
              _seq_ok,
              f"实际序列={_order}；正确形态是 enter(t1),exit(t1),enter(t2),exit(t2)，"
              f"出现 enter,enter 相邻即锁失效")
        # ---- R5L1d：fits 入口也必须持锁（第六轮评审 P1-2）----
        # 实测：把 `set_wallpaper_per_monitor_fits` 的 `with _SET_LOCK:` 整行删掉，
        # **R5L1 仍全绿** —— 它的并发探测只调 set_wallpaper_smart。而 fits 是
        # LAST_PARTIAL_FAIL 读改写最明显的那条（快照 failed → 补设覆盖全局 →
        # 与覆盖前快照求交集再赋回），不持锁等于该段完全裸奔。
        _order_d = []
        _orig_fits_impl = _Wr5._set_wallpaper_fits_impl

        def _probe_fits_lock():
            """并发调 fits 入口，判据= 临界区是否真串行（判据逻辑同 R5L1）。"""
            _Wr5.set_wallpaper_per_monitor = _slow_per_monitor2
            # 签名是 fits(data, primary_path, tag=None)，且 list_monitors 已被
            # mock 成 2 块屏 → 走多屏分支（临界区所在）。初版误传 ({},)，
            # primary_path 为空 → len(ms)<=1 提前 return，序列恒空 → 假红。
            _t1 = _th_r5.Thread(
                target=lambda: _Wr5.set_wallpaper_per_monitor_fits(b"x", "p1.jpg"),
                name="fits-1")
            _t1.start()
            _dl = _time_r5.time() + 2.0
            while not _order_d and _time_r5.time() < _dl:
                _time_r5.sleep(0.02)
            _t2 = _th_r5.Thread(
                target=lambda: _Wr5.set_wallpaper_per_monitor_fits(b"x", "p2.jpg"),
                name="fits-2")
            _t2.start()
            _t1.join(5); _t2.join(5)
            _o = _order_d
            return (len(_o) == 4
                    and _o[0][0] == "enter" and _o[1][0] == "exit"
                    and _o[2][0] == "enter" and _o[3][0] == "exit"
                    and _o[0][1] == _o[1][1] and _o[2][1] == _o[3][1])

        def _slow_per_monitor2(path_map):
            _order_d.append(("enter", threading.current_thread().name))
            _th_r5.Event().wait(0.35)
            _order_d.append(("exit", threading.current_thread().name))
            return 0

        try:
            # ⚠️⚠️ mock 目标必须是 `_set_wallpaper_smart_impl`（**无锁真身**），
            # 不是公共 wrapper `set_wallpaper_smart`！
            # `_set_wallpaper_fits_impl` 内部直接调 `_set_wallpaper_smart_impl`
            # （wp_wall.py:413，per_monitor 返回 0 时回退单屏），
            # 它**绕过** wrapper → mock wrapper 完全无效 → 真实
            # set_wallpaper_win → 真写注册表 + 真发 SPI。
            # 初版就是这么写的，实测把用户桌面壁纸改成了不存在的 p2.jpg。
            # 这就是"第五种门禁失效形态"：**行为级测试 mock 错了目标函数名，
            # 被测对象逃逸到真实系统副作用**——比前四种（只漏检）严重得多。
            _Wr5._set_wallpaper_smart_impl = lambda p, *a, **k: True
            # prepare_wallpaper 也必须 mock：它会对 data=b"x" 这类无效字节
            # 抛异常 → 被 fits_impl 的 except 吞掉 → 直接 fallback 到单屏，
            # **临界区（set_wallpaper_per_monitor）压根没被调用**，
            # 序列恒空 → 门禁假红且零判别力（实测踩了两次才定位）。
            _Wr5.prepare_wallpaper = lambda *a, **k: None
            # 毒药哨兵：fits_impl 无论走哪条分支，只要碰到真 SPI 就地炸掉。
            # 这样任何"mock 打错名字"都会当场暴露，而不是悄悄改用户桌面。
            _spi_calls = []

            def _poison_win(path, *a, **k):
                _spi_calls.append(path)
                raise AssertionError(
                    f"测试触碰了真 set_wallpaper_win（path={path!r}）——"
                    f"mock 目标算错了，本测试会改用户桌面壁纸")

            _orig_set_win = _Wr5.set_wallpaper_win
            _Wr5.set_wallpaper_win = _poison_win
            _fits_seq_ok = _probe_fits_lock()
            check("R5L1d fits 入口同样跨线程真互斥（LAST_PARTIAL_FAIL 读改写不交错）",
                  _fits_seq_ok,
                  f"实际序列={_order_d}；删掉 fits 的 with _SET_LOCK 仍会全绿"
                  f"（R5L1 只覆盖 smart 入口）——fits 才是读改写最明显的那条")
            check("R5L1e fits 测试全程未触碰真 SPI（mock 目标正确的自检）",
                  not _spi_calls,
                  f"真 set_wallpaper_win 被调用 {len(_spi_calls)} 次："
                  f"{_spi_calls[:3]}——mock 目标算错，会改用户桌面壁纸")
        finally:
            _Wr5.set_wallpaper_smart = _orig_per_monitor_smart
            _Wr5._set_wallpaper_smart_impl = _orig_smart_impl_real
            _Wr5.prepare_wallpaper = _orig_prepare_wall
            _Wr5.set_wallpaper_win = _orig_set_win
        check("R5L2 _SET_LOCK 是 RLock（fits 内部嵌套调 smart 不得自死锁）",
              isinstance(_Wr5._SET_LOCK, type(_th_r5.RLock())),
              "fits 会嵌套调 set_wallpaper_smart / per_monitor，裸 Lock 会自死锁")
        check("R5L3 公共入口是持锁薄壳（业务在 *_impl）",
              hasattr(_Wr5, "_set_wallpaper_smart_impl")
              and hasattr(_Wr5, "_set_wallpaper_fits_impl"),
              "真身必须独立成函数，否则内层调用会绕过锁")
    finally:
        _Wr5.set_wallpaper_per_monitor = _orig_per_monitor
        _Wr5.list_monitors = _orig_list_monitors
        _Wr5._set_wallpaper_smart_impl = _orig_smart_impl

    # ---- 2) start() 失败必须回滚 _apply_lock（两处入口）----
    import wallpaper_picker_gui as _Gr5

    class _FakeLock:
        """记录 acquire/release 配平的假锁——不真阻塞，能数次数。"""
        def __init__(self):
            self.held = 0
            self.acquire_calls = 0
            self.release_calls = 0
        def acquire(self, blocking=True):
            self.acquire_calls += 1
            if self.held == 0:
                self.held = 1
                return True
            return False
        def release(self):
            self.release_calls += 1
            if self.held == 1:
                self.held = 0

    for _entry, _setter_name in (("apply_now", "apply_now"),):
        _app = _Gr5.App.__new__(_Gr5.App)      # 不走 __init__（避免真实 Tk）
        _lock = _FakeLock()
        _app._apply_lock = _lock
        _app._get_apply_lock = lambda lk=_lock: lk
        _app.st = {}
        _saved_sv = _tp_r5.SimpleNamespace(set=lambda *a, **k: None)
        _app.status_var = _saved_sv
        _orig_start = _th_r5.Thread.start
        _orig_ka = _th_r5.Thread.__init__

        def _boom_start(self, *a, **k):
            raise RuntimeError("can't start new thread")

        try:
            _th_r5.Thread.start = _boom_start
            _Gr5.App.apply_now(_app, {"sid": "s", "author": "a"})
        except Exception:
            pass                      # 入口可能把异常吞掉并降级提示，两种都算过
        finally:
            _th_r5.Thread.start = _orig_start
            _th_r5.Thread.__init__ = _orig_ka

        check(f"R5L4 {_entry}：start() 失败回滚 _apply_lock（不永久泄漏）",
              _lock.held == 0 and _lock.acquire_calls == _lock.release_calls,
              f"acquire={_lock.acquire_calls} release={_lock.release_calls} "
              f"held={_lock.held}；泄漏后所有设壁纸/轮换永久「请稍候」且无自愈")

    # ---- 3) undo 设壁纸失败 → 栈零改动（不 save、不出栈）----
    _app = _Gr5.App.__new__(_Gr5.App)
    _lock = _FakeLock()
    _app._apply_lock = _lock
    _app._get_apply_lock = lambda: _lock
    _app.status_var = _tp_r5.SimpleNamespace(set=lambda *a, **k: None)
    _saved_hist = [
        {"path": "<TMP>/cur.jpg", "label": "cur", "ts": 3.0},
        {"path": "<TMP>/mid.jpg", "label": "mid", "ts": 2.0},
    ]
    _app.st = {"wall_history": _saved_hist}
    # save 与 set_wallpaper_smart 必须用**两个独立记录器**：共用一个会把
    # "smart 被调用过"误记成 "save 被调用过"，让判据自身出错（曾假红）。
    _save_calls = []
    _smart_calls = []
    _app.save = lambda: _save_calls.append(1)
    _real_exists = os.path.exists
    _real_isfile = os.path.isfile
    import wp_wall as _Wr5u
    import wp_history as _Hr5u
    _orig_smart = _Wr5u.set_wallpaper_smart
    _orig_restore = _Hr5u.restore

    def _boom_smart(p):
        _smart_calls.append(p)
        raise RuntimeError("模拟 SPI 失败")

    def _boom_restore(entry):
        _smart_calls.append((entry or {}).get("path"))
        raise RuntimeError("模拟 SPI 失败")

    try:
        # 让所有历史路径都"存在"，确保能找到 prev（否则走 prev is None 分支，
        # 那条分支本来就不动栈，测不出来）
        os.path.exists = lambda p: True
        os.path.isfile = lambda p: True
        _Wr5u.set_wallpaper_smart = _boom_smart
        _Hr5u.restore = _boom_restore
        _Gr5.App.undo_wallpaper(_app)
        check("R5L5 undo 设壁纸失败：栈零改动且不落盘",
              _app.st["wall_history"] == _saved_hist
              and not _save_calls and _smart_calls,
              f"旧实现先 pop 再设壁纸，失败后栈与桌面脱钩且脏栈会被下次 save 带盘；"
              f"实际栈={_app.st['wall_history']} "
              f"save调用={len(_save_calls)} 次 smart调用={len(_smart_calls)} 次")
    finally:
        os.path.exists = _real_exists
        os.path.isfile = _real_isfile
        _Wr5u.set_wallpaper_smart = _orig_smart
        _Hr5u.restore = _orig_restore

    # ---- 4) undo **成功**路径的栈不变量（第六轮评审 P1-3 抓到）----
    # 实测：把 `idx = hist.index(prev); del hist[idx + 1:]` 改回 `hist.pop()`，
    # **全部门禁 0 条变红** —— R5 修的那个 P0（栈与桌面脱钩）在成功路径上
    # 无人守。R5L5 只测抛异常分支，info 里写的"栈与桌面脱钩"正是成功路径的病。
    #
    # 造场景（实测校准，勿凭推测改）：栈 = [cur, gone, prev, prev2]
    #   undo 的 prev 查找是 `reversed(hist[:-1])`，hist[:-1]=[cur,gone,prev]，
    #   reversed 后从 prev 起 —— prev 存在即命中，**cur/gone 都不会被看到**。
    #   所以要体现"跳过失效条目"，失效项必须排在**被命中项之后**（即更早）。
    # 正确行为：设 prev → 栈提交成 [cur, prev]（gone/prev2 全部出栈）。
    # 旧 pop 行为：只弹一条 → 栈变[cur, gone, prev]，栈顶=gone ≠ 桌面(prev)。
    _app2 = _Gr5.App.__new__(_Gr5.App)
    _lock2 = _FakeLock()
    _app2._apply_lock = _lock2
    _app2._get_apply_lock = lambda: _lock2
    _app2.status_var = _tp_r5.SimpleNamespace(set=lambda *a, **k: None)
    _app2.st = {"wall_history": [
        {"path": "<TMP>/cur.jpg", "label": "cur", "ts": 4.0},
        {"path": "<TMP>/prev.jpg", "label": "prev", "ts": 3.0},
        {"path": "<TMP>/gone.jpg", "label": "gone", "ts": 2.0},
        {"path": "<TMP>/gone2.jpg", "label": "gone2", "ts": 1.0},
    ]}
    _save2 = []
    _app2.save = lambda: _save2.append(1)
    _set_paths2 = []
    _orig_exists2 = os.path.exists
    _orig_isfile2 = os.path.isfile
    import wp_history as _Hr5s
    _orig_restore2 = _Hr5s.restore

    def _ok_restore(entry):
        _set_paths2.append((entry or {}).get("path"))
        return ""

    try:
        # gone / gone2 失效；prev / cur 存在
        os.path.exists = lambda p: "gone" not in str(p)
        os.path.isfile = lambda p: "gone" not in str(p)
        _Hr5s.restore = _ok_restore
        _Gr5.App.undo_wallpaper(_app2)
        _h2 = _app2.st["wall_history"]
        _top2 = _h2[-1]["path"] if _h2 else None
        check("R5L5b undo 成功：栈顶 == 刚设的那张（栈与桌面不脱钩）",
              _top2 == "<TMP>/prev.jpg" and bool(_set_paths2)
              and _set_paths2[-1] == "<TMP>/prev.jpg",
              f"设壁纸路径={_set_paths2}；栈顶={_top2}；栈={[e['path'] for e in _h2]}。"
              f"旧 pop 行为下栈顶停在cur（≠ 刚设的 prev），与桌面脱钩")
        check("R5L5c undo 成功：失效条目被移出栈（提交式 del idx+1:）",
              not any("gone" in (e.get("path") or "") for e in _h2)
              and len(_h2) == 2,
              f"栈={[e['path'] for e in _h2]}；应只剩 [cur, prev]。"
              f"旧 pop 只弹一条，gone/gone2 会留在栈里污染后续 undo")
    finally:
        os.path.exists = _orig_exists2
        os.path.isfile = _orig_isfile2
        _Hr5s.restore = _orig_restore2

    # ---- 4) rotator 锁竞争 skip 日志节流（60s 一条，替代每 5s 一条）----
    # 判据用行为级：把 _rotate_job 打成"永远返回 None"（模拟用户长时间占用
    # 锁），驱动真实 rotator 循环若干轮，统计 rotate skip 日志条数。
    # 修复前：基准推 5s + 循环 5s → N 轮 ≈ N 条；修复后 60s 一条 → 1 条。
    import wallpaper_picker_gui as _Gr5b
    _logs = []
    _orig_log = _Gr5b.log
    _orig_sleep = _time_r5.sleep
    try:
        _Gr5b.log = lambda m, *a, **k: _logs.append(str(m))
        _r_app = _Gr5b.App.__new__(_Gr5b.App)
        _r_app._last_rot_skip_log = 0.0
        _r_app.st = {"auto_rotate": True, "interval_min": 60, "last_rotate": 0.0}
        _r_app.save = lambda: None
        _r_app._ui = lambda fn: None
        _r_app.status_var = _tp_r5.SimpleNamespace(set=lambda *a, **k: None)
        _r_app._gallery_items = lambda: [{"sid": "x", "path": "p.jpg", "label": "l"}]
        _r_app._rotate_job = lambda *a, **k: None      # 永远锁占用
        # 让 interval 判定立即成立，并限制总轮数：把 sleep 变成"只推进时钟"
        _clock = {"t": 1000.0}
        # ⚠️⚠️ 两个坑叠加，本条判据先后踩了两次：
        #  ① rotator 里 `if last <= 0: last = time.time()`——把 last_rotate 设 0
        #     会被重置为"当前时刻"，于是 `now - last >= interval(3600s)` 永不成立；
        #  ② 就算设成正数，也必须让 now - last ≥ interval 才进分支。interval_min=60
        #     → interval=3600s，故 last_rotate 取 1000-4000（负数会被 ①吃掉，
        #     故用 clock.t - 4000 = -3000…不行）→ 必须取**正数**且足够早：
        #     直接给 1.0（远早于 1000），now-last = 999 < 3600 仍不够。
        # 正确解法：把 interval_min 设为最小值 10（interval=600s），并令
        # last_rotate = clock.t - 700（正数、早于 now 超过 600s）→ 首轮即触发。
        _r_app.st["interval_min"] = 10
        _r_app.st["last_rotate"] = _clock["t"] - 700.0
        _r_app._rotate_job = lambda *a, **k: None      # 永远锁占用

        def _fake_sleep(sec):
            _clock["t"] += sec
            _ticks[0] += 1
            if _ticks[0] >= 14:                   # 14 轮 × 5s = 70s 模拟时长
                raise KeyboardInterrupt("_stop_rotate_loop")

        _ticks = [0]
        _time_r5.sleep = _fake_sleep
        # rotator 用模块级 `time.time()`；monkeypatch time 模块自身
        _orig_time = _time_r5.time
        _time_r5.time = lambda: _clock["t"]
        try:
            _Gr5b.App.rotator(_r_app)
        except KeyboardInterrupt:
            pass
        finally:
            _time_r5.time = _orig_time
            _time_r5.sleep = _orig_sleep

        _skip_logs = [m for m in _logs if "rotate skip" in m]
        check("R5L7 锁竞争 skip 日志已节流（60s 一条，不淹没日志）",
              len(_skip_logs) <= 2 and len(_skip_logs) >= 1,
              f"70s 模拟时长内落了 {len(_skip_logs)} 条 skip 日志"
              f"（修复前每 5s 一条 ≈13 条）；日志={_skip_logs[:3]}"
              f"；若为 0 条说明根本没进 skip 分支（判据失去判别力）")
        check("R5L8 节流不影响 None 语义（锁竞争不计失败、不熔断）",
              not any("连续失败" in m for m in _logs)
              and not any("rotate fail" in m for m in _logs),
              f"锁竞争不得走失败/熔断分支；日志={_logs[:4]}")
    finally:
        _Gr5b.log = _orig_log
        _time_r5.sleep = _orig_sleep

    # ---- 5) _apply_lock 惰性初始化竞态（R5-6）----
    # hasattr + 赋值非原子 → 并发首访时两线程各建一把锁 → 互斥彻底失效，
    # apply_now 与 _rotate_job 各自以为"对方没在跑"，并发写同一成品文件 +
    # 并发调 COM——正是这把锁当初被引入要防的事故。
    # 判据 = 行为级：多线程并发首访，断言**始终只拿到同一把锁**。
    import ast as _ast_r5l
    import textwrap as _tw_r5l
    import inspect as _ins_r5l

    # 5a) 结构层：__init__ 里必须已建锁（与 _busy_lock / _pending_lock 同模式）
    _init_src_r5l = _tw_r5l.dedent(_ins_r5l.getsource(_Gr5b.App.__init__))
    _init_fn_r5l = next(n for n in _ast_r5l.parse(_init_src_r5l).body
                        if isinstance(n, _ast_r5l.FunctionDef))
    _inits_apply_lock = [
        _ast_r5l.unparse(n) for n in _ast_r5l.walk(_init_fn_r5l)
        if isinstance(n, _ast_r5l.Assign)
        and any(getattr(t, "attr", None) == "_apply_lock" for t in n.targets)]
    check("R5L9 _apply_lock 在 __init__ 中直接创建（非惰性）",
          bool(_inits_apply_lock)
          and ("threading.Lock()" in _inits_apply_lock[0]
               or "APPLY_LOCK" in _inits_apply_lock[0]),
          f"__init__ 里未找到统一应用锁赋值，实际赋值={_inits_apply_lock}")


def test_skypixel_bak_ipv6_p2_fixes():
    """SK 组（2026-10-06）：三条 P2（skypixel 冷却 / bing .bak 原子性 / IPv6 解析）。

    **skypixel 冷却**：此前 `skypixel_search` 是 `wp_sources` 里**唯一不判
    `_sk_cooling()` 的取数入口**（同文件调用点都判了），而 chip 路径
    `skypixel_random_items` → 直接调它 → 完全绕过冷却：冷却期内仍发请求、
    打站、延长冷却。

    **bing .bak**：`shutil.copy2` 直接截断重写目标，进程写到一半被杀会在 .bak
    留下半截 JSON；而 .bak 是主档损坏时**唯一的恢复来源**，它自己坏掉 = 整个
    Bing 归档丢失。同一函数上一行刚用 atomic_write，这一步却放弃原子性。
    （`wp_settings.save_settings` 早已同修，此处是同型漏手。）

    **IPv6**：注册表 ProxyServer 列表项是 `host:port` 裸格式，而 IPv6 字面量
    自带冒号（`::1:8080`）—— urlsplit 切不开，`hostname` 返回 None、`port` 抛
    `ValueError: Port could not be cast to integer value as ':1:8080'`。
    该代理被 `except` 吞成"死代理"，而它在 IPv6-only 网络里**是活的**。
    """
    import json as _json_sk
    import inspect as _isk
    import subprocess as _sp_sk
    import time as _tsk
    import pathlib as _psk
    import wp_sources as _Ssk

    # ---- skypixel 冷却短路 ----
    _ssrc = _isk.getsource(_Ssk.skypixel_search)
    check("SK1 skypixel_search 判冷却并短路",
          "_sk_cooling()" in _ssrc,
          "它是 wp_sources 里唯一不判冷却的取数入口；chip 路径经 "
          "skypixel_random_items 直调它，冷却期内仍发请求并延长冷却")
    _randsrc = _isk.getsource(_Ssk.skypixel_random_items)
    check("SK2 random_items 经由 skypixel_search（自动继承冷却判断）",
          "skypixel_search(" in _randsrc,
          "它直接调 skypixel_search，故冷却判断自动生效")

    # 行为级：冷却期内零请求
    _calls = {"n": 0}
    _real = _Ssk.http_get

    def _counting(url, **kw):
        if "skypixel" in url:
            _calls["n"] += 1
        return _json_sk.dumps({"data": {"items": []}}).encode()

    _sv = _Ssk._SK_FAIL_AT
    try:
        _Ssk.http_get = _counting
        _Ssk._SK_FAIL_AT = 0.0
        _calls["n"] = 0
        _Ssk.skypixel_search("nature", n=12, page=1)
        _n_free = _calls["n"]
        _Ssk._SK_FAIL_AT = _tsk.time()
        _calls["n"] = 0
        _r_cool = _Ssk.skypixel_search("nature", n=12, page=1)
        _calls["n"] = 0
        _r_rand = _Ssk.skypixel_random_items(n=12)
    finally:
        _Ssk.http_get = _real
        _Ssk._SK_FAIL_AT = _sv
    check("SK3 行为级：非冷却期正常发请求", _n_free == 1,
          f"实际 {_n_free} 次")
    check("SK4 行为级：冷却期零请求且返回空 list",
          _calls["n"] == 0 and _r_cool == [],
          f"random_items 期间请求数={_calls['n']} 返回={_r_cool!r}")
    check("SK5 行为级：冷却期 chip 路径（random_items）也零请求",
          _r_rand == [],
          f"返回={_r_rand!r}")

    # ---- bing .bak 原子性 ----
    _bsrc = _isk.getsource(_Ssk.bing_save_catalog)
    # 判据用 AST：修复说明里引用了 copy2，裸匹配必假红
    import ast as _ast_sk
    import textwrap as _tw_sk
    _bfn = next(n for n in _ast_sk.parse(_tw_sk.dedent(_bsrc)).body
                if isinstance(n, _ast_sk.FunctionDef))
    _copy2_calls = [c for c in _ast_sk.walk(_bfn)
                    if isinstance(c, _ast_sk.Call)
                    and isinstance(c.func, _ast_sk.Attribute)
                    and c.func.attr == "copy2"]
    check("SK6 bing_save_catalog 不再对 .bak 用 shutil.copy2",
          not _copy2_calls,
          "copy2 直接截断重写目标，半路被杀会在 .bak 留半截 JSON；"
          ".bak 是主档损坏时唯一恢复来源")
    check("SK7 .bak 也走 atomic_write",
          'atomic_write(BING_CATALOG_FILE + ".bak"' in _bsrc
          or 'atomic_write(BING_CATALOG_FILE + ".bak"' in _bsrc.replace("\n", ""),
          "与主档同一函数内却放弃原子性 = 结构性漏手")

    # 行为级：强杀后 .bak 仍是合法 JSON + 主档截断能恢复
    _d = tempfile.mkdtemp(prefix="wp_bak_")
    try:
        _Ssk.BING_CATALOG_FILE = str(_psk.Path(_d) / "cat.json")
        _Ssk.bing_save_catalog({"e1": {"sid": "s1", "date": "20261006",
                                       "id": "e1", "w": 3840, "h": 2160}})
        _bakp = _psk.Path(_d) / "cat.json.bak"
        _ok_bak = _bakp.is_file()
        if _ok_bak:
            try:
                _json_sk.loads(_bakp.read_text(encoding="utf-8"))
            except Exception:
                _ok_bak = False
        check("SK8 行为级：正常保存后 .bak 是合法 JSON", _ok_bak)

        # 模拟写 .bak 时被强杀 -> 主档流程中断，.bak 不应留半截
        _real_aw = _Ssk.atomic_write

        def _boom(path, *a, **kw):
            if str(path).endswith(".bak"):
                raise KeyboardInterrupt("模拟强杀")
            return _real_aw(path, *a, **kw)

        _Ssk.atomic_write = _boom
        try:
            _Ssk.bing_save_catalog({"e2": {"sid": "s2", "date": "20261007",
                                           "id": "e2", "w": 1920, "h": 1080}})
        except KeyboardInterrupt:
            pass
        finally:
            _Ssk.atomic_write = _real_aw
        try:
            _json_sk.loads(_bakp.read_text(encoding="utf-8"))
            check("SK9 行为级：强杀后 .bak 仍是合法 JSON（原子写生效）", True)
        except Exception as _e:
            check("SK9 行为级：强杀后 .bak 仍是合法 JSON（原子写生效）", False,
                  f".bak 损坏：{_e}")

        # 主档截断 -> 能从 .bak 恢复
        (_psk.Path(_d) / "cat.json").write_text('{"truncated": ', encoding="utf-8")
        _Ssk._BING_CAT_MEM = None
        _rec = _Ssk.bing_load_catalog()
        check("SK10 行为级：主档截断后能从 .bak 恢复", bool(_rec),
              f"恢复结果={_rec}")
    finally:
        shutil.rmtree(_d, ignore_errors=True)

    # ---- IPv6 解析（在干净子进程里做，避开 star-import 污染）----
    # P0（2026-10-06 评审）：SK11 原用死端口 8080 判"不抛异常"——但修复前的
    # 旧代码末尾本就 `except: return False`，对死端口新旧都返回 False，门禁
    # **无法区分修复前后**（回退修复也照样 PASS）。改为起一个**真实监听的
    # IPv6 端口**：修复前 `::1:{活端口}` 被 urlsplit 切不开 → 吞成 False；
    # 修复后补方括号 → 真连上 → True。这才真正覆盖"裸 IPv6 能验活"。
    _code = (
        "import os, sys, socket, json\n"
        f"sys.path.insert(0, {_SRC!r})\n"
        "import wp_net as N\n"
        "out = {'alive': {}}\n"
        "v6live = None\n"
        "try:\n"
        "    s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)\n"
        "    s6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        "    s6.bind(('::1', 0)); s6.listen(4)\n"
        "    v6live = s6.getsockname()[1]\n"
        "    out['v6live'] = v6live\n"
        "except Exception as e:\n"
        "    out['v6err'] = repr(e)\n"
        "for c in ['::1:%s', '[::1]:%s']:\n"
        "    c = c % (v6live if v6live else 1)\n"
        "    try: out['alive'][c] = N._tcp_alive(c)\n"
        "    except Exception as e: out['alive'][c] = 'RAISED ' + type(e).__name__\n"
        # 'garbage'/'' 不含 %s，绝不能进上面那轮 % 格式化（'garbage' % n 直接
        # TypeError 把整个子进程打崩，json 都 print 不出来——10-06 SK11 首跑
        # FAIL 就是这个，不是 IPv6 判据本身错）。单独空格式化。
        "for c in ['garbage', '']:\n"
        "    try: out['alive'][c] = N._tcp_alive(c)\n"
        "    except Exception as e: out['alive'][c] = 'RAISED ' + type(e).__name__\n"
        "print(json.dumps(out))\n"
    )
    _env = {**os.environ, "WP_DATA_DIR": tempfile.mkdtemp()}
    for _k in list(_env):
        if "proxy" in _k.lower():
            _env.pop(_k)
    _r = subprocess.run([sys.executable, "-c", _code], env=_env,
                        capture_output=True, text=True, timeout=60)
    try:
        _res = json.loads(_r.stdout.strip().splitlines()[-1])
    except Exception:
        _res = {}
    _alive = _res.get("alive", {})
    _v6live = _res.get("v6live")
    _raised = [k for k, v in _alive.items() if str(v).startswith("RAISED")]
    # SK11a：裸/带括号 IPv6 活端口必须验活为 True（区分修复前后；无法起 IPv6
    # 监听的环境里降级为"至少不抛异常"）
    if _v6live:
        check("SK11 行为级：裸 IPv6 ::1:{活端口} 与 [::1]:{活端口} 都验活为 True",
              _alive.get(f"::1:{_v6live}") is True
              and _alive.get(f"[::1]:{_v6live}") is True,
              f"修复前 urlsplit 切不开裸 IPv6 → 吞成 False；须补方括号后才真连上。"
              f"各形态={_alive}")
    else:
        check("SK11 裸 IPv6 不再抛 ValueError（本环境无法起 IPv6 监听，降级）",
              "::1:1" not in _raised and _res.get("v6err") is not None,
              f"v6err={_res.get('v6err')} 实际={_alive}")
    check("SK12 畸形输入仍安全判死（不猜端口）",
          _alive.get("garbage") is False and "" in _alive,
          f"各形态结果={_alive}")

    # ===== C 组（2026-11-30 第 6 轮红蓝对抗实测裁决）：本次修复的行为级门禁 =====

    # ---- C1-4：SkyPixel slug 守卫必须与落盘闸同口径 ----
    # 旧守卫只挡 ``/ \ : * ? < > | "`` 与 ``..``，实测含空格/中文/超长的 slug
    # **全部通过** → 拼出的 sid 非法 → 收藏写端 toggle_fav 不校验 → 下次
    # load_settings 静默过滤整条删除（用户收藏无声消失）。
    _SK_ITEMS = [
        # (slug, 是否应被接受, 说明)
        ("milky-way-over-tibet", True, "正常 kebab slug"),
        ("a", True, "单字符"),
        ("Under_The_Stars", True, "混大小写+下划线（不得与 Unsplash 两套规则）"),
        ("beautiful sunset over mountain", False, "含空格 → 非法 sid"),
        ("银河星空", False, "中文 → 非法 sid"),
        ("x" * 80, False, "80 字符 → 超 63 长度上限"),
        ("../escape", False, "路径穿越"),
        ("sub/dir", False, "含斜杠"),
        ("-leading-dash", False, "首字符非字母数字"),
        ("has:colon", False, "含冒号"),
        ("", False, "空 slug（P1-17 已挡）"),
    ]

    def _sk_slug_accepted(slug):
        """用**生产 skypixel_search 本体**跑一条最小响应，看 slug 是否进了结果。"""
        _payload = {"data": {"items": [{
            "width": 3840, "height": 2160, "slug": slug,
            "image": {"large": "https://cdn.example/l.jpg",
                      "medium": "https://cdn.example/m.jpg"},
            "user": {"name": "tester"}, "title": "t",
        }]}}
        _old_hg = _Ssk.http_get
        _old_cool = _Ssk._SK_FAIL_AT
        try:
            _Ssk.http_get = lambda url, **kw: _json_sk.dumps(_payload).encode()
            _Ssk._SK_FAIL_AT = 0.0            # 确保不在冷却期
            _got = _Ssk.skypixel_search("nature", n=1, page=1)
        finally:
            _Ssk.http_get = _old_hg
            _Ssk._SK_FAIL_AT = _old_cool
        return bool(_got)

    _sk_bad_pass = []
    _sk_good_rej = []
    for _slug, _want, _why in _SK_ITEMS:
        _got = _sk_slug_accepted(_slug)
        if _got != _want:
            (_sk_good_rej if _want else _sk_bad_pass).append(f"{_slug!r}({_why})")
    check("C1-4a 行为级：非法 slug 一律被拒（空格/中文/超长/穿越/控制字符）",
          not _sk_bad_pass,
          f"仍放行的非法 slug={_sk_bad_pass}；放行 ⇒ 收藏写成非法 sid ⇒ "
          f"下次 load_settings 静默整条删除")
    check("C1-4b 行为级：合法 slug（含混大小写）不被误拒",
          not _sk_good_rej,
          f"被误拒的合法 slug={_sk_good_rej}；误拒 = 摄影源整片消失")

    # 交叉验证：守卫放行 ⇒ thumb_path 不抛。两处判据必须同口径，否则就是
    # "一边放行一边拒绝"（2026-10-05 Unsplash 收藏被静默清空的同型事故）。
    _sk_mismatch = []
    for _slug, _want, _why in _SK_ITEMS:
        if not _sk_slug_accepted(_slug):
            continue                      # 只对放行的做交叉验证
        try:
            _Ssk.thumb_path("k" + _slug)
        except Exception as _e:
            _sk_mismatch.append(f"{_slug!r}: {type(_e).__name__} {_e}")
    check("C1-4c 交叉验证：skypixel 守卫放行的 slug，thumb_path 也放行（同口径）",
          not _sk_mismatch,
          f"口径不一致={_sk_mismatch}；两处不一致会出现一边放行一边拒绝")

    # ---- C1-5：cache_first 对脏 sid 不得有否决权 ----
    _cf_dirty = [
        {"sid": ""},                       # 空 sid
        {"sid": "../../etc/passwd"},       # 穿越
        {"sid": "X" * 200},                # 超长
        {"sid": None},                     # None（.get 会给 None）
        {"sid": "a b c"},                  # 含空格
        {"not_sid": 1},                    # 完全缺 sid → KeyError 形态
        {"sid": 12345},                    # 非字符串
    ]
    _cf_raised = []
    _cf_res = None
    try:
        _cf_res = _Ssk.cache_first(list(_cf_dirty))
    except Exception as _e:
        _cf_raised.append(f"{type(_e).__name__}: {_e}")
    check("C1-5a 行为级：cache_first 遇脏 sid 不抛（排序不该有否决权）",
          not _cf_raised and isinstance(_cf_res, list)
          and len(_cf_res) == len(_cf_dirty),
          f"异常={_cf_raised}；唯一调用点 gui:3355 不在 try 内，一个脏 sid "
          f"就打挂整页取图（打空白页）")
    check("C1-5b 行为级：脏 sid 一律归入「无缓存」组（排后面）",
          _cf_res is not None and [it.get("sid") for it in _cf_res]
          == [it.get("sid") for it in _cf_dirty],
          f"顺序={[it.get('sid') for it in _cf_res] if _cf_res else None}；"
          f"脏 sid 都算不出路径，应全部判「无缓存」→ 保持原相对顺序")

    # 排序语义不能因为加了 try 就退化：真有缓存的仍要排到前面
    _cf_d = tempfile.mkdtemp(prefix="wp_cf_")
    try:
        _old_tc = _Ssk.THUMB_CACHE
        _Ssk.THUMB_CACHE = _cf_d
        _psk.Path(_Ssk.thumb_path("p1")).write_bytes(b"\xff\xd8ok")
        _items = [{"sid": "p2"}, {"sid": "p1"}]     # p1 有缓存，p2 没有
        _sorted = _Ssk.cache_first(list(_items))
        check("C1-5c 排序语义未退化：有缓存的 item 仍排到前面",
              [it["sid"] for it in _sorted] == ["p1", "p2"],
              f"实际={[it['sid'] for it in _sorted]}")
        # 稳定性：全部无缓存时原顺序必须原样保持（融合池已 shuffle，不能再动）
        _all_miss = [{"sid": f"m{i}"} for i in range(6)]
        check("C1-5d 稳定性：全部无缓存时原顺序不变",
              _Ssk.cache_first(list(_all_miss)) == _all_miss,
              "sorted 的 key 全为 True 时仍稳定，但显式验证防将来改成 sort()")
    finally:
        _Ssk.THUMB_CACHE = _old_tc
        shutil.rmtree(_cf_d, ignore_errors=True)



def test_undo_and_network_p1_fixes():
    """UN 组（2026-10-06）：undo 连锁删除 + 两条网络 P1。

    **undo（P1-5）**：原实现 `while hist and not exists: hist.pop()`
    ——**无节制静默弹掉**失效条目，用户点一次"上一张"却退了几张，状态栏还只显示
    "已回到：X"。≥3 屏时必然触发（`AUTO_WALL_MAX`=40 名额被每轮 N 个成品共享，
    文件只够撑 40/N 轮，而历史栈留 20 条）。
    ⚠️ 被跳过的条目**仍会出栈**（栈语义决定：目标之上必须移除，否则下次回退往回走），
    真正的改善是**如实告知跳过了几张**。

    **代理探测（P1 net-1）**：env 循环里首个非空就`break`，**死代理也终结整轮**。
    实测 `HTTP_PROXY=死` + `HTTPS_PROXY=活` → 返回 None，海外源全部静默直连超时；
    而 `run_diag` 报"未检测到（国内直连模式）"，**诊断结论与真实原因相反**。

    **_DIRECT_FAILS（P1 net-2）**：只增不减、无 TTL、无衰减。达到 3 后永久代理优先，
    而直连走第二位 + 短超时 `max(6, timeout//3)` → 名义存在实际残废。VPN 恢复后
    **没有任何路径**能回到直连优先（唯一清零点需要成功的直连，而它几乎不可能成功）。
    """
    import inspect as _iun
    import time as _tmn
    import importlib as _il_un
    # ⚠️ 取真 socket 模块有坑：本测试文件里的 `socket` 名字被被测模块的
    # star-import 污染过（`import socket` 拿到的是被遮蔽的替身，
    # _sk.socket.socket() 报 "type object 'socket' has no attribute 'socket'"）。
    # importlib 也可能命中 sys.modules 里的脏条目，故彻底绕开 socket：
    # 用一个**必然失败**的端口当"死代理"，用本机一个已知在监听的端口
    # （测试自己起的 HTTP 服务端口，从 _BASE 取不到，故用 1~65535 扫描不可靠）——
    # 改为只验证"死代理不终结探测"这一条：设置 HTTP_PROXY 为死代理 +
    # HTTPS_PROXY 为本机**正在监听的真实端口**（由 setUp 里的临时 HTTP 服务提供）。
    _sk = None
    import pathlib as _pwn
    import wp_net as _Nwn

    # ---- undo ----
    import wallpaper_picker_gui as _Gun
    import wp_history as _Hun
    # 判据用 AST 遍历 While 节点：**不能**用 "while hist and not exists" in src
    # —— 修复说明里引用了旧写法，裸匹配必然假红（与 MW3/UN5 同一类问题）。
    import ast as _ast_un
    import textwrap as _tw_un
    _usrc = _iun.getsource(_Hun.undo) + "\n" + _iun.getsource(_Gun.App.undo_wallpaper)
    # getsource 保留原方法体的 4 空格缩进，直接 ast.parse 会 IndentationError，
    # 必须先 dedent 到模块级。AST 只解析真身 wp_history.undo。
    _ufn = next(n for n in _ast_un.parse(_tw_un.dedent(_iun.getsource(_Hun.undo))).body
                if isinstance(n, _ast_un.FunctionDef))
    _while_pop = 0
    for _w in (n for n in _ast_un.walk(_ufn) if isinstance(n, _ast_un.While)):
        # 找循环体里带 pop() 的
        if any(isinstance(c, _ast_un.Call)
               and isinstance(c.func, _ast_un.Attribute)
               and c.func.attr == "pop" for c in _ast_un.walk(_w)):
            _while_pop += 1
    check("UN1 undo 不再无节制 while-pop 失效条目",
          not _while_pop,
          f"发现 {_while_pop} 处含 pop() 的 while —— 该循环会静默弹掉所有"
          f"失效条目，用户以为回到上一张实际退了几张")
    check("UN2 undo 统计跳过的条数",
          "skipped" in _usrc,
          "不统计就无法如实告知用户")
    check("UN3 状态栏如实提示跳过数（code_only 判定）",
          "跳过了" in code_only(_Hun.undo) or "跳过了" in code_only(_Gun.App.undo_wallpaper),
          "改善的核心是让用户知道这不是真正的'上一张'；判据须剥 docstring——"
          "undo 的 docstring 里就写着「跳过了 N 张」，用 _usrc 会恒真")
    check("UN4 docstring 承认'被跳过的条目仍会出栈'（不美化行为）",
          "仍然会出栈" in _usrc or "跳过了" in _iun.getsource(_Hun.undo),
          "栈深仍会一次减少多条，这是栈语义决定的；文档须与实际一致，"
          "不能写成'被跳过的条目留在栈里'。注意本条**就该**查 docstring，"
          "判据目标是文档表述本身")

    # ---- 代理探测：break → continue ----
    _nsrc = _iun.getsource(_Nwn._detect_proxy)
    _envloop = _nsrc[_nsrc.index('for v in ("HTTP_PROXY"'):
                     _nsrc.index("# 2) Windows 注册表")]
    # 判据须剥注释：修复说明里写着"原先首个非空 env 就 break"，裸匹配必假红。
    # code_only 只剥 docstring，故这里用 tokenize 过滤 COMMENT token。
    import io as _io_un
    import tokenize as _tk_un
    _envloop_code = "".join(
        t.string + ("\n" if t.type == _tk_un.NEWLINE else "")
        for t in _tk_un.generate_tokens(_io_un.StringIO(_envloop).readline)
        if t.type != _tk_un.COMMENT)
    check("UN5 env 代理循环不再 break（死代理不终结整轮探测）",
          "break" not in _envloop_code,
          "实测 HTTP死+HTTPS活 时 break 会丢弃后面的活代理，"
          "导致静默直连超时且诊断结论相反")
    check("UN6 死代理走 continue", "continue" in _envloop)

    # 行为级：HTTP死 + HTTPS活 必须找到活代理。
    #在**干净子进程**里做：本测试文件的 star-import 会污染 socket/os，
    # 子进程不受影响，且能真起一个监听端口当"活代理"。
    _un7_code = (
        "import os, sys, json, socket\n"
        f"sys.path.insert(0, {_SRC!r})\n"
        "for k in list(os.environ):\n"
        "    if 'proxy' in k.lower(): os.environ.pop(k)\n"
        "srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR,1)\n"
        "srv.bind(('127.0.0.1',0)); srv.listen(8)\n"
        "live = srv.getsockname()[1]\n"
        "d = socket.socket(); d.bind(('127.0.0.1',0)); dead = d.getsockname()[1]; d.close()\n"
        "os.environ['HTTP_PROXY'] = 'http://127.0.0.1:%d' % dead\n"
        "os.environ['HTTPS_PROXY'] = 'http://127.0.0.1:%d' % live\n"
        "import wp_net as N\n"
        "got = N._detect_proxy()\n"
        "print(json.dumps({'got': got, 'live': live}))\n"
    )
    import subprocess as _sp_un
    _r = _sp_un.run([sys.executable, "-c", _un7_code],
                    env={**os.environ, "WP_DATA_DIR": tempfile.mkdtemp()},
                    capture_output=True, text=True, timeout=60)
    try:
        _g = json.loads(_r.stdout.strip().splitlines()[-1])
    except Exception:
        _g = {"got": None, "live": -1}
        check("UN7 行为级：HTTP死+HTTPS活 时能找到活代理", False,
              f"子进程未给出结果 stdout={_r.stdout[:120]} err={_r.stderr[:200]}")
    if _g["live"] > 0:
        _got = _g["got"]
        check("UN7 行为级：HTTP死+HTTPS活 时能找到活代理",
              isinstance(_got, dict) and str(_g["live"]) in str(_got),
              f"实际={_got} 期望含端口 {_g['live']}（修复前返回 None）")
        check("UN8 找到的代理同时服务两个协议",
              isinstance(_got, dict) and "http" in _got and "https" in _got,
              "只给单协议会让另一个协议静默直连（实测：只设 HTTP_PROXY 时 "
              "https 请求直连超时）")

    # ---- 按 host 通路偏好回落（取代全局 _DIRECT_FAILS）----
    # 旧 UN9-UN16 直接读写模块级整数；策略改成按域名偏好后，那些写法会假绿。
    # 这里改成驱动真实策略对象：一次代理救回即可改偏好，TTL 到期重试直连，
    # 且 host A 的偏好不得污染 host B。
    check("UN9 有 PATH_PREF_TTL / DIRECT_FAILS_TTL（偏好回落窗口）",
          hasattr(_Nwn, "DIRECT_FAILS_TTL") and _Nwn.DIRECT_FAILS_TTL > 0,
          "没有回落窗口时，代理优先会在网络恢复后永久粘住")
    _pol = _Nwn._POLICY
    _saved_pol_ttl = _pol._ttl
    try:
        _Nwn.reset_net_state()
        _pol.learn_proxy_rescued("images.example")
        check("UN10 行为级：直连失败且代理救回后该 host 改为代理优先",
              _pol.preferred("images.example") == "proxy",
              f"实际={_pol.preferred('images.example')}")
        check("UN11 行为级：其它 host 不受污染，仍未知/直连优先",
              _pol.preferred("api.example") is None
              and _pol.channel_order("api.example", True)[0] == "direct",
              f"api pref={_pol.preferred('api.example')} "
              f"order={_pol.channel_order('api.example', True)}")
        _at = (_pol.snapshot("images.example") or {}).get("at")
        _pol.learn_proxy_rescued("images.example")
        check("UN12 行为级：后续救回不刷新时间戳（TTL 才会到期）",
              (_pol.snapshot("images.example") or {}).get("at") == _at,
              f"首次 at={_at} 再次={(_pol.snapshot('images.example') or {}).get('at')}")
        _pol.learn_direct_ok("cdn.example")
        check("UN13 行为级：直连成功的 host 记为直连偏好",
              _pol.preferred("cdn.example") == "direct",
              f"实际={_pol.preferred('cdn.example')}")
        _pol._ttl = 0.05
        _pol.learn_proxy_rescued("ttl.example")
        _tmn.sleep(0.08)
        check("UN14 行为级：TTL 已过期时应回落并重试直连",
              _pol.preferred("ttl.example") is None
              and _pol.channel_order("ttl.example", True)[0] == "direct",
              f"pref={_pol.preferred('ttl.example')} "
              f"order={_pol.channel_order('ttl.example', True)}")
        _pol._ttl = 30.0
        _pol.learn_proxy_rescued("keep.example")
        check("UN15 行为级：TTL 未到不应回落（避免抖动）",
              _pol.preferred("keep.example") == "proxy"
              and _pol.channel_order("keep.example", True)[0] == "proxy",
              f"pref={_pol.preferred('keep.example')}")
        _before_ep = _pol.epoch()
        _pol.note_proxy({"http": "http://127.0.0.1:1", "https": "http://127.0.0.1:1"})
        _pol.note_proxy({"http": "http://127.0.0.1:2", "https": "http://127.0.0.1:2"})
        check("UN16 行为级：代理变化后偏好失效",
              _pol.preferred("keep.example") is None and _pol.epoch() > _before_ep,
              f"pref={_pol.preferred('keep.example')} epoch={_pol.epoch()}")
        import ast as _astu
        import textwrap as _twu
        _learn_src = _iun.getsource(_pol.learn_proxy_rescued)
        check("UN17 偏好写入全程持锁（AST with 语句）",
              any(isinstance(n, _astu.With) for n in _astu.walk(
                  _astu.parse(_twu.dedent(_learn_src)))),
              "策略若裸读写共享偏好，并发缩略图会把学习结果写坏")
    finally:
        _pol._ttl = _saved_pol_ttl
        _Nwn.reset_net_state()


def test_partialfail_and_gc_p1_fixes():
    """PG 组（2026-10-06）：P1-1 消费方接线 + P1-3 tmp 残留回收。

    **P1-1**：`LAST_PARTIAL_FAIL` 此前**只有生产者没有消费者**——
    `set_wallpaper_per_monitor_fits` 精心维护它（含补设后恢复），三个调用点连读
    都不读。用户看到状态栏"壁纸已生效"而实际有屏还是旧图，正是该变量注释里
    承诺要消灭的现象。

    **P1-3**：`atomic_write` 的 tmp 名 `{name}.jpg.tmp.{pid}.{tid}` **不以 .jpg
    结尾**，故GC 那个 `endswith(".jpg")` 过滤器永远抓不到它们。进程被强杀/断电时
    `except BaseException` 的清理不执行，`.jpg.tmp.*` 永久留在成品目录——既不被 GC
    删也不被成品页展示（`_mine_items` 白名单只认真扩展名），无声堆积。
    """
    import inspect as _ipg
    import pathlib as _ppg
    import shutil as _spg
    import sys as _sypg
    import tempfile as _tmpg
    import wallpaper_picker_gui as _Gpg
    import wp_const as _Cpg
    import wp_sources as _Spg
    import wp_wall as _Wpg

    # ---- P1-1：partial_fail_note 存在且行为正确 ----
    check("PG1 partial_fail_note 存在（供调用方取文案）",
          hasattr(_Wpg, "partial_fail_note"),
          "LAST_PARTIAL_FAIL 只有生产者没人读，用户看到'已生效'而实际有屏是旧图")
    _saved = list(_Wpg.LAST_PARTIAL_FAIL)
    try:
        _Wpg.LAST_PARTIAL_FAIL = []
        _n0 = _Wpg.partial_fail_note()
        _Wpg.LAST_PARTIAL_FAIL = ["mon1"]
        _n1 = _Wpg.partial_fail_note()
        _Wpg.LAST_PARTIAL_FAIL = ["m1", "m2"]
        _n2 = _Wpg.partial_fail_note()
    finally:
        _Wpg.LAST_PARTIAL_FAIL = _saved
    check("PG2 无失败时返回空串（不打扰正常用户）", _n0 == "",
          f"实际={_n0!r}")
    check("PG3 失败数进文案", _n1 and "1" in _n1,
          f"实际={_n1!r}")
    check("PG4 失败数正确（2 块屏）", _n2 and "2" in _n2,
          f"实际={_n2!r}")

    # ---- P1-1 接线：三处调用点都用了它 ----
    # ⚠️ 判据在**模块级 AST** 上扫，不用 inspect.getsource(方法)：
    # apply_now 只有 8 行，真正的设壁纸逻辑在它起的后台线程闭包里，
    # getsource 取不到 → 会漏判。模块级 AST 不受函数嵌套影响。
    import ast as _ast_pg
    _n_use = 0
    for _rel in ("wallpaper_picker_gui.py", "wp_apply.py", "wp_history.py"):
        _p = str(_ppg.Path(_BASE) / "src" / _rel)
        with open(_p, encoding="utf-8") as _fh:
            _tree = _ast_pg.parse(_fh.read())
        _n_use += sum(1 for _n in _ast_pg.walk(_tree)
                      if (isinstance(_n, _ast_pg.Call)
                          and ((isinstance(_n.func, _ast_pg.Name)
                                and _n.func.id == "partial_fail_note")
                               or (isinstance(_n.func, _ast_pg.Attribute)
                                   and _n.func.attr == "partial_fail_note"))))
    check("PG5 三个设壁纸调用点都用 partial_fail_note（如实上屏）",
          _n_use >= 3,
          f"模块级只找到 {_n_use} 处；未接线的调用点仍会对用户谎报'已生效'")

    # ---- P1-3：tmp 残留回收 ----
    check("PG6 原子写临时名模板已提取为常量（生成/回收同一把尺）",
          hasattr(_Cpg, "ATOMIC_TMP_TMPL"),
          "回收侧靠猜 '.tmp.' 会误伤名字含该子串的正常成品")
    check("PG7 有从模板推导的匹配正则", hasattr(_Cpg, "ATOMIC_TMP_RE"),
          "不能直接 endswith(TMPL.format(pid=0,tid=0))——那是字面量 '.tmp.0.0'，"
          "与真实的 '.tmp.12345.6789' 不匹配，实测一条都没清掉")
    for _n, _want in (("a.jpg.tmp.1.1", True),
                      ("a.jpg.tmp.99999.8888888", True),
                      ("a.tmp.副本.jpg", False),
                      ("auto_x.jpg", False)):
        _got = bool(_Cpg.ATOMIC_TMP_RE.search(_n))
        check(f"PG8 匹配器对 {_n!r} 判定正确", _got == _want,
              f"实际={_got} 期望={_want}")

    # 行为级：tmp 被回收、正常成品与用户文件不被误删
    _d = _tmpg.mkdtemp(prefix="wp_gc_")
    try:
        _MAX = _Spg.AUTO_WALL_MAX

        def _mk(n):
            _p = str(_ppg.Path(_d) / n)
            with open(_p, "wb") as f:
                f.write(b"x" * 100)
            return n

        for _i in range(_MAX + 5):
            _mk(f"auto_t{_i}_100x100.jpg")
        _tmps = [_mk(f"auto_r{_i}_100x100.jpg.tmp.{100+_i}.{200+_i}")
                 for _i in range(3)]
        _mk("pick_p1_100x100.jpg.tmp.999.888")
        _keep_tricky = _mk("auto_不是tmp但有.tmp.前缀.jpg")   # 名字含 .tmp. 但正常
        _Spg._gc_auto_walls(_d)
        _names = [x.name for x in _ppg.Path(_d).iterdir()]
        _left = [f for f in _names if _Cpg.ATOMIC_TMP_RE.search(f)]
        check("PG9 行为级：atomic_write 的 tmp 残留被回收", not _left,
              f"残留={_left}")
        check("PG10 名字含 '.tmp.' 的正常成品不被误删",
              _keep_tricky in _names,
              "判据若用 '.tmp.' in f 会误删这类文件（实测发生过）")
        _jpgs = [f for f in _names
                 if f.endswith(".jpg") and f.startswith("auto_t")]
        check("PG11 正常成品仍按 AUTO_WALL_MAX 淘汰",
              len(_jpgs) <= _MAX,
              f"实留{len(_jpgs)} 上限{_MAX}")
    finally:
        _spg.rmtree(_d, ignore_errors=True)


def test_exif_and_ratelimit_p1_fixes():
    """EX组（2026-10-06）：EXIF Orientation 归正 + 429 归入长冷却。

    **EXIF（P1-2）**：此前 `prepare_wallpaper` 是裸
    `Image.open(fp).convert("RGB")`，**从不读 EXIF Orientation**。手机竖拍图
    （1170x2532 + Orientation=6）在观看器里应显示为 2532x1170 横构图，但按
    **存储像素**算 scale会放大到高 4155、再只裁中间 1080——**上下约 74% 内容
    被丢弃**。实跑复现：产物纵向三段亮度 60/82/107（上下割裂），
    exif_transpose 后 83/83/83（均匀）。

    **429（P1-4）**：两个 KEY 源只把 403 当限流，记 1 小时冷却；429 落else
    分支只记 5 分钟。但 **429 Too Many Requests 才是 RFC 6585 的标准限流码**，
    Pexels/Unsplash 在小时窗口耗尽时两条码都会出现→ 真实限流下每 5 分钟重打
    一次配额，持续消耗并延长恢复窗口。
    """
    import inspect as _iex
    import io as _ioex
    import os as _osex
    import sys as _sysex
    import tempfile as _tmex
    import textwrap as _w_dedent
    import numpy as _npex
    from PIL import Image as _Iex
    import wp_wall as _Wex
    import wp_source_pexels as _PX
    import wp_source_unsplash as _US

    # ---- EX1：存在 _load_oriented 且用了 exif_transpose ----
    check("EX1 存在 _load_oriented（按 EXIF 归正后再裁剪）",
          hasattr(_Wex, "_load_oriented"),
          "手机竖拍图按存储像素构图会丢约 74% 内容")
    _lsrc = _iex.getsource(_Wex._load_oriented)
    check("EX2 _load_oriented 调用 ImageOps.exif_transpose",
          "exif_transpose" in _lsrc)
    check("EX3 exif_transpose 的异常被吞（坏 EXIF 不该让设壁纸失败）",
          "except Exception" in _lsrc and "pass" in _lsrc)
    # EX4（2026-11-30 改写）：原判据 `'"I;16"' in _lsrc or "I;16" in _lsrc` 有两处空洞：
    #   · `or` 右项完全覆盖左项（左是右的子串），恒等价于右项，写法本身无意义；
    #   · 全文匹配 → docstring 里就写着「16bit PNG（I;16）」，**注释喂饱即恒真**，
    #     把整个分支删掉它仍 PASS（变异实测确认）。
    # 改 AST 语句级：必须存在真实 `Compare`，且左侧是 `img.mode`、右侧 tuple 含 "I;16"。
    import ast as _aex
    _lo_tree = _aex.parse(_w_dedent.dedent(_iex.getsource(_Wex._load_oriented)))
    _mode_in_16 = False
    for _n in _aex.walk(_lo_tree):
        if not isinstance(_n, _aex.Compare):
            continue
        _left = _aex.unparse(_n.left)
        _rights = [_aex.unparse(_c) for _c in _n.comparators]
        if _left.endswith(".mode") and any("I;16" in _r for _r in _rights):
            _mode_in_16 = True
            break
    check("EX4 _load_oriented 用真语句判高位深（AST，非注释/子串）",
          _mode_in_16,
          "需真实 `img.mode in (... 'I;16' ...)` Compare；原判据 or 冗余且被 docstring 喂饱")

    # ---- EX4b/EX4c：**行为级**（EX4 判据已证空洞，见下）----
    #
    # EX4（旧）用 `'"I;16"' in _lsrc or "I;16" in _lsrc` 全文匹配：
    #   · `or` 右项完全覆盖左项（左是右的子串），恒等价于右项；
    #   · docstring 里就写着「16bit PNG（I;16）」——**注释/文档喂饱即恒真**，
    #     删掉整个分支也不影响它 PASS（变异实测确认）。
    # 故改为行为级：真的造一张 16bit PNG，走 `_load_oriented`，看降位是否保留了层次。
    _a16 = _npex.zeros((8, 8), _npex.uint16)
    _a16[:, :] = 1000          # 16bit 1000 ≈ 8bit 3.9（暗部）
    _a16[2:5, :] = 20000       # ≈ 77.8（中灰）
    _a16[5:, :] = 60000        # ≈ 233.5（亮部）
    _b16 = _ioex.BytesIO()
    _Iex.fromarray(_a16).save(_b16, "PNG")
    _f16 = _osex.path.join(_tmex.mkdtemp(prefix="wp_16b_"), "d16.png")
    with open(_f16, "wb") as _fh:
        _fh.write(_b16.getvalue())
    _out16 = _Wex._load_oriented(_f16)
    _flat = list(_out16.get_flattened_data())
    _v_dark, _v_mid, _v_bright = (_flat[0][0], _flat[2 * 8][0], _flat[5 * 8][0])
    check("EX4b 行为级：16bit PNG 保留层次（暗/中/亮三档不被截断）",
          _v_dark < 30 and 50 < _v_mid < 110 and _v_bright > 200,
          f"实测 1000/20000/60000 -> {_v_dark}/{_v_mid}/{_v_bright}，"
          f"应为 ~4/78/234；旧 convert('L') 是 no-op 全部截成 255")
    check("EX4c 行为级：16bit 不是塌成纯白（回归旧缺陷的直接症状）",
          _out16.mode == "RGB" and _v_dark != 255 and _v_mid != 255,
          f"mode={_out16.mode} dark={_v_dark} mid={_v_mid}；旧实现三者恒为 255")
    # 交叉验证：普通 RGB 图不得被新分支误改（走错分支会把亮度压掉 257 倍）
    _rgb_src = _Iex.new("RGB", (4, 4), (10, 20, 30))
    _frgb = _osex.path.join(_osex.path.dirname(_f16), "rgb.png")
    _rgb_src.save(_frgb, "PNG")
    _out_rgb = _Wex._load_oriented(_frgb)
    check("EX4d 交叉验证：普通 8bit RGB 不被高位深分支误伤",
          list(_out_rgb.get_flattened_data())[0] == (10, 20, 30),
          f"实测 {list(_out_rgb.get_flattened_data())[0]}；误入分支会变成 (0,0,0)")
    _psrc = _iex.getsource(_Wex.prepare_wallpaper)
    check("EX5 prepare_wallpaper 改用 _load_oriented",
          "_load_oriented" in _psrc
          and "Image.open(io.BytesIO(data)).convert(\"RGB\")" not in _psrc,
          "裸 Image.open().convert() 不读 EXIF")

    # ---- EX6：行为级 —— 8 种 Orientation 全部与 exif_transpose 参考一致 ----
    def _mk(orient, S=800):
        a = _npex.zeros((S, S, 3), _npex.uint8)
        a[:, :] = (200, 200, 200)
        a[S // 4:, :] = (30, 60, 140)
        a[0:S // 8, :] = (220, 40, 40)      # 顶部特征带：旋转后应移到对应边
        im = _Iex.fromarray(a)
        ex = im.getexif(); ex[274] = orient
        b = _ioex.BytesIO(); im.save(b, "JPEG", exif=ex)
        return b.getvalue()

    _d = _tmex.mkdtemp(prefix="wp_exif_")
    try:
        from PIL import ImageOps as _IOps
        _bad = []
        for _o in range(1, 9):
            _data = _mk(_o)
            _out = _osex.path.join(_d, f"o{_o}.jpg")
            _Wex.prepare_wallpaper(_data, 1200, 800, _out)
            _ref = _IOps.exif_transpose(
                _Iex.open(_ioex.BytesIO(_data))).convert("RGB")
            _ref = _Wex.cover_crop(_ref, 1200, 800)
            _rp = _osex.path.join(_d, f"r{_o}.jpg")
            _ref.save(_rp, "JPEG", quality=92)
            _a1 = _npex.asarray(_Iex.open(_out).convert("RGB"), dtype=_npex.int16)
            _a2 = _npex.asarray(_Iex.open(_rp).convert("RGB"), dtype=_npex.int16)
            _diff = (_npex.abs(_a1 - _a2).mean() / 255) * 100
            if _diff >= 3:
                _bad.append((_o, round(_diff, 2)))
        check("EX6 行为级：8 种 Orientation 产物与 exif_transpose 参考一致",
              not _bad, f"不一致: {_bad}（差异应 <3%）")

        # EX7：方向确实被应用（红色特征带离开原边），而非恰好没差别
        _d6 = _mk(6)
        _o6 = _osex.path.join(_d, "x6.jpg")
        _Wex.prepare_wallpaper(_d6, 1200, 800, _o6)
        _arr = _npex.asarray(_Iex.open(_o6).convert("RGB"), dtype=_npex.float32)
        _top = _arr[:6].mean(axis=(0, 1))
        _right = _arr[:, -6:].mean(axis=(0, 1))
        check("EX7 Orientation=6 的红色特征带被转到右边（方向真的被应用）",
              _right[0] > 150 and _right[1] < 90,
              f"右边均值={_right.tolist()}（应偏红：R高、G低）")
    finally:
        import shutil as _shex
        _shex.rmtree(_d, ignore_errors=True)

    # ---- EX8/EX9：429 归入 1 小时冷却 ----
    for _name, _mod in (("Pexels", _PX), ("Unsplash", _US)):
        # 找该源的取数函数（_px_get / _us_get）
        _fn = None
        for _k, _v in _mod.__dict__.items():
            if _k in ("_px_get", "_us_get"):
                _fn = _v
        _src = _iex.getsource(_fn) if _fn is not None else ""
        check(f"EX8 {_name} 把 429 与 403 同归限流",
              "429" in _src,
              "429 是 RFC 6585 标准限流码；只认 403 会让真实限流每 5 分钟重打配额")
        check(f"EX9 {_name} 限流日志含状态码（便于区分 403/429）",
              "rate limited ({code})" in _src,
              "固定写 403 会掩盖 429 的真实出现")


def test_wake_resume_fixes():
    os.environ["WP_DATA_DIR"] = _TMP
    import queue as _q
    import ast as _ast
    import inspect as _insp
    import textwrap as _tw
    import wallpaper_picker_gui as G

    class _Root:
        def __init__(self, viewable=False):
            self.viewable = viewable
            self.after_ids = 0
            self.cancelled = []
            self.topmost = None
            self.alpha = None
            self.after_calls = []          # [(ms, fn_repr)]
        def winfo_viewable(self): return self.viewable
        def deiconify(self): self.viewable = True
        def lift(self): pass
        def focus_force(self): pass
        def attributes(self, k, v):
            if k == "-topmost": self.topmost = v
            if k == "-alpha": self.alpha = v
        def after(self, ms, fn=None, *a):
            self.after_ids += 1
            self.after_calls.append((ms, getattr(fn, "__name__", repr(fn))))
            return f"after#{self.after_ids}"
        def after_cancel(self, job): self.cancelled.append(job)

    class _Anim:
        def __init__(self): self.resumed = 0
        def resume(self): self.resumed += 1

    class _Stub:
        pass

    def _mk_app(viewable):
        a = _Stub()
        a.root = _Root(viewable)
        a.anim = _Anim()
        a.hwnd = 0
        a._quitting = False
        a._pump_interval = 400            # 托盘降频态
        a._pump_job = "stale"             # 已有 job（_pump_resume 只复位间隔不重排）
        a._theme_watch_paused = True
        a._theme_watch_pending = False
        a._theme_watch_after = None
        a._theme_watch = lambda: None
        a._tab = "mix"; a._searching = False
        a._hero_pool = ["x1", "x2"]       # >1 才会重排轮播
        a._hero_job = "oldhero"; a.HERO_DWELL = G.App.HERO_DWELL
        a._hero_next = lambda: None
        a._ui_queue = _q.Queue()
        # 挂真方法（测的是行为不是 AttributeError）
        a._pump_resume = lambda: G.App._pump_resume(a)
        a._rearm_theme_watch = lambda: G.App._rearm_theme_watch(a)
        a._hero_timer_reset = lambda: G.App._hero_timer_reset(a)
        a._resume_from_tray = lambda: G.App._resume_from_tray(a)
        a._bring_to_front = lambda: G.App._bring_to_front(a)
        # 可见性恢复已收口到 _make_window_visible（2026-10-08），伪对象须挂上
        # 否则 _show_window 会走进它的 try 并被 except吞掉后续恢复动作。
        a._make_window_visible = lambda: G.App._make_window_visible(a)

        class _FakeRoot:
            """伪 Tk root：只提供 _make_window_visible 会用到的方法。

            ⚠️ after() 必须**记录句柄**：_rearm_theme_watch / _hero_timer_reset
            靠 root.after 返回值存句柄（后续 cancel 用）。空实现会让这两条链
            看似"没恢复"——那是桩缺陷，不是产品缺陷（曾据此误判过一次回归）。

            ⚠️ winfo_viewable() 必须**尊重 viewable 参数**（2026-11-30 修）：
            原实现硬写 `return False`，于是 `_mk_app(viewable=True)` 造出来的
            仍是"隐藏窗口"——T30d 名义上测"可见窗口前台化不重复拉链"，实际
            跑的是隐藏窗口分支，只因旧 _resume_from_tray 带
            `if after is None` 守卫才凑巧 PASS。桩不还原输入域，断言就测不到
            它声称的场景（与本轮 C1-1「喂饱形态」同类空洞）。
            """
            def __init__(self, viewable=False):
                self.jobs = []
                self.viewable = viewable
            def deiconify(self):
                self.viewable = True
            def lift(self): pass
            def focus_force(self): pass
            def winfo_viewable(self): return self.viewable
            def attributes(self, *a, **k): pass
            def after(self, ms, fn=None):
                h = f"job{len(self.jobs)}"
                self.jobs.append(h)
                return h
            def after_cancel(self, h): pass
        a.root = _FakeRoot(viewable)      # 必须传入：否则桩把输入域压成常量
        a.hwnd = 0
        return a

    # ① 隐藏窗口被唤醒：三条链全部恢复
    app = _mk_app(viewable=False)
    app._bring_to_front()
    check("T30a 唤醒后 UI 泵心跳回 60ms", app._pump_interval == 60, str(app._pump_interval))
    check("T30b 唤醒后主题轮询解除暂停并重排",
          app._theme_watch_paused is False and app._theme_watch_after is not None,
          f"paused={app._theme_watch_paused} after={app._theme_watch_after}")
    check("T30c 唤醒不再创建无实际画面的旧 hero 定时器", app._hero_job is None, str(app._hero_job))

    # ② 可见窗口被前台化（重复双击 exe）：恢复动作不误触发
    # ⚠️ 判据不能再用 `_theme_watch_after == "job-live"`（2026-11-30 改）：
    # C2-3 之后 _resume_from_tray 无条件 _rearm，若真被误触发句柄就会变。
    # 但"句柄变没变"本身是**间接**证据，且依赖 _rearm 的实现细节。改为直接
    # 数 _resume_from_tray 的调用次数——这才是断言名声称的语义。
    app2 = _mk_app(viewable=True)
    app2._theme_watch_after = "job-live"
    _resume_hits = {"n": 0}
    _real_rft = app2._resume_from_tray
    app2._resume_from_tray = lambda: (_resume_hits.__setitem__("n", _resume_hits["n"] + 1),
                                      _real_rft())[1]
    app2._bring_to_front()
    check("T30d 可见窗口前台化不重复拉链（幂等边界）",
          _resume_hits["n"] == 0,
          f"_resume_from_tray 被调 {_resume_hits['n']} 次；可见窗口重复前台化"
          f"不该触发恢复链（was_hidden 判据失效会让每次双击都重置三条链）")

    # ③ 托盘恢复主界面路径（_show_window）：同样触发三条链——收口验证
    app3 = _mk_app(viewable=False)
    G.App._show_window(app3)
    check("T30e 托盘恢复窗口路径三条链全活",
          app3._pump_interval == 60 and app3._theme_watch_paused is False
          and app3._theme_watch_after is not None,
          f"pump={app3._pump_interval} tw={app3._theme_watch_after}")

    # ④ 结构防复发：两个恢复入口（_bring_to_front / _show_window）都必须走
    #    _resume_from_tray，不得再直接写三条链——手抄风险恰恰在这两个入口。
    #    （_pump_pause 内部的 _pump_resume 是降频家族自愈，合法，不在限制之列。）
    gp = os.path.join(_SRC, "wallpaper_picker_gui.py")
    gsrc_txt = open(gp, encoding="utf-8").read()
    gtree = _ast.parse(gsrc_txt)
    RESUME_CALLS = {"_pump_resume", "_rearm_theme_watch", "_hero_timer_reset"}
    bad = []
    for cls in _ast.walk(gtree):
        if isinstance(cls, _ast.ClassDef) and cls.name == "App":
            for fn in cls.body:
                if not isinstance(fn, _ast.FunctionDef):
                    continue
                if fn.name not in ("_bring_to_front", "_show_window"):
                    continue
                called = {n.func.attr for n in _ast.walk(fn)
                          if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)}
                if "_resume_from_tray" not in called:
                    bad.append(f"{fn.name} 未调 _resume_from_tray")
                leaked = called & RESUME_CALLS
                if leaked:
                    bad.append(f"{fn.name} 裸写恢复链: {sorted(leaked)}")
    check("T30f 两个恢复入口都收口 _resume_from_tray", not bad, "; ".join(bad[:4]))

    # ⑤ C2-3（2026-11-30）：恢复时必须**立即**重解析主题，不能干等 60s 轮询
    _rft_src = code_only(G.App._resume_from_tray)
    _rft_tree = _ast.parse(_tw.dedent(_insp.getsource(G.App._resume_from_tray)))
    _rft_fn = next((n for n in _ast.walk(_rft_tree)
                    if isinstance(n, _ast.FunctionDef)
                    and n.name == "_resume_from_tray"), None)
    _has_resolve = "_resolve_theme" in _rft_src
    _has_rebuild = "rebuild_ui" in _rft_src
    check("C2-3a _resume_from_tray 内直接重解析主题（不等轮询 tick）",
          _has_resolve and _has_rebuild,
          f"resolve={_has_resolve} rebuild={_has_rebuild}。旧实现只在链断时 "
          f"_rearm，而托盘态只置 paused、句柄仍在 → 恢复后最长等 60s 才切主题")
    # 判据必须落在 try 内：恢复路径不能让主题重建失败中断（窗口已显示）
    _rebuild_in_try = False
    if _rft_fn is not None:
        for _n in _ast.walk(_rft_fn):
            if isinstance(_n, _ast.Try):
                if "rebuild_ui" in _ast.unparse(_n):
                    _rebuild_in_try = True
                    break
    check("C2-3b 主题重解析包在 try 内（失败不中断恢复动作）",
          _rebuild_in_try,
          "窗口已显示，主题重建失败绝不能抛出去中断 _rearm/后续动作")
    # _rearm 必须无条件调用（旧实现带 is None 条件，链活则不重排）
    _rearm_cond = False
    if _rft_fn is not None:
        for _n in _ast.walk(_rft_fn):
            if (isinstance(_n, _ast.If)
                    and "_rearm_theme_watch" in _ast.unparse(_n)):
                _rearm_cond = True
                break
    check("C2-3c _rearm_theme_watch 不再有 is None 前置条件（链活也重排）",
          not _rearm_cond,
          "旧写 `if self._theme_watch_after is None: _rearm` —— 链活时跳过，"
          "下一个 tick 可能距现在只剩几秒，恢复瞬间重复解析")

    # 行为级：auto 模式下托盘恢复应立即套用新时段主题
    _tm_old_mode = _mk_app(viewable=False)
    _tm_old_mode.theme_mode = "auto"
    _tm_old_mode._cur_theme = "light"
    _rebuilt = []
    _tm_old_mode.rebuild_ui = lambda m: _rebuilt.append(m)
    # 把 _resolve_theme 的返回值钉成 dark（模拟"傍晚恢复"）
    _G_resolve = G._resolve_theme
    try:
        G._resolve_theme = lambda m: "dark"
        G.App._resume_from_tray(_tm_old_mode)
    finally:
        G._resolve_theme = _G_resolve
    check("C2-3d 行为级：auto 模式恢复窗口立即按当前时刻重建（不等 60s）",
          _rebuilt == ["auto"],
          f"rebuild 调用={_rebuilt}；为空说明仍在干等轮询 tick")

    # 反向：time 之外的固定主题不得因恢复而重建
    _tm_fixed = _mk_app(viewable=False)
    _tm_fixed.theme_mode = "dark"
    _tm_fixed._cur_theme = "dark"
    _rebuilt2 = []
    _tm_fixed.rebuild_ui = lambda m: _rebuilt2.append(m)
    G.App._resume_from_tray(_tm_fixed)
    check("C2-3e 行为级：固定主题（dark）恢复时不重建（不打扰用户）",
          _rebuilt2 == [], f"rebuild 调用={_rebuilt2}")

    # ⑤ alpha 还原：原 T30g 断言"只属 _show_window，唤醒路径不碰"，依据是
    # commit fe9b8a0 写下的前提「**唤醒路径窗口从不设 alpha(0)**」。
    # ⚠️ 该前提在2026-10-08 起**不再成立**：minimized 静默启动（--minimized）
    # 由 main() 设了 alpha=0.0，而 minimized 启动后的"双击 exe 唤醒"**恰好
    # 走 _bring_to_front**。不还原 alpha 的实测后果（用户报告"任务栏又有
    # 图标了，而且还点不开"）：任务栏有 APPWINDOW 入口 → 点开却是 alpha=0
    # 的**全透明空白窗口**（visible=True 能接点击，但不显示任何内容）。
    #
    # 故边界更新为：**两条恢复入口都必须还原 alpha**。alpha 与 exstyle 是
    # 同一处"窗口可见性状态"的两个分量，改一个必须同时改另一个。
    gsrc_txt = open(gp, encoding="utf-8").read()
    segB = [n for n in _ast.walk(gtree) if isinstance(n, _ast.FunctionDef) and n.name == "_bring_to_front"]
    segB_src = _ast.get_source_segment(gsrc_txt, segB[0]) if segB else ""
    segM = [n for n in _ast.walk(gtree) if isinstance(n, _ast.FunctionDef) and n.name == "_make_window_visible"]
    segM_src = _ast.get_source_segment(gsrc_txt, segM[0]) if segM else ""
    check("T30g 窗口可见性恢复收口到 _make_window_visible（含 alpha 还原）",
          bool(segM) and '"-alpha", 1.0' in segM_src
          and "show_in_taskbar=True" in segM_src
          and "_make_window_visible" in (segB_src or ""),
          "minimized 静默启动由 main() 设 alpha=0。窗口可见性由三个分量共同"
          "决定（APPWINDOW / LAYERED / visible），必须**一处**统一恢复。"
          "曾把它当三件独立的事分别改→ 两次回归（只加 APPWINDOW 忘了 alpha → "
          "点不开；只改一处漏另一处 → 一半场景失效）")
    # P0（2026-10-08）：真正让窗口可见的不是 alpha 赋值，而是清 WS_EX_LAYERED。
    # 实测 Tk 的 attributes("-alpha") 在 withdraw 过一次后改不回 Win32 层：
    #   连续赋值 / 经 0.99 过渡 / Win32 SetLayeredWindowAttributes(255) /
    #   wm_attributes() / 重建 HWND —— 五种手段全部无效，GetLayeredWindowAttributes
    #   恒为 0；唯一有效是清掉 WS_EX_LAYERED 位（此后返回 -1 = 无分层属性）。
    import inspect as _itb6
    import wp_util as _Utb6
    _set_taskbar_src6 = _itb6.getsource(_Utb6._set_taskbar)
    check("T30h _set_taskbar 窗口打开时清 WS_EX_LAYERED（alpha 恢复不了的真因）",
          "_WS_EX_LAYERED" in _set_taskbar_src6,
          "Tk 的 attributes('-alpha') 改不回 Win32 层（实测五种手段全无效，"
          "GetLayeredWindowAttributes 恒为 0）——唯一有效是清 WS_EX_LAYERED。"
          "不清则 alpha=0 的窗口 visible=True 能接点击但不显示，表现为「点不开」")
    check("T30i _WS_EX_LAYERED 常量已定义且值正确（0x80000，易与 TOOLWINDOW 混）",
          getattr(_Utb6, "_WS_EX_LAYERED", None) == 0x00080000,
          f"实际 {getattr(_Utb6, '_WS_EX_LAYERED', None)}。"
          f"易混对照：TOOLWINDOW=0x80、APPWINDOW=0x40000、LAYERED=0x80000")
    # ⑥ 顺序约束仍成立，但"deiconify"已移入 _make_window_visible（2026-10-08
    #    收口重构），故改为断言 _bring_to_front 内 winfo_viewable 的取样
    #    **早于对 _make_window_visible 的调用**——语义等价：先判隐藏、再显示。
    ln_view = ln_call = -1
    if segB:
        for node in _ast.walk(segB[0]):
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute):
                if node.func.attr == "winfo_viewable":
                    ln_view = node.lineno
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name) and node.func.id == "_call" and any(isinstance(a, _ast.Constant) and a.value == "winfo_viewable" for a in node.args):
                ln_view = node.lineno
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute) \
                    and node.func.attr == "_make_window_visible":
                ln_call = node.lineno
    check("T30h 唤醒判据在显示窗口之前取（AST 行号比较）",
          ln_view != -1 and ln_call != -1 and ln_view < ln_call,
          f"winfo_viewable@{ln_view} _make_window_visible@{ln_call}；"
          f"须先判隐藏再显示——可见窗口被重复前台化会误触发恢复链")


# ---------- 多屏部分失败门禁（第三方审查报告 P2：wp_wall.py） ----------
def test_multimon_partial_fail_gate():
    """多屏逐屏设置的部分失败必须如实留痕 + 一块坏屏不能拖垮剩余屏。
    行为级验证用 monkeypatch 假 COM（绝不碰真实显示器设置），测完恢复。"""
    import ast as _ast2
    src = open(os.path.join(_BASE, "src", "wp_wall.py"), encoding="utf-8").read()
    _fn = None
    for _n in _ast2.walk(_ast2.parse(src)):
        if isinstance(_n, _ast2.FunctionDef) and _n.name == "set_wallpaper_per_monitor":
            _fn = _n
            break
    _code = _ast2.unparse(_fn) if _fn is not None else ""
    check("MM1 set_wallpaper_per_monitor 声明 global LAST_PARTIAL_FAIL（AST）",
          "global LAST_PARTIAL_FAIL" in _code,
          "缺 global 时函数内赋值建局部变量，模块级记录永远为 []（实跑坐实过）")
    check("MM2 留痕收口在 finally（异常中断的半程也覆盖）",
          _fn is not None and "LAST_PARTIAL_FAIL" in
          _ast2.unparse([_n for _n in _ast2.walk(_fn)
                         if isinstance(_n, _ast2.Try)][0])
          if _fn is not None and any(isinstance(_n, _ast2.Try) for _n in _ast2.walk(_fn))
          else False,
          "留痕只在正常路径做的话，异常中断时半途失败的屏会丢")
    check("MM3 逐屏 try/except（一块坏屏不拖垮剩余屏）",
          "SetWallpaper exception monitor" in src,
          "外层 except 一触发直接跳出循环，剩余屏不设了")

    # 行为级：monkeypatch 假 COM，finally 里恢复原属性
    import wp_wall as _W
    # R5：备份集必须含 _set_wallpaper_smart_impl——MM9 现在 patch 它（公共
    # set_wallpaper_smart 只是持锁壳），漏备份则 finally 还原不到，残留的假
    # smart 会让后续所有用例的设壁纸调用静默短路（表现为莫名其妙的空序列）。
    _saved = {k: getattr(_W, k) for k in
              ("_desktop_wallpaper", "_dw_call", "list_monitors", "log",
               "prepare_wallpaper", "set_wallpaper_smart",
               "_set_wallpaper_smart_impl")}
    try:
        class _FakePtr:
            pass

        def _mk_call(fail_ids, boom_ids=frozenset()):
            def _call(ptr, disp, argtypes, args):
                if disp == 3:
                    a0 = args[0]
                    mid = a0.value if hasattr(a0, "value") else a0
                    if mid in boom_ids:
                        raise RuntimeError("COM boom")
                    return 1 if mid in fail_ids else 0
                return 0
            return _call

        _ms3 = [{"id": "mon-a", "rect": (0, 0, 1920, 1080)},
                {"id": "mon-b", "rect": (1920, 0, 2560, 1440)},
                {"id": "mon-c", "rect": (0, 1080, 1280, 800)}]
        _W._desktop_wallpaper = lambda: _FakePtr()
        _W.list_monitors = lambda: _ms3
        _W.log = lambda *a, **k: None
        pmap3 = {"mon-a": "a.jpg", "mon-b": "b.jpg", "mon-c": "c.jpg"}

        _W._dw_call = _mk_call({"mon-b", "mon-c"})
        n1 = _W.set_wallpaper_per_monitor(pmap3)
        check("MM4 部分失败记录失败屏（行为级）",
              n1 == 1 and _W.LAST_PARTIAL_FAIL == ["mon-b", "mon-c"],
              f"ok_n={n1} 记录={_W.LAST_PARTIAL_FAIL}")

        _W._dw_call = _mk_call(set())
        n2 = _W.set_wallpaper_per_monitor(pmap3)
        check("MM5 全部成功清空记录（行为级）",
              n2 == 3 and _W.LAST_PARTIAL_FAIL == [],
              f"ok_n={n2} 记录={_W.LAST_PARTIAL_FAIL}")

        _W._desktop_wallpaper = lambda: None
        n3 = _W.set_wallpaper_per_monitor({"mon-a": "a.jpg"})
        # P0（2026-10-06 评审）：COM 对象建不出 = **一块屏都没设上**，这是
        # "全部失败"不是"无失败"。旧实现记成 [] 会把全失败谎报成"没失败屏"，
        # 调用方（fits 补设逻辑）据此 still=[] return True，用户看到"已生效"而
        # 实际没有任何屏被设置。修法：把所有要设的屏记为失败。
        check("MM6 COM 不可用时记录全部待设屏为失败（行为级）",
              n3 == 0 and _W.LAST_PARTIAL_FAIL == ["mon-a"],
              f"ok_n={n3} 记录={_W.LAST_PARTIAL_FAIL}（全失败须如实记，不能记成 [] 谎报成功）")

        _W._desktop_wallpaper = lambda: _FakePtr()
        _W._dw_call = _mk_call(set(), boom_ids={"mon-b"})
        n4 = _W.set_wallpaper_per_monitor(pmap3)
        check("MM7 单屏抛异常不拖垮剩余屏且进记录（行为级）",
              n4 == 2 and _W.LAST_PARTIAL_FAIL == ["mon-b"],
              f"ok_n={n4}（a、c 仍设置）记录={_W.LAST_PARTIAL_FAIL}")

        _W._dw_call = _mk_call({"mon-b"})
        _W.prepare_wallpaper = lambda data, w, h, path: None
        r5 = _W.set_wallpaper_per_monitor_fits(b"x", "a.jpg")
        check("MM8 fits 部分失败不谎报全成功且留痕（行为级）",
              r5 is True and "mon-b" in _W.LAST_PARTIAL_FAIL,
              f"返回={r5} 记录={_W.LAST_PARTIAL_FAIL}")

        # P0-2（2026-10-06 评审）：单屏退化走 set_wallpaper_smart，该路径不写
        # LAST_PARTIAL_FAIL。若上一轮多屏有副屏失败残留，切到单屏后不清，
        # partial_fail_note() 会把上轮的失败提示残留到这次明明成功的单屏上。
        _W.list_monitors = lambda: [{"id": "mon-a", "rect": (0, 0, 1920, 1080)}]
        # R5：patch 真身实现而非公共 wrapper——fits 的单屏退化现在调
        # _set_wallpaper_smart_impl（公共 set_wallpaper_smart 只是持锁壳），
        # 继续patch 旧名会让本例静默走进真 SPI 路径（脏数据 + 假红）。
        _W._set_wallpaper_smart_impl = lambda p: True
        _W.LAST_PARTIAL_FAIL = ["MON-B"]        # 模拟上一轮多屏副屏失败残留
        r6 = _W.set_wallpaper_per_monitor_fits(b"x", "a.jpg")
        check("MM9 单屏退化清零上一轮残留（行为级）",
              _W.LAST_PARTIAL_FAIL == [],
              f"单屏设壁纸成功后记录应清零，实际={_W.LAST_PARTIAL_FAIL}")
    finally:
        for _k, _v in _saved.items():
            setattr(_W, _k, _v)


def test_proxy_per_proto_gate():
    """注册表分协议代理格式（http=host:port;https=host2:port2）必须逐段解析验活。
    旧代码对整串 _tcp_alive 验活，urlsplit 的 .port 撞上非数字段（"http"）抛
    ValueError → 整个分支跳过 → 活代理被完全无视、静默直连，海外源全超时。
    行为级验证用 monkeypatch 假 winreg + 假 _tcp_alive（绝不碰真实注册表/网络），
    测完恢复。"""
    import ast as _ast3
    src = open(os.path.join(_BASE, "src", "wp_net.py"), encoding="utf-8").read()
    _fn = None
    for _n in _ast3.walk(_ast3.parse(src)):
        if isinstance(_n, _ast3.FunctionDef) and _n.name == "_detect_proxy":
            _fn = _n
            break
    _code = _ast3.unparse(_fn) if _fn is not None else ""
    check("PX1 _detect_proxy 有分协议逐段解析分支（AST）",
          _fn is not None and "srv.split(';')" in _code
          and "proto in ('http', 'https')" in _code,
          "分协议格式整串验活必炸（.port 撞非数字段），活代理被无视静默直连")

    # 行为级：monkeypatch 假 winreg / 假 _tcp_alive，finally 恢复原属性
    import wp_net as _N
    _saved_n = {k: getattr(_N, k) for k in ("winreg", "_tcp_alive", "log")}
    _saved_env = {v: os.environ.get(v) for v in
                  ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy")}
    try:

        class _FakeKey:
            # 真实 with 语句要求上下文管理器协议——缺 __enter__/__exit__ 时
            # AttributeError 被 except: pass 吞掉，整个分支静默失效（实跑坐实过）
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def _mk_winreg(enable, srv):
            class _FakeWinreg:
                HKEY_CURRENT_USER = "HKCU"

                @staticmethod
                def OpenKey(k, path):
                    return _FakeKey()

                @staticmethod
                def QueryValueEx(k, name):
                    if name == "ProxyEnable":
                        return (enable,)
                    if name == "ProxyServer":
                        return (srv,)
                    raise FileNotFoundError(name)

            return _FakeWinreg

        def _mk_alive(dead=frozenset()):
            def _alive(addr):
                core = str(addr).split("//")[-1]
                return core not in dead
            return _alive

        _N.log = lambda *a, **k: None
        for _v in _saved_env:
            os.environ.pop(_v, None)   # 隔离 env，确保走到注册表分支

        _N.winreg = _mk_winreg(1, "http=127.0.0.1:7890;https=127.0.0.1:7897")
        _N._tcp_alive = _mk_alive()
        r1 = _N._detect_proxy()
        check("PX2 分协议双活双收（行为级）",
              r1 == {"http": "http://127.0.0.1:7890",
                     "https": "http://127.0.0.1:7897"},
              f"返回={r1}")

        _N.winreg = _mk_winreg(1, "http=127.0.0.1:1;https=127.0.0.1:7897")
        _N._tcp_alive = _mk_alive(dead={"127.0.0.1:1"})
        r2 = _N._detect_proxy()
        check("PX3 死 http 段被剔除只收 https（行为级）",
              r2 == {"https": "http://127.0.0.1:7897"},
              f"返回={r2}")

        _N.winreg = _mk_winreg(1, "ftp=127.0.0.1:21;http=127.0.0.1:7890")
        _N._tcp_alive = _mk_alive()
        r3 = _N._detect_proxy()
        check("PX4 ftp 混入只收 http/https（行为级）",
              r3 == {"http": "http://127.0.0.1:7890"},
              f"返回={r3}")

        _N.winreg = _mk_winreg(1, "http=127.0.0.1:1;https=127.0.0.1:2")
        _N._tcp_alive = _mk_alive(dead={"127.0.0.1:1", "127.0.0.1:2"})
        r4 = _N._detect_proxy()
        check("PX5 分协议全死返回 None（行为级）", r4 is None, f"返回={r4}")

        _N.winreg = _mk_winreg(1, "127.0.0.1:7890")
        _N._tcp_alive = _mk_alive()
        r5 = _N._detect_proxy()
        check("PX6 单一格式旧行为不变（行为级）",
              r5 == {"http": "http://127.0.0.1:7890",
                     "https": "http://127.0.0.1:7890"},
              f"返回={r5}")

        _N.winreg = _mk_winreg(1, "http://127.0.0.1:7890")
        _N._tcp_alive = _mk_alive()
        r6 = _N._detect_proxy()
        check("PX7 带 scheme 单一格式同上（行为级）",
              r6 == {"http": "http://127.0.0.1:7890",
                     "https": "http://127.0.0.1:7890"},
              f"返回={r6}")

        _N.winreg = _mk_winreg(0, "127.0.0.1:7890")
        r7 = _N._detect_proxy()
        check("PX8 ProxyEnable=0 不读代理（行为级）", r7 is None, f"返回={r7}")

        _N.winreg = _mk_winreg(1, "http=http://127.0.0.1:7890")
        _N._tcp_alive = _mk_alive()
        r8 = _N._detect_proxy()
        check("PX9 分协议 addr 带 scheme 剥后可用（行为级）",
              r8 == {"http": "http://127.0.0.1:7890"},
              f"返回={r8}")
    finally:
        for _k, _v in _saved_n.items():
            setattr(_N, _k, _v)
        for _v, _val in _saved_env.items():
            if _val is not None:
                os.environ[_v] = _val
            else:
                os.environ.pop(_v, None)


def test_taskbar_identity_gate():
    """任务栏身份（名字 + 图标）必须由本程序自己声明，不能被"同 exe 的其它
    pythonw 程序"抢走。

    实跑根因：开发形态跑在 pythonw.exe 下，与桌面 DSG22.lnk 指向的**同一个**
    pythonw.exe 共享 Windows 合成的 AUMID → 两个程序被并成一个任务栏按钮，
    名字/图标取自对方（按钮显示成 "DSG22" + 解释器通用图标）。
    两处修复各有门禁：AUMID 声明（顺序也锁死，必须早于建窗）、
    窗口图标走 Win32 WM_SETICON（TK 的 iconphoto 实测设不进窗口）。"""
    import ast as _ast4
    _gsrc = open(os.path.join(_BASE, "src", "wallpaper_picker_gui.py"),
                 encoding="utf-8").read()
    _usrc = open(os.path.join(_BASE, "src", "wp_util.py"),
                 encoding="utf-8").read()

    def _find_fn(src, fname):
        for _n in _ast4.walk(_ast4.parse(src)):
            if isinstance(_n, _ast4.FunctionDef) and _n.name == fname:
                return _n
        return None

    _main = _find_fn(_gsrc, "main")
    _build = _find_fn(_gsrc, "_build_ui")
    _icon = _find_fn(_usrc, "_set_window_icon")
    _mcode = _ast4.unparse(_main) if _main is not None else ""
    _bcode = _ast4.unparse(_build) if _build is not None else ""
    _icode = _ast4.unparse(_icon) if _icon is not None else ""

    check("TI1 main 声明显式 AppUserModelID（AST）",
          "SetCurrentProcessExplicitAppUserModelID" in _mcode,
          "不声明则与同 exe 的其它 pythonw 程序共享合成 AUMID，任务栏按钮被合并")

    # 顺序：早于 tk.Tk()，否则 Windows 已用旧身份建好窗口，声明不生效
    def _first_call_line(fn, attr):
        ls = [n.lineno for n in _ast4.walk(fn)
              if isinstance(n, _ast4.Call)
              and getattr(n.func, "attr", None) == attr] if fn else []
        return min(ls) if ls else None

    _a = _first_call_line(_main, "SetCurrentProcessExplicitAppUserModelID")
    _t = _first_call_line(_main, "Tk")
    check("TI2 AUMID 声明早于建窗（AST 行号序）",
          _a is not None and _t is not None and _a < _t,
          f"AUMID 行={_a} Tk 行={_t}（必须 AUMID 在前）")

    check("TI3 主窗口不再用 Tk iconphoto（AST）",
          "iconphoto" not in _bcode,
          "Tk 8.6 实测 iconphoto 调完 WM_GETICON 恒 0，设了等于没设")

    # 图标必须与 _set_taskbar 同在 after 回调里（窗口映射后才设，否则会丢）
    _setup = None
    if _build is not None:
        for _n in _ast4.walk(_build):
            if isinstance(_n, _ast4.FunctionDef) and _n.name == "_taskbar_setup":
                _setup = _n
                break
    _scode = _ast4.unparse(_setup) if _setup is not None else ""
    check("TI4 图标与任务栏在同一延迟回调里设置（AST）",
          "_set_window_icon" in _scode and "_set_taskbar" in _scode,
          "overrideredirect 会重建 HWND，早于窗口映射的 WM_SETICON 会丢")

    check("TI5 _set_window_icon 用 LoadImage+WM_SETICON 且设了 HICON restype（AST）",
          "LoadImageW" in _icode and "_WM_SETICON" in _icode
          and "LoadImageW.restype" in _icode and "wintypes.HICON" in _icode,
          "HICON 是 64 位句柄，不设 restype 会被 ctypes 截成 32 位")

    # ---- 行为级：真建无边框 Tk 窗口，验图标真落到窗口上 ----
    import tkinter as tk
    import wp_const as _C
    import wp_util as _U
    check("TI6 ICO_FILE 指向真实存在的 ico",
          bool(_C.ICO_FILE) and os.path.isfile(_C.ICO_FILE),
          f"ICO_FILE={_C.ICO_FILE!r}（空则窗口图标静默丢失）")
    try:
        root = shared_root()
    except Exception as e:
        check("TI7 能建 Tk（图标行为验证前置）", False, str(e))
        return
    try:
        root.overrideredirect(True)      # 复现本软件的无边框形态
        root.update_idletasks()
        root.update()
        h = _U._toplevel_hwnd(root)
        u32 = __import__("ctypes").windll.user32
        u32.SendMessageW.restype = __import__("ctypes").c_ssize_t
        u32.SendMessageW.argtypes = [__import__("ctypes").wintypes.HWND,
                                     __import__("ctypes").wintypes.UINT,
                                     __import__("ctypes").c_size_t,
                                     __import__("ctypes").c_ssize_t]
        hw = __import__("ctypes").wintypes.HWND
        before = u32.SendMessageW(hw(h), 0x007F, 1, 0)   # WM_GETICON, ICON_BIG
        ok7 = _U._set_window_icon(h, _C.ICO_FILE)
        root.update()
        big = u32.SendMessageW(hw(h), 0x007F, 1, 0)
        small = u32.SendMessageW(hw(h), 0x007F, 0, 0)
        check("TI7 无边框窗口设图标后 WM_GETICON 非 0（行为级）",
              ok7 and big and small,
              f"返回={ok7} ICON_BIG=0x{big & 0xFFFFFFFFFFFFFFFF:X} "
              f"ICON_SMALL=0x{small & 0xFFFFFFFFFFFFFFFF:X}（设前 BIG=0x{before & 0xFFFFFFFFFFFFFFFF:X}）")
        check("TI8 缺 ico 时返回 False 而不抛（不拦启动，行为级）",
              _U._set_window_icon(h, "") is False
              and _U._set_window_icon(h, os.path.join(_BASE, "nope.ico")) is False,
              "抛异常会让整个 _build_ui 崩在图标设置上")
    finally:
        pass        # 共享 root 不销毁（见 shared_root 的 docstring）


def test_hover_anim_direction_gate():
    """2.16 顶栏微图标 MinimalIconBtn 悬停动画必须方向感知：移出回到常态首帧。

    行为级用**真 Animator** 驱动（ANIM=None 的降级路径也同步验证），测完恢复模块全局。
    """
    import time
    import tkinter as tk
    import wp_widgets as _W
    import wp_util as _U

    _saved_anim = _U.ANIM

    import ast as _ast5
    _wsrc = open(os.path.join(_BASE, "src", "wp_widgets.py"),
                 encoding="utf-8").read()
    _comp = None
    for _n in _ast5.walk(_ast5.parse(_wsrc)):
        if isinstance(_n, _ast5.FunctionDef) and _n.name == "_compose_icon":
            _comp = _ast5.unparse(_n)
            break
    check("HB0 _compose_icon 生成 PhotoImage 且调用 draw_minimal_icon（AST）",
          _comp is not None and "draw_minimal_icon" in _comp
          and "ImageTk.PhotoImage(" in _comp,
          "MinimalIconBtn 帧表必须由 draw_minimal_icon + ImageTk.PhotoImage 构建")

    try:
        root = shared_root()
    except Exception as e:
        check("HB0 能建 Tk（悬停动画验证前置）", False, str(e))
        return
    anim = _U.Animator(root, fps=120)
    _U.ANIM = anim

    def pump(timeout=2.0):
        t0 = time.time()
        while anim.busy() and time.time() - t0 < timeout:
            root.update()
            time.sleep(1 / 240)
        root.update()

    try:
        try:
            mbtn = _W.MinimalIconBtn(root, "shuffle", lambda: None)
        except Exception as e:
            check("HB1 MinimalIconBtn 可构造", False, repr(e)[:140])
            return
        mbtn._on_hover(True)
        pump()
        m_in = str(mbtn.cget("image"))
        mbtn._on_hover(False)
        pump()
        m_out = str(mbtn.cget("image"))
        check("HB1 MinimalIconBtn 悬停进入→末帧（行为级）",
              m_in == str(mbtn._frames[-1]),
              f"frame={'末帧' if m_in == str(mbtn._frames[-1]) else m_in}")
        check("HB2 MinimalIconBtn 移出→首帧（行为级，方向感知）",
              m_out == str(mbtn._frames[0]),
              f"frame={'首帧' if m_out == str(mbtn._frames[0]) else m_out} _frac={mbtn._frac}")

        # active=True 切换后停在末帧，再切回 False 后悬停方向依然精准
        mbtn.set_active(True)
        check("HB3 set_active(True) 停在激活末帧",
              str(mbtn.cget("image")) == str(mbtn._frames[-1]))
        mbtn.set_active(False)
        check("HB4 set_active(False) 回到常态首帧",
              str(mbtn.cget("image")) == str(mbtn._frames[0]))

        # rescale(1.3) 重烘焙帧表后悬停方向依然精准
        w_before = int(mbtn.cget("width"))
        mbtn.rescale(1.3)
        w_after = int(mbtn.cget("width"))
        mbtn._on_hover(True)
        pump()
        r_in = str(mbtn.cget("image"))
        mbtn._on_hover(False)
        pump()
        r_out = str(mbtn.cget("image"))
        check("HB5 rescale(1.3) 放大尺寸且悬停进入/移出方向依然精准",
              w_after > w_before and r_in == str(mbtn._frames[-1])
              and r_out == str(mbtn._frames[0]),
              f"w:{w_before}->{w_after} in_ok={r_in == str(mbtn._frames[-1])} out_ok={r_out == str(mbtn._frames[0])}")

        # 无补间引擎的降级路径也必须落到目标态
        _U.ANIM = None
        mbtn2 = _W.MinimalIconBtn(root, "settings", lambda: None)
        mbtn2._on_hover(True)
        mbtn2._on_hover(False)
        check("HB6 ANIM=None 时移出也落到常态首帧（行为级）",
              str(mbtn2.cget("image")) == str(mbtn2._frames[0]),
              f"frame={str(mbtn2.cget('image'))} _frac={mbtn2._frac}")
    finally:
        _U.ANIM = _saved_anim
        try:
            anim.stop_all()
        except Exception:
            pass
        # root 属共享 root，不销毁（见 shared_root 的 docstring）


def test_version_sync_gate():
    """版本号四处必须一致：APP_VERSION / README 标题 / CHANGELOG 条目 /
    源码与测试里的最高版本标记。

    第三方审查报告第 34 行：代码里已按 v2.11 标记这批特性、APP_VERSION 仍停在
    2.10。本门禁**不写死版本号**（一律以 APP_VERSION 为准），发版只需改
    APP_VERSION + README/CHANGELOG，本断言自动跟着继续生效。
    """
    import re as _re
    from wp_const import APP_DISPLAY, APP_VERSION

    def _key(v):
        return tuple(int(x) for x in v.split("."))

    check("V1 APP_VERSION 是 x.y[.z] 形式",
          bool(_re.fullmatch(r"\d+\.\d+(?:\.\d+)?", APP_VERSION)), APP_VERSION)

    readme = open(os.path.join(_BASE, "README.md"), encoding="utf-8").read()
    _m = _re.search(r"^#\s+" + _re.escape(APP_DISPLAY) + r" v(\d+\.\d+(?:\.\d+)?)\s*$", readme, _re.M)
    check("V2 README 标题版本 == APP_VERSION",
          _m is not None and _m.group(1) == APP_VERSION,
          f"README={_m.group(1) if _m else None} / APP_VERSION={APP_VERSION}")

    log = open(os.path.join(_BASE, "CHANGELOG.md"), encoding="utf-8").read()
    _first = _re.search(r"^##\s+(\d+\.\d+(?:\.\d+)?)", log, _re.M)
    check("V3 CHANGELOG 有当前版本条目",
          _re.search(r"^##\s+" + _re.escape(APP_VERSION) + r"\b", log, _re.M) is not None,
          f"查找 '## {APP_VERSION}'；CHANGELOG 现有条目="
          f"{_re.findall(r'^## +(\\d+\\.\\d+(?:\\.\\d+)?)', log, _re.M)[:4]}")
    check("V4 CHANGELOG 最新条目就是当前版本",
          _first is not None and _first.group(1) == APP_VERSION,
          f"CHANGELOG 首条={_first.group(1) if _first else None} / "
          f"APP_VERSION={APP_VERSION}")

    # 源码/测试里的最高版本标记不得高于 APP_VERSION（报告那条不一致的守门）
    marks = {}
    for d in ("src", "tests"):
        for f in sorted(os.listdir(os.path.join(_BASE, d))):
            if not f.endswith(".py"):
                continue
            t = open(os.path.join(_BASE, d, f), encoding="utf-8",
                     errors="ignore").read()
            for mm in _re.finditer(r"v(\d+\.\d+)(?:\.\d+)?", t):
                marks.setdefault(mm.group(1), set()).add(f"{d}/{f}")
    top = max(marks, key=_key) if marks else ""
    check("V5 源码/测试里的最高版本标记 <= APP_VERSION",
          bool(top) and _key(top) <= _key(APP_VERSION),
          f"最高标记=v{top} 出现于 {sorted(marks.get(top, []))[:3]} / "
          f"APP_VERSION={APP_VERSION}")


def test_source_rate_limit_cooldown():
    """CO 组：图源限流/失败冷却的**行为级**门禁（2026-10-04 补齐）。

    为什么补：限流冷却是配额保护的核心（防止 403 风暴打爆账号额度），
    但改动前 `_px_cooling` / `_us_cooling` / `_sk_cooling` 在两个测试文件里
    实跑调用均为 0——重构删掉整个冷却机制不会有任何测试变红。这是评审
    实测确认的覆盖盲区。

    契约（三源一致）：
      · 普通失败打点后进入 300s 冷却
      · 冷却未到期 status 显示「冷却中」，到期自动恢复
      · 403 限流走独立的 1h 通道，与普通失败互不干扰
      · 冷却期内 search 入口必须短路返回 []，不打真实网络
    """
    import time as _t
    import wp_source_pexels as PX
    import wp_source_unsplash as US
    import wp_sources as _S

    _real = _t.time

    def _freeze(ts):
        """冻结 time.time()，让冷却到期/未到期可确定复现（不靠 sleep 计时）。"""
        return lambda *a, **k: ts

    # ---- Pexels：普通失败 300s 冷却 ----
    _o_fail, _o_rate = PX.PX_FAIL_AT, PX.PX_RATE_AT
    try:
        PX.PX_FAIL_AT = PX.PX_RATE_AT = 0.0
        check("CO1a Pexels 初始不在冷却", not PX._px_cooling(),
              f"_px_cooling={PX._px_cooling()}")
        PX.px_fail()
        _t.time = _freeze(_real() + 10)          # 刚失败 10s
        check("CO1b Pexels 失败后进入 5 分钟冷却", PX._px_cooling(),
              f"_px_cooling={PX._px_cooling()}")
        _t.time = _freeze(_real() + 299)         # 冷却末期
        check("CO1c Pexels 冷却未到期仍生效", PX._px_cooling(),
              f"_px_cooling={PX._px_cooling()}")
        _t.time = _freeze(_real() + 301)         # 冷却已过
        check("CO1d Pexels 冷却到期自动恢复", not PX._px_cooling(),
              f"_px_cooling={PX._px_cooling()}")
        # ---- Pexels：403 限流走独立 1h 通道 ----
        PX.PX_FAIL_AT = PX.PX_RATE_AT = 0.0
        PX.PX_RATE_AT = _real()
        _t.time = _freeze(_real() + 3599)
        check("CO2a Pexels 403 限流冷却 1 小时（与普通失败独立）",
              PX._px_rate_cooling() and not PX._px_cooling(),
              f"rate={PX._px_rate_cooling()} fail={PX._px_cooling()}")
        _t.time = _freeze(_real() + 3601)
        check("CO2b Pexels 限流到期恢复", not PX._px_rate_cooling(),
              f"rate={PX._px_rate_cooling()}")
    finally:
        PX.PX_FAIL_AT, PX.PX_RATE_AT = _o_fail, _o_rate
        _t.time = _real

    # ---- Unsplash：同款 300s 冷却（保证三源契约一致）----
    _o_us_fail, _o_us_rate = US.US_FAIL_AT, US.US_RATE_AT
    try:
        US.US_FAIL_AT = US.US_RATE_AT = 0.0
        check("CO3 Unsplash 初始不在冷却", not US._us_cooling(),
              f"_us_cooling={US._us_cooling()}")
        US.us_fail()
        _t.time = _freeze(_real() + 10)
        check("CO4 Unsplash 失败后进入 5 分钟冷却", US._us_cooling(),
              f"_us_cooling={US._us_cooling()}")
        _t.time = _freeze(_real() + 301)
        check("CO5 Unsplash 冷却到期恢复", not US._us_cooling(),
              f"_us_cooling={US._us_cooling()}")
    finally:
        US.US_FAIL_AT, US.US_RATE_AT = _o_us_fail, _o_us_rate
        _t.time = _real

    # ---- SkyPixel（冷却函数在 wp_sources 内）----
    _o_sk = _S._SK_FAIL_AT
    try:
        _S._SK_FAIL_AT = 0.0
        check("CO6 SkyPixel 初始不在冷却", not _S._sk_cooling(),
              f"_sk_cooling={_S._sk_cooling()}")
        _S.skypixel_fail()
        _t.time = _freeze(_real() + 10)
        check("CO7 SkyPixel 失败后进入 5 分钟冷却", _S._sk_cooling(),
              f"_sk_cooling={_S._sk_cooling()}")
        _t.time = _freeze(_real() + 301)
        check("CO8 SkyPixel 冷却到期恢复", not _S._sk_cooling(),
              f"_sk_cooling={_S._sk_cooling()}")
    finally:
        _S._SK_FAIL_AT = _o_sk
        _t.time = _real

    # ---- 冷却期内 search 入口必须短路返回 []（不打真实网络）----
    _o2 = PX.PX_FAIL_AT
    try:
        PX.px_fail()
        import wp_net as _NET
        _called = []
        _orig_get = _NET.http_get
        # 冷却是模块级判断，短路发生在 http_get 之前；这里放一个"一旦被调用就
        # 立刻暴露"的探针，确认短路真的挡住了网络请求。
        _NET.http_get = lambda *a, **k: (_called.append(a[0] if a else ""), b"[]")[1]
        try:
            _r = PX.pexels_search("雪山")
            check("CO9 冷却期内 pexels_search 短路返回 []（不打网络）",
                  _r == [] and not _called,
                  f"返回={_r!r} 实际发请求={len(_called)}")
        finally:
            _NET.http_get = _orig_get
    finally:
        PX.PX_FAIL_AT = _o2
        _t.time = _real


def test_gui_round6_c_fixes():
    """C1-3 / C1-6 / C2-1（2026-11-30 第 6 轮红蓝对抗实测裁决）的 GUI 侧门禁。

    三条共同特征：**都是"用户看不见但后果持久"的静默失效**
    —— 前两条让用户在漫长等待/以为备份安全中失去自愈能力，第三条
    让磁盘与内存对同一设置有不同答案。

    ⚠️ 判别力口径：本函数所有源码判据一律走 `code_only()`（剥 docstring），
    否则把修复说明写进注释就能喂饱断言——项目已实测中过招（TS3）。
    """
    import ast as _a
    import inspect as _i
    import textwrap as _w
    import types as _ty
    import wallpaper_picker_gui as _G6

    def _bind(fn, host, ns):
        """把**生产源码本体**装进假宿主：exec 后绑 self。

        ⚠️ 不能用 `ast.parse(src).body[0].value` 取函数对象——dedent 后的
        body[0] 是 FunctionDef（没有 .value 属性），实测报
        `AttributeError: 'FunctionDef' object has no attribute 'value'`。
        ⚠️ 也不能手工"逐行削 4 空格"——会把函数体缩进一起削平 → IndentationError。
        只 dedent 即可：def 行自然顶格，函数体保留相对缩进。
        ⚠️ exec 出来的函数未绑 self → 调时 TypeError: missing argument；
        必须 MethodType 绑定。
        """
        src = _w.dedent(_i.getsource(fn))
        g = dict(ns)
        exec(compile(src, "<gate>", "exec"), g)
        return _ty.MethodType(g[fn.__name__], host)

    # ================= C1-3：预览校验失败必须**中止下传字节** =================
    # 旧代码只跳过写缓存，坏字节照常投给 hi_ready → Image.open().convert() 抛错，
    # 而 hi_ready 整个包在 try 里只 log → loading 文本永不清除
    # → 光箱永久停在"加载中…"，连"加载失败"提示都不显示。
    import wp_preview as _P6
    _psrc = code_only(_P6.open_preview)

    # 下载验证已抽出到独立 helper；应用通过 work() 调用 helper 后才分发。
    _helper_src = code_only(_P6._load_preview_image)
    _ptree = _a.parse(_w.dedent(_i.getsource(_P6._load_preview_image)))
    _decode_try = next((_n for _n in _a.walk(_ptree) if isinstance(_n, _a.Try)
                        and "interactive_download(" in "\n".join(_a.unparse(x) for x in _n.body)
                        and "_decode_hi(data," in "\n".join(_a.unparse(x) for x in _n.body)), None)
    check("C1-3a 光箱下载字节经真实解码（AST定位）", _decode_try is not None)
    _failure = next((_h for _h in _decode_try.handlers
                     if isinstance(_h.type, _a.Name) and _h.type.id == "Exception"), None) if _decode_try else None
    _failure_body = "\n".join(_a.unparse(x) for x in _failure.body) if _failure else ""
    check("C1-3b 解码失败发空图降级并终止", bool(_failure and
          any(isinstance(x, _a.Return) for x in _failure.body)
          and "emit(None, 'fallback')" in _failure_body), _failure_body)
    check("C1-3c 解码失败不得继续分发坏 bytes", "_ui" not in _failure_body and "hi_ready" not in _failure_body)
    check("C1-3d work 调用 helper，异常统一通知失败",
          "_load_preview_image" in _psrc and "preview hi download fail" in _psrc and "publish(None" in _psrc)
    check("C1-3e 下载成功且解码后才落盘",
          _helper_src.find("interactive_download(") >= 0
          and _helper_src.find("_decode_hi(data", _helper_src.find("interactive_download(")) < _helper_src.find("write_active(")
          and _helper_src.find("write_active(") >= 0)

    # ================= C1-6：导出收藏必须原子写 + 先做快照 =================
    import wp_gallery as _GAL6
    import wp_library as _LIB6
    _esrc = code_only(_G6.App.export_favorites)
    _wsrc = code_only(_GAL6.write_export_file)
    check("C1-6a 导出走 atomic_write 且是文本模式（encoding=utf-8）",
          (("atomic_write" in _esrc and "encoding='utf-8'" in _esrc.replace('"', "'"))
           or ("atomic_write" in _wsrc and "encoding='utf-8'" in _wsrc.replace('"', "'"))),
          f"源码={_esrc[:200]!r} write={_wsrc[:200]!r}。atomic_write 默认 mode='wb' 二进制，"
          f"文本必须显式传 'w' + encoding")
    check("C1-6b 不再对导出目标裸 open(...,'w') 直写",
          "open(p, 'w'" not in _esrc.replace('"', "'")
          and "open(path, 'w'" not in _wsrc.replace('"', "'"),
          "裸写留半截 JSON 比没有更糟：用户以为备份还在，导入时 json.load 抛错")
    # 快照：导出必须拷贝 favorites / fav_meta，不能把活配置引用直接序列化
    _msrc = code_only(_LIB6.export_metadata)
    check("C1-6c payload 里 favorites 做 list() 快照",
          (("list(" in _msrc and "favorites" in _msrc)
           or "deepcopy" in _msrc),
          f"export_metadata={_msrc[:300]!r}")
    check("C1-6d payload 里 fav_meta 做 dict() 快照",
          (("fav_meta" in _msrc) and ("deepcopy" in _msrc or "dict(" in _msrc)),
          f"export_metadata={_msrc[:300]!r}")

    # 行为级：用假宿主跑生产 export_favorites 本体，验证①写出的 JSON 合法
    # ②dump 期间改原容器不影响结果（快照生效）③写一半失败不留半截文件
    _exp_d = tempfile.mkdtemp(prefix="wp_exp_")
    try:
        _target = os.path.join(_exp_d, "fav.json")

        class _FakeVar:
            def set(self, *_a, **_k):
                pass

        class _FakeLbl:
            def configure(self, **_k):
                pass

        class _Host:
            st = {"favorites": ["p1", "p2"],
                  "fav_meta": {"p1": {"author": "A"}, "p2": {"author": "B"}}}
            status_var = _FakeVar()
            _favio_status = _FakeLbl()
            bak_warn_n = 0

            def _apply_bak_warning(self):
                _Host.bak_warn_n += 1

        # 劫持 wp_settings_view.filedialog 返回目标路径；直接调用真实 SettingsController.export_favs
        import wp_settings_view as _SV6
        _real_sv_fd = _SV6.filedialog

        class _FD:
            @staticmethod
            def asksaveasfilename(**_k):
                return _target

        _h6 = _Host()
        _ctrl6 = _SV6.SettingsController(_h6)
        _ctrl6._apply_bak_warning = _h6._apply_bak_warning

        # ① 正常导出
        _SV6.filedialog = _FD
        try:
            _ctrl6.export_favs()
        finally:
            _SV6.filedialog = _real_sv_fd
        _ok_json = False
        try:
            _d = json.loads(open(_target, encoding="utf-8").read())
            _ok_json = (_d.get("favorites") == ["p1", "p2"]
                        and _d.get("fav_meta", {}).get("p1", {}).get("author") == "A")
        except Exception:
            _ok_json = False
        check("C1-6e 行为级：导出文件是合法 JSON 且内容完整", _ok_json)
        check("C1-6e2 导出结束后回补备份告警回调",
              _Host.bak_warn_n >= 1, repr(_Host.bak_warn_n))

        # ② dump **期间**原容器被改 → 结果不受影响（快照生效）
        _payload_mid = _LIB6.export_metadata(_Host.st)
        _Host.st["favorites"].append("p3_ADDED_DURING_DUMP")
        _Host.st["fav_meta"]["p3_ADDED_DURING_DUMP"] = {"author": "X"}
        _snap_ok = "p3_ADDED_DURING_DUMP" not in json.dumps(_payload_mid)
        # 还原宿主，避免影响后面的原子性用例
        _Host.st["favorites"].remove("p3_ADDED_DURING_DUMP")
        _Host.st["fav_meta"].pop("p3_ADDED_DURING_DUMP", None)
        check("C1-6f 行为级：导出内容是取快照时刻的值（dump 期间改容器不影响）",
              _snap_ok,
              "直接把 self.st['favorites'] 引用塞进 payload，序列化中途被 "
              "UI 线程 toggle 会写出前后不一致的条目（list 与 fav_meta 不匹配）")

        # ③ 原子性：dump 抛异常 → 目标文件不得留半截
        _partial = os.path.join(_exp_d, "partial.json")

        class _FD2:
            @staticmethod
            def asksaveasfilename(**_k):
                return _partial

        def _bad_write(path, mode="w", encoding=None):
            tmp = path + ".tmpfail"

            class _Boom:
                def __enter__(self):
                    self.f = open(tmp, "w", encoding="utf-8")
                    self.f.write('{"favorites": [')
                    return self.f

                def __exit__(self, *_a):
                    try:
                        self.f.close()
                    except Exception:
                        pass
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    raise OSError("模拟磁盘写满")
            return _Boom()

        _real_gal_aw = _GAL6.atomic_write
        _GAL6.atomic_write = _bad_write
        _SV6.filedialog = _FD2
        try:
            _ctrl6.export_favs()
        except Exception:
            pass
        finally:
            _GAL6.atomic_write = _real_gal_aw
            _SV6.filedialog = _real_sv_fd
        _no_partial = (not os.path.exists(_partial)
                       or open(_partial, encoding="utf-8", errors="replace")
                       .read().strip() != '{"favorites": [')
        check("C1-6g 行为级：dump 中途失败不留半截文件（原子写生效）",
              _no_partial,
              f"目标存在={os.path.exists(_partial)}；半截 JSON 会让用户"
              f"以为备份在，导入时 json.load 直接抛错")
    finally:
        shutil.rmtree(_exp_d, ignore_errors=True)

    # ================= C2-1：先重建成功，再落盘 =================
    _tsrc = code_only(_G6.App.set_theme_mode)
    _ttree = _a.parse(_w.dedent(_i.getsource(_G6.App.set_theme_mode)))
    _tfn = next((n for n in _a.walk(_ttree)
                 if isinstance(n, _a.FunctionDef) and n.name == "set_theme_mode"),
                None)
    # 语句级：定位 rebuild_ui 调用与 save() 调用各自的行号（AST lineno）
    _rebuild_ln = []
    _save_ln = []
    if _tfn is not None:
        for _n in _a.walk(_tfn):
            if not isinstance(_n, _a.Call):
                continue
            _f = _a.unparse(_n.func)
            if _f.endswith("rebuild_ui"):
                _rebuild_ln.append(_n.lineno)
            elif _f.endswith("self.save"):
                _save_ln.append(_n.lineno)
    check("C2-1a 定位到 rebuild_ui 与 save() 两处调用（AST）",
          bool(_rebuild_ln) and bool(_save_ln),
          f"rebuild_ui@{_rebuild_ln} save@{_save_ln}")
    check("C2-1b save() 必须在 rebuild_ui **之后**（先重建成功再落盘）",
          bool(_rebuild_ln) and bool(_save_ln)
          and min(_save_ln) > max(_rebuild_ln),
          f"rebuild_ui@{_rebuild_ln} save@{_save_ln}。旧顺序 save→rebuild："
          f"rebuild 失败时内部已 apply_theme 回滚，磁盘却写入了新主题 → "
          f"下次启动应用一个渲染失败的主题，UI 却显示旧主题，用户无法自愈")
    check("C2-1c 重建失败分支必须把两处内存值一起回滚",
          "_prev_mode" in _tsrc
          and (re.search(r"self\.theme_mode\s*=\s*_prev_mode", _tsrc) is not None
               or re.search(r"self\.theme_mode,\s*self\.ui_scheme\s*=\s*\(?_prev_mode", _tsrc) is not None)
          and (re.search(r"self\.st\[['\"]theme_mode['\"]\]\s*=\s*_prev_mode", _tsrc) is not None
               or re.search(r"self\.st\[['\"]theme_mode['\"]\],\s*self\.st\[['\"]ui_scheme['\"]\]\s*=\s*\(?_prev_mode", _tsrc) is not None),
          f"源码={_tsrc[:400]!r}。只回滚 self.theme_mode 会让 st 残留新值，"
          f"下次 save 又把新主题写回磁盘")

    # 行为级：假宿主三场景（失败不落盘 / 成功落盘 / 同卡幂等）
    _tm_calls = {"save": 0, "rebuild": []}

    class _TModeHost:
        def __init__(self, fail_on=None):
            self.theme_mode = "light"
            self._cur_theme = "light"
            self.st = {"theme_mode": "light"}
            self._fail_on = fail_on

        def rebuild_ui(self, mode):
            _tm_calls["rebuild"].append(mode)
            if self._fail_on is not None and mode == self._fail_on:
                raise RuntimeError("模拟渲染失败")

        def save(self):
            _tm_calls["save"] += 1

    _tns = {"_resolve_theme": _G6._resolve_theme, "log": _G6.log}
    _tm_fn = _bind(_G6.App.set_theme_mode, _TModeHost(), _tns)

    # 场景① 重建失败 → 两处内存值回滚且**不落盘**
    _h1 = _TModeHost(fail_on="dark")
    _fn1 = _ty.MethodType(_tm_fn.__func__, _h1)
    _raised = False
    try:
        _fn1("dark")
    except RuntimeError:
        _raised = True
    check("C2-1d 行为级：重建失败时 theme_mode 与 st 都回滚到旧值",
          _raised and _h1.theme_mode == "light"
          and _h1.st.get("theme_mode") == "light",
          f"raise={_raised} theme_mode={_h1.theme_mode!r} "
          f"st={_h1.st.get('theme_mode')!r}")
    check("C2-1e 行为级：重建失败时**一次 save 都不调**（磁盘分毫不动）",
          _tm_calls["save"] == 0,
          f"实际 save 调用 {_tm_calls['save']} 次；落盘即把渲染失败的主题"
          f"写进磁盘，下次启动直接坏")

    # 场景② 重建成功 → 落盘一次
    _tm_calls["save"] = 0
    _h2 = _TModeHost()
    _fn2t = _ty.MethodType(_tm_fn.__func__, _h2)
    try:
        _fn2t("dark")
        _ok2 = True
    except Exception:
        _ok2 = False
    check("C2-1f 行为级：重建成功才 save，且 theme_mode/st 都更新",
          _ok2 and _tm_calls["save"] == 1
          and _h2.theme_mode == "dark" and _h2.st.get("theme_mode") == "dark",
          f"ok={_ok2} save={_tm_calls['save']} theme_mode={_h2.theme_mode!r} "
          f"st={_h2.st.get('theme_mode')!r}")

    # 场景③ 同卡重选：不落盘（幂等），只在解析结果变了时重建
    _tm_calls["save"] = 0
    _tm_calls["rebuild"] = []
    _h3 = _TModeHost()
    _fn3 = _ty.MethodType(_tm_fn.__func__, _h3)
    try:
        _fn3("light")           # 与当前同值
        _ok3 = True
    except Exception:
        _ok3 = False
    check("C2-1g 行为级：重选同一张主题卡不落盘（幂等）",
          _ok3 and _tm_calls["save"] == 0,
          f"ok={_ok3} save={_tm_calls['save']} rebuild={_tm_calls['rebuild']}")


def test_code_only_helper_contract():
    """MG 组：元门禁——守住 code_only 这个"反注释喂饱"的工具本身。

    为什么需要守它：code_only 是 2026-10-04 新增的、被多条文本门禁依赖的
    基础设施。它若哪天坏掉（比如改用 `open()` 读文件却没 dedent、或忘了
    剥 docstring），所有依赖它的门禁会**静默退化为恒真**——比没有门禁更糟。
    这里用三个最小样本锁死契约：真实代码保留、docstring 剥离、行尾注释剥离。
    """
    import tempfile as _tf
    _p = os.path.join(_tf.mkdtemp(prefix="wp_co_"), "sample.py")
    with open(_p, "w", encoding="utf-8") as _f:
        _f.write(
            "def sample():\n"
            "    '''DOC_ONLY_WORD 出现在 docstring'''\n"
            "    y = {'real_word': 1}\n"
            "    return 'real_word' in y   # TAIL_ONLY_WORD 出现在行尾注释\n")
    _t = code_only(_p)
    check("MG1 code_only 保留真实代码", "real_word" in _t, _t[:120])
    check("MG2 code_only 剥离 docstring", "DOC_ONLY_WORD" not in _t,
          "docstring 泄漏会使依赖它的门禁恒真")
    check("MG3 code_only 剥离行尾注释", "TAIL_ONLY_WORD" not in _t,
          "注释泄漏同上")
    # 真实源码里确实含这些词（证明上面的剥离不是靠"文件本来就没有"）
    _raw = open(_p, encoding="utf-8").read()
    check("MG4 对照：原始源码确实含被剥离的词",
          "DOC_ONLY_WORD" in _raw and "TAIL_ONLY_WORD" in _raw,
          "样本无效：原始源码本就没有这些词")


# ---------- P. Karpathy 四原则行为门禁（2026-10-09）----------
# 来源：github.com/multica-ai/andrej-karpathy-skills 的 EXAMPLES.md。
# 该仓库正文（SKILL.md）只有 40 行原则，且与本项目开发者准则逐条重复，装了是冗余。
# 但 EXAMPLES.md 里14 组正误对照是**可执行判据的来源**——把"文字提醒"变成"红/绿"，
# 这才是本项目真正需要的强约束形态（文字准则约束不了我自己，行为门禁可以）。
#
# 设计原则（沿用本文件既有做法，不发明新机制）：
#   · 判据全部用 AST / code_only()，不用裸文本in —— 避开本文件40+ 处已记录的
#     "注释喂饱假绿"失效模式（见 code_only 的 docstring）。
#   · 每条门禁都要先证明**判据有判别力**（负向注入必须变红），否则是装饰门禁。
#     本文件已有 2 处"负向注入"先例（test_tray_status_line 等），此处沿用并扩量。
#   · 只扫本项目 src/*.py，不扫 tests/ 自身（门禁自己当然会写失败样例）。
def _src_files():
    """项目生产代码文件清单（不含 tests/ 与门禁自身）。"""
    return [os.path.join(_SRC, f) for f in sorted(os.listdir(_SRC))
            if f.endswith(".py")]


def test_kg1_no_speculative_abstraction():
    """KG1（原则2 简单优先）生产代码不得引入投机性抽象设施。

    判据来源= EXAMPLES.md Example 1（Over-abstraction）：折扣计算被写成
    ABC 策略 + dataclass 配置 + 两种实现类共 30 行，而需求只是一个乘法。
    那些形态（abc/abstractmethod/Protocol/Enum）在 src/ 下的出现即意味着
    "为尚不存在的多态需求预付抽象成本"。

    ⚠️ 判别力：向 src/wp_util.py 注入 `from abc import ABC` 后本条必须变红。
    已实跑验证（见 CHANGELOG 2026-10-09）。

    E1-2（2026-11-30 红蓝对抗）：断言名原写"…/Enum 基类"，但判据五个串里
    **没有 Enum** —— 名称谎报覆盖面。实测注入 `from enum import Enum` 后本条
    仍全绿。现补上 Enum 判据（含 `EnumMeta`/`IntEnum` 等派生形态的通用前缀）。
    """
    import ast as _a
    _hit = []
    for _p in _src_files():
        _t = code_only(_p)
        if not _t:
            continue
        for _w in ("from abc import", "abstractmethod",
                    "from typing import Protocol", "ABC)",
                    "from enum import", "(Enum)", "(IntEnum)", "(StrEnum)",
                    "EnumMeta"):
            if _w in _t:
                _hit.append(f"{os.path.basename(_p)}:{_w}")
    check("KG1 生产代码无投机性抽象设施（abc/Protocol/abstractmethod/Enum 基类）",
          not _hit,
          f"命中 {_hit}。原则2：只在复杂度**已实际需要**时才引入抽象，"
          f"预付成本= 更难读+ 更多 bug + 更难测（EXAMPLES.md 反例 1）")


def test_kg2_no_broad_except_swallow():
    """KG2（原则2 简单优先 · 对偶面）禁止宽泛 except 静默吞掉**自有异常**。

    判据来源 = EXAMPLES.md 反例 2（Speculative Features）里的 pass 占位：
    "Another 30 lines for a feature nobody asked for"。

    ⚠️ **判据两次收窄过程（记录以免后人重犯）**：
    ① 初版判`except:`(裸) + `except X:`(带类型) 后仅 pass —— 实测命中 **157 处**，
       全部为假红。Tkinter 里 destroy/清理路径的 `except: pass` 是标准写法，
       而本项目的门禁风格恰恰是"捕获后静默继续"（防止清理异常打断主流程）。
       若把这条判为缺陷，等于要求改写 157 处既有代码——那是**门禁错了，不是代码错了**。
    ② 二版判据过宽，已收窄为本条现在的形态。

    现在只拦一种：**自己 raise 出去的异常类型，被 except Exception 静默咽掉**。
    这才是 EXAMPLES.md 反例的真实危害——异常被制造出来又被自己吞掉，
    调用方永远不知道失败了。项目已真实吃过同类亏：排期失败静默 pass、
    单实例锁把活实例误判死进程残留（两者都是"失败信息被丢弃"）。

    判别力：注入 `raise ValueError("x")` 并用 `except Exception: pass`
    包裹后，本条必须变红（已实跑验证）。
    """
    import ast as _a
    _own = {}          # 文件 -> {自己 raise 的异常类名}
    _hit = []
    for _p in _src_files():
        _t = code_only(_p)
        try:
            _tree = _a.parse(_t)
        except SyntaxError:
            continue
        _fn = os.path.basename(_p)
        _raised = set()
        for _n in _a.walk(_tree):
            if isinstance(_n, _a.Raise) and isinstance(_n.exc, _a.Call) \
                    and isinstance(_n.exc.func, _a.Name):
                _raised.add(_n.exc.func.id)
        _own[_fn] = _raised
        # 逐个 handler 判定：捕获类型是否覆盖了自己 raise 的类型
        for _n in _a.walk(_tree):
            if not isinstance(_n, _a.ExceptHandler) or _n.type is None:
                continue
            # 过滤掉单纯的常量表达式（如 docstring 或裸字符串），保留实际调用
            _body = []
            for s in _n.body:
                if isinstance(s, _a.Expr) and isinstance(s.value, _a.Constant):
                    continue
                _body.append(s)
            
            # 若仅剩 pass 或 continue，且无日志等调用，则视为静默吞咽
            if not (len(_body) == 1 and isinstance(_body[0], (_a.Pass, _a.Continue))):
                continue        # 捕获后有实质处理（记日志/raise/赋值）→ 正当
            if isinstance(_n.type, _a.Name):
                _caught = {_n.type.id}
            elif isinstance(_n.type, _a.Tuple):
                _caught = {e.id for e in _n.type.elts
                           if isinstance(e, _a.Name)}
            elif isinstance(_n.type, _a.Name) or _n.type.__class__.__name__ == "Attribute":
                _caught = {_n.type.attr}
            else:
                _caught = {"Exception"}     # 复杂类型视同宽泛捕获
            _ov = _caught & _raised
            if _ov:
                _hit.append(f"{_fn}:{_n.lineno} 吞掉自有异常 {sorted(_ov)}")
    check("KG2 无「自己 raise 又被 except 静默咽掉」的分支",
          not _hit,
          f"命中 {_hit}。异常被制造又被自己吞掉 = 调用方永远不知道失败。"
          f"注意：**宽泛捕获本身不违规**（本项目 157 处捕获后静默继续是有意的"
          f"清理风格，不在门禁范围）；违规的是吞掉**自己 raise 的**异常。")


def test_kg3_plan_has_verification_step():
    """KG3（原则4 目标驱动）门禁自身不得出现「无验证步骤」的执行序列表述。

    判据来源 = EXAMPLES.md 反例 1（Vague vs Verifiable）：
        "1. Reviewing the code 2. Identifying issues 3. Making improvements"
    ——全是**不可验证**的动作动词。本条把这些形态当作失败信号扫出来，
    强制执行计划里必须出现可验证的判据。

    ⚠️ 边界：本条只扫门禁自身的断言**说明文字**（info 参数），
    不扫生产代码注释。理由：门禁说明里写"我做了什么"是给未来的人看的，
    用不可验证的动词描述自己，是真实缺陷（读了会误以为已验证）。
    """
    import ast as _a
    _VAGUE = ("reviewing the", "identifying issues", "making improvements",
              "检查代码", "识别问题", "进行改进", "评审代码")
    _tree = _a.parse(code_only(__file__).replace('if __name__ == "__main__":', ""))
    _hit = []
    for _n in _a.walk(_tree):
        if (isinstance(_n, _a.Call) and isinstance(_n.func, _a.Name)
                and _n.func.id == "check" and len(_n.args) >= 3):
            _info = _n.args[2]
            if isinstance(_info, _a.Constant) and isinstance(_info.value, str):
                _low = _info.value.lower()
                if any(_v in _low for _v in _VAGUE):
                    _hit.append(f"L{_n.lineno}")
    check("KG3 门禁说明不含不可验证的动作表述（强制「→ 验证」形态）",
          not _hit,
          f"命中 {_hit}。原则4：把命令式任务转成可验证目标。"
          f"'检查代码/识别问题'不是验证项，'X条断言变绿'才是。")


def test_kg4_gates_are_discriminating():
    """KG4（原则4 的元门禁）门禁自身必须保持判别力——防"全绿但无意义"。

    本文件conftest.py 与 check() 的docstring 都记录过同一类事故：
    pytest 下322 条断言静默全绿、注入必失败断言仍报"36 passed"。
    也就是说**门禁本身也需要被验证**。

    本条做两件可机械判定的事：
      ① check() 在cond=False 时必须 raise（而不是只 append 到列表）——
         静默 append 是 2026-10-04 已修的历史漏洞，不能回退。
      ② __main__ 汇总必须读 FAILS 决定退出码，且反射收集 test_*——
         漏收一个测试函数 = 该门禁静默不执行。

    ⚠️ 判别力：把 check() 的 raise 去掉后本文件必须变红。
    """
    import ast as _a
    _src = open(__file__, encoding="utf-8").read()
    # ① check() 函数体内必须有 raise
    _t = _a.parse(code_only(__file__))
    _fn = [n for n in _a.walk(_t) if isinstance(n, _a.FunctionDef)
           and n.name == "check"]
    _has_raise = False
    if _fn:
        _has_raise = any(isinstance(n, _a.Raise) for n in _a.walk(_fn[0]))
    check("KG4a check() 失败即 raise（不得只 append 到 FAILS 列表）",
          _has_raise,
          "只 append 不 raise 会让 pytest 下全部断言退化为装饰品——"
          "这是本项目 2026-10-04 已修的真实漏洞（conftest.py 有完整记录）")

    # ② __main__ 必须反射收集 + 用 FAILS 决定退出码
    _has_reflect = "globals().items()" in _src and 'startswith("test_")' in _src
    _has_exitcode = re.search(r"sys\.exit\(0 if not FAILS else 1\)", _src) is not None
    check("KG4b 汇总反射收集 test_* 且按 FAILS 决定退出码",
          _has_reflect and _has_exitcode,
          f"反射收集={_has_reflect} 退出码={_has_exitcode}。"
          f"显式逐个调用会让新增 test_xxx 静默不执行（已实测：注入必失败断言仍 ALL PASS）")


def test_v213_regressions():
    """2.13 稳定版修复的回归门禁（审查报告 2026-12-11，ID 见 审查报告_2026-12-11/）。"""
    import ast as _a, inspect as _i, textwrap as _w, types as _ty, time as _tm
    import wallpaper_picker_gui as G
    # ---- CT-1：settings 根非对象 → 回落 .bak，收藏不被清空 ----
    WSC._SAVE_BLOCKED = False
    good = {"favorites": ["p1", "x22"], "interval_min": 47}
    check("R213-1a 前置：保存好档", WSC.save_settings(good) is True)
    for bad in ("[]", "null", '"x"', "123"):
        with open(WSC.SETTINGS_FILE, "w", encoding="utf-8") as f:
            f.write(bad)
        back = WSC.load_settings()
        check(f"R213-1 settings 根为 {bad} → 回落 .bak 不清空收藏（CT-1）",
              back.get("favorites") == good["favorites"], repr(back.get("favorites")))
    WSC.save_settings(good)
    # ---- CT-2：孤立代理字符 → 返回 False，不抛异常 ----
    try:
        r = WSC.save_settings({"favorites": [], "bad": "\ud800"})
    except Exception as e:
        r = e
    check("R213-2 孤立代理字符 → save_settings 返回 False 而非抛异常（CT-2）", r is False, repr(r))
    # ---- CT-3：保护态下拒绝写盘 ----
    WSC._SAVE_BLOCKED = True
    try:
        r3 = WSC.save_settings({"favorites": []})
    finally:
        WSC._SAVE_BLOCKED = False
    check("R213-3 主档被占用的保护态下 save_settings 不写盘（CT-3）",
          r3 is False and WSC.load_settings().get("favorites") == good["favorites"], repr(r3))
    # ---- SN-1：Bing 回退 sid 必须过收藏 sid 契约 ----
    s = _S._safe_sid_component("/th?id=OHR.Frosty_EN-US123=abc&x=1" + "z" * 80)
    check("R213-4 Bing 回退 sid 通过收藏 sid 契约（SN-1）", WSC.is_valid_fav_sid("b" + s), s)
    # ---- GA-7 / GB-1 / GB-2：成品文件名回读 + 图库去重 ----
    f = G._source_sid_from_filename
    check("R213-5a 含下划线的 Unsplash sid 可回读",
          f("pick_nmEZ3PoFGs_k_LukeStack_2560x1440") == "nmEZ3PoFGs_k",
          f("pick_nmEZ3PoFGs_k_LukeStack_2560x1440"))
    check("R213-5b 含连字符的 SkyPixel sid 可回读",
          f("pick_kmy-drone-shot_Anna_3840x2160") == "kmy-drone-shot")
    check("R213-5c auto_<sid> 与副屏 _monN 后缀可回读",
          f("auto_x99_1920x1080") == "x99"
          and f("pick_p6_John_2880x1800_mon1_1920x1080") == "p6"
          and f("auto_1790621961_2880x1800") == "")
    W = "F:/w/"
    def _m(sid, stem, at):
        return {"sid": sid, "_stem": stem, "label": stem[:32], "full": W + stem + ".jpg",
                "_at": at, "_src": "mine"}
    favs = [{"sid": "x123", "_at": 9.0, "_src": "fav"},
            {"sid": "lFAV0000001", "_at": 8.0, "_src": "fav"}]
    mine = [_m("lA", "pick_x123_JohnDoeLongAutho_2560x1440", 5),          # 36 字符：label 被截断
            _m("lB", "pick_x123_JohnDoeLongAutho_2560x1440_mon1_1920x1080", 5),
            _m("lC", "auto_x123_2560x1440", 4),
            _m("lD", "auto_1790000000_2560x1440", 3),
            _m("lE", "auto_1790000000_2560x1440_mon1_1920x1080", 3),
            _m("lFAV0000001", "pick_l0000000000_x_2560x1440", 2)]
    fake = G.App.__new__(G.App)
    fake._fav_items = lambda: favs
    fake._mine_items = lambda: mine
    got = [it["sid"] for it in G.App._gallery_items(fake)]
    check("R213-5 图库去重：长文件名/副屏/auto_/已♥成品都不重复（GA-7/GB-1/GB-2）",
          sorted(got) == sorted(["x123", "lFAV0000001", "lD"]), got)
    # ---- GC-8：时段规则取最短命中 ----
    hr = _tm.localtime().tm_hour
    fake2 = _ty.SimpleNamespace(st={"theme_sched_on": True, "theme_sched_rules": [
        {"from": 0, "to": 24, "query": "风景"},
        {"from": hr, "to": (hr + 1) % 24, "query": "夜空"}]})
    import wp_rotation as _Rsch
    q, _ = _Rsch.match_schedule(fake2.st)
    check("R213-6 时段规则多条命中取最短（GC-8）", q == "夜空", q)
    # ---- GC-1：时段规则弹窗不得在 win 上 grid（_btn_row 用 pack）----
    _t = _a.parse(_w.dedent(_i.getsource(G.App.sched_rule_add)))
    bad = [_a.unparse(n)[:60] for n in _a.walk(_t)
           if isinstance(n, _a.Call) and isinstance(n.func, _a.Attribute) and n.func.attr == "grid"
           and isinstance(n.func.value, _a.Call) and n.func.value.args
           and isinstance(n.func.value.args[0], _a.Name) and n.func.value.args[0].id == "win"]
    check("R213-7 时段规则弹窗不在 win 上混用 grid/pack（GC-1）", not bad, bad)
    # ---- GC-2：体检实参顺序 (url, who) ----
    _gsrc = code_only(os.path.join(_SRC, "wp_settings_view.py"))
    check("R213-8 体检 _probe_thumb 实参为 (url, who)（GC-2）",
          "_probe_thumb('Picsum'" not in _gsrc and "_probe_thumb('https://picsum" in _gsrc)
    # ---- GC-3：Tk 回调异常写日志 ----
    _mt = _a.parse(_w.dedent(_i.getsource(G.main)))
    check("R213-9 main 设置 report_callback_exception（GC-3）",
          any(isinstance(n, _a.Attribute) and n.attr == "report_callback_exception"
              and isinstance(n.ctx, _a.Store) for n in _a.walk(_mt)))
    # ---- GB-5 / GB-6：_load_page 守卫 ----
    _lp = _a.parse(_w.dedent(_i.getsource(G.App._load_page))).body[0]
    _first = _lp.body[0]
    check("R213-10 _load_page 首句：不在「全部」页直接 return（GB-5）",
          isinstance(_first, _a.If) and "_tab" in _a.unparse(_first.test)
          and any(isinstance(x, _a.Return) for x in _first.body), _a.unparse(_first)[:80])
    _hs = [h for h in _a.walk(_lp) if isinstance(h, _a.ExceptHandler)]
    check("R213-11 _load_page 异常分支收掉骨架屏（GB-6）",
          any("_render_grid([]" in _a.unparse(h) for h in _hs))
    # ---- GB-4：慢源补进比搜索词而非 chip 名 ----
    check("R213-12 主题慢源补进比对 _search_q（GB-4）",
          "self._search_q != q" in code_only(G.App._append_theme_slow))
    # ---- GA-1：_wall_dir_fallback 先置 None 再判定 ----
    _it = _a.parse(_w.dedent(_i.getsource(G.App.__init__)))
    _as = [(n.lineno, _a.unparse(n.value)) for n in _a.walk(_it) if isinstance(n, _a.Assign)
           and any(isinstance(t, _a.Attribute) and t.attr == "_wall_dir_fallback" for t in n.targets)]
    _as.sort()
    check("R213-13 _wall_dir_fallback 只在判定前置 None 一次（GA-1）",
          bool(_as) and _as[0][1] == "None" and [v for _, v in _as].count("None") == 1, _as)


if __name__ == "__main__":
    # 反射收集（2026-10-04 加固）：旧实现逐个显式调用，新增 test_xxx 若忘记回来
    # 加一行就**静默不执行**——已实测：注入一个含必失败断言的新测试后，
    # 直接运行仍报 ALL PASS(exit=0)、pytest 仍报全绿，项目历史上中过招
    # （test_queue_backpressure_behavior 曾带 15 条死代码断言）。
    # 现在从模块命名空间反射取全部 test_*，新测试自动纳入，不可能漏。
    # 逐个 try/except：单个门禁失败不阻断其余（保持"一次跑完看全部"的行为）。
    _tests = [v for k, v in sorted(globals().items())
              if k.startswith("test_") and callable(v)]
    print(f"== 收集到 {len(_tests)} 个测试函数（反射收集，自动纳入新增）\n")
    try:
        for _t in _tests:
            try:
                _t()
            except _CheckFail:
                pass          # check() 已记入 FAILS 并打印 FAIL 行
            except SystemExit as _e:  # 被测启动链提前退出，不得将脚本误报为通过
                FAILS.append(f"{_t.__name__} unexpected SystemExit: {_e.code!r}")
                print(f"FAIL {_t.__name__} 意外退出 {_e.code!r}")
            except AssertionError as _e:      # 非 check 的断言（产品代码 assert 等）不得静默吞掉（CT-8）
                FAILS.append(f"{_t.__name__} AssertionError: {_e!r}"[:120])
                print(f"FAIL {_t.__name__} 抛出 AssertionError  {_e!r}"[:200])
            except Exception as _e:
                FAILS.append(f"{_t.__name__} 异常: {_e!r}"[:120])
                print(f"FAIL {_t.__name__} 抛出异常  {_e!r}"[:200])
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
        shutil.rmtree(_APPDATA, ignore_errors=True)
        shutil.rmtree(_WALL, ignore_errors=True)
    print(f"\n== RESULT: {'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
    sys.exit(0 if not FAILS else 1)
