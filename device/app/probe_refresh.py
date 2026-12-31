"""验证项 8：局部刷新与全刷的观感 / 耗时标定。

用法：python3 probe_refresh.py
步骤：
1. 全刷（清屏 + 整屏画图）画第 1 帧；
2. 只改时间区域：-b -g 写裁剪图，再 -s DU 刷新该区域；
3. 只改灰度区域：-b -g 写裁剪图，再 -s GC16 刷新该区域；
4. 连续 5 次局部刷新时间区域（看残影）；
5. 带闪烁的全刷（-fk + 整屏 -g）。
每步记耗时，写 /data/logs/probe_refresh.json。观感要人眼确认。
"""
import json
import os
import time

from PIL import Image, ImageDraw

import fbink
import framediff

W, H = fbink.WIDTH, fbink.HEIGHT
FRAME = "/data/probe_refresh.png"
CROP = "/data/probe_refresh_crop.png"
LOG = "/data/logs/probe_refresh.json"
PAUSE_SEC = 2.5  # 每步停一下，留给人眼看清刷新效果

TIME_REGION = (300, 56, 960, 120)  # top, left, width, height：纯黑白
GRAY_REGION = (700, 56, 960, 200)  # 含灰度


def build_frame(tick):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, 160], fill=0)
    # 标题不随 tick 变：它落在时间区外，若跟着变会让「只刷时间区」漏掉变化
    d.text((40, 60), "refresh probe", fill=255)
    d.rectangle([56, 300, 1016, 420], outline=0, width=3)
    # 带上 tick：连续几次局部刷新必须真的换内容，否则同一秒里两帧一样、看不出刷新效果
    d.text((80, 340), "time %s  tick=%d" % (time.strftime("%H:%M:%S"), tick), fill=0)
    d.rectangle([56, 700, 1016, 900], outline=0, width=3)
    shade = 128 if tick % 2 == 0 else 200
    d.rectangle([80, 740, 992, 860], fill=shade)
    d.text((80, 1000), "static footer", fill=0)
    return img


def run_step(steps, name, args):
    t0 = time.time()
    try:
        rc, _out, err = fbink.run(args)
        steps.append({"step": name, "rc": rc, "stderr": err.strip(), "sec": round(time.time() - t0, 2)})
    except Exception as exc:  # noqa: BLE001 - 探针要报告而不是崩
        steps.append({"step": name, "rc": -1, "stderr": "%s: %s" % (type(exc).__name__, exc), "sec": round(time.time() - t0, 2)})


def full(steps, img, name, flash=False):
    img.save(FRAME)
    run_step(steps, name + ":clear", fbink.clear_args(flash=flash))
    run_step(steps, name + ":image", fbink.image_args(FRAME, 0, 0))


def partial(steps, img, region, waveform, name):
    top, left, width, height = region
    img.crop((left, top, left + width, top + height)).save(CROP)
    run_step(steps, name + ":write", fbink.image_args(CROP, left, top, norefresh=True))
    run_step(steps, name + ":refresh", fbink.refresh_args(top, left, width, height, waveform))


def pause():
    time.sleep(PAUSE_SEC)


def main():
    steps = []
    prev = build_frame(0)
    full(steps, prev, "full-1")
    pause()

    curr = build_frame(1)
    bbox = framediff.changed_bbox(prev, curr)
    steps.append({
        "step": "diff-1",
        "bbox": list(bbox) if bbox else None,
        "area": framediff.changed_area(bbox),
        "has_gray": framediff.region_has_gray(curr, bbox) if bbox else False,
    })
    partial(steps, curr, TIME_REGION, "DU", "time-du")
    pause()

    curr2 = build_frame(2)
    partial(steps, curr2, GRAY_REGION, "GC16", "gray-gc16")
    pause()

    for i in range(3, 8):
        partial(steps, build_frame(i), TIME_REGION, "DU", "repeat-%d" % i)
        pause()

    full(steps, build_frame(8), "full-2-flash", flash=True)

    result = {
        "time_region": list(TIME_REGION),
        "gray_region": list(GRAY_REGION),
        "steps": steps,
        "ok": all(s.get("rc", 0) == 0 for s in steps),
    }
    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
