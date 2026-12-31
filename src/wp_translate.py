# -*- coding: utf-8 -*-
"""中英搜索词典、在线释义与作品导览短句双向翻译模块。"""
from collections import OrderedDict
import json
import re
import sys
import threading
import time
import urllib.parse

_EN_QUERY_CACHE = {}
_CAPTION_CACHE = OrderedDict()
_CAPTION_CACHE_LOCK = threading.Lock()
_CAPTION_CACHE_MAX = 256
_CAPTION_TIMEOUT = 2.5
_RE_WS = re.compile(r"\s+")

_CN_EN = {
    "山": "mountain", "山脉": "mountain range", "山峰": "mountain peak", "雪山": "snow mountain",
    "雪峰": "snowy peak", "日照金山": "golden mountain sunrise",
    "山岳": "mountain", "高原": "plateau landscape", "峡谷": "canyon", "丘陵": "hills landscape",
    "海": "ocean", "海洋": "ocean", "海滩": "beach", "沙滩": "sandy beach", "海浪": "ocean waves",
    "岛": "island", "岛屿": "island", "珊瑚": "coral reef", "潜水": "underwater diving",
    "湖": "lake", "湖泊": "lake", "池塘": "pond", "瀑布": "waterfall", "河流": "river",
    "溪": "stream creek", "冰川": "glacier", "冰": "ice", "雪": "snow", "雪景": "snowscape",
    "冬天": "winter", "冬季": "winter landscape", "霜": "frost",
    "森林": "forest", "树林": "trees forest", "树": "tree", "竹林": "bamboo forest",
    "草原": "grassland", "草地": "meadow", "花": "flowers", "花朵": "flowers", "樱花": "cherry blossom",
    "玫瑰": "rose", "莲花": "lotus", "向日葵": "sunflower", "植物": "plants",
    "沙漠": "desert", "戈壁": "desert dunes", "沙丘": "sand dunes", "岩石": "rocks landscape",
    "星空": "starry night sky", "夜空": "night sky", "星": "stars", "银河": "milky way galaxy",
    "极光": "aurora", "北极光": "aurora borealis", "月亮": "moon", "日": "sun",
    "日出": "sunrise", "日落": "sunset", "黄昏": "dusk", "黎明": "dawn", "朝霞": "morning glow",
    "晚霞": "evening glow", "云": "clouds", "云海": "sea of clouds", "雾": "fog mist",
    "彩虹": "rainbow", "闪电": "lightning", "雷暴": "thunderstorm", "雨": "rain",
    "天气": "weather dramatic", "春天": "spring", "春季": "spring flowers", "夏天": "summer",
    "夏季": "summer beach", "秋天": "autumn", "秋季": "autumn foliage", "落叶": "fallen leaves",
    "城市": "city skyline", "都市": "city street", "街": "street", "街道": "street",
    "夜景": "city night", "夜": "night", "霓虹": "neon lights", "灯": "city lights",
    "建筑": "architecture", "大桥": "bridge", "桥": "bridge", "塔": "tower", "摩天楼": "skyscraper",
    "古镇": "ancient town", "乡村": "countryside", "田园": "countryside fields",
    "火车": "train", "铁路": "railway", "飞机": "airplane", "汽车": "car", "公路": "road highway",
    "海岬": "cape coastline", "海岸": "coastline", "悬崖": "cliff", "洞穴": "cave",
    "火山": "volcano", "温泉": "hot spring", "荷塘": "lotus pond", "公园": "park landscape",
    "猫": "cat", "狗": "dog", "鸟": "bird", "鱼": "fish", "马": "horse", "鹿": "deer",
    "狼": "wolf", "熊": "bear", "熊猫": "panda", "老虎": "tiger", "狮子": "lion", "大象": "elephant",
    "蝴蝶": "butterfly", "动物": "wildlife animals", "野生动物": "wildlife", "鸟群": "birds flock",
    "人像": "portrait", "女孩": "girl portrait", "男孩": "boy portrait", "儿童": "children",
    "美食": "food", "咖啡": "coffee", "茶": "tea", "酒": "wine", "水果": "fruit",
    "甜点": "dessert", "蛋糕": "cake", "料理": "cuisine food",
    "极简": "minimal", "简约": "minimalist", "抽象": "abstract", "几何": "geometric",
    "线条": "lines abstract", "质感": "texture", "黑白": "black and white",
    "彩色": "colorful", "蓝色": "blue", "红色": "red", "绿色": "green", "金色": "golden",
    "紫色": "purple", "粉色": "pink", "壁纸": "wallpaper", "背景": "background",
    "纹理": "texture pattern", "太空": "space", "宇宙": "universe cosmos", "星球": "planet",
    "地球": "earth", "太阳": "sun", "科幻": "sci-fi", "赛博": "cyberpunk",
    "蒸汽朋克": "steampunk", "动漫": "anime art", "游戏": "game art", "音乐": "music",
    "书": "books", "相机": "camera", "花田": "flower field", "薰衣草": "lavender field",
    "玫瑰园": "rose garden", "秋天森林": "autumn forest", "雪林": "snowy forest",
    "海岸线": "coastline", "灯塔": "lighthouse", "帆船": "sailboat", "游艇": "yacht",
    "渔村": "fishing village", "港口": "harbor port", "码头": "pier dock",
    "雪山日出": "sunrise over snow mountain", "湖光山色": "mountain lake scenery",
    "山水": "mountain water landscape", "水墨": "chinese ink painting",
    "长城": "great wall china", "故宫": "forbidden city beijing", "黄山": "huangshan mountain",
    "桂林": "guilin karst", "张家界": "zhangjiajie pillars", "西藏": "tibet landscape",
    "新疆": "xinjiang scenery", "云南": "yunnan landscape", "江南": "jiangnan water town",
    "西湖": "west lake hangzhou", "苏州园林": "suzhou garden", "徽派": "anhui architecture",
    "茶山": "tea plantation hills", "梯田": "rice terraces", "油菜花": "rapeseed flowers",
}


