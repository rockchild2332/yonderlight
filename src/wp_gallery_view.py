# -*- coding: utf-8 -*-
"""图库页工具条与图库业务控制器（弹窗已统一迁入 wp_dialogs）。"""
from wp_i18n import t as _trui
import copy
import os
import threading
import time
import tkinter as tk

from wp_const import CS
from wp_dialogs import _alive, _df, _pal, open_hidden_dialog, open_tag_dialog
import wp_gallery as _wp_gallery
import wp_library as _wp_library
from wp_provenance import verified_provenance
from wp_net import log
from wp_widgets import FlatButton


class GalleryToolbar:
    """图库页去框化极简筛选条：无框微词条 + 底部微圆点、隐藏列表与离线重试入口。"""

    def __init__(self, master, *, on_tag, on_hidden, on_retry):
        pal = _pal()
        self.frame = tk.Frame(master, bg=pal.win_bg)
        self._on_tag, self._on_hidden, self._on_retry = on_tag, on_hidden, on_retry
        self._tag = ""
        self._chips = {}
        self._active_chip = None
        # 先 pack 右侧操作区，确保标签再多也不会把「隐藏列表 / 重试离线保存」挤出屏幕
        self._right = tk.Frame(self.frame, bg=pal.win_bg)
        self._right.pack(side="right", padx=(int(12 * CS), 0))
        self._offline_lbl = tk.Label(
            self._right, text="", bg=pal.win_bg, fg=pal.muted, font=_df(13))
        self._offline_lbl.pack(side="left", padx=(0, int(8 * CS)))
        self.retry_btn = FlatButton(
            self._right, text=_trui("重试离线保存", 'Retry offline save'), command=self._on_retry,
            bg=pal.win_bg, fg=pal.muted, hover_bg=pal.elevated, hover_fg=pal.ink,
            font=_df(13), padx=10, pady=4)
        self.retry_btn.configure(highlightthickness=1, highlightbackground=pal.hairline, bd=0)
        self.hidden_btn = FlatButton(
            self._right, text=_trui("隐藏列表", 'Hidden items'), command=self._on_hidden,
            bg=pal.win_bg, fg=pal.muted, hover_bg=pal.elevated, hover_fg=pal.ink,
            font=_df(13), padx=10, pady=4)
        self.hidden_btn.configure(highlightthickness=1, highlightbackground=pal.hairline, bd=0)
        self.hidden_btn.pack(side="left")

        # 左侧标签区采用轻量可横向滚轮滚动的 Canvas，标签再多也能全部点选
        self._chip_canvas = tk.Canvas(
            self.frame, bg=pal.win_bg, highlightthickness=0, bd=0, height=int(34 * CS))
        self._chip_canvas.pack(side="left", fill="x", expand=True)
        self._chip_row = tk.Frame(self._chip_canvas, bg=pal.win_bg)
        self._chip_win = self._chip_canvas.create_window(
            (0, 0), window=self._chip_row, anchor="nw")
        self._chip_row.bind("<Configure>", self._sync_chip_scroll)
        self._chip_canvas.bind("<MouseWheel>", self._on_chip_wheel)

    def _sync_chip_scroll(self, _e=None):
        try:
            bbox = self._chip_canvas.bbox("all")
            if bbox:
                self._chip_canvas.configure(scrollregion=bbox)
                h = max(int(30 * CS), bbox[3] - bbox[1])
                if abs(h - int(self._chip_canvas.cget("height"))) >= 2:
                    self._chip_canvas.configure(height=h)
        except tk.TclError:
            pass

    def _on_chip_wheel(self, e):
        try:
            bbox = self._chip_canvas.bbox("all")
            if bbox and (bbox[2] - bbox[0]) > self._chip_canvas.winfo_width():
                self._chip_canvas.xview_scroll(int(-1 * (e.delta / 120)), "units")
                return "break"
        except tk.TclError:
            pass
        return None

    def pack(self, **kw):
        self.frame.pack(**kw)

    def pack_forget(self):
        try:
            self.frame.pack_forget()
        except tk.TclError:
            pass

    def _make_tag_item(self, text, on_click, active):
        """构建无框微词条：激活态字色墨色 + 底部 3px 黄铜微圆点。"""
        pal = _pal()
        item = tk.Frame(self._chip_row, bg=pal.win_bg, cursor="hand2")
        lbl = tk.Label(
            item, text=text, bg=pal.win_bg,
            fg=(pal.ink if active else pal.muted), font=_df(13), cursor="hand2",
            padx=int(4 * CS), pady=int(2 * CS))
        lbl.pack(anchor="center")
        dot_h = max(4, int(5 * CS))
        dot = tk.Canvas(item, width=int(12 * CS), height=dot_h,
                        bg=pal.win_bg, highlightthickness=0, bd=0, cursor="hand2")
        dot.pack(anchor="center")
        if active:
            r = max(1.5, 1.8 * CS)
            cx, cy = int(6 * CS), dot_h / 2
            dot.create_oval(cx - r, cy - r, cx + r, cy + r, fill=pal.brass, outline="")

        def _tint(col):
            if not active:
                try:
                    lbl.configure(fg=col)
                except tk.TclError:
                    pass

        for w in (item, lbl, dot):
            w.bind("<Button-1>", lambda _e: on_click())
            w.bind("<Enter>", lambda _e: _tint(pal.ink))
            w.bind("<Leave>", lambda _e: _tint(pal.muted))
            w.bind("<MouseWheel>", self._on_chip_wheel)
        return item

    def refresh(self, tags, current_tag, hidden_n, offline_n):
        if not _alive(self.frame):
            return
        pal = _pal()
        try:
            for w in (self.frame, self._chip_canvas, self._chip_row, self._right):
                w.configure(bg=pal.win_bg)
            self._offline_lbl.configure(bg=pal.win_bg, fg=pal.muted)
            for btn in (self.retry_btn, self.hidden_btn):
                btn.set_host_bg(pal.win_bg)
                btn.set_state(bg=pal.win_bg, fg=pal.muted,
                              hover_bg=pal.elevated, hover_fg=pal.ink)
                btn.configure(highlightbackground=pal.hairline)
        except tk.TclError:
            pass
        self._tag = current_tag or ""
        for w in self._chip_row.winfo_children():
            w.destroy()
        self._chips = {}
        all_chip = self._make_tag_item(_trui("全部", 'All'), lambda: self._on_tag(""), active=(not self._tag))
        all_chip.pack(side="left", padx=(0, int(12 * CS)))
        self._chips[""] = all_chip
        active_chip = all_chip if not self._tag else None
        for tag in tags or []:
            is_act = (self._tag.casefold() == str(tag).casefold())
            chip = self._make_tag_item(tag, lambda t=tag: self._on_tag(t), active=is_act)
            chip.pack(side="left", padx=(0, int(12 * CS)))
            self._chips[tag] = chip
            if is_act:
                active_chip = chip
        self._active_chip = active_chip
        n_hid = int(hidden_n or 0)
        self.hidden_btn.configure(text=(_trui("隐藏列表", 'Hidden items') if n_hid <= 0 else _trui(f"隐藏列表 {n_hid}", f'Hidden items {n_hid}')))
        n_off = int(offline_n or 0)
        if n_off > 0:
            self._offline_lbl.configure(text=_trui(f"{n_off} 张未离线保存", f'{n_off} not saved offline'))
            if self.retry_btn.winfo_manager() != "pack":
                self.retry_btn.pack(side="left", padx=(0, int(8 * CS)), before=self.hidden_btn)
        else:
            self._offline_lbl.configure(text="")
            try:
                self.retry_btn.pack_forget()
            except tk.TclError:
                pass
        self._ensure_active_chip_visible(active_chip, defer=True)

    def _ensure_active_chip_visible(self, active_chip, defer=False):
        if not _alive(self._chip_canvas) or not _alive(self._chip_row):
            return
        if active_chip is not self._active_chip:
            return
        try:
            self._chip_row.update_idletasks()
            self._sync_chip_scroll()
            canvas_w = int(self._chip_canvas.winfo_width() or 0)
            bbox = self._chip_canvas.bbox("all")
            left0 = bbox[0] if bbox else 0
            total_w = (bbox[2] - bbox[0]) if bbox else int(self._chip_row.winfo_reqwidth() or 0)
            if not self._tag or (canvas_w > 1 and total_w <= canvas_w):
                self._chip_canvas.xview_moveto(0.0)
                return
            if not _alive(active_chip):
                return
            chip_w = int(active_chip.winfo_width() or 0)
            if canvas_w <= 1 or chip_w <= 1:
                if defer:
                    self.frame.after_idle(
                        lambda c=active_chip: self._ensure_active_chip_visible(c, defer=False))
                return
            if total_w <= canvas_w:
                self._chip_canvas.xview_moveto(0.0)
                return
            cx0 = int(active_chip.winfo_x() or 0)
            cx1 = cx0 + chip_w
            xv0, xv1 = self._chip_canvas.xview()
            vis_l = left0 + xv0 * total_w
            vis_r = left0 + xv1 * total_w
            pad = int(12 * CS)
            if cx0 < vis_l:
                target_l = max(left0, cx0 - pad)
                self._chip_canvas.xview_moveto((target_l - left0) / total_w)
            elif cx1 > vis_r:
                target_l = min(max(left0, left0 + total_w - canvas_w),
                               max(left0, cx1 + pad - canvas_w))
                self._chip_canvas.xview_moveto((target_l - left0) / total_w)
        except tk.TclError:
            pass


