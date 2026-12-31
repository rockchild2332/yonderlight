# -*- coding: utf-8 -*-
"""共享作品短语标签，保护切换画作、语言及销毁后的异步回调。"""
import tkinter as tk
from collections import OrderedDict
from wp_const import CS
from wp_i18n import current_lang, format_item_caption, resolve_item_caption_async, clean_item_desc
from wp_artwork_mood import artwork_mood_caption
from wp_caption_source import photo_token, request_photo_phrase, cancel_pending, clean_phrase
from wp_theme import current_palette
from wp_util import dyn_font


# The stage may already have acquired a verified source description or local
# color mood. Reuse that text across themes without extra fetches on grid hover.
# UI-thread only, never written to disk or sent to a provider.
def _recent_text(app):
    cache = getattr(app, "_recent_artwork_captions", None)
    if cache is None:
        app._recent_artwork_captions = cache = OrderedDict()
    return cache


def _caption_key(item, lang):
    source = tuple(str(item.get(k) or "") for k in
                   ("full", "thumb", "local_path", "_local_sid", "_offline", "_src"))
    metadata = tuple(str(item.get(k) or "") for k in ("desc", "label", "author", "cr"))
    return (str(item.get("sid") or ""), lang, *metadata, source, photo_token(item))


def _remember_caption(app, key, text, *, is_source=False):
    if not text:
        return
    cache = _recent_text(app)
    previous = cache.get(key)
    if previous and previous[0] and not is_source:
        return
    cache[key] = (is_source, text)
    cache.move_to_end(key)
    while len(cache) > 96:
        cache.popitem(last=False)


def shared_caption(app, item, *, lang=None, max_chars=108):
    if not item or clean_item_desc(item):
        return ""
    key = _caption_key(item, lang or current_lang())
    _, value = _recent_text(app).get(key, (False, ""))
    return value if len(value) <= max_chars else value[:max_chars-1].rstrip() + "…"


