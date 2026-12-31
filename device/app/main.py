"""信息屏守护进程（计划 A 的最小版本，只为验证模式切换协议）。

当前行为：
- 按 --mode 启动；info 模式每 30 秒清屏并画一帧带时间的测试图，read 模式不碰屏幕。
- 极简 HTTP：GET /healthz 返回模式与 pid；POST /mode {"mode": "info"|"read"} 切模式。
- 切模式：先把新模式写进 /data/mode，回完 HTTP 响应再 os._exit(42)，
  由宿主侧 infoscreen.sh 翻转 framework 状态并重启本进程。

计划 B 会把它换成完整实现（配置、渲染、触摸、天气、完整 API），协议不变。
"""
import argparse
import fcntl
import json
import os
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fbink
import modefile

DATA = "/data"
MODE_PATH = os.path.join(DATA, "mode")
FRAME = os.path.join(DATA, "frame.png")
LOG_DIR = os.path.join(DATA, "logs")
RENDER_LOG = os.path.join(LOG_DIR, "render.log")
ADDR_FILE = os.path.join(LOG_DIR, "addr.txt")
PORT = int(os.environ.get("INFOSCREEN_PORT", "8080"))

STATE = {"mode": modefile.MODE_INFO}


SIOCGIFADDR = 0x8915


def iface_ip(ifname):
    """用 ioctl 直接问内核要某块网卡的 IPv4 地址（不依赖路由表/网络连通性）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = struct.pack("256s", ifname.encode("utf-8")[:15])
        raw = fcntl.ioctl(sock.fileno(), SIOCGIFADDR, packed)
        return socket.inet_ntoa(raw[20:24])
    except OSError:
        return None
    finally:
        sock.close()


def local_ip():
    # chroot 里没有外网路由时 UDP connect 会失败退到 127.0.0.1（实测），
    # 所以先问 wlan0 的地址；再退到 UDP connect，最后才 127.0.0.1。
    ip = iface_ip("wlan0")
    if ip and not ip.startswith("127."):
        return ip
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("223.5.5.5", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def write_addr():
    with open(ADDR_FILE, "w") as fh:
        fh.write("%s:%d\n" % (local_ip(), PORT))


def render_once():
    from PIL import Image, ImageDraw

    img = Image.new("L", (fbink.WIDTH, fbink.HEIGHT), 255)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, fbink.WIDTH - 1, 160], fill=0)
    draw.text((40, 60), "info screen  mode=%s" % STATE["mode"], fill=255)
    draw.text((40, 300), time.strftime("%Y-%m-%d %H:%M:%S"), fill=0)
    img.save(FRAME)
    fbink.run(fbink.clear_args())
    fbink.run(fbink.image_args(FRAME, 0, 0))
    with open(RENDER_LOG, "a") as fh:
        fh.write("render %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))


def _exit_soon():
    time.sleep(0.5)
    os._exit(modefile.EXIT_SWITCH)


class Handler(BaseHTTPRequestHandler):
    server_version = "infoscreen/0.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        if self.path == "/healthz":
            self._send(
                200,
                {
                    "mode": STATE["mode"],
                    "pid": os.getpid(),
                    "now": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
        else:
            self._send(404, {"error": {"code": "not_found", "message": self.path}})

    def do_POST(self):
        if self.path != "/mode":
            self._send(404, {"error": {"code": "not_found", "message": self.path}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            self._send(400, {"error": {"code": "invalid_request", "message": "不是 JSON"}})
            return
        target = payload.get("mode")
        if not modefile.valid(target):
            self._send(
                400,
                {"error": {"code": "invalid_request", "message": "mode 必须是 info 或 read"}},
            )
            return
        if target == STATE["mode"]:
            self._send(200, {"mode": target, "switched": False})
            return
        modefile.write_mode(MODE_PATH, target)
        STATE["mode"] = target
        self._send(200, {"mode": target, "switched": True})
        threading.Thread(target=_exit_soon, daemon=True).start()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default=modefile.read_mode(MODE_PATH))
    args = parser.parse_args()
    STATE["mode"] = args.mode if modefile.valid(args.mode) else modefile.MODE_INFO

    os.makedirs(LOG_DIR, exist_ok=True)
    modefile.write_mode(MODE_PATH, STATE["mode"])
    write_addr()

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    if STATE["mode"] == modefile.MODE_INFO:
        while True:
            write_addr()
            render_once()
            time.sleep(30)
    else:
        while True:
            time.sleep(30)


if __name__ == "__main__":
    main()
