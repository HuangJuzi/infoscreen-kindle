"""HTTP 服务：手机管理页 + REST API（设计文档 §9）。

认证：Authorization: Bearer <token> / ?t=<token> / cookie token=<token>。
错误统一 {"error": {"code": "...", "message": "..."}}。

业务状态都在 app（daemon.Daemon）里；server 只做协议、校验、图片处理。
app 需要提供：lock、cfg、token()、save()、request_render()、state()、geocode()、
weather_refresh()、switch_mode()、schedule_exit()、frame_png()、data_dir、web_dir、
openapi_path。
"""
import base64
import hmac
import io
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

import store

MAX_BODY = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_SIDE = 4000
MAX_REDIRECTS = 3


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class _LimitedRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS


def download_image(url, timeout=15):
    """下载 image_url：只允许 http/https，最多 3 次跳转，≤5 MB。"""
    if not isinstance(url, str):
        raise ApiError(400, "invalid_request", "image_url 必须是字符串")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise ApiError(400, "invalid_request", "image_url 只支持 http/https")
    opener = urllib.request.build_opener(_LimitedRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "infoscreen/1.0"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            final = urllib.parse.urlsplit(resp.geturl())
            if final.scheme not in ("http", "https"):
                raise ApiError(400, "invalid_request", "重定向到了不支持的协议")
            length = resp.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_IMAGE_BYTES:
                raise ApiError(413, "payload_too_large", "图片超过 5 MB")
            data = resp.read(MAX_IMAGE_BYTES + 1)
    except ApiError:
        raise
    except urllib.error.HTTPError as exc:
        raise ApiError(400, "invalid_request", "图片下载失败：HTTP %s" % exc.code)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(400, "invalid_request", "图片下载失败：%s" % exc)
    if len(data) > MAX_IMAGE_BYTES:
        raise ApiError(413, "payload_too_large", "图片超过 5 MB")
    return data


def process_image(data):
    """校验并转成 8 位灰度 PNG 字节。"""
    if not data:
        raise ApiError(400, "invalid_request", "图片为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise ApiError(413, "payload_too_large", "图片超过 5 MB")
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
            if w > MAX_IMAGE_SIDE or h > MAX_IMAGE_SIDE:
                raise ApiError(400, "invalid_request",
                               "图片不能超过 %d×%d 像素" % (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            gray = im.convert("L")
    except ApiError:
        raise
    except Exception:
        raise ApiError(400, "invalid_request", "不是有效的图片文件")
    out = io.BytesIO()
    gray.save(out, format="PNG", optimize=True)
    return out.getvalue()


def parse_multipart(content_type, body):
    """极简 multipart/form-data 解析 → (fields, files)。

    fields: {name: bytes}；files: {name: (filename, bytes)}。
    """
    fields = {}
    files = {}
    boundary = None
    for part in content_type.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            boundary = part[len("boundary="):].strip('"')
    if not boundary:
        raise ApiError(400, "invalid_request", "multipart 缺少 boundary")
    sep = ("--" + boundary).encode("utf-8")
    for chunk in body.split(sep):
        if chunk in (b"", b"--", b"--\r\n", b"\r\n"):
            continue
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.startswith(b"--"):
            continue
        head, marker, data = chunk.partition(b"\r\n\r\n")
        if not marker:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        name = None
        filename = None
        for line in head.split(b"\r\n"):
            text = line.decode("utf-8", "replace")
            if text.lower().startswith("content-disposition:"):
                for item in text.split(";")[1:]:
                    item = item.strip()
                    if item.startswith("name="):
                        name = item[5:].strip('"')
                    elif item.startswith("filename="):
                        filename = item[9:].strip('"')
        if name is None:
            continue
        if filename is not None:
            files[name] = (filename, data)
        else:
            fields[name] = data
    return fields, files


def _check_text(title, body):
    if title is None:
        title = ""
    if body is None:
        body = ""
    if not isinstance(title, str) or not isinstance(body, str):
        raise ApiError(400, "invalid_request", "title 和 body 必须是字符串")
    title = title.strip()
    body = body.strip()
    if len(title) > store.MAX_TITLE:
        raise ApiError(400, "invalid_request", "标题不能超过 %d 个字" % store.MAX_TITLE)
    if len(body) > store.MAX_BODY:
        raise ApiError(400, "invalid_request", "正文不能超过 %d 个字" % store.MAX_BODY)
    if not title and not body:
        raise ApiError(400, "invalid_request", "标题和正文不能都为空")
    return title, body


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "infoscreen/1.0"

        def log_message(self, fmt, *args):
            pass

        # ---------------- 响应工具

        def _send_bytes(self, code, body, content_type, headers=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
                self.wfile.flush()

        def _json(self, code, payload, headers=None):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, body, "application/json; charset=utf-8", headers)

        def _error(self, status, code, message):
            self._json(status, {"error": {"code": code, "message": message}})

        def _no_content(self):
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        # ---------------- 认证 / 请求体

        def _query(self):
            return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

        def _token_ok(self, allow_cookie=True):
            token = app.token()
            if not token:
                return False
            header = self.headers.get("Authorization", "")
            if header.startswith("Bearer "):
                if hmac.compare_digest(header[7:].strip(), token):
                    return True
            q = self._query().get("t", [""])[0]
            if q and hmac.compare_digest(q, token):
                return True
            if allow_cookie:
                cookie = self.headers.get("Cookie", "")
                for item in cookie.split(";"):
                    k, _, v = item.strip().partition("=")
                    if k == "token" and v and hmac.compare_digest(v, token):
                        return True
            return False

        def _require_auth(self):
            if not self._token_ok():
                raise ApiError(401, "unauthorized", "需要 token")

        def _read_raw(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ApiError(400, "invalid_request", "Content-Length 无效")
            if length > MAX_BODY:
                self.close_connection = True
                raise ApiError(413, "payload_too_large", "请求体超过 8 MB")
            return self.rfile.read(length) if length > 0 else b""

        def _read_json(self):
            raw = self._read_raw()
            if not raw:
                return {}
            try:
                data = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise ApiError(400, "invalid_request", "不是有效的 JSON")
            if not isinstance(data, dict):
                raise ApiError(400, "invalid_request", "请求体必须是 JSON 对象")
            return data

        def _extract_image_request(self):
            """从 multipart / JSON(base64 或 url) 里取图片字节，返回 (bytes, fields)。"""
            ctype = self.headers.get("Content-Type", "") or ""
            raw = self._read_raw()
            if ctype.startswith("multipart/form-data"):
                fields_b, files = parse_multipart(ctype, raw)
                if "file" not in files:
                    raise ApiError(400, "invalid_request", "multipart 缺少 file 字段")
                data = files["file"][1]
                fields = {}
                for k, v in fields_b.items():
                    fields[k] = v.decode("utf-8", "replace")
                return data, fields
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                raise ApiError(400, "invalid_request", "不是有效的 JSON")
            if not isinstance(payload, dict):
                raise ApiError(400, "invalid_request", "请求体必须是 JSON 对象")
            if "image_base64" in payload:
                b64 = payload["image_base64"]
                if not isinstance(b64, str) or not b64:
                    raise ApiError(400, "invalid_request", "image_base64 必须是字符串")
                if b64.startswith("data:"):
                    _, _, b64 = b64.partition(",")
                try:
                    data = base64.b64decode(b64, validate=False)
                except Exception:
                    raise ApiError(400, "invalid_request", "image_base64 不是合法的 base64")
                return data, payload
            if "image_url" in payload:
                return download_image(payload["image_url"]), payload
            raise ApiError(400, "invalid_request",
                           "需要 multipart file、image_base64 或 image_url 之一")

        # ---------------- 路由分派

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def _dispatch(self, method):
            try:
                self._route(method)
            except ApiError as exc:
                self._error(exc.status, exc.code, exc.message)
            except store.ValidationError as exc:
                self._error(400, "invalid_request", str(exc))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:  # noqa: BLE001
                self._error(500, "internal_error", "%s: %s" % (type(exc).__name__, exc))

        def _route(self, method):
            path = urllib.parse.urlsplit(self.path).path
            if len(path) > 1 and path.endswith("/"):
                path = path[:-1]

            # ---- 无需认证
            if method == "GET" and path == "/healthz":
                self._json(200, {
                    "mode": app.cfg.get("runtime", {}).get("mode", "info"),
                    "pid": os.getpid(),
                    "now": time.strftime("%Y-%m-%d %H:%M:%S"),
                })
                return
            if method == "POST" and path == "/mode":
                self._legacy_mode()
                return
            if method == "GET" and path in ("/", "/index.html"):
                self._phone_page()
                return
            if method == "GET" and path == "/favicon.ico":
                self._no_content()
                return

            if not path.startswith("/api/"):
                raise ApiError(404, "not_found", "没有这个路径：%s" % path)
            self._require_auth()
            if path == "/api/openapi.json":
                self._openapi()
                return
            if path == "/api/state" and method == "GET":
                self._json(200, app.state())
                return
            if path == "/api/settings" and method == "PUT":
                self._put_settings()
                return
            if path == "/api/geocode" and method == "GET":
                self._geocode()
                return
            if path == "/api/courses":
                if method == "GET":
                    self._list_courses()
                    return
                if method == "POST":
                    self._add_course()
                    return
            if path == "/api/schedule" and method == "PUT":
                self._replace_schedule()
                return
            if path.startswith("/api/courses/"):
                cid = path[len("/api/courses/"):]
                if method == "PUT":
                    self._update_course(cid)
                    return
                if method == "DELETE":
                    self._delete_course(cid)
                    return
            if path == "/api/push":
                if method == "GET":
                    self._list_push()
                    return
                if method == "DELETE":
                    self._clear_push()
                    return
            if path == "/api/push/text" and method == "POST":
                self._push_text()
                return
            if path == "/api/push/image" and method == "POST":
                self._push_image(mixed=False)
                return
            if path == "/api/push/mixed" and method == "POST":
                self._push_image(mixed=True)
                return
            if path.startswith("/api/push/"):
                rest = path[len("/api/push/"):]
                if rest.endswith("/read") and method == "POST":
                    self._mark_read(rest[:-len("/read")])
                    return
                if "/" not in rest and method == "DELETE":
                    self._delete_push(rest)
                    return
            if path == "/api/screen/mode" and method == "POST":
                self._screen_mode()
                return
            if path == "/api/screen/page" and method == "POST":
                self._screen_page()
                return
            if path == "/api/screen/refresh" and method == "POST":
                self._screen_refresh()
                return
            if path == "/api/screen.png" and method == "GET":
                self._screen_png()
                return
            raise ApiError(404, "not_found", "没有这个接口：%s %s" % (method, path))

        # ---------------- 手机页 / 兼容旧探针

        def _phone_page(self):
            if not self._token_ok(allow_cookie=True):
                # 无 token 时只给一句提示
                body = "请扫描 Kindle 屏幕上的二维码".encode("utf-8")
                self._send_bytes(401, body, "text/plain; charset=utf-8")
                return
            path = os.path.join(app.web_dir, "index.html")
            try:
                with open(path, "rb") as fh:
                    body = fh.read()
            except OSError:
                raise ApiError(404, "not_found", "管理页文件不存在")
            headers = {}
            q = self._query().get("t", [""])[0]
            if q and hmac.compare_digest(q, app.token()):
                headers["Set-Cookie"] = "token=%s; Path=/; Max-Age=31536000; SameSite=Lax" % q
            self._send_bytes(200, body, "text/html; charset=utf-8", headers)

        def _legacy_mode(self):
            payload = self._read_json()
            target = payload.get("mode")
            if target not in ("info", "read"):
                raise ApiError(400, "invalid_request", "mode 必须是 info 或 read")
            switched = app.switch_mode(target)
            if switched:
                # 先排退出再回响应：退出有 exit_delay，保证客户端先拿到 200
                app.schedule_exit()
            self._json(200, {"mode": target, "switched": switched})

        # ---------------- 状态 / 设置 / 城市

        def _put_settings(self):
            payload = self._read_json()
            patch = dict(payload)
            if "location" in patch:
                loc = patch["location"]
                if not isinstance(loc, dict):
                    raise ApiError(400, "invalid_request", "location 必须是对象")
                if "latitude" not in loc or "longitude" not in loc:
                    name = loc.get("name")
                    if not isinstance(name, str) or not name.strip():
                        raise ApiError(400, "invalid_request", "需要 location.name 或经纬度")
                    results = app.geocode(name.strip())
                    if not results:
                        raise ApiError(400, "invalid_request", "找不到这个地点：%s" % name)
                    r = results[0]
                    loc = dict(loc)
                    loc["name"] = name.strip()
                    loc["latitude"] = r.get("latitude")
                    loc["longitude"] = r.get("longitude")
                    patch["location"] = loc
            with app.lock:
                store.update_settings(app.cfg, patch)
                app.save()
                settings = store.public_settings(app.cfg)
            app.request_render()
            if "location" in patch or "weather" in patch:
                app.weather_refresh()
            self._json(200, {"settings": settings})

        def _geocode(self):
            q = self._query().get("q", [""])[0].strip()
            if not q:
                self._json(200, {"results": []})
                return
            try:
                results = app.geocode(q)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(500, "internal_error", "城市搜索失败：%s" % exc)
            self._json(200, {"results": results})

        # ---------------- 课程

        def _list_courses(self):
            day_s = self._query().get("day", [""])[0]
            with app.lock:
                courses = list(app.cfg.get("courses", []))
            if day_s:
                try:
                    day = int(day_s)
                except ValueError:
                    raise ApiError(400, "invalid_request", "day 必须是 1-7")
                if not 1 <= day <= 7:
                    raise ApiError(400, "invalid_request", "day 必须是 1-7")
                courses = [c for c in courses if c.get("day") == day]
            courses.sort(key=lambda c: (c.get("day", 0), c.get("start", "")))
            self._json(200, {"courses": courses})

        def _add_course(self):
            payload = self._read_json()
            with app.lock:
                course = store.add_course(app.cfg, payload)
                app.save()
            app.request_render()
            self._json(201, {"course": course})

        def _update_course(self, cid):
            payload = self._read_json()
            with app.lock:
                try:
                    course = store.update_course(app.cfg, cid, payload)
                except KeyError:
                    raise ApiError(404, "not_found", "没有这节课：%s" % cid)
                app.save()
            app.request_render()
            self._json(200, {"course": course})

        def _delete_course(self, cid):
            with app.lock:
                if not store.delete_course(app.cfg, cid):
                    raise ApiError(404, "not_found", "没有这节课：%s" % cid)
                app.save()
            app.request_render()
            self._no_content()

        def _replace_schedule(self):
            payload = self._read_json()
            if "courses" not in payload:
                raise ApiError(400, "invalid_request", "缺少 courses")
            with app.lock:
                courses = store.replace_schedule(app.cfg, payload["courses"])
                app.save()
            app.request_render()
            self._json(200, {"courses": courses})

        # ---------------- 投送

        def _push_summary(self):
            return {
                "push": list(app.cfg.get("push", [])),
                "unread": store.unread_count(app.cfg),
                "push_index": app.cfg.get("runtime", {}).get("push_index", 0),
            }

        def _list_push(self):
            with app.lock:
                self._json(200, self._push_summary())

        def _push_dir(self):
            d = os.path.join(app.data_dir, "push")
            os.makedirs(d, exist_ok=True)
            return d

        def _remove_push_files(self, pushes):
            d = self._push_dir()
            for p in pushes:
                img = p.get("image")
                if isinstance(img, str) and img.startswith("/data/push/"):
                    try:
                        os.remove(os.path.join(d, os.path.basename(img)))
                    except OSError:
                        pass

        def _push_text(self):
            payload = self._read_json()
            title, body = _check_text(payload.get("title", ""), payload.get("body", ""))
            with app.lock:
                push, dropped = store.add_push(app.cfg, {
                    "type": "text", "title": title, "body": body,
                    "created_at": int(time.time()),
                })
                app.save()
                self._remove_push_files(dropped)
                summary = self._push_summary()
            app.request_render()
            self._json(201, {"push": push, "unread": summary["unread"]})

        def _push_image(self, mixed):
            data, fields = self._extract_image_request()
            png = process_image(data)
            if mixed:
                title, body = _check_text(fields.get("title", ""), fields.get("body", ""))
            else:
                title, body = "", ""
            with app.lock:
                push, dropped = store.add_push(app.cfg, {
                    "type": "mixed" if mixed else "image",
                    "title": title, "body": body, "image": None,
                    "created_at": int(time.time()),
                })
                path = os.path.join(self._push_dir(), push["id"] + ".png")
                try:
                    with open(path, "wb") as fh:
                        fh.write(png)
                except OSError as exc:
                    app.cfg["push"].remove(push)
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                    raise ApiError(500, "internal_error", "保存图片失败：%s" % exc)
                push["image"] = "/data/push/%s.png" % push["id"]
                app.save()
                self._remove_push_files(dropped)
                summary = self._push_summary()
            app.request_render()
            self._json(201, {"push": push, "unread": summary["unread"]})

        def _mark_read(self, pid):
            with app.lock:
                push = store.mark_read(app.cfg, pid)
                if push is None:
                    raise ApiError(404, "not_found", "没有这条投送：%s" % pid)
                app.save()
                summary = self._push_summary()
            app.request_render()
            self._json(200, {"push": push, "unread": summary["unread"]})

        def _delete_push(self, pid):
            with app.lock:
                push = store.delete_push(app.cfg, pid)
                if push is None:
                    raise ApiError(404, "not_found", "没有这条投送：%s" % pid)
                app.save()
                self._remove_push_files([push])
            app.request_render()
            self._no_content()

        def _clear_push(self):
            with app.lock:
                removed = store.clear_push(app.cfg)
                app.save()
                self._remove_push_files(removed)
            app.request_render()
            self._no_content()

        # ---------------- 屏幕控制

        def _screen_mode(self):
            payload = self._read_json()
            target = payload.get("mode")
            if target not in ("info", "read"):
                raise ApiError(400, "invalid_request", "mode 必须是 info 或 read")
            switched = app.switch_mode(target)
            if switched:
                # 先排退出再回响应：退出有 exit_delay，保证客户端先拿到 200
                app.schedule_exit()
            self._json(200, {"mode": target, "switched": switched})

        def _screen_page(self):
            payload = self._read_json()
            page = payload.get("page")
            if page not in ("home", "push"):
                raise ApiError(400, "invalid_request", "page 必须是 home 或 push")
            with app.lock:
                rt = app.cfg.setdefault("runtime", {})
                old_page = rt.get("page", "home")
                rt["page"] = page
                pid = payload.get("push_id")
                if pid is not None:
                    pushes = app.cfg.get("push", [])
                    found = None
                    for i, p in enumerate(pushes):
                        if p.get("id") == pid:
                            found = i
                            break
                    if found is None:
                        rt["page"] = old_page
                        raise ApiError(404, "not_found", "没有这条投送：%s" % pid)
                    rt["push_index"] = found
                idx = store.clamp_push_index(app.cfg)
                app.save()
            app.request_render(page_changed=True)
            self._json(200, {"page": page, "push_index": idx})

        def _screen_refresh(self):
            payload = self._read_json()
            full = bool(payload.get("full", False))
            app.request_render(full=full)
            self._json(200, {"ok": True, "full": full})

        def _screen_png(self):
            data = app.frame_png()
            if not data:
                raise ApiError(404, "not_found", "还没有渲染过画面")
            self._send_bytes(200, data, "image/png")

        def _openapi(self):
            try:
                with open(app.openapi_path, "rb") as fh:
                    body = fh.read()
            except OSError:
                raise ApiError(404, "not_found", "openapi.json 不存在")
            self._send_bytes(200, body, "application/json; charset=utf-8")

    return Handler


class Server:
    """后台线程里的 HTTP 服务。"""

    def __init__(self, app, host="0.0.0.0", port=8080):
        self.app = app
        self.httpd = ThreadingHTTPServer((host, port), make_handler(app))
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       kwargs={"poll_interval": 0.2}, daemon=True)

    @property
    def port(self):
        return self.httpd.server_address[1]

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:  # noqa: BLE001
            pass


def serve(app, host="0.0.0.0", port=8080):
    return Server(app, host, port).start()
