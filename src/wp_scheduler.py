# -*- coding: utf-8 -*-
"""定时轮换：时段匹配、计时、指数退避与锁忙三态（无 Tk/GUI 依赖）。"""
import threading
import time

_ORIG_TIME_SLEEP = time.sleep

ROTATE_BACKOFF = (30, 60, 120, 300, 600, 1800)
ROTATE_FAIL_MAX = 6
ROTATE_TICK_SEC = 5
ROTATE_IDLE_TICK_SEC = 20
LOCK_BUSY_RETRY_SEC = 5
SKIP_LOG_INTERVAL_SEC = 60
INTERVAL_MIN_MINUTES = 10
INTERVAL_DEFAULT_MINUTES = 60


def interval_seconds(st):
    st = st if isinstance(st, dict) else {}
    try:
        minutes = max(INTERVAL_MIN_MINUTES, int(st.get("interval_min", INTERVAL_DEFAULT_MINUTES)))
    except Exception:
        minutes = INTERVAL_DEFAULT_MINUTES
    return minutes * 60


def sched_rule_match(st, hour=None):
    st = st if isinstance(st, dict) else {}
    mode = str(st.get("rotation_mode") or "").strip().lower()
    if not st.get("theme_sched_on", False) and mode != "schedule":
        return None, ""
    import wp_rotation
    return wp_rotation.match_schedule(st, hour=hour)


def _read_last(st, fallback=0.0):
    try:
        return float((st or {}).get("last_rotate", 0) or 0)
    except Exception:
        return fallback


def _notify_state(cb):
    if not callable(cb):
        return
    try:
        cb()
    except Exception:
        pass


def _sync_rotate_mem(clock, st):
    if not isinstance(st, dict):
        return
    if not st.get("auto_rotate", False):
        st.pop("rotate_next_at", None)
        st.pop("rotate_fused", None)
        return
    st["rotate_next_at"] = float(clock.last) + float(interval_seconds(st))
    if clock.fused:
        st["rotate_fused"] = True
    else:
        st.pop("rotate_fused", None)


