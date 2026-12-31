"""Kindle 信息屏的 MCP 包装（可选，跑在电脑上，stdio 传输）。

用法：
  pip install mcp
  INFOSCREEN_URL=http://192.168.1.23:8080 INFOSCREEN_TOKEN=<token> \
      python3 mcp/infoscreen_mcp.py

  # 在 Claude Desktop / Claude Code 的 MCP 配置里：
  # command: python3, args: ["/path/to/mcp/infoscreen_mcp.py"],
  # env: {"INFOSCREEN_URL": "http://<kindle-ip>:8080", "INFOSCREEN_TOKEN": "<token>"}

TOKEN 在设备 /mnt/us/infoscreen/data/config.json 的 settings.http.token，
也可以扫主页二维码从 URL 的 t= 参数里拿到。

不装 MCP SDK 也能用：直接 import Client 或在任何语言里按 /api/openapi.json 调 HTTP。
"""
import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional


class ApiError(Exception):
    def __init__(self, status, message, code=""):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


class Client:
    """信息屏 HTTP API 的最小客户端（urllib，无第三方依赖）。"""

    def __init__(self, base_url, token="", timeout=15):
        self.base_url = (base_url or "").rstrip("/")
        self.token = token or ""
        self.timeout = timeout

    def _request(self, method, path, json_body=None, raw=False):
        url = self.base_url + path
        headers = {}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read()
            msg = "HTTP %s" % exc.code
            code = ""
            try:
                err = json.loads(body.decode("utf-8")).get("error", {})
                msg = err.get("message") or msg
                code = err.get("code") or ""
            except Exception:  # noqa: BLE001
                pass
            raise ApiError(exc.code, msg, code)
        except urllib.error.URLError as exc:
            raise ApiError(0, "连不上设备：%s" % exc.reason)
        if raw:
            return body
        if not body:
            return None
        return json.loads(body.decode("utf-8"))

    # ------------------------------------------------------------ 接口

    def get_state(self):
        return self._request("GET", "/api/state")

    def put_settings(self, patch):
        return self._request("PUT", "/api/settings", json_body=patch)

    def geocode(self, q):
        return self._request("GET", "/api/geocode?q=" + urllib.parse.quote(q))

    def list_courses(self, day=None):
        path = "/api/courses"
        if day is not None:
            path += "?day=%d" % int(day)
        return self._request("GET", path)

    def add_course(self, data):
        return self._request("POST", "/api/courses", json_body=data)

    def update_course(self, course_id, patch):
        return self._request(
            "PUT", "/api/courses/" + urllib.parse.quote(str(course_id)), json_body=patch)

    def delete_course(self, course_id):
        self._request("DELETE", "/api/courses/" + urllib.parse.quote(str(course_id)))
        return {"ok": True, "deleted": course_id}

    def replace_schedule(self, courses):
        return self._request("PUT", "/api/schedule", json_body={"courses": courses})

    def list_pushes(self):
        return self._request("GET", "/api/push")

    def push_text(self, title, body):
        return self._request("POST", "/api/push/text",
                             json_body={"title": title, "body": body})

    def push_image_url(self, image_url, title="", body=""):
        payload = {"image_url": image_url}
        if title or body:
            payload["title"] = title
            payload["body"] = body
            path = "/api/push/mixed"
        else:
            path = "/api/push/image"
        return self._request("POST", path, json_body=payload)

    def mark_read(self, push_id):
        return self._request(
            "POST", "/api/push/" + urllib.parse.quote(str(push_id)) + "/read")

    def delete_push(self, push_id):
        self._request("DELETE", "/api/push/" + urllib.parse.quote(str(push_id)))
        return {"ok": True, "deleted": push_id}

    def clear_pushes(self):
        self._request("DELETE", "/api/push")
        return {"ok": True}

    def set_screen_mode(self, mode):
        return self._request("POST", "/api/screen/mode", json_body={"mode": mode})

    def show_page(self, page, push_id=None):
        payload = {"page": page}
        if push_id is not None:
            payload["push_id"] = push_id
        return self._request("POST", "/api/screen/page", json_body=payload)

    def refresh_screen(self, full=False):
        return self._request("POST", "/api/screen/refresh", json_body={"full": bool(full)})

    def get_screen_image(self):
        return self._request("GET", "/api/screen.png", raw=True)


_client_override = None


def set_client(client):
    """测试或嵌入时替换默认客户端；传 None 恢复读环境变量。"""
    global _client_override
    _client_override = client


def get_client():
    if _client_override is not None:
        return _client_override
    url = os.environ.get("INFOSCREEN_URL", "http://127.0.0.1:8080")
    token = os.environ.get("INFOSCREEN_TOKEN", "")
    if not token:
        raise RuntimeError(
            "请设置环境变量 INFOSCREEN_TOKEN（设备 config.json 的 settings.http.token，"
            "或扫码链接里的 t= 参数）")
    return Client(url, token)


