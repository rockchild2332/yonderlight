# -*- coding: utf-8 -*-
"""PIL 烘焙层：品牌图标、纯净圆角卡片、悬停层与 1.2px 矢量图标。"""
from collections import OrderedDict, deque
import math, os, threading, weakref
from PIL import Image, ImageTk, ImageDraw, ImageFont, ImageFilter
import tkinter as tk

from wp_const import CS
from wp_i18n import t as _t
from wp_theme import current_palette, _hex2rgb, _lerp
from wp_util import CARD_LIFT, CARD_PAD, CARD_SLIDE, EASE, FONT_SCALE, FONT_UI, current_win_scale

_CARD_RADIUS = max(6, int(10 * CS))
_ICON_CACHE, _UNSET = {}, object()


def make_app_icon(size=64, super_sample=4):
    """绘制圆角渐变底 + 浅灰山峦应用图标（带尺寸缓存）。"""
    if size in _ICON_CACHE:
        return _ICON_CACHE[size]
    S = size * super_sample
    g0 = Image.new("RGB", (1, 2))
    g0.putdata([(24, 24, 26), (52, 52, 56)])
    grad = g0.resize((S, S), Image.BILINEAR)
    mask = Image.new("L", (S, S), 0)
    r = int(S * 0.225)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=r, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([1, 1, S - 2, S - 2], radius=r,
                        outline=(235, 235, 238, 90), width=max(2, S // 32))
    sr, sx, sy = int(S * 0.09), int(S * 0.68), int(S * 0.32)
    d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(215, 215, 220, 235))
    base = int(S * 0.78)
    d.polygon([(int(S * 0.12), base), (int(S * 0.42), int(S * 0.42)), (int(S * 0.66), base)],
              fill=(235, 235, 238, 235))
    d.polygon([(int(S * 0.44), base), (int(S * 0.66), int(S * 0.55)), (int(S * 0.9), base)],
              fill=(235, 235, 238, 170))
    d.rounded_rectangle([int(S * 0.1), base, int(S * 0.9), base + int(S * 0.05)],
                        radius=int(S * 0.02), fill=(235, 235, 238, 235))
    img = img.resize((size, size), Image.LANCZOS)
    _ICON_CACHE[size] = img
    return img


def _build_font_candidates():
    """扫描系统与用户字体目录，按现代中英文字体优先级构建 PIL 字体候选表。"""
    dirs = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
            "C:/Windows/Fonts"]
    preferred = (
        "MiSans-Regular.otf", "MiSans-Medium.otf", "MiSans-Regular.ttf",
        "HarmonyOS_Sans_SC_Regular.ttf", "HarmonyOS_Sans_SC_Medium.ttf",
        "NotoSansSC-VF.ttf", "Noto Sans SC (TrueType).otf", "NotoSansSC-Regular.otf",
        "SourceHanSansCN-Regular.otf", "SourceHanSansSC-Regular.otf",
        "msyh.ttc", "msyh.ttf", "segoeui.ttf",
    )
    out = []
    for name in preferred:
        for d in dirs:
            p = os.path.join(d, name) if d else ""
            if p and os.path.isfile(p) and p not in out:
                out.append(p)
    # 兜底通配扫描 MiSans / HarmonyOS / NotoSansSC
    kws = ("misans", "harmonyos_sans_sc", "notosanssc", "sourcehansans")
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        try:
            for fn in sorted(os.listdir(d)):
                low = fn.lower()
                if low.endswith((".ttf", ".otf", ".ttc")) and any(k in low for k in kws):
                    p = os.path.join(d, fn)
                    if p not in out:
                        out.append(p)
        except OSError:
            continue
    for fb in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf"):
        if fb not in out:
            out.append(fb)
    return out


_FONT_CANDIDATES = _build_font_candidates()
_FONT_CACHE, _MASK_CACHE = {}, {}
_FONT_TLS, _CACHE_LOCK = threading.local(), threading.Lock()
_GLOBAL_BAKE_EPOCH, _ACTIVE_CARDS = 0, weakref.WeakSet()


def _rounded_mask(size, radius, ss=4, epoch=None):
    """4x 超采样抗锯齿圆角蒙版（带尺寸缓存，线程安全）。"""
    key = (size[0], size[1], int(radius), ss)
    with _CACHE_LOCK:
        ep = _GLOBAL_BAKE_EPOCH if epoch is None else epoch
        hit = _MASK_CACHE.get(key)
    if hit is not None:
        return hit
    w, h = size
    sw, sh = w * ss, h * ss
    sr = min(int(radius) * ss, sw // 2, sh // 2)
    m = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=sr, fill=255)
    out = m.resize((w, h), Image.LANCZOS)
    with _CACHE_LOCK:
        if ep == _GLOBAL_BAKE_EPOCH:
            if len(_MASK_CACHE) > 64:
                _MASK_CACHE.clear()
            _MASK_CACHE[key] = out
    return out


