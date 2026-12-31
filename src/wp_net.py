# -*- coding: utf-8 -*-
"""网络层：日志、代理探测、HTTP/1.1 Keep-Alive 连接池与自动降级 http_get。"""
import contextlib, http.client, io, os, socket, ssl, threading, time
import urllib.error, urllib.parse, urllib.request
from types import SimpleNamespace
from wp_const import DATA_DIR, UA
from wp_net_policy import (
    PathPolicy, PATH_PREF_TTL,
    PROXY_REFRESH_SEC, PROXY_REFRESH_ERR_SEC, LEARN_WAIT_SEC,
    host_of, proxy_fingerprint, proxy_for_url,
)
try:
    import winreg
except ImportError:
    winreg = None


def log(msg):
    """写应用日志，单文件超 1MB 自动滚动。"""
    try:
        p = os.path.join(DATA_DIR, "app.log")
        try:
            if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
                os.replace(p, p + ".1")
        except OSError as e:
            print(f"log rotate fail: {e}")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass


def _parse_proxy_addr(srv):
    """解析代理地址（兼容裸 IPv6 与多种 scheme），返回 (host, port) 或 (None, None)。"""
    s = str(srv).strip()
    if not s:
        return None, None
    if "://" not in s:
        if s.count(":") > 1 and not s.startswith("["):
            host, _, port = s.rpartition(":")
            if host.count(":") >= 2:
                s = f"[{host}]:{port}"
        s = "http://" + s
    parts = urllib.parse.urlsplit(s)
    host = parts.hostname
    if not host:
        return None, None
    try:
        port = parts.port or 8080
    except ValueError:
        return None, None
    return host, port


def _tcp_alive(srv):
    """检测代理地址端口是否可连通（兼容裸 IPv6 与多种 scheme）。"""
    try:
        host, port = _parse_proxy_addr(srv)
        if not host:
            return False
        conns = socket.create_connection((host, port), timeout=0.8)
        conns.close()
        return True
    except Exception:
        return False


def _detect_proxy(*, cancel_event=None):
    """探测环境变量与 Windows 系统代理并验活，返回代理字典或 None。"""
    def _as_tunnel(p):
        host, port = _parse_proxy_addr(p)
        if not host:
            return None
        _h = f"[{host}]" if ":" in host else host
        return f"http://{_h}:{port}"

    def _probe(addr):
        _check_cancelled(cancel_event)
        alive = _tcp_alive(addr)
        _check_cancelled(cancel_event)
        return alive

    for v in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        _check_cancelled(cancel_event)
        p = os.environ.get(v, "").strip()
        if not p or not _probe(p):
            continue
        t = _as_tunnel(p)
        if t:
            return {"http": t, "https": t}

    # 2) Windows 注册表
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            enable = winreg.QueryValueEx(k, "ProxyEnable")[0]
            if enable:
                srv = winreg.QueryValueEx(k, "ProxyServer")[0]
                if srv and "=" in srv:
                    got = {}
                    for seg in srv.split(";"):
                        if "=" not in seg:
                            continue
                        proto, _, addr = seg.partition("=")
                        proto = proto.strip().lower()
                        addr = addr.strip().replace("http://", "")
                        if proto in ("http", "https") and addr and _probe(addr):
                            got[proto] = _as_tunnel(addr)
                    if got:
                        return got
                elif srv and _probe(srv):
                    t = _as_tunnel(srv)
                    if t:
                        return {"http": t, "https": t}
    except RequestCancelled:
        raise
    except Exception:
        pass
    return None


_PROXY = None
_PROXY_OVERRIDE = None
_LAST_PROXY_OVERRIDE = None
_PROXY_AT = 0.0
_PROXY_ERR_AT = 0.0
_PROXY_LOCK = threading.Lock()
_PROXY_EVENT = None
_POLICY = PathPolicy()
DIRECT_FAILS_TTL = PATH_PREF_TTL
_PROXY_SEM = threading.Semaphore(8)
RATE_LIMITS = {}
_RATE_LOCK = threading.Lock()
_RATE_SINK = threading.local()

