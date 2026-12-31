"""touch.py 单测：命中区、事件解析、仿射换算、去抖、管道模拟输入。"""
import json
import os
import pathlib
import struct
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import touch  # noqa: E402

CAL = [1.0032, 0.0037, -7.94, 0.0094, 0.9903, -1.04]


def ev(etype, code, value):
    return struct.pack("=llHHi", 0, 0, etype, code, value)


def tap_bytes(rx, ry):
    return (ev(touch.EV_ABS, touch.ABS_MT_POSITION_X, rx)
            + ev(touch.EV_ABS, touch.ABS_MT_POSITION_Y, ry)
            + ev(touch.EV_SYN, touch.SYN_REPORT, 0))


def test_hit_test_tabs():
    assert touch.hit_test(10, 1400, "home") == ("tab", "home")
    assert touch.hit_test(356, 1336, "home") == ("tab", "home")
    assert touch.hit_test(357, 1400, "home") == ("tab", "push")
    assert touch.hit_test(714, 1447, "home") == ("tab", "push")
    assert touch.hit_test(715, 1400, "home") == ("tab", "read")
    assert touch.hit_test(1071, 1447, "push") == ("tab", "read")
    # 底栏上方不触发 tab
    assert touch.hit_test(100, 1335, "home") is None


def test_hit_test_push_arrows():
    # 只有一条投送时箭头不响应
    assert touch.hit_test(900, 70, "push", 1, 0) is None
    # 两条：index 0 是最新，◀ 可翻到更早，▶ 到头
    assert touch.hit_test(900, 70, "push", 2, 0) == ("push_prev",)
    assert touch.hit_test(1000, 70, "push", 2, 0) is None
    # index 1 是最早：◀ 到头，▶ 可回更新
    assert touch.hit_test(900, 70, "push", 2, 1) is None
    assert touch.hit_test(1000, 70, "push", 2, 1) == ("push_next",)
    # 边界
    assert touch.hit_test(872, 20, "push", 2, 0) == ("push_prev",)
    assert touch.hit_test(971, 119, "push", 2, 0) == ("push_prev",)
    assert touch.hit_test(972, 20, "push", 2, 1) == ("push_next",)
    assert touch.hit_test(1071, 119, "push", 2, 1) == ("push_next",)
    # 主页上右上角不响应
    assert touch.hit_test(900, 70, "home", 2, 0) is None
    # 屏幕中间
    assert touch.hit_test(500, 500, "home", 2, 0) is None


def test_parse_events_multiple_and_partial():
    state = {"x": None, "y": None}
    buf = tap_bytes(100, 200) + tap_bytes(300, 400)
    pts = touch.parse_events(buf, state)
    assert pts == [(100, 200), (300, 400)]
    assert state == {"x": None, "y": None}
    # 跨缓冲区：先 X 后 Y，再 SYN
    pts = touch.parse_events(ev(touch.EV_ABS, touch.ABS_MT_POSITION_X, 50), state)
    assert pts == [] and state["x"] == 50
    pts = touch.parse_events(ev(touch.EV_ABS, touch.ABS_MT_POSITION_Y, 60)
                             + ev(touch.EV_SYN, touch.SYN_REPORT, 0), state)
    assert pts == [(50, 60)]
    # 非 ABS / 非 SYN 事件忽略
    pts = touch.parse_events(ev(0x01, 0x14, 1) + ev(touch.EV_SYN, touch.SYN_REPORT, 0), state)
    assert pts == []
    # 尾部不完整的字节不崩
    assert touch.parse_events(b"\x00" * 7, {"x": None, "y": None}) == []


def test_load_affine(tmp_path):
    p = tmp_path / "touch.json"
    assert touch.load_affine(str(p)) is None
    p.write_text(json.dumps({"affine": CAL}))
    assert touch.load_affine(str(p)) == CAL
    p.write_text(json.dumps({"affine": [1, 2]}))
    assert touch.load_affine(str(p)) is None
    p.write_text("bad")
    assert touch.load_affine(str(p)) is None


def test_handle_raw_affine_and_debounce(tmp_path):
    cal = tmp_path / "touch.json"
    cal.write_text(json.dumps({"affine": CAL}))
    got = []
    t = {"now": 100.0}
    r = touch.TouchReader(lambda x, y: got.append((x, y)), str(cal), now_fn=lambda: t["now"])
    # 原始 (100, 200) → 约 (93, 198)
    out = r.handle_raw(100, 200)
    assert out == (93, 198)
    assert got == [(93, 198)]
    # 去抖窗口内忽略
    t["now"] = 100.2
    assert r.handle_raw(100, 200) is None
    assert got == [(93, 198)]
    # 窗口外再触发
    t["now"] = 100.5
    out = r.handle_raw(100, 200)
    assert out == (93, 198) and len(got) == 2


def test_reader_missing_cal_or_devices(tmp_path):
    got = []
    r = touch.TouchReader(got.append, str(tmp_path / "nope.json"))
    assert r.coef is None
    r.run(stop_event=threading.Event())  # 静默返回
    assert got == []
    cal = tmp_path / "touch.json"
    cal.write_text(json.dumps({"affine": CAL}))
    r2 = touch.TouchReader(got.append, str(cal), device_glob=str(tmp_path / "event*"))
    r2.run(stop_event=threading.Event())
    assert got == []


def test_reader_from_pipe(tmp_path):
    cal = tmp_path / "touch.json"
    cal.write_text(json.dumps({"affine": CAL}))
    rfd, wfd = os.pipe()
    got = []
    ev_stop = threading.Event()

    def cb(x, y):
        got.append((x, y))
        ev_stop.set()

    r = touch.TouchReader(cb, str(cal), debounce=0.0)
    t = threading.Thread(target=r.run, args=(ev_stop, {rfd: "fake"}), daemon=True)
    t.start()
    os.write(wfd, tap_bytes(100, 200))
    t.join(timeout=3)
    os.close(rfd)
    os.close(wfd)
    assert got == [(93, 198)]