class RotateClock:
    """可单步驱动的轮换计时器。"""

    def __init__(self, st=None, now=None):
        now = time.time() if now is None else float(now)
        last = _read_last(st, 0.0)
        self.seen_ok = last if last > 0 else 0.0
        if last <= 0 or last > now + 60:
            last = now
        self.last = last
        self.fails = 0
        self.manual_ok = False
        self.last_skip_log = 0.0
        self.fused = False
        if isinstance(st, dict):
            _sync_rotate_mem(self, st)

    def signal_manual_ok(self):
        self.manual_ok = True

    def next_wait_seconds(self, st, now):
        """距下次换图的等待秒数；关闭自动轮换时返回 None 表示无限挂起。"""
        if not isinstance(st, dict) or not st.get("auto_rotate", False):
            return None
        now = float(now)
        interval = interval_seconds(st)
        max_future = max(0, ROTATE_BACKOFF[-1] - interval) if (self.fails > 0 or self.fused) else 0
        if self.last > now + max_future + 60:
            self.last = now
            nra_raw = st.get("next_rotate_attempt")
            if nra_raw is not None and not isinstance(nra_raw, bool):
                try:
                    if float(nra_raw) > now + max(interval, ROTATE_BACKOFF[-1]) + 60:
                        st.pop("next_rotate_attempt", None)
                except Exception:
                    pass
            _sync_rotate_mem(self, st)
        nra = st.get("next_rotate_attempt")
        if nra is not None and not isinstance(nra, bool):
            try:
                nra_f = float(nra)
                if nra_f == nra_f and nra_f != float("inf") and nra_f > now:
                    if nra_f <= now + max(interval, ROTATE_BACKOFF[-1]) + 60:
                        return max(0.5, nra_f - now)
            except Exception:
                pass
        base = self.last
        if base <= 0:
            raw = st.get("last_rotate")
            if raw is not None and not isinstance(raw, bool):
                try:
                    val = float(raw or 0)
                    if val == val and val != float("inf"):
                        base = val
                except Exception:
                    base = 0.0
            if base <= 0:
                return 0.5
        if base > now + max_future + 60:
            base = now
        return max(0.5, (base + interval) - now)

    def tick(self, st, now, rotate_fn, *, log_fn=None, save_fn=None, ui_fn=None,
             time_fn=None, on_state_change=None):
        """执行一轮轮换判定，返回 action 为 off/wait/busy/success/fail/fuse。"""
        st = st if isinstance(st, dict) else {}
        now = float(now)
        done_now = time_fn if callable(time_fn) else (lambda: now)

        if self.manual_ok:
            self.fails = 0
            self.fused = False
            self.last = now
            st.pop("next_rotate_attempt", None)
            self.manual_ok = False
            seen = _read_last(st, 0.0)
            if seen > 0:
                self.seen_ok = seen

        if not st.get("auto_rotate", False):
            self.fails = 0
            self.fused = False
            self.last = now
            st.pop("next_rotate_attempt", None)
            _sync_rotate_mem(self, st)
            return {"action": "off", "ok": None, "fails": self.fails, "last": self.last}

        interval = interval_seconds(st)
        st_last = _read_last(st, 0.0)
        if st_last > now + 60:
            self.seen_ok = max(self.seen_ok, st_last)
            st_last = 0.0
        if st_last > self.seen_ok:
            self.seen_ok = st_last
            self.last = st_last
            self.fails = 0
            self.fused = False
            st.pop("next_rotate_attempt", None)
        elif st_last > 0:
            self.last = max(self.last, st_last)
        max_future = max(0, ROTATE_BACKOFF[-1] - interval) if (self.fails > 0 or self.fused) else 0
        if self.last > now + max_future + 60:
            self.last = now
        if now - self.last < interval:
            _sync_rotate_mem(self, st)
            return {"action": "wait", "ok": None, "fails": self.fails, "last": self.last}

        ok = rotate_fn()
        if ok is None:
            done = float(done_now())
            if done - self.last_skip_log >= SKIP_LOG_INTERVAL_SEC:
                self.last_skip_log = done
                if callable(log_fn):
                    log_fn("rotate skip: 另一个「设为壁纸」正在进行"
                           "（锁被占用，本轮跳过，不计失败）")
            self.last = done - interval + LOCK_BUSY_RETRY_SEC
            _sync_rotate_mem(self, st)
            return {"action": "busy", "ok": None, "fails": self.fails, "last": self.last}

        if ok:
            done = float(done_now())
            st_last = _read_last(st, 0.0)
            if st_last > self.last and st_last <= done + 60:
                self.last = st_last
            else:
                self.last = done
                st["last_rotate"] = done
            self.seen_ok = self.last
            st.pop("next_rotate_attempt", None)
            self.fails = 0
            self.fused = False
            _sync_rotate_mem(self, st)
            _notify_state(on_state_change)
            return {"action": "success", "ok": True, "fails": 0, "last": self.last}

        done = float(done_now())
        self.fails += 1
        if self.fails >= ROTATE_FAIL_MAX:
            if self.fails == ROTATE_FAIL_MAX:
                if callable(log_fn):
                    log_fn("rotate 连续失败 %d 次，本轮熔断（等手动换或下个周期）"
                           % self.fails)
                if callable(ui_fn):
                    n = self.fails
                    ui_fn("⚠ 定时轮换连续失败 %d 次，已暂停自动重试"
                          "（可手动点「立即换」或检查网络）" % n)
            self.fused = True
            self.last = done - interval + max(interval, ROTATE_BACKOFF[-1])
            st["next_rotate_attempt"] = self.last + interval
            _sync_rotate_mem(self, st)
            _notify_state(on_state_change)
            return {"action": "fuse", "ok": False, "fails": self.fails, "last": self.last}

        back = ROTATE_BACKOFF[min(self.fails - 1, len(ROTATE_BACKOFF) - 1)]
        if callable(log_fn):
            log_fn("rotate fail #%d，%ds 后重试" % (self.fails, back))
        self.last = done - interval + back
        st["next_rotate_attempt"] = self.last + interval
        _sync_rotate_mem(self, st)
        _notify_state(on_state_change)
        return {"action": "fail", "ok": False, "fails": self.fails,
                "backoff": back, "last": self.last}