_MAX_HTTP_BYTES = 50 * 1024 * 1024
_READ_CHUNK = 65536


class RequestCancelled(Exception):
    """Cooperative request cancellation; not a transport or HTTP failure."""


def _check_cancelled(event):
    if event is not None and event.is_set():
        raise RequestCancelled("request cancelled")


def _cancel_call(fn, *args, cancel_event=None, **kwargs):
    # Preserve the historical signatures of default-path mocks and callers.
    _check_cancelled(cancel_event)
    if cancel_event is not None:
        kwargs["cancel_event"] = cancel_event
    return fn(*args, **kwargs)


def _cancel_sleep(delay, event):
    if event is None:
        time.sleep(delay)
    elif event.wait(delay):
        raise RequestCancelled("request cancelled")


def _cancel_wait(waiter, timeout, event):
    if event is None:
        waiter.wait(timeout)
        return
    deadline = time.monotonic() + timeout
    while not waiter.is_set():
        _check_cancelled(event)
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        waiter.wait(min(0.05, rem))
    _check_cancelled(event)


class _ResponseLimitError(urllib.error.URLError):
    """远程响应体超过安全字节上限，不应重试或切换通道。"""


@contextlib.contextmanager
def capture_rate_isolated():
    """隔离当前线程的配额头写入，避免 verify_key 污染或覆盖全局 RATE_LIMITS。"""
    sink = {}
    prev = getattr(_RATE_SINK, "target", None)
    _RATE_SINK.target = sink
    try:
        yield sink
    finally:
        _RATE_SINK.target = prev


def _set_resp_timeout(resp, rem):
    """同步调整响应底层 socket 超时，使其不超过剩余总预算。"""
    fp = getattr(resp, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        try:
            sock.settimeout(max(0.05, rem))
            return True
        except OSError:
            return False
    return False


def _read_bounded(resp, deadline, max_bytes=None, *, cancel_event=None):
    """分块限幅读取远程 HTTP 响应体，超字节上限或总超时预算抛 URLError。"""
    _check_cancelled(cancel_event)
    if max_bytes is None:
        max_bytes = _MAX_HTTP_BYTES
    hdrs = getattr(resp, "headers", None)
    if hdrs is not None and hasattr(hdrs, "get"):
        cl = hdrs.get("Content-Length")
        if cl is not None:
            try:
                cl_i = int(cl)
            except ValueError:
                cl_i = None
            if cl_i is not None and cl_i > max_bytes:
                raise _ResponseLimitError(
                    f"响应体过大({cl_i // 1048576}MB > {max_bytes // 1048576}MB)")
    chunks = []
    total = 0
    read_fn = getattr(resp, "read1", None) or resp.read
    while True:
        _check_cancelled(cancel_event)
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise urllib.error.URLError("响应读取超过总超时预算")
        _set_resp_timeout(resp, rem)
        single_shot = False
        try:
            chunk = read_fn(_READ_CHUNK)
        except TypeError:
            _check_cancelled(cancel_event)
            chunk = resp.read()
            single_shot = True
        except TimeoutError as e:
            _check_cancelled(cancel_event)
            if time.monotonic() + 0.05 >= deadline:
                raise urllib.error.URLError("响应读取超过总超时预算") from e
            raise
        _check_cancelled(cancel_event)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise _ResponseLimitError(
                f"响应体超过上限({max_bytes // 1048576}MB)")
        chunks.append(chunk)
        if single_shot:
            break
    _check_cancelled(cancel_event)
    return b"".join(chunks)

_SSL_CTX = None
_SSL_CTX_LOCK = threading.Lock()


def _get_ssl_ctx():
    """加锁懒加载默认 SSL 上下文，避免冷导入阶段遍历系统根证书库。"""
    global _SSL_CTX
    ctx = _SSL_CTX
    if ctx is not None:
        return ctx
    with _SSL_CTX_LOCK:
        if _SSL_CTX is None:
            _SSL_CTX = ssl.create_default_context()
        return _SSL_CTX


_POOL_LOCK = threading.Lock()
_CONN_POOL = {}
_POOL_MAX_PER_KEY = 6
_POOL_MAX_KEYS = 32
_POOL_IDLE_TTL = 45.0
_MAX_REDIRECTS = 5
_STALE_CONN_ERRORS = (
    http.client.RemoteDisconnected,
    http.client.BadStatusLine,
    BrokenPipeError,
    ConnectionResetError,
    ConnectionAbortedError,
    ssl.SSLEOFError,
)


def _new_conn(key, timeout):
    proxy_url, scheme, host, port = key
    if proxy_url:
        p = urllib.parse.urlsplit(proxy_url)
        ph, pp = p.hostname, (p.port or 8080)
        if scheme == "https":
            conn = http.client.HTTPSConnection(ph, pp, timeout=timeout, context=_get_ssl_ctx())
            conn.set_tunnel(host, port)
            return conn
        return http.client.HTTPConnection(ph, pp, timeout=timeout)
    if scheme == "https":
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=_get_ssl_ctx())
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _close_quiet(conn):
    try:
        conn.close()
    except Exception:
        pass


