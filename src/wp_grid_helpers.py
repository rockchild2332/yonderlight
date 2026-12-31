# -*- coding: utf-8 -*-
"""网格辅助组件：缩略图线程池、空态视图与文案构建、卡片右键菜单。"""
from collections import deque
import threading
import tkinter as tk

from wp_const import CS
from wp_i18n import t, display_source_name
from wp_net import log
from wp_provenance import verified_provenance
from wp_render import card_hover_hitboxes
from wp_sources import SRC_NAMES, open_source_page, source_page_url
import wp_theme as _wp_theme
from wp_util import CARD_PAD, FONT_BTN, current_win_scale, dyn_font
from wp_widgets import FlatButton
import wp_gallery as _wp_gallery
import wp_library as _wp_library


class _ThumbQueue(deque):
    def qsize(self):
        return len(self)


class ThumbPool:
    """有界、可取消的缩略图池；首个任务才启动，旧卡片排队请求直接释放。"""

    def __init__(self, workers=6):
        self._q = _ThumbQueue()
        self._pending, self._active = set(), set()
        self._pending_lock = threading.Lock()
        self._cond = threading.Condition(self._pending_lock)
        self._worker_count, self._threads = max(1, int(workers)), []
        self._MAXQ = 128
        self.rejected = 0
        self._rejected_cap = self._MAXQ

    def _loop(self):
        while True:
            with self._cond:
                while not self._q:
                    self._cond.wait()
                fn, args, key = self._q.popleft()
                if key is not None:
                    self._pending.discard(key)
                    self._active.add(key)
            try:
                fn(*args)
            except Exception as e:
                log(f"thumb pool fail {e}")
            finally:
                if key is not None:
                    with self._cond:
                        self._active.discard(key)
                fn, args, key = None, None, None

    def submit(self, fn, *args, key=None):
        """Bound queue, deduplicate queued/running keyed jobs, report saturation."""
        with self._cond:
            if key is not None and (key in self._pending or key in self._active):
                return False
            if len(self._q) >= self._MAXQ:
                self.rejected = min(self._rejected_cap, self.rejected + 1)
                return False
            if key is not None:
                self._pending.add(key)
            if self.rejected > 0:
                self.rejected -= 1
            self._q.append((fn, args, key))
            if not self._threads:
                for i in range(self._worker_count):
                    th = threading.Thread(target=self._loop, name=f"wp-thumb-{i+1}", daemon=True)
                    self._threads.append(th)
                    th.start()
            self._cond.notify()
        return True

    def clear_rejected(self):
        with self._pending_lock:
            self.rejected = 0

    def cancel_pending(self, key):
        """Remove a queued job and its strong references; running jobs use generations."""
        if key is None:
            return False
        with self._cond:
            if key not in self._pending:
                return False
            self._pending.discard(key)
            self._q = _ThumbQueue(task for task in self._q if task[2] != key)
            return True




def _cancel_thumb_retry(self):
    job = getattr(self, "_thumb_retry_job", None)
    self._thumb_retry_job = None
    if job is not None:
        try:
            self.app.root.after_cancel(job)
        except (tk.TclError, AttributeError):
            pass

def _schedule_thumb_retry(self):
    if getattr(self, "_thumb_retry_job", None) is not None:
        return
    try:
        self._thumb_retry_job = self.app.root.after(180, self._retry_visible_thumbs)
    except (tk.TclError, AttributeError):
        self._thumb_retry_job = None

def _retry_visible_thumbs(self):
    self._thumb_retry_job = None
    if getattr(self.app, "_lb_open", False):
        self._schedule_thumb_retry()
    else:
        self.schedule_virtualize()

