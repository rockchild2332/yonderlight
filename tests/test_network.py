# -*- coding: utf-8 -*-
"""2.15 网络策略：隔离 mock 测试。禁止真实外网、禁止读用户配置。"""
import io
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

_TMP = tempfile.mkdtemp(prefix="wp_net_data_")
_APPDATA = tempfile.mkdtemp(prefix="wp_net_appdata_")
os.environ["WP_DATA_DIR"] = _TMP
os.environ["APPDATA"] = _APPDATA
for _k in list(os.environ):
    if "proxy" in _k.lower():
        os.environ.pop(_k, None)

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, detail)
        FAILS.append(name)


class _FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    @staticmethod
    def OpenKey(k, path):
        return _FakeWinreg._Key()

    @staticmethod
    def QueryValueEx(k, name):
        if name == "ProxyEnable":
            return (0,)
        raise FileNotFoundError(name)


class _Resp:
    def __init__(self, data=b"ok", url="http://example.test/", headers=None):
        self._data = data
        self.url = url
        self.headers = headers or {}

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(url, code, msg="err"):
    return urllib.error.HTTPError(url, code, msg, hdrs={}, fp=io.BytesIO(b""))


def main():
    import wp_net as N
    import wp_net_policy as P
    import wp_source_pexels as PX
    import wp_source_unsplash as US

    N.winreg = _FakeWinreg
    N.reset_net_state()

    # ---- 导入期不探测 ----
    detect_calls = []
    real_detect = N._detect_proxy

    def _spy_detect():
        detect_calls.append(time.time())
        return real_detect()

    N._detect_proxy = _spy_detect
    check("NET1 导入后尚未探测（_PROXY 为空且未记时）",
          N._PROXY is None and N._PROXY_AT == 0.0,
          f"_PROXY={N._PROXY} AT={N._PROXY_AT}")

    # ---- 本地文件零探测 ----
    local = os.path.join(_TMP, "offline.bin")
    with open(local, "wb") as f:
        f.write(b"offline-copy")
    before = len(detect_calls)
    data = N.http_get(local)
    check("NET2 本地/离线副本直接读取且零探测",
          data == b"offline-copy" and len(detect_calls) == before,
          f"data={data!r} detects={len(detect_calls) - before}")

    # ---- 强制直连：不探测、不走代理、失败也不 fallback ----
    N.reset_net_state()
    N._PROXY_OVERRIDE = "DIRECT"
    N._PROXY = {"http": "http://127.0.0.1:9", "https": "http://127.0.0.1:9"}
    seen = []

    def _direct_only(chan):
        class O:
            def open(self, req, timeout=None):
                seen.append(chan)
                raise urllib.error.URLError("direct-down")
        return O()

    old_opener = N._opener_for
    N._opener_for = _direct_only
    before = len(detect_calls)
    try:
        N.http_get("http://blocked.example/x", timeout=4, retries=1)
        raised = None
    except Exception as e:
        raised = e
    check("NET3 强制直连失败也不探测、不改走代理",
          isinstance(raised, urllib.error.URLError)
          and seen == [None]
          and len(detect_calls) == before,
          f"exc={raised!r} seen={seen} detects={len(detect_calls) - before}")

    # ---- 无显式代理时只走直连/系统路由 ----
    N.reset_net_state()
    N._detect_proxy = lambda: None
    seen.clear()

    def _ok_direct(chan):
        class O:
            def open(self, req, timeout=None):
                seen.append(chan)
                return _Resp(b"via-os", req.full_url)
        return O()

    N._opener_for = _ok_direct
    got = N.http_get("http://picsum.example/a", timeout=4, retries=1)
    check("NET4 无系统代理时只走直连（含 TUN/系统路由）",
          got == b"via-os" and seen == [None],
          f"got={got!r} seen={seen}")

    # ---- 启动后才出现代理：失败时节流刷新并重试 ----
    N.reset_net_state()
    proxy_box = {"p": None}
    N._detect_proxy = lambda: proxy_box["p"]
    seen.clear()

    def _need_proxy(chan):
        class O:
            def open(self, req, timeout=None):
                seen.append(("p" if chan else "d", timeout))
                if chan:
                    return _Resp(b"via-proxy", req.full_url)
                raise urllib.error.URLError("need-vpn")
        return O()

    N._opener_for = _need_proxy
    try:
        N.http_get("http://images.example/1", timeout=4, retries=1, _dns_retry=0)
        first = None
    except Exception as e:
        first = e
    check("NET5a 尚无代理时直连失败如实抛出",
          isinstance(first, urllib.error.URLError),
          repr(first))
    proxy_box["p"] = {"http": "http://127.0.0.1:18080",
                      "https": "http://127.0.0.1:18080"}
    N.mark_proxy_stale()
    got = N.http_get("http://images.example/1", timeout=4, retries=1, _dns_retry=0)
    check("NET5b 失败后发现新代理即可走代理救回",
          got == b"via-proxy",
          f"got={got!r} seen={seen}")

    # 同一次失败路径：请求开始无代理，失败瞬间配置已变
    N.reset_net_state()
    flips = {"n": 0}

    def _flip_detect():
        flips["n"] += 1
        if flips["n"] == 1:
            return None
        return {"http": "http://127.0.0.1:18081",
                "https": "http://127.0.0.1:18081"}

    N._detect_proxy = _flip_detect
    N._opener_for = _need_proxy
    got = N.http_get("http://cdn.example/z", timeout=4, retries=1, _dns_retry=0)
    check("NET5c 单次请求失败时发现新代理会再试一轮",
          got == b"via-proxy" and flips["n"] >= 2,
          f"got={got!r} detects={flips['n']}")

    # ---- 混合域名：A 走代理不污染 B 的直连 ----
    N.reset_net_state()
    PROXY = {"http": "http://127.0.0.1:18082", "https": "http://127.0.0.1:18082"}
    N._detect_proxy = lambda: PROXY
    order = []

    def _mixed(chan):
        class O:
            def open(self, req, timeout=None):
                host = urllib.request.urlsplit(req.full_url).hostname
                order.append((host, "p" if chan else "d"))
                if host == "blocked.example" and not chan:
                    raise urllib.error.URLError("blocked-direct")
                return _Resp(host.encode(), req.full_url)
        return O()

    N._opener_for = _mixed
    N.http_get("http://blocked.example/a", timeout=4, retries=1, _dns_retry=0)
    N.http_get("http://open.example/b", timeout=4, retries=1, _dns_retry=0)
    order.clear()
    N.http_get("http://blocked.example/a2", timeout=4, retries=1, _dns_retry=0)
    N.http_get("http://open.example/b2", timeout=4, retries=1, _dns_retry=0)
    check("NET6 混合域名：被墙 host 改代理优先，直连好的 host 仍先直连",
          order == [("blocked.example", "p"), ("open.example", "d")],
          f"order={order}")

    # API 与 CDN 分开
    N._POLICY.learn_proxy_rescued("api.example")
    check("NET7 API 与 CDN 偏好分开",
          N._POLICY.preferred("api.example") == "proxy"
          and N._POLICY.preferred("cdn.example") is None,
          f"api={N._POLICY.preferred('api.example')} cdn={N._POLICY.preferred('cdn.example')}")

    # ---- 代理换端口后偏好失效 ----
    N._detect_proxy = lambda: {"http": "http://127.0.0.1:18083",
                               "https": "http://127.0.0.1:18083"}
    N.mark_proxy_stale()
    N.refresh_proxy(force=True)
    check("NET8 代理端口变化后旧偏好清空",
          N._POLICY.preferred("blocked.example") is None,
          f"pref={N._POLICY.preferred('blocked.example')} epoch={N.net_epoch()}")

    # ---- 过期重试直连 ----
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY
    N._POLICY.learn_proxy_rescued("ttl.example")
    rec = N._POLICY.snapshot("ttl.example")
    N._POLICY._prefs["ttl.example"]["at"] = time.time() - (N._POLICY._ttl + 1)
    check("NET9 偏好过期后重试直连",
          N._POLICY.channel_order("ttl.example", True)[0] == "direct",
          f"order={N._POLICY.channel_order('ttl.example', True)} rec={rec}")

    # ---- 反方向：代理优先后直连恢复，切回直连 ----
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY
    N._POLICY.learn_proxy_rescued("recover.example")
    N._POLICY._prefs["recover.example"]["at"] = time.time() - (N._POLICY._ttl + 1)
    seen_rec = []

    def _recover(chan):
        class O:
            def open(self, req, timeout=None):
                seen_rec.append("p" if chan else "d")
                return _Resp(b"direct-ok", req.full_url)
        return O()

    N._opener_for = _recover
    got = N.http_get("http://recover.example/x", timeout=4, retries=1, _dns_retry=0)
    check("NET10 直连恢复后切回直连偏好",
          got == b"direct-ok" and seen_rec[:1] == ["d"]
          and N._POLICY.preferred("recover.example") == "direct",
          f"got={got!r} seen={seen_rec} pref={N._POLICY.preferred('recover.example')}")

    # ---- HTTP 业务错误不换代理、不学成断网 ----
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY
    http_seen = []

    def _http403(chan):
        class O:
            def open(self, req, timeout=None):
                http_seen.append("p" if chan else "d")
                raise _http_error(req.full_url, 403, "rate")
        return O()

    N._opener_for = _http403
    try:
        N.http_get("http://api.example/v1", timeout=4, retries=2, _dns_retry=0)
        herr = None
    except Exception as e:
        herr = e
    check("NET11 403 保持 HTTPError 且不换代理绕过",
          isinstance(herr, urllib.error.HTTPError) and herr.code == 403
          and http_seen == ["d"],
          f"exc={herr!r} seen={http_seen}")
    check("NET12 403 不把该 host 学成需要代理",
          N._POLICY.preferred("api.example") == "direct",
          f"pref={N._POLICY.preferred('api.example')}")

    for code in (401, 404, 429):
        http_seen.clear()

        def _http_n(chan, _code=code):
            class O:
                def open(self, req, timeout=None):
                    http_seen.append("p" if chan else "d")
                    raise _http_error(req.full_url, _code)
            return O()

        N._opener_for = _http_n
        try:
            N.http_get(f"http://api.example/{code}", timeout=4, retries=2, _dns_retry=0)
            e2 = None
        except Exception as e:
            e2 = e
        check(f"NET13 {code} 不换通道且保留 HTTPError",
              isinstance(e2, urllib.error.HTTPError) and e2.code == code
              and http_seen == ["d"],
              f"exc={e2!r} seen={http_seen}")

    # ---- 短超时不被 max(10) 抬高 ----
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY
    tos = []

    def _to(chan):
        class O:
            def open(self, req, timeout=None):
                tos.append((chan is not None, timeout))
                if not chan:
                    raise urllib.error.URLError("slow")
                return _Resp(b"p", req.full_url)
        return O()

    N._opener_for = _to
    N.http_get("http://short.example/x", timeout=6, retries=1, _dns_retry=0)
    first_to = tos[0][1] if tos else None
    check("NET14 短请求首通道超时不超过调用方 timeout，且不用 max(10)",
          first_to is not None and first_to <= 6 and first_to < 10,
          f"timeouts={tos}")

    # ---- 并发：同 host 不堆积重复探测 ----
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY
    direct_hits = []
    gate = threading.Event()

    def _slow(chan):
        class O:
            def open(self, req, timeout=None):
                if not chan:
                    direct_hits.append(time.time())
                    gate.wait(1.0)
                    raise urllib.error.URLError("slow-direct")
                return _Resp(b"ok", req.full_url)
        return O()

    N._opener_for = _slow
    results = []

    def _worker():
        try:
            results.append(N.http_get("http://burst.example/x", timeout=4,
                                      retries=1, _dns_retry=0))
        except Exception as e:
            results.append(e)

    ths = [threading.Thread(target=_worker) for _ in range(6)]
    for t in ths:
        t.start()
    time.sleep(0.15)
    gate.set()
    for t in ths:
        t.join(5)
    check("NET15 并发同 host 只让一路做直连学习",
          len(direct_hits) == 1 and results.count(b"ok") == 6,
          f"direct_hits={len(direct_hits)} results={results}")

    # ---- 切回 auto 可重新识别；周期刷新能看到代理关闭 ----
    N.reset_net_state()
    box = {"p": PROXY}
    N._detect_proxy = lambda: box["p"]
    N.refresh_proxy(force=True)
    check("NET16a 强制刷新后能看到代理",
          N.current_proxy() == PROXY, str(N.current_proxy()))
    box["p"] = None
    N._PROXY_AT = time.time() - (P.PROXY_REFRESH_SEC + 1)
    N.refresh_proxy()
    check("NET16b 间隔到期后能发现代理已关闭",
          N.current_proxy() is None, str(N.current_proxy()))

    N._PROXY_OVERRIDE = "DIRECT"
    N._detect_proxy = lambda: (_ for _ in ()).throw(AssertionError("direct probed"))
    check("NET16c 直连模式 refresh_proxy 不探测",
          N.refresh_proxy(force=True) is None)

    N._PROXY_OVERRIDE = None
    N.mark_proxy_stale()
    N._detect_proxy = lambda: PROXY
    N.refresh_proxy()
    check("NET16d 切回 auto 后可重新识别代理",
          N.current_proxy() == PROXY, str(N.current_proxy()))

    # ---- 诊断文案不泄漏地址，也不把端口活着说成网站可达 ----
    N._PROXY_OVERRIDE = None
    ok, text = N.path_status_text()
    leaked = any(s in text for s in ("127.0.0.1", "1808", "http://", "Authorization"))
    check("NET17 诊断只报通路摘要，不泄漏代理地址，且不声称网站一定可达",
          ok and (not leaked) and ("网站" in text or "系统路由" in text or "直连" in text),
          text)

    log_path = os.path.join(_TMP, "app.log")
    log_txt = open(log_path, encoding="utf-8").read() if os.path.isfile(log_path) else ""
    check("NET18 日志不写代理地址",
          "127.0.0.1:1808" not in log_txt and "http://127.0.0.1" not in log_txt,
          log_txt[-200:])

    # ---- 普通冷却随网络世代恢复，限流冷却不受影响 ----
    N.reset_net_state()
    PX.px_reset()
    US.us_reset()
    PX.px_fail()
    US.us_fail()
    PX.PX_RATE_AT = time.time()
    check("NET19a 普通失败后处于冷却",
          PX._px_cooling() and US._us_cooling() and PX._px_rate_cooling())
    N._POLICY.note_proxy(None)
    N._POLICY.note_proxy(PROXY)
    check("NET19b 网络变化后普通冷却提前结束",
          (not PX._px_cooling()) and (not US._us_cooling()),
          f"px={PX._px_cooling()} us={US._us_cooling()} epoch={N.net_epoch()}")
    check("NET19c 限流冷却不受网络变化影响",
          PX._px_rate_cooling(),
          f"rate={PX._px_rate_cooling()}")

    # ---- 刷新节流：短间隔内不重复探测 ----
    N.reset_net_state()
    n_det = {"n": 0}

    def _count_detect():
        n_det["n"] += 1
        return None

    N._detect_proxy = _count_detect
    N.refresh_proxy(force=True)
    N.refresh_proxy()
    N.refresh_proxy()
    check("NET20 未到刷新间隔不重复探测",
          n_det["n"] == 1, f"detects={n_det['n']}")

    # ---- 策略容量上限 ----
    pol = P.PathPolicy(ttl=30, cap=3)
    for i in range(5):
        pol.learn_direct_ok(f"h{i}.example")
    check("NET21 偏好表容量受限",
          pol.snapshot("h0.example") is None and pol.snapshot("h4.example") is not None,
          f"h0={pol.snapshot('h0.example')} h4={pol.snapshot('h4.example')}")

    # ---- 验收回归：leader 不得等自己的学习 Event ----
    N.reset_net_state()
    PROXY_A = {"http": "http://127.0.0.1:18090", "https": "http://127.0.0.1:18090"}
    PROXY_B = {"http": "http://127.0.0.1:18091", "https": "http://127.0.0.1:18091"}
    det_n = {"n": 0}

    def _det_ab():
        det_n["n"] += 1
        return PROXY_A if det_n["n"] == 1 else PROXY_B

    N._detect_proxy = _det_ab
    fetch_n = {"n": 0}

    def _fetch_side(url, timeout, retries, headers, channels, host, epoch=None):
        fetch_n["n"] += 1
        if fetch_n["n"] == 1:
            raise TimeoutError("first")
        return b"ok"

    old_fetch = N._fetch_channels
    N._fetch_channels = _fetch_side
    waits = []
    real_wait = threading.Event.wait

    def _rec_wait(self, timeout=None):
        waits.append(timeout)
        return real_wait(self, timeout)

    threading.Event.wait = _rec_wait
    t0 = time.time()
    try:
        got = N.http_get("https://accept.example/x", timeout=2, retries=1, _dns_retry=0)
        elapsed = time.time() - t0
        check("NET22 leader 换代理重试不得自己等自己",
              got == b"ok" and elapsed < 2.0 and not waits,
              f"got={got!r} elapsed={elapsed:.2f} waits={waits}")
    except Exception as e:
        check("NET22 leader 换代理重试不得自己等自己", False, repr(e))
    finally:
        threading.Event.wait = real_wait
        N._fetch_channels = old_fetch

    # DNS 重试同样不得等自己
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY_A
    dns_n = {"n": 0}

    def _fetch_dns(*_a, **_k):
        dns_n["n"] += 1
        if dns_n["n"] == 1:
            raise urllib.error.URLError(OSError(11001, "getaddrinfo failed"))
        return b"dns-ok"

    # URLError reason 需是 gaierror 才走 DNS 重试
    import socket as _sock

    def _fetch_dns2(url, timeout, retries, headers, channels, host, epoch=None):
        dns_n["n"] += 1
        if dns_n["n"] == 1:
            raise urllib.error.URLError(_sock.gaierror(11001, "getaddrinfo failed"))
        return b"dns-ok"

    N._fetch_channels = _fetch_dns2
    waits.clear()
    threading.Event.wait = _rec_wait
    t0 = time.time()
    try:
        got = N.http_get("https://dns.example/x", timeout=2, retries=1, _dns_retry=1)
        elapsed = time.time() - t0
        check("NET23 DNS 重试不得自己等自己",
              got == b"dns-ok" and elapsed < 3.0 and not waits,
              f"got={got!r} elapsed={elapsed:.2f} waits={waits}")
    except Exception as e:
        check("NET23 DNS 重试不得自己等自己", False, repr(e))
    finally:
        threading.Event.wait = real_wait
        N._fetch_channels = old_fetch

    # 跟随者等待受短超时约束
    N.reset_net_state()
    N._detect_proxy = lambda: PROXY_A
    N.refresh_proxy(force=True)
    hold = threading.Event()
    lead_started = threading.Event()

    def _slow_fetch(url, timeout, retries, headers, channels, host, epoch=None):
        lead_started.set()
        hold.wait(2.0)
        return b"lead"

    N._fetch_channels = _slow_fetch
    waits.clear()
    threading.Event.wait = _rec_wait
    follower_done = []

    def _leader():
        try:
            N.http_get("https://wait.example/x", timeout=2, retries=1, _dns_retry=0)
        except Exception:
            pass

    def _follower():
        lead_started.wait(1.0)
        t1 = time.time()
        try:
            N.http_get("https://wait.example/y", timeout=2, retries=1, _dns_retry=0)
        except Exception:
            pass
        follower_done.append(time.time() - t1)

    th_l = threading.Thread(target=_leader)
    th_f = threading.Thread(target=_follower)
    th_l.start()
    th_f.start()
    time.sleep(0.2)
    hold.set()
    th_l.join(3)
    th_f.join(3)
    threading.Event.wait = real_wait
    N._fetch_channels = old_fetch
    wait_cap = N._learn_wait_sec(2, 1)
    check("NET24 跟随者等待受短超时约束且小于 25s",
          waits and all((w is None) or (w <= wait_cap + 0.01) for w in waits)
          and wait_cap < 25
          and follower_done and follower_done[0] < 3.0,
          f"waits={waits} cap={wait_cap} follower={follower_done}")

    # 过期后再救回应开启新周期
    pol = P.PathPolicy(ttl=180)
    pol.learn_proxy_rescued("a", now=1)
    check("NET25a ttl=180 时 now=183 已过期",
          pol.preferred("a", now=183) is None,
          f"pref={pol.preferred('a', now=183)}")
    pol.learn_proxy_rescued("a", now=184)
    check("NET25b 过期后再次救回应刷新时间戳",
          pol.preferred("a", now=185) == "proxy",
          f"pref={pol.preferred('a', now=185)} snap={pol.snapshot('a')}")

    # 仅 http 代理时 https 不得生成假代理通道
    http_only = {"http": "http://127.0.0.1:18092"}
    ch_https = N._channels_for("https://api.example/v1", http_only)
    ch_http = N._channels_for("http://api.example/v1", http_only)
    check("NET26 https 请求在仅 http 代理时只走直连",
          ch_https == [None],
          f"channels={ch_https}")
    check("NET26b http 请求仍可使用 http 代理",
          len(ch_http) == 2 and ch_http[0] is None,
          f"channels={ch_http}")

    # 旧世代晚到不得污染新偏好
    pol2 = P.PathPolicy()
    pol2.note_proxy(PROXY_A)
    old_ep = pol2.epoch()
    pol2.note_proxy(PROXY_B)
    pol2.learn_proxy_rescued("late.example", epoch=old_ep)
    pol2.learn_direct_ok("late.example", epoch=old_ep)
    check("NET27 换端口后旧请求晚到不写入新偏好",
          pol2.preferred("late.example") is None,
          f"pref={pol2.preferred('late.example')} epoch={pol2.epoch()}")

    # SkyPixel 冷却随世代恢复；工作线程冷却拦截前机会性重检
    import wp_sources as S
    N.reset_net_state()
    S._SK_FAIL_AT = 0.0
    S._SK_FAIL_EPOCH = 0
    box = {"p": None}
    N._detect_proxy = lambda: box["p"]
    N._PROXY_OVERRIDE = None
    N.refresh_proxy(force=True)
    S.skypixel_fail()
    check("NET28a SkyPixel 失败后冷却", S._sk_cooling())
    N._POLICY.note_proxy(PROXY_A)
    check("NET28b SkyPixel 网络世代变化后普通冷却结束",
          not S._sk_cooling(),
          f"cool={S._sk_cooling()} epoch={N.net_epoch()}")

    N.reset_net_state()
    PX.px_reset()
    box["p"] = None
    N._detect_proxy = lambda: box["p"]
    N.refresh_proxy(force=True)
    PX.px_fail()
    box["p"] = PROXY_A
    N.mark_proxy_stale()
    worker_cool = {}

    def _cool_worker():
        worker_cool["before_epoch"] = N.net_epoch()
        worker_cool["cooling"] = PX._px_cooling()
        worker_cool["after_epoch"] = N.net_epoch()

    tw = threading.Thread(target=_cool_worker)
    tw.start()
    tw.join(3)
    check("NET29 工作线程在冷却拦截前机会性重检并解除普通冷却",
          worker_cool.get("cooling") is False
          and worker_cool.get("after_epoch") != worker_cool.get("before_epoch"),
          str(worker_cool))

    N.reset_net_state()
    PX.px_reset()
    PX.px_fail()
    PX.PX_RATE_AT = time.time()
    N._PROXY_OVERRIDE = "DIRECT"
    det_direct = {"n": 0}
    N._detect_proxy = lambda: det_direct.__setitem__("n", det_direct["n"] + 1) or PROXY_A

    def _cool_direct():
        worker_cool["direct"] = PX._px_cooling()
        worker_cool["rate"] = PX._px_rate_cooling()

    tw = threading.Thread(target=_cool_direct)
    tw.start()
    tw.join(3)
    check("NET30 直连模式冷却重检不探测，限流冷却保持",
          det_direct["n"] == 0 and worker_cool.get("direct") is True
          and worker_cool.get("rate") is True,
          f"detects={det_direct['n']} cool={worker_cool}")

    # 真实走 _fetch_channels，只 mock opener.open：编程错误不得重试或换通道
    N.reset_net_state()
    N._PROXY_OVERRIDE = None
    N._detect_proxy = lambda: {"https": "http://127.0.0.1:1100"}
    open_n = {"n": 0}

    def _opener_type(chan):
        class O:
            def open(self, req, timeout=None):
                open_n["n"] += 1
                raise TypeError("mock invalid params")
        return O()

    N._opener_for = _opener_type
    try:
        N.http_get("https://example.invalid/img", timeout=2, retries=2, _dns_retry=3)
        type_exc = None
    except Exception as e:
        type_exc = e
    check("NET31 opener TypeError 只 open 一次且原样抛出",
          isinstance(type_exc, TypeError) and open_n["n"] == 1,
          f"exc={type_exc!r} calls={open_n['n']}")

    val_n = {"n": 0}

    def _opener_val(chan):
        class O:
            def open(self, req, timeout=None):
                val_n["n"] += 1
                raise ValueError("mock bad value")
        return O()

    N._opener_for = _opener_val
    try:
        N.http_get("https://example.invalid/img", timeout=2, retries=2, _dns_retry=0)
        val_exc = None
    except Exception as e:
        val_exc = e
    check("NET31b opener ValueError 只 open 一次且不重探测",
          isinstance(val_exc, ValueError) and val_n["n"] == 1,
          f"exc={val_exc!r} calls={val_n['n']}")

    # 网络错误仍应换通道
    N.reset_net_state()
    N._detect_proxy = lambda: {"https": "http://127.0.0.1:1100",
                               "http": "http://127.0.0.1:1100"}
    switch_n = {"n": 0}

    def _opener_switch(chan):
        class O:
            def open(self, req, timeout=None):
                switch_n["n"] += 1
                if not chan:
                    raise urllib.error.URLError("direct-down")
                return _Resp(b"via-proxy", req.full_url)
        return O()

    N._opener_for = _opener_switch
    try:
        got = N.http_get("https://example.invalid/img", timeout=2, retries=1,
                         _dns_retry=0)
    except Exception as e:
        got = e
    check("NET31c URLError 仍换到代理通道",
          got == b"via-proxy" and switch_n["n"] == 2,
          f"got={got!r} calls={switch_n['n']}")

    # remaining=0：有效期内显示限流并跳过请求；过期后恢复
    import wp_sources as _QS
    N.reset_net_state()
    PX.px_reset()
    US.us_reset()
    old_key = _QS._source_key
    _QS._source_key = lambda p: "fake-key" if p in ("x", "n") else old_key(p)
    called = []
    old_px_get = PX.http_get
    old_us_get = US.http_get
    PX.http_get = lambda *a, **k: called.append("x") or b"{}"
    US.http_get = lambda *a, **k: called.append("n") or b"{}"
    now = time.time()
    N.RATE_LIMITS["api.pexels.com"] = {
        "limit": 200, "remaining": 0, "reset": int(now + 600), "at": now}
    N.RATE_LIMITS["api.unsplash.com"] = {
        "limit": 50, "remaining": 0, "reset": int(now + 600), "at": now}
    st_px, st_us = PX.px_status(), US.us_status()
    r_px, r_us = PX.pexels_search("sea"), US.unsplash_search("sea")
    check("NET32a remaining=0 且 reset 未到：状态含限流且非就绪",
          ("限流" in st_px and "就绪" not in st_px
           and "限流" in st_us and "就绪" not in st_us),
          f"px={st_px!r} us={st_us!r}")
    check("NET32b remaining=0 有效期内 search 不发请求",
          r_px == [] and r_us == [] and not called,
          f"px={r_px} us={r_us} called={called}")

    N.RATE_LIMITS["api.pexels.com"]["reset"] = int(now - 10)
    N.RATE_LIMITS["api.unsplash.com"]["reset"] = int(now - 10)
    st_px2, st_us2 = PX.px_status(), US.us_status()
    check("NET32c reset 过期后不再锁死，也不显示误导的就绪 0/N",
          st_px2 == "就绪" and st_us2 == "就绪",
          f"px={st_px2!r} us={st_us2!r}")

    N.RATE_LIMITS["api.pexels.com"] = {
        "limit": 200, "remaining": 0, "reset": 0, "at": now - 10}
    check("NET32d 无 reset 时短时 remaining=0 仍限流",
          "限流" in PX.px_status() and PX.pexels_random_items() == [],
          PX.px_status())
    N.RATE_LIMITS["api.pexels.com"]["at"] = now - (N.QUOTA_HOLD_SEC + 5)
    check("NET32e 无 reset 且超过有效期后恢复就绪",
          PX.px_status() == "就绪",
          PX.px_status())

    PX.px_reset()
    check("NET32f 换 KEY 清除配额快照",
          "api.pexels.com" not in N.RATE_LIMITS,
          str(N.RATE_LIMITS))

    PX.PX_RATE_AT = time.time()
    N._POLICY.note_proxy(None)
    N._POLICY.note_proxy(PROXY_A)
    check("NET32g 403/429 限流冷却不因换网失效",
          PX._px_rate_cooling() and "限流" in PX.px_status(),
          f"rate={PX._px_rate_cooling()} st={PX.px_status()}")

    class _Cap:
        url = "https://api.pexels.com/v1/search"
        headers = {"x-ratelimit-limit": "200", "x-ratelimit-remaining": "0",
                   "x-ratelimit-reset": str(int(time.time() + 300))}
    N.RATE_LIMITS.clear()
    N._capture_rate(_Cap())
    check("NET32h remaining=0 仍写入 RATE_LIMITS",
          N.RATE_LIMITS.get("api.pexels.com", {}).get("remaining") == 0,
          str(N.RATE_LIMITS))

    PX.http_get = old_px_get
    US.http_get = old_us_get
    _QS._source_key = old_key
    N._opener_for = old_opener
    N.reset_net_state()
    PX.px_reset()
    US.us_reset()
    S._SK_FAIL_AT = 0.0
    S._SK_FAIL_EPOCH = 0

    print("ALL PASS" if not FAILS else f"{len(FAILS)} FAIL(S)")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