def run_rotate_loop(clock, st_fn, rotate_fn, *, sleep_fn=None, time_fn=None,
                    log_fn=None, save_fn=None, ui_fn=None, stop_fn=None,
                    manual_ok_fn=None, tick_sec=ROTATE_TICK_SEC,
                    idle_tick_sec=ROTATE_IDLE_TICK_SEC,
                    on_state_change=None, wake_event=None):
    """轮换主循环：注入 sleep_fn 时走轮询分支，生产路径走 wake_event 零空转阻塞。"""
    time_fn = time_fn or time.time
    if sleep_fn is not None or time.sleep is not _ORIG_TIME_SLEEP:
        _sleep = sleep_fn or time.sleep
        while True:
            if callable(stop_fn) and stop_fn():
                return
            st_peek = st_fn() if callable(st_fn) else st_fn
            active = isinstance(st_peek, dict) and st_peek.get("auto_rotate", False)
            _sleep(tick_sec if active else idle_tick_sec)
            if callable(stop_fn) and stop_fn():
                return
            if callable(manual_ok_fn) and manual_ok_fn():
                clock.signal_manual_ok()
            st = st_fn() if callable(st_fn) else st_fn
            clock.tick(st, time_fn(), rotate_fn, log_fn=log_fn, save_fn=save_fn,
                       ui_fn=ui_fn, time_fn=time_fn,
                       on_state_change=on_state_change)
    ev = wake_event if wake_event is not None else threading.Event()
    while True:
        ev.clear()
        if callable(stop_fn) and stop_fn():
            return
        st_peek = st_fn() if callable(st_fn) else st_fn
        wait_sec = clock.next_wait_seconds(st_peek, time_fn())
        if wait_sec is None:
            ev.wait()
        else:
            ev.wait(min(wait_sec, 60.0))
        if callable(stop_fn) and stop_fn():
            return
        if callable(manual_ok_fn) and manual_ok_fn():
            clock.signal_manual_ok()
        st = st_fn() if callable(st_fn) else st_fn
        clock.tick(st, time_fn(), rotate_fn, log_fn=log_fn, save_fn=save_fn,
                   ui_fn=ui_fn, time_fn=time_fn,
                   on_state_change=on_state_change)


def _default_choose_item():
    import wp_rotation
    return wp_rotation.choose_item


def _default_apply_item():
    import wp_apply
    return wp_apply.apply_item


def resolve_rotate_mode(st, mode=None):
    if mode:
        return str(mode).strip().lower()
    st = st if isinstance(st, dict) else {}
    raw = str(st.get("rotation_mode") or "").strip().lower()
    if raw in ("online", "favorites", "local", "mixed", "schedule"):
        return raw
    if st.get("theme_sched_on"):
        return "schedule"
    return "online"


def _pick_gallery_item(gallery_provider, st=None):
    import wp_rotation
    pool = []
    if callable(gallery_provider):
        pool = list(gallery_provider() or [])
    picked = wp_rotation._try_pick(pool, st if isinstance(st, dict) else {})
    if not picked:
        from wp_i18n import t
        raise ValueError(t("图库为空，先收藏几张或设一张壁纸吧", "No images in the gallery yet."))
    return picked