def cn_translate_query(q):
    """将中文搜索词贪心映射为英文关键词，仅不含 CJK 时直通。"""
    q = (q or "").strip()
    if not q:
        return "landscape scenery"
    if not re.search(r"[\u4e00-\u9fff]", q):
        return q
    words = []
    for cn, en in sorted(_CN_EN.items(), key=lambda kv: -len(kv[0])):
        if cn in q and en not in words:
            words.append(en)
            q = q.replace(cn, "")
            if q.strip().lower() in ("", "的", "地", "风格"):
                break
    if not words:
        return "wallpaper " + (q.strip() or "")
    return " ".join(words[:3])


def en_via_translate_api(q):
    """未知中文词兜底调用有道免费字典取英文名词释义。"""
    try:
        src_mod = sys.modules.get("wp_sources")
        if src_mod is not None and hasattr(src_mod, "http_get"):
            getter = src_mod.http_get
        else:
            from wp_net import http_get as getter
        raw = getter(
            f"https://dict.youdao.com/jsonapi?q={urllib.parse.quote(q.strip())}",
            timeout=8, retries=1,
        )
        d = json.loads(raw.decode("utf-8", "replace"))
        for entry in d.get("simple", {}).get("ec", {}).get("word", []):
            for tr in entry.get("trans", []):
                if tr.get("pos") == "n":
                    en = (tr.get("accept") or [""])[0].split(".")[0].strip()
                    if en and re.fullmatch(r"[A-Za-z][A-Za-z\s-]{0,28}", en):
                        return en.lower()
        return ""
    except Exception:
        return ""


def _theme_en_query(q, translate_api=None):
    """将搜索词转为英文检索词；默认路径缓存有效译文，翻译失败不负缓存。"""
    q = (q or "").strip()
    src_mod = sys.modules.get("wp_sources")
    cache = getattr(src_mod, "_EN_QUERY_CACHE", _EN_QUERY_CACHE) if src_mod is not None else _EN_QUERY_CACHE
    if translate_api is None and q in cache:
        return cache[q]
    en_q = cn_translate_query(q)
    if en_q.startswith("wallpaper ") and q and any(ord(c) > 127 for c in q):
        default_api = (getattr(src_mod, "en_via_translate_api", en_via_translate_api)
                       if src_mod is not None else en_via_translate_api)
        api = translate_api if translate_api is not None else default_api
        api_en = api(q)
        if api_en:
            if translate_api is None:
                cache[q] = api_en
            return api_en
        return en_q
    if translate_api is None:
        cache[q] = en_q
    return en_q


