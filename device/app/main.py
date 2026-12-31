"""信息屏守护进程入口。

用法：python3 /app/main.py [--mode info|read]

环境变量：
  INFOSCREEN_DATA   数据目录，默认 /data（config.json、weather.json、touch.json、frame.png…）
  INFOSCREEN_WEB    手机管理页目录，默认 /web
  INFOSCREEN_ASSETS 字体与图标目录，默认 /assets
  INFOSCREEN_PORT   HTTP 端口，默认取 config.json 的 settings.http.port（8080）

模式切换协议：切模式时把新模式写进 /data/mode、config.json 的 runtime.mode，
回完 HTTP 响应后以退出码 42 退出，宿主侧 infoscreen.sh loop 翻转 framework 并重启本进程。
"""
import argparse
import os
import signal
import socket
import threading

import daemon as daemon_mod
import modefile


def iface_ip(ifname):
    """用 ioctl 直接问内核要某块网卡的 IPv4 地址（不依赖路由表/网络连通性）。"""
    return daemon_mod.iface_ip(ifname)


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


def main(argv=None):
    data_dir = os.environ.get("INFOSCREEN_DATA", "/data")
    web_dir = os.environ.get("INFOSCREEN_WEB", "/web")
    assets_dir = os.environ.get("INFOSCREEN_ASSETS", "/assets")
    port_env = os.environ.get("INFOSCREEN_PORT", "")
    port = int(port_env) if port_env.strip().isdigit() else None
    openapi_path = os.environ.get("INFOSCREEN_OPENAPI", "/app/openapi.json")

    mode_path = os.path.join(data_dir, "mode")
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default=modefile.read_mode(mode_path))
    args = parser.parse_args(argv)
    mode = args.mode if modefile.valid(args.mode) else modefile.MODE_INFO

    os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)
    try:
        modefile.write_mode(mode_path, mode)
    except OSError:
        pass

    d = daemon_mod.Daemon(
        data_dir=data_dir,
        web_dir=web_dir,
        assets_dir=assets_dir,
        openapi_path=openapi_path,
        mode=mode,
        port=port,
        ip_fn=local_ip,
    )
    stop = threading.Event()

    def _stop(_signum, _frame):
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    d.run(stop_event=stop)


if __name__ == "__main__":
    main()