def _load_font(px):
    """按像素字号加载系统字体（主线程与子线程分槽缓存，避免 FreeType 跨线程竞争）。"""
    if threading.current_thread() is threading.main_thread():
        cache = _FONT_CACHE
    else:
        cache = getattr(_FONT_TLS, "cache", None)
        if cache is None:
            _FONT_TLS.cache = cache = {}
    if px in cache:
        return cache[px]
    for path in _FONT_CANDIDATES:
        try:
            cache[px] = ImageFont.truetype(path, px)
            return cache[px]
        except Exception:
            continue
    cache[px] = ImageFont.load_default()
    return cache[px]


def _rgba_col(col):
    if isinstance(col, str):
        return _hex2rgb(col) + (255,)
    if len(col) == 3:
        return (int(col[0]), int(col[1]), int(col[2]), 255)
    return tuple(int(v) for v in col[:4])


def draw_minimal_icon(kind, px, rgba_col):
    """4x 超采样绘制 1.2px 极细矢量图标。"""
    col = _rgba_col(rgba_col)
    s = max(16, int(px) * 4)
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(2, int(round(1.2 * 4 * (px / 18.0))))
    m = s * 0.16
    cx, cy = s * 0.5, s * 0.5

    if kind in ("heart", "heart_fill"):
        pts = [(cx + 16 * math.sin(t) ** 3 * s * 0.025,
                cy - (13 * math.cos(t) - 5 * math.cos(2 * t)
                      - 2 * math.cos(3 * t) - math.cos(4 * t)) * s * 0.025 + s * 0.02)
               for t in (math.pi * 2 * i / 72 for i in range(72))]
        d.polygon(pts, fill=col) if kind == "heart_fill" else d.polygon(pts, outline=col, width=w)
    elif kind == "play_circle":
        rr = s * 0.34
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=w)
        d.polygon([(cx - rr * 0.28, cy - rr * 0.42), (cx - rr * 0.28, cy + rr * 0.42),
                   (cx + rr * 0.46, cy)], outline=col, width=w)
    elif kind == "sliders":
        r = s * 0.09
        for y, xf in ((s * 0.34, 0.36), (s * 0.66, 0.64)):
            d.line([(m, y), (s * xf - r, y)], fill=col, width=w)
            d.line([(s * xf + r, y), (s - m, y)], fill=col, width=w)
            d.ellipse([s * xf - r, y - r, s * xf + r, y + r], outline=col, width=w)
    elif kind in ("refresh", "shuffle"):
        rr, ar, L = s * 0.30, math.radians(35), s * 0.12
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 35, 315, fill=col, width=w)
        ax, ay = cx + rr * math.cos(ar), cy - rr * math.sin(ar)
        d.line([(ax - L * 0.9, ay - L * 0.2), (ax, ay)], fill=col, width=w)
        d.line([(ax - L * 0.1, ay - L * 0.9), (ax, ay)], fill=col, width=w)
    elif kind == "search":
        scx, scy, rr = s * 0.43, s * 0.43, s * 0.24
        d.ellipse([scx - rr, scy - rr, scx + rr, scy + rr], outline=col, width=w)
        d.line([(scx + rr * 0.70, scy + rr * 0.70), (s - m, s - m)], fill=col, width=w)
    elif kind == "back":
        d.line([(s * 0.62, s * 0.20), (s * 0.34, cy), (s * 0.62, s * 0.80)], fill=col, width=w, joint="curve")
    elif kind == "check":
        d.line([(s * 0.20, s * 0.52), (s * 0.42, s * 0.74), (s * 0.80, s * 0.28)], fill=col, width=w, joint="curve")
    elif kind == "sun":
        rr = s * 0.17
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=w)
        for i in range(8):
            a = math.pi * 2 * i / 8
            d.line([(cx + math.cos(a) * s * 0.26, cy + math.sin(a) * s * 0.26),
                    (cx + math.cos(a) * s * 0.36, cy + math.sin(a) * s * 0.36)], fill=col, width=w)
    elif kind == "moon":
        rr = s * 0.30
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 50, 290, fill=col, width=w)
        d.arc([cx - rr * 0.55, cy - rr * 0.95, cx + rr * 1.15, cy + rr * 0.75], 105, 255, fill=col, width=w)
    elif kind == "vinyl":
        for fac in (0.35, 0.22, 0.08):
            rr = s * fac
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=w)
    elif kind == "grid":
        g, gap = s * 0.36, s * 0.08
        for r in range(2):
            for c in range(2):
                x0, y0 = m + c * (g + gap * 0.5), m + r * (g + gap * 0.5)
                d.rounded_rectangle([x0, y0, x0 + g - gap * 0.5, y0 + g - gap * 0.5],
                                    radius=s * 0.05, outline=col, width=w)
    elif kind == "min":
        d.line([(m, cy), (s - m, cy)], fill=col, width=w)
    elif kind == "max":
        d.rectangle([m, m, s - m, s - m], outline=col, width=w)
    elif kind == "restore":
        off = s * 0.13
        d.rectangle([m + off, m + off, s - m, s - m], outline=col, width=w)
        d.rectangle([m, m, s - m - off, s - m - off], outline=col, width=w)
    elif kind == "close":
        d.line([(m, m), (s - m, s - m)], fill=col, width=w)
        d.line([(s - m, m), (m, s - m)], fill=col, width=w)
    elif kind == "info":
        rr = s * 0.32
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=w)
        d.line([(cx, cy - rr * 0.15), (cx, cy + rr * 0.52)], fill=col, width=w)
        d.ellipse([cx - w * 0.7, cy - rr * 0.55, cx + w * 0.7, cy - rr * 0.38], fill=col)
    elif kind == "gear":
        ro, ri = s * 0.27, s * 0.11
        for i in range(8):
            a = math.pi * 2 * i / 8
            d.line([(cx + math.cos(a) * ro * 0.9, cy + math.sin(a) * ro * 0.9),
                    (cx + math.cos(a) * ro * 1.32, cy + math.sin(a) * ro * 1.32)], fill=col, width=w)
        d.ellipse([cx - ro, cy - ro, cx + ro, cy + ro], outline=col, width=w)
        d.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], outline=col, width=w)
    elif kind == "folder":
        x0, y0, x1, y1 = m, s * 0.34, s - m, s * 0.76
        d.rounded_rectangle([x0, y0, x1, y1], radius=s * 0.05, outline=col, width=w)
        d.line([(x0 + s * 0.05, y0), (x0 + s * 0.22, y0 - s * 0.10),
                (x0 + s * 0.48, y0 - s * 0.10), (x0 + s * 0.56, y0)], fill=col, width=w)
    return im.resize((int(px), int(px)), Image.LANCZOS)


