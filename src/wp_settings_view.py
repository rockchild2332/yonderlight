# -*- coding: utf-8 -*-
"""设置页去框化高定视图与设置页交互控制器（弹窗已统一迁入 wp_dialogs）。"""
from wp_i18n import t as _trui
import copy
import json
import os
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from wp_const import APP_DISPLAY, APP_CREDIT, APP_VERSION, CS, check_wall_dir
import wp_desktop as _wp_desktop
from wp_dialogs import _df, _pal, _wscale, open_key_dialog, show_diag_dialog
import wp_gallery as _wp_gallery
import wp_library as _wp_library
import wp_net as _wp_net
from wp_net import log
import wp_settings
import wp_sources as _wp_sources
import wp_theme as _wp_theme
from wp_widgets import FlatButton, StatusDot
from wp_controls import RoundedButton, SegmentedControl, MiniStepper, CompactSwitch
from wp_i18n import t, normalize_lang_mode, display_source_name, display_source_status

_KEY_HINT_FALLBACK = "在 {} 官网申请 API KEY 后粘贴到下方"
_APPEARANCE_CHOICES = (
    ("light", "白色 · 羊皮纸", "#F7F4ED", "#191817"),
    ("dark", "暗黑 · 黑胶", "#141414", "#C5A059"),
)


def _quiet(fn, *args, **kwargs):
    """安全调用 UI/属性更新函数，忽略已销毁或桩对象异常。"""
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None


def _dialog_parent(app):
    root = getattr(app, "root", None)
    return root if (root is not None and isinstance(root, tk.Misc) and _quiet(root.winfo_exists)) else None
def _dlg_kw(app):
    parent = _dialog_parent(app)
    return {"parent": parent} if parent is not None else {}


def _hairline(parent, pady=14):
    line = tk.Frame(parent, bg=_pal().hairline, height=1)
    line.pack(fill="x", pady=int(pady * CS))
    return line


def _thin_btn(parent, text, command, font=None, padx=10, pady=4):
    pal = _pal()
    return RoundedButton(parent, text=text, command=command, variant="secondary",
                         host_bg=pal.win_bg, font=font or _df(13), padx=padx, pady=pady)


def _section_row(box, title, desc="", *, hairline=True, pady=0):
    """构建带可选发丝分隔线的左右分栏设置行，返回 (row, left, right)。"""
    pal = _pal()
    if hairline:
        _hairline(box)
    row = tk.Frame(box, bg=pal.win_bg)
    row.pack(fill="x", pady=pady)
    left = tk.Frame(row, bg=pal.win_bg)
    left.pack(side="left", fill="x", expand=True)
    tk.Label(left, text=title, bg=pal.win_bg, fg=pal.ink, font=_df(15), anchor="w").pack(anchor="w")
    if desc:
        tk.Label(left, text=desc, bg=pal.win_bg, fg=pal.muted, font=_df(13), anchor="w").pack(
            anchor="w", pady=(int(2 * CS), 0))
    right = tk.Frame(row, bg=pal.win_bg)
    right.pack(side="right")
    return row, left, right


