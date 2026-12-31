"""触摸：读 /dev/input/event* 的多点坐标事件，做仿射标定，按命中区回调。

- 事件结构（32 位 ARM，16 字节）：struct input_event { timeval(8) + type(2) + code(2) + value(4) }
- 只关心 ABS_MT_POSITION_X / ABS_MT_POSITION_Y，在 SYN_REPORT 时合成一个点。
- 命中区（设计文档 §6.4）：
  - 底栏 y >= 1336：三等分 → 主页 / 投送 / 看书
  - 投送页右上 ◀ x 872–972 / ▶ x 972–1072，y 20–120
  - 其他忽略
"""
import glob
import json
import os
import select
import struct
import time

import touchmap

EV_SYN = 0x00
EV_ABS = 0x03
SYN_REPORT = 0x00
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
EVENT_SIZE = 16
FMT = "=llHHi"

W, H = 1072, 1448
TAB_TOP = 1336
TAB_NAMES = ["home", "push", "read"]
PUSH_PREV_BOX = (872, 20, 972, 120)   # x0, y0, x1, y1（右下开区间）
PUSH_NEXT_BOX = (972, 20, 1072, 120)


def hit_test(x, y, page, push_count=0, push_index=0):
    """屏幕坐标 → 动作元组；没命中返回 None。

    动作：
      ("tab", "home"|"push"|"read")
      ("push_prev",) / ("push_next",)  —— 到头（无更早/更新）返回 None
    """
    if y >= TAB_TOP:
        # 与 render.draw_tabs 的整数边界一致：[0,357) [357,715) [715,1072)
        if x < 357:
            return ("tab", "home")
        if x < 715:
            return ("tab", "push")
        return ("tab", "read")
    if page == "push" and push_count > 1:
        x0, y0, x1, y1 = PUSH_PREV_BOX
        if x0 <= x < x1 and y0 <= y < y1:
            return ("push_prev",) if push_index < push_count - 1 else None
        x0, y0, x1, y1 = PUSH_NEXT_BOX
        if x0 <= x < x1 and y0 <= y < y1:
            return ("push_next",) if push_index > 0 else None
    return None


def parse_events(buf, state):
    """解析一段 input_event 字节。state 是 {"x": None, "y": None}，会被就地更新。

    返回本次缓冲区里完成的原始点列表 [(raw_x, raw_y), ...]。
    """
    points = []
    n = len(buf) // EVENT_SIZE
    for i in range(n):
        _sec, _usec, etype, code, value = struct.unpack(
            FMT, buf[i * EVENT_SIZE:(i + 1) * EVENT_SIZE])
        if etype == EV_ABS and code == ABS_MT_POSITION_X:
            state["x"] = value
        elif etype == EV_ABS and code == ABS_MT_POSITION_Y:
            state["y"] = value
        elif etype == EV_SYN and code == SYN_REPORT:
            if state.get("x") is not None and state.get("y") is not None:
                points.append((state["x"], state["y"]))
                state["x"] = None
                state["y"] = None
    return points


def load_affine(cal_path):
    """读标定文件里的 affine；文件不存在 / 损坏返回 None。"""
    try:
        with open(cal_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        coef = data.get("affine")
        if isinstance(coef, list) and len(coef) == 6:
            return [float(v) for v in coef]
    except (OSError, ValueError, TypeError):
        pass
    return None


class TouchReader:
    """后台线程：读触摸事件 → 仿射换算 → 去抖 → callback(screen_x, screen_y)。

    cal_path 不存在 / 没有输入设备时静默不启动（run 直接返回）。
    """

    def __init__(self, callback, cal_path, device_glob="/dev/input/event*",
                 debounce=0.35, now_fn=None):
        self.callback = callback
        self.cal_path = cal_path
        self.device_glob = device_glob
        self.debounce = debounce
        self.now = now_fn or time.time
        self.coef = load_affine(cal_path)
        self._last_tap = 0.0
        self._state = {"x": None, "y": None}

    def open_devices(self):
        fds = {}
        for path in sorted(glob.glob(self.device_glob)):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            fds[fd] = path
        return fds

    def poll(self, fds, timeout=0.2):
        """等最多 timeout 秒，返回这次读到的原始点。"""
        if not fds:
            return []
        try:
            ready, _, _ = select.select(list(fds), [], [], timeout)
        except (OSError, ValueError):
            return []
        points = []
        for fd in ready:
            try:
                buf = os.read(fd, EVENT_SIZE * 64)
            except OSError:
                continue
            if buf:
                points.extend(parse_events(buf, self._state))
        return points

    def handle_raw(self, raw_x, raw_y):
        """原始点 → 屏幕点 → 去抖 → 回调。返回 (sx, sy) 或 None（被去抖）。"""
        if self.coef is None:
            return None
        sx, sy = touchmap.apply_affine(self.coef, raw_x, raw_y)
        t = self.now()
        if self._last_tap and t - self._last_tap < self.debounce:
            return None
        self._last_tap = t
        self.callback(sx, sy)
        return sx, sy

    def run(self, stop_event=None, fds=None):
        """阻塞循环，直到 stop_event 被设置（或 KeyboardInterrupt）。"""
        if self.coef is None:
            return
        own = fds is None
        if own:
            fds = self.open_devices()
        if not fds:
            return
        try:
            while stop_event is None or not stop_event.is_set():
                for rx, ry in self.poll(fds, 0.2):
                    self.handle_raw(rx, ry)
        finally:
            if own:
                for fd in fds:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