def build_card_normal(img_rgb, size, src_tag="", res_tag="", *, palette=None):
    """生成静止态 0 角标纯净圆角卡片 RGB 图（线程安全）。"""
    pal = palette or current_palette()
    W, H = size
    radius = _CARD_RADIUS
    bg = Image.new("RGB", (W, H), pal.win_bg_rgb)
    pic = img_rgb.convert("RGB")
    scale = max(W / pic.width, H / pic.height)
    nw, nh = max(W, int(pic.width * scale)), max(H, int(pic.height * scale))
    pic = pic.resize((nw, nh), Image.LANCZOS)
    pic = pic.crop(((nw - W) // 2, (nh - H) // 2,
                    (nw - W) // 2 + W, (nh - H) // 2 + H))
    bg.paste(pic, (0, 0), _rounded_mask((W, H), radius=radius))

    edge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(edge, "RGBA").rounded_rectangle(
        [0, 0, W - 1, H - 1], radius=radius,
        outline=_hex2rgb(pal.ink) + (22,), width=1)
    return Image.alpha_composite(bg.convert("RGBA"), edge).convert("RGB")


def _card_hover_layout(W, H):
    """计算悬停层排印字号与右下角胶囊/心形图标几何坐标（绘制与点击命中单一真源）。"""
    _k = W / (250 * CS + CARD_PAD * 2)
    _s = min(1.25, max(1.0, current_win_scale() * 0.96))
    tf = _load_font(max(12, int(round(12 * FONT_SCALE * CS * _k * _s))))
    sf = _load_font(max(10, int(round(10 * FONT_SCALE * CS * _k * _s))))
    bf = _load_font(max(10, int(round(10 * FONT_SCALE * CS * _k * _s))))

    pad_x, pad_y = max(12, int(14 * CS)), max(10, int(12 * CS))
    pill_txt = _t("设为桌面", "Apply")
    try:
        tw = int(bf.getlength(pill_txt))
    except Exception:
        tw = int(ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(pill_txt, font=bf))
    pill_px, pill_h = max(8, int(10 * CS)), max(20, int(bf.size + 10 * CS))
    pill_w = tw + pill_px * 2
    px1, py1 = W - pad_x, H - pad_y
    px0, py0 = px1 - pill_w, py1 - pill_h
    heart_px = max(15, int(16 * CS))
    hx = max(pad_x, px0 - max(8, int(10 * CS)) - heart_px)
    hy = max(0, py0 + (pill_h - heart_px) // 2)
    return {
        "tf": tf, "sf": sf, "bf": bf, "pad_x": pad_x, "pad_y": pad_y,
        "pill_txt": pill_txt, "pill_px": pill_px, "pill_h": pill_h,
        "pill_box": (px0, py0, px1, py1), "heart_px": heart_px, "hx": hx, "hy": hy,
    }


def card_hover_hitboxes(cw, ch):
    """返回卡片悬停层右下角「设为桌面」胶囊与左侧「心形图标」点击热区矩形。"""
    lay = _card_hover_layout(int(cw), int(ch))
    hx, hy, hpx, tol = lay["hx"], lay["hy"], lay["heart_px"], 4
    heart_box = (max(0, hx - tol), max(0, hy - tol),
                 min(int(cw), hx + hpx + tol), min(int(ch), hy + hpx + tol))
    return (lay["pill_box"], heart_box)


def build_card_hover(normal_img, label, author, is_fav, src_tag="", res_tag="",
                     *, palette=None, epoch=None):
    """由静止态卡面派生细腻悬停层：46% 底部暗影 + 排印 + 磨砂胶囊与心形。"""
    pal = palette or current_palette()
    W, H = normal_img.size
    radius = _CARD_RADIUS
    hover = normal_img.convert("RGBA")

    grad_h = max(1, int(H * 0.46))
    alpha_col = Image.new("L", (1, grad_h))
    alpha_col.putdata([int(165 * (((i + 1) / grad_h) ** 2)) for i in range(grad_h)])
    grad = Image.new("RGB", (W, grad_h), (0, 0, 0))
    grad.putalpha(alpha_col.resize((W, grad_h), Image.NEAREST))
    hover.alpha_composite(grad, (0, H - grad_h))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov, "RGBA")

    lay = _card_hover_layout(W, H)
    tf, sf, bf = lay["tf"], lay["sf"], lay["bf"]
    pad_x = lay["pad_x"]
    pill_txt, pill_px, pill_h = lay["pill_txt"], lay["pill_px"], lay["pill_h"]
    px0, py0, px1, py1 = lay["pill_box"]
    heart_px, hx, hy = lay["heart_px"], lay["hx"], lay["hy"]

    # 右下角磨砂胶囊「设为桌面」与心形图标
    od.rounded_rectangle([px0, py0, px1, py1], radius=999,
                         fill=(255, 255, 255, 48), outline=(255, 255, 255, 72), width=1)
    od.text((px0 + pill_px, py0 + (pill_h - bf.size) // 2 - 1),
            pill_txt, font=bf, fill=(255, 255, 255, 240))

    heart_col = _hex2rgb("#E87A7A" if not pal.is_dark else pal.brass) + (245,) if is_fav else (255, 255, 255, 200)
    heart_img = draw_minimal_icon("heart_fill" if is_fav else "heart", heart_px, heart_col)
    ov.alpha_composite(heart_img, (hx, hy))

    # 左下角两行排印
    _st = _t("本地", "Local") if src_tag == "本地" else src_tag
    sub_parts = [p for p in (author, _st, res_tag) if p]
    sub_text = " · ".join(sub_parts) if sub_parts else _t("单击放大", "Click to zoom")
    title_text = label or "Wallpaper"
    max_tw = max(40, hx - pad_x - max(8, int(8 * CS)))

    def _clip(text, fnt):
        if od.textlength(text, font=fnt) <= max_tw:
            return text
        out = text
        while len(out) > 1 and od.textlength(out + "…", font=fnt) > max_tw:
            out = out[:-1]
        return out + "…"

    sub_y = py1 - sf.size - 2
    title_y = sub_y - tf.size - max(3, int(4 * CS))
    od.text((pad_x, title_y), _clip(title_text, tf), font=tf, fill=(255, 255, 255, 245))
    od.text((pad_x, sub_y), _clip(sub_text, sf), font=sf, fill=(224, 222, 218, 210))

    hover = Image.alpha_composite(hover, ov)
    out = Image.new("RGB", (W, H), pal.win_bg_rgb)
    out.paste(hover.convert("RGB"), (0, 0), _rounded_mask((W, H), radius=radius, epoch=epoch))
    return out


_CARD_HOVER_N, _CARD_ENTER_N = 7, 5
_CARD_SHADOW_CACHE, _CARD_SHADOW_CACHE_MAX = {}, 128
_HOVER_CACHE_MAX, _HOVER_CACHE_CARDS = 16, OrderedDict()
_HOVER_POOL, _HOVER_POOL_LOCK = None, threading.Lock()
PHOTO_TAG, FAIL_PLACEHOLDER_TAG = "cardphoto", "cardfail"


def _shadow_cache_put(key, mask, epoch=None):
    with _CACHE_LOCK:
        if epoch is not None and epoch != _GLOBAL_BAKE_EPOCH:
            return
        if len(_CARD_SHADOW_CACHE) >= _CARD_SHADOW_CACHE_MAX:
            try:
                _CARD_SHADOW_CACHE.pop(next(iter(_CARD_SHADOW_CACHE)))
            except (StopIteration, KeyError):
                pass
        _CARD_SHADOW_CACHE[key] = mask


class _HoverBakePool:
    """2-worker 守护后台悬停烘焙线程池（有界去重队列）。"""

    def __init__(self, workers=2, maxsize=32):
        self._maxsize = max(1, int(maxsize))
        self._q, self._pending, self._cond = deque(), set(), threading.Condition()
        for i in range(max(1, int(workers))):
            threading.Thread(target=self._loop, name=f"hover-bake-{i}", daemon=True).start()

    def _loop(self):
        while True:
            with self._cond:
                while not self._q:
                    self._cond.wait()
                fn, args, key = self._q.popleft()
            try:
                fn(*args)
            except Exception:
                pass
            finally:
                if key is not None:
                    with self._cond:
                        self._pending.discard(key)

    def is_pending(self, key):
        """检查任务键是否仍在排队或执行中。"""
        with self._cond:
            return key in self._pending

    def submit(self, fn, *args, key=None):
        """投递烘焙任务；同 key 在队列或执行中时去重，超界淘汰最旧待办。"""
        with self._cond:
            if key is not None and key in self._pending:
                return False
            if len(self._q) >= self._maxsize:
                _, _, old_key = self._q.popleft()
                if old_key is not None:
                    self._pending.discard(old_key)
            if key is not None:
                self._pending.add(key)
            self._q.append((fn, args, key))
            self._cond.notify()
        return True


def _get_hover_pool():
    """懒初始化全局 2-worker 悬停烘焙线程池。"""
    global _HOVER_POOL
    if _HOVER_POOL is None:
        with _HOVER_POOL_LOCK:
            if _HOVER_POOL is None:
                _HOVER_POOL = _HoverBakePool(workers=2, maxsize=32)
    return _HOVER_POOL


def _hover_cache_touch(card):
    """登记/刷新已烘焙卡片 LRU，超出上限时回收最旧静止卡的悬停帧内存。"""
    cid, evicted = id(card), []
    with _CACHE_LOCK:
        _HOVER_CACHE_CARDS[cid] = card
        _HOVER_CACHE_CARDS.move_to_end(cid)
        if len(_HOVER_CACHE_CARDS) > _HOVER_CACHE_MAX:
            for old_id, old_card in list(_HOVER_CACHE_CARDS.items()):
                if len(_HOVER_CACHE_CARDS) <= _HOVER_CACHE_MAX:
                    break
                if old_id == cid:
                    continue
                if getattr(old_card, "_destroyed", False):
                    _HOVER_CACHE_CARDS.pop(old_id, None)
                    continue
                if getattr(old_card, "_hovering", False) or getattr(old_card, "_p", 0.0) > 0.01:
                    continue
                _HOVER_CACHE_CARDS.pop(old_id, None)
                evicted.append(old_card)
    for old_card in evicted:
        old_card._hover_frames = old_card.hover_pil = None


def _hover_cache_drop(card):
    with _CACHE_LOCK:
        _HOVER_CACHE_CARDS.pop(id(card), None)


def clear_hover_bake_cache():
    """清空悬停帧与蒙版缓存、递增全局烘焙代际作废在途任务并复位残留高亮。"""
    global _GLOBAL_BAKE_EPOCH
    with _CACHE_LOCK:
        _GLOBAL_BAKE_EPOCH += 1
        cards = list(set(_HOVER_CACHE_CARDS.values()) | set(_ACTIVE_CARDS))
        _HOVER_CACHE_CARDS.clear()
        _CARD_SHADOW_CACHE.clear()
        _MASK_CACHE.clear()
    for card in cards:
        try:
            was_lit = (getattr(card, "_hovering", False)
                       or getattr(card, "_p", 0.0) > 0.0
                       or getattr(card, "_idx", None) not in (None, 0))
            if getattr(card, "anim", None) is not None:
                card.anim.cancel(card._key)
            card.clear_bake_cache()
            card._hovering = False
            card._p = 0.0
            if (was_lit and not getattr(card, "_destroyed", False)
                    and getattr(card, "normal_pil", None) is not None):
                card._blit(0, force=True)
        except Exception:
            pass


class CardSkin:
    """同尺寸卡片共享的阴影蒙版缓存与几何参数。"""

    __slots__ = ("cw", "ch", "pad", "lift", "radius")

    def __init__(self, cw, ch):
        self.cw, self.ch = cw, ch
        self.pad, self.lift, self.radius = CARD_PAD, CARD_LIFT, _CARD_RADIUS

    def frame_size(self):
        return (self.cw + self.pad * 2, self.ch + self.pad * 2)

    def shadow_mask(self, idx, n, epoch=None):
        key = (self.cw, self.ch, idx, n)
        with _CACHE_LOCK:
            ep = _GLOBAL_BAKE_EPOCH if epoch is None else epoch
            m = _CARD_SHADOW_CACHE.get(key)
        if m is not None:
            return m
        t = idx / max(1, n - 1)
        W, H = self.frame_size()
        spread = max(1, int(round(self.pad * (0.18 + 0.22 * t))))
        blur, alpha = max(2.0, self.pad * (0.35 + 0.35 * t)), int(round(45 + 150 * t))
        mask = Image.new("L", (W, H), 0)
        x0 = self.pad - spread
        y0 = self.pad - spread + int(round(self.lift * t)) + max(1, int(self.pad * 0.15))
        ImageDraw.Draw(mask).rounded_rectangle(
            [x0, y0, x0 + self.cw + spread * 2, y0 + self.ch + spread * 2],
            radius=self.radius + spread, fill=alpha)
        mask = mask.filter(ImageFilter.GaussianBlur(blur))
        _shadow_cache_put(key, mask, epoch=ep)
        return mask


def build_card_frame(skin, normal_pil, hover_pil, idx, n=_CARD_HOVER_N, *, palette=None, epoch=None):
    """合成悬停过渡第 idx 帧（阴影 + 交叉溶解 + 上浮位移）。"""
    pal, (W, H), t = palette or current_palette(), skin.frame_size(), idx / max(1, n - 1)
    frame = Image.new("RGB", (W, H), pal.win_bg_rgb)
    if t > 0:
        frame.paste((4, 5, 7), (0, 0), skin.shadow_mask(idx, n, epoch=epoch))
    card = normal_pil if idx <= 0 else (hover_pil if idx >= n - 1 else Image.blend(normal_pil, hover_pil, t))
    frame.paste(card, (skin.pad, skin.pad - int(round(skin.lift * t))))
    return frame


def build_card_enter_frame(skin, normal_pil, idx, n=_CARD_ENTER_N, *, palette=None):
    """合成入场过渡第 idx 帧（自下而上滑入 + 淡入）。"""
    pal = palette or current_palette()
    cw, ch = normal_pil.size
    pad, e = skin.pad, EASE["out_cubic"](idx / max(1, n - 1))
    if e <= 0:
        card = Image.new("RGB", (cw, ch), pal.win_bg_rgb)
    elif e >= 1:
        card = normal_pil
    else:
        card = Image.blend(Image.new("RGB", (cw, ch), pal.win_bg_rgb), normal_pil, e)
    f = Image.new("RGB", (cw + pad * 2, ch + pad * 2), pal.win_bg_rgb)
    f.paste(card, (pad, pad + int(round((1 - e) * CARD_SLIDE))))
    return f


class CardView(tk.Canvas):
    """壁纸卡片控件：单 PhotoImage 复用 + 后台预烘焙悬停/入场帧序列。"""

    def __init__(self, master, skin, anim=None, on_click=None, on_fav=None,
                 on_menu=None, on_hover=None):
        pal = current_palette()
        W, H = skin.frame_size()
        super().__init__(master, width=W, height=H, bg=pal.win_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.skin, self.anim, self._on_hover = skin, anim, on_hover
        self._key, self._enter_key = ("card", id(self)), ("enter", id(self))
        self._photo = ImageTk.PhotoImage(Image.new("RGB", (W, H), pal.win_bg_rgb))
        self.create_image(W // 2, H // 2, image=self._photo, anchor="center", tags=PHOTO_TAG)
        self.normal_pil = self.hover_pil = self._hover_src = None
        self._hover_frames = self._enter_frames = self._baked_ready = None
        self._bake_lock = threading.Lock()
        self._bake_gen, self._bake_epoch, self._bake_poll_id = 0, _GLOBAL_BAKE_EPOCH, None
        self._p, self._idx, self._hovering, self._destroyed = 0.0, None, False, False
        self.item = None
        self._bind_gen = 0
        self._grid_idx = None
        with _CACHE_LOCK:
            _ACTIVE_CARDS.add(self)
        if on_click:
            self.bind("<Button-1>", on_click)
        if on_menu:
            self.bind("<Button-3>", on_menu)
        elif on_fav:
            self.bind("<Button-3>", on_fav)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def rebind(self, item=_UNSET, grid_idx=_UNSET, on_hover=_UNSET):
        """重绑或回收卡片时同步更新条目、槽位与悬停回调。"""
        if item is _UNSET and grid_idx is _UNSET and on_hover is _UNSET:
            self.item = self._grid_idx = self._on_hover = None
        else:
            if item is not _UNSET:
                self.item = item
            if grid_idx is not _UNSET:
                self._grid_idx = grid_idx
            if on_hover is not _UNSET:
                self._on_hover = on_hover
        self._bind_gen += 1

    def _cancel_bake_poll(self):
        pid, self._bake_poll_id = self._bake_poll_id, None
        if pid is not None:
            try:
                self.after_cancel(pid)
            except tk.TclError:
                pass

    def clear_bake_cache(self):
        """释放已预烘焙帧缓存、作废在途烘焙并移出全局 LRU。"""
        self._cancel_bake_poll()
        with self._bake_lock:
            self._bake_gen += 1
            self._baked_ready = None
        self._hover_frames = self._enter_frames = self.hover_pil = None
        _hover_cache_drop(self)

    def set_images(self, normal_pil, label="", author="", is_fav=False,
                   src_tag="", res_tag="", prebaked_enter=None, defer_enter=False):
        """挂载静止态底图并零阻塞刷新首帧；校验预烘焙尺寸并消除入场前闪现穿帮。"""
        if self._destroyed:
            return
        self.normal_pil = normal_pil
        if normal_pil is not None and normal_pil.size != (self.skin.cw, self.skin.ch):
            self.normal_pil = normal_pil.resize((self.skin.cw, self.skin.ch), Image.BILINEAR)
        self.clear_bake_cache()
        expected_sz = self.skin.frame_size()
        frames_list = list(prebaked_enter) if prebaked_enter else []
        valid_enter = (frames_list if frames_list and all(
            getattr(f, "size", None) == expected_sz for f in frames_list) else None)
        self._enter_frames = valid_enter
        self._hover_src = (label, author, is_fav, src_tag, res_tag)
        if self.normal_pil is None:
            return
        if valid_enter is not None or defer_enter:
            # 即将播入场动画：先贴空白底帧，杜绝先现完整彩图再抹白淡入的闪烁穿帮
            self._p = 0.0
            self._idx = None
            self._ensure_photo_item()
            self.clear_fail_placeholder()
            try:
                blank = (valid_enter[0] if valid_enter is not None
                         else Image.new("RGB", expected_sz, current_palette().win_bg_rgb))
                self._photo.paste(blank)
            except tk.TclError:
                pass
            return
        self._p = 1.0 if self._hovering else 0.0
        self._blit(int(round(self._p * (_CARD_HOVER_N - 1))), force=True)

    def set_fav(self, is_fav):
        """更新收藏态：作废悬停/入场帧缓存并刷新当前帧。"""
        if self._hover_src:
            label, author, _, src_tag, res_tag = self._hover_src
            self._hover_src = (label, author, is_fav, src_tag, res_tag)
        self.clear_bake_cache()
        if self._destroyed or self.normal_pil is None:
            return
        idx = int(round(self._p * (_CARD_HOVER_N - 1)))
        if idx > 0 and self.anim is not None and self._hover_src:
            self._request_hover_bake()
            return
        self._blit(idx, force=True)

    def play_enter(self, delay=0.0):
        """逐帧播放入场过渡；有合法预烘焙帧时主线程零 PIL 合成。"""
        if self._destroyed or self.normal_pil is None:
            return
        if self.anim is None:
            self._enter_frames = None
            self._blit(0, force=True)
            return
        frames, skin = self._enter_frames, self.skin
        expected_sz = skin.frame_size()
        if frames and not all(getattr(f, "size", None) == expected_sz for f in frames):
            frames = None
            self._enter_frames = None
        n, cur = (len(frames) if frames else _CARD_ENTER_N), [-1]

        def on_frame(e):
            if self._destroyed or self._photo is None:
                return
            k = int(round(e * (n - 1)))
            if k != cur[0]:
                cur[0] = k
                try:
                    img = (frames[k] if frames is not None
                           else build_card_enter_frame(skin, self.normal_pil, k, n))
                    self._photo.paste(img)
                except (tk.TclError, AttributeError, IndexError):
                    pass

        def done():
            self._enter_frames = None
            self._p, self._idx = 0.0, None
            if self._destroyed:
                return
            if self._hovering:
                if self._hover_frames is None and self._hover_src:
                    self._request_hover_bake()
                self._animate(1.0)
            elif frames and self._photo is not None:
                try:
                    self._ensure_photo_item()
                    self.clear_fail_placeholder()
                    self._photo.paste(frames[-1])
                    self._idx = 0
                except (tk.TclError, AttributeError):
                    self._blit(0, force=True)
            else:
                self._blit(0, force=True)

        self.anim.to(self._enter_key, 0.36, on_frame, ease="out_cubic",
                     on_done=done, delay=delay)

    def _has_baked_ready(self):
        with self._bake_lock:
            return self._baked_ready is not None

    def _drain_baked(self):
        with self._bake_lock:
            ready, self._baked_ready = self._baked_ready, None
        if ready is None:
            return False
        self._cancel_bake_poll()
        if self._destroyed:
            return False
        gen, epoch, hover_pil, frames = ready
        if gen != self._bake_gen or epoch != _GLOBAL_BAKE_EPOCH:
            return False
        self.hover_pil, self._hover_frames = hover_pil, frames
        _hover_cache_touch(self)
        return True

    def _commit_hover_bake(self):
        if not self._drain_baked() or not self._hovering:
            return
        self._blit(int(round(self._p * (_CARD_HOVER_N - 1))), force=True)

    def _poll_hover_bake(self):
        self._bake_poll_id = None
        if self._destroyed or self._hover_frames is not None:
            return
        if self._bake_epoch != _GLOBAL_BAKE_EPOCH:
            return
        if self._has_baked_ready():
            self._commit_hover_bake()
            return
        if _get_hover_pool().is_pending((id(self), self._bake_gen, self._bake_epoch)):
            try:
                self._bake_poll_id = self.after(12, self._poll_hover_bake)
            except tk.TclError:
                pass
            return
        # 复查一次消除「写入 _baked_ready -> 移出 _pending」临界窗口漏检
        if self._has_baked_ready():
            self._commit_hover_bake()

    def _request_hover_bake(self):
        """向 2-worker 线程池投递悬停帧后台烘焙；子线程只写锁保护槽位，绝不调 Tk API。"""
        if (self._destroyed or self.normal_pil is None
                or not self._hover_src or self._hover_frames is not None):
            return
        gen, epoch = self._bake_gen, _GLOBAL_BAKE_EPOCH
        self._bake_epoch = epoch
        skin, normal_pil = self.skin, self.normal_pil
        label, author, is_fav, src_tag, res_tag = self._hover_src
        pal, n = current_palette(), _CARD_HOVER_N

        def _bake():
            if self._destroyed or gen != self._bake_gen or epoch != _GLOBAL_BAKE_EPOCH:
                return
            try:
                hp = build_card_hover(normal_pil, label, author, is_fav,
                                      src_tag=src_tag, res_tag=res_tag,
                                      palette=pal, epoch=epoch)
            except Exception:
                hp = normal_pil
            frames = []
            for k in range(n):
                if self._destroyed or gen != self._bake_gen or epoch != _GLOBAL_BAKE_EPOCH:
                    return
                frames.append(build_card_frame(skin, normal_pil, hp, k, n,
                                               palette=pal, epoch=epoch))
            with self._bake_lock:
                if self._destroyed or gen != self._bake_gen or epoch != _GLOBAL_BAKE_EPOCH:
                    return
                self._baked_ready = (gen, epoch, hp, frames)

        key = (id(self), gen, epoch)
        submitted = _get_hover_pool().submit(_bake, key=key)
        if self._bake_poll_id is None:
            if submitted or _get_hover_pool().is_pending(key):
                try:
                    self._bake_poll_id = self.after(12, self._poll_hover_bake)
                except tk.TclError:
                    self._bake_poll_id = None
            elif self._has_baked_ready():
                self._commit_hover_bake()

    def _on_enter(self, _e=None):
        self._hovering = True
        if not self._destroyed and self._on_hover:
            try:
                self._on_hover()
            except Exception:
                pass
        if self.normal_pil is None:
            return
        if self._hover_frames is not None:
            _hover_cache_touch(self)
        elif self._hover_src:
            self._request_hover_bake()
        if self.anim is None or not self.anim.is_animating(self._enter_key):
            self._animate(1.0)

    def _on_leave(self, _e=None):
        self._hovering = False
        if self.normal_pil is None:
            return
        if self._hover_frames is None and self._idx in (None, 0):
            if self.anim is not None:
                self.anim.cancel(self._key)
            self._p = 0.0
            return
        self._animate(0.0)

    def _animate(self, target):
        if self.anim is not None:
            self.anim.cancel(self._key)
        start = self._p
        if abs(target - start) < 0.004 or self.anim is None:
            self._p = target
            self._blit(int(round(target * (_CARD_HOVER_N - 1))), force=True)
            return
        dur = 0.22 if target > start else 0.17

        def on_frame(e):
            self._p = _lerp(start, target, e)
            self._blit(int(round(self._p * (_CARD_HOVER_N - 1))))

        self.anim.to(self._key, dur, on_frame, ease="out_cubic")

    def _ensure_hover(self):
        if self.hover_pil is None and self.normal_pil is not None and self._hover_src:
            label, author, is_fav, src_tag, res_tag = self._hover_src
            try:
                self.hover_pil = build_card_hover(
                    self.normal_pil, label, author, is_fav,
                    src_tag=src_tag, res_tag=res_tag)
            except Exception:
                self.hover_pil = self.normal_pil

    def _ensure_photo_item(self):
        try:
            if not self.find_withtag(PHOTO_TAG):
                W, H = self.skin.frame_size()
                self.create_image(W // 2, H // 2, image=self._photo,
                                  anchor="center", tags=PHOTO_TAG)
        except tk.TclError:
            pass

    def show_fail_placeholder(self, text="…"):
        """仅移除图片项并显示失败占位符，避免破坏画布状态。"""
        try:
            self.delete(PHOTO_TAG)
            self.delete(FAIL_PLACEHOLDER_TAG)
            W, H = self.skin.frame_size()
            self.create_text(W // 2, H // 2,
                             text=text, fill=current_palette().muted, font=FONT_UI,
                             tags=FAIL_PLACEHOLDER_TAG)
            self._idx = None
        except tk.TclError:
            pass

    def clear_fail_placeholder(self):
        try:
            self.delete(FAIL_PLACEHOLDER_TAG)
        except tk.TclError:
            pass

    def _paste_static_frame(self):
        self._idx = 0
        try:
            ef = self._enter_frames
            img = (ef[-1] if (ef and ef[-1].size == self.skin.frame_size())
                   else build_card_frame(self.skin, self.normal_pil, self.normal_pil, 0))
            self._photo.paste(img)
        except tk.TclError:
            pass

    def _blit(self, idx, force=False):
        if self._destroyed or self.normal_pil is None:
            return
        if self._has_baked_ready():
            self._drain_baked()
        if idx == self._idx and not force:
            return
        self._ensure_photo_item()
        self.clear_fail_placeholder()
        frames = self._hover_frames
        if frames is not None and 0 <= idx < len(frames):
            self._idx = idx
            if idx > 0:
                _hover_cache_touch(self)
            try:
                self._photo.paste(frames[idx])
            except tk.TclError:
                pass
            return
        if idx <= 0:
            self._paste_static_frame()
            return
        if self.anim is not None and self._hover_src:
            if self._hovering:
                self._request_hover_bake()
            if self._idx is None:
                self._paste_static_frame()
            return
        # 无 mainloop 同步调用时保留按需 _ensure_hover 回退
        self._ensure_hover()
        self._idx = idx
        try:
            self._photo.paste(build_card_frame(
                self.skin, self.normal_pil, self.hover_pil or self.normal_pil, idx))
        except tk.TclError:
            pass

    def destroy(self):
        with _CACHE_LOCK:
            _ACTIVE_CARDS.discard(self)
        with self._bake_lock:
            self._destroyed = True
            self._bake_gen += 1
            self._baked_ready = None
        if self.anim is not None:
            self.anim.cancel(self._key)
            self.anim.cancel(self._enter_key)
        self.clear_bake_cache()
        self.normal_pil = self._on_hover = None
        self._photo = None
        super().destroy()