def _pool_acquire(key, timeout):
    now = time.monotonic()
    stale = []
    chosen = None
    with _POOL_LOCK:
        bucket = _CONN_POOL.get(key)
        if bucket:
            alive = []
            for c, ts in bucket:
                if (now - ts) > _POOL_IDLE_TTL or c.sock is None:
                    stale.append(c)
                else:
                    alive.append((c, ts))
            if alive:
                chosen, _ = alive.pop()
            if alive:
                _CONN_POOL[key] = alive
            else:
                _CONN_POOL.pop(key, None)
    for c in stale:
        _close_quiet(c)
    if chosen is not None:
        chosen.timeout = timeout
        if chosen.sock is not None:
            try:
                chosen.sock.settimeout(timeout)
            except OSError:
                _close_quiet(chosen)
                return _new_conn(key, timeout), False
        return chosen, True
    return _new_conn(key, timeout), False


def _pool_release(key, conn):
    if conn.sock is None:
        _close_quiet(conn)
        return
    now = time.monotonic()
    drop = []
    with _POOL_LOCK:
        for k in list(_CONN_POOL.keys()):
            if k == key:
                continue
            b = _CONN_POOL[k]
            kept = []
            for c, ts in b:
                if (now - ts) > _POOL_IDLE_TTL or c.sock is None:
                    drop.append(c)
                else:
                    kept.append((c, ts))
            if kept:
                _CONN_POOL[k] = kept
            else:
                _CONN_POOL.pop(k, None)
        bucket = _CONN_POOL.get(key, [])
        alive = []
        for c, ts in bucket:
            if (now - ts) > _POOL_IDLE_TTL or c.sock is None:
                drop.append(c)
            else:
                alive.append((c, ts))
        if len(alive) < _POOL_MAX_PER_KEY:
            alive.append((conn, now))
        else:
            drop.append(conn)
        if alive:
            _CONN_POOL[key] = alive
        else:
            _CONN_POOL.pop(key, None)
        if len(_CONN_POOL) > _POOL_MAX_KEYS:
            victims = sorted(
                (k for k in _CONN_POOL if k != key),
                key=lambda k: max((ts for _, ts in _CONN_POOL[k]), default=0.0),
            )
            for vk in victims[: len(_CONN_POOL) - _POOL_MAX_KEYS]:
                for c, _ in _CONN_POOL.pop(vk, ()):
                    drop.append(c)
    for c in drop:
        _close_quiet(c)