def _norm_caption_key(text, target_lang):
    """归一化短句翻译缓存键，非法语言或空文本返回 None。"""
    if not isinstance(text, str) or not isinstance(target_lang, str):
        return None
    tgt = target_lang.strip().lower()
    if tgt not in ("zh", "en"):
        return None
    clean = _RE_WS.sub(" ", text).strip()
    if not clean:
        return None
    return (clean[:320], tgt)


def _store_caption_cache(key, value):
    with _CAPTION_CACHE_LOCK:
        _CAPTION_CACHE[key] = value
        _CAPTION_CACHE.move_to_end(key)
        while len(_CAPTION_CACHE) > _CAPTION_CACHE_MAX:
            _CAPTION_CACHE.popitem(last=False)


def get_cached_caption(text, target_lang):
    """同步读取短句译文 LRU 缓存，命中返回译文，否则返回空串。"""
    key = _norm_caption_key(text, target_lang)
    if key is None:
        return ""
    with _CAPTION_CACHE_LOCK:
        val = _CAPTION_CACHE.get(key)
        if val:
            _CAPTION_CACHE.move_to_end(key)
            return val
    return ""


def _caption_http_get(url, timeout):
    src_mod = sys.modules.get("wp_sources")
    if src_mod is not None and hasattr(src_mod, "http_get"):
        getter = src_mod.http_get
    else:
        from wp_net import http_get as getter
    return getter(url, timeout=max(0.4, float(timeout)), retries=0)


def _parse_youdao_caption(raw_bytes):
    data = json.loads(raw_bytes.decode("utf-8", "replace"))
    if not isinstance(data, dict) or data.get("errorCode") not in (0, "0", None):
        return ""
    rows = data.get("translateResult")
    if not isinstance(rows, list):
        return ""
    parts = []
    for row in rows:
        if not isinstance(row, list):
            continue
        for seg in row:
            if isinstance(seg, dict) and isinstance(seg.get("tgt"), str):
                parts.append(seg["tgt"])
    return _RE_WS.sub(" ", "".join(parts)).strip()


def _parse_mymemory_caption(raw_bytes):
    data = json.loads(raw_bytes.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        return ""
    status = data.get("responseStatus")
    if status not in (200, "200", None):
        return ""
    rd = data.get("responseData")
    if not isinstance(rd, dict):
        return ""
    txt = rd.get("translatedText")
    if not isinstance(txt, str):
        return ""
    out = _RE_WS.sub(" ", txt).strip()
    up = out.upper()
    if "MYMEMORY WARNING" in up or "QUERY LENGTH LIMIT" in up:
        return ""
    return out


def translate_caption(text, target_lang):
    """线程安全中英双向短句翻译（256 条 LRU 缓存，2.5s 短超时，失败静默返回空串）。"""
    key = _norm_caption_key(text, target_lang)
    if key is None:
        return ""
    cached = get_cached_caption(key[0], key[1])
    if cached:
        return cached

    src_text, tgt = key
    q = urllib.parse.quote(src_text)
    yd_type = "EN2ZH_CN" if tgt == "zh" else "ZH_CN2EN"
    mm_pair = "en|zh-CN" if tgt == "zh" else "zh-CN|en"
    providers = (
        (f"https://fanyi.youdao.com/translate?&doctype=json&type={yd_type}&i={q}",
         _parse_youdao_caption),
        (f"https://api.mymemory.translated.net/get?q={q}&langpair={urllib.parse.quote(mm_pair)}",
         _parse_mymemory_caption),
    )

    deadline = time.monotonic() + _CAPTION_TIMEOUT
    for url, parser in providers:
        rem = deadline - time.monotonic()
        if rem < 0.35:
            break
        try:
            raw = _caption_http_get(url, timeout=min(_CAPTION_TIMEOUT, rem))
            res = parser(raw)
            if res:
                _store_caption_cache(key, res)
                return res
        except Exception:
            continue
    return ""
