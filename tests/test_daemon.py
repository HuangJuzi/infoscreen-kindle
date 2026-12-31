"""daemon.py + main.py 单测：渲染循环、触摸、天气、模式切换、装配。"""
import datetime
import json
import os
import pathlib
import socket
import sys
import threading
import time
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import daemon  # noqa: E402
import modefile  # noqa: E402
import store  # noqa: E402

ASSETS = str(ROOT / "device" / "assets")
NOW = datetime.datetime(2026, 12, 31, 10, 30, 0)


def free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    except OSError:
        # 沙箱里 bind(0) 不可用，退到固定段逐个试
        s.close()
        for port in range(26000, 26400):
            s = socket.socket()
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
            finally:
                s.close()
        raise RuntimeError("no free port")
    finally:
        s.close()


class Clock:
    def __init__(self, wall=1000.0, mono=100.0):
        self.wall = wall
        self.mono = mono

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, dt):
        self.wall += dt
        self.mono += dt


def make_daemon(tmp_path, **kw):
    calls = kw.pop("calls", None)
    if calls is None:
        calls = []
    runner = kw.pop("runner", None)
    if runner is None:
        def runner(args):
            calls.append(args)
            return 0, "", ""
    wx_calls = kw.pop("wx_calls", None)
    fetch = kw.pop("fetch", None)
    if fetch is None:
        def fetch(lat, lon, timeout=10):
            if wx_calls is not None:
                wx_calls.append((lat, lon))
            return {"temp": 12, "feels_like": 10, "humidity": 50, "code": 0, "desc": "晴",
                    "icon": "sun", "high": 15, "low": 4, "aqi": 40, "aqi_level": "优",
                    "updated_at": 1000, "failed_at": None}
    exits = kw.pop("exits", None)
    if exits is None:
        exits = []
    clock = kw.pop("clock", None) or Clock()
    d = daemon.Daemon(
        data_dir=str(tmp_path),
        web_dir=str(tmp_path / "web"),
        assets_dir=ASSETS,
        openapi_path=str(ROOT / "device" / "app" / "openapi.json"),
        runner=runner,
        weather_fetch=fetch,
        geocode_fn=kw.pop("geocode", lambda q: []),
        ip_fn=kw.pop("ip_fn", lambda: "192.168.1.23"),
        exit_fn=lambda code: exits.append(code),
        exit_delay=0.01,
        now_fn=clock.time,
        mono_fn=clock.monotonic,
        **kw,
    )
    d._clock = clock
    d._exits = exits
    d._calls = calls
    return d


def test_init_loads_config_cache_and_mode(tmp_path):
    d = make_daemon(tmp_path, mode="read")
    assert d.mode == "read" and d.cfg["runtime"]["mode"] == "read"
    assert d.port == 8080
    assert d.token() == d.cfg["settings"]["http"]["token"]
    assert d.weather is None
    # 已有 weather.json 会被加载
    (tmp_path / "weather.json").write_text(json.dumps({"temp": 5, "updated_at": 1}))
    d2 = make_daemon(tmp_path)
    assert d2.weather["temp"] == 5
    # 非法 mode 回退 info
    d3 = make_daemon(tmp_path, mode="bogus")
    assert d3.mode == "info"


def test_render_now_saves_frame_and_addr(tmp_path):
    d = make_daemon(tmp_path)
    res = d.render_now(now=NOW)
    assert res["mode"] == "full" and res["ok"]
    assert (tmp_path / "frame.png").exists()
    assert (tmp_path / "screen.png").exists()
    assert (tmp_path / "logs" / "addr.txt").read_text().strip() == "192.168.1.23:8080"
    assert d._calls[0] == ["-k"]
    # 相同内容再刷：none，不重复保存
    res2 = d.render_now(now=NOW)
    assert res2["mode"] == "none"
    # 时间变化 → 局部刷新
    res3 = d.render_now(now=NOW.replace(minute=31))
    assert res3["mode"] == "partial" and res3["ok"]


def test_request_render_flags_consumed(tmp_path):
    d = make_daemon(tmp_path)
    d.render_now(now=NOW)
    d.request_render(full=True, page_changed=True)
    assert d.render_event.is_set() and d.force_full and d.page_changed
    res = d.render_now(now=NOW)
    assert res["mode"] == "full"
    assert not d.force_full and not d.page_changed and not d.render_event.is_set()


