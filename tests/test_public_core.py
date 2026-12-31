# -*- coding: utf-8 -*-
"""Public release: generic code, atomic storage and corrupt-context regressions."""
import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="yonder_public_core_") as directory:
    base = Path(directory)
    for name in ("data", "appdata", "wall"):
        (base / name).mkdir()
    os.environ.update(WP_DATA_DIR=str(base / "data"), APPDATA=str(base / "appdata"), WP_TRIAL_WALL_DIR=str(base / "wall"))
    sys.path.insert(0, str(ROOT / "src"))
    import wp_const as C
    import wp_settings as S
    import wp_sources as sources
    import wp_public_policy as policy

    assert C.APP_NAME == "YonderlightPublic" and C.PUBLIC_EDITION
    assert C.APP_USER_MODEL_ID == "Echo.Yonderlight.Public"
    assert set(sources.SOURCES) == {"l", "w"}
    assert (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0] == f"# {C.APP_DISPLAY} v{C.APP_VERSION}"
    assert set(S.FAV_PREFIXES) == {"l", "w"}
    for f in (ROOT / "src").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert len(text.splitlines()) < 950, f.name
        tree = ast.parse(text, filename=f.name)
        assert not any(isinstance(n, ast.ExceptHandler) and n.type is None for n in ast.walk(tree)), f.name
        assert not any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)), f.name
    print("PASS explicit public identity, registry, source line/AST and README version gates")

    dst = base / "atomic.bin"
    dst.write_bytes(b"ORIGINAL")
    try:
        with C.atomic_write(dst, "wb") as out:
            out.write(b"PARTIAL")
            raise RuntimeError("synthetic failure")
    except RuntimeError:
        pass
    else:
        raise AssertionError("atomic error silently swallowed")
    assert dst.read_bytes() == b"ORIGINAL" and not list(base.glob("atomic.bin.tmp.*"))
    def cancel_replace():
        raise RuntimeError("synthetic cancellation")
    try:
        with C.atomic_write(dst, "wb", before_replace=cancel_replace) as out:
            out.write(b"CANCELLED")
    except RuntimeError:
        pass
    else:
        raise AssertionError("cancelled replacement was committed")
    assert dst.read_bytes() == b"ORIGINAL" and not list(base.glob("atomic.bin.tmp.*"))
    with C.atomic_write(dst, "wb") as out:
        out.write(b"COMPLETE")
    assert dst.read_bytes() == b"COMPLETE"
    print("PASS atomic write rollback, pre-replace cancellation and no temp artifacts")

    previous = {"wall_dir": str(base / "wall"), "favorites": ["l123"], "interval_min": 47,
                "auto_rotate": False, "ui_lang": "en"}
    assert S.save_settings(previous)
    loaded = S.load_settings()
    assert loaded["favorites"] == ["l123"] and loaded["interval_min"] == 47
    # Restore a malformed primary from its valid backup, with no real user records.
    Path(S.SETTINGS_FILE).write_text("[invalid", encoding="utf-8")
    recovered = S.load_settings()
    assert recovered["favorites"] == ["l123"] and recovered["interval_min"] == 47
    # Protect old provider and credential records from imports into public settings.
    poisoned = dict(previous, favorites=["l123", "p999", "x999", "n999", "k999", "b999"], sources={"x": {"key": "synthetic"}})
    assert S.save_settings(poisoned)
    public = S.load_settings()
    assert public["favorites"] == ["l123"] and public["sources"] == {}
    print("PASS public persistence, old-source/credential isolation and backup recovery")
print("RESULT ALL PASS")
