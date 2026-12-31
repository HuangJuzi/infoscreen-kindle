"""守护进程核心：配置、渲染循环、触摸、天气、模式切换（设计文档 §4 / §7 / §9）。

单进程多线程：
- 主线程（info 模式）：渲染循环，每 refresh.interval_sec 渲染一帧；
  render_event 立刻唤醒；墙钟/单调钟漂移 > 5 s（休眠唤醒）→ 整页重绘；
  投送页停留满 5 s → 标已读并重绘角标。
- read 模式：不画屏、不读触摸，只跑 HTTP + 天气。
- HTTP 线程：server.Server（server.py），本类提供 app 接口。
- 触摸线程：touch.TouchReader → on_tap。
- 天气线程：启动即拉，之后每 interval_min 或 weather_event。
"""
import copy
import datetime
import fcntl
import json
import os
import socket
import struct
import threading
import time

import modefile
import render
import screen as screen_mod
import server as server_mod
import store
import touch
import weather as weather_mod

DRIFT_SEC = 5.0
PUSH_READ_DELAY = 5.0
WEATHER_TIMEOUT = 10


def iface_ip(ifname):
    """用 ioctl 直接问内核要某块网卡的 IPv4 地址（不依赖路由表/网络连通性）。"""
    SIOCGIFADDR = 0x8915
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