class GalleryController:
    """图库页协调控制器：管理收藏、标签、隐藏列表、离线副本与扫描索引。"""

    def __init__(self, app):
        self.app = app
        self._gallery_tag = ""
        self._gallery_toolbar = None

    def reset_ui_refs(self, clear_app=True):
        """换肤或重建页面前清空已销毁的 Tk 控件引用，并同步置空宿主双写引用。"""
        self._gallery_toolbar = None
        if clear_app and self.app is not None and "_gallery_toolbar" in getattr(self.app, "__dict__", ()):
            try:
                self.app._gallery_toolbar = None
            except Exception:
                pass

    def _get_tag(self):
        app_tag = getattr(self.app, "_gallery_tag", None)
        return self._gallery_tag if app_tag is None else app_tag

    def _validated_tag(self, tags=None):
        tag = str(self._get_tag() or "")
        if not tag:
            return ""
        cur_tags = _wp_gallery.all_tags(self.app.st) if tags is None else tags
        if not any(str(t).casefold() == tag.casefold() for t in (cur_tags or ())):
            self._gallery_tag = ""
            try:
                self.app._gallery_tag = ""
            except Exception:
                pass
            return ""
        return tag

    def _sync_vinyl_ambient(self):
        if not _pal().is_dark:
            return
        app = self.app
        if getattr(app, "_tab", "gallery") not in ("gallery", "mix"):
            return
        vctrl = app.__dict__.get("_vinyl_ctrl_inst") or app.__dict__.get("_vinyl_ctrl")
        if vctrl is None and not isinstance(getattr(type(app), "_vinyl_ctrl", None), property):
            vctrl = getattr(app, "_vinyl_ctrl", None)
        if vctrl is not None and hasattr(vctrl, "sync_shell_ambient"):
            try:
                vctrl.sync_shell_ambient()
            except Exception:
                pass

    def _get_toolbar(self):
        for tb in (self._gallery_toolbar, getattr(self.app, "_gallery_toolbar", None)):
            if tb is None:
                continue
            frame = getattr(tb, "frame", None)
            if isinstance(frame, tk.Misc) and not _alive(frame):
                continue
            return tb
        return None

    def fav_items(self):
        return _wp_library.favorite_items(self.app.st)

    def mine_items(self):
        return _wp_library.scan_library(self.app.wall_dir)

    def gallery_mine_cache(self):
        idx = self.app._gallery_index
        return None if idx is None else idx.cached_mine(self.app.wall_dir or None)

    def gallery_items(self):
        app = self.app
        mine = app._gallery_mine_cache()
        if mine is None:
            idx = app._gallery_index
            mine = [] if (idx is not None and threading.current_thread() is threading.main_thread()) else app._mine_items()
        st = app.st or {}
        if not st:
            return _wp_gallery.merge_gallery_items(
                app._fav_items(), mine, source_sid_fn=_wp_gallery.source_sid_from_stem)
        return _wp_gallery.gallery_pool_items(st, mine)

    def gallery_display_items(self):
        app = self.app
        tag = self._validated_tag()
        mine = app._gallery_mine_cache()
        return _wp_gallery.gallery_display_items(app.st, [] if mine is None else mine, tag=tag)

    def refresh_gallery_toolbar(self):
        app = self.app
        tags = _wp_gallery.all_tags(app.st)
        tag = self._validated_tag(tags)
        tb = self._get_toolbar()
        if tb is None:
            return
        hid = app.st.get("hidden_sids")
        hidden_n = len(hid) if isinstance(hid, list) else 0
        offline_n = sum(not it.get("_offline") or it.get("_invalid_offline") for it in _wp_library.favorite_items(app.st))
        tb.refresh(tags, tag, hidden_n, offline_n)
        self._sync_vinyl_ambient()

    def show_gallery(self, rescan=True):
        app = self.app
        items = app._gallery_display_items()
        app._refresh_gallery_toolbar()
        app._render_grid(items)
        if not rescan or app._gallery_index is None:
            return
        idx = app._gallery_index
        seq, wall_dir = idx.bump(), app.wall_dir
        idx.start_scan(wall_dir, seq, lambda s, it, e, d=wall_dir: app._ui(
            lambda s=s, it=it, e=e, d=d: app._commit_gallery_scan(s, it, e, d)))

    def commit_gallery_scan(self, seq, scanned, err, scanned_dir=None):
        app = self.app
        idx = app._gallery_index
        if idx is None or seq != idx.current_seq():
            return
        if scanned_dir and app.wall_dir:
            try:
                if os.path.normcase(os.path.abspath(scanned_dir)) != os.path.normcase(os.path.abspath(app.wall_dir)):
                    return
            except Exception:
                return
        if app._tab != "gallery":
            return
        if err is not None:
            app.status_var.set(_trui(f"图库索引失败：{str(err)[:80]}", f'Archive index failed: {str(err)[:80]}'))
        app._refresh_gallery_toolbar()
        app._render_grid(app._gallery_display_items())

    def on_gallery_tag(self, tag):
        app = self.app
        self._gallery_tag = tag or ""
        app._gallery_tag = self._gallery_tag
        if app._tab == "gallery":
            app._refresh_gallery_toolbar()
            app._render_grid(app._gallery_display_items())

    def open_hidden_list(self):
        app = self.app
        open_hidden_dialog(app.root, _wp_gallery.hidden_entries(app.st), app._restore_hidden_sid)

    def restore_hidden_sid(self, sid):
        app = self.app
        prev_hidden = copy.deepcopy(app.st.get("hidden_sids"))
        if not _wp_gallery.unhide_sid(app.st, sid):
            return False
        if not app._save_ok():
            if prev_hidden is None:
                app.st.pop("hidden_sids", None)
            else:
                app.st["hidden_sids"] = prev_hidden
            app.status_var.set(app._settings_block_text(_trui("⚠ 恢复隐藏失败，设置未能保存", '⚠ Restore failed; settings were not saved')))
            return False
        app.status_var.set(_trui("已恢复隐藏的壁纸", 'Hidden wallpaper restored'))
        app._refresh_after_gallery_edit()
        return True

    def queue_pin_items(self, items):
        app = self.app
        stats = {"queued": 0, "already": 0, "deferred": 0, "rejected": 0}
        q = app._pin_queue
        for it in items or []:
            ok = app._enqueue_pin(it, quiet=True)
            reject = getattr(q, "last_reject", "") if q is not None else ""
            if ok:
                stats["queued"] += 1
            elif reject == "pending":
                stats["already"] += 1
            elif reject == "deferred":
                stats["deferred"] += 1
            else:
                stats["rejected"] += 1
        return stats

    def retry_offline_pins(self):
        app = self.app
        rows = _wp_library.favorite_items(app.st)
        needed = [it for it in rows if not it.get("_offline")]
        invalid = sum(bool(it.get("_invalid_offline")) for it in rows)
        if not needed:
            text = (_trui(f"有 {invalid} 张离线副本无法验证，请重新发现并收藏原图",
                         f"{invalid} offline copies need verification. Rediscover and favorite the originals.")
                    if invalid else _trui("收藏都已离线保存", 'All favorites saved offline'))
            app.status_var.set(text)
            return
        stats = app._queue_pin_items(needed)
        note = _wp_gallery.pin_batch_note(stats)
        if stats["deferred"] or stats["rejected"]:
            app.status_var.set(note)
            return
        app.status_var.set(note or _trui(f"正在重试离线保存 {stats['queued']} 张…", f"Retrying offline save for {stats['queued']} images…"))

    def enqueue_pin(self, item, quiet=False):
        app = self.app
        q = app._pin_queue
        if q is None:
            return False
        snap = _wp_gallery.item_snapshot(item)
        sid = str(snap.get("sid") or "")
        if not sid:
            return False
        ok = q.enqueue(snap, lambda ds, nm, er, cn, gn=None: app._ui(
            lambda: app._on_pin_done(ds, nm, er, cn, gn)))
        reject = getattr(q, "last_reject", "")
        if not quiet and not ok and reject in ("full", "deferred"):
            note = _wp_gallery.pin_batch_note({
                "deferred": 1 if reject == "deferred" else 0,
                "rejected": 1 if reject == "full" else 0,
            })
            app._set_status(note or _trui("离线保存队列已满，可稍后点「重试离线保存」", 'Offline queue full. Retry later.'))
        return ok

    def on_pin_done(self, sid, name, err, cancelled, gen=None):
        app = self.app
        q = app._pin_queue
        if gen is not None and q is not None and int(gen) != int(q.current_gen(sid)):
            return
        note = _trui(f"等补位 {q.deferred_count()} 张", f'Waiting for {q.deferred_count()} images') if (
            q is not None and hasattr(q, "deferred_count") and q.deferred_count()) else ""
        if cancelled or sid not in (app.st.get("favorites") or []):
            if note:
                app.status_var.set(note)
            return
        if err or not name:
            msg = _trui(f"未离线保存，可重试：{sid}", f'Not saved offline. Retry: {sid}')
            app.status_var.set(f"{msg}；{note}" if note else msg)
            app._refresh_gallery_toolbar()
            return
        prev_meta = copy.deepcopy(app.st.get("fav_meta"))
        saved_ok = True
        if _wp_gallery.apply_pin_result(app.st, sid, name):
            saved_ok = app._save_ok()
            if not saved_ok:
                if prev_meta is None:
                    app.st.pop("fav_meta", None)
                else:
                    app.st["fav_meta"] = prev_meta
                app.status_var.set(app._settings_block_text(_trui("⚠ 离线副本已写入，但设置保存失败", '⚠ Offline copy saved, but settings save failed')))
            else:
                app.status_var.set(_trui(f"收藏已离线保存；{note}", f'Favorite saved offline; {note}') if note else _trui("收藏已离线保存", 'Favorite saved offline'))
        app._refresh_gallery_toolbar()
        if saved_ok and app._tab == "gallery":
            app._render_grid(app._gallery_display_items())

    def edit_item_tags(self, item):
        app = self.app
        sid = str((item or {}).get("sid") or "")
        if not sid:
            return
        current = _wp_gallery.tags_for_item(app.st, item)
        open_tag_dialog(app.root, sid, current,
                        lambda s, tags, it=item: app._save_item_tags(s, tags, it))

    def save_item_tags(self, sid, tags, item=None):
        app = self.app
        prev = copy.deepcopy(app.st.get("item_tags"))
        if not _wp_gallery.set_item_tags(app.st, sid, tags):
            app.status_var.set(_trui("标签保存失败：条目无效", 'Tag save failed: invalid item'))
            return False
        if isinstance(item, dict):
            cur = app.st.get("item_tags")
            if isinstance(cur, dict):
                for key in _wp_gallery.identity_keys(item):
                    if key != sid:
                        cur.pop(key, None)
        if not app._save_ok():
            if prev is None:
                app.st.pop("item_tags", None)
            else:
                app.st["item_tags"] = prev
            app.status_var.set(app._settings_block_text(_trui("⚠ 标签未能保存", '⚠ Tags not saved')))
            return False
        app.status_var.set(_trui("已更新标签", 'Tags updated'))
        app._refresh_after_gallery_edit()
        return True

    def hide_item(self, item):
        app = self.app
        sid = str((item or {}).get("sid") or "")
        prev_hidden = copy.deepcopy(app.st.get("hidden_sids"))
        if not sid or not _wp_gallery.hide_sid(app.st, sid):
            return
        if not app._save_ok():
            if prev_hidden is None:
                app.st.pop("hidden_sids", None)
            else:
                app.st["hidden_sids"] = prev_hidden
            app.status_var.set(app._settings_block_text(_trui("⚠ 隐藏失败，设置未能保存", '⚠ Hide failed; settings not saved')))
            return
        app.status_var.set(_trui("已隐藏，可在图库「隐藏列表」恢复", 'Hidden. Restore from Hidden items.'))
        app._drop_item_from_current_view(sid)

    def drop_item_from_current_view(self, sid):
        app = self.app
        sid = str(sid or "")
        with app._data_lock:
            cur = [it for it in (app._last_items or []) if str(it.get("sid") or "") != sid]
        if app._tab == "gallery":
            app._refresh_gallery_toolbar()
            app._render_grid(app._gallery_display_items())
            return
        if app._tab == "mix":
            vis = app._visible_items(cur)
            app._render_grid(vis)
            try:
                app._sync_hero(vis)
            except Exception:
                pass

    def refresh_after_gallery_edit(self):
        app = self.app
        app._refresh_gallery_toolbar()
        if app._tab == "gallery":
            app._render_grid(app._gallery_display_items())
        elif app._tab == "mix":
            with app._data_lock:
                cur = list(app._last_items or [])
            app._render_grid(app._visible_items(cur))

    def toggle_fav(self, item):
        app = self.app
        sid = item["sid"]
        if not isinstance(app.st.get("favorites"), list):
            log(f"toggle_fav: favorites 类型非法（{type(app.st.get('favorites')).__name__}），已重置")
            app.st["favorites"] = []
        if not isinstance(app.st.get("fav_meta"), dict):
            app.st["fav_meta"] = {}
        favs = app.st["favorites"]
        related = _wp_gallery.related_favorite_sids(app.st, item)
        was_fav = bool(related)
        prev_favs, prev_meta = list(favs), copy.deepcopy(app.st.get("fav_meta"))
        if was_fav:
            for old in (related or ([sid] if sid in favs else [])):
                if old in favs:
                    favs.remove(old)
                app.st["fav_meta"].pop(old, None)
            added = False
        else:
            favs.append(sid)
            app.st["fav_meta"][sid] = {
                "label": item.get("label", sid), "author": item.get("author", ""),
                "thumb": item.get("thumb", ""), "full": item.get("full", ""),
                "thumb_fb": item.get("thumb_fb", ""),
                "w": item.get("w", 0), "h": item.get("h", 0), "at": time.time(),
                **verified_provenance(item),
            }
            added = True
        if not app._save_ok():
            app.st["favorites"] = prev_favs
            if prev_meta is None:
                app.st.pop("fav_meta", None)
            else:
                app.st["fav_meta"] = prev_meta
            item["_fav"] = was_fav
            if item.get("_card") is not None:
                try:
                    item["_card"].set_fav(was_fav)
                except Exception:
                    pass
            app._set_status(app._settings_block_text(
                _trui("⚠ 收藏未能保存，未开始离线备份", '⚠ Favorite not saved; offline backup not started') if added else _trui("⚠ 取消收藏未能保存", '⚠ Could not remove favorite')))
            return
        if added:
            app._enqueue_pin(item)
        else:
            try:
                q = app._pin_queue
                if q is not None:
                    for old in set(related or ()) | {sid}:
                        q.cancel(old)
            except Exception:
                pass
        item["_fav"] = added
        if item.get("_card") is not None:
            try:
                item["_card"].set_fav(added)
            except Exception:
                pass
        vctrl = app.__dict__.get("_vinyl_ctrl_inst") or app.__dict__.get("_vinyl_ctrl")
        if vctrl is None and not isinstance(getattr(type(app), "_vinyl_ctrl", None), property):
            vctrl = getattr(app, "_vinyl_ctrl", None)
        if vctrl is not None and hasattr(vctrl, "refresh_fav"):
            try:
                vctrl.refresh_fav()
            except Exception:
                pass
        if app._tab == "gallery":
            app._refresh_gallery_toolbar()
            app._render_grid(app._gallery_display_items())

    def is_item_favorited(self, item):
        try:
            return bool(_wp_gallery.related_favorite_sids(self.app.st, item))
        except Exception:
            return bool(item.get("_fav")) if isinstance(item, dict) else False

    def invalidate_gallery_after_apply(self):
        app = self.app
        idx = app._gallery_index
        if idx is not None:
            try:
                idx.invalidate(app.wall_dir)
            except Exception:
                pass

        def _rescan():
            if not app._quitting and app._tab == "gallery":
                try:
                    app._show_gallery(rescan=True)
                except Exception:
                    pass

        if threading.current_thread() is threading.main_thread():
            _rescan()
        else:
            app._ui(_rescan)
