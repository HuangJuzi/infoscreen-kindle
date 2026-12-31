"""天气：Open-Meteo（免 key）forecast + air-quality + geocoding，带磁盘缓存。

fetch(lat, lon) 返回：
    {
      "temp": 12, "feels_like": 10, "humidity": 61,
      "code": 3, "desc": "阴", "icon": "cloud",
      "high": 15, "low": 4, "aqi": 42, "aqi_level": "优",
      "updated_at": 1700000000, "failed_at": None,
    }
"""
import json
import os
import time
import urllib.parse
import urllib.request

FORECAST_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude={lat}&longitude={lon}"
    "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code"
    "&daily=temperature_2m_max,temperature_2m_min"
    "&timezone=Asia%2FShanghai&forecast_days=1"
)
AIR_URL = (
    "https://air-quality-api.open-meteo.com/v1/air-quality"
    "?latitude={lat}&longitude={lon}&current=us_aqi"
)
GEOCODE_URL = (
    "https://geocoding-api.open-meteo.com/v1/search"
    "?name={q}&count=5&language=zh&format=json"
)

# WMO 天气码 → (中文描述, 图标名)
WMO = {
    0: ("晴", "sun"),
    1: ("晴间多云", "c-sun"),
    2: ("多云", "c-sun"),
    3: ("阴", "cloud"),
    45: ("雾", "fog"),
    48: ("雾凇", "fog"),
    51: ("小毛毛雨", "rain"),
    53: ("毛毛雨", "rain"),
    55: ("大毛毛雨", "rain"),
    56: ("冻毛毛雨", "rain"),
    57: ("强冻毛毛雨", "rain"),
    61: ("小雨", "rain"),
    63: ("中雨", "rain"),
    65: ("大雨", "heavy-rain"),
    66: ("冻雨", "rain"),
    67: ("强冻雨", "heavy-rain"),
    71: ("小雪", "snow"),
    73: ("中雪", "snow"),
    75: ("大雪", "snow"),
    77: ("雪粒", "snow"),
    80: ("小阵雨", "rain"),
    81: ("阵雨", "rain"),
    82: ("强阵雨", "heavy-rain"),
    85: ("小阵雪", "snow"),
    86: ("大阵雪", "snow"),
    95: ("雷阵雨", "thunder"),
    96: ("雷阵雨伴冰雹", "thunder"),
    99: ("强雷阵雨伴冰雹", "thunder"),
}


def describe(code):
    """WMO 码 → (中文描述, 图标名)；未知码按阴处理。"""
    try:
        return WMO.get(int(code), ("阴", "cloud"))
    except (TypeError, ValueError):
        return ("阴", "cloud")


def aqi_level(us_aqi):
    """us_aqi → 中文等级；None/无效 → None。"""
    if us_aqi is None:
        return None
    try:
        v = float(us_aqi)
    except (TypeError, ValueError):
        return None
    if v <= 50:
        return "优"
    if v <= 100:
        return "良"
    if v <= 150:
        return "轻度污染"
    if v <= 200:
        return "中度污染"
    if v <= 300:
        return "重度污染"
    return "严重污染"


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "infoscreen/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    return json.loads(data.decode("utf-8"))


def fetch(lat, lon, timeout=10):
    """拉取天气。forecast 失败抛异常；空气接口失败不致命（aqi=None）。"""
    url = FORECAST_URL.format(lat=lat, lon=lon)
    data = _get_json(url, timeout)
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    code = cur.get("weather_code", cur.get("weathercode"))
    desc, icon = describe(code)
    high = (daily.get("temperature_2m_max") or [None])[0]
    low = (daily.get("temperature_2m_min") or [None])[0]
    out = {
        "temp": _num(cur.get("temperature_2m")),
        "feels_like": _num(cur.get("apparent_temperature")),
        "humidity": _num(cur.get("relative_humidity_2m")),
        "code": int(code) if isinstance(code, (int, float)) else None,
        "desc": desc,
        "icon": icon,
        "high": _num(high),
        "low": _num(low),
        "aqi": None,
        "aqi_level": None,
        "updated_at": int(time.time()),
        "failed_at": None,
    }
    try:
        air = _get_json(AIR_URL.format(lat=lat, lon=lon), timeout)
        aqi = _num((air.get("current") or {}).get("us_aqi"))
        out["aqi"] = aqi
        out["aqi_level"] = aqi_level(aqi)
    except Exception:
        pass
    return out


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(round(f))


def geocode(q, timeout=10):
    """地点搜索 → [{name, admin1, country, latitude, longitude}]。"""
    q = (q or "").strip()
    if not q:
        return []
    url = GEOCODE_URL.format(q=urllib.parse.quote(q))
    data = _get_json(url, timeout)
    out = []
    for r in (data.get("results") or [])[:5]:
        out.append({
            "name": r.get("name", ""),
            "admin1": r.get("admin1", "") or "",
            "country": r.get("country", "") or "",
            "latitude": r.get("latitude"),
            "longitude": r.get("longitude"),
        })
    return out


def load_cache(path):
    """读 weather.json；不存在或损坏返回 None。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_cache(path, data):
    """原子写 weather.json。"""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
