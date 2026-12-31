"""mcp/infoscreen_mcp.py 单测：Client 走真实 HTTP（server.py + FakeApp），15 个工具函数齐全。"""
import importlib.util
import json
import pathlib
import sys
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import server  # noqa: E402
import store  # noqa: E402
from test_server import FakeApp, free_port, jbody  # noqa: E402

spec = importlib.util.spec_from_file_location("infoscreen_mcp", str(ROOT / "mcp" / "infoscreen_mcp.py"))
mcp_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp_mod)


@pytest.fixture
def mc(tmp_path, monkeypatch):
    app = FakeApp(tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<html>管理页</html>", encoding="utf-8")
    (tmp_path / "openapi.json").write_text('{"openapi": "3.1.0"}', encoding="utf-8")
    app.frame = b"\x89PNGfake"
    app.geocode_results = [{"name": "上海", "admin1": "上海", "country": "中国",
                            "latitude": 31.22, "longitude": 121.46}]
    srv = server.Server(app, host="127.0.0.1", port=free_port()).start()
    client = mcp_mod.Client("http://127.0.0.1:%d" % srv.port, "0123456789abcdef")
    mcp_mod.set_client(client)
    yield {"app": app, "client": client, "tmp": tmp_path}
    mcp_mod.set_client(None)
    srv.stop()


def test_15_tools_registered():
    assert len(mcp_mod.TOOLS) == 15
    names = [fn.__name__ for fn in mcp_mod.TOOLS]
    assert names == [
        "get_state", "set_location", "list_courses", "add_course", "update_course",
        "delete_course", "replace_schedule", "push_text", "push_image_url",
        "list_pushes", "delete_push", "set_screen_mode", "show_page",
        "refresh_screen", "get_screen_image",
    ]
    for fn in mcp_mod.TOOLS:
        assert fn.__doc__, fn.__name__


def test_get_state_and_set_location(mc):
    st = mcp_mod.get_state()
    assert st["mode"] == "info" and st["page"] == "home"
    res = mcp_mod.set_location("上海")
    assert res["settings"]["location"]["name"] == "上海"
    assert mc["app"].cfg["settings"]["location"]["latitude"] == 31.22
    assert mc["app"].geocode_calls == ["上海"]
    # 直接给经纬度
    res = mcp_mod.set_location("北京", latitude=39.9, longitude=116.4)
    assert res["settings"]["location"]["latitude"] == 39.9


def test_course_tools(mc):
    res = mcp_mod.add_course("操作系统", 5, "14:00", "15:40", "教二 305")
    cid = res["course"]["id"]
    assert cid == "c1"
    assert mcp_mod.list_courses(5)["courses"][0]["name"] == "操作系统"
    assert len(mcp_mod.list_courses()["courses"]) == 1
    res = mcp_mod.update_course(cid, location="教三 101")
    assert res["course"]["location"] == "教三 101"
    mcp_mod.delete_course(cid)
    assert mcp_mod.list_courses()["courses"] == []
    res = mcp_mod.replace_schedule([
        {"name": "A", "day": 1, "start": "08:00", "end": "09:00", "location": ""},
        {"name": "B", "day": 2, "start": "10:00", "end": "11:00", "location": "x"},
    ])
    assert [c["id"] for c in res["courses"]] == ["c1", "c2"]
    with pytest.raises(mcp_mod.ApiError) as exc:
        mcp_mod.add_course("坏课", 8, "10:00", "09:00")
    assert exc.value.status == 400


def test_push_tools(mc):
    res = mcp_mod.push_text("取快递", "驿站 22:00 关门")
    pid = res["push"]["id"]
    assert pid == "p1"
    pushes = mcp_mod.list_pushes()
    assert pushes["push"][0]["title"] == "取快递" and pushes["unread"] == 1
    # 图片 URL（指向本机 server 的 /api/screen.png 需要认证，所以用假 url 会 400）
    with pytest.raises(mcp_mod.ApiError) as exc:
        mcp_mod.push_image_url("file:///etc/passwd")
    assert exc.value.status == 400
    mcp_mod.delete_push(pid)
    assert mcp_mod.list_pushes()["push"] == []
    assert mc["client"].clear_pushes() == {"ok": True}


def test_push_image_url_image_and_mixed(mc):
    import io
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 10), (10, 20, 30)).save(buf, format="PNG")
    img = buf.getvalue()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(img)))
            self.end_headers()
            self.wfile.write(img)

    srv = ThreadingHTTPServer(("127.0.0.1", free_port()), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/a.png" % srv.server_address[1]
    try:
        res = mcp_mod.push_image_url(url)
        assert res["push"]["type"] == "image" and res["push"]["image"].endswith(".png")
        res = mcp_mod.push_image_url(url, title="周末", body="去西湖")
        assert res["push"]["type"] == "mixed" and res["push"]["title"] == "周末"
        assert (mc["tmp"] / "push" / (res["push"]["id"] + ".png")).exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_screen_tools(mc):
    assert mcp_mod.show_page("push")["page"] == "push"
    assert mc["app"].cfg["runtime"]["page"] == "push"
    res = mcp_mod.refresh_screen(full=True)
    assert res == {"ok": True, "full": True}
    assert mc["app"].renders[-1] == (True, False)
    res = mcp_mod.set_screen_mode("read")
    assert res == {"mode": "read", "switched": True}
    assert mc["app"].exits == 1
    img = mcp_mod.get_screen_image()
    assert img["bytes"] == len(mc["app"].frame)
    import base64
    assert base64.b64decode(img["base64"]) == mc["app"].frame
    out = mc["tmp"] / "shot.png"
    res = mcp_mod.get_screen_image(save_path=str(out))
    assert out.read_bytes() == mc["app"].frame and res["saved"] == str(out)


def test_auth_error_and_connection_error(mc):
    bad = mcp_mod.Client(mc["client"].base_url, "wrong")
    mcp_mod.set_client(bad)
    with pytest.raises(mcp_mod.ApiError) as exc:
        mcp_mod.get_state()
    assert exc.value.status == 401 and exc.value.code == "unauthorized"
    # 连不上
    dead = mcp_mod.Client("http://127.0.0.1:1", "x", timeout=2)
    mcp_mod.set_client(dead)
    with pytest.raises(mcp_mod.ApiError) as exc:
        mcp_mod.get_state()
    assert exc.value.status == 0 and "连不上" in exc.value.message


def test_get_client_requires_token(monkeypatch):
    mcp_mod.set_client(None)
    monkeypatch.setenv("INFOSCREEN_URL", "http://192.168.1.23:8080")
    monkeypatch.setenv("INFOSCREEN_TOKEN", "")
    with pytest.raises(RuntimeError) as exc:
        mcp_mod.get_client()
    assert "INFOSCREEN_TOKEN" in str(exc.value)
    monkeypatch.setenv("INFOSCREEN_TOKEN", "tok")
    c = mcp_mod.get_client()
    assert c.base_url == "http://192.168.1.23:8080" and c.token == "tok"


def test_build_server_without_sdk_or_with_fake():
    # 未安装 SDK 时 SystemExit 带安装提示
    try:
        import mcp.server.fastmcp  # noqa: F401
        have = True
    except ImportError:
        have = False
    if not have:
        with pytest.raises(SystemExit) as exc:
            mcp_mod.build_server()
        assert "pip install mcp" in str(exc.value)
    else:
        srv = mcp_mod.build_server()
        assert srv is not None
    # 用假 SDK 验证注册了 15 个工具
    import types
    registered = []

    class FakeFastMCP:
        def __init__(self, name):
            self.name = name

        def tool(self):
            def deco(fn):
                registered.append(fn.__name__)
                return fn
            return deco

        def run(self, transport=None):
            registered.append("run:" + str(transport))

    fake = types.ModuleType("mcp")
    fake_server = types.ModuleType("mcp.server")
    fake_fastmcp = types.ModuleType("mcp.server.fastmcp")
    fake_fastmcp.FastMCP = FakeFastMCP
    saved = {k: sys.modules.get(k) for k in ("mcp", "mcp.server", "mcp.server.fastmcp")}
    sys.modules["mcp"] = fake
    sys.modules["mcp.server"] = fake_server
    sys.modules["mcp.server.fastmcp"] = fake_fastmcp
    try:
        srv = mcp_mod.build_server()
        assert srv.name == "infoscreen"
        assert len(registered) == 15
        mcp_mod.main()
        assert registered[-1] == "run:stdio"
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