# ---------------------------------------------------------------- 15 个工具


def get_state() -> Dict[str, Any]:
    """获取信息屏完整状态：时间、模式、页面、设置、天气、今日课程、投送列表与未读数。"""
    return get_client().get_state()


def set_location(name: str, latitude: Optional[float] = None,
                 longitude: Optional[float] = None) -> Dict[str, Any]:
    """设置天气所在城市。只给城市名即可（设备自动查经纬度）；也可直接给经纬度。"""
    loc = {"name": name}
    if latitude is not None:
        loc["latitude"] = latitude
    if longitude is not None:
        loc["longitude"] = longitude
    return get_client().put_settings({"location": loc})


def list_courses(day: Optional[int] = None) -> Dict[str, Any]:
    """列出课程。day 省略返回全部；1=周一 … 7=周日。"""
    return get_client().list_courses(day)


def add_course(name: str, day: int, start: str, end: str,
               location: str = "") -> Dict[str, Any]:
    """新增一节课：name 课程名（≤20 字），day 1=周一…7=周日，start/end 为 HH:MM，location 可空。"""
    return get_client().add_course({
        "name": name, "day": day, "start": start, "end": end, "location": location,
    })


def update_course(course_id: str, name: Optional[str] = None, day: Optional[int] = None,
                  start: Optional[str] = None, end: Optional[str] = None,
                  location: Optional[str] = None) -> Dict[str, Any]:
    """局部更新一节课：只传要改的字段。"""
    patch = {}
    for key, value in (("name", name), ("day", day), ("start", start),
                       ("end", end), ("location", location)):
        if value is not None:
            patch[key] = value
    return get_client().update_course(course_id, patch)


def delete_course(course_id: str) -> Dict[str, Any]:
    """删除一节课（course_id 形如 c1）。"""
    return get_client().delete_course(course_id)


def replace_schedule(courses: List[Dict[str, Any]]) -> Dict[str, Any]:
    """整表替换课程表。每项 {name, day, start, end, location}；id 会重新生成。"""
    return get_client().replace_schedule(courses)


def push_text(title: str, body: str) -> Dict[str, Any]:
    """往 Kindle 投送一段文字：title ≤20 字，body ≤300 字（至少一个非空）。"""
    return get_client().push_text(title, body)


def push_image_url(image_url: str, title: str = "", body: str = "") -> Dict[str, Any]:
    """用图片 URL 投送（http/https，≤5 MB）。给 title/body 则是图文混排。"""
    return get_client().push_image_url(image_url, title=title, body=body)


def list_pushes() -> Dict[str, Any]:
    """列出投送记录与未读数（最新在前）。"""
    return get_client().list_pushes()


def delete_push(push_id: str) -> Dict[str, Any]:
    """删除一条投送（push_id 形如 p3）。"""
    return get_client().delete_push(push_id)


def set_screen_mode(mode: str) -> Dict[str, Any]:
    """切换模式：mode 为 "info"（信息屏）或 "read"（看书，回 Kindle 书库）。"""
    return get_client().set_screen_mode(mode)


def show_page(page: str, push_id: Optional[str] = None) -> Dict[str, Any]:
    """切换信息屏页面：page 为 "home" 或 "push"；可带 push_id 直接翻到那条投送。"""
    return get_client().show_page(page, push_id=push_id)


def refresh_screen(full: bool = False) -> Dict[str, Any]:
    """立即渲染一帧；full=True 强制整页全刷。"""
    return get_client().refresh_screen(full=full)


def get_screen_image(save_path: Optional[str] = None) -> Dict[str, Any]:
    """获取当前屏幕截图（PNG，base64）。可选 save_path 保存到本地文件。"""
    data = get_client().get_screen_image()
    result = {"bytes": len(data), "base64": base64.b64encode(data).decode("ascii")}
    if save_path:
        with open(save_path, "wb") as fh:
            fh.write(data)
        result["saved"] = save_path
    return result


TOOLS = [
    get_state,
    set_location,
    list_courses,
    add_course,
    update_course,
    delete_course,
    replace_schedule,
    push_text,
    push_image_url,
    list_pushes,
    delete_push,
    set_screen_mode,
    show_page,
    refresh_screen,
    get_screen_image,
]


def build_server():
    """创建 FastMCP 实例并注册 15 个工具（延迟导入 SDK，未安装时给出安装提示）。"""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit(
            "未安装官方 MCP Python SDK：请先运行 pip install mcp（%s）" % exc)
    mcp = FastMCP("infoscreen")
    for fn in TOOLS:
        mcp.tool()(fn)
    return mcp


def main():
    srv = build_server()
    srv.run(transport="stdio")


if __name__ == "__main__":
    main()