def rotate_job(st, wall_dir, *, lock=None, mode=None, from_favs=False,
               query=None, choose_item=None, apply_fn=None, apply_kw=None,
               gallery_provider=None, save_fn=None, on_success=None,
               log_fn=None, ui_fn=None, time_fn=None, hour=None,
               on_state_change=None):
    """持锁执行选图与应用，返回 True/False/None（锁忙）。"""
    from wp_i18n import t
    import wp_sources
    st = st if isinstance(st, dict) else {}
    time_fn = time_fn or time.time
    if lock is None:
        import wp_apply
        lock = wp_apply.APPLY_LOCK
    if not lock.acquire(blocking=False):
        if callable(log_fn):
            log_fn("rotate skip: 另一个「设为壁纸」正在进行，本次换图跳过")
        if callable(ui_fn):
            ui_fn(t("上一个「设为壁纸」还在进行中，请稍候…", "Another wallpaper is being applied. Please wait…"))
        return None
    st["rotate_inflight"] = float(time_fn())
    _notify_state(on_state_change)
    try:
        apply_item = apply_fn if callable(apply_fn) else _default_apply_item()
        try:
            if from_favs:
                item = _pick_gallery_item(gallery_provider, st)
            else:
                pick = choose_item if callable(choose_item) else _default_choose_item()
                resolved = resolve_rotate_mode(st, mode=mode)
                q = (query or "").strip() or None
                win = ""
                if resolved == "schedule" and not q:
                    q, win = sched_rule_match(st, hour=hour)
                    q = q or None
                item = pick(st, wall_dir, mode=resolved, query=q)
                if win and q and isinstance(item, dict):
                    label = item.get("label") or item.get("sid") or ""
                    item = dict(item)
                    item["label"] = "时段%s · %s" % (win, q) if not label else (
                        "时段%s · %s" % (win, label))
        except ValueError as ex:
            msg = str(ex) or t("没有可用图片", "No eligible images.")
            if callable(log_fn):
                log_fn("rotate fail %s" % msg)
            if callable(ui_fn):
                ui_fn(msg)
            return False
        except Exception as ex:
            if callable(log_fn):
                log_fn("rotate fail %s" % ex)
            if callable(ui_fn):
                ui_fn(t("轮换失败，请重试。", "Rotation failed. Please try again."))
            return False
        if not wp_sources.public_item_allowed(item):
            if callable(ui_fn):
                ui_fn(t("轮换失败：未选出符合条件的图片", "Rotation failed: no eligible image selected."))
            return False
        kw = dict(apply_kw or {})
        kw.setdefault("kind", "auto")
        kw.setdefault("st", st)
        result = apply_item(item, wall_dir, **kw)
        ok = bool(result.get("ok")) if isinstance(result, dict) else bool(result)
        if not ok:
            err = ""
            if isinstance(result, dict):
                err = str(result.get("error") or result.get("note") or "")
            if callable(ui_fn):
                ui_fn(t("轮换失败：应用壁纸失败", "Rotation failed: could not apply wallpaper."))
            return False
        if isinstance(result, dict):
            import wp_apply
            wp_apply.finalize_success(result, st, wall_dir)
        st["last_rotate"] = float(time_fn())
        st.pop("next_rotate_attempt", None)
        if callable(on_success):
            on_success()
        _notify_state(on_state_change)
        saved = True
        if callable(save_fn):
            saved = save_fn() is not False
        if saved:
            import wp_apply
            wp_apply.cleanup_after_save(wall_dir, st)
        if callable(ui_fn):
            if not saved:
                ui_fn(t("壁纸已更换，但设置未能保存", "Wallpaper changed, but settings could not be saved."))
            else:
                label = ""
                note = ""
                if isinstance(result, dict):
                    label = result.get("label") or item.get("label") or ""
                    note = result.get("note") or ""
                ui_fn(t(f"🎲 已换上 {label}{note}", f"🎲 Now showing {label}{note}"))
        return True
    except Exception as ex:
        if callable(log_fn):
            log_fn("rotate fail %s" % ex)
        if callable(ui_fn):
            ui_fn(t("轮换失败，请重试。", "Rotation failed. Please try again."))
        return False
    finally:
        try:
            st.pop("rotate_inflight", None)
        except Exception:
            pass
        _notify_state(on_state_change)
        try:
            lock.release()
        except Exception:
            pass
