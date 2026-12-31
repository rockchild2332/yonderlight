"""2.20.2 hero source isolation: real bounded reads, no GUI/network."""
import builtins, io
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from test_v221_interactive import ROOT, _TMP, FakeRoot, wait, item, hero, NS
import wp_preview_cache as pc
import wp_sources as sources

def jpeg(c):
    b=io.BytesIO();Image.new('RGB',(47,31),c).save(b,'JPEG',quality=95);return b.getvalue()
RED,GREEN,BLUE,PURPLE=[jpeg(c) for c in ((210,20,20),(20,210,20),(20,20,210),(180,20,180))]
def color(data):
    with Image.open(io.BytesIO(data)) as im:return im.convert('RGB').getpixel((23,15))
def failed(n):return '加载失败' in n or 'failed to load' in n or '无法读取' in n or 'unreadable' in n
class Harness:
    def __init__(self):
        self.root=FakeRoot();self.callbacks=[];self.images=[];self.notices=[];self.reads=[];self.net=[]
        self.ctrl=hero.VinylShowcaseController(NS(root=self.root,anim=None,_ui=self.callbacks.append))
        self.ctrl._target_main_size=lambda:(80,48);self.ctrl._preview_cap_dims=lambda:(100,80)
        for n in ('_transition_ambient','_update_meta','refresh_fav','_ensure_film_visible','_redraw_filmstrip','_prefetch_filmstrip'):
            setattr(self.ctrl,n,lambda *a:None)
        self.ctrl._draw_main_placeholder=self.placeholder;self.ctrl._present_main=self.present
    def placeholder(self,text):
        self.ctrl._display_sid=self.ctrl._display_identity=None;self.notices.append(text)
    def present(self,pil,gen,dissolve=True):
        self.ctrl._display_sid=self.ctrl._cur_item()['sid'];self.images.append((self.ctrl._display_sid,pil.getpixel((40,24))))
    def read(self,path,event,limit=50*1024*1024):
        self.reads.append((str(path),limit));return pc.read_active(path,event,limit)
    def download(self,url,timeout,retries,*,cancel_event=None):
        assert cancel_event is not None and not cancel_event.is_set();self.net.append(url);return GREEN
    def select(self,it):
        self.ctrl._items=[it];self.ctrl._idx=0;self.ctrl.select(0);self.root.run_one()
        def drained():
            stats = self.ctrl._main_jobs.stats()
            return stats["active"] == stats["pending"] == 0
        assert wait(drained)
        while self.callbacks:self.callbacks.pop(0)()
    def patches(self):
        def unbounded(*a):raise AssertionError('unexpected unbounded thumbnail read')
        d=self.download
        return patch.multiple(hero,read_active=self.read,http_get=d,_default_http_get=d,load_cached_thumb=unbounded)
    def clear(self):self.images.clear();self.reads.clear();self.notices.clear()
def paths(it):return Path(sources.thumb_path(it['sid'])),Path(pc.hero_cache_path(it,it['full'],(100,80)))
def test_source_mapping():
    h=Harness();r=item('b-map');thumb,hi=paths(r);thumb.write_bytes(RED);hi.write_bytes(BLUE)
    a=ROOT/'photo-local.jpg';a.write_bytes(GREEN);b=ROOT/'photo-other.jpg';b.write_bytes(PURPLE)
    with h.patches():
        h.select(r);assert h.images[-1][1]==color(BLUE) and not h.net and h.ctrl._display_identity[0]=='remote'
        h.clear();h.select(dict(r,full=str(a),_local_sid='l-authorized',_offline=True))
        assert h.images==[(r['sid'],color(GREEN))] and h.reads==[(str(a),50*1024*1024)] and not h.net and h.notices
        assert h.ctrl._display_identity[0]=='local' and thumb.read_bytes()==RED and hi.read_bytes()==BLUE
        h.clear();h.select(dict(r,local_path=str(b),_src='mine'))
        assert h.images==[(r['sid'],color(PURPLE))] and h.reads==[(str(b),50*1024*1024)] and not h.net and h.notices
        h.clear();h.select(dict(r,_offline=True,_local_sid='l-missing'))
        assert not h.images and not h.reads and not h.net and failed(h.notices[-1]) and h.ctrl._display_sid is None
        h.clear();h.select(dict(r,full=str(ROOT/'absent.jpg'),_local_sid='l-absent'))
        assert not h.images and not h.reads and not h.net and failed(h.notices[-1])
        assert thumb.read_bytes()==RED and hi.read_bytes()==BLUE
    print('PASS same remote SID -> two local files -> missing source: no wrong cache or online fallback')
