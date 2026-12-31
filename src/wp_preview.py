# -*- coding: utf-8 -*-
"""光箱预览：独立 UI 模块，不反向导入 App。"""
import io
import os
import threading
import time
import tkinter as tk

from PIL import Image, ImageTk, ImageOps

from wp_const import CS, IS_WIN, atomic_write
from wp_i18n import format_item_caption, resolve_item_caption_async, t
from wp_caption_view import shared_caption
from wp_latest_jobs import LatestJobPool

_PREVIEW_JOBS = LatestJobPool(2, "wp-preview")
from wp_net import http_get as _default_http_get
from wp_net import RequestCancelled, log
from wp_interactive_image import check_cancelled, interactive_download, write_active, check_preview_pixels
from wp_sources import full_url, load_cached_thumb, _gc_preview_cache
from wp_provenance import verified_provenance
from wp_preview_cache import (classify_image_request, local_image_path, lightbox_cache_path,
                              legacy_preview_path, read_active, failure_cooling,
                              mark_preview_failure, clear_preview_failure)
from wp_util import current_win_scale, dyn_font
from wp_widgets import FlatButton


def _update_quality_label(label, caption, note, scale):
    """Only a degraded/temporary preview needs an extra line in the lightbox."""
    label.configure(text=note)
    if note and not label.winfo_manager():
        label.pack(anchor="w", pady=(int(3 * CS * min(scale, 1.15)), 0),
                   **({"before": caption} if caption is not None else {}))
    elif not note and label.winfo_manager():
        label.pack_forget()


def _decode_hi(data, max_w, max_h, *, orient=False):
    """Decode a bounded RGB preview without fully decoding oversized RGB JPEGs."""
    with Image.open(io.BytesIO(data)) as im:
        check_preview_pixels(im)
        if orient:
            # Apply EXIF orientation before computing the displayed aspect ratio.
            im.draft("RGB", (max(max_w, max_h), max(max_w, max_h)))
            hi = ImageOps.exif_transpose(im).convert("RGB")
            hi.thumbnail((max_w, max_h), Image.LANCZOS)
            return hi
        if im.format == "JPEG" and im.mode == "RGB":
            # thumbnail computes the target from the original size, then uses JPEG draft.
            im.thumbnail((max_w, max_h), Image.LANCZOS)
            return im.convert("RGB")
        im.load()
        hi = im.convert("RGB")
    hi.thumbnail((max_w, max_h), Image.LANCZOS)
    return hi


def _load_preview_image(item, url, max_w, max_h, event, download, publish):
    """Fetch/validate one selection. publish(image, status) may emit legacy then exact.
    No remote cache or transport is involved in local/missing-local requests.
    A decoded original response is an exact cache entry, irrespective of its resolution.
    """
    def emit(image, status):
        check_cancelled(event)
        publish(image, status)

    def read_image(path, *, orient=False):
        data = read_active(path, event)
        check_cancelled(event)
        image = _decode_hi(data, max_w, max_h, orient=True) if orient else _decode_hi(data, max_w, max_h)
        check_cancelled(event)
        return image

    check_cancelled(event)
    kind = classify_image_request(item, url)
    if kind in ("missing_local", "invalid_remote"):
        emit(None, "missing_local" if kind == "missing_local" else "fallback")
        return
    if kind == "local":
        try:
            emit(read_image(local_image_path(item, url), orient=True), "local")
        except RequestCancelled:
            raise
        except Exception:
            emit(None, "missing_local")
        return

    # Path validation may refuse unsafe sid/symlink caches; remote display still works
    # without touching either cache in that case.
    try:
        exact = lightbox_cache_path(item, url)
        legacy = legacy_preview_path(item, url)
    except (ValueError, OSError):
        exact, legacy = "", ""
    if exact:
        try:
            if os.path.isfile(exact):
                emit(read_image(exact), "exact")
                clear_preview_failure(exact)
                return
        except RequestCancelled:
            raise
        except Exception:
            pass  # one fresh request may repair a corrupt exact entry

    if legacy:
        try:
            if os.path.isfile(legacy):
                emit(read_image(legacy), "legacy")
        except RequestCancelled:
            raise
        except Exception:
            pass

    check_cancelled(event)
    if failure_cooling(exact):
        emit(None, "fallback")
        return
    try:
        data = interactive_download(download, _default_http_get, url, event, timeout=60)
        image = _decode_hi(data, max_w, max_h)
        check_cancelled(event)
    except RequestCancelled:
        raise
    except Exception as ex:
        check_cancelled(event)
        mark_preview_failure(exact)
        log(f"preview hi download fail: {ex}")
        emit(None, "fallback")
        return

    clear_preview_failure(exact)
    if exact:
        try:
            write_active(exact, data, event, writer=atomic_write)
            check_cancelled(event)
            _gc_preview_cache()
        except RequestCancelled:
            raise
        except OSError as ex:
            check_cancelled(event)
            log(f"preview write fail {ex}")
    emit(image, "source")