def render_empty_state(parent, icon, title, sub, actions=()):
    """在指定容器内绘制居中空态引导（手绘矢量图标 + 标题 + 说明 + 行动按钮）。"""
    pal = _wp_theme.current_palette()
    k = CS * current_win_scale()
    box = tk.Frame(parent, bg=pal.win_bg)
    box.pack(pady=70)
    ic = tk.Canvas(box, width=int(88 * k), height=int(64 * k),
                   bg=pal.win_bg, highlightthickness=0)
    ic.pack(anchor="center", pady=(0, int(14 * k)))
    cx, cy = int(44 * k), int(32 * k)
    line, dim = pal.muted, pal.hairline
    if icon == "heart":
        s = int(15 * k)
        ic.create_polygon(cx - s, cy, cx - s, cy - int(s * 0.6),
                          cx - int(s * 0.4), cy - s, cx, cy - int(s * 0.45),
                          cx + int(s * 0.4), cy - s, cx + s, cy - int(s * 0.6),
                          cx + s, cy, cx, cy + s,
                          outline=line, width=max(2, int(2.4 * k)), smooth=True)
    elif icon == "photo":
        w, h = int(34 * k), int(24 * k)
        ic.create_rectangle(cx - w, cy - h, cx + w, cy + h,
                            outline=line, width=max(2, int(2.2 * k)))
        ic.create_oval(cx - w + int(10 * k), cy - h + int(8 * k),
                       cx - w + int(20 * k), cy - h + int(18 * k),
                       outline=line, width=max(2, int(2 * k)))
        ic.create_line(cx - w + int(4 * k), cy + h - int(4 * k),
                       cx - int(6 * k), cy - int(2 * k),
                       cx + int(8 * k), cy + h - int(8 * k),
                       cx + w - int(4 * k), cy + int(2 * k),
                       fill=dim, width=max(2, int(2 * k)))
    else:
        r = int(13 * k)
        ic.create_oval(cx - r - int(6 * k), cy - r - int(4 * k),
                       cx + r - int(6 * k), cy + r - int(4 * k),
                       outline=line, width=max(2, int(2.4 * k)))
        ic.create_line(cx + r - int(11 * k), cy + r - int(9 * k),
                       cx + r + int(4 * k), cy + r + int(4 * k),
                       fill=line, width=max(3, int(3 * k)))
    tk.Label(box, text=title, bg=pal.win_bg, fg=pal.ink,
             font=dyn_font(18, bold=True)).pack(anchor="center")
    if sub:
        tk.Label(box, text=sub, bg=pal.win_bg, fg=pal.muted, font=dyn_font(13),
                 justify="center").pack(anchor="center", pady=(int(6 * CS), int(18 * CS)))
    if actions:
        row = tk.Frame(box, bg=pal.win_bg)
        row.pack(anchor="center")
        for (text, cmd, primary) in actions:
            if primary:
                b = FlatButton(row, text=text, command=cmd,
                               bg=pal.accent, fg=pal.accent_text,
                               hover_bg=pal.accent_hl, hover_fg=pal.accent_text,
                               font=FONT_BTN, padx=16, pady=7)
            else:
                b = FlatButton(row, text=text, command=cmd,
                               bg=pal.card_bg, fg=pal.muted, hover_bg=pal.elevated,
                               hover_fg=pal.ink, font=FONT_BTN, padx=16, pady=7)
                b.configure(highlightthickness=1, highlightbackground=pal.hairline, bd=0)
            b.pack(side="left", padx=int(5 * CS))


def _src_display_name(key):
    name = SRC_NAMES.get(key, key)
    return display_source_name(name)


