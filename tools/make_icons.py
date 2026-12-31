#!/usr/bin/env python3
"""生成 8 个天气图标（110×110 1-bit PNG）到 device/assets/icons/。

图标形状对应 preview/layout.html 里的 SVG symbol（viewBox 0 0 96 96，线宽 7），
用 Pillow 在 4 倍画布上画填充形状，再腐蚀求轮廓得到均匀描边，最后缩小二值化。
设备上没有 SVG 渲染器，所以图标在 PC 上预先生成好。

用法：python3 tools/make_icons.py [输出目录]
"""
import math
import pathlib
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "device" / "assets" / "icons"
SIZE = 110
SS = 4  # 超采样倍数：96 单位 → 384 px
VB = 96
SCALE = VB * SS / 96.0  # 每单位像素数 = SS
W = int(VB * SS)  # 384
STROKE = 7 * SS  # 28 px


def canvas():
    return Image.new("L", (W, W), 0)


def ellipse(draw, cx, cy, r, fill=255):
    draw.ellipse(
        [cx * SCALE - r * SCALE, cy * SCALE - r * SCALE,
         cx * SCALE + r * SCALE, cy * SCALE + r * SCALE],
        fill=fill,
    )


def circle_mask(cx, cy, r):
    img = canvas()
    ellipse(ImageDraw.Draw(img), cx, cy, r)
    return img


def outline(mask, width=STROKE, fill_inside=False):
    """由填充掩码求轮廓（腐蚀差）。fill_inside=True 时内部保持白色（遮挡背后图形）。"""
    k = int(round(width))
    if k % 2 == 0:
        k += 1
    # 腐蚀：MinFilter 半径 (k-1)/2
    eroded = mask.filter(ImageFilter.MinFilter(k))
    if fill_inside:
        return mask.copy()
    return ImageChops.subtract(mask, eroded)


def line_mask(x1, y1, x2, y2, w=STROKE):
    img = canvas()
    d = ImageDraw.Draw(img)
    d.line(
        [x1 * SCALE, y1 * SCALE, x2 * SCALE, y2 * SCALE],
        fill=255, width=int(w),
    )
    # 圆头
    r = w / 2.0 / SCALE
    ellipse(d, x1, y1, r)
    ellipse(d, x2, y2, r)
    return img


def union(*masks):
    out = Image.new("L", masks[0].size, 0)
    for m in masks:
        out = Image.composite(Image.new("L", out.size, 255), out, m)
    return out


def add(base, mask):
    """把 mask 的白色叠加到 base（白色优先）。"""
    return Image.composite(Image.new("L", base.size, 255), base, mask)


def erase(base, mask):
    """用 mask 把 base 擦成黑色（用于让太阳光线被云遮住）。"""
    return Image.composite(Image.new("L", base.size, 0), base, mask)


def cloud_fill(cx=0, cy=0, s=1.0):
    """对应 SVG: M28 70a16 16 0 0 1 0-32 22 22 0 0 1 42 4 14 14 0 0 1 0 28z"""
    m = canvas()
    d = ImageDraw.Draw(m)

    def E(x, y, r):
        ellipse(d, cx + x * s, cy + y * s, r * s)

    E(28, 54, 16)
    E(48, 42, 21)
    E(70, 56, 14)
    # 底部横线：x 28..70, y 54..70
    d.rectangle(
        [(cx + 28 * s) * SCALE, (cy + 54 * s) * SCALE,
         (cx + 70 * s) * SCALE, (cy + 70 * s) * SCALE],
        fill=255,
    )
    return m


def make_sun():
    # 轮廓化圆
    m = outline(circle_mask(48, 48, 17))
    for x1, y1, x2, y2 in [
        (48, 11, 48, 21), (48, 75, 48, 85),
        (11, 48, 21, 48), (75, 48, 85, 48),
        (28.9, 28.9, 21.8, 21.8), (67.1, 28.9, 74.2, 21.8),
        (28.9, 67.1, 21.8, 74.2), (67.1, 67.1, 74.2, 74.2),
    ]:
        m = add(m, line_mask(x1, y1, x2, y2))
    return m