def _pool_clear():
    conns = []
    with _POOL_LOCK:
        for bucket in _CONN_POOL.values():
            conns.extend(c for c, _ in bucket)
        _CONN_POOL.clear()
    for c in conns:
        _close_quiet(c)


def _sync_override_pool():
    """感知外部直接修改 _PROXY_OVERRIDE（如切直连/切回自动），及时清空连接池。"""
    global _LAST_PROXY_OVERRIDE
    cur = _PROXY_OVERRIDE
    if cur != _LAST_PROXY_OVERRIDE:
        with _PROXY_LOCK:
            changed = cur != _LAST_PROXY_OVERRIDE
            if changed:
                _LAST_PROXY_OVERRIDE = cur
        if changed:
            _pool_clear()


def _capture_rate(r):
    try:
        hd = {k.lower(): v for k, v in r.headers.items()}
        lim, rem = hd.get("x-ratelimit-limit"), hd.get("x-ratelimit-remaining")
        if lim not in (None, "") and rem not in (None, ""):
            host = r.url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
            info = {"limit": int(lim), "remaining": int(rem),
                    "reset": int(hd.get("x-ratelimit-reset") or 0),
                    "at": time.time()}
            sink = getattr(_RATE_SINK, "target", None)
            if sink is not None:
                sink[host] = info
            else:
                with _RATE_LOCK:
                    RATE_LIMITS[host] = info
    except Exception:
        pass


class _StripAuthOnCrossHost(urllib.request.HTTPRedirectHandler):
    """跨源重定向时剥离敏感认证头（按 scheme/host/默认端口三元组判定同源）。"""

    @staticmethod
    def _origin(url):
        s = urllib.parse.urlsplit(url)
        scheme = (s.scheme or "").lower()
        host = (s.hostname or "").lower()
        if s.port:
            port = s.port
        elif scheme == "https":
            port = 443
        elif scheme == "http":
            port = 80
        else:
            port = None
        return (scheme, host, port)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        nr = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nr is not None:
            try:
                if self._origin(req.full_url) != self._origin(newurl):
                    for k in list(nr.headers.keys()):
                        if k.lower() in ("authorization", "proxy-authorization", "cookie"):
                            del nr.headers[k]
            except ValueError:
                pass
        return nr


def _opener_for(use_proxy):
    handlers = [urllib.request.ProxyHandler(use_proxy if use_proxy else {})]
    handlers.append(_StripAuthOnCrossHost())
    return urllib.request.build_opener(*handlers)


_DEFAULT_OPENER_FOR = _opener_for
_ORIG_BUILD_OPENER = urllib.request.build_opener