def resolve_empty_state_spec(app):
    """根据当前页签与筛选状态构建空态引导配置 (icon, title, sub, actions, status)。"""
    if app._tab == "gallery":
        tag = str(getattr(app, "_gallery_tag", "") or "").strip()
        if tag:
            def _clear_tag():
                fn = getattr(app, "_on_gallery_tag", None)
                if callable(fn):
                    fn("")
                else:
                    app._gallery_tag = ""
            return (
                "search",
                t("标签「{tag}」下暂无壁纸", 'No wallpapers tagged "{tag}"', tag=tag),
                t("该标签下暂时没有可显示的壁纸，可清除标签查看全部图库",
                  "No visible wallpapers under this tag. Clear the tag to view your full archive."),
                [(t("清除标签", "Clear Tag"), _clear_tag, True),
                 (t("去逛「全部壁纸」", "Browse All Wallpapers"),
                  lambda: app.switch_tab("mix"), False)],
                t("图库 · 标签「{tag}」 0 张", 'Archive · Tag "{tag}" · 0 items', tag=tag),
            )
        n_fav = len(app.st.get("favorites") or [])
        idx = app._gallery_index
        cached = idx.cached_mine() if idx is not None else None
        n_mine = _wp_gallery.cached_mine_count(cached)
        n_hid = len(app.st.get("hidden_sids") or []) if isinstance(
            app.st.get("hidden_sids"), list) else 0
        if n_hid:
            sub = t(
                "当前筛选下没有可显示的壁纸。\n有 {n} 张已隐藏，可从「隐藏列表」恢复。",
                "No visible wallpapers under the current filter.\n{n} hidden — restore them from the Hidden List.",
                n=n_hid,
            )
            acts = [(t("查看隐藏列表", "View Hidden List"), app._open_hidden_list, True),
                    (t("去逛「全部壁纸」", "Browse All Wallpapers"),
                     lambda: app.switch_tab("mix"), False)]
        elif n_fav and not n_mine:
            sub = t(
                "你收藏了 {n} 张，但它们还没被设为壁纸。\n在卡片上点「设为桌面」，成品会一并收进这里：\n{dir}",
                'You have {n} favorite(s) not yet applied as wallpaper.\nClick "Apply" on a card to save them here:\n{dir}',
                n=n_fav, dir=str(app.wall_dir),
            )
            acts = [(t("去逛「全部壁纸」", "Browse All Wallpapers"),
                     lambda: app.switch_tab("mix"), True)]
        elif n_mine and not n_fav:
            sub = t(
                "图库里有 {n} 张成品壁纸。\n在「全部壁纸」里点卡片上的 ♥ 可收藏喜欢的图。",
                "Your archive has {n} saved wallpaper(s).\nClick ♥ on any card in All Wallpapers to add favorites.",
                n=n_mine,
            )
            acts = [(t("去逛「全部壁纸」", "Browse All Wallpapers"),
                     lambda: app.switch_tab("mix"), True)]
        else:
            sub = t(
                "收藏喜欢的图、或把图设为壁纸，\n两边都会按时间收进这里：\n{dir}",
                "Favorite artworks or apply them as wallpaper —\nboth are collected here chronologically:\n{dir}",
                dir=str(app.wall_dir),
            )
            acts = [(t("去逛「全部壁纸」", "Browse All Wallpapers"),
                     lambda: app.switch_tab("mix"), True),
                    (t("去开自动轮换", "Enable Auto-Rotation"),
                     lambda: app.switch_tab("rotate"), False)]
        return ("photo", t("图库还是空的", "Your archive is empty"), sub, acts,
                t("图库 0 张", "Archive · 0 items"))
    if app._tab == "mix" and app._searching:
        q = app._search_q
        return (
            "search",
            (t("没有搜到「{q}」", 'No results for "{q}"', q=q)
             if q else t("没有搜到结果", "No results found")),
            t("换个关键词试试，或者退回浏览态看多源融合池",
              "Try another keyword, or return to the curated multi-source feed."),
            [(t("退出搜索，回「全部壁纸」", "Exit Search · All Wallpapers"),
              app._exit_search_mode, True)],
            None,
        )
    if getattr(app, "_src_filter", "all") == "all":
        return (
            "search",
            t("暂无结果", "No results"),
            t("可能是网络或图源暂时不可用，点「换一批」重试或逛逛私藏图库",
              "Network or sources may be temporarily unavailable. Click Shuffle to retry or open your offline archive."),
            [(t("换一批", "Shuffle"), app.shuffle_batch, True),
             (t("打开私藏图库（离线可用）", "Open Archive (Offline)"),
              lambda: app.switch_tab("gallery"), False)],
            None,
        )
    return (
        "search",
        t("暂无结果", "No results"),
        t("可能是源暂时不可用，点「换一批」或稍后再试",
          "This source may be temporarily unavailable. Click Shuffle or try again later."),
        [(t("换一批", "Shuffle"), app.shuffle_batch, True),
         (t("回「全部壁纸」", "Back to All Wallpapers"),
          lambda: app._set_src_filter("all"), False)],
        None,
    )


def format_grid_status(app, items):
    """按当前页签和来源筛选生成网格状态栏文案。"""
    if app._tab == "mix" and app._searching:
        return t("{src} · {n} 张 · 第 {p} 页", "{src} · {n} items · Page {p}",
                 src=app._search_src, n=len(items), p=app._search_page)
    if app._tab == "mix":
        if app._src_filter == "all":
            return t("多源融合 · {n} 张", "Multi-source · {n} items", n=len(items))
        return t("{src} · {n} 张", "{src} · {n} items",
                 src=_src_display_name(app._src_filter), n=len(items))
    if app._tab == "gallery":
        n_fav = sum(1 for it in items if it.get("_src") == "fav")
        n_mine = len(items) - n_fav
        bits = []
        if n_fav:
            bits.append(t("收藏 {n}", "Favorites {n}", n=n_fav))
        if n_mine:
            bits.append(t("成品 {n}", "Saved {n}", n=n_mine))
        head = t("图库", "Archive")
        prefix = (head + " · " + " · ".join(bits)) if bits else head
        return prefix + t(" · 共 {n} 张", " · {n} total", n=len(items))
    return None