def test_check_drift(tmp_path):
    clock = Clock()
    d = make_daemon(tmp_path, clock=clock)
    clock.advance(60)
    assert d.check_drift() is False
    # 单调钟只走 1 秒而墙钟走了 60 秒 → 休眠过
    clock.wall += 59
    assert d.check_drift() is True
    assert d.check_drift() is False


def test_maybe_mark_read(tmp_path):
    d = make_daemon(tmp_path)
    store.add_push(d.cfg, {"type": "text", "body": "hello", "created_at": 1})
    d.cfg["runtime"]["page"] = "push"
    d.save()
    # 主页时不标
    assert d.maybe_mark_read(now=1000.0) is False
    assert d.cfg["push"][0]["read"] is False
    # 停留 4.9 秒不标，满 5 秒标
    assert d.maybe_mark_read(now=1000.0) is False
    assert d.maybe_mark_read(now=1004.9) is False
    d.render_event.clear()
    assert d.maybe_mark_read(now=1005.0) is True
    assert d.cfg["push"][0]["read"] is True
    assert d.render_event.is_set()
    assert store.load(d.config_path)["push"][0]["read"] is True
    # 已读的不再触发
    assert d.maybe_mark_read(now=1011.0) is False


def test_on_tap_tabs_and_push_arrows(tmp_path):
    d = make_daemon(tmp_path)
    # 点投送 tab
    assert d.on_tap(500, 1400) == ("tab", "push")
    assert d.cfg["runtime"]["page"] == "push"
    assert d.page_changed and d.render_event.is_set()
    d.render_event.clear()
    d.page_changed = False
    # 再点同一个 tab：无事发生
    assert d.on_tap(500, 1400) == ("tab", "push")
    assert not d.render_event.is_set()
    # 点主页
    assert d.on_tap(100, 1400) == ("tab", "home")
    assert d.cfg["runtime"]["page"] == "home" and d.page_changed
    d.render_event.clear()
    d.page_changed = False
    # 空白处
    assert d.on_tap(500, 500) is None

    # 投送翻页：p2 最新 index 0
    store.add_push(d.cfg, {"type": "text", "body": "old", "created_at": 1})
    store.add_push(d.cfg, {"type": "text", "body": "new", "created_at": 2})
    d.cfg["runtime"]["page"] = "push"
    d.cfg["runtime"]["push_index"] = 0
    d.save()
    # ◀ → 更早（index 1）
    assert d.on_tap(900, 70) == ("push_prev",)
    assert d.cfg["runtime"]["push_index"] == 1
    # ◀ 到头不响应
    d.render_event.clear()
    assert d.on_tap(900, 70) is None
    assert not d.render_event.is_set()
    # ▶ → 回更新（index 0）
    assert d.on_tap(1000, 70) == ("push_next",)
    assert d.cfg["runtime"]["push_index"] == 0
    # 主页右上角不响应
    d.cfg["runtime"]["page"] = "home"
    assert d.on_tap(900, 70) is None


def test_on_tap_read_switches_mode_and_exits(tmp_path):
    d = make_daemon(tmp_path)
    assert d.on_tap(900, 1400) == ("tab", "read")
    assert d.cfg["runtime"]["mode"] == "read"
    assert modefile.read_mode(d.mode_path) == "read"
    assert store.load(d.config_path)["runtime"]["mode"] == "read"
    deadline = time.time() + 2
    while not d._exits and time.time() < deadline:
        time.sleep(0.01)
    assert d._exits == [modefile.EXIT_SWITCH]
    # 再点一次不会重复退出
    d.on_tap(900, 1400)
    time.sleep(0.05)
    assert d._exits == [modefile.EXIT_SWITCH]


def test_switch_mode_same_returns_false(tmp_path):
    d = make_daemon(tmp_path)
    assert d.switch_mode("info") is False
    assert d.switch_mode("read") is True
    assert modefile.read_mode(d.mode_path) == "read"
    assert d.switch_mode("read") is False
    with pytest.raises(ValueError):
        d.switch_mode("x")


