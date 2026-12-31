"""Deterministic bounded-concurrency regression tests. No live network."""
import os, sys, tempfile, threading, time, shutil, atexit
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
_tmp=tempfile.mkdtemp(prefix="wp_v219_")
os.environ["APPDATA"]=_tmp
os.environ["WP_DATA_DIR"]=_tmp
atexit.register(lambda: shutil.rmtree(_tmp, ignore_errors=True))
from wp_latest_jobs import LatestJobPool
from wp_grid_helpers import ThumbPool
import wp_i18n as lang

def wait_until(pred, timeout=5):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if pred(): return True
        time.sleep(.01)
    return bool(pred())

p=LatestJobPool(2)
owner=object()
assert p.stats()["workers"]==0
release=threading.Event()
started=[threading.Event(),threading.Event()]
def block(i):
    started[i].set()
    release.wait(5)
p.submit(owner,block,0)
assert started[0].wait(3)
p.submit(owner,block,1)
assert started[1].wait(3)
run=[]
for i in range(20): p.submit(owner,run.append,i)
assert p.stats()=={"workers":2,"active":2,"pending":1,"replaced":19}
release.set()
assert wait_until(lambda: run==[19])
assert wait_until(lambda: p.stats()["active"]==0)
print("PASS latest pool: only latest queued job after 20 submissions")

t=ThumbPool(1)
assert len(t._threads)==0 and t._MAXQ==128
started=threading.Event(); release=threading.Event(); run=[]
def hold():
    started.set()
    release.wait(5)
assert t.submit(hold,key="active")
assert started.wait(3)
assert not t.submit(hold,key="active")
assert t.submit(run.append,"old",key="stale")
assert t.cancel_pending("stale") and t._q.qsize()==0
assert t.submit(run.append,"new",key="fresh")
assert not t.submit(run.append,"duplicate",key="fresh")
release.set()
assert wait_until(lambda: run==["new"])
print("PASS thumbnails: queue cancellation releases old task, active and queued dedup")

calls=[]; replies=[]
started=threading.Event(); release=threading.Event()
lang._get_cached_caption=lambda *a: ""
def fake(raw, target):
    calls.append((raw,target))
    started.set()
    release.wait(5)
    return "A translated landscape"
lang._translate_caption=fake
lang._needs_translation=lambda *a: True
item={"sid":"bing","desc":"Original landscape"}
for i in range(6):
    assert lang.resolve_item_caption_async(item,replies.append,lang="en")
    if i==0: assert started.wait(3)
assert len(calls)==1
release.set()
assert wait_until(lambda: len(replies)==6)
assert len(calls)==1
print("PASS captions: 6 listeners coalesced into 1 translation")
other={"sid":"bing","desc":"Unavailable landscape"}
lang._translate_caption=lambda *args: ""
assert lang.resolve_item_caption_async(other,replies.append,lang="en")
assert wait_until(lambda: bool(lang._CAPTION_FAILURES))
assert not lang.resolve_item_caption_async(other,replies.append,lang="en")
assert lang._CAPTION_QUEUE.maxsize==32
print("PASS caption failure cooldown and bounded queue")


# Adversarial review regressions: retain real scheduling/controller/pool.
from types import SimpleNamespace
from wp_grid_view import GridController
class FakeRoot:
    def __init__(self): self.jobs={};self.seq=0
    def after(self, delay, cb):
        self.seq+=1;self.jobs[self.seq]=cb;return self.seq
    def after_idle(self, cb): return self.after(0, cb)
    def after_cancel(self, job): self.jobs.pop(job,None)
    def run_one(self):
        k=next(iter(self.jobs));self.jobs.pop(k)()
router=FakeRoot()
stage=ThumbPool(1);stage._MAXQ=1
gate=threading.Event();entered=threading.Event()
def blocked():
    entered.set();gate.wait(5)
assert stage.submit(blocked,key="running") and entered.wait(3)
assert stage.submit(lambda: None,key="backlog")
card=SimpleNamespace(_thumb_key=None,_destroyed=False,_grid_idx=0)
it={"sid":"b_test","_card":card}
app=SimpleNamespace(root=router,_last_items=[it],items=[it],_data_lock=threading.Lock(),
                    cols=1,_content_h=20,_thumb_pool=stage,st={},_lb_open=False)
ctrl=GridController(app);ctrl._content_h=20
ctrl.compute_visible_range=lambda n:(0,1)
def rebind(card,item,idx,favs,delay=0):
    card._thumb_key="visible" if stage.submit(lambda:None,key="visible") else None
ctrl.bind_card=rebind
ctrl.sync_cards()
assert card._thumb_key is None and len(router.jobs)==1
ctrl.sync_cards()
assert len(router.jobs)==1 # repeated sync cannot schedule multiple timers
gate.set()
assert wait_until(lambda:stage._q.qsize()==0)
router.run_one();router.run_one()
assert card._thumb_key=="visible" and not router.jobs
print("PASS crowded visible thumbnail re-schedules automatically without scroll")

# Idle workers must release their last job owner and captured arguments.
import gc, weakref
class Owner: pass
q=LatestJobPool(1)
o=Owner(); wr=weakref.ref(o)
done=threading.Event()
q.submit(o,lambda arg:done.set(),o)
assert done.wait(3)
del o
assert wait_until(lambda: q.stats()["active"]==0)
assert wait_until(lambda: (gc.collect() or True) and wr() is None)
print("PASS idle worker releases closed owner/args")

# Isolated fake APPDATA: regular startup reads/copies nothing; explicit import
# preserves legacy files and never overwrites an existing destination.
import wp_const as const
legacy=Path(_tmp)/"legacy";legacy.mkdir()
dest=Path(_tmp)/"candidate";dest.mkdir()
(legacy/"settings.json").write_text("old",encoding="utf-8")
(legacy/"library_state.json").write_text("old-cold",encoding="utf-8")
const.LEGACY_DATA_DIR=str(legacy);const.DATA_DIR=str(dest)
os.environ.pop("WP_DATA_DIR",None);os.environ.pop("WP_IMPORT_LEGACY",None)
const._migrate_legacy_data()
assert not list(dest.iterdir()) and (legacy/"settings.json").read_text()=="old"
os.environ["WP_IMPORT_LEGACY"]="1"
const._migrate_legacy_data()
assert (dest/"settings.json").read_text()=="old" and (legacy/"settings.json").read_text()=="old"
assert (dest/"library_state.json").read_text()=="old-cold" and (legacy/"library_state.json").is_file()
(dest/"settings.json").write_text("new",encoding="utf-8")
const._migrate_legacy_data()
assert (dest/"settings.json").read_text()=="new" and (legacy/"settings.json").read_text()=="old"
print("PASS legacy default no-touch, explicit import copies intact hot/cold, no overwrite")
print("RESULT ALL PASS")
