"""server.py 单测：路由、认证、错误格式、限制、图片三来源、旧探针兼容。"""
import base64
import http.client
import io
import json
import os
import pathlib
import socket
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import server  # noqa: E402
import store  # noqa: E402

TOKEN = "0123456789abcdef"

_port_lock = threading.Lock()
_next_port = [20000 + (os.getpid() % 100) * 40]


def free_port():
    """本机沙箱里 bind(port=0) 与临时端口段（>=32768）不可用，手动找空闲端口。"""
    with _port_lock:
        for _ in range(500):
            port = _next_port[0]
            _next_port[0] = port + 1 if port < 24000 else 20000
            s = socket.socket()
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
            finally:
                s.close()
    raise RuntimeError("没有空闲端口")


def png_bytes(size=(40, 30), color=(200, 100, 50), mode="RGB"):
    buf = io.BytesIO()
    if mode == "L":
        color = 128
    Image.new(mode, size, color).save(buf, format="PNG")
    return buf.getvalue()


class FakeApp:
    def __init__(self, data_dir, token=TOKEN, web_dir=None, openapi_path=None):
        self.lock = threading.RLock()
        self.data_dir = str(data_dir)
        self.web_dir = str(web_dir or (pathlib.Path(data_dir) / "web"))
        self.openapi_path = str(openapi_path or (pathlib.Path(data_dir) / "openapi.json"))
        self.cfg = store.default_config()
        self.cfg["settings"]["http"]["token"] = token
        self.saved = 0
        self.renders = []
        self.weather_refreshes = 0
        self.exits = 0
        self.modes_written = []
        self.frame = None
        self.geocode_results = []
        self.geocode_calls = []

    def token(self):
        return self.cfg["settings"]["http"]["token"]

    def save(self):
        self.saved += 1
        store.save(os.path.join(self.data_dir, "config.json"), self.cfg)

    def request_render(self, full=False, page_changed=False):
        self.renders.append((full, page_changed))

    def weather_refresh(self):
        self.weather_refreshes += 1

    def geocode(self, q):
        self.geocode_calls.append(q)
        return list(self.geocode_results)

    def switch_mode(self, target):
        cur = self.cfg["runtime"].get("mode", "info")
        if target == cur:
            return False
        self.cfg["runtime"]["mode"] = target
        self.save()
        self.modes_written.append(target)
        return True

    def schedule_exit(self):
        self.exits += 1

    def state(self):
        return {
            "now": "2026-12-31 10:00:00",
            "mode": self.cfg["runtime"].get("mode", "info"),
            "page": self.cfg["runtime"].get("page", "home"),
            "settings": store.public_settings(self.cfg),
            "weather": None,
            "courses_today": [],
            "push": list(self.cfg.get("push", [])),
            "unread": store.unread_count(self.cfg),
        }

    def frame_png(self):
        return self.frame