def _monitor_bounds_for(root, fallback_widget):
    """查询宿主窗口所在物理显示器几何 (x, y, w, h)，失败时回退主屏全屏尺寸。"""
    if IS_WIN and root is not None:
        try:
            import ctypes
            import ctypes.wintypes as wt

            class _MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                    ("rcWork", wt.RECT), ("dwFlags", wt.DWORD),
                ]

            rx, ry = int(root.winfo_rootx() or 0), int(root.winfo_rooty() or 0)
            rw, rh = int(root.winfo_width() or 0), int(root.winfo_height() or 0)
            px = rx + (rw // 2 if rw > 1 else 0)
            py = ry + (rh // 2 if rh > 1 else 0)
            u32 = ctypes.windll.user32
            u32.MonitorFromPoint.restype = wt.HMONITOR
            u32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
            hmon = u32.MonitorFromPoint(wt.POINT(px, py), 2)
            if hmon:
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                u32.GetMonitorInfoW.restype = wt.BOOL
                u32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITORINFO)]
                if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcMonitor
                    mw, mh = int(r.right - r.left), int(r.bottom - r.top)
                    if mw > 0 and mh > 0:
                        return (int(r.left), int(r.top), mw, mh)
        except Exception:
            pass
    return (0, 0, fallback_widget.winfo_screenwidth(), fallback_widget.winfo_screenheight())


class PreviewHost:
    """光箱宿主：仅暴露窗口与回调。"""

    def __init__(self, *, root, card_w, card_h, get_open, set_open,
                 data_lock, get_last_items, set_nav_items, get_nav_items,
                 apply_now, toggle_fav, ui, is_fav=None):
        self.root = root
        self.card_w = card_w
        self.card_h = card_h
        self._get_open = get_open
        self._set_open = set_open
        self._data_lock = data_lock
        self._get_last_items = get_last_items
        self._set_nav_items = set_nav_items
        self._get_nav_items = get_nav_items
        self.apply_now = apply_now
        self.toggle_fav = toggle_fav
        self._ui = ui
        self.is_fav = is_fav

    @property
    def _lb_open(self):
        return self._get_open()

    @_lb_open.setter
    def _lb_open(self, value):
        self._set_open(bool(value))

    @property
    def _last_items(self):
        return self._get_last_items()

    @property
    def _lb_nav_items(self):
        return self._get_nav_items()

    @_lb_nav_items.setter
    def _lb_nav_items(self, value):
        self._set_nav_items(value)