def show_card_context_menu(app, event, item, copy_link_fn):
    """复用单个右键上下文菜单并弹出，彻底杜绝孤儿 tk.Menu 泄漏。"""
    m = getattr(app, "_card_ctx_menu", None)
    alive = False
    if m is not None:
        try:
            alive = bool(m.winfo_exists()) and m.master is app.root
        except tk.TclError:
            alive = False
    if not alive:
        m = tk.Menu(app.root, tearoff=0)
        app._card_ctx_menu = m
    else:
        m.delete(0, "end")
    try:
        m.configure(font=dyn_font(13))
    except Exception:
        pass
    m.add_command(label=t("设为壁纸", "Set as Wallpaper"),
                  command=lambda: app.apply_now(item))
    if callable(getattr(app, "preview", None)):
        m.add_command(label=t("查看大图", "View Fullscreen"),
                      command=lambda: app.preview(item))
    fav_txt = (t("取消收藏", "Remove Favorite")
               if app._is_item_favorited(item) else t("♥ 收藏", "♥ Favorite"))
    m.add_command(label=fav_txt, command=lambda: app.toggle_fav(item))
    m.add_command(label=t("标签 / 分类", "Tags / Categories"),
                  command=lambda: app._edit_item_tags(item))
    hidden = set(app.st.get("hidden_sids") or []) if isinstance(
        app.st.get("hidden_sids"), list) else set()
    id_keys = _wp_gallery.identity_keys(item)
    if any(k in hidden for k in id_keys):
        restore_sid = next((k for k in id_keys if k in hidden), item.get("sid"))
        m.add_command(label=t("恢复显示", "Restore"),
                      command=lambda s=restore_sid: app._restore_hidden_sid(s))
    else:
        m.add_command(label=t("不喜欢 / 隐藏", "Dislike / Hide"),
                      command=lambda: app._hide_item(item))
    if item.get("_fav") or any(k in (app.st.get("favorites") or []) for k in id_keys):
        fav_it = next((x for x in _wp_library.favorite_items(app.st)
                       if x.get("sid") in id_keys), None)
        if fav_it is not None and not fav_it.get("_offline"):
            m.add_command(label=t("重试离线保存", "Retry Offline Save"),
                          command=lambda it=fav_it: app._enqueue_pin(it))
    page = source_page_url(item)
    if page:
        lbl = (t("打开来源页 ↗", "Open Source Page ↗")
               if page.startswith("http") else t("打开本地文件目录", "Open Local Folder"))
        m.add_command(label=lbl, command=lambda: open_source_page(page))
    credit = verified_provenance(item).get("source_credit")
    if credit and page:
        def copy_credit():
            try:
                app.root.clipboard_clear()
                app.root.clipboard_append(credit)
                app.status_var.set(t("已复制作者署名与许可", "Attribution and license copied"))
            except tk.TclError:
                pass
        m.add_command(label=t("复制作者署名与许可", "Copy attribution and license"), command=copy_credit)
    full = item.get("full") or ""
    if full:
        m.add_command(label=t("复制图片链接", "Copy Image Link"),
                      command=lambda: copy_link_fn(full))
    try:
        m.tk_popup(event.x_root, event.y_root)
    finally:
        try:
            m.grab_release()
        except Exception:
            pass


def route_card_click(app, e):
    """卡片左键热区路由：画幅内悬停浮层展开时命中右下角胶囊/心形，其余打开灯箱。"""
    card = getattr(e, "widget", None)
    item = getattr(card, "item", None)
    if not item:
        return
    skin = getattr(card, "skin", None)
    pad = skin.pad if skin is not None else CARD_PAD
    cw = skin.cw if skin is not None else app.card_w
    ch = skin.ch if skin is not None else app.card_h
    x, y = e.x - pad, e.y - pad
    hover_ready = bool(
        0 <= x < cw
        and 0 <= y < ch
        and getattr(card, "normal_pil", None) is not None
        and (getattr(card, "_hovering", False) or getattr(card, "_p", 0.0) >= 0.45)
    )
    if hover_ready:
        apply_box, heart_box = card_hover_hitboxes(cw, ch)
        ax0, ay0, ax1, ay1 = apply_box
        if ax0 <= x <= ax1 and ay0 <= y <= ay1:
            app.apply_now(item)
            return
        hx0, hy0, hx1, hy1 = heart_box
        if hx0 <= x <= hx1 and hy0 <= y <= hy1:
            app.toggle_fav(item)
            return
    app.preview(item)


def compute_wheel_target(canvas, prev_target, delta, step_size):
    """计算滚轮平滑滚动起止比例 (lo, tgt)，不可滚动或变化过小时返回 None。"""
    try:
        lo, hi = canvas.yview()
    except tk.TclError:
        return None
    span = hi - lo
    if span >= 0.999:
        return None
    cur = lo if (prev_target is None or abs(prev_target - lo) > 0.08) else prev_target
    tgt = max(0.0, min(1.0 - span, cur + step_size * (-delta / 120.0)))
    if abs(tgt - lo) < 0.0005:
        return None
    return lo, tgt
