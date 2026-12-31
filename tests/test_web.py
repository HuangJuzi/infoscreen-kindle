"""手机管理页 device/web/index.html 静态检查：单文件、无外部依赖、接口路径齐全。"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = ROOT / "device" / "web" / "index.html"


def text():
    return HTML.read_text(encoding="utf-8")


def test_single_file_no_external_deps():
    t = text()
    assert t.lstrip().startswith("<!DOCTYPE html>")
    assert "<script src=" not in t and "<script src =" not in t
    assert "<link" not in t or 'rel="icon"' in t
    assert re.search(r"<link[^>]+href=[\"']https?://", t) is None
    assert re.search(r"<script[^>]+src=[\"']https?://", t) is None
    assert re.search(r"<img[^>]+src=[\"']https?://", t) is None
    assert "@import" not in t
    assert "http://" not in t and "https://" not in t  # 全部走同源相对路径


def test_sections_present():
    t = text()
    for title in ("状态", "位置", "课程表", "投送", "设置", "关于"):
        assert "<h2>%s</h2>" % title in t
    for fn in ("switchMode", "searchCity", "pickCity", "saveCourse", "deleteCourse",
               "sendPush", "deletePush", "clearPushes", "saveSettings", "showPage",
               "refreshScreen", "togglePreview"):
        assert ("function %s(" % fn) in t, fn
        assert ("window.%s = %s" % (fn, fn)) in t, fn


def test_token_from_url_cookie_and_storage():
    t = text()
    assert "URLSearchParams(location.search).get('t')" in t
    assert "readCookie('token')" in t
    assert "sessionStorage" in t
    assert "Authorization" in t and "Bearer " in t
    assert "document.cookie" in t


def test_mode_switch_retries_once():
    t = text()
    assert "/api/screen/mode" in t
    # 第一次失败（无 status 的网络错误）→ 等待后重试一次
    assert "sleep(1500)" in t
    assert "waitForMode" in t


def test_api_paths_match_server():
    t = text()
    for path in ("/api/state", "/api/settings", "/api/geocode", "/api/courses",
                 "/api/push/text", "/api/push/mixed", "/api/push/image", "/api/push",
                 "/api/screen/mode", "/api/screen/page", "/api/screen/refresh",
                 "/api/screen.png", "/api/openapi.json"):
        assert path in t, path


def test_has_viewport_and_utf8():
    t = text()
    assert 'charset="utf-8"' in t
    assert 'name="viewport"' in t


def test_no_unclosed_script_or_template_literal():
    t = text()
    # 用 ES5 风格写法，兼容旧浏览器
    assert t.count("<script") == 1 and t.count("</script>") == 1
    assert "`" not in t
