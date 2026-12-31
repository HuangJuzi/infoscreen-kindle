"""验证项 3：stop framework 后读触摸，做四角标定，写 /data/touch.json。

用法：python3 probe_touch.py [--timeout 60]

流程：
1. 在屏幕四个角画靶心，提示依次点击 1-4；
2. 读到 4 次点击后拟合仿射变换，写 /data/touch.json；
3. 再提示点击 3 次任意位置，把换算结果画成十字，验证是否跟手。
结果写 /data/logs/probe_touch.json。
"""
import argparse
import glob
import json
import os
import select
import struct
import time

from PIL import Image, ImageDraw

import fbink
import touchmap

W, H = fbink.WIDTH, fbink.HEIGHT
CAL = "/data/touch.json"
LOG = "/data/logs/probe_touch.json"
SCREEN = "/data/probe_touch.png"

EV_SYN = 0x00
EV_ABS = 0x03
SYN_REPORT = 0x00
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
EVENT_SIZE = 16  # 32 位 ARM 上 struct input_event
FMT = "=llHHi"

TARGETS = [(60, 60), (W - 61, 60), (W - 61, H - 61), (60, H - 61)]
GAP_SEC = 0.4  # 两次点击间隔超过这个值就算新的一次点击


def open_devices():
    fds = {}
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        fds[fd] = path
    return fds


def read_positions(fds, timeout):
    """读 timeout 秒内所有 ABS_MT_POSITION 事件，返回 [(path, x, y, t)]。"""
    out = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select(list(fds), [], [], 0.2)
        for fd in ready:
            try:
                buf = os.read(fd, EVENT_SIZE * 64)
            except OSError:
                continue
            x = y = None
            for i in range(0, len(buf) - EVENT_SIZE + 1, EVENT_SIZE):
                _sec, _usec, etype, code, value = struct.unpack(
                    FMT, buf[i:i + EVENT_SIZE]
                )
                if etype == EV_ABS and code == ABS_MT_POSITION_X:
                    x = value
                elif etype == EV_ABS and code == ABS_MT_POSITION_Y:
                    y = value
                elif etype == EV_SYN and code == SYN_REPORT and x is not None and y is not None:
                    out.append((fds[fd], x, y, time.time()))
                    x = y = None
    return out


def wait_tap(fds, timeout):
    """等到一次完整点击，返回 (device_path, raw_x, raw_y)。

    读到事件后不再傻等满 timeout：一旦出现 GAP_SEC 的安静期就认为这次点击结束。
    """
    deadline = time.time() + timeout
    events = []
    last = None
    while time.time() < deadline:
        batch = read_positions(fds, 0.2)
        if batch:
            events.extend(batch)
            last = batch[-1][3]
        elif events and time.time() - last > GAP_SEC:
            break
    if not events:
        return None
    first = events[0]
    return first[0], first[1], first[2]


def draw(img):
    img.save(SCREEN)
    fbink.run(fbink.clear_args())
    fbink.run(fbink.image_args(SCREEN, 0, 0))


def prompt(lines, marks=()):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    for i, text in enumerate(lines):
        d.text((80, 300 + i * 40), text, fill=0)
    for (x, y) in marks:
        d.ellipse([x - 30, y - 30, x + 30, y + 30], outline=0, width=4)
        d.line([x - 45, y, x + 45, y], fill=0, width=3)
        d.line([x, y - 45, x, y + 45], fill=0, width=3)
    draw(img)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    result = {"targets": [list(t) for t in TARGETS], "taps": [], "verify": []}
    fds = open_devices()
    result["devices"] = sorted(fds.values())
    if not fds:
        result["ok"] = False
        result["error"] = "没有可读的 /dev/input/event*"
        _write(result)
        return 1

    points = []
    device = None
    for i, target in enumerate(TARGETS):
        prompt(
            [
                "touch calibration  step %d / 4" % (i + 1),
                "tap the circle in the corner",
                "timeout %d s" % args.timeout,
            ],
            marks=[target],
        )
        tap = wait_tap(fds, args.timeout)
        if tap is None:
            result["ok"] = False
            result["error"] = "第 %d 个角超时没读到点击" % (i + 1)
            _write(result)
            return 1
        device, rx, ry = tap
        result["taps"].append({"target": list(target), "raw": [rx, ry], "device": device})
        points.append((rx, ry, target[0], target[1]))

    coef = touchmap.fit_affine(points)
    result["affine"] = coef
    touchmap.save(CAL, device, coef, points)

    for i in range(3):
        prompt(["verification  step %d / 3" % (i + 1), "tap anywhere"], marks=[])
        tap = wait_tap(fds, args.timeout)
        if tap is None:
            break
        _dev, rx, ry = tap
        sx, sy = touchmap.apply_affine(coef, rx, ry)
        result["verify"].append({"raw": [rx, ry], "screen": [sx, sy]})
        prompt(["mapped to %d, %d" % (sx, sy)], marks=[(sx, sy)])

    result["ok"] = len(result["verify"]) > 0
    _write(result)
    return 0 if result["ok"] else 1


def _write(result):
    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
