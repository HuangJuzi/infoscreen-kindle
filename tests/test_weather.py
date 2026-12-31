"""weather.py 单测（网络调用全部 monkeypatch）。"""
import io
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import weather  # noqa: E402


class FakeResp:
    def __init__(self, payload):
        self.data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_describe_and_aqi_level():
    assert weather.describe(0) == ("晴", "sun")
    assert weather.describe(3) == ("阴", "cloud")
    assert weather.describe(95) == ("雷阵雨", "thunder")
    assert weather.describe(999) == ("阴", "cloud")
    assert weather.describe(None) == ("阴", "cloud")
    assert weather.aqi_level(0) == "优"
    assert weather.aqi_level(50) == "优"
    assert weather.aqi_level(51) == "良"
    assert weather.aqi_level(101) == "轻度污染"
    assert weather.aqi_level(151) == "中度污染"
    assert weather.aqi_level(201) == "重度污染"
    assert weather.aqi_level(301) == "严重污染"
    assert weather.aqi_level(None) is None
    assert weather.aqi_level("x") is None


def test_fetch_merges_forecast_and_air(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((req.full_url, timeout))
        if "air-quality" in req.full_url:
            return FakeResp({"current": {"us_aqi": 42.4}})
        return FakeResp({
            "current": {
                "temperature_2m": 12.3, "relative_humidity_2m": 61,
                "apparent_temperature": 10.2, "weather_code": 2,
            },
            "daily": {"temperature_2m_max": [15.1], "temperature_2m_min": [4.4]},
        })

    monkeypatch.setattr(weather.urllib.request, "urlopen", fake_urlopen)
    out = weather.fetch(30.27, 120.15)
    assert out["temp"] == 12
    assert out["feels_like"] == 10
    assert out["humidity"] == 61
    assert out["desc"] == "多云" and out["icon"] == "c-sun"
    assert out["high"] == 15 and out["low"] == 4
    assert out["aqi"] == 42 and out["aqi_level"] == "优"
    assert isinstance(out["updated_at"], int)
    assert out["failed_at"] is None
    assert len(calls) == 2
    assert "latitude=30.27" in calls[0][0] and "longitude=120.15" in calls[0][0]
    assert calls[0][1] == 10


def test_fetch_air_failure_is_not_fatal(monkeypatch):
    def fake_urlopen(req, timeout=None):
        if "air-quality" in req.full_url:
            raise OSError("air down")
        return FakeResp({
            "current": {"temperature_2m": 20, "relative_humidity_2m": 50,
                        "apparent_temperature": 20, "weather_code": 0},
            "daily": {"temperature_2m_max": [25], "temperature_2m_min": [15]},
        })

    monkeypatch.setattr(weather.urllib.request, "urlopen", fake_urlopen)
    out = weather.fetch(1, 2)
    assert out["desc"] == "晴"
    assert out["aqi"] is None and out["aqi_level"] is None


def test_fetch_forecast_failure_raises(monkeypatch):
    def boom(req, timeout=None):
        raise OSError("no net")

    monkeypatch.setattr(weather.urllib.request, "urlopen", boom)
    with pytest.raises(OSError):
        weather.fetch(1, 2)


def test_geocode(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req.full_url)
        return FakeResp({"results": [
            {"name": "杭州", "admin1": "浙江省", "country": "中国", "latitude": 30.29, "longitude": 120.16},
            {"name": "杭州湾", "admin1": "", "country": "中国", "latitude": 30.5, "longitude": 121.0},
        ]})

    monkeypatch.setattr(weather.urllib.request, "urlopen", fake_urlopen)
    out = weather.geocode("杭州")
    assert out == [
        {"name": "杭州", "admin1": "浙江省", "country": "中国", "latitude": 30.29, "longitude": 120.16},
        {"name": "杭州湾", "admin1": "", "country": "中国", "latitude": 30.5, "longitude": 121.0},
    ]
    assert "name=%E6%9D%AD%E5%B7%9E" in seen[0]
    assert weather.geocode("") == []


def test_cache_roundtrip_and_corrupt(tmp_path):
    p = tmp_path / "weather.json"
    assert weather.load_cache(str(p)) is None
    data = {"temp": 1, "desc": "晴"}
    weather.save_cache(str(p), data)
    assert weather.load_cache(str(p)) == data
    p.write_text("not json", encoding="utf-8")
    assert weather.load_cache(str(p)) is None
