"""验证项 2：chroot 内通过宿主 loader 调 fbink。

用法：python3 probe_fbink.py
依次做：清屏 → 整屏画测试图 → 局部只写帧缓冲 + DU 刷新 → 局部只写帧缓冲 + GC16 刷新。
结果写 /data/logs/probe_fbink.json；屏幕观感要人眼确认。
"""
import json
import os
import time

from PIL import Image, ImageDraw

import fbink

W, H = fbink.WIDTH, fbink.HEIGHT
FRAME = "/data/probe_fbink.png"
CROP = "/data/probe_fbink_crop.png"
LOG = "/data/logs/probe_fbink.json"
REGION = (1000, 56, 960, 300)  # top, left, width, height


def build_frame():
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, 120], fill=0)
    d.text((40, 50), "fbink probe %s" % time.strftime("%Y-%m-%d %H:%M:%S"), fill=255)
    d.rectangle([56, 200, 1016, 600], outline=0, width=3)
    d.rectangle([56, 200, 1016, 260], fill=0)
    for i in range(8):
        d.rectangle(
            [56 + i * 120, 700, 56 + i * 120 + 100, 900],
            fill=0 if i % 2 == 0 else 128,
        )
    d.rectangle([56, 1000, 1016, 1300], outline=0, width=3)
    d.text((80, 1040), "region refresh test", fill=0)
    return img


def step(name, args):
    t0 = time.time()
    try:
        rc, _out, err = fbink.run(args)
        return {
            "step": name,
            "args": args,
            "rc": rc,
            "stderr": err.strip(),
            "sec": round(time.time() - t0, 2),
        }
    except Exception as exc:  # noqa: BLE001 - 探针要报告而不是崩
        return {
            "step": name,
            "args": args,
            "rc": -1,
            "stderr": "%s: %s" % (type(exc).__name__, exc),
            "sec": round(time.time() - t0, 2),
        }


def main():
    img = build_frame()
    img.save(FRAME)
    top, left, width, height = REGION
    img.crop((left, top, left + width, top + height)).save(CROP)

    steps = [
        step("clear", fbink.clear_args()),
        step("full-image", fbink.image_args(FRAME, 0, 0)),
        step("region-write", fbink.image_args(CROP, left, top, norefresh=True)),
        step("region-refresh-du", fbink.refresh_args(top, left, width, height, "DU")),
        step("region-write-2", fbink.image_args(CROP, left, top, norefresh=True)),
        step("region-refresh-gc16", fbink.refresh_args(top, left, width, height, "GC16")),
    ]
    result = {"frame": FRAME, "region": list(REGION), "steps": steps}
    result["ok"] = all(s["rc"] == 0 for s in steps)

    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