def make_cloud():
    return outline(cloud_fill())


def cloud_fill_csun():
    """对应 SVG: M34 78a14 14 0 0 1 0-28 19 19 0 0 1 37 3 12.5 12.5 0 0 1 0 25z"""
    m = canvas()
    d = ImageDraw.Draw(m)
    ellipse(d, 34, 64, 14)
    ellipse(d, 52, 55, 19)
    ellipse(d, 71, 65.5, 12.5)
    d.rectangle([34 * SCALE, 64 * SCALE, 71 * SCALE, 78 * SCALE], fill=255)
    return m


def make_csun():
    # 太阳在左上，云遮挡右下（云填充盖住太阳下半部分，和预览一致）
    sun = canvas()
    sun = add(sun, outline(circle_mask(34, 32, 12)))
    for x1, y1, x2, y2 in [
        (34, 8, 34, 15), (12, 32, 19, 32),
        (18.5, 16.5, 23.5, 21.5), (49.5, 16.5, 44.5, 21.5),
    ]:
        sun = add(sun, line_mask(x1, y1, x2, y2))
    cf = cloud_fill_csun()
    sun = erase(sun, cf)
    return add(sun, outline(cf))


def make_rain():
    m = outline(cloud_fill(0, -12, 1.0))
    for x in (38, 52, 66):
        m = add(m, line_mask(x, 70, x - 4, 82))
    return m


def make_heavy_rain():
    m = outline(cloud_fill(0, -12, 1.0))
    for x in (34, 46, 58, 70):
        m = add(m, line_mask(x, 68, x - 5, 84))
    for x in (40, 52, 64):
        m = add(m, line_mask(x, 88, x - 3, 92))
    return m


def snowflake(draw, cx, cy, r=6):
    for a in range(0, 180, 60):
        dx = r * math.cos(math.radians(a))
        dy = r * math.sin(math.radians(a))
        draw.line(
            [(cx - dx) * SCALE, (cy - dy) * SCALE, (cx + dx) * SCALE, (cy + dy) * SCALE],
            fill=255, width=int(STROKE * 0.7),
        )


def make_snow():
    m = outline(cloud_fill(0, -14, 1.0))
    flakes = canvas()
    d = ImageDraw.Draw(flakes)
    for x, y in [(34, 78), (52, 86), (68, 76)]:
        snowflake(d, x, y, 6.5)
    return add(m, flakes)


def make_fog():
    m = outline(cloud_fill(0, -14, 1.0))
    for y, x1, x2 in [(72, 18, 78), (82, 26, 86), (90, 14, 62)]:
        m = add(m, line_mask(x1, y, x2, y))
    return m


def make_thunder():
    m = outline(cloud_fill(0, -14, 1.0))
    bolt = canvas()
    d = ImageDraw.Draw(bolt)
    pts = [(54, 58), (40, 78), (52, 78), (44, 94), (66, 70), (54, 70), (62, 58)]
    d.polygon([(x * SCALE, y * SCALE) for x, y in pts], fill=255)
    return add(m, bolt)


ICONS = {
    "sun": make_sun,
    "cloud": make_cloud,
    "c-sun": make_csun,
    "fog": make_fog,
    "rain": make_rain,
    "heavy-rain": make_heavy_rain,
    "snow": make_snow,
    "thunder": make_thunder,
}


def render(name):
    hi = ICONS[name]()
    img = hi.resize((SIZE, SIZE), Image.LANCZOS)
    # 二值化：画布上形状是白色（255），输出要白底黑线，所以反过来
    bw = img.point(lambda v: 0 if v >= 128 else 255, mode="1")
    return bw


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    for name in ICONS:
        img = render(name)
        path = out / (name + ".png")
        img.save(path, optimize=True)
        print(path.relative_to(ROOT) if str(path).startswith(str(ROOT)) else path)


if __name__ == "__main__":
    main()