def test_run_info_loop_renders_on_interval_and_event(tmp_path):
    d = make_daemon(tmp_path)
    d.cfg["settings"]["refresh"]["interval_sec"] = 0.05
    stop = threading.Event()
    t = threading.Thread(target=d.run_info_loop, args=(stop,), daemon=True)
    t.start()
    try:
        # 首帧立刻渲染
        deadline = time.time() + 10
        while not (tmp_path / "screen.png").exists() and time.time() < deadline:
            time.sleep(0.02)
        assert (tmp_path / "screen.png").exists()
        # 等定时刷新至少多刷几次（内容不变 → none，但循环在跑）
        time.sleep(0.25)
        # 事件唤醒：改页面后很快渲染
        d.cfg["runtime"]["page"] = "push"
        d.save()
        d.request_render(page_changed=True)
        deadline = time.time() + 10
        while d.page_changed and time.time() < deadline:
            time.sleep(0.02)
        assert not d.page_changed
    finally:
        stop.set()
        t.join(timeout=3)
    assert not t.is_alive()


def test_run_info_loop_drift_forces_full(tmp_path):
    clock = Clock()
    d = make_daemon(tmp_path, clock=clock)
    d.cfg["settings"]["refresh"]["interval_sec"] = 60
    d.render_now(now=NOW)  # 首帧
    # 模拟休眠：墙钟跳 120 秒，单调钟只走 0.1 秒
    stop = threading.Event()
    calls = []

    def fake_apply(img, force_full=False, page_changed=False, now_ts=None):
        calls.append(force_full)
        return {"mode": "full" if force_full else "none", "ok": True}

    d.screen.apply = fake_apply
    orig_check = d.check_drift
    state = {"n": 0}

    def drift_once():
        state["n"] += 1
        return state["n"] == 1

    d.check_drift = drift_once
    t = threading.Thread(target=d.run_info_loop, args=(stop,), daemon=True)
    t.start()
    try:
        deadline = time.time() + 5
        while not calls and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)
    finally:
        stop.set()
        t.join(timeout=3)
    assert True in calls
    d.check_drift = orig_check


def test_weather_refresh_and_failure(tmp_path):
    wx_calls = []
    d = make_daemon(tmp_path, wx_calls=wx_calls)
    # 没设地点：不拉
    assert d.refresh_weather() is None and wx_calls == []
    d.cfg["settings"]["location"] = {"name": "上海", "latitude": 31.2, "longitude": 121.5}
    d.save()
    data = d.refresh_weather()
    assert data["temp"] == 12 and data["failed_at"] is None
    assert wx_calls == [(31.2, 121.5)]
    assert d.weather["temp"] == 12
    assert json.loads((tmp_path / "weather.json").read_text())["temp"] == 12
    # 失败：保留旧缓存，记录 failed_at
    def boom(lat, lon, timeout=10):
        raise OSError("network down")

    d.weather_fetch = boom
    assert d.refresh_weather() is None
    assert d.weather["temp"] == 12 and d.weather["failed_at"] == 1000
    assert d.weather["updated_at"] == 1000


def test_run_weather_loop_fetches_on_start_and_event(tmp_path):
    wx_calls = []
    d = make_daemon(tmp_path, wx_calls=wx_calls)
    d.cfg["settings"]["location"] = {"name": "上海", "latitude": 31.2, "longitude": 121.5}
    stop = threading.Event()
    t = threading.Thread(target=d.run_weather_loop, args=(stop,), daemon=True)
    t.start()
    try:
        deadline = time.time() + 5
        while len(wx_calls) < 1 and time.time() < deadline:
            time.sleep(0.02)
        assert len(wx_calls) == 1
        d.weather_refresh()
        deadline = time.time() + 5
        while len(wx_calls) < 2 and time.time() < deadline:
            time.sleep(0.02)
        assert len(wx_calls) == 2
    finally:
        stop.set()
        t.join(timeout=3)


def test_run_touch_loop_from_pipe(tmp_path):
    d = make_daemon(tmp_path)
    cal = {"affine": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]}
    (tmp_path / "touch.json").write_text(json.dumps(cal))
    rfd, wfd = os.pipe()
    import struct

    def ev(etype, code, value):
        return struct.pack("=llHHi", 0, 0, etype, code, value)

    tap = (ev(3, 0x35, 500) + ev(3, 0x36, 1400) + ev(0, 0, 0))
    stop = threading.Event()
    t = threading.Thread(target=d.run_touch_loop, args=(stop, "/dev/input/event*", {rfd: "fake"}),
                         daemon=True)
    t.start()
    try:
        os.write(wfd, tap)
        deadline = time.time() + 3
        while d.cfg["runtime"]["page"] != "push" and time.time() < deadline:
            time.sleep(0.02)
        assert d.cfg["runtime"]["page"] == "push"
    finally:
        stop.set()
        t.join(timeout=3)
        os.close(rfd)
        os.close(wfd)