def test_bad_remote_cache():
    h=Harness();r=item('b-corrupt');thumb,hi=paths(r);thumb.write_bytes(b'bad');hi.write_bytes(b'bad')
    with h.patches(),patch.object(sources,'_gc_thumb_cache',lambda:None),patch.object(sources,'_gc_preview_cache',lambda:None):
        h.select(r)
        assert h.net==[r['thumb'],r['full']] and h.images==[(r['sid'],color(GREEN))]*2
        assert h.reads==[(str(thumb),2*1024*1024),(str(hi),50*1024*1024)]
        assert thumb.read_bytes()==GREEN and hi.read_bytes()==GREEN and not failed(h.notices[-1])
    print('PASS bounded exact/thumb bad cache recovery')
def test_local_limit_cancel():
    h=Harness();p=ROOT/'large-local.jpg'
    with p.open('wb') as f:f.seek(50*1024*1024);f.write(b'x')
    with h.patches():
        h.select(dict(item('b-big'),full=str(p),_offline=True));assert not h.images and not h.net and failed(h.notices[-1])
        assert h.reads==[(str(p),50*1024*1024)]
    p=ROOT/'cancel-local.jpg';p.write_bytes(GREEN+bytes(256*1024));h=Harness();seen=[]
    def cancelling_open(path,*a,**kw):
        stream=builtins.open(path,*a,**kw)
        class Reader:
            def __enter__(self):return self
            def __exit__(self,*a):stream.close()
            def fileno(self):return stream.fileno()
            def read(self,n):
                data=stream.read(n);seen.append(len(data));h.ctrl._main_cancel_event.set();return data
        return Reader()
    with h.patches(),patch.object(pc,'open',cancelling_open,create=True):
        h.select(dict(item('b-cancel'),full=str(p),_offline=True))
        assert seen==[128*1024] and not h.images and not h.net and h.ctrl._main_cancel_event.is_set()
        assert all(not failed(n) for n in h.notices)
    print('PASS local >50MiB fails; cancellation on actual first read chunk silent')
def test_exact_remote_and_deleted_local():
    h=Harness();r=item('b-exact');thumb,hi=paths(r);thumb.write_bytes(RED);hi.write_bytes(BLUE)
    changed=item('b-exact-new',sid=r['sid'])
    changed_hi=Path(pc.hero_cache_path(changed,changed['full'],(100,80)))
    assert changed_hi != hi
    with h.patches(),patch.object(sources,'_gc_preview_cache',lambda:None):
        h.select(r);assert h.images[-1][1]==color(BLUE) and not h.net
        h.clear();h.select(changed)
        assert h.net==[changed['full']] and h.images[-1][1]==color(GREEN) and changed_hi.read_bytes()==GREEN
        p=ROOT/'to-delete.jpg';p.write_bytes(PURPLE)
        mapped=dict(r,full=str(p),_offline=True)
        h.clear();h.select(mapped);assert h.images[-1][1]==color(PURPLE)
        p.unlink();h.clear();h.select(mapped)
        assert not h.images and failed(h.notices[-1]) and h.ctrl._display_sid is None
    print('PASS same remote SID different full URL uses exact hero cache, deleted local shows failure')
def test_paused_hero_does_not_launch():
    h=Harness();r=item('b-paused')
    h.ctrl._items=[r]
    h.ctrl.pause_artwork()
    with h.patches():
        h.ctrl._load_main_artwork(r)
        assert not h.root.jobs and not h.net
    calls=[]
    h.ctrl._stage=NS(winfo_ismapped=lambda:True)
    h.ctrl._load_main_artwork=lambda it:calls.append(('hero',it['sid']))
    h.ctrl._prefetch_filmstrip=lambda:calls.append(('film',None))
    h.ctrl.resume_artwork()
    assert not h.ctrl._artwork_paused and calls==[('hero',r['sid']),('film',None)]
    h.ctrl.pause_artwork()
    h.ctrl._stage=NS(winfo_ismapped=lambda:False)
    calls.clear();h.ctrl.resume_artwork()
    assert not calls
    print('PASS tray pause blocks requests and visible resume restarts current image/film')
if __name__=='__main__':
    try:
        test_source_mapping();test_bad_remote_cache();test_local_limit_cancel();test_exact_remote_and_deleted_local();test_paused_hero_does_not_launch();print('RESULT ALL PASS: 2.20.2 hero source isolation')
    finally:_TMP.cleanup()
