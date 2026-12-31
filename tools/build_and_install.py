# -*- coding: utf-8 -*-
"""Same candidate chain as verify_release --build, then install that candidate."""
from __future__ import annotations

import os
import subprocess
import sys

_TOOLS = os.path.dirname(os.path.abspath(__file__))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import verify_release as vr  # noqa: E402

_INSTALL = os.path.join(_TOOLS, "install_candidate.py")


def root_ready():
    return (os.path.isfile(os.path.join(vr._ROOT, vr._EXE_NAME))
            and os.path.isdir(os.path.join(vr._ROOT, "_internal")))


def main():
    if vr.run_all_tests():
        print("[FAIL] tests failed; skip build and install")
        return 1
    try:
        candidate = vr.build_candidate()
        vr.verify_candidate_version(candidate)
        vr.smoke_candidate(candidate)
    except Exception as exc:
        print("[FAIL]", exc)
        return 1
    proc = subprocess.run([sys.executable, _INSTALL, candidate])
    if proc.returncode:
        print("[FAIL] install failed, exit=%s" % proc.returncode)
        return 1
    if not root_ready():
        print("[FAIL] root EXE or _internal missing after install")
        return 1
    print("[OK] installed this-round candidate:")
    print(candidate)
    return 0


if __name__ == "__main__":
    sys.exit(main())