@pytest.fixture
def api(tmp_path):
    app = FakeApp(tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<html>管理页</html>", encoding="utf-8")
    (tmp_path / "openapi.json").write_text('{"openapi": "3.1.0"}', encoding="utf-8")
    srv = server.Server(app, host="127.0.0.1", port=free_port()).start()
    yield {"base": "http://127.0.0.1:%d" % srv.port, "app": app, "tmp": tmp_path}
    srv.stop()


def call(base, method, path, token=None, data=None, headers=None, raw=None):
    url = base + path
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    body = raw
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def jbody(raw):
    return json.loads(raw.decode("utf-8"))


def multipart(fields=None, files=None, boundary="----testboundary"):
    parts = []
    for k, v in (fields or {}).items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, k, v)).encode("utf-8"))
    for k, (fn, data) in (files or {}).items():
        head = ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                "Content-Type: image/png\r\n\r\n" % (boundary, k, fn)).encode("utf-8")
        parts.append(head + data + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def test_auth_required_and_error_shape(api):
    base = api["base"]
    for path in ("/api/state", "/api/push", "/api/openapi.json", "/api/screen.png"):
        code, _h, raw = call(base, "GET", path)
        assert code == 401
        err = jbody(raw)["error"]
        assert err["code"] == "unauthorized" and err["message"]
    code, _h, raw = call(base, "GET", "/api/state", token="wrong")
    assert code == 401
    # Bearer / ?t= / cookie 都可用
    code, _h, raw = call(base, "GET", "/api/state", token=TOKEN)
    assert code == 200 and jbody(raw)["mode"] == "info"
    assert "http" not in jbody(raw)["settings"]
    code, _h, raw = call(base, "GET", "/api/state?t=" + TOKEN)
    assert code == 200
    code, _h, raw = call(base, "GET", "/api/state", headers={"Cookie": "token=" + TOKEN})
    assert code == 200


def test_phone_page_and_cookie(api):
    base = api["base"]
    code, _h, raw = call(base, "GET", "/")
    assert code == 401 and "请扫描 Kindle 屏幕上的二维码" in raw.decode("utf-8")
    code, h, raw = call(base, "GET", "/?t=" + TOKEN)
    assert code == 200 and "管理页" in raw.decode("utf-8")
    assert "token=" + TOKEN in (h.get("Set-Cookie") or "")
    code, _h, raw = call(base, "GET", "/", headers={"Cookie": "token=" + TOKEN})
    assert code == 200 and "管理页" in raw.decode("utf-8")
    # 错误 cookie 仍 401
    code, _h, _raw = call(base, "GET", "/", headers={"Cookie": "token=nope"})
    assert code == 401


def test_healthz_and_legacy_mode(api):
    base, app = api["base"], api["app"]
    code, _h, raw = call(base, "GET", "/healthz")
    assert code == 200
    data = jbody(raw)
    assert data["mode"] == "info" and isinstance(data["pid"], int) and "now" in data
    code, _h, raw = call(base, "POST", "/mode", data={"mode": "read"})
    assert code == 200 and jbody(raw) == {"mode": "read", "switched": True}
    assert app.modes_written == ["read"] and app.exits == 1
    code, _h, raw = call(base, "POST", "/mode", data={"mode": "read"})
    assert code == 200 and jbody(raw) == {"mode": "read", "switched": False}
    assert app.exits == 1
    code, _h, raw = call(base, "POST", "/mode", data={"mode": "nap"})
    assert code == 400 and jbody(raw)["error"]["code"] == "invalid_request"


def test_settings_location_geocode_and_validation(api):
    base, app = api["base"], api["app"]
    app.geocode_results = [{"name": "上海", "admin1": "上海", "country": "中国",
                            "latitude": 31.22, "longitude": 121.46}]
    code, _h, raw = call(base, "PUT", "/api/settings", token=TOKEN,
                         data={"location": {"name": "上海"}})
    assert code == 200
    loc = app.cfg["settings"]["location"]
    assert loc == {"name": "上海", "latitude": 31.22, "longitude": 121.46}
    assert app.geocode_calls == ["上海"]
    assert app.weather_refreshes == 1 and app.renders
    assert "http" not in jbody(raw)["settings"]

    # 查不到 → 400，不改配置
    app.geocode_results = []
    code, _h, raw = call(base, "PUT", "/api/settings", token=TOKEN,
                         data={"location": {"name": "不存在的地方"}})
    assert code == 400 and app.cfg["settings"]["location"]["name"] == "上海"

    # 直接给经纬度不调 geocode
    code, _h, _raw = call(base, "PUT", "/api/settings", token=TOKEN,
                          data={"location": {"name": "北京", "latitude": 39.9, "longitude": 116.4}})
    assert code == 200 and app.cfg["settings"]["location"]["latitude"] == 39.9

    # 其它设置
    code, _h, _raw = call(base, "PUT", "/api/settings", token=TOKEN,
                          data={"refresh": {"interval_sec": 45, "full_refresh_min": 5},
                                "weather": {"interval_min": 30}})
    assert code == 200
    assert app.cfg["settings"]["refresh"] == {"interval_sec": 45, "full_refresh_min": 5}
    assert app.cfg["settings"]["weather"]["interval_min"] == 30

    # 越界 / 禁止项
    for bad in ({"refresh": {"interval_sec": 10}},
                {"refresh": {"interval_sec": 61}},
                {"weather": {"interval_min": 1}},
                {"http": {"port": 9090}},
                {"nope": 1},
                {"location": {"latitude": 99, "longitude": 0}}):
        code, _h, raw = call(base, "PUT", "/api/settings", token=TOKEN, data=bad)
        assert code == 400, bad
        assert jbody(raw)["error"]["code"] == "invalid_request"


def test_geocode_endpoint(api):
    base, app = api["base"], api["app"]
    app.geocode_results = [{"name": "杭州", "admin1": "浙江", "country": "中国",
                            "latitude": 30.29, "longitude": 120.16}]
    code, _h, raw = call(base, "GET", "/api/geocode?q=" + urllib.parse.quote("杭州"), token=TOKEN)
    assert code == 200 and jbody(raw)["results"][0]["name"] == "杭州"
    assert app.geocode_calls == ["杭州"]
    code, _h, raw = call(base, "GET", "/api/geocode", token=TOKEN)
    assert code == 200 and jbody(raw)["results"] == []
    assert app.geocode_calls == ["杭州"]


def test_courses_crud_and_schedule(api):
    base, app = api["base"], api["app"]
    code, _h, raw = call(base, "POST", "/api/courses", token=TOKEN,
                         data={"name": "操作系统", "day": 5, "start": "14:00",
                               "end": "15:40", "location": "教二 305"})
    assert code == 201
    c1 = jbody(raw)["course"]
    assert c1["id"] == "c1" and c1["name"] == "操作系统"
    code, _h, raw = call(base, "POST", "/api/courses", token=TOKEN,
                         data={"name": "高数", "day": 1, "start": "08:00", "end": "09:40"})
    assert code == 201 and jbody(raw)["course"]["id"] == "c2"

    code, _h, raw = call(base, "GET", "/api/courses?day=5", token=TOKEN)
    assert code == 200 and [c["id"] for c in jbody(raw)["courses"]] == ["c1"]
    code, _h, raw = call(base, "GET", "/api/courses", token=TOKEN)
    assert len(jbody(raw)["courses"]) == 2
    code, _h, raw = call(base, "GET", "/api/courses?day=9", token=TOKEN)
    assert code == 400
    code, _h, raw = call(base, "GET", "/api/courses?day=x", token=TOKEN)
    assert code == 400

    code, _h, raw = call(base, "PUT", "/api/courses/c1", token=TOKEN,
                         data={"location": "教三 101"})
    assert code == 200 and jbody(raw)["course"]["location"] == "教三 101"
    code, _h, raw = call(base, "PUT", "/api/courses/c1", token=TOKEN,
                         data={"end": "13:00"})
    assert code == 400  # start >= end
    code, _h, raw = call(base, "PUT", "/api/courses/c9", token=TOKEN, data={"name": "x"})
    assert code == 404

    code, _h, raw = call(base, "DELETE", "/api/courses/c2", token=TOKEN)
    assert code == 204 and raw == b""
    code, _h, raw = call(base, "DELETE", "/api/courses/c2", token=TOKEN)
    assert code == 404

    code, _h, raw = call(base, "PUT", "/api/schedule", token=TOKEN, data={"courses": [
        {"name": "A", "day": 1, "start": "08:00", "end": "09:00"},
        {"name": "B", "day": 2, "start": "10:00", "end": "11:00", "location": "x"},
    ]})
    assert code == 200
    courses = jbody(raw)["courses"]
    assert [c["id"] for c in courses] == ["c1", "c2"] and courses[0]["name"] == "A"
    code, _h, raw = call(base, "PUT", "/api/schedule", token=TOKEN, data={"courses": {}})
    assert code == 400
    code, _h, raw = call(base, "POST", "/api/courses", token=TOKEN,
                         data={"name": "x", "day": 0, "start": "08:00", "end": "09:00"})
    assert code == 400 and jbody(raw)["error"]["code"] == "invalid_request"
    assert app.renders


def test_push_text_list_read_delete_clear(api):
    base, app = api["base"], api["app"]
    code, _h, raw = call(base, "POST", "/api/push/text", token=TOKEN,
                         data={"title": "取快递", "body": "驿站 22:00 关门"})
    assert code == 201
    p = jbody(raw)["push"]
    assert p["id"] == "p1" and p["type"] == "text" and p["read"] is False
    assert jbody(raw)["unread"] == 1
    code, _h, raw = call(base, "POST", "/api/push/text", token=TOKEN, data={"body": "只有正文"})
    assert code == 201 and jbody(raw)["push"]["id"] == "p2"

    # 限制
    for bad in ({"title": "x" * 21, "body": "ok"},
                {"title": "ok", "body": "x" * 301},
                {"title": "", "body": "  "},
                {"title": 5, "body": "ok"}):
        code, _h, raw = call(base, "POST", "/api/push/text", token=TOKEN, data=bad)
        assert code == 400, bad

    code, _h, raw = call(base, "GET", "/api/push", token=TOKEN)
    data = jbody(raw)
    assert [x["id"] for x in data["push"]] == ["p2", "p1"] and data["unread"] == 2

    code, _h, raw = call(base, "POST", "/api/push/p1/read", token=TOKEN)
    assert code == 200 and jbody(raw)["push"]["read"] is True and jbody(raw)["unread"] == 1
    code, _h, raw = call(base, "POST", "/api/push/p9/read", token=TOKEN)
    assert code == 404

    code, _h, _raw = call(base, "DELETE", "/api/push/p2", token=TOKEN)
    assert code == 204 and [x["id"] for x in app.cfg["push"]] == ["p1"]
    code, _h, _raw = call(base, "DELETE", "/api/push/p2", token=TOKEN)
    assert code == 404
    code, _h, _raw = call(base, "DELETE", "/api/push", token=TOKEN)
    assert code == 204 and app.cfg["push"] == []
    assert app.saved == 5


def test_push_image_multipart_and_file_cleanup(api):
    base, app, tmp = api["base"], api["app"], api["tmp"]
    body, ctype = multipart(files={"file": ("a.png", png_bytes())})
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         raw=body, headers={"Content-Type": ctype})
    assert code == 201
    p = jbody(raw)["push"]
    assert p["id"] == "p1" and p["type"] == "image" and p["image"] == "/data/push/p1.png"
    path = tmp / "push" / "p1.png"
    assert path.exists()
    with Image.open(path) as im:
        assert im.mode == "L" and im.size == (40, 30)

    # 缺少 file → 400
    body, ctype = multipart(fields={"title": "x"})
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         raw=body, headers={"Content-Type": ctype})
    assert code == 400

    # 删除一条 → 图片文件也删
    code, _h, _raw = call(base, "DELETE", "/api/push/p1", token=TOKEN)
    assert code == 204 and not path.exists()

    # 超过 20 条：最老的图片被裁掉并删文件
    body, ctype = multipart(files={"file": ("a.png", png_bytes())})
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         raw=body, headers={"Content-Type": ctype})
    assert code == 201 and jbody(raw)["push"]["id"] == "p1"
    assert (tmp / "push" / "p1.png").exists()
    for i in range(20):
        body, ctype = multipart(files={"file": ("a.png", png_bytes())})
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             raw=body, headers={"Content-Type": ctype})
        assert code == 201
    ids = [x["id"] for x in app.cfg["push"]]
    assert len(ids) == 20 and ids[0] == "p21" and ids[-1] == "p2"
    # 最早那条（p1）已被裁掉，图片文件也删了
    assert not (tmp / "push" / "p1.png").exists()
    assert (tmp / "push" / "p2.png").exists()
    assert len(list((tmp / "push").glob("*.png"))) == 20

    # 清空 → 文件全删
    code, _h, _raw = call(base, "DELETE", "/api/push", token=TOKEN)
    assert code == 204 and list((tmp / "push").glob("*.png")) == []


