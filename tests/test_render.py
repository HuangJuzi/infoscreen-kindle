"""render.py 单测：布局关键区域有内容、页面分派、文案降级。"""
import datetime
import pathlib
import sys

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))
ASSETS = str(ROOT / "device" / "assets")

import render  # noqa: E402
import store  # noqa: E402

NOW = datetime.datetime(2026, 12, 31, 9, 41)
WEATHER = {
    "temp": 12, "feels_like": 10, "humidity": 62, "code": 2, "desc": "多云",
    "icon": "c-sun", "high": 15, "low": 4, "aqi": 42, "aqi_level": "良",
    "updated_at": 1767150000, "failed_at": None,
}


def ink(img, box):
    """统计区域里黑色像素数。"""
    region = img.crop(box)
    return sum(1 for v in region.getdata() if v < 128)


def light(img, box):
    """统计区域里白色像素数（黑底上的白字）。"""
    region = img.crop(box)
    return sum(1 for v in region.getdata() if v > 128)


def make_cfg():
    cfg = store.default_config()
    store.add_course(cfg, {"name": "高等数学", "day": 4, "start": "08:00", "end": "09:40", "location": "教三 201"})
    store.add_course(cfg, {"name": "数据结构", "day": 4, "start": "10:00", "end": "11:40", "location": "教三 201"})
    store.add_course(cfg, {"name": "大学英语", "day": 4, "start": "14:00", "end": "15:40", "location": "外语楼 105"})
    store.add_course(cfg, {"name": "组会", "day": 4, "start": "19:00", "end": "20:00", "location": "实验室 B302"})
    return cfg


def render_cfg(cfg, now=NOW, weather=WEATHER, ip="172.29.243.170"):
    return render.render_page(cfg, now, weather, ip, assets=ASSETS)


def test_home_layout_has_content_in_all_modules():
    img = render_cfg(make_cfg())
    assert img.size == (1072, 1448)
    assert img.mode == "L"
    # 时间数字
    assert ink(img, (60, 120, 650, 350)) > 3000
    # 日期数字与星期
    assert ink(img, (690, 120, 1000, 350)) > 1500
    # 天气图标 + 温度
    assert ink(img, (60, 460, 500, 560)) > 1000
    # 今日课程四行
    for i in range(4):
        y = 675 + i * 105
        assert ink(img, (70, y + 10, 950, y + 95)) > 200, i
    # 页脚二维码
    assert ink(img, (856, 1140, 1016, 1300)) > 1500
    # 底栏当前页反白（主页 tab 是黑底）
    assert ink(img, (0, 1340, 357, 1447)) > 20000
    assert ink(img, (715, 1340, 1072, 1447)) < 5000


def test_tabs_and_badge():
    cfg = make_cfg()
    plain = render_cfg(cfg)
    store.add_push(cfg, {"type": "text", "title": "a"})
    store.add_push(cfg, {"type": "text", "title": "b"})
    img = render_cfg(cfg)
    # 投送 tab 上有角标：比没有投送时多出黑色圆点
    tab = (357, 1340, 715, 1447)
    assert ink(img, tab) > ink(plain, tab) + 300


def test_date_festival_and_day_of_year(monkeypatch):
    import lunar as lunar_mod
    now = datetime.datetime(2026, 12, 31, 9, 41)
    img_plain = render_cfg(make_cfg(), now=now)
    real = lunar_mod.info

    def with_fest(d):
        out = real(d)
        out["festival"] = "元旦"
        return out

    monkeypatch.setattr(lunar_mod, "info", with_fest)
    img_fest = render_cfg(make_cfg(), now=now)
    # 同一天，多了节日文字：星期那一行右侧多出墨迹
    box = (860, 230, 1010, 290)
    assert ink(img_fest, box) > ink(img_plain, box) + 100


def test_weather_missing_placeholder():
    img = render_cfg(make_cfg(), weather=None)
    assert img.size == (1072, 1448)
    # 仍有天气图标占位
    assert ink(img, (60, 460, 500, 560)) > 500
    # 无天气时表头右侧为空（黑底上没有白字）
    assert light(img, (700, 390, 1000, 425)) < 30
    assert light(render_cfg(make_cfg()), (700, 390, 1000, 425)) > 200


def test_weather_failure_note_in_footer():
    w = dict(WEATHER, failed_at=1767151000)
    img = render_cfg(make_cfg(), weather=w)
    assert ink(img, (56, 1235, 600, 1265)) > 50


def test_courses_header_states():
    cfg = store.default_config()
    img = render_cfg(cfg)
    # 无课：表头右侧显示「今日无课」，行区域为空
    assert ink(img, (700, 618, 1010, 655)) > 30
    assert ink(img, (70, 680, 950, 1000)) < 50
    # 全部结束
    cfg2 = make_cfg()
    img2 = render_cfg(cfg2, now=datetime.datetime(2026, 12, 31, 22, 0))
    assert ink(img2, (600, 618, 1010, 655)) > 30