def _pool_get(url, req_headers, chan, timeout, *, cancel_event=None):
    """使用 HTTP/1.1 Keep-Alive 连接池执行 GET，支持重试陈旧连接、安全重定向与限幅读。"""
    hdrs = dict(req_headers)
    if not any(k.lower() == "connection" for k in hdrs):
        hdrs["Connection"] = "keep-alive"
    cur_url = url
    deadline = time.monotonic() + max(float(timeout) * 2.0, 0.2)
    for hop in range(_MAX_REDIRECTS + 1):
        _check_cancelled(cancel_event)
        parts = urllib.parse.urlsplit(cur_url)
        scheme = (parts.scheme or "").lower()
        host = parts.hostname
        if scheme not in ("http", "https") or not host:
            raise urllib.error.URLError(f"unsupported url: {cur_url}")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError as e:
            raise urllib.error.URLError(f"invalid url port: {cur_url}") from e
        proxy_url = chan.get(scheme) if isinstance(chan, dict) else None
        if proxy_url and scheme == "http":
            target = urllib.parse.urlunsplit(
                (parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))
        else:
            target = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        key = (proxy_url, scheme, host, port)

        conn, reused = _pool_acquire(key, timeout)
        resp = None
        try:
            _check_cancelled(cancel_event)
            conn.request("GET", target, headers=hdrs)
            _check_cancelled(cancel_event)
            resp = conn.getresponse()
            body = _cancel_call(_read_bounded, resp, deadline, cancel_event=cancel_event)
            _check_cancelled(cancel_event)
        except _STALE_CONN_ERRORS:
            _close_quiet(conn)
            if cancel_event is not None:
                _close_quiet(resp)
                _check_cancelled(cancel_event)
            if not reused:
                raise
            _check_cancelled(cancel_event)
            conn = _new_conn(key, timeout)
            resp = None
            try:
                _check_cancelled(cancel_event)
                conn.request("GET", target, headers=hdrs)
                _check_cancelled(cancel_event)
                resp = conn.getresponse()
                body = _cancel_call(_read_bounded, resp, deadline, cancel_event=cancel_event)
                _check_cancelled(cancel_event)
            except Exception:
                _close_quiet(conn)
                if cancel_event is not None:
                    _close_quiet(resp)
                    _check_cancelled(cancel_event)
                raise
        except Exception:
            _close_quiet(conn)
            if cancel_event is not None:
                _close_quiet(resp)
                _check_cancelled(cancel_event)
            raise

        if not resp.will_close:
            _pool_release(key, conn)
        else:
            _close_quiet(conn)

        _check_cancelled(cancel_event)
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location")
            if loc:
                if hop >= _MAX_REDIRECTS:
                    raise urllib.error.HTTPError(
                        cur_url, resp.status, "Too many redirects",
                        resp.headers, io.BytesIO(body))
                next_url = urllib.parse.urljoin(cur_url, loc)
                next_parts = urllib.parse.urlsplit(next_url)
                next_scheme = (next_parts.scheme or "").lower()
                if next_scheme not in ("http", "https") or not next_parts.hostname:
                    raise urllib.error.URLError("unsupported redirect scheme")
                try:
                    _ = next_parts.port
                    diff_origin = (
                        _StripAuthOnCrossHost._origin(cur_url)
                        != _StripAuthOnCrossHost._origin(next_url)
                    )
                except ValueError as e:
                    raise urllib.error.URLError(f"invalid redirect port: {next_url}") from e
                if diff_origin:
                    for k in list(hdrs.keys()):
                        if k.lower() in ("authorization", "proxy-authorization", "cookie"):
                            del hdrs[k]
                cur_url = next_url
                continue

        if resp.status >= 400:
            raise urllib.error.HTTPError(
                cur_url, resp.status, resp.reason, resp.headers, io.BytesIO(body))

        _check_cancelled(cancel_event)
        _capture_rate(SimpleNamespace(url=cur_url, headers=resp.headers))
        return body

    raise urllib.error.URLError("too many redirects")


def net_epoch():
    """网络配置世代，代理变更后递增。"""
    return _POLICY.epoch()


def current_proxy():
    """当前可用代理字典或 None，不触发探测。"""
    ovr = _PROXY_OVERRIDE
    if ovr == "DIRECT":
        return None
    if isinstance(ovr, dict):
        return ovr
    return _PROXY


def mark_proxy_stale():
    """标记代理缓存过期，下次 auto 请求时重新探测。"""
    global _PROXY_AT, _PROXY_ERR_AT
    with _PROXY_LOCK:
        _PROXY_AT = 0.0
        _PROXY_ERR_AT = 0.0


def reset_net_state():
    """清空代理缓存、通路偏好及 Keep-Alive 空闲连接池。"""
    global _PROXY, _PROXY_AT, _PROXY_ERR_AT, _PROXY_EVENT, _PROXY_OVERRIDE, _LAST_PROXY_OVERRIDE
    with _PROXY_LOCK:
        _PROXY = None
        _PROXY_AT = 0.0
        _PROXY_ERR_AT = 0.0
        _LAST_PROXY_OVERRIDE = None
        ev = _PROXY_EVENT
        _PROXY_EVENT = None
    if ev is not None:
        ev.set()
    _PROXY_OVERRIDE = None
    _POLICY.reset()
    _pool_clear()