class SettingsController:
    """设置页交互控制器：双生主题、图源开关权重、KEY、自启、目录、备份、体检与坏档恢复。"""

    _UI_REF_KEYS = (
        ("_src_switches", dict), ("_src_switch_status", dict), ("_src_weight_vars", dict),
        ("_src_dots", dict), ("_src_rows", list), ("_theme_cards", dict),
        ("_net_segment", None), ("_bak_warning_display", None),
        ("_diag_btn", None), ("_favio_status", None), ("_settings_recover_row", None),
        ("_recover_anchor", None),
        ("autostart_sw", None), ("autostart_status", None), ("startup_show_sw", None),
        ("_startup_show_row", None), ("_save_dir_title", None), ("_local_dir_title", None),
        ("_local_clear_btn", None), ("_key_summary", None),
    )

    def __init__(self, app):
        self.app = app
        self._key_verified, self._diag_running, self._weight_timers = {}, False, {}
        self.reset_ui_refs(clear_app=False)

    def _cancel_weight_timers(self):
        root = getattr(self.app, "root", None)
        for job in list((getattr(self, "_weight_timers", None) or {}).values()):
            if job is not None and root is not None:
                _quiet(root.after_cancel, job)
        self._weight_timers = {}

    def reset_ui_refs(self, clear_app=True):
        """换肤或重建页面前清空已销毁的 Tk 控件引用、宿主双写引用与悬挂定时器。"""
        self._cancel_weight_timers()
        app = self.app
        app_dict = getattr(app, "__dict__", ()) if clear_app and app is not None else ()
        for k, factory in self._UI_REF_KEYS:
            setattr(self, k, factory() if callable(factory) else None)
            if k in app_dict:
                _quiet(setattr, app, k, factory() if callable(factory) else None)

    @staticmethod
    def _is_live_ref(val):
        if val is None or val == {}:
            return False
        if isinstance(val, tk.Misc):
            return bool(_quiet(val.winfo_exists))
        if isinstance(val, dict):
            return any(not isinstance(v, tk.Misc) or bool(_quiet(v.winfo_exists)) for v in val.values())
        return True

    def _get(self, attr, default=None):
        val = getattr(self, attr, None)
        if self._is_live_ref(val):
            return val
        app_val = getattr(self.app, attr, default)
        if self._is_live_ref(app_val):
            return app_val
        return default

    def _sync_net_opts(self):
        cur = str((self.app.st or {}).get("net_mode") or "auto")
        seg = self._get("_net_segment")
        if seg is not None:
            _quiet(seg.set_value, cur)

    def _set_net_mode(self, mode):
        _quiet(self.app.net_mode.set, mode)
        return self._on_net_mode()

    def build_page(self, parent):
        """构建响应式流体留白的高定「偏好设定」页面。"""
        self._cancel_weight_timers()
        app, pal = self.app, _pal()
        page = tk.Frame(parent, bg=pal.win_bg)
        page.pack(fill="both", expand=True)
        box = tk.Frame(page, bg=pal.win_bg)
        box.pack(fill="x", padx=int(72 * CS), pady=int(28 * CS))

        # 坏档保护与备份告警区
        self._favio_status = app._favio_status = tk.Label(
            box, text="", bg=pal.win_bg, fg=pal.warn, font=_df(13), anchor="w", justify="left")
        self._favio_status.pack(fill="x")
        rec_row = tk.Frame(box, bg=pal.win_bg)
        tk.Label(rec_row, text=_trui("当前配置文件损坏，原文件受保护。", 'Settings are damaged. The original file is protected.'), bg=pal.win_bg, fg=pal.warn,
                 font=_df(13)).pack(side="left")
        _thin_btn(rec_row, _trui("重建配置…", 'Rebuild…'), self._recover_corrupt_settings).pack(side="right")
        self._settings_recover_row = app._settings_recover_row = rec_row
        self._sync_settings_recovery_ui()
        self._apply_bak_warning()

        # 顶部标题区（同时作为坏档恢复行重挂载时的置顶锚点）
        self._recover_anchor = tk.Label(box, text=_trui("偏好设定", 'Preferences'), bg=pal.win_bg, fg=pal.ink, font=_df(24), anchor="w")
        self._recover_anchor.pack(fill="x")
        tk.Label(box, text=_trui("克制留白，只保留真正影响日常体验的开关", 'Make the daily experience your own.'), bg=pal.win_bg, fg=pal.muted,
                 font=_df(13), anchor="w").pack(fill="x", pady=(int(4 * CS), int(6 * CS)))

        # 发丝线行 1 — 黑白双生外观模式
        _, _, r1_r = _section_row(box, _trui("外观模式", 'Appearance'), _trui("白色羊皮纸无框照片墙，或暗黑黑胶黄铜展厅", 'Parchment photo wall or dark vinyl gallery'))
        cur_mode = _wp_theme._resolve_theme(
            getattr(app, "theme_mode", None) or (app.st or {}).get("theme_mode") or "light")
        self._theme_cards = {}
        for mkey, mname, c_bg, c_acc in _APPEARANCE_CHOICES:
            active = (mkey == cur_mode)
            card = tk.Frame(r1_r, bg=pal.win_bg, cursor="hand2", highlightthickness=1,
                            highlightbackground=(pal.brass if active else pal.hairline),
                            padx=int(12 * CS), pady=int(7 * CS))
            card.pack(side="left", padx=(int(10 * CS), 0))
            sw_row = tk.Frame(card, bg=pal.win_bg, cursor="hand2")
            sw_row.pack(anchor="w")
            swatch = tk.Canvas(sw_row, width=int(24 * CS), height=int(14 * CS), bg=c_bg,
                               highlightthickness=1, highlightbackground=pal.hairline, cursor="hand2")
            swatch.create_rectangle(int(15 * CS), 0, int(24 * CS), int(14 * CS), fill=c_acc, outline="")
            swatch.pack(side="left", padx=(0, int(6 * CS)))
            lbl = tk.Label(sw_row, text=t(mname, {"light": "Parchment", "dark": "Vinyl"}.get(mkey, mname)), bg=pal.win_bg, fg=(pal.ink if active else pal.muted),
                           font=_df(13), cursor="hand2")
            lbl.pack(side="left")
            for w in (card, sw_row, swatch, lbl):
                w.bind("<Button-1>", lambda _e, k=mkey: app.set_theme_mode(k))
            self._theme_cards[mkey] = (card, card, lbl)
        app._theme_cards = self._theme_cards
        _, _, lang_right = _section_row(box, t("界面语言", "Language"), t("跟随系统或手动切换", "Follow the system or select a language"))
        current = normalize_lang_mode((app.st or {}).get("ui_lang", "auto"))
        def change_lang(mode):
            old = normalize_lang_mode((app.st or {}).get("ui_lang", "auto"))
            if app.set_ui_lang(mode) is False and _quiet(lang_seg.winfo_exists):
                lang_seg.set_value(old)
        lang_seg = SegmentedControl(lang_right, [("auto", t("自动", "Auto")), ("zh", "简体中文"), ("en", "English")],
                                    value=current, on_change=change_lang, bg=pal.win_bg)
        lang_seg.pack(side="right")
        app._language_segment = lang_seg

        # 发丝线行 2 — 开机静默运行
        _hairline(box)
        r3_wrap = tk.Frame(box, bg=pal.win_bg)
        r3_wrap.pack(fill="x")
        _, _, r3_r = _section_row(r3_wrap, _trui("开机静默运行", 'Start at login'), _trui("登录系统后隐入托盘，不打扰桌面视线", 'Run quietly in the system tray'), hairline=False)
        self.autostart_status = app.autostart_status = tk.Label(
            r3_r, text="", bg=pal.win_bg, fg=pal.muted, font=_df(13))
        self.autostart_status.pack(side="left", padx=(0, int(10 * CS)))
        self.autostart_sw = app.autostart_sw = CompactSwitch(
            r3_r, value=False, command=self._toggle_autostart_main, bg=pal.win_bg)
        self.autostart_sw.pack(side="left")

        sub_row = tk.Frame(r3_wrap, bg=pal.win_bg)
        tk.Label(sub_row, text=_trui("登录时直接显示主窗口", 'Show window at login'), bg=pal.win_bg, fg=pal.muted,
                 font=_df(13), anchor="w").pack(side="left")
        self.startup_show_sw = app.startup_show_sw = CompactSwitch(
            sub_row, value=bool((app.st or {}).get("startup_show")),
            command=self._toggle_startup_show, bg=pal.win_bg)
        self.startup_show_sw.pack(side="right")
        self._startup_show_row = app._startup_show_row = sub_row
        self._update_autostart_ui()

        # 发丝线行 3 — 壁纸与本地目录
        def _dir_row(title, text, act1, fn1, act2, fn2, hairline=True, pady=0, show2=True):
            _, dl, dr = _section_row(box, title, hairline=hairline, pady=pady)
            lbl = tk.Label(dl, text=text, bg=pal.win_bg, fg=pal.muted, font=_df(13), anchor="w")
            lbl.pack(anchor="w", pady=(int(2 * CS), 0))
            _thin_btn(dr, act1, fn1).pack(side="left")
            b2 = _thin_btn(dr, act2, fn2)
            if show2:
                b2.pack(side="left", padx=(int(6 * CS), 0))
            return lbl, b2

        self._save_dir_title, _ = _dir_row(
            _trui("壁纸保存目录", 'Wallpaper folder'), str(getattr(app, "wall_dir", "") or ""),
            _trui("更改…", 'Change…'), self.pick_wall_dir, _trui("打开", 'Open'), self.open_wall_dir)
        app._save_dir_title = self._save_dir_title
        ld = str((app.st or {}).get("local_dir") or "")
        self._local_dir_title, self._local_clear_btn = _dir_row(
            _trui("本地图库目录", 'Local archive folder'), (ld or _trui("（未设置）", '(Not set)')),
            _trui("选择…", 'Choose…'), self.pick_local_dir, _trui("清除", 'Clear'), self._clear_local_dir,
            hairline=False, pady=(int(12 * CS), 0), show2=bool(ld))
        app._local_dir_title = self._local_dir_title

        # 发丝线行 4 — 网络通路与图源策展
        _, _, n1_r = _section_row(box, _trui("网络通路", 'Connection'), _trui("自动跟随系统代理，或强制直连", 'Follow system proxy or connect directly'))
        cur_net = str((app.st or {}).get("net_mode") or "auto")
        net_options = [("auto", _trui("自动代理", 'Automatic')), ("直连", _trui("始终直连", 'Always direct'))]
        self._net_segment = SegmentedControl(n1_r, net_options, value=cur_net,
                                             on_change=self._set_net_mode, bg=pal.win_bg)
        self._net_segment.pack(side="left", padx=(0, int(10 * CS)))
        running = bool(self._diag_running or getattr(app, "_diag_running", False))
        self._diag_btn = app._diag_btn = _thin_btn(n1_r, (_trui("体检中…", 'Checking…') if running else _trui("全源体检", 'Check sources')), self.run_diag)
        if running:
            self._diag_btn.configure(state="disabled")
        self._diag_btn.pack(side="left")

        _, k1_l, k1_r = _section_row(
            box, _trui("图源开关与 API 密钥", 'Sources & API keys'), _trui("配置 Pexels / Unsplash 密钥，验证通过后自动保存", 'Configure and verify Pexels / Unsplash keys'),
            hairline=False, pady=(int(14 * CS), int(6 * CS)))
        self._key_summary = app._key_summary = tk.Label(
            k1_l, text="", bg=pal.win_bg, fg=pal.muted, font=_df(13), anchor="w", justify="left")
        self._key_summary.pack(anchor="w", pady=(int(2 * CS), 0))
        _thin_btn(k1_r, _trui("打开配置…", 'Configure…'), self._open_key_dialog).pack(anchor="n")
        self._refresh_key_summary()

        src_box = tk.Frame(box, bg=pal.win_bg)
        src_box.pack(fill="x", pady=(int(4 * CS), 0))
        self._src_rows, self._src_grid_cols = [], 2
        self._build_src_switches(src_box, bg=pal.win_bg)

        # 底部数据备份与版本栏
        _hairline(box)
        foot = tk.Frame(box, bg=pal.win_bg)
        foot.pack(fill="x", pady=(int(2 * CS), int(12 * CS)))
        tk.Label(foot, text=_trui("私藏数据：", 'Archive data: '), bg=pal.win_bg, fg=pal.muted, font=_df(13)).pack(side="left")
        _thin_btn(foot, _trui("导出收藏", 'Export archive'), self.export_favs, padx=8, pady=3).pack(side="left")
        _thin_btn(foot, _trui("导入合并", 'Import & merge'), self.import_favs, padx=8, pady=3).pack(side="left", padx=(int(6 * CS), 0))
        about_fn = (lambda: app.switch_tab("about")) if hasattr(app, "switch_tab") else (lambda: None)
        FlatButton(foot, text=_trui("关于与快捷键", 'About & shortcuts'), command=about_fn, bg=pal.win_bg, fg=pal.brass,
                   hover_bg=pal.elevated, hover_fg=pal.ink, font=_df(13), padx=6, pady=3).pack(side="right")
        tk.Label(foot, text=f"{APP_DISPLAY} v{APP_VERSION}", bg=pal.win_bg, fg=pal.muted,
                 font=_df(13)).pack(side="right", padx=(0, int(10 * CS)))
        tk.Label(box, text=APP_CREDIT, bg=pal.win_bg, fg=pal.muted, font=_df(11)).pack(anchor="e")

        _last_w = [0]

        def _on_resize(e=None):
            avail_w = int(getattr(e, "width", 0) or page.winfo_width() or 0)
            if avail_w < 100 or abs(avail_w - _last_w[0]) < 24:
                return
            _last_w[0] = avail_w
            sc = CS * _wscale()
            target_w = min(int(1420 * sc), max(int(580 * sc), int(avail_w * 0.76)))
            _quiet(box.pack_configure, padx=max(int(36 * sc), (avail_w - target_w) // 2))
            want_cols = 3 if target_w >= int(960 * sc) else 2
            if want_cols != self._src_grid_cols:
                self._relayout_src_grid(src_box, want_cols)

        page.bind("<Configure>", _on_resize)
        return page

    def _refresh_theme_cards(self):
        pal = _pal()
        for key, item in (self._get("_theme_cards", {}) or {}).items():
            on = (key == getattr(self.app, "theme_mode", "auto"))
            if hasattr(item, "set_active"):
                _quiet(item.set_active, on)
            else:
                _card, box, lbl = item
                _quiet(box.configure, highlightbackground=(pal.brass if on else pal.hairline))
                _quiet(lbl.configure, fg=(pal.ink if on else pal.muted))

    def _write_reason(self):
        res = _quiet(wp_settings.settings_write_status)
        return res[1] if isinstance(res, tuple) and len(res) >= 2 else ""
    def _settings_block_text(self, fallback):
        return {"occupied": _trui("配置被占用，解除后请重启", 'Settings are busy. Restart after the file is released.'),
                "corrupt": _trui("配置损坏，原文件受保护", 'Settings are damaged; original protected')}.get(self._write_reason(), fallback)
    def _settings_ui(self, fn):
        fn() if threading.current_thread() is threading.main_thread() else _quiet(self.app._ui, fn)
    def _announce_settings_load(self):
        src = getattr(self.app, "_settings_load_source", None) or wp_settings.settings_load_status()
        msg = {"backup": _trui("已从备份恢复配置", 'Settings restored from backup'), "corrupt": _trui("配置损坏，当前为临时默认设置，原文件已保护", 'Temporary defaults in use; damaged settings protected'),
               "occupied": _trui("配置被占用，解除后请重启", 'Settings are busy. Restart after the file is released.')}.get(src)
        if msg:
            self.app._set_status(msg)
        self._sync_settings_recovery_ui()
        self._apply_bak_warning()

    def _apply_bak_warning(self):
        app = self.app

        def _apply():
            pal, warn = _pal(), _quiet(wp_settings.settings_backup_warning) or ""
            lab = self._get("_favio_status")
            if warn:
                message = t(warn, "Settings saved, but the backup could not be updated")
                app._set_status(message)
                if lab is not None:
                    _quiet(lab.configure, text=message, fg=pal.warn)
                    self._bak_warning_display = (lab, message)
            else:
                previous = self._bak_warning_display
                self._bak_warning_display = None
                if previous is not None and lab is previous[0] and _quiet(lab.cget, "text") == previous[1]:
                    _quiet(lab.configure, text="", fg=pal.muted)

        self._settings_ui(_apply)

    def _sync_settings_recovery_ui(self):
        def _sync():
            row = self._get("_settings_recover_row")
            if row is None:
                return
            want = (self._write_reason() == "corrupt")
            shown = bool(_quiet(row.winfo_manager) or getattr(row, "packed", False))
            if shown is not want:
                if want:
                    kw = {"fill": "x", "pady": (0, int(8 * CS))}
                    anchor = self._get("_recover_anchor")
                    if (isinstance(row, tk.Misc) and isinstance(anchor, tk.Misc)
                            and _quiet(anchor.winfo_manager) == "pack"
                            and getattr(anchor, "master", None) is getattr(row, "master", None)):
                        kw["before"] = anchor
                    _quiet(row.pack, **kw)
                else:
                    _quiet(row.pack_forget)

        self._settings_ui(_sync)

    def _recover_corrupt_settings(self):
        app = self.app
        if getattr(app, "_smoke_test", False) or self._write_reason() != "corrupt":
            return
        if not messagebox.askyesno(_trui("重建配置", 'Rebuild settings'),
                                   _trui("将保留原始坏档副本，并用当前可用配置重新建立。\n这不会从损坏文件里找回内容。取消则不做任何改动。", 'Keep a copy of the damaged file and rebuild from the current settings.\nThis cannot recover lost contents. Cancel makes no changes.'),
                                   **_dlg_kw(app)):
            return
        try:
            ok = wp_settings.rebuild_settings_after_backup(app.st)
        except Exception as e:
            log(f"rebuild settings fail {e}")
            ok = False
        app._report_save_fail(_trui("⚠ 重建失败，原文件仍受保护，可重试", '⚠ Rebuild failed; original protected. Try again.')) if not ok else (
            app._set_status(_trui("已按当前可用配置重建", 'Settings rebuilt')), self._apply_bak_warning())
        self._sync_settings_recovery_ui()

    def _update_save_dir_btn(self):
        lbl, btn = self._get("_save_dir_title"), getattr(self.app, "save_dir_btn", None)
        if lbl is not None:
            _quiet(lbl.configure, text=str(self.app.wall_dir))
        if btn is not None and hasattr(btn, "set_state"):
            _quiet(btn.set_state, fg=_pal().ink)

    def _update_local_dir_btn(self):
        ld, lbl, cbtn = self.app.st.get("local_dir", ""), self._get("_local_dir_title"), self._local_clear_btn
        if lbl is not None:
            _quiet(lbl.configure, text=(ld or _trui("（未设置）", '(Not set)')))
        if cbtn is not None:
            (_quiet(cbtn.pack, side="left", padx=(int(6 * CS), 0)) if _quiet(cbtn.winfo_manager) != "pack" else None) if ld else _quiet(cbtn.pack_forget)

    def pick_local_dir(self):
        app, init = self.app, self.app.st.get("local_dir", "")
        d = filedialog.askdirectory(title=_trui("选择本地图库文件夹（程序只读取，不修改不删除）", 'Choose a local archive folder (read-only)'),
                                    initialdir=init if os.path.isdir(init) else os.path.expanduser("~"), **_dlg_kw(app))
        if not d:
            return
        d, prev = os.path.normpath(d), init
        app.st["local_dir"] = d
        if app.save() is False:
            app.st["local_dir"] = prev
        else:
            app.status_var.set(_trui(f"本地图库已指向：{d}", f'Local archive: {d}'))
        self._update_local_dir_btn()

    change_local_dir = pick_local_dir

    def _clear_local_dir(self):
        app, prev = self.app, self.app.st.get("local_dir", "")
        if not prev:
            return
        app.st["local_dir"] = ""
        if app.save() is False:
            app.st["local_dir"] = prev
        else:
            app.status_var.set(_trui("已清除本地图库目录", 'Local archive cleared'))
        self._update_local_dir_btn()

    def pick_wall_dir(self):
        app, kw = self.app, _dlg_kw(self.app)
        d = filedialog.askdirectory(title=_trui("选择壁纸保存文件夹", 'Choose wallpaper folder'),
                                    initialdir=app.wall_dir if os.path.exists(app.wall_dir) else os.path.expanduser("~"), **kw)
        if not d:
            return
        d = os.path.normpath(d)
        if not check_wall_dir(d):
            messagebox.showerror(_trui("无法使用该文件夹", 'Cannot use this folder'), _trui(f"目录不存在或不可写：\n{d}\n\n请换一个文件夹（如某个硬盘分区下的目录）。", f'Folder missing or not writable:\n{d}\n\nChoose another writable folder.'), **kw)
            return
        prev_dir, prev_st, idx = app.wall_dir, app.st.get("wall_dir"), app._gallery_index
        app.wall_dir = app.st["wall_dir"] = d
        if idx is not None:
            idx.invalidate(d)
        if app.save() is False:
            app.wall_dir = prev_dir
            app.st.pop("wall_dir", None) if prev_st is None else app.st.__setitem__("wall_dir", prev_st)
            if idx is not None:
                idx.invalidate(prev_dir)
            self._update_save_dir_btn()
            return
        self._update_save_dir_btn()
        if app._tab == "gallery":
            app._show_gallery(rescan=True)
        messagebox.showinfo(_trui("壁纸保存位置", 'Wallpaper location'), _trui(f"以后下载的壁纸将保存到：\n{d}", f'New wallpapers will be saved to:\n{d}'), **kw)

    change_wall_dir = pick_wall_dir
    def _show_diag_dialog(self, rows): show_diag_dialog(self.app.root, rows)
    def open_wall_dir(self):
        if self.app.wall_dir and os.path.isdir(self.app.wall_dir):
            _wp_sources.open_source_page(self.app.wall_dir)

    def _mk_diag(self, right):
        app, pal, running = self.app, _pal(), bool(self._diag_running or getattr(self.app, "_diag_running", False))
        btn = FlatButton(right, text=(_trui("体检中…", 'Checking…') if running else _trui("开始体检", 'Run check')), command=self.run_diag,
                         bg=pal.elevated, fg=pal.ink, hover_bg=pal.border_hl, hover_fg=pal.ink, font=_df(13), padx=16, pady=6)
        if running:
            btn.configure(state="disabled")
        btn.pack()
        self._diag_btn = app._diag_btn = btn

    def run_diag(self):
        """后台逐源实测缩略图与检索可达性，完成后弹窗展示。"""
        app = self.app
        if self._diag_running or getattr(app, "_diag_running", False):
            return
        self._diag_running = True
        _quiet(setattr, app, "_diag_running", True)
        btn = self._get("_diag_btn")
        if btn is not None:
            _quiet(btn.configure, text=_trui("体检中…", 'Checking…'), state="disabled")

        def _work():
            rows, S = [], _wp_sources

            def _probe_thumb(url, who):
                t0 = time.time()
                try:
                    S.http_get(url, timeout=8)
                    rows.append((_trui(f"缩略图 {who}", f'Thumbnail {who}'), True, f"{time.time() - t0:.1f}s"))
                except Exception as e:
                    rows.append((_trui(f"缩略图 {who}", f'Thumbnail {who}'), False, str(e)[:50]))

            def _probe(name, fn):
                t0 = time.time()
                try:
                    n = fn()
                    rows.append((_trui(f"检索 {name}", f'Search {name}'), True,
                                 _trui(f"{n} 张 / {time.time() - t0:.1f}s", f'{n} images / {time.time() - t0:.1f}s') if isinstance(n, int)
                                 else f"OK / {time.time() - t0:.1f}s"))
                except Exception as e:
                    rows.append((_trui(f"检索 {name}", f'Search {name}'), False, str(e)[:50]))

            try:
                if getattr(_wp_net, "_PROXY_OVERRIDE", None) != "DIRECT":
                    _wp_net.refresh_proxy(force=True)
                ok, text = _wp_net.path_status_text()
                rows.append((_trui("通路", 'Route'), ok, text))
            except Exception as e:
                rows.append((_trui("通路", 'Route'), False, str(e)[:50]))

            _probe_thumb("https://picsum.photos/id/640/640/360", "Picsum")
            _probe(_trui("Bing 归档", 'Bing archive'), lambda: len(S.bing_search_items("山")))
            _probe_thumb("https://www.bing.com/th?id=OHR.FrostySquirrel_EN-US5169660143_640x360.jpg", "Bing")
            _probe("SkyPixel", lambda: len(S.skypixel_search("mountain", n=8)))
            ld = app.st.get("local_dir", "")
            if ld and os.path.isdir(ld):
                _probe(_trui("本地库", 'Local archive'), lambda: len(S.local_scan(ld, n=8)))
            else:
                rows.append((_trui("检索 本地库", 'Search local archive'), False, _trui("未设置本地目录（设置→本地图库目录）", 'Set a local folder in Preferences')))

            def _show():
                try:
                    b = self._get("_diag_btn")
                    if b is not None:
                        _quiet(b.configure, text=_trui("全源体检", 'Check sources'), state="normal")
                    self._diag_running = False
                    _quiet(setattr, app, "_diag_running", False)
                    self._show_diag_dialog(rows)
                finally:
                    self._diag_running = False
                    _quiet(setattr, app, "_diag_running", False)

            app._ui(_show)

        threading.Thread(target=_work, daemon=True).start()

    def export_favs(self):
        app, pal = self.app, _pal()
        p = filedialog.asksaveasfilename(
            title=_trui("导出收藏", 'Export archive'), defaultextension=".json", initialfile=f"{APP_DISPLAY}_favorites.json",
            filetypes=[(_trui("JSON 备份", 'JSON backup'), "*.json")], **_dlg_kw(app))
        if not p:
            return
        lab = self._get("_favio_status")
        try:
            payload = _wp_gallery.write_export_file(p, app.st)
            n, note = len(payload.get("favorites") or []), _trui("（仅元数据，不含图片文件）", '(Metadata only, no images)')
            app.status_var.set(_trui(f"已导出 {n} 张收藏{note} → {p}", f'Exported {n} favorites{note} → {p}'))
            if lab is not None:
                lab.configure(text=_trui(f"✓ 导出 {n} 张收藏到：\n{p}\n{note}", f'✓ Exported {n} favorites to:\n{p}\n{note}'), fg=pal.ink)
        except Exception as e:
            app.status_var.set(_trui(f"导出失败：{str(e)[:80]}", f'Export failed: {str(e)[:80]}'))
            if lab is not None:
                lab.configure(text=_trui(f"✗ 导出失败：{str(e)[:60]}", f'✗ Export failed: {str(e)[:60]}'), fg=pal.muted)
        self._apply_bak_warning()

    export_favorites = export_favs

    def import_favs(self):
        app, pal = self.app, _pal()
        p = filedialog.askopenfilename(title=_trui("导入收藏", 'Import archive'), filetypes=[(_trui("JSON 备份", 'JSON backup'), "*.json")], **_dlg_kw(app))
        if not p:
            return
        lab = self._get("_favio_status")
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            reason = _wp_library.validate_import_payload(data)
            if reason:
                raise ValueError(reason)
        except Exception as e:
            app.status_var.set(_trui(f"导入失败：{str(e)[:80]}", f'Import failed: {str(e)[:80]}'))
            if lab is not None:
                lab.configure(text=_trui(f"✗ 导入失败：{str(e)[:60]}", f'✗ Import failed: {str(e)[:60]}'), fg=pal.muted)
            self._apply_bak_warning()
            return
        fav_raw = app.st.get("favorites")
        before = list(fav_raw) if isinstance(fav_raw, list) else []
        snap = _wp_gallery.snapshot_import_fields(app.st)
        candidate, added, dup, invalid = _wp_gallery.prepare_import(app.st, data)
        _wp_gallery.apply_import_fields(app.st, candidate)
        if not app._save_ok():
            _wp_gallery.restore_import_fields(app.st, snap)
            msg = self._settings_block_text(_trui("导入失败：设置未能保存", 'Import failed: could not save settings'))
            app.status_var.set(msg)
            if lab is not None:
                lab.configure(text="✗ " + msg, fg=pal.muted)
            self._apply_bak_warning()
            return
        items = [{"sid": sid, **meta} if isinstance((meta := (app.st.get("fav_meta") or {}).get(sid)), dict)
                 else {"sid": sid}
                 for sid in _wp_gallery.newly_imported_sids(before, app.st.get("favorites") or [])]
        stats = app._queue_pin_items(items)
        msg = _trui(f"导入完成：新增 {added} 张，重复 {dup} 张，无效 {invalid} 张", f'Imported: {added} new, {dup} duplicates, {invalid} invalid')
        note = _wp_gallery.pin_batch_note(stats)
        if note:
            msg = f"{msg}；{note}"
        if lab is not None:
            partial = bool(stats["deferred"] or stats["rejected"])
            lab.configure(text=_trui(f"{'' if partial else '✓ '}从 {os.path.basename(p)} {msg}"
                               f"{'（收藏已保存）' if partial else '（已保存）'}", f"{('' if partial else '✓ ')}From {os.path.basename(p)} {msg}{(' (Favorites saved)' if partial else ' (Saved)')}"), fg=pal.ink)
        if app._tab == "gallery":
            app._show_gallery(rescan=False)
        app.status_var.set(msg)
        self._apply_bak_warning()

    import_favorites = import_favs

    # 开机自启复用 wp_desktop 能力（保留全部对外方法名）
    def _startup_show_flag(self): return bool(self.app.st.get("startup_show"))
    def _autostart_expected_cmd(self): return _wp_desktop._autostart_expected_cmd(self._startup_show_flag())
    def _autostart_registered(self): return _wp_desktop._autostart_registered()
    def _autostart_on(self): return _wp_desktop._autostart_on(self._startup_show_flag())
    def _autostart_off(self): return _wp_desktop._autostart_off()
    def _autostart_state(self): return _wp_desktop._autostart_state()

    def _repair_autostart(self):
        app = self.app
        _wp_desktop._repair_autostart(self._startup_show_flag(),
                                      on_repaired=lambda: app._ui(lambda: app.status_var.set(_trui("已自动修复开机自启命令", 'Startup command repaired'))))
    def _cleanup_legacy_task(self):
        if not getattr(self.app, "_cleanup_legacy_task_done", False):
            self.app._cleanup_legacy_task_done = True
            _wp_desktop._cleanup_legacy_task()
    def _toggle_autostart_main(self):
        app = self.app
        try:
            new = not self._autostart_state()
            ok = self._autostart_on() if new else self._autostart_off()
            if ok is False:
                raise OSError(_trui("注册表写入失败", 'Registry update failed'))
            self._update_autostart_ui()
            app.status_var.set(_trui("已开启：登录 Windows 后自动运行", 'Enabled: run at Windows login') if new else _trui("已关闭开机自启", 'Startup disabled'))
        except Exception as e:
            log(f"autostart toggle fail {e}")
            _quiet(self._update_autostart_ui)
            app.status_var.set(_trui(f"开机自启设置失败：{str(e)[:60]}", f'Startup setting failed: {str(e)[:60]}'))
    toggle_autostart = _toggle_autostart_main

    def _update_autostart_ui(self):
        pal, on = _pal(), self._autostart_state()
        sw, st = self._get("autostart_sw"), self._get("autostart_status")
        if sw is not None:
            _quiet(sw.set, on)
        if st is not None:
            _quiet(st.configure, text=_trui("已开启", 'Enabled') if on else _trui("未开启", 'Disabled'), fg=pal.brass if on else pal.muted)
        row, sub = self._get("_startup_show_row"), self._get("startup_show_sw")
        if row is not None:
            _quiet(row.pack_forget)
            if on:
                _quiet(row.pack, fill="x", padx=(int(18 * CS), 0), pady=(int(10 * CS), 0))
                if sub is not None:
                    _quiet(sub.set, bool(self.app.st.get("startup_show")))

    _sync_startup_show_row = _update_autostart_ui

    def _toggle_startup_show(self):
        app, sub = self.app, self._get("startup_show_sw")
        on, prev = (bool(sub.get()) if sub is not None else False), bool(app.st.get("startup_show"))
        app.st["startup_show"] = on
        if app.save() is False:
            app.st["startup_show"] = prev
            if sub is not None:
                _quiet(sub.set, prev)
            return
        if self._autostart_state():
            try:
                if self._autostart_on() is False:
                    raise OSError(_trui("注册表写入失败", 'Registry update failed'))
                log(f"autostart cmd rewritten (startup_show={on})")
            except Exception as e:
                log(f"autostart rewrite fail {e}")
                app.st["startup_show"] = prev
                if sub is not None:
                    _quiet(sub.set, prev)
                _quiet(app.save)
                app.status_var.set(_trui(f"开机自启启动项更新失败：{str(e)[:60]}", f'Startup update failed: {str(e)[:60]}'))
                return
        app.status_var.set(_trui("下次开机：直接显示主界面", 'Next login: show window') if on else _trui("下次开机：托盘静默运行", 'Next login: run in tray'))

    _on_toggle_startup_show = _toggle_startup_show

    def _apply_net_mode(self):
        mode = self.app.st.get("net_mode", "auto")
        _wp_net._PROXY_OVERRIDE = "DIRECT" if mode == "直连" else None
        if mode != "直连":
            _quiet(_wp_net.mark_proxy_stale)
        _quiet(self.app.net_mode.set, mode)

    def _on_net_mode(self, _e=None):
        app = self.app
        prev_has = "net_mode" in app.st
        prev_mode = app.st.get("net_mode")
        val = _quiet(app.net_mode.get)
        if val is not None:
            app.st["net_mode"] = val
        self._apply_net_mode()
        if app._save_then(t("网络通路已切换，点「换一批」试试", "Network route changed. Try Refresh.")) is False:
            if prev_has:
                app.st["net_mode"] = prev_mode
            else:
                app.st.pop("net_mode", None)
            self._apply_net_mode()
            self._sync_net_opts()
            return False
        self._sync_net_opts()
        return True

    def _src_enabled_flag(self, p):
        on_map = (self.app.st or {}).get("source_on")
        if isinstance(on_map, dict) and p in on_map:
            return bool(on_map[p])
        return bool(_wp_sources.source_on(p))

    def _src_status_text(self, p):
        if not self._src_enabled_flag(p):
            return _trui("已停用", 'Disabled')
        return display_source_status(_wp_sources.source_status(p))

    def _refresh_src_status(self):
        self._refresh_key_summary()
        for p, lbl in (self._get("_src_switch_status", {}) or {}).items():
            _quiet(lbl.config, text=self._src_status_text(p))
        for p, dot in (self._get("_src_dots", {}) or {}).items():
            _quiet(dot.set_color, self._src_dot_color(p))

    def _src_dot_color(self, p):
        pal = _pal()
        try:
            if not self._src_enabled_flag(p):
                return pal.faint
            stxt = _wp_sources.source_status(p)
            return pal.warn if any(k in stxt for k in ("未配置", "未启用", "限流", "冷却")) else pal.ok
        except Exception:
            return pal.faint

    def _relayout_src_grid(self, card, cols):
        cols = max(1, int(cols))
        self._src_grid_cols = cols
        for c in range(4):
            _quiet(card.grid_columnconfigure, c, weight=(1 if c < cols else 0),
                   uniform=("src_col" if c < cols else ""))
        for idx, row in enumerate(getattr(self, "_src_rows", None) or []):
            r, c = divmod(idx, cols)
            _quiet(row.grid, row=r, column=c, sticky="ew",
                   padx=(0, int(18 * CS) if c < cols - 1 else 0), pady=int(5 * CS))

    def _build_src_switches(self, card, bg=None):
        app, pal = self.app, _pal()
        row_bg = pal.win_bg if bg is None else bg
        self._src_switches, self._src_switch_status = {}, {}
        self._src_weight_vars, self._src_dots, self._src_rows = {}, {}, []
        on_map = dict(app.st.get("source_on") or {})
        w_map = dict(app.st.get("source_weights") or {})
        for s in list(_wp_sources.SOURCES.values()):
            p, name = s["prefix"], s["name"]
            row = tk.Frame(card, bg=row_bg)
            self._src_rows.append(row)
            dot = StatusDot(row, color=self._src_dot_color(p), bg=row_bg)
            dot.pack(side="left", padx=(0, int(8 * CS)))
            self._src_dots[p] = dot
            tk.Label(row, text=display_source_name(name), bg=row_bg, fg=pal.ink, font=_df(13), anchor="w").pack(side="left")
            if s.get("needs_key"):
                tk.Label(row, text="KEY", bg=row_bg, fg=pal.muted, font=_df(12)).pack(
                    side="left", padx=(int(6 * CS), 0))
            sw = CompactSwitch(row, value=bool(on_map.get(p, True)), bg=row_bg,
                               command=lambda pp=p: self._toggle_src(pp))
            sw.pack(side="right")
            if s.get("in_mix") or s.get("in_theme"):
                def_w = {"p": 24, "b": 14}.get(p, 18 if s.get("needs_key") else 36)
                init_w = _quiet(int, w_map.get(p, def_w))
                wv = tk.IntVar(value=max(0, min(60, def_w if init_w is None else init_w)))
                sp = MiniStepper(row, variable=wv, from_=0, to=60, step=2, width=86, bg=row_bg)
                sp.pack(side="right", padx=(0, int(10 * CS)))

                def _apply(_ev=None, pp=p, wv=wv, spin=sp, dw=def_w):
                    old_job, root = self._weight_timers.pop(pp, None), getattr(app, "root", None)
                    if old_job is not None and root is not None:
                        _quiet(root.after_cancel, old_job)
                    if not _quiet(spin.winfo_exists):
                        return
                    prev_map = copy.deepcopy(app.st.get("source_weights"))
                    old_dict = prev_map if isinstance(prev_map, dict) else {}
                    fb = _quiet(int, old_dict.get(pp, dw))
                    fallback_v = max(0, min(60, dw if fb is None else fb))
                    v = _quiet(lambda: int(wv.get()))
                    if v is None:
                        _quiet(wv.set, fallback_v)
                        return
                    v = max(0, min(60, v))
                    _quiet(wv.set, v)
                    m = dict(old_dict)
                    m[pp] = v
                    app.st["source_weights"] = m
                    if app._save_then(t("{p} 权重 → {v} 张/池（自动融合即时生效）", "{p} weight → {v} per pool (applied immediately)", p=pp, v=v)) is False:
                        if prev_map is None:
                            app.st.pop("source_weights", None)
                        else:
                            app.st["source_weights"] = prev_map
                        _quiet(wv.set, fallback_v)

                sp.set_on_commit(lambda _value, apply=_apply: apply())
                self._src_weight_vars[p] = wv
            st_lbl = tk.Label(row, text=self._src_status_text(p), bg=row_bg, fg=pal.muted,
                              font=_df(13), anchor="e")
            st_lbl.pack(side="right", padx=(0, int(10 * CS)))
            self._src_switches[p], self._src_switch_status[p] = sw, st_lbl
        self._relayout_src_grid(card, getattr(self, "_src_grid_cols", 2))
        app._src_switches, app._src_switch_status = self._src_switches, self._src_switch_status
        app._src_weight_vars, app._src_dots = self._src_weight_vars, self._src_dots

    def _toggle_src(self, p):
        app = self.app
        sw = (self._get("_src_switches", {}) or {}).get(p)
        on = sw.get() if sw else True
        m = app.st.get("source_on") if isinstance(app.st.get("source_on"), dict) else {}
        m[p] = bool(on)
        app.st["source_on"] = m
        if app.save() is False:
            if sw is not None:
                _quiet(sw.set, not on)
            m[p] = not bool(on)
            return
        st_map = self._get("_src_switch_status", {}) or {}
        if p in st_map:
            _quiet(st_map[p].config, text=self._src_status_text(p))
        dot = (self._get("_src_dots", {}) or {}).get(p)
        if dot is not None:
            _quiet(dot.set_color, self._src_dot_color(p))
        app.status_var.set(_trui(f"图源 {p} 已{'停用' if not on else '启用'}（下次加载自动融合时生效）", f"Source {p} {('disabled' if not on else 'enabled')} (effective on next load)"))

    def _refresh_key_summary(self):
        srcs, lines = self.app.st.get("sources") or {}, []
        for s in _wp_sources.SOURCES.values():
            if not s.get("needs_key"):
                continue
            p, name = s["prefix"], s["name"]
            raw = srcs.get(p)
            key = str((raw.get("key", "") if isinstance(raw, dict) else raw) or "").strip()
            if not key:
                lines.append(_trui(f"· {name}：未配置", f'· {name}: Not configured'))
                continue
            st = display_source_status((_quiet(s["status_fn"]) if s.get("status_fn") else None) or _trui("已配置", 'Configured'))
            mask = f"{key[:4]}…{key[-4:]}" if len(key) > 12 else "…"
            lines.append(t(f"· {name}：{mask}   {st}", f"· {name}: {mask}   {st}"))
        lbl = self._get("_key_summary")
        if lbl is not None:
            _quiet(lbl.configure, text="\n".join(lines) if lines else _trui("本版本无需 API KEY", 'No API key needed'), fg=_pal().muted)

    def _open_key_dialog(self, prefix=None):
        """打开 API KEY 弹窗（内含 test_btn「测试连接」，测试连接通过后才能保存）。"""
        app = self.app
        kv = getattr(app, "_key_verified", None)
        if not isinstance(kv, dict):
            kv = self._key_verified
        open_key_dialog(
            app.root, prefix, get_st=lambda: app.st, key_verified=kv, post_ui=app._ui,
            commit_key=self._commit_key,
            on_saved=lambda sname, cleared=False: (
                app.status_var.set(_trui(f"{sname} KEY 已移除，该源已停用", f'{sname} key removed; source disabled') if cleared else _trui(f"{sname} KEY 已保存，即时生效", f'{sname} key saved')),
                self._refresh_key_summary()),
            sources=_wp_sources.SOURCES, verify_key=_wp_sources.verify_key,
            key_hint_fallback=t(_KEY_HINT_FALLBACK, "Get an API key from {} and paste it below"))

    def _commit_key(self, prefix, value):
        app, srcs = self.app, self.app.st.get("sources")
        snapshot = copy.deepcopy(srcs if isinstance(srcs, dict) else {})
        v, old_cfg = (value or "").strip(), snapshot.get(prefix)
        old = old_cfg.get("key", "") if isinstance(old_cfg, dict) else str(old_cfg or "")
        new_srcs = copy.deepcopy(snapshot)
        prev = new_srcs.get(prefix)
        if v:
            cfg = dict(prev) if isinstance(prev, dict) else {}
            cfg["key"] = v
            new_srcs[prefix] = cfg
        elif isinstance(prev, dict):
            cfg = {k: val for k, val in prev.items() if k != "key"}
            if cfg:
                new_srcs[prefix] = cfg
            else:
                new_srcs.pop(prefix, None)
        else:
            new_srcs.pop(prefix, None)
        app.st["sources"] = new_srcs
        if app.save() is False:
            app.st["sources"] = snapshot
            return False
        if str(old or "") != v:
            mod = {"x": ("wp_source_pexels", "px_reset"), "n": ("wp_source_unsplash", "us_reset")}.get(prefix)
            if mod:
                _quiet(lambda m=mod: getattr(__import__(m[0]), m[1])())
        self._refresh_src_status()
        app._build_chips()
        return True

    def _save_api_keys(self, silent=False):
        app, ok_all, changed = self.app, True, []
        for p, ent in (getattr(app, "_key_rows", None) or {}).items():
            if self._commit_key(p, ent.get()):
                changed.append(p)
            else:
                ok_all = False
        if not silent:
            if ok_all:
                app.status_var.set(_trui("API KEY 已保存，即时生效", 'API key saved'))
                for p in changed:
                    fn = (_wp_sources.SOURCES.get(p) or {}).get("probe_fn")
                    if fn and _wp_sources._source_key(p):
                        _quiet(fn)
            else:
                app.status_var.set(self._settings_block_text(_trui("⚠ KEY 保存失败，请检查磁盘/权限后重试", '⚠ Key save failed. Check disk and permissions.')))
        return ok_all
