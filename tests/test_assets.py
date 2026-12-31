"""资源文件（字体 / 图标）的静态检查。"""
import pathlib

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSETS = ROOT / "device" / "assets"

FONTS = [
    "NotoSansSC-Regular.ttf",
    "NotoSansSC-Bold.ttf",
    "LXGWWenKai-Regular.ttf",
    "BarlowCondensed-Bold.ttf",
]
ICONS = ["sun", "cloud", "c-sun", "fog", "rain", "heavy-rain", "snow", "thunder"]


def test_fonts_present_and_small_enough():
    total = 0
    for name in FONTS:
        p = ASSETS / "fonts" / name
        assert p.exists(), name
        size = p.stat().st_size
        assert 50_000 < size < 6_000_000, (name, size)
        total += size
    # vfat 上放太多会拖慢 deploy；总量控制在 8 MB 内
    assert total < 8_000_000, total


def test_fonts_have_cjk_and_digits():
    from PIL import ImageFont

    noto = ImageFont.truetype(str(ASSETS / "fonts" / "NotoSansSC-Regular.ttf"), 40)
    kai = ImageFont.truetype(str(ASSETS / "fonts" / "LXGWWenKai-Regular.ttf"), 40)
    barlow = ImageFont.truetype(str(ASSETS / "fonts" / "BarlowCondensed-Bold.ttf"), 40)
    for ch in "时间天气今日课程农历星期":
        assert noto.getmask(ch).getbbox(), ("noto", ch)
        assert kai.getmask(ch).getbbox(), ("kai", ch)
    for ch in "0123456789:°%":
        assert barlow.getmask(ch).getbbox(), ("barlow", ch)


def test_icons_are_110px_1bit():
    for name in ICONS:
        p = ASSETS / "icons" / (name + ".png")
        assert p.exists(), name
        with Image.open(p) as im:
            assert im.size == (110, 110), (name, im.size)
            assert im.mode == "1", (name, im.mode)
            # 不能是空图
            assert im.convert("L").getextrema() == (0, 255), name
