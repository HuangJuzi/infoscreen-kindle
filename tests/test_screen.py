"""screen.py 单测：刷新决策纯函数 + Screen 执行（假 runner）。"""
import json
import pathlib
import sys

from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import screen  # noqa: E402

W, H = 1072, 1448


def frame(fill=255):
    return Image.new("L", (W, H), fill)


def with_box(img, box, value=0):
    out = img.copy()
    ImageDraw.Draw(out).rectangle(box, fill=value)
    return out


def test_decide_first_force_page():
    curr = frame()
    d = screen.decide(None, curr, 1000, 0, {}, {})
    assert d["mode"] == "full" and d["reason"] == "first"
    d = screen.decide(curr, curr, 1000, 0, {}, {}, force_full=True)
    assert d["mode"] == "full" and d["reason"] == "force"
    d = screen.decide(curr, curr, 1000, 0, {}, {}, page_changed=True)
    assert d["mode"] == "full" and d["reason"] == "page"


def test_decide_no_change():
    a = frame()
    d = screen.decide(a, a.copy(), 1000, 0, {}, {})
    assert d["mode"] == "none" and d["area"] == 0


def test_decide_partial_bw_uses_du():
    a = frame()
    b = with_box(a, (100, 100, 200, 150), 0)  # 纯黑白
    d = screen.decide(a, b, 1000, 0, {}, {"waveform_bw": "DU", "waveform_gray": "GC16",
                                          "full_refresh_min": 10})
    assert d["mode"] == "partial"
    assert d["bbox"] == (100, 100, 201, 151)
    assert d["has_gray"] is False
    assert d["waveform"] == "DU"


def test_decide_partial_gray_uses_gc16():
    a = frame()
    b = with_box(a, (100, 100, 200, 150), 128)
    d = screen.decide(a, b, 1000, 0, {}, {"waveform_bw": "DU", "waveform_gray": "GC16",
                                          "full_refresh_min": 10})
    assert d["mode"] == "partial"
    assert d["has_gray"] is True
    assert d["waveform"] == "GC16"


def test_decide_full_when_area_over_half():
    a = frame()
    b = with_box(a, (0, 0, W, H), 0)
    d = screen.decide(a, b, 1000, 0, {}, {"full_refresh_min": 10})
    assert d["mode"] == "full" and d["reason"] == "half_screen"


def test_decide_full_when_full_refresh_due():
    a = frame()
    b = with_box(a, (10, 10, 20, 20), 0)
    d = screen.decide(a, b, 1000, 1000 - 600, {}, {"full_refresh_min": 10})
    assert d["mode"] == "full" and d["reason"] == "full_refresh_min"
    # 不到 10 分钟 → 局部
    d = screen.decide(a, b, 1000, 1000 - 599, {}, {"full_refresh_min": 10})
    assert d["mode"] == "partial"


def test_decide_uses_refresh_cfg_full_min_fallback():
    a = frame()
    b = with_box(a, (10, 10, 20, 20), 0)
    d = screen.decide(a, b, 1000, 1000 - 120, {"full_refresh_min": 2}, {})
    assert d["mode"] == "full"


