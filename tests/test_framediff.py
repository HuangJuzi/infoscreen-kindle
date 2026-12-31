"""device/app/framediff.py：两帧灰度图的差异区域与「含不含灰度」判定。"""
import pathlib
import sys

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

from framediff import changed_area, changed_bbox, region_has_gray  # noqa: E402


def test_no_change_returns_none():
    a = Image.new("L", (100, 100), 255)
    assert changed_bbox(a, a.copy()) is None


def test_bbox_of_small_change():
    a = Image.new("L", (100, 100), 255)
    b = a.copy()
    b.putpixel((10, 20), 0)
    b.putpixel((12, 25), 0)
    assert changed_bbox(a, b) == (10, 20, 13, 26)


def test_changed_area():
    assert changed_area((10, 20, 13, 26)) == 18
    assert changed_area(None) == 0


def test_region_has_gray():
    white = Image.new("L", (10, 10), 255)
    assert region_has_gray(white, (0, 0, 10, 10)) is False

    gray = white.copy()
    gray.putpixel((5, 5), 128)
    assert region_has_gray(gray, (0, 0, 10, 10)) is True

    bw = Image.new("L", (10, 10), 0)
    bw.putpixel((1, 1), 255)
    assert region_has_gray(bw, (0, 0, 10, 10)) is False
