# -*- coding: utf-8 -*-
"""Real Tk showcase and offline image-aware caption placement regression."""
import os,sys,tempfile,time
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageDraw
root_path=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root_path/"src"))
with tempfile.TemporaryDirectory(prefix="wp_caption_layout_") as td:
    os.environ["WP_DATA_DIR"]=td
    os.environ["APPDATA"]=td
    os.environ["WP_UI_LANG"]="en"
    import tkinter as tk
    import wp_theme, wp_i18n, wp_util
    import wp_caption_view as cvmod
    from wp_hero_view import VinylShowcaseController
    from wp_artwork_mood import artwork_mood_kind, artwork_mood_caption
    # Network and translation are not part of this geometry test.
    cvmod.resolve_item_caption_async=lambda *args,**kwargs:False
    if hasattr(cvmod,"resolve_public_caption_async"):
        cvmod.resolve_public_caption_async=lambda *args,**kwargs:False
    tkroot=tk.Tk()
    tkroot.title("Echo artwork caption layout verification")
    wp_theme.apply_palette("dark")
    wp_i18n.set_lang("en")
    app=SimpleNamespace(root=tkroot,st={"interval_min":60},anim=None,_ui=lambda fn:fn())
    showcase=VinylShowcaseController(app)
    stage=showcase.build_stage(tkroot)
    stage.pack(fill="both",expand=True)
    showcase._load_main_artwork=lambda item:None
    # Artwork data is a generated local fixture; never calls a real photo site.
    item={"sid":"fixture_a","label":"Golden tones","author":"Fixture"}
    showcase._items=[item]
    showcase._update_meta(item)
    warm=Image.new("RGB",(480,300),(154,128,101))
    cool=Image.new("RGB",(480,300),(75,112,168))
    assert artwork_mood_kind(warm)!=artwork_mood_kind(cool)
    assert artwork_mood_caption(warm,"same","en")!=artwork_mood_caption(cool,"same","en")
    assert artwork_mood_caption(warm,"same","zh")==artwork_mood_caption(warm,"same","zh")
    for width,height in ((1260,740),(900,650),(1450,850)):
        tkroot.geometry(f"{width}x{height}+40+40")
        tkroot.update()
        size=showcase._target_main_size()
        test_art=warm.resize(size)
        d=ImageDraw.Draw(test_art)
        d.rectangle((0,int(size[1]*.72),size[0],size[1]),fill=(70,61,53))
        showcase._present_main(test_art,showcase._main_gen,dissolve=False)
        tkroot.update()
        # Feed the current canvas size after reserved footer settles.
        size=showcase._target_main_size()
        showcase._present_main(warm.resize(size),showcase._main_gen,dissolve=False)
        tkroot.update()
        canvas=showcase._main_cv
        label=showcase._caption.label
        and_bbox=canvas.bbox(showcase._main_img_id)
        bottom=canvas.winfo_rooty()+and_bbox[3]
        gap=label.winfo_rooty()-bottom
        art_center=canvas.winfo_rootx()+(and_bbox[0]+and_bbox[2])/2
        cap_center=label.winfo_rootx()+label.winfo_width()/2
        print("geometry",width,height,"image-bottom",bottom,"label-y",label.winfo_rooty(),"gap",gap,"caption",label.cget("text"))
        assert label.master is canvas.master
        assert label.winfo_ismapped() and gap>=0 and gap<60, (gap, and_bbox)
        assert abs(art_center-cap_center)<=3, (art_center, cap_center)
        assert "Curated" not in label.cget("text") and "unfold…" not in label.cget("text")
        assert label.winfo_rooty()+label.winfo_height() <= stage.winfo_rooty()+stage.winfo_height()
    # True photo description is not rewritten into a mood line.
    described={"sid":"fixture_desc","label":"Scene","desc":"Morning light on a quiet lake.","author":"Fixture"}
    showcase._items=[described];showcase._update_meta(described)
    showcase._present_main(cool.resize(showcase._target_main_size()),showcase._main_gen,dissolve=False)
    assert showcase._caption.label.cget("text")=="Morning light on a quiet lake."
    wp_i18n.set_lang("zh")
    item={"sid":"fixture_zh","label":"场景","author":"示例"}
    showcase._items=[item];showcase._update_meta(item)
    showcase._present_main(cool.resize(showcase._target_main_size()),showcase._main_gen,dissolve=False)
    text=showcase._caption.label.cget("text")
    assert any("\u4e00" <= c <= "\u9fff" for c in text),text
    # Optional render for local visual QA, captured only from this isolated window.
    if os.environ.get("WP_CAPTURE_CAPTION"):
        from PIL import ImageGrab
        tkroot.update();tkroot.lift();tkroot.update();time.sleep(.2)
        x,y=tkroot.winfo_rootx(),tkroot.winfo_rooty()
        ImageGrab.grab(bbox=(x,y,x+tkroot.winfo_width(),y+tkroot.winfo_height())).save(os.environ["WP_CAPTURE_CAPTION"])
    # A slow old image may not be shown underneath new metadata.
    previous=showcase._main_gen
    showcase._items=[item,described]
    showcase._idx=0
    showcase._prefetch_filmstrip=lambda:None
    showcase.select(1)
    assert showcase._main_img_id is None and showcase._main_pil is None
    showcase._present_main(warm.resize(showcase._target_main_size()),previous,dissolve=False)
    assert showcase._main_img_id is None
    # Empty results invalidate every previous image job; old replies cannot resurrect art.
    previous=showcase._main_gen
    showcase.set_items([])
    assert showcase._caption.label.cget("text")=="" and showcase._main_img_id is None
    showcase._present_main(cool.resize(showcase._target_main_size()),previous,dissolve=False)
    assert showcase._main_img_id is None and showcase._main_pil is None
    showcase.reset_state()
    tkroot.destroy()
print("RESULT ALL PASS: actual caption below image, resize alignment, bilingual fallback, source description")