def test_screen_full_then_partial(tmp_path):
    calls = []

    def runner(args):
        calls.append(args)
        return 0, "", ""

    sc = screen.Screen(str(tmp_path), screen_cfg={"waveform_bw": "DU", "waveform_gray": "GC16",
                                                  "full_refresh_min": 10,
                                                  "full_refresh_flash": False},
                       runner=runner)
    a = frame()
    r1 = sc.apply(a, now_ts=1000)
    assert r1["mode"] == "full" and r1["ok"]
    assert calls[0] == ["-k"]
    assert calls[1][0] == "-g" and "file=" in calls[1][1] and "x=0,y=0" in calls[1][1]
    assert (tmp_path / "frame.png").exists()
    assert sc.last_full_ts == 1000

    # 局部变化：先 -b -g 写裁剪图，再 -s -W
    calls.clear()
    b = with_box(a, (100, 200, 180, 260), 0)
    r2 = sc.apply(b, now_ts=1030)
    assert r2["mode"] == "partial" and r2["ok"]
    assert r2["bbox"] == (100, 200, 181, 261)
    assert calls[0][0] == "-b" and calls[0][1] == "-g"
    assert "x=100,y=200" in calls[0][2]
    assert calls[1][0] == "-s"
    assert calls[1][1] == "top=200,left=100,width=81,height=61"
    assert calls[1][2:] == ["-W", "DU"]
    # 裁剪图尺寸对
    with Image.open(tmp_path / "frame_crop.png") as crop:
        assert crop.size == (81, 61)

    # 无变化：不调用 fbink
    calls.clear()
    r3 = sc.apply(b.copy(), now_ts=1060)
    assert r3["mode"] == "none" and calls == []

    # 页面切换 → 全刷
    r4 = sc.apply(with_box(b, (5, 5, 10, 10), 0), page_changed=True, now_ts=1090)
    assert r4["mode"] == "full" and calls[0] == ["-k"]


def test_screen_flash_full(tmp_path):
    calls = []
    sc = screen.Screen(str(tmp_path), screen_cfg={"full_refresh_flash": True,
                                                  "full_refresh_min": 10},
                       runner=lambda a: (calls.append(a) or (0, "", "")))
    sc.apply(frame(), now_ts=1)
    assert calls[0] == ["-fk"]


def test_screen_failure_keeps_prev(tmp_path):
    state = {"fail": True}

    def runner(args):
        if state["fail"]:
            return 1, "", "ioctl failed"
        return 0, "", ""

    sc = screen.Screen(str(tmp_path), screen_cfg={"full_refresh_min": 10}, runner=runner)
    a = frame()
    r = sc.apply(a, now_ts=1000)
    assert r["mode"] == "full" and r["ok"] is False
    assert "ioctl failed" in r["error"]
    assert sc.prev is None and sc.last_full_ts == 0
    # 下一次成功：仍按首帧全刷
    state["fail"] = False
    r2 = sc.apply(a, now_ts=1030)
    assert r2["mode"] == "full" and r2["ok"] and sc.prev is not None
    # 局部失败也保留旧 prev
    state["fail"] = True
    b = with_box(a, (0, 0, 10, 10), 0)
    r3 = sc.apply(b, now_ts=1060)
    assert r3["mode"] == "partial" and r3["ok"] is False
    assert sc.prev.tobytes() == a.tobytes()
    # render.log 有记录
    log = (tmp_path / "logs" / "render.log").read_text(encoding="utf-8")
    assert "mode=full" in log and "ok=False" in log


def test_screen_runner_exception_is_caught(tmp_path):
    def runner(args):
        raise OSError("loader missing")

    sc = screen.Screen(str(tmp_path), screen_cfg={"full_refresh_min": 10}, runner=runner)
    r = sc.apply(frame(), now_ts=1)
    assert r["ok"] is False and "loader missing" in r["error"]


def test_load_screen_cfg(tmp_path):
    default = tmp_path / "default.json"
    default.write_text(json.dumps({"waveform_bw": "DU", "waveform_gray": "GC16",
                                   "full_refresh_min": 10, "full_refresh_flash": False}))
    # 无 data/screen.json → 用默认
    cfg = screen.load_screen_cfg(str(tmp_path), str(default))
    assert cfg["waveform_bw"] == "DU" and cfg["full_refresh_flash"] is False
    # 有 data/screen.json → 覆盖
    (tmp_path / "screen.json").write_text(json.dumps({"full_refresh_min": 5,
                                                      "full_refresh_flash": True}))
    cfg = screen.load_screen_cfg(str(tmp_path), str(default))
    assert cfg["full_refresh_min"] == 5 and cfg["full_refresh_flash"] is True
    assert cfg["waveform_bw"] == "DU"