def refresh_proxy(*, force=False, on_error=False, cancel_event=None):
    """按需重读系统代理配置，并发调用合并为一次探测。"""
    global _PROXY, _PROXY_AT, _PROXY_ERR_AT, _PROXY_EVENT
    _check_cancelled(cancel_event)
    _sync_override_pool()
    if _PROXY_OVERRIDE == "DIRECT":
        return None
    now = time.time()
    waiter = None
    my_ev = None
    with _PROXY_LOCK:
        if on_error:
            fresh = (_PROXY_ERR_AT and (now - _PROXY_ERR_AT) < PROXY_REFRESH_ERR_SEC
                     and not force)
        else:
            fresh = _PROXY_AT and (now - _PROXY_AT) < PROXY_REFRESH_SEC and not force
        if fresh:
            return _PROXY
        if _PROXY_EVENT is not None:
            waiter = _PROXY_EVENT
        else:
            my_ev = threading.Event()
            _PROXY_EVENT = my_ev
    if waiter is not None:
        _cancel_wait(waiter, 8.0, cancel_event)
        return _PROXY
    found = None
    try:
        found = _cancel_call(_detect_proxy, cancel_event=cancel_event)
        _check_cancelled(cancel_event)
        with _PROXY_LOCK:
            _check_cancelled(cancel_event)
            _PROXY = found
            _PROXY_AT = time.time()
            if on_error:
                _PROXY_ERR_AT = _PROXY_AT
        changed = _POLICY.note_proxy(found)
        if changed:
            _pool_clear()
            log("network proxy config changed")
        return found
    finally:
        with _PROXY_LOCK:
            if _PROXY_EVENT is my_ev:
                _PROXY_EVENT = None
        if my_ev is not None:
            my_ev.set()


def maybe_refresh_proxy_config():
    """工作线程机会性重检代理，主线程与强制直连不探测。"""
    if threading.current_thread() is threading.main_thread():
        return current_proxy()
    if _PROXY_OVERRIDE == "DIRECT":
        return None
    return refresh_proxy()


QUOTA_HOLD_SEC = 3600.0


def quota_snapshot_valid(host, now=None):
    """配额快照是否仍在有效期内。"""
    with _RATE_LOCK:
        raw = RATE_LIMITS.get(host)
        d = dict(raw) if isinstance(raw, dict) else None
    if not isinstance(d, dict):
        return False
    now = time.time() if now is None else now
    try:
        at = float(d.get("at") or 0)
        reset = int(d.get("reset") or 0)
    except (TypeError, ValueError):
        return False
    if reset >= 1_000_000_000:
        return now < reset
    if reset > 0 and at:
        return now < (at + reset)
    if at:
        return (now - at) < QUOTA_HOLD_SEC
    return False


def quota_exhausted(host, now=None):
    """配额快照有效且 remaining=0。"""
    if not quota_snapshot_valid(host, now=now):
        return False
    with _RATE_LOCK:
        raw = RATE_LIMITS.get(host)
        d = dict(raw) if isinstance(raw, dict) else {}
    try:
        return int(d.get("remaining")) == 0
    except (TypeError, ValueError):
        return False


def ordinary_cooling(fail_at, fail_epoch, cool_sec):
    """普通网络失败冷却判定，网络世代变更时提前结束。"""
    if not fail_at or net_epoch() != fail_epoch:
        return False
    if (time.time() - fail_at) >= cool_sec:
        return False
    maybe_refresh_proxy_config()
    if net_epoch() != fail_epoch:
        return False
    return (time.time() - fail_at) < cool_sec