class CaptionLine:
    def __init__(self, app, parent, *, max_chars=90, wraplength=0, lines=1, artwork_mood=False):
        self.app, self.max_chars = app, max_chars
        self._gen, self._key = 0, None
        self._disposed = False
        self._artwork_mood = artwork_mood
        self._mood_key = self._source_key = None
        self._page_timer = self._waiting_for_map = None
        self._loading_key = self._layout = None
        pal = current_palette()
        self.label = tk.Label(parent, text="", bg=pal.win_bg, fg=pal.muted,
                              font=dyn_font(13), anchor="center" if artwork_mood else "w",
                              justify="center" if artwork_mood else "left",
                              wraplength=wraplength, height=0 if artwork_mood else lines)

        self.label.bind("<Destroy>", self._on_destroy, add="+")
        if artwork_mood:
            self.label.bind("<Map>", self._resume_visible, add="+")

    def _on_destroy(self, event):
        if event.widget is self.label:
            self.dispose()

    def _cancel_source(self):
        self._waiting_for_map = None
        cancel_pending(self)
        timer, self._page_timer = self._page_timer, None
        if timer is not None:
            try:
                self.label.after_cancel(timer)
            except tk.TclError:
                pass

    def dispose(self):
        """Cancel the pending fetch, suppress any active fetch/translation callback."""
        if self._disposed:
            return
        self._disposed = True
        self._gen += 1
        self._key = self._source_key = self._mood_key = self._loading_key = self._layout = None
        self._cancel_source()


    def _resume_visible(self, event=None):
        if self._disposed or self._waiting_for_map is None or self._page_timer is not None:
            return
        try:
            if self.label.winfo_exists():
                self._page_timer = self.label.after(450, self._waiting_for_map)
        except tk.TclError:
            self.dispose()

    @staticmethod
    def _key_for(item, lang):
        return _caption_key(item, lang)

    def _render_text(self, text):
        self.label.configure(text=text)
        layout = getattr(self, "_layout", None)
        if layout is not None:
            self.place_below(*layout)

    def set_item(self, item):
        if self._disposed:
            return
        lang = current_lang()
        key = self._key_for(item or {}, lang)
        if item and key == self._key:
            return
        self._key = key if item else None
        self._mood_key = self._source_key = self._loading_key = None
        if self._artwork_mood:
            self._cancel_source()
        self._gen += 1
        gen = self._gen
        caption_item = item
        if self._artwork_mood and item and key[-1] and not clean_item_desc(item):
            # Some short API descriptions are also used verbatim as the card title.
            if clean_phrase(item.get("desc")) and item["desc"].strip() == str(item.get("label") or "").strip():
                caption_item = dict(item, label="")
        if clean_item_desc(caption_item):
            self._source_key = key
        try:
            if not self.label.winfo_exists():
                return
            known = shared_caption(self.app, item, lang=lang, max_chars=self.max_chars) if item else ""
            if known and _recent_text(self.app).get(key, (False, ""))[0]:
                self._source_key = key
            if item and self._artwork_mood and not clean_item_desc(caption_item) and not known:
                self._loading_key = key
                text = "Let the image's light unfold…" if lang == "en" else "静候画面，光影正在展开…"
            else:
                text = known or (format_item_caption(caption_item, lang=lang, max_chars=self.max_chars) if item else "")
            self._render_text(text)
        except tk.TclError:
            return
        if not item:
            return

        def on_ready(text):
            if self._disposed or gen != self._gen:
                return
            def apply():
                if self._disposed or gen != self._gen or current_lang() != lang:
                    return
                try:
                    if self.label.winfo_exists():
                        if self._source_key == key:
                            _remember_caption(self.app, key, text, is_source=True)
                        self._render_text(text)
                except tk.TclError:
                    pass
            self.app._ui(apply)

        if self._artwork_mood and key[-1] and not clean_item_desc(caption_item):
            # Fetch only after a stable, visible selection; never stall painting the artwork.
            def found(phrase):
                if self._disposed or self._gen != gen:
                    return
                def show_source():
                    if (self._disposed or self._gen != gen or current_lang() != lang or self._key != key):
                        return
                    try:
                        if not self.label.winfo_exists():
                            return
                        enriched = {"sid": key[0], "desc": phrase}
                        if not clean_item_desc(enriched):
                            return
                        text = format_item_caption(enriched, lang=lang, max_chars=self.max_chars)
                        _remember_caption(self.app, key, text, is_source=True)
                        self._source_key, self._loading_key = key, None
                        self._render_text(text)
                        resolve_item_caption_async(enriched, on_ready, lang=lang, max_chars=self.max_chars)
                    except tk.TclError:
                        pass
                self.app._ui(show_source)
            def start():
                if self._disposed or self._gen != gen:
                    return
                self._page_timer = None
                try:
                    if self.label.winfo_exists() and self.label.winfo_viewable():
                        self._waiting_for_map = None
                        request_photo_phrase(key[-1], self, found)
                except tk.TclError:
                    self.dispose()
            self._waiting_for_map = start
            try:
                self._page_timer = self.label.after(450, start)
            except tk.TclError:
                self.dispose()
        else:
            resolve_item_caption_async(caption_item, on_ready, lang=lang, max_chars=self.max_chars)

    def set_artwork(self, item, image):
        """No fabricated subject: generate a stable mood line from real image colors."""
        if self._disposed or not self._artwork_mood or not item or image is None or clean_item_desc(item):
            return
        lang = current_lang()
        key = self._key_for(item, lang)
        if key != self._key or key == self._mood_key or key == self._source_key:
            return
        try:
            if self.label.winfo_exists():
                text = artwork_mood_caption(image, key[0], lang)
                _remember_caption(self.app, key, text)
                self._mood_key, self._loading_key = key, None
                self._render_text(text)
        except (tk.TclError, ValueError, OSError):
            self.mark_unavailable(item)

    def mark_unavailable(self, item):
        """End only this selection's loading prompt; retain genuine source text."""
        if self._disposed or not item:
            return
        key = self._key_for(item, current_lang())
        if key != self._key:
            return
        if key != getattr(self, "_loading_key", None) and key == self._source_key:
            return
        try:
            # No color mood on an absent artwork; remove any old remembered line.
            _recent_text(self.app).pop(key, None)
            self._loading_key = self._mood_key = None
            if self.label.winfo_exists():
                self._render_text("")
        except tk.TclError:
            pass

    def place_below(self, canvas, spacer, image_size):
        """Position a reserved caption footer immediately beneath actual artwork bounds."""
        if self._disposed:
            return
        self._layout = canvas, spacer, image_size
        try:
            w, h = canvas.winfo_width(), canvas.winfo_height()
            if w < 40 or h < 40:
                return
            _, ih = image_size
            gap = max(6, int(8 * CS))
            # Width follows the column, never the height-dependent fitted picture.
            # Thus a changed wrap height cannot recursively change its own width.
            width = w
            wrap = max(36, width-8)
            if int(self.label.cget("wraplength")) != wrap:
                self.label.configure(wraplength=wrap)
            height = self.label.winfo_reqheight()
            reserved = height+gap+2
            if int(spacer.cget("height")) != reserved:
                spacer.configure(height=reserved)
            y = canvas.winfo_y() + (h+min(h,int(ih)))//2 + gap
            y = min(y, max(0,canvas.master.winfo_height()-height))
            self.label.place(x=canvas.winfo_x()+w//2, y=y, width=width, anchor="n")
            self.label.lift()
        except tk.TclError:
            pass


def attach_parchment_caption(host):
    pal = current_palette()
    bar = tk.Frame(host.gallery, bg=pal.win_bg)
    tk.Label(bar, text="●", font=dyn_font(9), fg=pal.brass, bg=pal.win_bg).pack(side="left", padx=(0, int(6 * CS)))
    cap = CaptionLine(host, bar, max_chars=88)
    cap.label.pack(side="left", fill="x", expand=True)
    host._parchment_caption_bar = bar
    host._parchment_caption_lbl = cap.label
    host._set_parchment_caption = cap.set_item
    return bar
