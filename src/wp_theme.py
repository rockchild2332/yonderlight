# -*- coding: utf-8 -*-
"""主题色板权威源：不可变 Palette 对象、高定双生色板与对比度门禁。"""
from dataclasses import dataclass
import sys


def _lerp(a, b, t):
    return a + (b - a) * t


def _hex2rgb(c):
    c = c.lstrip("#")
    if len(c) != 6:
        raise ValueError(f"非法颜色值（需 6 位十六进制）：#{c}")
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except ValueError as e:
        raise ValueError(f"非法颜色值：#{c}") from e


def lerp_color(c1, c2, t):
    """线性插值两个 #RRGGBB 颜色。"""
    if t <= 0:
        return c1
    if t >= 1:
        return c2
    a, b = _hex2rgb(c1), _hex2rgb(c2)
    return "#%02x%02x%02x" % tuple(int(round(_lerp(a[i], b[i], t))) for i in range(3))


def color_ramp(c1, c2, n):
    """生成 n 档线性颜色梯度。"""
    if n <= 1:
        return [c2]
    return [lerp_color(c1, c2, i / (n - 1)) for i in range(n)]


def _valid_hex(v):
    if not (isinstance(v, str) and v.startswith("#") and len(v) == 7):
        return False
    try:
        int(v[1:], 16)
        return True
    except ValueError:
        return False


