# -*- coding: utf-8 -*-
"""虚拟化网格、CardView 回收池与单 Canvas 骨架屏控制器。"""
import io
import itertools
import os
import threading
import tkinter as tk
from PIL import Image

from wp_const import CS, atomic_write
from wp_i18n import t
from wp_grid_helpers import (
    ThumbPool, _cancel_thumb_retry, _schedule_thumb_retry, _retry_visible_thumbs,
    compute_wheel_target,
    format_grid_status,
    render_empty_state,
    resolve_empty_state_spec,
    route_card_click,
    show_card_context_menu,
)
from wp_net import _PROXY_SEM, http_get, log
from wp_render import (
    CardSkin, CardView, _CARD_ENTER_N, build_card_enter_frame,
    build_card_normal,
)
from wp_preview_cache import classify_image_request, local_image_path
from wp_interactive_image import check_preview_pixels, load_local_preview_rgb
from wp_sources import (
    full_url, _gc_thumb_cache, load_cached_thumb,
    res_tag_of, src_name_of, thumb_path, thumb_url,
)
import wp_theme as _wp_theme
from wp_theme import _lerp, lerp_color
from wp_util import CARD_PAD, FONT_UI
from wp_widgets import _canvas_round_rect
import wp_gallery as _wp_gallery

_THUMB_SEQ = itertools.count(1)
_ThumbPool = ThumbPool