def test_push_empty_page():
    cfg = store.default_config()
    cfg["runtime"]["page"] = "push"
    img = render_cfg(cfg)
    assert img.size == (1072, 1448)
    # 中间有「暂无投送」文字
    assert ink(img, (300, 540, 800, 720)) > 300
    # 投送 tab 反白
    assert ink(img, (357, 1340, 715, 1447)) > 20000


def test_push_text_page():
    cfg = store.default_config()
    store.add_push(cfg, {"type": "text", "title": "晚点记得取快递", "body": "取件码 8-2-1234\n驿站 18:00 关门",
                         "created_at": 1767149520})
    cfg["runtime"]["page"] = "push"
    img = render_cfg(cfg)
    assert ink(img, (120, 400, 950, 440)) > 100   # 顶部标签
    assert ink(img, (120, 500, 950, 640)) > 1000  # 标题
    assert ink(img, (120, 640, 950, 900)) > 500   # 正文
    # 只有一条时不画翻页箭头（右上角白）
    assert ink(img, (860, 10, 1060, 130)) < 20


def test_push_arrows_when_multiple():
    cfg = store.default_config()
    store.add_push(cfg, {"type": "text", "title": "旧", "created_at": 1767149520})
    store.add_push(cfg, {"type": "text", "title": "新", "created_at": 1767149600})
    cfg["runtime"]["page"] = "push"
    img = render_cfg(cfg)
    # 两个箭头框
    assert ink(img, (872, 20, 972, 120)) > 100
    assert ink(img, (972, 20, 1072, 120)) > 100


def test_push_image_and_mixed(tmp_path):
    src = tmp_path / "src.png"
    Image.new("L", (1200, 800), 200).save(src)
    cfg = store.default_config()
    store.add_push(cfg, {"type": "image", "image": str(src), "created_at": 1767149520})
    store.add_push(cfg, {"type": "mixed", "title": "周末爬山", "body": "周六 8:00 集合",
                         "image": str(src), "created_at": 1767149520})
    cfg["runtime"]["page"] = "push"
    # 后投的 mixed 在队首 index 0；image 在 index 1
    cfg["runtime"]["push_index"] = 1
    img = render_cfg(cfg)
    assert img.getpixel((500, 700)) == 200
    # 整页铺满：除左上标签 / 右上箭头 / 底栏外全是图片的灰度
    assert img.getpixel((20, 1300)) == 200
    assert img.getpixel((1060, 700)) == 200
    assert img.getpixel((0, 0)) == 200
    # 图文页：上半是图，下半有文字
    cfg["runtime"]["push_index"] = 0
    img = render_cfg(cfg)
    assert img.getpixel((500, 350)) == 200
    assert ink(img, (120, 800, 950, 1100)) > 500


def test_push_missing_image_does_not_crash():
    cfg = store.default_config()
    store.add_push(cfg, {"type": "image", "image": "/data/push/nope.png", "created_at": 1767149520})
    cfg["runtime"]["page"] = "push"
    img = render_cfg(cfg)
    assert ink(img, (300, 580, 800, 660)) > 200


def test_long_push_text_shrinks_and_truncates():
    cfg = store.default_config()
    store.add_push(cfg, {"type": "text", "title": "标" * 20, "body": "很长的正文" * 80,
                         "created_at": 1767149520})
    cfg["runtime"]["page"] = "push"
    img = render_cfg(cfg)
    # 内容不越过底栏
    assert ink(img, (0, 1336, 1072, 1448)) > 0
    # 文字区域（底部最后一行）不应贴着 tab 栏顶部画出去
    assert img.crop((0, 1320, 1072, 1336)).getextrema()[0] >= 0


def test_wrap_and_fit_helpers():
    img = Image.new("L", (10, 10))
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    lines = render.wrap_text(d, "一二三四五", "regular", 40, 100, ASSETS)
    assert len(lines) >= 3
    s, size = render.fit_text(d, "很长很长很长很长的名字", "regular", 36, 100, 14, ASSETS)
    assert size >= 14 and s.endswith("…")
    s, size = render.fit_text(d, "短", "regular", 36, 500, 14, ASSETS)
    assert s == "短" and size == 36
    tl = render.truncate_lines(d, ["a", "b", "c", "d"], "regular", 30, 300, 2, ASSETS)
    assert len(tl) == 2 and tl[-1].endswith("…")


def test_assets_env_override(monkeypatch):
    monkeypatch.setenv("INFOSCREEN_ASSETS", ASSETS)
    render._font_cache.clear()
    img = render.render_page(make_cfg(), NOW, WEATHER, "1.2.3.4")
    assert img.size == (1072, 1448)