def open_preview(host, item, download=None):
    if download is None:
        download = _default_http_get
    if host._lb_open:
        return
    host._lb_open = True
    lbl = item.get("_lbl")
    try:
        sx, sy = lbl.winfo_rootx(), lbl.winfo_rooty()
        sw, sh = max(lbl.winfo_width(), 40), max(lbl.winfo_height(), 24)
    except Exception:
        sx, sy, sw, sh = 120, 120, host.card_w, host.card_h
    lb = None
    try:
        lb = tk.Toplevel(host.root)
        lb.configure(bg="#000000")
        lb.overrideredirect(True)
        mx, my, cw, chh = _monitor_bounds_for(host.root, lb)
        lb.geometry(f"{cw}x{chh}+{mx}+{my}")
        try:
            lb.attributes("-topmost", True)
            lb.attributes("-alpha", 0.15)
        except tk.TclError:
            pass
        cv = tk.Canvas(lb, width=cw, height=chh, bg="#000000",
                       highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        lb.focus_force()
    except Exception:
        if lb is not None:
            try:
                lb.destroy()
            except tk.TclError:
                pass
        host._lb_open = False
        raise
    start_cx, start_cy = sx - mx + sw / 2, sy - my + sh / 2

    preview_owner = object()
    state = {
        "img": None, "ph": None, "buf_img": None, "img_item": None, "prev_box": None,
        "anim": False, "closing": False, "destroyed": False, "opened": False, "cleaned": False,
        "bar": None, "bar_item": None, "caption_lbl": None, "quality_lbl": None, "anim_after_id": None,
        "item": item, "idx": None, "nav_gen": 0, "cancel_event": threading.Event(),
        "loading": None, "failed": False, "wheel_ts": -1.0, "quality_note": "",
    }
    tw, th = int(cw * 0.76), int(chh * 0.68)
    img_cy = chh * 0.465
    buf_w = min(cw, max(tw, sw, 40))
    buf_h = min(chh, max(th, sh, 24))

    loading = cv.create_text(cw // 2, chh // 2, text=t("加载中…", "Loading…"), fill="#8a8a8e",
                             font=dyn_font(15))
    state["loading"] = loading

    def ease_out(t):
        return 1 - (1 - t) ** 3

    def fit_size(img):
        iw, ih = img.size
        s = min(tw / iw, th / ih)
        return max(int(iw * s), 40), max(int(ih * s), 24)

    def _clear_strip(buf_img, box):
        x0, y0, x1, y1 = box
        if x1 > x0 and y1 > y0:
            buf_img.paste((0, 0, 0), box=box)

    def _blit_image(pil_img, cx, cy):
        """全程复用单张固定黑底缓冲与 PhotoImage，局部擦黑旧框残边后居中贴图。"""
        if state["destroyed"]:
            return
        if pil_img.width > buf_w or pil_img.height > buf_h:
            nw = min(pil_img.width, buf_w)
            nh = min(pil_img.height, buf_h)
            pil_img = pil_img.resize((nw, nh), Image.BILINEAR)
        w, h = pil_img.size
        x0 = (buf_w - w) // 2
        y0 = (buf_h - h) // 2
        box = (x0, y0, x0 + w, y0 + h)
        ph = state["ph"]
        buf_img = state["buf_img"]
        img_item = state["img_item"]
        try:
            if ph is None or buf_img is None or img_item is None:
                buf_img = Image.new("RGB", (buf_w, buf_h), (0, 0, 0))
                ph = ImageTk.PhotoImage(buf_img)
                state["buf_img"] = buf_img
                state["ph"] = ph
                img_item = cv.create_image(
                    cx, cy, image=ph, anchor="center", tags="img")
                state["img_item"] = img_item
                state["prev_box"] = None
            prev = state["prev_box"]
            if prev is not None:
                px0, py0, px1, py1 = prev
                nx0, ny0, nx1, ny1 = box
                if py0 < ny0:
                    _clear_strip(buf_img, (px0, py0, px1, min(py1, ny0)))
                if py1 > ny1:
                    _clear_strip(buf_img, (px0, max(py0, ny1), px1, py1))
                my0, my1 = max(py0, ny0), min(py1, ny1)
                if my1 > my0:
                    if px0 < nx0:
                        _clear_strip(buf_img, (px0, my0, min(px1, nx0), my1))
                    if px1 > nx1:
                        _clear_strip(buf_img, (max(px0, nx1), my0, px1, my1))
            buf_img.paste(pil_img, box=box)
            ph.paste(buf_img)
            state["prev_box"] = box
            cv.coords(img_item, cx, cy)
        except tk.TclError:
            pass

    def draw(img, cx, cy, w, h):
        _blit_image(img.resize((w, h), Image.LANCZOS), cx, cy)

    _base_cache = {"key": None, "img": None}

    def draw_anim(img, cx, cy, w, h, fw, fh):
        key = (fw, fh, id(img))
        if _base_cache["key"] != key:
            iw, ih = img.size
            s = min(fw / iw, fh / ih)
            _base_cache["img"] = img.resize((max(1, int(iw * s)),
                                             max(1, int(ih * s))), Image.BILINEAR)
            _base_cache["key"] = key
        b = _base_cache["img"]
        bw, bh = b.size
        cw_, ch_ = max(1, round(bw * w / fw)), max(1, round(bh * h / fh))
        x0, y0 = (bw - cw_) // 2, (bh - ch_) // 2
        _blit_image(b.crop((x0, y0, x0 + cw_, y0 + ch_)), cx, cy)

    def animate(fw, fh, forward, on_done):
        state["anim"] = True
        t0 = time.time()
        DUR = 0.28
        if forward:
            s0 = (sw, sh, start_cx, start_cy)
            s1 = (fw, fh, cw / 2, img_cy)
        else:
            s1 = (sw, sh, start_cx, start_cy)
            s0 = (fw, fh, cw / 2, img_cy)

        def tick():
            if state["destroyed"] or state["img"] is None:
                state["anim_after_id"] = None
                state["anim"] = False
                return
            t = min(1.0, (time.time() - t0) / DUR)
            e = ease_out(t)
            w = int(s0[0] + (s1[0] - s0[0]) * e)
            h = int(s0[1] + (s1[1] - s0[1]) * e)
            cx = s0[2] + (s1[2] - s0[2]) * e
            cy = s0[3] + (s1[3] - s0[3]) * e
            draw_anim(state["img"], cx, cy, w, h, fw, fh)
            try:
                lb.attributes("-alpha", max(0.15, min(1.0, e if forward else 1 - t)))
            except tk.TclError:
                pass
            if t < 1.0:
                try:
                    state["anim_after_id"] = lb.after(16, tick)
                except tk.TclError:
                    state["anim_after_id"] = None
                    state["anim"] = False
            else:
                state["anim_after_id"] = None
                state["anim"] = False
                if on_done:
                    on_done()
        tick()

    def _clear_bar():
        state["caption_lbl"] = None
        state["quality_lbl"] = None
        if state["bar_item"] is not None:
            try:
                cv.delete(state["bar_item"])
            except tk.TclError:
                pass
            state["bar_item"] = None
        if state["bar"]:
            try:
                state["bar"].destroy()
            except tk.TclError:
                pass
            state["bar"] = None

    def _cleanup():
        """幂等清理灯箱状态、定时动画、显存缓冲与翻片列表引用。"""
        if state["cleaned"]:
            return
        state["cleaned"] = True
        state["cancel_event"].set()
        _PREVIEW_JOBS.cancel(preview_owner)
        state["closing"] = True
        state["destroyed"] = True
        aid = state["anim_after_id"]
        state["anim_after_id"] = None
        state["anim"] = False
        if aid is not None:
            try:
                lb.after_cancel(aid)
            except tk.TclError:
                pass
        _clear_bar()
        host._lb_open = False
        try:
            host._lb_nav_items = []
        except Exception:
            pass
        state["img"] = state["ph"] = state["buf_img"] = None
        state["img_item"] = None
        state["prev_box"] = None
        _base_cache["key"] = None
        _base_cache["img"] = None

    lb.bind(
        "<Destroy>",
        lambda _e: (
            str(_e.widget) == str(lb)
            and (setattr(host, "_lb_open", False), _cleanup())
        ),
    )

    def close_lb():
        if state["closing"]:
            return
        state["closing"] = True
        state["cancel_event"].set()
        _PREVIEW_JOBS.cancel(preview_owner)
        was_animating = state["anim"]
        if state["anim_after_id"] is not None:
            try:
                lb.after_cancel(state["anim_after_id"])
            except tk.TclError:
                pass
            state["anim_after_id"] = None
            state["anim"] = False
        _clear_bar()
        fw, fh = fit_size(state["img"]) if state["img"] else (sw, sh)

        def destroy():
            _cleanup()
            try:
                lb.destroy()
            except tk.TclError:
                pass

        if state["img"] is not None and not was_animating:
            animate(fw, fh, forward=False, on_done=destroy)
        else:
            destroy()

    def _reposition_bar():
        """按底栏实测高度定位到图底与屏底安全区，保证不越屏底且不压图。"""
        bar_w = state.get("bar")
        bar_id = state.get("bar_item")
        if bar_w is None or bar_id is None or state["destroyed"]:
            return
        try:
            bar_w.update_idletasks()
            bh = max(1, int(bar_w.winfo_reqheight()))
            img_bot = int(img_cy + th / 2)
            gap_top = img_bot + max(6, int(6 * CS))
            bot_pad = max(10, int(14 * CS))
            y_center = (gap_top + (chh - bot_pad)) // 2
            y_center = min(y_center, chh - bot_pad - bh // 2)
            y_center = max(y_center, gap_top + bh // 2)
            if y_center + bh // 2 > chh - 4:
                y_center = max(bh // 2, chh - 4 - bh // 2)
            cv.coords(bar_id, cw // 2, y_center)
        except tk.TclError:
            pass

    def show_bar():
        cur = state["item"]
        sc = current_win_scale()
        sc_pad = min(sc, 1.15)
        bar = tk.Frame(lb, bg="#141414", padx=int(20 * CS * sc_pad), pady=int(10 * CS * sc_pad),
                       highlightthickness=1, highlightbackground="#2a2a2c")

        # 左侧高定排印：标题 + 作者与分辨率副标 + 1-2 行作品导览短语
        meta = tk.Frame(bar, bg="#141414")
        meta.pack(side="left", padx=(0, int(24 * CS * sc_pad)))
        title = str(cur.get("label") or cur.get("sid") or "")[:44]
        tk.Label(meta, text=title, bg="#141414", fg="#F2F0EB",
                 font=dyn_font(16), anchor="w").pack(anchor="w")
        sub_parts = []
        author = str(cur.get("author") or "").strip()
        if author:
            sub_parts.append(author)
        iw, ih = cur.get("w") or 0, cur.get("h") or 0
        if iw and ih:
            sub_parts.append(f"{iw} × {ih}")
        license_name = verified_provenance(cur).get("license_name")
        if license_name:
            sub_parts.append(license_name)
        sub_txt = "  ·  ".join(sub_parts) or str(cur.get("sid") or "")
        tk.Label(meta, text=sub_txt, bg="#141414", fg="#8E8C88",
                 font=dyn_font(13), anchor="w").pack(anchor="w", pady=(int(2 * CS * sc_pad), 0))
        quality_lbl = tk.Label(meta, text=state["quality_note"], bg="#141414", fg="#B0A99F",
                               font=dyn_font(11), anchor="w")
        state["quality_lbl"] = quality_lbl
        cap_txt = shared_caption(host, cur, max_chars=110) or format_item_caption(cur, max_chars=110)
        cap_wrap = max(int(240 * CS), min(int(cw * 0.42), int(580 * CS)))
        cap_lbl = tk.Label(
            meta, text=cap_txt, bg="#141414", fg="#A8A59E",
            font=dyn_font(12), anchor="w", justify="left", wraplength=cap_wrap)
        cap_lbl.pack(anchor="w", pady=(int(4 * CS * sc_pad), 0))
        state["caption_lbl"] = cap_lbl
        _update_quality_label(quality_lbl, cap_lbl, state["quality_note"], sc)
        bar_gen = state["nav_gen"]

        def _on_cap_ready(new_txt, g=bar_gen, lbl_w=cap_lbl):
            if not new_txt or state["closing"] or state["destroyed"] or g != state["nav_gen"]:
                return
            def _apply_cap():
                if state["closing"] or state["destroyed"] or g != state["nav_gen"]:
                    return
                if state.get("caption_lbl") is not lbl_w:
                    return
                try:
                    if lbl_w.winfo_exists():
                        lbl_w.configure(text=new_txt)
                        _reposition_bar()
                except tk.TclError:
                    pass
            def _schedule():
                if state["closing"] or state["destroyed"] or g != state["nav_gen"]:
                    return
                try:
                    lb.after(0, _apply_cap)
                except tk.TclError:
                    pass
            host._ui(_schedule)

        resolve_item_caption_async(cur, _on_cap_ready, max_chars=110)

        # 右侧三枚精致动作钮
        actions = tk.Frame(bar, bg="#141414")
        actions.pack(side="right")

        def _is_favored(it):
            fav_fn = getattr(host, "is_fav", None)
            if callable(fav_fn):
                try:
                    return bool(fav_fn(it))
                except Exception:
                    return bool(it.get("_fav"))
            return bool(it.get("_fav"))

        fav_btn_ref = [None]

        def _on_fav():
            host.toggle_fav(state["item"])
            btn = fav_btn_ref[0]
            if btn is not None:
                try:
                    now_fav = _is_favored(state["item"])
                    btn.configure(text=(t("♥ 已珍藏", "♥ Favorited")
                                        if now_fav else t("♡ 收藏", "♡ Favorite")))
                except tk.TclError:
                    pass

        fav_txt = (t("♥ 已珍藏", "♥ Favorited")
                   if _is_favored(cur) else t("♡ 收藏", "♡ Favorite"))
        btn_py = max(5, int(6 * CS * sc_pad))
        fav_btn = FlatButton(
            actions, text=fav_txt, command=_on_fav,
            bg="#222225", fg="#F2F0EB", hover_bg="#323236",
            hover_fg="#FFFFFF", font=dyn_font(13),
            padx=max(10, int(14 * CS * sc_pad)), pady=btn_py)
        fav_btn.pack(side="left")
        fav_btn_ref[0] = fav_btn

        FlatButton(
            actions, text=t("设为桌面壁纸", "Set as Wallpaper"),
            command=lambda: (host.apply_now(state["item"]), close_lb()),
            bg="#F2F0EB", fg="#141414", hover_bg="#FFFFFF",
            hover_fg="#141414", font=dyn_font(13),
            padx=max(12, int(16 * CS * sc_pad)), pady=btn_py).pack(
            side="left", padx=(int(10 * CS * sc_pad), 0))

        FlatButton(
            actions, text=t("关闭", "Close"), command=close_lb,
            bg="#1c1c1f", fg="#8E8C88", hover_bg="#2a2a2e",
            hover_fg="#F2F0EB", font=dyn_font(13),
            padx=max(10, int(12 * CS * sc_pad)), pady=btn_py).pack(
            side="left", padx=(int(10 * CS * sc_pad), 0))

        state["bar"] = bar
        state["bar_item"] = cv.create_window(
            cw // 2, chh - int(58 * CS * sc_pad), window=bar)
        _reposition_bar()

    def _upgrade(img, fw, fh):
        """动画结束后按最新图像重算适配尺寸并精绘终帧。"""
        if state["closing"]:
            return
        img = state["img"] or img
        fw, fh = fit_size(img)
        draw(img, cw / 2, img_cy, fw, fh)

    def on_ready(animate_open=True):
        img = state["img"]
        if state["closing"] or state["destroyed"] or img is None:
            return
        if state["loading"] is not None:
            try:
                cv.delete(state["loading"])
            except tk.TclError:
                pass
            state["loading"] = None
        fw, fh = fit_size(img)
        was_opened = state["opened"]
        state["opened"] = True
        if animate_open:
            animate(fw, fh, forward=True,
                    on_done=lambda: (show_bar(), _upgrade(img, fw, fh)))
            return
        state["anim"] = False
        _clear_bar()
        draw(img, cw / 2, img_cy, fw, fh)
        if not was_opened:
            try:
                lb.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
        show_bar()

    max_w = max(1920, min(int(cw), 3840))
    max_h = max(1200, min(int(chh), 2400))
    state["hi_url"] = full_url(item, max_w, max_h)

    def _try_local():
        """Only a selected remote image may use its remote thumbnail as a placeholder."""
        cur = state["item"]
        try:
            if classify_image_request(cur, state["hi_url"]) != "remote":
                return None
            data = load_cached_thumb(cur["sid"])
            if data:
                with Image.open(io.BytesIO(data)) as im:
                    check_preview_pixels(im, 2_000_000)
                    return im.convert("RGB")
        except Exception:
            pass
        return None

    def set_quality(note):
        state["quality_note"] = note
        lbl = state.get("quality_lbl")
        if lbl is not None:
            try:
                if lbl.winfo_exists():
                    _update_quality_label(lbl, state.get("caption_lbl"), note, current_win_scale())
                    _reposition_bar()
            except tk.TclError:
                pass

    def hi_ready(gen, hi, status):
        if state["closing"] or state["destroyed"] or gen != state["nav_gen"]:
            return
        if status in ("fallback", "missing_local"):
            if state["img"] is not None:
                set_quality(t("暂用缓存或缩略图 · 高清未取得", "Using available preview · high resolution unavailable"))
                return
            try:
                loading_id = state.get("loading")
                if loading_id is not None:
                    state["failed"] = True
                    cv.itemconfigure(loading_id, text=(
                        t("加载失败：本地文件不存在或无法读取\n（按 Esc 或点击关闭）",
                          "Load failed: local file missing or unreadable\n(Press Esc or click to close)")
                        if status == "missing_local" else
                        t("加载失败：高清未取得，请稍后再试\n（按 Esc 或点击关闭）",
                          "Load failed: source image unavailable. Try again later.\n(Press Esc or click to close)")))
            except tk.TclError:
                pass
            return
        if hi is None:
            return
        try:
            if status == "legacy":
                set_quality(t("暂用缓存 · 正在取得图源图片", "Cached preview · fetching source image"))
            else:
                # Source/local successes already have source metadata dimensions
                # above. Render-target dimensions are not the original image size.
                set_quality("")
            if state["img"] is None:
                state["img"] = hi
                on_ready(animate_open=not state["opened"])
                return
            state["img"] = hi
            fw, fh = fit_size(hi)
            if not state["anim"]:
                draw(hi, cw / 2, img_cy, fw, fh)
        except Exception as ex:
            log(f"preview hi swap fail: {ex}")

    def work(gen, loading_id, cur, cancel_event):
        def stale():
            return (cancel_event.is_set() or state["closing"] or state["destroyed"]
                    or gen != state["nav_gen"])

        def publish(image, status):
            if not stale():
                host._ui(lambda g=gen, im=image, st=status: hi_ready(g, im, st) if not stale() else None)

        if stale():
            return
        try:
            cur_url = full_url(cur, max_w, max_h)
            _load_preview_image(cur, cur_url, max_w, max_h, cancel_event, download, publish)
        except RequestCancelled:
            return
        except Exception as ex:
            if not stale():
                log(f"preview hi download fail: {ex}")
                publish(None, "fallback")

    def nav_to(idx):
        items = host._lb_nav_items or []
        if not items or state["closing"] or state["anim"]:
            return
        idx = max(0, min(len(items) - 1, idx))
        if idx == state["idx"]:
            return
        state["cancel_event"].set()
        _PREVIEW_JOBS.cancel(preview_owner)
        state["cancel_event"] = threading.Event()
        it = items[idx]
        state["item"] = it
        state["idx"] = idx
        state["img"] = None
        state["quality_note"] = ""
        _base_cache["key"] = None
        state["anim"] = False
        state["failed"] = False
        _clear_bar()
        if state["loading"] is not None:
            try:
                cv.delete(state["loading"])
            except tk.TclError:
                pass
            state["loading"] = None
        if state["ph"] is not None and state["buf_img"] is not None and state["prev_box"] is not None:
            try:
                _clear_strip(state["buf_img"], state["prev_box"])
                state["ph"].paste(state["buf_img"])
            except tk.TclError:
                pass
            state["prev_box"] = None
        try:
            new_loading = cv.create_text(cw // 2, chh // 2, text=t("加载中…", "Loading…"),
                                         fill="#8a8a8e", font=dyn_font(15))
        except tk.TclError:
            return
        state["loading"] = new_loading
        state["hi_url"] = full_url(it, max_w, max_h)
        state["nav_gen"] += 1
        cur_gen = state["nav_gen"]
        local = _try_local()
        if local is not None:
            state["img"] = local
            set_quality(t("缩略预览 · 正在取得图源图片", "Thumbnail preview · fetching source image"))
            on_ready(animate_open=False)
        else:
            was_opened = state["opened"]
            state["opened"] = True
            if not was_opened:
                try:
                    lb.attributes("-alpha", 1.0)
                except tk.TclError:
                    pass
        _PREVIEW_JOBS.submit(preview_owner, work, cur_gen, new_loading, dict(state["item"]),
                             state["cancel_event"])

    def lb_go(d):
        if state["idx"] is None:
            return
        nav_to(state["idx"] + d)

    with host._data_lock:
        last = list(host._last_items) if host._last_items else []
    state["idx"] = next((i for i, x in enumerate(last) if x["sid"] == item["sid"]), None)
    host._lb_nav_items = last

    local = _try_local()
    if local is not None:
        state["img"] = local
        set_quality(t("缩略预览 · 正在取得图源图片", "Thumbnail preview · fetching source image"))
        on_ready(animate_open=True)
    else:
        # A real loading state must be readable without an initial thumbnail.
        state["opened"] = True
        try:
            lb.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
    _PREVIEW_JOBS.submit(preview_owner, work, state["nav_gen"], loading, dict(state["item"]),
                         state["cancel_event"])

    def _on_lb_click(e):
        if state["anim"]:
            return
        if state.get("failed"):
            close_lb()
            return
        if state["img"] is None:
            return  # waiting is not an error; Esc remains available
        if state["idx"] is None:
            close_lb()
            return
        if e.x < cw / 3:
            lb_go(-1)
        elif e.x > cw * 2 / 3:
            lb_go(1)
        else:
            close_lb()

    def _on_lb_wheel(e):
        """灯箱 120ms 节流滚轮翻上/下一张，阻止冒泡至底层画廊。"""
        if state["closing"] or state["anim"] or state["destroyed"]:
            return "break"
        delta = getattr(e, "delta", 0) or 0
        if delta == 0:
            return "break"
        now = time.monotonic()
        if now - state["wheel_ts"] < 0.12:
            return "break"
        state["wheel_ts"] = now
        lb_go(1 if delta < 0 else -1)
        return "break"

    def _on_lb_esc(_e=None):
        close_lb()
        return "break"

    def _on_lb_left(_e=None):
        lb_go(-1)
        return "break"

    def _on_lb_right(_e=None):
        lb_go(1)
        return "break"

    cv.bind("<Button-1>", _on_lb_click)
    lb.bind("<Escape>", _on_lb_esc)
    lb.bind("<Left>", _on_lb_left)
    lb.bind("<Right>", _on_lb_right)
    lb.bind("<MouseWheel>", _on_lb_wheel)
