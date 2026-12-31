# -*- coding: utf-8 -*-
"""2.20.1 cooperative HTTP cancellation regression; fake transports only."""
import io
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))


class Resp:
    status=200
    reason="ok"
    will_close=False
    url="https://upload.wikimedia.org/wikipedia/commons/a/ab/CancellationFixture.jpg"
    headers={"x-ratelimit-limit":"100","x-ratelimit-remaining":"80"}
    def __init__(self,event=None,cancel_at=None,blocks=5):
        self.event=event
        self.cancel_at=cancel_at
        self.blocks=blocks
        self.read_count=0
        self.closed=False
    def read1(self,n):
        self.read_count+=1
        if self.event is not None and self.read_count==self.cancel_at:
            self.event.set()
        return b"x"*min(n,16) if self.read_count<=self.blocks else b""
    def close(self):self.closed=True
    def __enter__(self):return self
    def __exit__(self,*_a):self.close()


class Conn:
    def __init__(self,response,on_request=None,on_response=None):
        self.response=response
        self.on_request=on_request
        self.on_response=on_response
        self.closed=False
        self.requests=0
        self.responses=0
    def request(self,*_a,**_k):
        self.requests+=1
        if self.on_request:self.on_request()
    def getresponse(self):
        self.responses+=1
        if self.on_response:self.on_response()
        return self.response
    def close(self):self.closed=True


def expect_cancel(N,fn):
    try:
        fn()
    except N.RequestCancelled as exc:
        assert not N._is_transport_error(exc) and not N._is_dns_error(exc)
    else:
        raise AssertionError("request cancellation was not propagated")


def main(td):
    import wp_net as N
    url="https://upload.wikimedia.org/wikipedia/commons/a/ab/CancellationFixture.jpg"
    old_learn=N._POLICY
    # Strong guard; all remote calls must terminate through explicit fakes.
    with patch.object(socket,"create_connection",side_effect=AssertionError("real network disallowed")), \
         patch.object(socket,"getaddrinfo",side_effect=AssertionError("real DNS disallowed")):
        _run(N,url,td,old_learn)
    print("RESULT PASS: 2.20.1 cooperative cancellation")