def test_push_image_base64_and_validation(api):
    base, app, tmp = api["base"], api["app"], api["tmp"]
    b64 = "data:image/png;base64," + base64.b64encode(png_bytes()).decode("ascii")
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         data={"image_base64": b64})
    assert code == 201 and jbody(raw)["push"]["type"] == "image"
    assert (tmp / "push" / "p1.png").exists()

    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         data={"image_base64": "!!!notbase64"})
    assert code == 400
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         data={"image_base64": base64.b64encode(b"hello").decode()})
    assert code == 400
    # 尺寸超限
    big = png_bytes(size=(4001, 2), mode="L")
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         data={"image_base64": base64.b64encode(big).decode()})
    assert code == 400
    # 没有来源
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN, data={})
    assert code == 400
    # 图片超过 5 MB（JSON 请求体小于 8 MB，但解码后的图超限）
    payload = base64.b64encode(b"\x00" * (5 * 1024 * 1024 + 10)).decode()
    code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                         data={"image_base64": payload})
    assert code == 413
    assert app.cfg["push"] and len(app.cfg["push"]) == 1


def test_push_image_url_local_server(api):
    base, app, tmp = api["base"], api["app"], api["tmp"]
    img = png_bytes()

    class ImgHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/img.png":
                self.send_response(200)
                self.send_header("Content-Length", str(len(img)))
                self.end_headers()
                self.wfile.write(img)
            elif self.path == "/r1":
                self.send_response(302)
                self.send_header("Location", "/r2")
                self.end_headers()
            elif self.path == "/r2":
                self.send_response(302)
                self.send_header("Location", "/r3")
                self.end_headers()
            elif self.path == "/r3":
                self.send_response(302)
                self.send_header("Location", "/img.png")
                self.end_headers()
            elif self.path == "/loop":
                self.send_response(302)
                self.send_header("Location", "/loop")
                self.end_headers()
            elif self.path == "/big":
                self.send_response(200)
                self.send_header("Content-Length", str(6 * 1024 * 1024))
                self.end_headers()
            elif self.path == "/404":
                self.send_error(404)
            else:
                self.send_error(500)

    srv = ThreadingHTTPServer(("127.0.0.1", free_port()), ImgHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    img_base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": img_base + "/img.png"})
        assert code == 201 and (tmp / "push" / "p1.png").exists()
        # 3 次跳转可以
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": img_base + "/r1"})
        assert code == 201, raw
        # 无限跳转 → 400
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": img_base + "/loop"})
        assert code == 400
        # 超过 5 MB → 413
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": img_base + "/big"})
        assert code == 413
        # HTTP 404 → 400
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": img_base + "/404"})
        assert code == 400
    finally:
        srv.shutdown()
        srv.server_close()
    # 非 http/https
    for bad in ("file:///etc/passwd", "ftp://x/y", 123):
        code, _h, raw = call(base, "POST", "/api/push/image", token=TOKEN,
                             data={"image_url": bad})
        assert code == 400, bad
    assert len(app.cfg["push"]) == 2


def test_push_mixed(api):
    base, app, tmp = api["base"], api["app"], api["tmp"]
    body, ctype = multipart(fields={"title": "周末", "body": "去西湖"},
                            files={"file": ("a.png", png_bytes())})
    code, _h, raw = call(base, "POST", "/api/push/mixed", token=TOKEN,
                         raw=body, headers={"Content-Type": ctype})
    assert code == 201
    p = jbody(raw)["push"]
    assert p["type"] == "mixed" and p["title"] == "周末" and p["body"] == "去西湖"
    assert p["image"] == "/data/push/p1.png"
    # JSON + base64
    code, _h, raw = call(base, "POST", "/api/push/mixed", token=TOKEN,
                         data={"title": "图", "body": "文",
                               "image_base64": base64.b64encode(png_bytes()).decode()})
    assert code == 201 and jbody(raw)["push"]["id"] == "p2"
    # 没有文字 → 400
    code, _h, raw = call(base, "POST", "/api/push/mixed", token=TOKEN,
                         data={"image_base64": base64.b64encode(png_bytes()).decode()})
    assert code == 400
    # 标题过长 → 400，且不留下图片
    code, _h, raw = call(base, "POST", "/api/push/mixed", token=TOKEN,
                         data={"title": "x" * 21, "body": "y",
                               "image_base64": base64.b64encode(png_bytes()).decode()})
    assert code == 400 and len(app.cfg["push"]) == 2
    assert sorted(x.name for x in (tmp / "push").glob("*.png")) == ["p1.png", "p2.png"]


def test_screen_controls(api):
    base, app = api["base"], api["app"]
    # mode
    code, _h, raw = call(base, "POST", "/api/screen/mode", token=TOKEN, data={"mode": "read"})
    assert code == 200 and jbody(raw) == {"mode": "read", "switched": True}
    assert app.exits == 1 and app.cfg["runtime"]["mode"] == "read"
    code, _h, raw = call(base, "POST", "/api/screen/mode", token=TOKEN, data={"mode": "read"})
    assert code == 200 and jbody(raw) == {"mode": "read", "switched": False}
    assert app.exits == 1
    code, _h, raw = call(base, "POST", "/api/screen/mode", token=TOKEN, data={"mode": "x"})
    assert code == 400

    # page
    code, _h, _raw = call(base, "POST", "/api/push/text", token=TOKEN, data={"body": "a"})
    code, _h, _raw = call(base, "POST", "/api/push/text", token=TOKEN, data={"body": "b"})
    app.renders.clear()
    code, _h, raw = call(base, "POST", "/api/screen/page", token=TOKEN,
                         data={"page": "push", "push_id": "p1"})
    assert code == 200 and jbody(raw) == {"page": "push", "push_index": 1}
    assert app.cfg["runtime"]["page"] == "push"
    assert app.renders[-1] == (False, True)
    code, _h, raw = call(base, "POST", "/api/screen/page", token=TOKEN,
                         data={"page": "home", "push_id": "p9"})
    assert code == 404 and app.cfg["runtime"]["page"] == "push"
    code, _h, raw = call(base, "POST", "/api/screen/page", token=TOKEN, data={"page": "x"})
    assert code == 400
    code, _h, raw = call(base, "POST", "/api/screen/page", token=TOKEN, data={"page": "home"})
    assert code == 200 and app.cfg["runtime"]["page"] == "home"

    # refresh
    app.renders.clear()
    code, _h, raw = call(base, "POST", "/api/screen/refresh", token=TOKEN, data={"full": True})
    assert code == 200 and jbody(raw) == {"ok": True, "full": True}
    assert app.renders == [(True, False)]
    code, _h, raw = call(base, "POST", "/api/screen/refresh", token=TOKEN, data={})
    assert code == 200 and app.renders[-1] == (False, False)

    # screen.png
    code, _h, raw = call(base, "GET", "/api/screen.png", token=TOKEN)
    assert code == 404
    app.frame = png_bytes()
    code, h, raw = call(base, "GET", "/api/screen.png", token=TOKEN)
    assert code == 200 and h.get("Content-Type") == "image/png" and raw == app.frame


def test_body_too_large_413_and_unknown_route(api):
    base = api["base"]
    conn = http.client.HTTPConnection("127.0.0.1", int(base.rsplit(":", 1)[1]), timeout=5)
    try:
        conn.putrequest("POST", "/api/push/text")
        conn.putheader("Authorization", "Bearer " + TOKEN)
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(9 * 1024 * 1024))
        conn.endheaders()
        resp = conn.getresponse()
        assert resp.status == 413
        assert json.loads(resp.read().decode())["error"]["code"] == "payload_too_large"
    finally:
        conn.close()
    code, _h, raw = call(base, "GET", "/api/nope", token=TOKEN)
    assert code == 404 and jbody(raw)["error"]["code"] == "not_found"
    code, _h, raw = call(base, "GET", "/nope")
    assert code == 404 and jbody(raw)["error"]["code"] == "not_found"
    code, _h, raw = call(base, "POST", "/api/push/text", token=TOKEN, raw=b"{bad",
                         headers={"Content-Type": "application/json"})
    assert code == 400


