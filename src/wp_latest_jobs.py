# -*- coding: utf-8 -*-
"""Small lazy latest-wins worker pool for interactive artwork requests."""
import threading


class LatestJobPool:
    def __init__(self, workers=2, name="wp-latest"):
        self._workers = max(1, int(workers))
        self._name = name
        self._condition = threading.Condition()
        self._pending = None
        self._threads = []
        self._active = self._replaced = 0

    def _run(self):
        while True:
            with self._condition:
                while self._pending is None:
                    self._condition.wait()
                _, fn, args = self._pending
                self._pending = None
                self._active += 1
            try:
                fn(*args)
            except Exception:
                # The submitting loader owns error reporting and UI dispatch.
                pass
            finally:
                with self._condition:
                    self._active -= 1
                # Do not retain a closed widget/owner while the worker idles.
                _, fn, args = None, None, None

    def submit(self, owner, fn, *args):
        with self._condition:
            if self._pending is not None:
                self._replaced += 1
            self._pending = (owner, fn, args)
            if not self._threads:
                for i in range(self._workers):
                    th = threading.Thread(target=self._run, name=f"{self._name}-{i+1}", daemon=True)
                    self._threads.append(th)
                    th.start()
            self._condition.notify()

    def cancel(self, owner):
        with self._condition:
            if self._pending is not None and self._pending[0] is owner:
                self._pending = None
                return True
            return False

    def stats(self):
        with self._condition:
            return {"workers": len(self._threads), "active": self._active,
                    "pending": int(self._pending is not None), "replaced": self._replaced}