def path_status_text():
    """返回脱敏后的通路状态摘要。"""
    if _PROXY_OVERRIDE == "DIRECT":
        return True, "强制直连（不使用系统代理）"
    if current_proxy():
        return True, "已检测到系统代理端口可连（网站是否可达见下方实测）"
    return True, "未配置系统代理，按系统路由访问"


def _is_http_error(ex):
    return isinstance(ex, urllib.error.HTTPError)


def _is_transport_error(ex):
    if _is_http_error(ex):
        return False
    return isinstance(ex, (urllib.error.URLError, OSError, http.client.HTTPException))


def _is_dns_error(ex):
    if isinstance(ex, socket.gaierror):
        return True
    return (isinstance(ex, urllib.error.URLError)
            and isinstance(getattr(ex, "reason", None), socket.gaierror))


def _channel_timeout(timeout, last_channel):
    timeout = float(timeout)
    if last_channel:
        return timeout
    half = timeout / 2.0
    return min(timeout, max(2.0, half) if timeout >= 2.0 else timeout)


def _local_size_guard(url):
    try:
        size = os.stat(url).st_size
    except OSError:
        return
    if size > 50 * 1024 * 1024:
        raise OSError(f"本地文件过大({size // 1048576}MB > 50MB)，拒绝整读: {url}")


def _learn_wait_sec(timeout, retries):
    t = max(0.1, float(timeout))
    budget = t * 2.0 + 0.4 * max(0, max(1, int(retries)) - 1) + 0.5
    return min(LEARN_WAIT_SEC, budget)


def _channels_for(url, proxy):
    host = host_of(url)
    usable = proxy_for_url(url, proxy)
    order = _POLICY.channel_order(host, bool(usable))
    return [usable if step == "proxy" else None for step in order]


def _fetch_channels(url, timeout, retries, headers, channels, host, epoch=None, *, cancel_event=None):
    """按通道顺序抓取；HTTP 业务错误立即抛出，不换通道绕过。"""
    last = None
    _keep = None
    use_pool = (
        _opener_for is _DEFAULT_OPENER_FOR
        and urllib.request.build_opener is _ORIG_BUILD_OPENER
    )

    def _rank_exc(e):
        if isinstance(e, urllib.error.HTTPError):
            return 3
        if isinstance(e, urllib.error.URLError):
            return 2
        return 1

    direct_connect_failed = False
    for ci, chan in enumerate(channels):
        _check_cancelled(cancel_event)
        last_channel = ci == len(channels) - 1
        to = _channel_timeout(timeout, last_channel)
        atts = max(1, retries) if last_channel else 1
        for i in range(atts):
            _check_cancelled(cancel_event)
            last_try = last_channel and (i == atts - 1)
            try:
                req_headers = {"User-Agent": UA}
                if headers:
                    for k, v in headers.items():
                        req_headers[k] = v
                if use_pool:
                    data = _cancel_call(_pool_get, url, req_headers, chan, to, cancel_event=cancel_event)
                else:
                    req = urllib.request.Request(url, headers=req_headers)
                    deadline = time.monotonic() + max(float(to) * 2.0, 0.2)
                    _check_cancelled(cancel_event)
                    with _opener_for(chan).open(req, timeout=to) as r:
                        data = _cancel_call(_read_bounded, r, deadline, cancel_event=cancel_event)
                        _check_cancelled(cancel_event)
                        _capture_rate(r)
                _check_cancelled(cancel_event)
                if chan and direct_connect_failed:
                    _POLICY.learn_proxy_rescued(host, epoch=epoch)
                elif not chan:
                    _POLICY.learn_direct_ok(host, epoch=epoch)
                return data
            except Exception as ex:
                if cancel_event is not None and cancel_event.is_set() and _is_http_error(ex):
                    _close_quiet(ex)
                _check_cancelled(cancel_event)
                if _is_http_error(ex):
                    _capture_rate(ex)
                    if chan:
                        if direct_connect_failed:
                            _POLICY.learn_proxy_http(host, epoch=epoch)
                    else:
                        _POLICY.learn_direct_ok(host, epoch=epoch)
                    raise
                if isinstance(ex, _ResponseLimitError):
                    raise
                if not _is_transport_error(ex):
                    raise
                if not chan:
                    direct_connect_failed = True
                if _keep is None or _rank_exc(ex) >= _rank_exc(_keep):
                    _keep = ex
                last = _keep
                if not last_try:
                    _cancel_sleep(0.4 * (i + 1), cancel_event)
    _check_cancelled(cancel_event)
    if last is None:
        raise RuntimeError("http_get: no attempt")
    raise last