def _run(N,url,td,old_learn):
    ev=threading.Event()
    ev.set()
    with patch.object(N,"_pool_acquire") as acquire,patch.object(N,"refresh_proxy") as refresh:
        expect_cancel(N,lambda:N.http_get(url,cancel_event=ev))
        assert not acquire.called and not refresh.called
    print("PASS pre-cancel no network/proxy acquisition")

    ev=threading.Event()
    r=Resp(ev,3,blocks=256)
    conn=Conn(r)
    rate_before=dict(N.RATE_LIMITS)
    with patch.object(N,"_PROXY_OVERRIDE","DIRECT"), patch.object(N,"_LAST_PROXY_OVERRIDE","DIRECT"), \
         patch.object(N,"_pool_acquire",return_value=(conn,False)) as acquire, \
         patch.object(N,"_pool_release") as release, \
         patch.object(N,"_new_conn") as reopen, \
         patch.object(N._POLICY,"learn_direct_ok") as learned, \
         patch.object(N,"refresh_proxy") as refresh,patch.object(N,"log") as log:
        expect_cancel(N,lambda:N.http_get(url,timeout=5,retries=3,cancel_event=ev))
        assert r.read_count==3 and r.closed and conn.closed
        assert acquire.call_count==1 and not release.called and not reopen.called
        assert not learned.called and not refresh.called and not log.called
        assert N.RATE_LIMITS==rate_before
    print("PASS partial pooled response closed after 3/256 blocks; no release/rate/learning/retry")

    # Explicitly cancel before getresponse: request may already have been sent, but
    # it must not continue opening a response or be reinserted into the pool.
    ev=threading.Event()
    conn=Conn(Resp(),on_request=ev.set)
    with patch.object(N,"_pool_acquire",return_value=(conn,False)), \
         patch.object(N,"_pool_release") as release:
        expect_cancel(N,lambda:N._pool_get(url,{},None,5,cancel_event=ev))
        assert conn.requests==1 and conn.responses==0 and conn.closed and not release.called
    print("PASS cancelled between request and response")

    # A stale pooled connection must not reopen another socket after cancellation.
    ev=threading.Event()
    def stale():
        ev.set()
        raise ConnectionResetError("fake stale")
    conn=Conn(Resp(),on_request=stale)
    with patch.object(N,"_pool_acquire",return_value=(conn,True)), \
         patch.object(N,"_new_conn") as reopen,patch.object(N,"_pool_release") as release:
        expect_cancel(N,lambda:N._pool_get(url,{},None,5,cancel_event=ev))
        assert conn.closed and not reopen.called and not release.called
    print("PASS stale reused connection does not retry when cancelled")

    # Success path with a token still learns and captures complete response quota.
    ev=threading.Event()
    r=Resp(blocks=2)
    conn=Conn(r)
    with patch.object(N,"_PROXY_OVERRIDE","DIRECT"),patch.object(N,"_LAST_PROXY_OVERRIDE","DIRECT"), \
         patch.object(N,"_pool_acquire",return_value=(conn,False)), \
         patch.object(N,"_pool_release") as release,patch.object(N._POLICY,"learn_direct_ok") as learn:
        result=N.http_get(url,cancel_event=ev)
        assert result==b"x"*32 and release.call_count==1 and learn.call_count==1
        assert N.RATE_LIMITS["upload.wikimedia.org"]["remaining"]==80
    print("PASS unset token complete body is returned and ordinary success state retained")

    # Fallback urllib uses response context manager, releasing body on cancellation.
    ev=threading.Event()
    r=Resp(ev,2)
    opener=Mock()
    opener.open.return_value=r
    before=dict(N.RATE_LIMITS)
    with patch.object(N,"_opener_for",return_value=opener), \
         patch.object(N._POLICY,"learn_direct_ok") as learn,patch.object(N,"_pool_get") as pooled:
        expect_cancel(N,lambda:N._fetch_channels(url,2,2,None,[None],"upload.wikimedia.org",cancel_event=ev))
        assert r.closed and r.read_count==2 and not pooled.called and not learn.called
        assert N.RATE_LIMITS==before
    print("PASS urllib fallback context exits, no partial quota")

    # Even a raised HTTPError must not update rate/route or leak its fp once event set.
    ev=threading.Event()
    fp=io.BytesIO(b"fake")
    def fake_http_error(*_a,**_kw):
        ev.set()
        raise urllib.error.HTTPError(url,429,"fake",{"x-ratelimit-limit":"100","x-ratelimit-remaining":"0"},fp)
    opener=Mock()
    opener.open.side_effect=fake_http_error
    before=dict(N.RATE_LIMITS)
    with patch.object(N,"_opener_for",return_value=opener),patch.object(N._POLICY,"learn_direct_ok") as learn:
        expect_cancel(N,lambda:N._fetch_channels(url,2,2,None,[None],"upload.wikimedia.org",cancel_event=ev))
        assert fp.closed and N.RATE_LIMITS==before and not learn.called
    print("PASS cancelled HTTPError never publishes misleading rate/route state")

    # A fake failure enters normal backoff; event wakes sleep and prevents retry.
    ev=threading.Event()
    started=threading.Event()
    def fake_fail(*_a,**_kw):
        started.set()
        raise urllib.error.URLError(OSError("fake failure"))
    def trigger():
        assert started.wait(2)
        time.sleep(.04)
        ev.set()
    worker=threading.Thread(target=trigger)
    worker.start()
    t=time.monotonic()
    with patch.object(N,"_pool_get",side_effect=fake_fail) as fetch:
        expect_cancel(N,lambda:N._fetch_channels(url,2,5,None,[None],"upload.wikimedia.org",cancel_event=ev))
        assert fetch.call_count==1
    worker.join(2)
    assert time.monotonic()-t<.9
    print("PASS ordinary retry wait promptly cancellable; one failed attempt")

    # Local file read with token (no network), including existing legacy path.
    f=Path(td)/"local.bin"; f.write_bytes(b"q"*(N._READ_CHUNK+17))
    ev=threading.Event()
    assert N.http_get(str(f),cancel_event=ev)==f.read_bytes()
    assert N.http_get(str(f))==f.read_bytes()
    ev.set()
    expect_cancel(N,lambda:N.http_get(str(f),cancel_event=ev))
    print("PASS local read legacy/token and pre-cancel")

    # Auto route policy leader receives finally release even if cancellation happens
    # during fetch; DNS retries/logging are skipped after cancellation.
    class Policy:
        def __init__(self,leader):
            self.leader=leader
            self.waiter=threading.Event()
            self.ends=[]
        def epoch(self):return 3
        def needs_learn(self,*_a):return True
        def begin_learn(self,_host):return self.leader,self.waiter
        def end_learn(self,host,waiter):
            self.ends.append((host,waiter))
            waiter.set()
        def channel_order(self,*_a):return ["direct","proxy"]
    proxy={"http":"http://fixture.invalid:8888","https":"http://fixture.invalid:8888"}
    ev=threading.Event()
    policy=Policy(True)
    def fake_dns(*_a,**_kw):
        ev.set()
        raise urllib.error.URLError(socket.gaierror("fake dns"))
    with patch.object(N,"_POLICY",policy),patch.object(N,"_PROXY_OVERRIDE",None), \
         patch.object(N,"_LAST_PROXY_OVERRIDE",None),patch.object(N,"current_proxy",return_value=proxy), \
         patch.object(N,"refresh_proxy",return_value=proxy) as refresh,patch.object(N,"_fetch_channels",side_effect=fake_dns) as fetch, \
         patch.object(N,"log") as log:
        expect_cancel(N,lambda:N.http_get(url,cancel_event=ev))
        assert len(policy.ends)==1 and policy.waiter.is_set()
        assert fetch.call_count==1 and refresh.call_count==1 and not log.called
    print("PASS auto learn leader releases; cancellation skips DNS and proxy retries")

    # Follower can leave an unrelated leader's wait without modifying leader event.
    ev=threading.Event()
    policy=Policy(False)
    timer=threading.Timer(.06,ev.set)
    timer.start()
    t=time.monotonic()
    with patch.object(N,"_POLICY",policy),patch.object(N,"_PROXY_OVERRIDE",None), \
         patch.object(N,"_LAST_PROXY_OVERRIDE",None),patch.object(N,"current_proxy",return_value=proxy), \
         patch.object(N,"refresh_proxy",return_value=proxy),patch.object(N,"_fetch_channels") as fetch:
        expect_cancel(N,lambda:N.http_get(url,cancel_event=ev))
        assert not fetch.called and not policy.ends and not policy.waiter.is_set()
    timer.join(2)
    assert time.monotonic()-t<.9
    print("PASS learning follower wait cancellable and does not release other leader")

    # Separate proxy configuration single-flight waiter and cancelled detection leader.
    ev=threading.Event()
    waiter=threading.Event()
    t=time.monotonic()
    timer=threading.Timer(.06,ev.set)
    timer.start()
    with patch.object(N,"_PROXY_OVERRIDE",None),patch.object(N,"_LAST_PROXY_OVERRIDE",None), \
         patch.object(N,"_PROXY_EVENT",waiter),patch.object(N,"_detect_proxy") as detect:
        expect_cancel(N,lambda:N.refresh_proxy(force=True,cancel_event=ev))
        assert not detect.called and not waiter.is_set()
    timer.join(2)
    assert time.monotonic()-t<.9
    ev=threading.Event()
    def detect_and_cancel(*_a,**_k):
        ev.set()
        return proxy
    old_proxy=N._PROXY
    with patch.object(N,"_PROXY_OVERRIDE",None),patch.object(N,"_LAST_PROXY_OVERRIDE",None), \
         patch.object(N,"_PROXY_EVENT",None),patch.object(N,"_detect_proxy",side_effect=detect_and_cancel), \
         patch.object(N._POLICY,"note_proxy") as learn:
        expect_cancel(N,lambda:N.refresh_proxy(force=True,cancel_event=ev))
        assert N._PROXY_EVENT is None and N._PROXY==old_proxy and not learn.called
    print("PASS proxy refresh follower stop and leader cancels without publishing config")

    # Historical mocked signatures receive no new keyword from legacy callers.
    def legacy_fetch(url,timeout,retries,headers,channels,host,epoch=None):
        return b"legacy"
    with patch.object(N,"_PROXY_OVERRIDE","DIRECT"),patch.object(N,"_LAST_PROXY_OVERRIDE","DIRECT"), \
         patch.object(N,"_fetch_channels",legacy_fetch):
        assert N.http_get(url)==b"legacy"
    print("PASS default None does not pass keyword to legacy replacements")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="wp_v221_cancel_") as td:
        os.environ["APPDATA"]=td
        os.environ["WP_DATA_DIR"]=td
        main(td)