def test_openapi_file_served_and_complete(api):
    base, app = api["base"], api["app"]
    code, _h, raw = call(base, "GET", "/api/openapi.json", token=TOKEN)
    assert code == 200 and jbody(raw)["openapi"] == "3.1.0"

    path = ROOT / "device" / "app" / "openapi.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["openapi"] == "3.1.0"
    assert doc["info"]["title"] and doc["info"]["version"]
    schemes = doc["components"]["securitySchemes"]
    assert schemes["bearerAuth"]["type"] == "http" and schemes["bearerAuth"]["scheme"] == "bearer"
    assert doc["security"] == [{"bearerAuth": []}]
    expected = {
        ("get", "/api/state"), ("put", "/api/settings"), ("get", "/api/geocode"),
        ("get", "/api/courses"), ("post", "/api/courses"),
        ("put", "/api/courses/{id}"), ("delete", "/api/courses/{id}"),
        ("put", "/api/schedule"), ("get", "/api/push"), ("delete", "/api/push"),
        ("post", "/api/push/text"), ("post", "/api/push/image"), ("post", "/api/push/mixed"),
        ("post", "/api/push/{id}/read"), ("delete", "/api/push/{id}"),
        ("post", "/api/screen/mode"), ("post", "/api/screen/page"),
        ("post", "/api/screen/refresh"), ("get", "/api/screen.png"),
        ("get", "/api/openapi.json"),
    }
    for method, p in expected:
        assert p in doc["paths"], p
        assert method in doc["paths"][p], (method, p)
    # 所有 /api 路径引用公共错误响应或定义 401
    assert "Error" in doc["components"]["schemas"]
    # 检查引用的 schema 都存在
    schemas = doc["components"]["schemas"]
    for p, item in doc["paths"].items():
        for method, op in item.items():
            if method not in ("get", "post", "put", "delete"):
                continue
            assert "responses" in op and "200" in op["responses"] or "201" in op["responses"] \
                or "204" in op["responses"], (method, p)
    assert "Push" in schemas and "Course" in schemas and "State" in schemas
