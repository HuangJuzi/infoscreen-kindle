"""device/app/probe_refresh.py：每次 tick 的帧在时间区 / 灰色区都真的变了。"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import probe_refresh  # noqa: E402


def _region(img, region):
    top, left, width, height = region
    return img.crop((left, top, left + width, top + height))


def test_time_region_changes_between_ticks():
    a = _region(probe_refresh.build_frame(0), probe_refresh.TIME_REGION)
    b = _region(probe_refresh.build_frame(1), probe_refresh.TIME_REGION)
    assert a.tobytes() != b.tobytes()


def test_time_region_changes_on_every_tick():
    prev = probe_refresh.build_frame(0)
    for tick in range(1, 8):
        curr = probe_refresh.build_frame(tick)
        assert _region(curr, probe_refresh.TIME_REGION).tobytes() != _region(prev, probe_refresh.TIME_REGION).tobytes()
        prev = curr


def test_even_ticks_only_change_time_region():
    # 偶数 tick 的灰块和 tick 0 一样（都是 128），所以除时间区外整屏不变
    a = probe_refresh.build_frame(0)
    b = probe_refresh.build_frame(2)
    top, left, width, height = probe_refresh.TIME_REGION
    outside = lambda img: img.crop((0, 0, 1072, top)).tobytes() + img.crop((0, top + height, 1072, 1448)).tobytes()
    assert outside(a) == outside(b)


def test_odd_ticks_change_gray_region():
    a = _region(probe_refresh.build_frame(0), probe_refresh.GRAY_REGION)
    b = _region(probe_refresh.build_frame(1), probe_refresh.GRAY_REGION)
    assert a.tobytes() != b.tobytes()


def test_gray_region_has_gray_pixels():
    img = probe_refresh.build_frame(0)
    hist = _region(img, probe_refresh.GRAY_REGION).histogram()
    assert sum(hist[1:255]) > 0


def test_footer_is_static():
    for tick in range(1, 8):
        a = probe_refresh.build_frame(0).crop((0, 960, 1072, 1448))
        b = probe_refresh.build_frame(tick).crop((0, 960, 1072, 1448))
        assert a.tobytes() == b.tobytes()
