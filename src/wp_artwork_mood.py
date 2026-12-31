# -*- coding: utf-8 -*-
"""Offline, color/lighting-aware editorial micro-captions. No object/place inference."""
import hashlib

_PHRASES = {
    "amber": [
        ("微暖的光穿过深色轮廓，像一页被时间慢慢染黄的胶片。", "Warm light drifts through dark contours, like a slowly aged frame of film."),
        ("低饱和的暖色停在画面里，仿佛一封未寄出的旧明信片。", "Muted warmth lingers in the frame, like a postcard never sent."),
        ("深浅交叠的暖灰之间，时光放慢了自己的脚步。", "Time slows between the layers of warm, muted light."),
    ],
    "warm": [
        ("暖色沿着画面轻轻铺开，明暗之间还留有一点余温。", "Warm tones spread gently, leaving a trace of heat between light and shadow."),
        ("柔和的橙金色调把光影收拢，像把一刻温暖留在纸上。", "Gentle amber tones gather the light, holding a warm moment on paper."),
        ("光线在温润的色彩中停留，给静止的画面添了一点呼吸。", "Light rests in warm colors, giving the still frame room to breathe."),
    ],
    "cool": [
        ("冷色在画面深处渐次展开，一切都像隔着清透的玻璃。", "Cool tones unfold into distance, as though seen through clear glass."),
        ("蓝与灰轻轻交叠，安静像一层薄雾，留在光影之间。", "Blue and gray overlap softly; stillness settles between light and shadow."),
        ("清冷的色调留出大片呼吸，让目光慢慢沉入画面。", "Cool color leaves room to breathe, drawing the eye gently inward."),
    ],
    "green": [
        ("绿色在光影间舒展开来，带来一份不疾不徐的宁静。", "Green tones unfold through the light, bringing a quiet, unhurried calm."),
        ("一抹清润的绿穿过明暗层次，让画面保留自然的呼吸。", "A fresh green runs through layers of light and shadow, letting the frame breathe."),
    ],
    "dark": [
        ("深色缓缓收拢，细微的亮部像沉静画面里的一点回声。", "Dark tones gather softly; small highlights echo within the quiet frame."),
        ("厚重的阴影让光显得更珍贵，目光在明暗交界处停留。", "Dense shadows make the light feel precious, holding the eye at their edge."),
    ],
    "light": [
        ("浅色与光相互映照，留白像一口轻而长的呼吸。", "Pale tones reflect the light, leaving space for a long, gentle breath."),
        ("明亮的色彩让画面舒展开来，轻盈中留着一点静谧。", "Bright tones open up the frame, leaving a quiet note within its lightness."),
    ],
    "contrast": [
        ("明暗的距离拉开了画面的节奏，静中有一股不动声色的张力。", "Light and dark set the rhythm, with a quiet tension inside the frame."),
        ("亮处与深色彼此呼应，像一段有停顿的旋律。", "Highlights and shadows answer one another, like a melody with pauses."),
    ],
    "vivid": [
        ("饱满的色彩在同一瞬间相遇，让日常也有了鲜明的节奏。", "Rich colors meet in a single moment, lending the frame a vivid rhythm."),
        ("色彩层层展开，画面在静止中保留着跳动的生命力。", "Colors unfold in layers, leaving a pulse of life within the still image."),
    ],
    "neutral": [
        ("低声的色调把画面留给目光，平静中自有细腻的层次。", "Quiet tones leave room for the eye, revealing subtle layers in the stillness."),
        ("色彩与明暗缓缓交织，画面像一段没有旁白的片刻。", "Color and light slowly intertwine, a moment without narration."),
        ("光影不急于表达，只在留白与细节之间静静展开。", "Light and shadow unfold quietly between open space and detail."),
    ],
}

def artwork_mood_kind(image):
    """Downsample the actual rendered pixels and classify only observable tone."""
    thumb = image.resize((40, 25)).convert("RGB")
    pixels = list(thumb.getdata())
    luminance = sorted((r*299+g*587+b*114)/1000 for r,g,b in pixels)
    n = len(pixels)
    avg = sum(luminance)/n
    span = luminance[int(n*.9)] - luminance[int(n*.1)]
    sat = sum((max(rgb)-min(rgb))/max(1,max(rgb)) for rgb in pixels)/n
    warm = sum(r-b for r,g,b in pixels)/n
    green = sum(g-max(r,b) for r,g,b in pixels)/n
    if warm >= 12 and sat <= .40: return "amber"
    if warm >= 20: return "warm"
    if green >= 9: return "green"
    if warm <= -14: return "cool"
    if avg < 74: return "dark"
    if avg > 184 and sat < .45: return "light"
    if span > 130: return "contrast"
    if sat > .53: return "vivid"
    return "neutral"

def artwork_mood_caption(image, sid="", lang="zh"):
    kind = artwork_mood_kind(image)
    index = int.from_bytes(hashlib.blake2s((kind+str(sid)).encode("utf-8"),digest_size=2).digest(),"big")
    pair = _PHRASES[kind][index % len(_PHRASES[kind])]
    return pair[1 if lang == "en" else 0]
