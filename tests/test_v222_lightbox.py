# -*- coding: utf-8 -*-
"""2.20.2 exact lightbox preview cache: real offline worker paths; no GUI/network."""
import io
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from PIL import Image

_TMP = tempfile.TemporaryDirectory(prefix="wp_v222_lightbox_")
os.environ["APPDATA"] = _TMP.name
os.environ["WP_DATA_DIR"] = _TMP.name
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import wp_preview as P
import wp_sources as S
from wp_net import RequestCancelled
from wp_preview_cache import (lightbox_cache_path, legacy_preview_path, failure_cooling,
                              clear_preview_failure)

ROOT = Path(_TMP.name)


def jpeg(size, color):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def call(item, url, bounds, fetch, event=None):
    received = []
    P._load_preview_image(item, url, bounds[0], bounds[1], event or threading.Event(),
                          fetch, lambda img, status:received.append((img, status)))
    return received


def statuses(results):
    return [status for _,status in results]


def must_not_download(*a, **kw):
    raise AssertionError("cache/local image must not redownload")


def test_exact_variants_and_legacy():
    item={"sid":"x_variant","full":"https://example.invalid/photo?w={w}&h={h}"}
    small_url=S.full_url(item,1920,1200)
    wide_url=S.full_url(item,3840,2400)
    small=Path(lightbox_cache_path(item,small_url))
    wide=Path(lightbox_cache_path(item,wide_url))
    legacy=Path(legacy_preview_path(item,small_url))
    assert small!=wide and legacy not in (small,wide)
    old=jpeg((64,36),"blue"); response=jpeg((80,45),"orange")
    legacy.write_bytes(old)
    calls=[]
    def fetch(url,timeout):
        calls.append(url)
        return response
    a=call(item,small_url,(1920,1200),fetch)
    assert statuses(a)==["legacy","source"] and a[0][0].size==(64,36)
    assert a[1][0].size==(80,45), "low source pixels are still a complete request"
    assert small.read_bytes()==response and not wide.exists()
    assert legacy.read_bytes()==old
    b=call(item,wide_url,(3840,2400),fetch)
    assert statuses(b)==["legacy","source"] and wide.read_bytes()==response
    assert calls==[small_url,wide_url]
    assert legacy.read_bytes()==old
    for url,bounds in ((small_url,(1920,1200)),(wide_url,(3840,2400))):
        result=call(item,url,bounds,must_not_download)
        assert statuses(result)==["exact"] and result[0][0].size==(80,45)
    print("PASS legacy placeholder not overwritten; width/height variant downloads once each, including low-res success")


def test_fixed_url_one_request():
    cur={"sid":"b_fixed","full":"https://example.invalid/fixed.jpg"}
    url=cur["full"]; calls=[]
    data=jpeg((320,180),"green")
    def fetch(url,timeout):
        calls.append(url);return data
    assert statuses(call(cur,url,(160,90),fetch))==["source"]
    second=call(cur,url,(3840,2400),must_not_download)
    assert statuses(second)==["exact"] and second[0][0].size==(320,180)
    assert calls==[url]
    print("PASS fixed-resolution source reuses exact bytes across monitor dimensions")