def _rel_luminance(c):
    r, g, b = (v / 255.0 for v in _hex2rgb(c))

    def _f(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = _f(r), _f(g), _f(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(c1, c2):
    """计算两色的 WCAG 对比度（1.0–21.0）。"""
    l1, l2 = _rel_luminance(c1), _rel_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


@dataclass(frozen=True)
class Palette:
    """不可变主题色板对象，支持语义属性访问与旧 C_* 键查询。"""

    name: str
    scheme: str
    tone: str
    is_dark: bool
    win_bg: str
    side_bg: str
    card_bg: str
    elevated: str
    ink: str
    muted: str
    faint: str
    hairline: str
    border_hl: str
    brass: str
    accent: str
    accent_hl: str
    accent_text: str
    switch_on: str
    switch_off: str
    knob: str
    knob_off: str
    ok: str
    warn: str
    err: str
    close_hover: str
    win_bg_rgb: tuple
    _legacy: tuple

    def _legacy_dict(self):
        return dict(self._legacy)

    def get(self, key, default=None):
        if hasattr(self, key) and not key.startswith("_"):
            return getattr(self, key)
        return self._legacy_dict().get(key, default)

    def __getattr__(self, key):
        if key.startswith("C_"):
            d = self._legacy_dict()
            if key in d:
                return d[key]
        raise AttributeError(f"Palette 无此属性：{key!r}")

    def __getitem__(self, key):
        val = self.get(key, None)
        if val is None:
            raise KeyError(key)
        return val


def _build_legacy(spec):
    """由高定语义色派生兼容旧模块的 C_* 色表。"""
    is_dark = spec["is_dark"]
    win_bg = spec["win_bg"]
    side_bg = spec["side_bg"]
    card_bg = spec["card_bg"]
    elevated = spec["elevated"]
    ink = spec["ink"]
    muted = spec["muted"]
    hairline = spec["hairline"]
    border_hl = spec["border_hl"]
    brass = spec["brass"]
    accent = spec["accent"]
    accent_hl = spec["accent_hl"]
    accent_text = spec["accent_text"]
    switch_on = spec["switch_on"]
    switch_off = spec["switch_off"]
    knob = spec["knob"]
    knob_off = spec["knob_off"]
    ok = spec["ok"]
    warn = spec["warn"]
    err = spec["err"]
    close_hover = spec["close_hover"]

    nav_a = lerp_color(side_bg, brass, 0.28 if is_dark else 0.22)
    nav_b = lerp_color(side_bg, brass, 0.14 if is_dark else 0.10)
    chip_onbg = lerp_color(win_bg, brass, 0.24 if is_dark else 0.18)
    scroll = muted
    scroll_hl = ink

    return {
        "C_BG": win_bg,
        "C_PANEL": card_bg,
        "C_CARD": card_bg,
        "C_CARD_HL": elevated,
        "C_BORDER": hairline,
        "C_BORDER_HL": border_hl,
        "C_TEXT": ink,
        "C_MUTED": muted,
        "C_DIM": muted,
        "C_ACCENT": accent,
        "C_ACCENT_HL": accent_hl,
        "C_ON_ACCENT": accent_text,
        "C_SIDEBAR": side_bg,
        "C_MAIN_A": win_bg,
        "C_BLUE": brass,
        "C_BLUE_DK": switch_on,
        "C_TITLEBAR": side_bg,
        "C_TB_TEXT": muted,
        "C_TB_HOVER": elevated,
        "C_TB_CLOSE": close_hover,
        "C_TRACK_OFF": switch_off,
        "C_KNOB": knob,
        "C_KNOB_OFF": knob_off,
        "C_SCROLL": scroll,
        "C_SCROLL_HL": scroll_hl,
        "C_OK": ok,
        "C_WARN": warn,
        "C_ERR": err,
        "C_NAV_A": nav_a,
        "C_NAV_B": nav_b,
        "C_NAV_HOVER": elevated,
        "C_NAV_TX": muted,
        "C_NAV_TX_H": ink,
        "C_NAV_TX_ON": ink,
        "C_LOGO_TX": ink,
        "C_SEP": hairline,
        "C_CHIP_BD": hairline,
        "C_CHIP_TX": muted,
        "C_CHIP_HBD": brass,
        "C_CHIP_HTX": ink,
        "C_CHIP_ONBG": chip_onbg,
        "C_CHIP_ONBD": brass,
        "C_CHIP_ONTX": ink,
        "C_PAGER_OFF": border_hl,
        "C_PAGER_ON": brass,
        "C_HERO_APPLY": "#4b7bb5",
        "C_HERO_TAGBG": "#5a8cc8",
        "C_HERO_ST": "#aab2c0",
        "C_HERO_RIDGE": "#05070c",
        "C_FOOT_TX": muted,
        "C_SRCH_BG": card_bg,
        "C_SRCH_BD": hairline,
        "C_TITLE_A": ink,
        "C_CARD_RING": hairline,
        "C_HOVER_RING": brass,
        "C_BADGE_TX": "#ffd479",
        "C_SKEL_A": card_bg,
        "C_SKEL_B": elevated,
    }


def _make_palette(name, **spec):
    legacy = _build_legacy(spec)
    return Palette(
        name=name,
        win_bg_rgb=_hex2rgb(spec["win_bg"]),
        _legacy=tuple(sorted(legacy.items())),
        **spec,
    )


THEME_MODES = ("light", "dark")

THEME_MODE_LABELS = {
    "light": "白色 · 羊皮纸",
    "dark": "暗黑 · 黑胶",
}

_PALETTE_SPECS = {
    "light": dict(
        scheme="parchment", tone="light", is_dark=False,
        win_bg="#F7F4ED", side_bg="#EFECE4", card_bg="#EFECE4", elevated="#EAE6DC",
        ink="#191817", muted="#524E48", faint="#857F74",
        hairline="#E2DDD3", border_hl="#CFC8BA",
        brass="#9E7B38", accent="#191817", accent_hl="#2E2C2A", accent_text="#F7F4ED",
        switch_on="#191817", switch_off="#D8D3C8", knob="#FFFFFF", knob_off="#5C5852",
        ok="#3F7D5B", warn="#A96024", err="#B54141", close_hover="#C0392B",
    ),
    "dark": dict(
        scheme="vinyl", tone="dark", is_dark=True,
        win_bg="#141414", side_bg="#111111", card_bg="#1C1C1E", elevated="#242426",
        ink="#F2F0EB", muted="#A8A59E", faint="#66645F",
        hairline="#262523", border_hl="#3A3835",
        brass="#C5A059", accent="#C5A059", accent_hl="#D4B26E", accent_text="#141414",
        switch_on="#C5A059", switch_off="#2C2B29", knob="#141414", knob_off="#9E9C98",
        ok="#6FAF8A", warn="#D48A4B", err="#D96B6B", close_hover="#C0392B",
    ),
}

PALETTES = {k: _make_palette(k, **v) for k, v in _PALETTE_SPECS.items()}

# 兼容旧模块直接读取 _THEME_DARK / _THEME_LIGHT / _PALETTES / _LIGHT_FAMILY
_THEME_LIGHT = PALETTES["light"]._legacy_dict()
_THEME_DARK = PALETTES["dark"]._legacy_dict()
_PALETTES = {
    "light": _THEME_LIGHT,
    "dark": _THEME_DARK,
}
_LIGHT_FAMILY = ("light",)

_DARK_TOKENS = frozenset(("dark", "vinyl", "vinyl_dark", "graphite"))
_LIGHT_TOKENS = frozenset(("light", "parchment", "parchment_light"))


def resolve_palette(theme_mode="light", ui_scheme=None):
    """按黑白双模式解析对应的不可变 Palette 对象（仅 light / dark 两档）。"""
    if isinstance(theme_mode, Palette):
        return PALETTES["dark"] if theme_mode.is_dark else PALETTES["light"]
    mode = (theme_mode or "").strip().lower() if isinstance(theme_mode, str) else ""
    scheme = (ui_scheme or "").strip().lower() if isinstance(ui_scheme, str) else ""
    if mode in _DARK_TOKENS:
        return PALETTES["dark"]
    if mode not in _LIGHT_TOKENS and scheme == "vinyl":
        return PALETTES["dark"]
    return PALETTES["light"]


def _resolve_theme(setting):
    """将主题设置解析为具体色板名（'light' 或 'dark'）。"""
    return resolve_palette(setting).name


_CURRENT_PALETTE = PALETTES["light"]
_CONSUMERS = []


def current_palette():
    """返回当前生效的不可变 Palette 对象。"""
    return _CURRENT_PALETTE


def add_consumer(mod):
    if mod not in _CONSUMERS:
        _CONSUMERS.append(mod)


def apply_palette(pal_or_name):
    """原子切换当前色板、同步兼容全局变量与遗留消费者。"""
    global _CURRENT_PALETTE
    pal = pal_or_name if isinstance(pal_or_name, Palette) else resolve_palette(pal_or_name)
    full = pal._legacy_dict()
    bad = sorted((k, v) for k, v in full.items() if not _valid_hex(v))
    if bad:
        raise ValueError(f"色板 {pal.name} 色值非法（需 #RRGGBB）：{bad}")
    _CURRENT_PALETTE = pal
    globals().update(full)
    globals()["C_MAIN_RGB"] = pal.win_bg_rgb
    for mod in _CONSUMERS:
        d = getattr(mod, "__dict__", {})
        for k, v in full.items():
            if k in d:
                d[k] = v
        if "C_MAIN_A" in d:
            d["C_MAIN_RGB"] = pal.win_bg_rgb
    return pal


def apply_theme(name):
    """兼容旧接口：应用主题名并返回对应 Palette。"""
    return apply_palette(name)


_PALETTE_COLOR_FIELDS = (
    "win_bg", "side_bg", "card_bg", "elevated",
    "ink", "muted", "faint", "hairline", "border_hl",
    "brass", "accent", "accent_hl", "accent_text",
    "switch_on", "switch_off", "knob", "knob_off",
    "ok", "warn", "err", "close_hover",
)


def check_theme_parity(verbose=False):
    """校验所有注册色板的色值格式与兼容键完整性。"""
    ref_keys = None
    for name, pal in PALETTES.items():
        for field in _PALETTE_COLOR_FIELDS:
            v = getattr(pal, field)
            if not _valid_hex(v):
                raise AssertionError(f"主题漂移：{name}.{field} 色值非法 {v!r}")
        leg = pal._legacy_dict()
        for k, v in leg.items():
            if not _valid_hex(v):
                raise AssertionError(f"主题漂移：{name}.{k} 色值非法 {v!r}")
        if ref_keys is None:
            ref_keys = set(leg)
        elif set(leg) != ref_keys:
            raise AssertionError(f"主题漂移：{name} 兼容键集合不一致")
    if verbose:
        print(f"[theme] parity OK：{len(PALETTES)} 套色板 / {len(_PALETTE_COLOR_FIELDS)} 语义色")


_SEMANTIC_CONTRAST_CHECKS = [
    ("ink",         "win_bg",     7.0, "主文字 / 窗口底"),
    ("muted",       "win_bg",     4.5, "次级文字 / 窗口底"),
    ("muted",       "card_bg",    4.2, "次级文字 / 卡片底"),
    ("accent_text", "accent",     3.5, "主按钮字 / 主按钮底"),
    ("knob",        "switch_on",  3.0, "开关 ON 滑块"),
    ("knob_off",    "switch_off", 3.0, "开关 OFF 滑块"),
    ("ok",          "card_bg",    3.0, "状态点·在线"),
    ("warn",        "card_bg",    3.0, "状态点·待配置"),
    ("err",         "card_bg",    3.0, "状态点·错误"),
]


def check_theme_contrast(verbose=False):
    """校验所有注册色板的 WCAG 对比度门槛。"""
    bad = []
    for name, pal in PALETTES.items():
        for fg, bg, minimum, desc in _SEMANTIC_CONTRAST_CHECKS:
            r = contrast_ratio(getattr(pal, fg), getattr(pal, bg))
            if r < minimum:
                bad.append(f"  {name}: {fg} on {bg} = {r:.2f} < {minimum} ({desc})")
    if bad:
        msg = "主题对比度不达标：\n" + "\n".join(bad)
        print(f"[theme] {msg}", file=sys.stderr)
        raise AssertionError(msg)
    if verbose:
        print(f"[theme] contrast OK：{len(PALETTES)} 色板 × {len(_SEMANTIC_CONTRAST_CHECKS)} 项")


# 初始化默认全局兼容色值并执行门禁校验
apply_palette("light")
check_theme_parity()
check_theme_contrast()
