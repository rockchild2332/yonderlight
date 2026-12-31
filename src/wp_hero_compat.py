# -*- coding: utf-8 -*-
"""旧横幅接口兼容层，无图片加载。"""
import tkinter as tk

def _quiet(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None

class HeroController:
    """精选横幅零网络、零 PIL 轻量兼容桩（保留历史接口与 timer 句柄维护）。"""

    HERO_DWELL = 7000

    def __init__(self, app):
        self.app, self._hero_pool, self._hero_idx, self._hero_job = app, [], 0, None

    def reset_canvas_state(self):
        self.timer_pause()
        self._hero_pool, self._hero_idx = [], 0

    def draw_hero(self): pass
    def hero_click(self, _e=None): pass
    def hero_cta(self, _on): pass
    def hero_cta_apply(self, _e): pass
    def build_pager(self): pass
    def paint_pager(self): pass
    def load_hero(self, _item): pass

    def sync_hero(self, items):
        self._hero_pool, self._hero_idx = list(items or [])[:4], 0

    def timer_reset(self):
        # The old hero no longer renders or loads anything. Keep compatibility
        # handles, but never schedule a dormant image-index tick.
        self.timer_pause()

    def timer_pause(self):
        app = self.app
        if self._hero_job:
            _quiet(app.root.after_cancel, self._hero_job)
        self._hero_job = app._hero_job = None

    def hero_next(self):
        if len(self._hero_pool) >= 2:
            self._hero_idx = (self._hero_idx + 1) % len(self._hero_pool)

    def hero_goto(self, idx):
        if self._hero_pool:
            self._hero_idx = max(0, min(len(self._hero_pool) - 1, int(idx)))

