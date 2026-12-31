# -*- coding: utf-8 -*-
"""2.20 image optimization regression gate; synthetic images, no GUI or network."""
import io
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageStat, JpegImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
LANCZOS = Image.Resampling.LANCZOS


def old_cover(image, size, radius, bg=None):
    from wp_render import _rounded_mask
    w, h = max(2, int(size[0])), max(2, int(size[1]))
    pic = image.convert("RGB")
    scale = max(w / max(1, pic.width), h / max(1, pic.height))
    nw, nh = max(w, int(pic.width * scale)), max(h, int(pic.height * scale))
    pic = pic.resize((nw, nh), LANCZOS)
    x, y = (nw - w) // 2, (nh - h) // 2
    pic = pic.crop((x, y, x + w, y + h))
    mask = _rounded_mask((w, h), radius=radius)
    if bg is None:
        rgba = pic.convert("RGBA")
        rgba.putalpha(mask)
        return rgba
    out = Image.new("RGB", (w, h), bg)
    out.paste(pic, (0, 0), mask)
    return out


def old_decode(data, w, h):
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        hi = im.convert("RGB")
    hi.thumbnail((w, h), LANCZOS)
    return hi


def pixels_diff(a, b):
    assert a.size == b.size, (a.size, b.size)
    assert a.mode == b.mode, (a.mode, b.mode)
    diff = ImageChops.difference(a, b)
    stats = ImageStat.Stat(diff)
    return (tuple(round(x, 5) for x in stats.mean),
            tuple(int(x[1]) for x in stats.extrema))


