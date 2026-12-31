# -*- coding: utf-8 -*-
"""2.20.1 production interaction regressions, no real GUI or network."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image

_TMP = tempfile.TemporaryDirectory(prefix="wp_v221_interactive_")
os.environ["APPDATA"] = _TMP.name
os.environ["WP_DATA_DIR"] = _TMP.name
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import wp_preview as preview
import wp_hero_view as hero
from wp_interactive_image import write_active, cancellable_slot
from wp_const import atomic_write
from wp_latest_jobs import LatestJobPool
from wp_net import RequestCancelled

ROOT = Path(_TMP.name)
PIXEL = io.BytesIO()
Image.new("RGB", (41, 29), (25, 180, 75)).save(PIXEL, "JPEG")
JPEG = PIXEL.getvalue()


def wait(pred, timeout=4):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred(): return True
        time.sleep(.01)
    return bool(pred())


from public_media_fixture import item


class Widget:
    """Only UI methods used by the actual no-thumbnail preview open/nav/close path."""
    def __init__(self, *args, **kw):
        self.callbacks = {}
        self.seq = 0
        self.alpha = 0.0
        self.texts = {}
    def configure(self, *args, **kw): pass
    def overrideredirect(self, *args): pass
    def geometry(self, *args): pass
    def attributes(self, *args):
        if len(args)==2 and args[0]=="-alpha": self.alpha=args[1]
        return self.alpha
    def pack(self, *args, **kw): pass
    def focus_force(self): pass
    def bind(self, signal, fn): self.callbacks[signal] = fn
    def create_text(self, *args, **kw):
        self.seq += 1
        self.texts[self.seq] = kw.get("text","")
        return self.seq
    def delete(self, *args):
        for item in args: self.texts.pop(item,None)
    def itemconfigure(self, index, **kw):
        if "text" in kw: self.texts[index] = kw["text"]
    def destroy(self):
        handler = self.callbacks.get("<Destroy>")
        if handler: handler(NS(widget=self))


class FakeRoot:
    def __init__(self): self.jobs = {};self.seq = 0
    def after(self, delay, fn):
        self.seq += 1
        self.jobs[self.seq] = fn
        return self.seq
    def after_cancel(self, token): self.jobs.pop(token, None)
    def run_one(self):
        token = next(iter(self.jobs))
        self.jobs.pop(token)()


def test_cancel_while_waiting_for_semaphore():
    semaphore=threading.Semaphore(0)
    event=threading.Event()
    finished=threading.Event()
    acquired=[]
    def worker():
        try:
            with cancellable_slot(semaphore,event):
                acquired.append(True)
        except RequestCancelled:
            finished.set()
    t=threading.Thread(target=worker)
    t.start()
    event.set()
    assert finished.wait(1)
    t.join(1)
    assert not acquired and not semaphore.acquire(blocking=False)
    print("PASS canceled semaphore wait does not leak capacity")


def test_atomic_cancel_preserves_old():
    path = ROOT/"atomic"
    path.write_bytes(b"previous")
    event = threading.Event()
    @contextlib.contextmanager
    def writer(path):
        with atomic_write(str(path)) as stream:
            class CancellingStream:
                def write(self, data):
                    stream.write(data)
                    event.set()
            yield CancellingStream()
    try:
        write_active(str(path), JPEG, event, writer)
    except RequestCancelled:
        pass
    else:
        raise AssertionError("cancelled write succeeded")
    assert path.read_bytes() == b"previous"
    assert list(ROOT.glob("atomic*")) == [path]
    print("PASS cancellation mid-write leaves previous complete cache and no temp")


def test_preview_switch_close_and_legacy_injection():
    windows, callbacks, logs, events = [], [], [], {}
    release = threading.Event()
    names = ["pv-a", "pv-b", "pv-c", "pv-d"]
    items = [item(name) for name in names]
    pool = LatestJobPool(2)
    def path(cur, url=None):
        sid = cur["sid"] if isinstance(cur, dict) else item(cur)["sid"]
        return str(ROOT/(sid+".jpg"))
    Path(path("pv-c")).write_bytes(b"bad same-photo cache")
    def toplevel(*a, **k):
        widget = Widget()
        windows.append(widget)
        return widget
    def download(url, timeout, *, cancel_event=None):
        name = url.rsplit("/",1)[1].removesuffix(".jpg")
        assert cancel_event is not None
        events[name] = cancel_event
        if name in ("pv-a","pv-b","pv-d"):
            assert release.wait(4)
            # A real transport raises at its next boundary; D deliberately ignores
            # cancellation to prove the caller still rejects a late valid payload.
            if name != "pv-d" and cancel_event.is_set():
                raise RequestCancelled("superseded")
        return JPEG
    def make_host(items):
        return NS(root=object(),card_w=40,card_h=30,_lb_open=False,
                  _last_items=items,_lb_nav_items=[],_data_lock=threading.Lock(),
                  _ui=callbacks.append)
    host = make_host(items)
    with patch.multiple(preview, _PREVIEW_JOBS=pool, _default_http_get=download,
                        lightbox_cache_path=path, legacy_preview_path=lambda *a:"",
                        load_cached_thumb=lambda sid:None,
                        _gc_preview_cache=lambda:None, log=logs.append), \
         patch.object(preview.tk, "Toplevel", toplevel), \
         patch.object(preview.tk, "Canvas", Widget), \
         patch.object(preview, "_monitor_bounds_for", lambda *a:(0,0,800,600)):
        preview.open_preview(host, items[0])
        lb = windows[-1]
        assert wait(lambda: "pv-a" in events)
        lb.callbacks["<Right>"]()
        assert wait(lambda: "pv-b" in events)
        assert events["pv-a"].is_set()
        lb.callbacks["<Right>"]()
        assert events["pv-b"].is_set() and pool.stats()["pending"] == 1
        release.set()
        assert wait(lambda: "pv-c" in events and pool.stats()["active"] == 0)
        assert not events["pv-c"].is_set()
        assert not Path(path("pv-a")).exists() and not Path(path("pv-b")).exists()
        assert Path(path("pv-c")).read_bytes() == JPEG
        assert len(callbacks) == 1 and not any("download fail" in x for x in logs)
        lb.callbacks["<Escape>"]()
        assert events["pv-c"].is_set() and not host._lb_open

        release.clear()
        host = make_host([items[3]])
        preview.open_preview(host, items[3])
        assert wait(lambda: "pv-d" in events)
        windows[-1].callbacks["<Escape>"]()
        assert events["pv-d"].is_set()
        release.set()
        assert wait(lambda: pool.stats()["active"] == 0)
        assert not Path(path("pv-d")).exists() and len(callbacks) == 1

        # A caller's legacy injected download supports only url and timeout.
        injected_calls = []
        def injected(url, timeout):
            injected_calls.append((url,timeout))
            return JPEG
        host = make_host([item("pv-injected")])
        preview.open_preview(host, host._last_items[0], download=injected)
        assert wait(lambda: pool.stats()["active"] == 0 and Path(path("pv-injected")).exists())
        assert len(injected_calls)==1 and Path(path("pv-injected")).read_bytes()==JPEG
        windows[-1].callbacks["<Escape>"]()
    print("PASS lightbox actual lifecycle: rapid A/B→C, corrupt-cache recovery, close and legacy injection")


def test_preview_initial_readable_loading_and_failure():
    windows,canvases,callbacks=[],[],[]
    started=threading.Event(); release=threading.Event()
    pool=LatestJobPool(1)
    def toplevel(*a,**kw):
        w=Widget();windows.append(w);return w
    def canvas(*a,**kw):
        w=Widget();canvases.append(w);return w
    def broken(url,timeout,*,cancel_event=None):
        assert cancel_event is not None
        started.set();release.wait(3);raise OSError("offline")
    current=item("pv-fail")
    host=NS(root=object(),card_w=40,card_h=30,_lb_open=False,_last_items=[current],
            _lb_nav_items=[],_data_lock=threading.Lock(),_ui=callbacks.append)
    with patch.multiple(preview,_PREVIEW_JOBS=pool,_default_http_get=broken,
                        lightbox_cache_path=lambda cur,url:str(ROOT/(cur["sid"]+".jpg")),
                        legacy_preview_path=lambda *a:"",
                        load_cached_thumb=lambda sid:None,log=lambda *a:None), \
         patch.object(preview.tk,"Toplevel",toplevel),patch.object(preview.tk,"Canvas",canvas), \
         patch.object(preview,"_monitor_bounds_for",lambda *a:(0,0,800,600)):
        preview.open_preview(host,current)
        assert started.wait(2) and windows[-1].alpha==1.0
        canvases[-1].callbacks["<Button-1>"](NS(x=400))
        assert host._lb_open # while loading a click must not be mistaken for failure
        release.set()
        assert wait(lambda:len(callbacks)==1 and pool.stats()["active"]==0)
        callbacks.pop()()
        text=" ".join(canvases[-1].texts.values())
        assert ("加载失败" in text or "Load failed" in text) and windows[-1].alpha==1.0
        canvases[-1].callbacks["<Button-1>"](NS(x=400))
        assert not host._lb_open
    print("PASS first lightbox loading/error readable, loading click inert, failure click closes")


def test_hero_switch_resize_reset_and_cache():
    callbacks, logs, events = [], [], {}
    release = threading.Event()
    root = FakeRoot()
    app = NS(root=root,anim=None,_ui=callbacks.append)
    ctrl = hero.VinylShowcaseController(app)
    ctrl._target_main_size=lambda:(80,48)
    ctrl._preview_cap_dims=lambda:(100,80)
    ctrl._transition_ambient=lambda *a:None
    ctrl._present_main=lambda *a,**kw:None
    ctrl._position_art_caption=lambda:None
    def tpath(sid): return str(ROOT/((item(sid)["sid"] if not sid.startswith("w") else sid)+"-thumb.jpg"))
    def hpath(sid): return str(ROOT/((item(sid)["sid"] if not sid.startswith("w") else sid)+"-hi.jpg"))
    def cached(sid):
        p=Path(tpath(sid))
        return p.read_bytes() if p.is_file() else None
    Path(tpath("v-c")).write_bytes(b"broken thumbnail")
    Path(hpath("v-c")).write_bytes(b"broken preview")
    def download(url, timeout, retries, *, cancel_event=None):
        filename=url.rsplit("/",1)[1].removesuffix(".jpg")
        key=filename.removeprefix("640px-")+("-thumb" if filename.startswith("640px-") else "-hd")
        assert cancel_event is not None
        events[key]=cancel_event
        if key in ("v-a-thumb","v-b-thumb","v-d-thumb","v-e-thumb","v-f-thumb"):
            assert release.wait(4)
            if cancel_event.is_set():
                raise RequestCancelled("superseded")
        return JPEG
    with patch.multiple(hero, http_get=download, _default_http_get=download,
                         thumb_path=tpath, _preview_cache_path=lambda item,url,cap:hpath(item['sid']),
                         load_cached_thumb=cached, log=logs.append), \
         patch.object(hero._wp_sources,"_gc_thumb_cache",lambda:None), \
         patch.object(hero._wp_sources,"_gc_preview_cache",lambda:None):
        ctrl._load_main_artwork(item("v-a"));root.run_one()
        assert wait(lambda:"v-a-thumb" in events)
        ctrl._load_main_artwork(item("v-b"));root.run_one()
        assert wait(lambda:"v-b-thumb" in events)
        assert events["v-a-thumb"].is_set()
        ctrl._load_main_artwork(item("v-c"));root.run_one()
        assert events["v-b-thumb"].is_set() and ctrl._main_jobs.stats()["pending"]==1
        release.set()
        assert wait(lambda:"v-c-hd" in events and ctrl._main_jobs.stats()["active"]==0)
        assert Path(tpath("v-c")).read_bytes()==JPEG and Path(hpath("v-c")).read_bytes()==JPEG
        assert not Path(tpath("v-a")).exists() and not Path(tpath("v-b")).exists()
        assert not Path(hpath("v-a")).exists() and not Path(hpath("v-b")).exists()
        assert not any("superseded" in x for x in logs)
        assert len(callbacks)==2

        release.clear()
        ctrl._load_main_artwork(item("v-d"));root.run_one()
        assert wait(lambda:"v-d-thumb" in events)
        ctrl.reset_state()
        assert events["v-d-thumb"].is_set()
        release.set()
        assert wait(lambda:ctrl._main_jobs.stats()["active"]==0)
        assert not Path(tpath("v-d")).exists()

        release.clear()
        current=item("v-e")
        ctrl._items=[current];ctrl._idx=0
        ctrl._load_main_artwork(current);root.run_one()
        assert wait(lambda:"v-e-thumb" in events)
        first=events["v-e-thumb"]
        ctrl._on_main_resize()
        assert first.is_set() and len(root.jobs)==1
        release.set()
        assert wait(lambda:ctrl._main_jobs.stats()["active"]==0)
        root.run_one();root.run_one()
        assert wait(lambda:events.get("v-e-thumb") is not first and ctrl._main_jobs.stats()["active"]==0)
        assert not events["v-e-thumb"].is_set() and Path(tpath("v-e")).read_bytes()==JPEG

        release.clear()
        ctrl._load_main_artwork(item("v-f"));root.run_one()
        assert wait(lambda:"v-f-thumb" in events)
        ctrl.set_items([])
        assert events["v-f-thumb"].is_set()
        release.set()
        assert wait(lambda:ctrl._main_jobs.stats()["active"]==0)
        assert not Path(tpath("v-f")).exists()
    print("PASS hero actual worker: A/B→C, bad same-photo cache recovery, resize, reset, empty list")


def test_hero_current_failure_and_valid_thumb():
    root=FakeRoot();callbacks=[];placeholders=[];presented=[]
    app=NS(root=root,anim=None,_ui=callbacks.append)
    ctrl=hero.VinylShowcaseController(app)
    ctrl._target_main_size=lambda:(80,48)
    ctrl._preview_cap_dims=lambda:(100,80)
    ctrl._transition_ambient=lambda *a:None
    ctrl._draw_main_placeholder=placeholders.append
    def present(image,gen,dissolve=True):
        ctrl._display_sid=ctrl._cur_item()["sid"]
        presented.append(ctrl._display_sid)
    ctrl._present_main=present
    def broken(url, timeout, retries, *, cancel_event=None):
        assert cancel_event is not None
        raise OSError("offline")
    def tpath(sid):return str(ROOT/((item(sid)["sid"] if not sid.startswith("w") else sid)+"-thumb.jpg"))
    Path(tpath("valid-thumb")).write_bytes(JPEG)
    def hpath(sid):return str(ROOT/((item(sid)["sid"] if not sid.startswith("w") else sid)+"-hi.jpg"))
    with patch.multiple(hero,http_get=broken,_default_http_get=broken,
                         thumb_path=tpath,_preview_cache_path=lambda item,url,cap:hpath(item['sid']),log=lambda *a:None):
        cur=item("all-fail");ctrl._items=[cur];ctrl._idx=0
        ctrl._load_main_artwork(cur);root.run_one()
        assert wait(lambda: len(callbacks)==1 and ctrl._main_jobs.stats()["active"]==0)
        callbacks.pop()()
        assert len(placeholders)==1 and ("加载失败" in placeholders[0] or "failed to load" in placeholders[0])
        cur=item("valid-thumb");ctrl._items=[cur];ctrl._idx=0
        ctrl._load_main_artwork(cur)
        assert ctrl._display_sid==cur["sid"] and presented==[cur["sid"]]
        root.run_one()
        assert wait(lambda:len(callbacks)==1 and ctrl._main_jobs.stats()["active"]==0)
        callbacks.pop(0)()
        assert len(placeholders)==1 and ctrl._display_sid==cur["sid"]
    print("PASS current hero all-failed reaches terminal state, valid thumbnail never overwritten")


def test_atomic_cancel_after_file_close():
    import builtins, wp_const
    dest=ROOT/"after-close.jpg"
    dest.write_bytes(b"old")
    event=threading.Event()
    real_open=builtins.open
    @contextlib.contextmanager
    def close_cancels(path,*a,**kw):
        with real_open(path,*a,**kw) as stream:
            yield stream
        event.set()
    try:
        with patch.object(wp_const,"open",close_cancels,create=True):
            write_active(str(dest),b"new full payload",event)
        raise AssertionError("cancel after temp close must not replace")
    except RequestCancelled:
        pass
    assert dest.read_bytes()==b"old"
    assert not list(ROOT.glob("after-close.jpg.tmp.*"))
    print("PASS cancellation after flushed/closed temp and before replace preserves original")


if __name__ == "__main__":
    try:
        test_atomic_cancel_after_file_close()
        test_cancel_while_waiting_for_semaphore()
        test_atomic_cancel_preserves_old()
        test_preview_switch_close_and_legacy_injection()
        test_preview_initial_readable_loading_and_failure()
        test_hero_switch_resize_reset_and_cache()
        test_hero_current_failure_and_valid_thumb()
        print("RESULT ALL PASS: 2.20.1 cooperative interactive cancellation")
    finally:
        _TMP.cleanup()