class GridController:
    """网格视口虚拟化、CardView 空闲回收池、单 Canvas 骨架屏与缩略图加载控制器。"""

    _VIRT_BUFFER = 2
    _CARD_POOL_MAX = 48

    def __init__(self, app):
        self.app = app
        self._free_cards = []
        self._pool_skin = None
        self._skel_cv = None
        self._skel_active = False
        self._skel_shine_x = 0.0
        self._skel_after_jobs = set()
        # 控制器私有状态（过渡期同步一份到 app 以兼容外部桩）
        self._vis_r0 = 0
        self._vis_r1 = 0
        self._content_w = 0
        self._content_h = 0
        self._last_place = None
        self._virt_job = None
        self._thumb_retry_job = None
        self._page_fresh = False
        self._card_gen = 0
        self._scroll_target = None
        self._scroll_page = 0.0
        self._func_scroll_target = None
        self._last_w = 0
        self._resize_job = None
        self._row_h = 0

    def _sync_host(self):
        """将关键布局数值同步到宿主，兼容过渡期外部代码与单测桩。"""
        app = self.app
        app._vis_r0 = self._vis_r0
        app._vis_r1 = self._vis_r1
        app._content_w = self._content_w
        app._content_h = self._content_h
        app._row_h = self._row_h
        app._card_gen = self._card_gen
        app._last_place = self._last_place
        app._page_fresh = self._page_fresh

    def _cur_gen(self):
        return max(self._card_gen, int(getattr(self.app, "_card_gen", 0) or 0))

    def _bump_gen(self):
        self._card_gen = self._cur_gen() + 1
        self.app._card_gen = self._card_gen
        return self._card_gen

    def paint_skeleton(self):
        """在 grid_frame 内创建单个 Canvas 绘制整屏骨架，以 tag 批量驱动呼吸与扫光。"""
        app = self.app
        self.stop_skeleton()
        if getattr(app, "_lb_open", False) or getattr(app, "ui_scheme", None) == "vinyl":
            return
        pal = _wp_theme.current_palette()
        try:
            cw, ch = app.card_w, app.card_h
            cols = max(2, app.cols)
            p = CARD_PAD
            W, H = cw + p * 2, ch + p * 2
            r = min(app.skin and app.skin.radius or 10, cw // 2, ch // 2)
            vis_h = max(200, app.canvas.winfo_height())
            rows = max(2, int(vis_h // H) + 1)
            self._row_h = H
            self._content_w = cols * W
            self._content_h = rows * H
            self._last_place = None
            self._sync_host()
            try:
                app.grid_frame.grid_propagate(False)
                app.grid_frame.configure(width=self._content_w, height=self._content_h)
            except tk.TclError:
                pass
            cv = tk.Canvas(app.grid_frame, width=self._content_w, height=self._content_h,
                           bg=pal.win_bg, highlightthickness=0, bd=0)
            cv.place(x=0, y=0)
            sr = min(r, 12)
            sy0, sy1 = p + sr + 2, p + ch - sr - 2
            shine_w = max(14, int(cw * 0.30))
            has_shine = (sy1 - sy0 >= 4 and cw > 0)
            for idx in range(cols * rows):
                ox, oy = self.cell_rect(idx)
                _canvas_round_rect(cv, ox + p, oy + p, ox + p + cw, oy + p + ch,
                                   r, fill=pal.card_bg, tags=("skel_base",))
                if has_shine:
                    cv.create_rectangle(ox + p, oy + sy0, ox + p + shine_w, oy + sy1,
                                        fill=pal.elevated, outline=pal.elevated,
                                        tags=("skel_shine",))
                bar_y = oy + p + ch - int(ch * 0.18)
                cv.create_rectangle(
                    ox + p + int(cw * 0.06), bar_y,
                    ox + p + int(cw * 0.55), bar_y + max(2, int(ch * 0.03)),
                    fill=pal.elevated, outline=pal.elevated, tags=("skel_bar",))
                cv.create_rectangle(
                    ox + p + int(cw * 0.06), bar_y + max(4, int(ch * 0.05)),
                    ox + p + int(cw * 0.35),
                    bar_y + max(4, int(ch * 0.05)) + max(2, int(ch * 0.025)),
                    fill=pal.elevated, outline=pal.elevated, tags=("skel_bar",))
            cv.tag_raise("skel_bar")
            self._skel_cv = cv
            self._skel_active = True
            self._skel_shine_x = 0.0
            self._start_skel_anims(cw, shine_w if has_shine else 0)
        except tk.TclError:
            self.stop_skeleton()
        except Exception as e:
            log(f"skeleton paint fail {e}")
            self.stop_skeleton()

    def _start_skel_anims(self, cw, shine_w):
        app = self.app
        self._stop_skel_anims()
        if not self._skel_active or self._skel_cv is None:
            return
        dist = max(0, cw - shine_w)
        def sweep():
            cv = self._skel_cv
            if not self._skel_active or cv is None or dist <= 0:
                return
            try:
                if self._skel_shine_x:
                    cv.move("skel_shine", -self._skel_shine_x, 0)
                    self._skel_shine_x = 0.0
            except tk.TclError:
                self.stop_skeleton()
                return
            prev = [0.0]
            def mv(e):
                if not self._skel_active or self._skel_cv is None:
                    return
                x = e * dist
                dx = x - prev[0]
                prev[0] = x
                self._skel_shine_x = x
                try:
                    self._skel_cv.move("skel_shine", dx, 0)
                except tk.TclError:
                    self.stop_skeleton()
            app.anim.to("skel_sweep", 1.4, mv, ease="linear",
                        on_done=lambda: self._skel_after(sweep))
        def breathe(sign):
            if not self._skel_active or self._skel_cv is None:
                return
            app.anim.to("skel_breathe", 1.3,
                        lambda e: self.skel_pulse(e if sign > 0 else 1 - e),
                        ease="in_out_cubic",
                        on_done=lambda: self._skel_after(lambda: breathe(-sign)))
        if shine_w > 0 and dist > 0:
            sweep()
        breathe(1)

    def _skel_after(self, fn):
        if not self._skel_active or self._skel_cv is None:
            return
        cv = self._skel_cv
        try:
            def restart():
                self._skel_after_jobs.discard(job)
                if self._skel_active and self._skel_cv is cv:
                    fn()
            job = self.app.root.after(20, restart)
            self._skel_after_jobs.add(job)
        except tk.TclError:
            self.stop_skeleton()

    def skel_pulse(self, t):
        """单次 tag 批量变色，驱动整屏骨架呼吸帧。"""
        cv = self._skel_cv
        if not self._skel_active or cv is None:
            return
        pal = _wp_theme.current_palette()
        col = lerp_color(pal.card_bg, pal.elevated, 0.35 * t)
        try:
            cv.itemconfigure("skel_base", fill=col, outline=col)
        except tk.TclError:
            self.stop_skeleton()

    def _stop_skel_anims(self):
        for job in self._skel_after_jobs:
            try: self.app.root.after_cancel(job)
            except tk.TclError: pass
        self._skel_after_jobs.clear()
        if getattr(self.app, "anim", None) is not None:
            self.app.anim.cancel("skel_sweep")
            self.app.anim.cancel("skel_breathe")

    def stop_skeleton(self):
        """停止骨架双动画并销毁唯一骨架 Canvas。"""
        self._stop_skel_anims()
        self._skel_active = False
        self._skel_shine_x = 0.0
        cv = self._skel_cv
        self._skel_cv = None
        if cv is not None:
            try:
                if cv.winfo_exists():
                    cv.destroy()
            except tk.TclError:
                pass

    def show_grid_loading(self, msg=None, req=None):
        """切换页签或筛选时立即展示骨架屏。"""
        if msg is None:
            msg = t("加载中…", "Loading…")
        app = self.app
        if req is None:
            req = app._snapshot_load_req()
        def job(r=req, m=msg):
            if r is not None and not app._load_req_ok(r):
                return
            self.stop_skeleton()
            app.anim.cancel_tag("card")
            app.anim.cancel_tag("enter")
            self._bump_gen()
            self.release_all_cards()
            with app._data_lock:
                app._last_items = []
                app.items = []
            if getattr(app, "ui_scheme", None) == "vinyl":
                vctrl = getattr(app, "_vinyl_ctrl", None)
                if vctrl is not None and app._tab in ("mix", "gallery"):
                    vctrl.show_status_view("search", m)
            else:
                self.paint_skeleton()
            app.status_var.set(m)
        app._ui(job)

    def place_grid_window(self):
        """居中摆放网格容器并维护幂等 scrollregion。"""
        app = self.app
        try:
            cw, ch = app.canvas.winfo_width(), app.canvas.winfo_height()
            if cw <= 1:
                return
            gw = self._content_w or getattr(app, "_content_w", 0)
            gh = self._content_h or getattr(app, "_content_h", 0)
            key = (cw, ch, gw, gh)
            if key == self._last_place:
                return
            self._last_place = key
            app._last_place = key
            y = int(6 * CS)
            app.canvas.coords(app.win, cw // 2, y)
            app.canvas.configure(scrollregion=(0, 0, cw, max(ch, y + gh)))
        except tk.TclError:
            pass

    def on_wheel(self, e):
        """画廊与功能页平滑滚轮滚动，补间中合并触发虚拟化刷新。"""
        app = self.app
        w = getattr(e, "widget", None)
        if w is not None:
            try:
                if w.winfo_toplevel() is not app.root:
                    return
            except Exception:
                pass
        if app._lb_open:
            return
        if app._tab in ("rotate", "settings", "about"):
            self.on_func_wheel(e)
            return
        scheme = getattr(app, "ui_scheme", None) or (
            app.st.get("ui_scheme") if isinstance(getattr(app, "st", None), dict) else None
        )
        if scheme == "vinyl" and app._tab in ("mix", "gallery"):
            return
        page = self._scroll_page
        if page <= 0:
            try:
                vis_h = max(1, app.canvas.winfo_height())
            except tk.TclError:
                return
            page = max(0.05, (app.card_h + CARD_PAD * 2) / vis_h)
            self._scroll_page = page
        res = compute_wheel_target(app.canvas, self._scroll_target, e.delta, page * 0.6)
        if res is None:
            return
        lo, tgt = res
        self._scroll_target = tgt
        def apply(t):
            try:
                app.canvas.yview_moveto(_lerp(lo, tgt, t))
            except tk.TclError:
                return
            self.schedule_virtualize()
        app.anim.to("scroll", 0.22, apply, ease="out_cubic")

    def on_func_resize(self, e):
        app = self.app
        try:
            cw = max(1, app.func_canvas.winfo_width())
            ch = max(int(e.height), app.func_canvas.winfo_height())
            app.func_canvas.coords(app.func_win, 0, 0)
            app.func_canvas.itemconfigure(app.func_win, width=cw)
            app.func_canvas.configure(scrollregion=(0, 0, cw, ch))
        except tk.TclError:
            pass

    def on_func_canvas_resize(self, e):
        app = self.app
        try:
            cw = max(1, int(e.width))
            app.func_canvas.coords(app.func_win, 0, 0)
            app.func_canvas.itemconfigure(app.func_win, width=cw)
            inner = getattr(app, "func_inner", None)
            req_h = inner.winfo_reqheight() if inner is not None else 0
            ch = max(int(e.height), int(req_h))
            app.func_canvas.configure(scrollregion=(0, 0, cw, ch))
        except tk.TclError:
            pass

    def on_func_wheel(self, e):
        app = self.app
        if app._lb_open:
            return
        res = compute_wheel_target(app.func_canvas, self._func_scroll_target, e.delta, 0.12)
        if res is None:
            return
        lo, tgt = res
        self._func_scroll_target = tgt
        def apply(t):
            try:
                app.func_canvas.yview_moveto(_lerp(lo, tgt, t))
            except tk.TclError:
                pass
        app.anim.to("func_scroll", 0.22, apply, ease="out_cubic")

    def on_canvas_jump(self, _e=None):
        app = self.app
        if self._vis_r1 > self._vis_r0 and app._last_items:
            self.schedule_virtualize()

    def on_canvas_resize(self, e):
        app = self.app
        self.place_grid_window()
        if self._vis_r1 > self._vis_r0 and app._last_items:
            self.schedule_virtualize()
        self._scroll_target = None
        self._scroll_page = 0.0
        if e.width < 10:
            return
        if abs(e.width - self._last_w) < 24:
            return
        self._last_w = e.width
        if self._resize_job:
            try:
                app.root.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = app.root.after(220, self.relayout)

    def compute_layout(self, avail_w):
        app = self.app
        pad = CARD_PAD + max(2, int(2 * CS))
        min_w = int(310 * CS) if avail_w >= int(1700 * CS) else app.MIN_CARD_W
        step = min_w + pad * 2
        cols = max(2, min(10, int(avail_w // step)))
        card_w = int((avail_w - CARD_PAD * 2 * cols) // cols)
        card_w = max(min_w, min(app.MAX_CARD_W, card_w))
        card_h = round(card_w * 9 / 16)
        return cols, card_w, card_h

    def cell_rect(self, idx):
        app = self.app
        cell_w = app.card_w + 2 * CARD_PAD
        row_h = self._row_h or getattr(app, "_row_h", 0) or (app.card_h + 2 * CARD_PAD)
        return (idx % app.cols) * cell_w, (idx // app.cols) * row_h

    def update_content_size(self, n_items):
        app = self.app
        self._row_h = app.card_h + 2 * CARD_PAD
        if n_items <= 0:
            self._content_w = self._content_h = 0
            self._last_place = None
            self._sync_host()
            try:
                app.grid_frame.grid_propagate(True)
            except tk.TclError:
                pass
            return
        cell_w = app.card_w + 2 * CARD_PAD
        rows = -(-n_items // app.cols)
        self._content_w = app.cols * cell_w
        self._content_h = rows * self._row_h
        self._last_place = None
        self._sync_host()
        try:
            app.grid_frame.grid_propagate(False)
            app.grid_frame.configure(width=self._content_w, height=self._content_h)
        except tk.TclError:
            pass

    def place_card(self, card, idx):
        try:
            x, y = self.cell_rect(idx)
            card.place(x=x, y=y)
        except tk.TclError:
            pass

    def compute_visible_range(self, n_items):
        """按 canvasy(0) 计算当前视口覆盖的行区间 [r0, r1)（含缓冲）。"""
        app = self.app
        row_h = self._row_h or getattr(app, "_row_h", 0)
        if n_items <= 0 or row_h <= 0 or app.cols <= 0:
            return 0, 0
        try:
            vis_h = app.canvas.winfo_height()
        except tk.TclError:
            return 0, min(n_items, app.cols)
        if vis_h <= 1:
            return 0, min(n_items, app.cols * 2)
        top_px = app.canvas.canvasy(0)
        bot_px = top_px + vis_h
        r0 = max(0, int(top_px // row_h) - self._VIRT_BUFFER)
        r1 = -(-int(bot_px) // row_h) + self._VIRT_BUFFER
        total_rows = -(-n_items // app.cols)
        r1 = min(total_rows, r1)
        if r0 >= r1:
            r0, r1 = 0, min(1, total_rows)
        return r0, r1

    def schedule_virtualize(self):
        app = self.app
        if self._virt_job is not None:
            return
        try:
            self._virt_job = app.root.after_idle(self.flush_virtualize)
        except (tk.TclError, AttributeError):
            self._virt_job = None

    def flush_virtualize(self):
        app = self.app
        self._virt_job = None
        if app._lb_open:
            return
        try:
            self.sync_cards()
        except tk.TclError:
            pass

    _cancel_thumb_retry = _cancel_thumb_retry
    _schedule_thumb_retry = _schedule_thumb_retry
    _retry_visible_thumbs = _retry_visible_thumbs

    def clear_card_pool(self):
        """彻底销毁回收池内全部空闲 CardView（尺寸变化或换肤时调用）。"""
        cards = self._free_cards
        self._free_cards = []
        self._pool_skin = None
        for card in cards:
            try:
                card.destroy()
            except tk.TclError:
                pass

    def release_card(self, item, destroy=False):
        """撤下卡片：断开引用链、停补间，同 skin 下优先回收到空闲池。"""
        app = self.app
        card = item.pop("_card", None)
        item.pop("_lbl", None)
        if card is None:
            return
        try:
            app._thumb_pool.cancel_pending(getattr(card, "_thumb_key", None))
        except AttributeError:
            pass
        try:
            app.anim.cancel(card._key)
            app.anim.cancel(card._enter_key)
        except (AttributeError, tk.TclError):
            pass
        can_pool = (
            not destroy
            and isinstance(card, CardView)
            and not getattr(card, "_destroyed", False)
            and card.skin is app.skin
            and len(self._free_cards) < self._CARD_POOL_MAX
        )
        if can_pool:
            try:
                if card.winfo_exists():
                    card.rebind(None, None, on_hover=None)
                    card._thumb_key = None
                    card._hovering = False
                    card._p = 0.0
                    card._idx = None
                    card.normal_pil = None
                    card.clear_bake_cache()
                    card._hover_src = None
                    card.place_forget()
                    if self._pool_skin is not app.skin:
                        self.clear_card_pool()
                        self._pool_skin = app.skin
                    self._free_cards.append(card)
                    return
            except tk.TclError:
                pass
        try:
            card.destroy()
        except tk.TclError:
            pass

    def release_all_cards(self, destroy=False):
        """撤下网格全部卡片，同 skin 时保留空闲池，非池控件全部清理。"""
        app = self.app
        self._cancel_thumb_retry()
        with app._data_lock:
            items_to_release = list(app._last_items) + list(app.items or [])
        for it in items_to_release:
            self.release_card(it, destroy=destroy)
        if destroy:
            self.clear_card_pool()
        pooled = set(self._free_cards)
        gf = getattr(app, "grid_frame", None)
        if gf is not None:
            for w in gf.winfo_children():
                if w in pooled:
                    continue
                try:
                    w.destroy()
                except tk.TclError:
                    pass
        self._vis_r0, self._vis_r1 = 0, 0
        self._sync_host()

    def _notify_parchment_caption(self, item):
        """安全同步白色羊皮纸策展短语条（传 None 时清空）。"""
        cb = getattr(self.app, "_set_parchment_caption", None)
        if callable(cb):
            try:
                cb(item)
            except Exception:
                pass

    def bind_card(self, card, item, idx, favs, delay=0.0):
        """将 CardView 绑定到目标 item、摆位并投递缩略图任务。"""
        app = self.app
        on_hover = (lambda it=item: self._notify_parchment_caption(it))
        if hasattr(card, "rebind"):
            card.rebind(item, idx, on_hover=on_hover)
        else:
            card.item = item
            card._grid_idx = idx
            card._bind_gen += 1
        item["_card"] = card
        item["_lbl"] = card
        item["_fav"] = any(k in favs for k in _wp_gallery.identity_keys(item))
        app._place_card(card, idx)
        tkey = next(_THUMB_SEQ)
        card._thumb_key = tkey
        self._card_gen = self._cur_gen()
        if not app._thumb_pool.submit(self.load_thumb, item, card, delay,
                                      self._card_gen, bool(self._page_fresh),
                                      key=tkey):
            card._thumb_key = None

    def _on_card_click(self, e):
        """卡片左键热区路由（委托 wp_grid_helpers.route_card_click）。"""
        route_card_click(self.app, e)

    def _acquire_card(self):
        app = self.app
        pal = _wp_theme.current_palette()
        if self._pool_skin is not app.skin:
            self.clear_card_pool()
        while self._free_cards:
            card = self._free_cards.pop()
            try:
                if not getattr(card, "_destroyed", False) and card.winfo_exists():
                    card.clear_fail_placeholder()
                    card._ensure_photo_item()
                    W, H = card.skin.frame_size()
                    if card._photo is not None:
                        card._photo.paste(Image.new("RGB", (W, H), pal.win_bg_rgb))
                    return card
            except tk.TclError:
                pass
        return CardView(
            app.grid_frame, app.skin, app.anim,
            on_click=self._on_card_click,
            on_menu=lambda e: (e.widget.item and self.card_menu(e, e.widget.item)),
        )

    def make_card(self, item, idx, favs, delay=0.0):
        """从回收池取卡或新建 CardView，绑定到 idx 位并投递加载。"""
        card = self._acquire_card()
        self.bind_card(card, item, idx, favs, delay=delay)
        return card

    def retry_rejected_thumbs(self, items, i0, i1, favs):
        """补投队列满时被拒收的缩略图任务。"""
        app = self.app
        retried = 0
        for idx in range(i0, i1):
            it = items[idx]
            card = it.get("_card")
            if card is None or getattr(card, "_thumb_key", None) is not None:
                continue
            if getattr(card, "_destroyed", False):
                continue
            self.bind_card(card, it, idx, favs, delay=min(idx % app.cols, 5) * 0.03)
            retried += 1
        return retried

    def sync_cards(self):
        """按当前视口行区间回收离屏卡片并补建入屏卡片。"""
        app = self.app
        with app._data_lock:
            items = list(app._last_items) if app._last_items else []
        n = len(items)
        content_h = self._content_h or getattr(app, "_content_h", 0)
        if n <= 0 or content_h <= 0 or app.cols <= 0:
            return
        r0, r1 = self.compute_visible_range(n)
        i0, i1 = r0 * app.cols, min(n, r1 * app.cols)
        if i1 <= i0:
            return
        self._vis_r0, self._vis_r1 = r0, r1
        self._sync_host()
        favs = _wp_gallery.favorited_keys(app.st)
        for it in list(items):
            card = it.get("_card")
            if card is None:
                continue
            ci = getattr(card, "_grid_idx", None)
            if ci is not None and not (i0 <= ci < i1):
                self.release_card(it)
        for idx in range(i0, i1):
            it = items[idx]
            if it.get("_card") is None:
                self.make_card(it, idx, favs, delay=min(idx % app.cols, 5) * 0.03)
        self.retry_rejected_thumbs(items, i0, i1, favs)
        app._thumb_pool.clear_rejected()
        if any((card := it.get("_card")) is not None
               and not getattr(card, "_destroyed", False)
               and getattr(card, "_thumb_key", None) is None
               for it in items[i0:i1]):
            self._schedule_thumb_retry()
        else:
            self._cancel_thumb_retry()

    def relayout(self):
        app = self.app
        self._resize_job = None
        with app._data_lock:
            items = list(app._last_items) if app._last_items else []
        if not items:
            return
        avail = app.canvas.winfo_width()
        cols, cw, ch = self.compute_layout(avail)
        if (cols, cw, ch) == (app.cols, app.card_w, app.card_h):
            return
        # 改写卡片尺寸与 skin 前立即递增代际并同步宿主，封堵在途 load_thumb 竞态
        self._bump_gen()
        self._sync_host()
        app.cols, app.card_w, app.card_h = cols, cw, ch
        app.skin = CardSkin(cw, ch)
        self.clear_card_pool()
        self.update_content_size(len(items))
        self.render_grid(items)

    def empty_state(self, icon, title, sub, actions=()):
        """绘制居中空态引导（委托 wp_grid_helpers.render_empty_state）。"""
        render_empty_state(self.app.grid_frame, icon, title, sub, actions=actions)

    def render_grid(self, items, req=None):
        """整页替换网格内容，同步黑胶展厅数据并处理空态与虚拟化首刷。"""
        app = self.app
        if req is not None and threading.current_thread() is not threading.main_thread():
            app._ui(lambda: self.render_grid(items, req=req))
            return
        if req is not None and not app._load_req_ok(req):
            return
        tab_at_call = getattr(app, "_tab", None)
        if app._tab == "mix":
            items = app._visible_items(items)
        def job():
            if req is not None and not app._load_req_ok(req):
                return
            if req is None and getattr(app, "_tab", None) != tab_at_call:
                return
            self.stop_skeleton()
            app.anim.cancel_tag("card")
            app.anim.cancel_tag("enter")
            self._bump_gen()
            # 若当前处于黑胶展厅模式，同步驱动黑胶主舞台
            scheme = getattr(app, "ui_scheme", None) or (
                app.st.get("ui_scheme") if isinstance(getattr(app, "st", None), dict) else None
            )
            vctrl = getattr(app, "_vinyl_ctrl", None)
            if scheme == "vinyl" and vctrl is not None and app._tab in ("mix", "gallery"):
                try:
                    vctrl.set_items(items)
                except Exception as e:
                    log(f"vinyl set_items fail {e}")
            avail = app.canvas.winfo_width()
            if avail > 120:
                cols, cw, chh = self.compute_layout(avail)
                if (cols, cw, chh) != (app.cols, app.card_w, app.card_h):
                    app.cols, app.card_w, app.card_h = cols, cw, chh
                    app.skin = CardSkin(cw, chh)
                    self.clear_card_pool()
            self.release_all_cards()
            with app._data_lock:
                app._last_items = items
                app.items = items
            self._content_w = self._content_h = 0
            self._last_place = None
            self._sync_host()
            try:
                app.grid_frame.grid_propagate(True)
            except tk.TclError:
                pass
            if not items:
                self._scroll_target = None
                try:
                    app.anim.cancel("scroll")
                except Exception:
                    pass
                try:
                    app.grid_frame.pack_propagate(True)
                    app.grid_frame.configure(width=1, height=1)
                except tk.TclError:
                    pass
                icon, title, sub, acts, status = resolve_empty_state_spec(app)
                self.empty_state(icon, title, sub, acts)
                if scheme == "vinyl" and vctrl is not None and app._tab in ("mix", "gallery"):
                    vctrl.show_status_view(icon, title, sub, acts)
                self.place_grid_window()
                try:
                    app.canvas.yview_moveto(0.0)
                except tk.TclError:
                    pass
                if status:
                    app.status_var.set(status)
                self._notify_parchment_caption(None)
                return
            self.update_content_size(len(items))
            self._page_fresh = True
            self._vis_r0, self._vis_r1 = 0, 0
            self._sync_host()
            self.sync_cards()
            self._page_fresh = False
            self._sync_host()
            self._notify_parchment_caption(items[0])
            status_text = format_grid_status(app, items)
            if status_text:
                app.status_var.set(status_text)
        app._ui(job)

    def thumb_still_wanted(self, card):
        """下载/烘焙前判断卡片是否仍在当前虚拟化视口内。"""
        app = self.app
        try:
            if getattr(card, "_destroyed", False):
                return False
            idx = getattr(card, "_grid_idx", None)
            if idx is None:
                return True
            row_h = self._row_h or getattr(app, "_row_h", 0)
            if app.cols <= 0 or row_h <= 0:
                return True
            row = idx // app.cols
            r0, r1 = self._vis_r0, self._vis_r1
            if r1 <= r0:
                r0 = int(getattr(app, "_vis_r0", 0) or 0)
                r1 = int(getattr(app, "_vis_r1", 0) or 0)
            if r1 <= r0:
                return True
            return r0 <= row < r1
        except Exception:
            return True

    def load_thumb(self, item, card, delay=0.0, gen=0, fresh=False):
        """下载并烘焙卡片缩略图：单次解码校验后落盘，主线程三重闸防串图。"""
        app = self.app
        # 入口一次性原子快照 skin 与色板，杜绝下载与烘焙间跨尺寸/跨主题撕裂
        skin = getattr(app, "skin", None)
        pal = _wp_theme.current_palette()
        if gen != self._cur_gen():
            return
        if not self.thumb_still_wanted(card):
            return
        bind_gen = getattr(card, "_bind_gen", 0)
        sid = item["sid"]
        try:
            from_net = False
            source = full_url(item, 1920, 1200)
            kind = classify_image_request(item, source)
            if kind == "local":
                img = load_local_preview_rgb(local_image_path(item, source))
            elif classify_image_request(item, thumb_url(item)) == "remote":
                data = load_cached_thumb(sid)
                if data is None:
                    with _PROXY_SEM:
                        try:
                            url = thumb_url(item)
                            if classify_image_request(item, url) != "remote":
                                raise OSError("图源缩略地址无效")
                            data = http_get(url, timeout=30)
                        except Exception:
                            fb = item.get("thumb_fb")
                            if classify_image_request(item, fb) != "remote":
                                raise
                            data = http_get(fb, timeout=30)
                    from_net = True
                with Image.open(io.BytesIO(data)) as _im:
                    check_preview_pixels(_im, 2_000_000)
                    img = _im.convert("RGB")
            else:
                raise OSError("原图地址不可用")
            if from_net and len(data) <= 2 * 1024 * 1024:
                try:
                    with atomic_write(thumb_path(sid)) as f:
                        f.write(data)
                except OSError as e:
                    log(f"thumb 缓存写盘失败(不影响显示) {sid}: {e}")
                _gc_thumb_cache()
            if gen != self._cur_gen():
                return
            cw, ch = (skin.cw, skin.ch) if skin is not None else (app.card_w, app.card_h)
            src_tag = src_name_of(item)
            res_tag = res_tag_of(item)
            n_pil = build_card_normal(img, (cw, ch), src_tag, res_tag, palette=pal)
            pre_enter = None
            gidx = getattr(card, "_grid_idx", None)
            is_first_screen = (gidx is not None and gidx < 12)
            if fresh and skin is not None and is_first_screen:
                pre_enter = [
                    build_card_enter_frame(skin, n_pil, k, _CARD_ENTER_N, palette=pal)
                    for k in range(_CARD_ENTER_N)
                ]

            def show():
                self._card_gen = self._cur_gen()
                if gen != self._card_gen:
                    return
                if bind_gen != getattr(card, "_bind_gen", 0):
                    return
                if getattr(card, "item", None) is not item:
                    return
                if pal.win_bg_rgb != _wp_theme.current_palette().win_bg_rgb:
                    return
                card_skin = getattr(card, "skin", None)
                if skin is not None and card_skin is not None and card_skin is not skin:
                    return
                use_enter = pre_enter
                if use_enter and (
                    card_skin is None or card_skin.frame_size() != use_enter[0].size
                ):
                    use_enter = None
                try:
                    show_gidx = getattr(card, "_grid_idx", None)
                    show_first = (show_gidx is not None and show_gidx < 12)
                    will_enter = bool(fresh and show_first)
                    card.set_images(
                        n_pil, item.get("label", ""), item.get("author", ""),
                        item.get("_fav", False), src_tag=src_tag, res_tag=res_tag,
                        prebaked_enter=(use_enter if will_enter else None),
                        defer_enter=will_enter,
                    )
                    if will_enter:
                        card.play_enter(delay=delay)
                except tk.TclError:
                    pass
                except Exception as e:
                    log(f"thumb show fail {e}")

            app._ui(show)
        except Exception as e:
            log(f"thumb fail {item.get('sid')}: {e}")

            def fail():
                self._card_gen = self._cur_gen()
                if gen != self._card_gen or bind_gen != getattr(card, "_bind_gen", 0):
                    return
                try:
                    card.show_fail_placeholder("…")
                except tk.TclError:
                    pass
                except AttributeError:
                    try:
                        pal = _wp_theme.current_palette()
                        cskin = getattr(card, "skin", None)
                        W, H = cskin.frame_size() if cskin is not None else (
                            card.winfo_width(), card.winfo_height())
                        card.create_text(W // 2, H // 2,
                                         text="…", fill=pal.muted, font=FONT_UI)
                    except tk.TclError:
                        pass

            app._ui(fail)

    def card_menu(self, event, item):
        """卡片右键菜单（委托 wp_grid_helpers.show_card_context_menu）。"""
        show_card_context_menu(self.app, event, item, self.copy_link)

    def copy_link(self, url):
        app = self.app
        try:
            app.root.clipboard_clear()
            app.root.clipboard_append(url)
            app.status_var.set(t("已复制图片链接到剪贴板", "Image link copied to clipboard"))
        except Exception as e:
            log(f"copy link fail {e}")
