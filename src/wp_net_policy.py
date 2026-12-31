# -*- coding: utf-8 -*-
"""按域名的通路偏好：线程安全、容量受限、带时效。锁内不做 I/O。"""
import threading
import time
from collections import OrderedDict

PATH_PREF_TTL = 180.0          # 偏好过期后重试直连
PATH_PREF_MAX = 64             # 最多记住这么多 host，超出淘汰最久未用
PROXY_REFRESH_SEC = 20.0       # auto 模式重读 env/系统代理的间隔（15–30s）
PROXY_REFRESH_ERR_SEC = 5.0    # 网络错误时允许提前刷新，但仍节流
LEARN_WAIT_SEC = 25.0          # 并发等待同 host 学习结果的上限


def proxy_fingerprint(proxy):
    """把代理配置收成可比较指纹。空配置视为无显式代理。"""
    if not proxy:
        return ()
    if isinstance(proxy, dict):
        return tuple(sorted((str(k), str(v)) for k, v in proxy.items() if v))
    return (("override", str(proxy)),)


def host_of(url):
    """通路偏好按 hostname 分开；API 与 CDN 自然落在不同 host。"""
    try:
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower()
        return host
    except Exception:
        return ""


def scheme_of(url):
    try:
        from urllib.parse import urlsplit
        return (urlsplit(url).scheme or "").lower()
    except Exception:
        return ""


def proxy_for_url(url, proxy):
    """只在代理字典覆盖该 URL 协议时才视为有代理通道。
    仅有 http 代理时，https 请求不能再假装多一条代理路。"""
    if not proxy:
        return None
    if not isinstance(proxy, dict):
        return proxy
    scheme = scheme_of(url)
    if scheme and proxy.get(scheme):
        return proxy
    return None


class PathPolicy:
    """每个 host 独立记住 direct / proxy。直连好的站点不受其它域名污染。"""

    def __init__(self, ttl=PATH_PREF_TTL, cap=PATH_PREF_MAX):
        self._lock = threading.Lock()
        self._ttl = float(ttl)
        self._cap = int(cap)
        self._prefs = OrderedDict()     # host -> {"pref": "direct"|"proxy", "at": ts}
        self._fp = None
        self._fp_ready = False
        self._epoch = 0
        self._inflight = {}             # host -> Event
        self._tls = threading.local()   # 当前线程持有的学习 Event，避免等自己

    def epoch(self):
        with self._lock:
            return self._epoch

    def note_proxy(self, proxy):
        """代理指纹变化时清空偏好并抬世代。首次登记不算变化。"""
        fp = proxy_fingerprint(proxy)
        with self._lock:
            if not self._fp_ready:
                self._fp_ready = True
                self._fp = fp
                return False
            if fp == self._fp:
                return False
            self._fp = fp
            self._prefs.clear()
            self._epoch += 1
            pending = list(self._inflight.values())
            self._inflight.clear()
        for ev in pending:
            ev.set()
        return True

    def preferred(self, host, now=None):
        """返回仍有效的偏好；过期的 proxy 偏好视为未知，以便重试直连。"""
        if not host:
            return None
        now = time.time() if now is None else now
        with self._lock:
            rec = self._prefs.get(host)
            if not rec:
                return None
            self._prefs.move_to_end(host)
            if now - rec["at"] > self._ttl:
                if rec["pref"] == "proxy":
                    return None
                return rec["pref"]
            return rec["pref"]

    def channel_order(self, host, has_proxy, now=None):
        if not has_proxy:
            return ("direct",)
        pref = self.preferred(host, now=now)
        if pref == "proxy":
            return ("proxy", "direct")
        return ("direct", "proxy")

    def needs_learn(self, host, has_proxy, now=None):
        if not has_proxy or not host:
            return False
        return self.preferred(host, now=now) is None

    def _touch(self, host, pref, now, refresh_stamp):
        rec = self._prefs.get(host)
        if rec and rec["pref"] == pref and not refresh_stamp:
            self._prefs.move_to_end(host)
            return
        self._prefs[host] = {"pref": pref, "at": now}
        self._prefs.move_to_end(host)
        while len(self._prefs) > self._cap:
            self._prefs.popitem(last=False)

    def _epoch_ok(self, epoch):
        return epoch is None or epoch == self._epoch

    def learn_direct_ok(self, host, now=None, epoch=None):
        """直连成功或直连已拿到 HTTP 响应：该 host 走直连。"""
        if not host:
            return
        now = time.time() if now is None else now
        with self._lock:
            if not self._epoch_ok(epoch):
                return
            self._touch(host, "direct", now, refresh_stamp=True)

    def learn_proxy_rescued(self, host, now=None, epoch=None):
        """直连连通失败、现有代理救回：尽快改走代理。
        同一周期内后续救回不续期；TTL 过期后的新救回必须重记时间戳。"""
        if not host:
            return
        now = time.time() if now is None else now
        with self._lock:
            if not self._epoch_ok(epoch):
                return
            rec = self._prefs.get(host)
            if rec and rec["pref"] == "proxy" and (now - rec["at"] <= self._ttl):
                self._prefs.move_to_end(host)
                return
            self._touch(host, "proxy", now, refresh_stamp=True)

    def learn_proxy_http(self, host, now=None, epoch=None):
        """代理通道拿到 HTTP 响应（含 4xx）：代理通路本身可达。"""
        self.learn_proxy_rescued(host, now=now, epoch=epoch)

    def snapshot(self, host):
        with self._lock:
            rec = self._prefs.get(host)
            return dict(rec) if rec else None

    def begin_learn(self, host):
        """同 host 只让一个请求做通路学习。返回 (is_leader, event)。
        若本线程已是该 host 的 leader，直接视为 leader，避免递归重试等自己。"""
        held = getattr(self._tls, "held", None)
        with self._lock:
            ev = self._inflight.get(host)
            if ev is not None:
                if held is ev:
                    return True, ev
                return False, ev
            ev = threading.Event()
            self._inflight[host] = ev
        self._tls.held = ev
        self._tls.host = host
        return True, ev

    def owns_learn(self, host):
        held = getattr(self._tls, "held", None)
        if held is None:
            return False
        with self._lock:
            return self._inflight.get(host) is held

    def end_learn(self, host, ev=None):
        held = getattr(self._tls, "held", None)
        token = ev if ev is not None else held
        with self._lock:
            cur = self._inflight.get(host)
            if token is not None and cur is not token:
                popped = None
            else:
                popped = self._inflight.pop(host, None)
        if held is token:
            self._tls.held = None
            self._tls.host = None
        if popped is not None:
            popped.set()

    def reset(self):
        with self._lock:
            self._prefs.clear()
            self._fp = None
            self._fp_ready = False
            self._epoch = 0
            pending = list(self._inflight.values())
            self._inflight.clear()
        for ev in pending:
            ev.set()