def http_get(url, timeout=20, retries=2, headers=None, _dns_retry=3,
             _proxy_retry=1, *, cancel_event=None):
    """抓取 URL 或本地文件路径，支持自动直连/代理学习与瞬态重试。"""
    _check_cancelled(cancel_event)
    if url and not url.startswith(("http://", "https://")):
        if not os.path.isfile(url):
            raise OSError(f"本地文件不存在: {url}")
        _local_size_guard(url)
        with open(url, "rb") as f:
            if cancel_event is None:
                return f.read()
            return _read_bounded(f, float("inf"), cancel_event=cancel_event)

    _sync_override_pool()
    host = host_of(url)
    dns_left = int(_dns_retry)
    proxy_left = int(_proxy_retry)
    while True:
        _check_cancelled(cancel_event)
        _sync_override_pool()
        auto = False
        if _PROXY_OVERRIDE == "DIRECT":
            proxy = None
        elif isinstance(_PROXY_OVERRIDE, dict):
            proxy = _PROXY_OVERRIDE
        else:
            _cancel_call(refresh_proxy, cancel_event=cancel_event)
            proxy = current_proxy()
            auto = True

        usable = proxy_for_url(url, proxy)
        epoch = _POLICY.epoch()
        leader = False
        learn_ev = None
        try:
            _check_cancelled(cancel_event)
            if auto and usable and _POLICY.needs_learn(host, True):
                leader, learn_ev = _POLICY.begin_learn(host)
                if not leader and learn_ev is not None:
                    _cancel_wait(learn_ev, _learn_wait_sec(timeout, retries), cancel_event)
                    proxy = current_proxy()
                    usable = proxy_for_url(url, proxy)
                    epoch = _POLICY.epoch()
            _check_cancelled(cancel_event)
            channels = _channels_for(url, proxy) if usable else [None]
            if _PROXY_OVERRIDE == "DIRECT":
                channels = [None]
            try:
                return _cancel_call(_fetch_channels, url, timeout, retries, headers,
                                    channels, host, epoch=epoch, cancel_event=cancel_event)
            except Exception as ex:
                if cancel_event is not None and cancel_event.is_set() and _is_http_error(ex):
                    _close_quiet(ex)
                _check_cancelled(cancel_event)
                if _is_http_error(ex) or isinstance(ex, _ResponseLimitError):
                    raise
                if not _is_transport_error(ex):
                    raise
                last = ex
                retry = False
                if auto and proxy_left > 0:
                    before = proxy_fingerprint(proxy)
                    _cancel_call(refresh_proxy, on_error=True, cancel_event=cancel_event)
                    _check_cancelled(cancel_event)
                    after_proxy = current_proxy()
                    if proxy_fingerprint(after_proxy) != before:
                        proxy_left -= 1
                        retry = True
                _check_cancelled(cancel_event)
                if (not retry) and _is_dns_error(last) and dns_left > 0:
                    _shown = getattr(last, "reason", last)
                    log(f"dns fail ({_shown}), retry in 1s ({dns_left} left)")
                    _cancel_sleep(1, cancel_event)
                    dns_left -= 1
                    retry = True
                if retry:
                    continue
                raise last
        finally:
            if leader:
                _POLICY.end_learn(host, learn_ev)