def test_bad_exact_repair_and_failure_cooldown():
    cur={"sid":"n_badrepair","full":"https://example.invalid/repair"}
    url=cur["full"]; exact=Path(lightbox_cache_path(cur,url))
    legacy=Path(legacy_preview_path(cur,url))
    old=jpeg((90,60),"red");good=jpeg((120,80),"green")
    legacy.write_bytes(old);exact.write_bytes(b"bad exact")
    calls=[]
    def repair(url,timeout):
        calls.append(url);return good
    assert statuses(call(cur,url,(400,250),repair))==["legacy","source"]
    assert exact.read_bytes()==good and legacy.read_bytes()==old and calls==[url]
    # Bad exact after corruption must not be replaced by truncated/bad downloads.
    marker=b"not a complete image"
    exact.write_bytes(marker)
    def broken(url,timeout):
        calls.append(url);return b"also bad image"
    assert statuses(call(cur,url,(400,250),broken))==["legacy","fallback"]
    assert exact.read_bytes()==marker and legacy.read_bytes()==old
    assert failure_cooling(str(exact))
    before=list(calls)
    assert statuses(call(cur,url,(400,250),must_not_download))==["legacy","fallback"]
    assert calls==before
    clear_preview_failure(str(exact))
    assert statuses(call(cur,url,(400,250),repair))==["legacy","source"]
    assert exact.read_bytes()==good and not failure_cooling(str(exact))
    print("PASS corrupt exact repair, bad response preserves legacy, failed URL cooldown")


def test_local_mapping_never_reads_remote_cache():
    url="https://example.invalid/public-photo"
    remote={"sid":"n_localmapping","full":url}
    exact=Path(lightbox_cache_path(remote,url));legacy=Path(legacy_preview_path(remote,url))
    network=jpeg((43,29),"red")
    exact.write_bytes(network);legacy.write_bytes(network)
    local=ROOT/"actual local.jpg"; data=jpeg((71,47),"blue")
    local.write_bytes(data)
    reads=[]; real=P.read_active
    def read(path,event):
        reads.append(Path(path));return real(path,event)
    with patch.object(P,"read_active",read):
        for item,actual in (({**remote,"_offline":True,"local_path":str(local)},url),
                            ({**remote,"_src":"mine"},str(local)),
                            ({**remote,"_local_sid":"local-id","full":str(local)},str(local))):
            result=call(item,actual,(1000,1000),must_not_download)
            assert statuses(result)==["local"] and result[0][0].size==(71,47)
        assert reads==[local]*3
        assert statuses(call({**remote,"_offline":True},url,(1000,1000),must_not_download))==["missing_local"]
        assert reads==[local]*3
        local.unlink()
        result=call({**remote,"local_path":str(local)},url,(1000,1000),must_not_download)
        assert statuses(result)==["missing_local"] and reads[-1]==local
    assert exact.read_bytes()==network and legacy.read_bytes()==network
    print("PASS actual local/offline/mine mapping ignores same-SID remote caches and transport")


def test_cancel_neither_writes_nor_marks_failure():
    cur={"sid":"x_cancel2","full":"https://example.invalid/cancel"}
    url=cur["full"];exact=Path(lightbox_cache_path(cur,url))
    data=jpeg((99,60),"yellow")
    event=threading.Event()
    def superseded(url,timeout):
        event.set();return data
    try:
        call(cur,url,(200,150),superseded,event)
    except RequestCancelled:
        pass
    else:
        raise AssertionError("late data from cancelled request accepted")
    assert not exact.exists() and not failure_cooling(str(exact))
    assert statuses(call(cur,url,(200,150),lambda *a,**k:data))==["source"]
    assert exact.read_bytes()==data
    print("PASS superseded request neither commits bytes nor cools down next attempt")


def test_unsafe_cache_key_still_allows_display():
    cur={"sid":"../bad","full":"https://example.invalid/cache-key"}
    url=cur["full"];data=jpeg((50,40),"gray")
    before=set(Path(S.PREVIEW_CACHE).glob("*"))
    assert statuses(call(cur,url,(200,150),lambda *a,**k:data))==["source"]
    assert set(Path(S.PREVIEW_CACHE).glob("*"))==before
    print("PASS invalid cache SID degrades to validated display without cache writes")


if __name__=="__main__":
    for fn in (test_exact_variants_and_legacy,test_fixed_url_one_request,
               test_bad_exact_repair_and_failure_cooldown,
               test_local_mapping_never_reads_remote_cache,
               test_cancel_neither_writes_nor_marks_failure,
               test_unsafe_cache_key_still_allows_display):
        fn()
    print("RESULT ALL PASS")