def test_server_integration(tmp_path):
    port = free_port()
    d = make_daemon(tmp_path, port=port)
    srv = d.start_server()
    base = "http://127.0.0.1:%d" % port
    try:
        with urllib.request.urlopen(base + "/healthz", timeout=5) as r:
            h = json.loads(r.read().decode())
        assert h["mode"] == "info" and h["pid"] == os.getpid()
        # 未认证
        try:
            urllib.request.urlopen(base + "/api/state", timeout=5)
            assert False, "should 401"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
        req = urllib.request.Request(base + "/api/state",
                                     headers={"Authorization": "Bearer " + d.token()})
        with urllib.request.urlopen(req, timeout=5) as r:
            st = json.loads(r.read().decode())
        assert st["mode"] == "info" and st["page"] == "home" and st["ip"] == "192.168.1.23"
        assert "http" not in st["settings"]
        # 投送文字 → 触发渲染
        d.render_event.clear()
        req = urllib.request.Request(
            base + "/api/push/text",
            data=json.dumps({"title": "hi", "body": "there"}).encode(),
            headers={"Authorization": "Bearer " + d.token(),
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 201
        assert d.render_event.is_set()
        assert store.load(d.config_path)["push"][0]["body"] == "there"
        # 切模式 → switched + 退出码 42
        req = urllib.request.Request(
            base + "/api/screen/mode",
            data=json.dumps({"mode": "read"}).encode(),
            headers={"Authorization": "Bearer " + d.token(),
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.loads(r.read().decode()) == {"mode": "read", "switched": True}
        deadline = time.time() + 2
        while not d._exits and time.time() < deadline:
            time.sleep(0.01)
        assert d._exits == [42]
        assert modefile.read_mode(d.mode_path) == "read"
    finally:
        srv.stop()


def test_read_mode_run_only_http_and_weather(tmp_path):
    port = free_port()
    d = make_daemon(tmp_path, mode="read", port=port)
    stop = threading.Event()
    t = threading.Thread(target=d.run, args=(stop,), daemon=True)
    t.start()
    try:
        deadline = time.time() + 5
        while not (tmp_path / "logs" / "addr.txt").exists() and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        # read 模式不画屏
        assert not (tmp_path / "frame.png").exists()
        assert d._calls == []
        with urllib.request.urlopen("http://127.0.0.1:%d/healthz" % port, timeout=5) as r:
            assert json.loads(r.read().decode())["mode"] == "read"
    finally:
        stop.set()
        t.join(timeout=3)
    assert not t.is_alive()
    d.server.stop()


def test_main_env_and_mode(tmp_path, monkeypatch):
    import main as main_mod

    data = tmp_path / "data"
    data.mkdir()
    web = tmp_path / "web"
    web.mkdir()
    captured = {}

    class FakeDaemon:
        def __init__(self, **kw):
            captured.update(kw)

        def run(self, stop_event=None):
            captured["ran"] = True

    monkeypatch.setattr(daemon, "Daemon", FakeDaemon)
    monkeypatch.setenv("INFOSCREEN_DATA", str(data))
    monkeypatch.setenv("INFOSCREEN_WEB", str(web))
    monkeypatch.setenv("INFOSCREEN_ASSETS", "/tmp/assets")
    monkeypatch.setenv("INFOSCREEN_PORT", "9090")
    main_mod.main(["--mode", "read"])
    assert captured["mode"] == "read"
    assert captured["data_dir"] == str(data)
    assert captured["web_dir"] == str(web)
    assert captured["assets_dir"] == "/tmp/assets"
    assert captured["port"] == 9090
    assert captured["ran"] is True
    assert modefile.read_mode(str(data / "mode")) == "read"
    assert (data / "logs").is_dir()
    # 没传 --mode 时从 /data/mode 读
    captured.clear()
    main_mod.main([])
    assert captured["mode"] == "read"
    # 非法模式回退 info
    captured.clear()
    main_mod.main(["--mode", "bogus"])
    assert captured["mode"] == "info"
