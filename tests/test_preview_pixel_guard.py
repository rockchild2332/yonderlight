"""Image header protection without allocating a decompression-bomb raster."""
import os,sys,tempfile,threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
with tempfile.TemporaryDirectory(prefix="wp_pixel_guard_") as td:
    os.environ["WP_DATA_DIR"]=td
    os.environ["APPDATA"]=td
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
    import wp_interactive_image as guard
    for shape in ((7680,4320),(12000,6000),(12000,6666)):
        guard.check_preview_pixels(SimpleNamespace(size=shape))
    for shape in ((0,400),(10000,10000),(16000,9000)):
        try:
            guard.check_preview_pixels(SimpleNamespace(size=shape))
        except ValueError:pass
        else:raise AssertionError(shape)
    class HugeHeader:
        size=(20000,9000)
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def convert(self,*_):raise AssertionError("pixels decoded before guard")
    with patch.object(guard.Image,"open",return_value=HugeHeader()):
        try:guard.decode_rgb(b"fake header",threading.Event())
        except ValueError:pass
        else:raise AssertionError("oversized interactive image decoded")
    print("PASS accepted 8K/12K headers, rejected oversized header before RGB allocation")
print("RESULT ALL PASS")
