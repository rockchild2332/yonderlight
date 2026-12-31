"""Cross-surface local/private source isolation and EXIF orientation."""
import io
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image
from public_media_fixture import item

with tempfile.TemporaryDirectory(prefix="wp_source_scope_") as td:
    os.environ["WP_DATA_DIR"] = os.environ["APPDATA"] = td
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import wp_grid_view as grid
    import wp_apply as apply
    import wp_sources as sources
    import wp_library as lib
    import wp_caption_source as caption
    import wp_i18n
    import wp_preview as preview
    import wp_preview_cache as cache
    from wp_interactive_image import decode_rgb

    local = Path(td) / "portrait.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (80, 40), (10, 210, 10)).save(local, "JPEG", exif=exif)
    data = local.read_bytes()
    remote = item("PublicSource")
    mapped = dict(remote, local_path=str(local), _offline=True, _local_sid="l123")
    missing = dict(remote, _offline=True)
    assert cache.classify_image_request({"sid":"n123"},"") == "invalid_remote"
    assert apply.resolve_download_url(mapped, 80, 40) == str(local)
    assert apply.resolve_download_url(missing, 80, 40) == ""
    assert sources.source_page_url({"sid":"l123", "full":str(local)}) == str(local)
    assert sources.source_page_url({"sid":"n_legacy", "full":"https://example.invalid/photo"}) == ""
    with patch.object(lib,"http_get",side_effect=AssertionError("offline requested remote")) as fetch:
        try:
            lib._read_item_bytes(missing)
        except lib.PinFavoriteError:
            pass
        else:
            raise AssertionError("missing local was accepted")
        assert not fetch.called
    remote_fav = dict(remote, _src="fav", _offline=False)
    assert sources.source_page_url(remote_fav) == remote["source_page"]
    assert not caption.public_page(remote_fav)  # no legacy provider caption lookup
    assert apply.resolve_download_url(remote_fav, 80, 40) == remote["full"]
    with patch.object(lib,"http_get",return_value=data) as fetch:
        assert lib._read_item_bytes(remote_fav) == data and fetch.call_args.args == (remote["full"],)
    assert not caption.public_page(missing)
    with patch.object(wp_i18n, "_ensure_caption_pool", side_effect=AssertionError("offline translation")):
        assert not wp_i18n.resolve_item_caption_async(missing, lambda *_:None, lang="zh")
    print("PASS missing local apply/pin blocked; verified Commons page only; legacy URL and offline caption/translation blocked")

    assert decode_rgb(data, threading.Event(), orient=True).size == (40,80)
    assert preview._decode_hi(data, 100, 100, orient=True).size == (40,80)
    print("PASS local EXIF 6 orientation fixed in hero and lightbox")

    callbacks = []
    app = NS(card_w=80, card_h=40, _ui=callbacks.append)
    controller = grid.GridController(app)
    controller._cur_gen = lambda: 1
    controller.thumb_still_wanted = lambda card: True
    card = NS(_bind_gen=1,_grid_idx=None,item=mapped)
    remote_thumb = Path(sources.thumb_path(remote["sid"]))
    remote_thumb.parent.mkdir(parents=True, exist_ok=True)
    legacy_thumb = remote_thumb.with_name(remote["sid"] + "@640.jpg")
    legacy_thumb.write_bytes(b"old potentially contaminated remote thumbnail")
    assert sources.load_cached_thumb(remote["sid"]) is None
    remote_thumb.write_bytes(b"new remote data")
    assert remote_thumb.name.endswith("@640-v222.jpg")
    with patch.object(grid, "load_cached_thumb", side_effect=AssertionError("local read remote thumb")) as cached, \
         patch.object(grid, "http_get", side_effect=AssertionError("local fetched remote")) as fetch, \
         patch.object(grid, "build_card_normal", return_value=Image.new("RGB",(80,40))) as bake:
        controller.load_thumb(mapped, card, gen=1)
        assert callbacks and not cached.called and not fetch.called and bake.call_count == 1
        r,g,b = bake.call_args.args[0].getpixel((10,10))
        assert g > r and g > b
        controller.load_thumb(missing, card, gen=1)
        assert not cached.called and not fetch.called and bake.call_count == 1
    assert remote_thumb.read_bytes() == b"new remote data"
    assert legacy_thumb.read_bytes() == b"old potentially contaminated remote thumbnail"
    print("PASS white grid local mapping skips same-SID cache and network, no write")
    # Only recognized old/new thumbnail files are GC candidates. Old namespace is not copied.
    foreign = remote_thumb.with_name("do-not-delete.jpg")
    foreign.write_bytes(b"foreign")
    with patch.object(sources,"THUMB_CACHE_MAX",0), patch.object(sources,"THUMB_CACHE_BYTES",0), patch.object(sources,"_GC_PENDING",sources._GC_EVERY-1):
        sources._gc_thumb_cache()
    assert not remote_thumb.exists() and not legacy_thumb.exists() and foreign.read_bytes() == b"foreign"
    print("PASS cache migration and safe count/bytes GC leave foreign files untouched")
print("RESULT ALL PASS")
