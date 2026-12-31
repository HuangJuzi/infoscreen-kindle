"""lunar.py 单测。"""
import datetime
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import lunar  # noqa: E402


def test_known_date_2026_12_31():
    info = lunar.info(datetime.date(2026, 12, 31))
    assert info == {
        "weekday": "星期四",
        "lunar_year": "丙午年",
        "lunar_date": "冬月廿三",
        "festival": "",
        "day_of_year": 365,
    }


def test_legal_holidays():
    assert lunar.info(datetime.date(2026, 1, 1))["festival"] == "元旦"
    assert lunar.info(datetime.date(2026, 4, 5))["festival"] == "清明"
    assert lunar.info(datetime.date(2026, 6, 19))["festival"] == "端午"
    assert lunar.info(datetime.date(2026, 2, 17))["festival"] == "春节"
    assert lunar.info(datetime.date(2026, 10, 1))["festival"] == "国庆"


def test_leap_month_keeps_leap_char():
    info = lunar.info(datetime.date(2025, 7, 25))
    assert info["lunar_date"] == "闰六月初一"
    assert info["lunar_year"] == "乙巳年"


def test_other_festival_short_name():
    # 2026-01-26 腊八；cnlunar 返回 "腊八节-释迦如来成佛之辰"
    assert lunar.info(datetime.date(2026, 1, 26))["festival"] == "腊八节"
    # 2026-03-03 元宵
    assert lunar.info(datetime.date(2026, 3, 3))["festival"] == "元宵节"
    # 神仙诞辰不展示
    assert lunar.info(datetime.date(2026, 3, 19))["festival"] == ""
    # 普通日子没有节日
    assert lunar.info(datetime.date(2026, 12, 31))["festival"] == ""


def test_accepts_datetime():
    assert lunar.info(datetime.datetime(2026, 12, 31, 9, 30))["lunar_date"] == "冬月廿三"


def test_fallback_without_cnlunar(monkeypatch):
    monkeypatch.setattr(lunar, "cnlunar", None)
    info = lunar.info(datetime.date(2026, 12, 31))
    assert info["weekday"] == "星期四"
    assert info["lunar_year"] == "" and info["lunar_date"] == ""
    assert info["day_of_year"] == 365