def make_blocks(size):
    w, h = size
    image = Image.new("RGB", size, "#344966")
    d = ImageDraw.Draw(image)
    for y in range(0, h, 29):
        d.rectangle((0, y, w - 1, min(h - 1, y + 9)),
                    fill=((3*y+31) % 256, (7*y+81) % 256, (13*y+71) % 256))
    for x in range(0, w, 89):
        d.rectangle((x, h//9, min(w - 1, x + 23), 3*h//5),
                    fill=((3*x+44) % 256, (11*x+55) % 256, (7*x+66) % 256))
    d.rectangle((w//7, h//4, w//3, 3*h//7), fill="#c58d54")
    d.rectangle((2*w//3, h//3, 6*w//7, 3*h//4), fill="#819abb")
    return image


def make_detail(size):
    w,h = size
    im = Image.new("RGB",size)
    pix = im.load()
    for y in range(h):
        for x in range(w):
            pix[x,y] = (int(255*x/w), int(255*y/h), ((x//5+y//9)%2)*192)
    return im


def encoded(im, fmt, **kwargs):
    stream = io.BytesIO()
    im.save(stream, fmt, **kwargs)
    return stream.getvalue()


def verify_cover(fn):
    cases = [
        ("ordinary", make_blocks((960,640)), (400,256)),
        ("panoramic", make_blocks((2800,300)), (400,256)),
        ("portrait", make_blocks((300,2800)), (400,256)),
        ("odd-wide-detail", make_detail((1703,211)), (333,423)),
        ("odd-tall-detail", make_detail((801,1001)), (1000,641)),
        ("smaller-source", make_blocks((67,39)), (103,85)),
        ("RGBA-source", make_blocks((173,203)).convert("RGBA"), (100,71)),
        ("RGBA-large", make_blocks((901,651)).convert("RGBA"), (317,199)),
        ("small-palette-detail", make_detail((204,158)).convert("P",palette=Image.Palette.ADAPTIVE,colors=24), (277,96)),
    ]
    for name, source, size in cases:
        pristine = source.tobytes()
        for bg in (None, (17,23,31)):
            actual, expect = fn(source,size,24,bg), old_cover(source,size,24,bg)
            means, maxima = pixels_diff(actual,expect)
            # Resampling coefficient rounding can differ at crop boundaries.
            # Bound visual error on stress patterns, not byte equality.
            assert max(means[:3]) <= 1.5, (name,bg,means,maxima)
            assert max(maxima[:3]) <= 35, (name,bg,means,maxima)
            iw,ih=source.size
            w,h=size
            scale=max(w/iw,h/ih)
            if iw*ih<=300000 and max(w,int(iw*scale))*max(h,int(ih*scale))<=800000:
                assert actual.tobytes()==expect.tobytes(), (name,"small legacy path")
            if bg is None:
                assert means[3] == 0 and maxima[3] == 0
                assert actual.getpixel((0,0))[3] == 0
                assert actual.getpixel((size[0]//2,size[1]//2))[3] == 255
            else:
                assert actual.getpixel((0,0)) == bg
            print("PASS cover",name,"transparent" if bg is None else "background",
                  "MAE",means,"max",maxima)
        assert source.tobytes() == pristine, name

    # Identifiable center region: a wide strip with left/red, center/green, right/blue.
    # The zoomed center display must not stretch or shift in either axis.
    strip = Image.new("RGB",(1001,131),"red")
    ImageDraw.Draw(strip).rectangle((401,0,600,130),fill=(0,220,0))
    ImageDraw.Draw(strip).rectangle((601,0,1000,130),fill="blue")
    center = fn(strip,(101,99),14)
    assert center.getpixel((50,49)) == (0,220,0,255)
    assert center.getpixel((5,49))[:3]==(0,220,0)
    assert center.getpixel((95,49))[:3]==(0,220,0)
    print("PASS cover center crop is centered and preserves region")


def verify_decode(fn):
    raw = encoded(make_blocks((4001,2801)),"JPEG",quality=90,subsampling=0)
    old = old_decode(raw,960,600)
    drafts = []
    original_draft = JpegImagePlugin.JpegImageFile.draft

    def track_draft(self, *a, **k):
        # Verify that Pillow's native JPEG draft path is exercised by production code.
        drafts.append(self.size)
        return original_draft(self,*a,**k)

    with patch.object(JpegImagePlugin.JpegImageFile, "draft", track_draft):
        new = fn(raw,960,600)
    assert drafts and drafts[0] == (4001,2801), drafts
    means, maxima = pixels_diff(new,old)
    # Draft resampling of this deterministic textured source is allowed minor error.
    assert max(means) <= 2.0 and max(maxima) <= 40, (means,maxima)
    assert new.width <= 960 and new.height <= 600
    assert new.getpixel((0,0)) is not None # independently owned after input closes
    print("PASS RGB JPEG draft",old.size,new.size,"MAE",means,"max",maxima)

    small = encoded(make_blocks((113,57)),"JPEG",quality=93)
    actual = fn(small,300,200)
    assert actual.size == (113,57)
    assert pixels_diff(actual,old_decode(small,300,200)) == ((0.0,0.0,0.0),(0,0,0))
    print("PASS RGB JPEG small source not upscaled")

    original = make_blocks((317,227))
    pal = original.quantize(colors=32)
    rgba = original.convert("RGBA")
    rgba.putalpha(Image.linear_gradient("L").resize(rgba.size))
    fixtures = [
        ("RGB PNG",original,"PNG"),
        ("RGBA PNG",rgba,"PNG"),
        ("P PNG",pal,"PNG"),
        ("1-bit PNG",original.convert("1"),"PNG"),
        ("L JPEG",original.convert("L"),"JPEG"),
        ("CMYK JPEG",original.convert("CMYK"),"JPEG"),
    ]
    for name,im,fmt in fixtures:
        payload = encoded(im,fmt)
        with patch.object(JpegImagePlugin.JpegImageFile, "draft",
                          side_effect=AssertionError("non-RGB JPEG draft attempted")):
            a = fn(payload,120,83)
        b = old_decode(payload,120,83)
        assert pixels_diff(a,b) == ((0.0,0.0,0.0),(0,0,0)), name
        print("PASS legacy non-RGB-JPEG behavior",name,a.size,"exact pixels")
    for invalid in (b"not an image", raw[:-1000]):
        try:
            fn(invalid,960,600)
        except (OSError,ValueError):
            pass
        else:
            raise AssertionError("corrupt image accepted")
    print("PASS invalid and truncated image rejected")


def main():
    with tempfile.TemporaryDirectory(prefix="wp_v220_images_") as td:
        os.environ["APPDATA"] = td
        os.environ["WP_DATA_DIR"] = td
        from wp_hero_view import _fit_cover_rounded
        from wp_preview import _decode_hi
        verify_cover(_fit_cover_rounded)
        verify_decode(_decode_hi)
    print("RESULT PASS: 2.20 image optimizations")


if __name__ == "__main__":
    main()