class Daemon:
    """信息屏守护进程的全部状态与后台循环（线程安全，共享状态都在 self.lock 下）。"""

    def __init__(self, data_dir, web_dir=None, assets_dir=None, openapi_path=None,
                 mode=modefile.MODE_INFO, port=None, screen_cfg=None, runner=None,
                 weather_fetch=None, geocode_fn=None, ip_fn=None, exit_fn=None,
                 exit_delay=0.5, now_fn=None, mono_fn=None):
        self.data_dir = data_dir
        self.web_dir = web_dir or os.path.join(data_dir, "web")
        self.assets_dir = assets_dir or "/assets"
        self.openapi_path = openapi_path or "/app/openapi.json"
        self.lock = threading.RLock()
        self.config_path = os.path.join(data_dir, "config.json")
        self.mode_path = os.path.join(data_dir, "mode")
        self.weather_path = os.path.join(data_dir, "weather.json")
        self.screen_png_path = os.path.join(data_dir, "screen.png")
        self.addr_path = os.path.join(data_dir, "logs", "addr.txt")
        self.cfg = store.load(self.config_path)
        if not modefile.valid(mode):
            mode = modefile.MODE_INFO
        self.mode = mode
        self.cfg["runtime"]["mode"] = mode
        try:
            # 首次启动就把默认配置（含随机 token）落盘，保证二维码里的 token 重启不变
            self.save()
        except OSError:
            pass
        self.port = port if port is not None else int(
            self.cfg["settings"]["http"].get("port", 8080))
        self.ip_fn = ip_fn or local_ip
        self.weather_fetch = weather_fetch or weather_mod.fetch
        self.geocode_fn = geocode_fn or weather_mod.geocode
        self.exit_fn = exit_fn or os._exit
        self.exit_delay = exit_delay
        self.time_fn = now_fn or time.time
        self.mono_fn = mono_fn or time.monotonic
        self.render_event = threading.Event()
        self.weather_event = threading.Event()
        self.weather = weather_mod.load_cache(self.weather_path)
        self.screen = screen_mod.Screen(data_dir, screen_cfg=screen_cfg, runner=runner)
        self.force_full = False
        self.page_changed = False
        self.last_wall = self.time_fn()
        self.last_mono = self.mono_fn()
        self._shown = None  # (push_id, first_seen_ts) 投送页停留计时
        self._exiting = False
        self.server = None

    # ------------------------------------------------------------ server 接口

    def token(self):
        return self.cfg["settings"]["http"]["token"]

    def save(self):
        store.save(self.config_path, self.cfg)

    def request_render(self, full=False, page_changed=False):
        with self.lock:
            if full:
                self.force_full = True
            if page_changed:
                self.page_changed = True
            self.render_event.set()

    def weather_refresh(self):
        self.weather_event.set()

    def geocode(self, q):
        return self.geocode_fn(q)

    def state(self):
        now = datetime.datetime.now()
        with self.lock:
            cfg = copy.deepcopy(self.cfg)
            wx = copy.deepcopy(self.weather)
        return {
            "now": now.strftime("%Y-%m-%d %H:%M:%S"),
            "now_ts": int(now.timestamp()),
            "mode": cfg["runtime"].get("mode", self.mode),
            "page": cfg["runtime"].get("page", "home"),
            "push_index": cfg["runtime"].get("push_index", 0),
            "settings": store.public_settings(cfg),
            "weather": wx,
            "courses_today": store.courses_today(cfg, now.date()),
            "courses": cfg.get("courses", []),
            "push": cfg.get("push", []),
            "unread": store.unread_count(cfg),
            "ip": self.ip_fn(),
            "port": self.port,
        }

    def frame_png(self):
        try:
            with open(self.screen_png_path, "rb") as fh:
                return fh.read()
        except OSError:
            return None

    def write_addr(self):
        try:
            os.makedirs(os.path.dirname(self.addr_path), exist_ok=True)
            with open(self.addr_path, "w") as fh:
                fh.write("%s:%d\n" % (self.ip_fn(), self.port))
        except OSError:
            pass

    # ------------------------------------------------------------ 模式切换

    def switch_mode(self, target):
        """切换模式：写 config.json 的 runtime.mode + /data/mode。返回是否真的切换了。"""
        if not modefile.valid(target):
            raise ValueError("未知模式：%r" % (target,))
        with self.lock:
            if self.cfg["runtime"].get("mode") == target:
                return False
            self.cfg["runtime"]["mode"] = target
            self.save()
        modefile.write_mode(self.mode_path, target)
        return True

    def schedule_exit(self):
        """回完 HTTP 响应后以退出码 42 退出，由宿主包装脚本翻转 framework。"""
        with self.lock:
            if self._exiting:
                return
            self._exiting = True
        threading.Thread(target=self._exit_soon, name="exit", daemon=True).start()

    def _exit_soon(self):
        time.sleep(self.exit_delay)
        self.exit_fn(modefile.EXIT_SWITCH)

    # ------------------------------------------------------------ 渲染

    def _interval(self):
        return int(self.cfg["settings"]["refresh"].get("interval_sec", 60))

    def render_now(self, now=None, force_full=False):
        """渲染一帧并刷到屏幕。now 可注入（测试用）。"""
        now = now or datetime.datetime.now()
        with self.lock:
            cfg = copy.deepcopy(self.cfg)
            wx = copy.deepcopy(self.weather)
            full = force_full or self.force_full
            page_changed = self.page_changed
            self.force_full = False
            self.page_changed = False
            self.render_event.clear()
        ip = self.ip_fn()
        token = cfg["settings"]["http"].get("token")
        img = render.render_page(cfg, now, wx, ip, token=token,
                                 data_dir=self.data_dir, assets=self.assets_dir)
        res = self.screen.apply(img, force_full=full, page_changed=page_changed,
                                now_ts=now.timestamp())
        if res.get("ok") and res.get("mode") != "none":
            try:
                img.save(self.screen_png_path)
            except OSError:
                pass
            self.write_addr()
        return res

    def check_drift(self):
        """墙钟与单调钟的差 > 5 s → 中间经历过休眠，需要整页重绘。"""
        now_wall = self.time_fn()
        now_mono = self.mono_fn()
        drift = abs((now_wall - self.last_wall) - (now_mono - self.last_mono))
        self.last_wall, self.last_mono = now_wall, now_mono
        return drift > DRIFT_SEC

    def maybe_mark_read(self, now=None):
        """投送页停留满 5 s → 标记当前投送已读并重绘角标。"""
        now = self.time_fn() if now is None else now
        with self.lock:
            rt = self.cfg["runtime"]
            pushes = self.cfg.get("push", [])
            if rt.get("page") != "push" or not pushes:
                self._shown = None
                return False
            idx = store.clamp_push_index(self.cfg)
            p = pushes[idx]
            if p.get("read"):
                self._shown = None
                return False
            if self._shown is None or self._shown[0] != p["id"]:
                self._shown = (p["id"], now)
                return False
            if now - self._shown[1] >= PUSH_READ_DELAY:
                store.mark_read(self.cfg, p["id"])
                self.save()
                self._shown = None
                self.request_render()
                return True
        return False

    def run_info_loop(self, stop_event=None):
        """info 模式主循环：定时渲染 + 事件唤醒 + 漂移检测 + 已读标记。"""
        self.last_wall = self.time_fn()
        self.last_mono = self.mono_fn()
        next_ts = self.mono_fn()
        while not (stop_event is not None and stop_event.is_set()):
            now_mono = self.mono_fn()
            timeout = max(0.0, min(next_ts, now_mono + 0.5) - now_mono)
            self.render_event.wait(timeout)
            if stop_event is not None and stop_event.is_set():
                break
            if self.check_drift():
                self.request_render(full=True)
            if self.render_event.is_set():
                # render_now 在锁里快照配置并清事件：快照之后来的请求会再次置位
                self.render_now()
                next_ts = self.mono_fn() + self._interval()
            elif self.mono_fn() >= next_ts:
                self.render_now()
                next_ts = self.mono_fn() + self._interval()
            self.maybe_mark_read()

    # ------------------------------------------------------------ 触摸

    def on_tap(self, x, y):
        """触摸回调：底栏切页 / 看书 / 投送 ◀ ▶ 翻页。返回命中的动作或 None。"""
        with self.lock:
            page = self.cfg["runtime"].get("page", "home")
            pushes = self.cfg.get("push", [])
            idx = self.cfg["runtime"].get("push_index", 0)
            action = touch.hit_test(x, y, page, len(pushes), idx)
            if action is None:
                return None
            kind = action[0]
            if kind == "tab":
                target = action[1]
                if target == "read":
                    if self.switch_mode("read"):
                        self.schedule_exit()
                    return action
                if target == "home":
                    if page != "home":
                        self.cfg["runtime"]["page"] = "home"
                        self._shown = None
                        self.save()
                        self.request_render(page_changed=True)
                    return action
                if target == "push":
                    if page != "push":
                        self.cfg["runtime"]["page"] = "push"
                        store.clamp_push_index(self.cfg)
                        self.save()
                        self.request_render(page_changed=True)
                    return action
            if kind == "push_prev":
                self.cfg["runtime"]["push_index"] = min(len(pushes) - 1, idx + 1)
                self._shown = None
                self.save()
                self.request_render()
                return action
            if kind == "push_next":
                self.cfg["runtime"]["push_index"] = max(0, idx - 1)
                self._shown = None
                self.save()
                self.request_render()
                return action
        return action

    def run_touch_loop(self, stop_event=None, device_glob="/dev/input/event*", fds=None):
        reader = touch.TouchReader(
            self.on_tap, os.path.join(self.data_dir, "touch.json"),
            device_glob=device_glob)
        reader.run(stop_event=stop_event, fds=fds)

    # ------------------------------------------------------------ 天气

    def refresh_weather(self, timeout=WEATHER_TIMEOUT):
        """拉一次天气。失败保留旧缓存并记录 failed_at。返回新天气或 None。"""
        with self.lock:
            loc = copy.deepcopy(self.cfg["settings"]["location"])
        lat, lon = loc.get("latitude"), loc.get("longitude")
        if lat is None or lon is None:
            return None
        try:
            data = self.weather_fetch(lat, lon, timeout=timeout)
        except Exception:  # noqa: BLE001 - 天气失败不能影响主循环
            with self.lock:
                w = dict(self.weather or {})
                w["failed_at"] = int(self.time_fn())
                self.weather = w
                try:
                    weather_mod.save_cache(self.weather_path, w)
                except OSError:
                    pass
            self.request_render()
            return None
        with self.lock:
            data = dict(data)
            data["failed_at"] = None
            self.weather = data
            try:
                weather_mod.save_cache(self.weather_path, data)
            except OSError:
                pass
        self.request_render()
        return data

    def run_weather_loop(self, stop_event=None):
        last = 0.0
        while not (stop_event is not None and stop_event.is_set()):
            now = self.mono_fn()
            interval = int(self.cfg["settings"]["weather"].get("interval_min", 15)) * 60
            if last == 0.0 or self.weather_event.is_set() or now - last >= interval:
                self.weather_event.clear()
                self.refresh_weather()
                last = self.mono_fn()
                continue
            self.weather_event.wait(min(0.25, max(0.05, last + interval - now)))

    # ------------------------------------------------------------ 装配

    def start_server(self):
        self.server = server_mod.serve(self, port=self.port)
        return self.server

    def run(self, stop_event=None):
        stop = stop_event or threading.Event()
        if self.server is None:
            self.start_server()
        self.write_addr()
        threading.Thread(target=self.run_weather_loop, args=(stop,),
                         name="weather", daemon=True).start()
        if self.mode == modefile.MODE_READ:
            # read 模式不画屏、不读触摸（framework 在跑），只跑 HTTP + 天气
            while not stop.is_set():
                stop.wait(1.0)
            return
        threading.Thread(target=self.run_touch_loop, args=(stop,),
                         name="touch", daemon=True).start()
        self.run_info_loop(stop)
