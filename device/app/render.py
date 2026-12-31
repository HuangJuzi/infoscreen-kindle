"""界面渲染：把配置/时间/天气画成一张 1072×1448 的 8 位灰度图（Pillow）。

坐标系与 preview/layout.html 完全一致（真实像素）：
  - 主页：时间 (56,56,600,300)、日期 (684,56,332,300)、天气 (56,384,960,200)、
    今日课程 (56,612,960,500)、页脚、二维码 (856,1140,160×160)
  - 投送页：整页显示一条投送（图片 / 文字 / 图文混排）
  - 底部常驻标签栏 top=1336 高 112：主页 / 投送 / 看书

字体 / 图标从 /assets 读取（环境变量 INFOSCREEN_ASSETS 可覆盖）。
"""
import datetime
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

import lunar as lunar_mod
import store

try:
    import qrcode
except ImportError:  # pragma: no cover
    qrcode = None

W, H = 1072, 1448
CONTENT_H = 1336
HEADER_H = 46
TAB_TOP = 1336
TAB_NAMES = ["主页", "投送", "看书"]
BLACK, WHITE, DIM = 0, 255, 122

FONT_FILES = {
    "regular": "NotoSansSC-Regular.ttf",
    "bold": "NotoSansSC-Bold.ttf",
    "num": "BarlowCondensed-Bold.ttf",
    "kai": "LXGWWenKai-Regular.ttf",
}
NUM_CHARS = set("0123456789:°%–-./+ ")
# 行高（相对字号）
LH = {"regular": 1.2, "bold": 1.2, "num": 1.0, "kai": 1.2}

ASSETS_DIR = None  # 测试可覆盖；None 时读环境变量


def assets_root(override=None):
    return override or ASSETS_DIR or os.environ.get("INFOSCREEN_ASSETS", "/assets")


_font_cache = {}


def font(kind, size, assets=None):
    size = int(round(size))
    path = os.path.join(assets_root(assets), "fonts", FONT_FILES[kind])
    key = (path, size)
    f = _font_cache.get(key)
    if f is None:
        f = ImageFont.truetype(path, size)
        _font_cache[key] = f
    return f


def _char_font(ch, kind, size, assets=None):
    if kind == "num" and ch not in NUM_CHARS:
        return font("bold", size, assets)
    return font(kind, size, assets)


def text_width(draw, s, kind="regular", size=28, tracking=0, assets=None):
    w = 0.0
    n = len(s)
    for i, ch in enumerate(s):
        w += draw.textlength(ch, font=_char_font(ch, kind, size, assets))
        if i < n - 1:
            w += tracking
    return w


def _baseline(y_top, size, kind, lh, assets=None):
    f = font(kind, size, assets)
    asc, desc = f.getmetrics()
    line_h = size * lh
    return y_top + (line_h - (asc + desc)) / 2.0 + asc


def put(draw, x, y_top, s, kind="regular", size=28, fill=BLACK, tracking=0,
        align="left", lh=None, assets=None):
    """画一行文字。y_top 是行框顶部（CSS line-height 语义），返回绘制宽度。"""
    if not s:
        return 0.0
    if lh is None:
        lh = LH.get(kind, 1.2)
    total = text_width(draw, s, kind, size, tracking, assets)
    if align == "right":
        cx = x - total
    elif align == "center":
        cx = x - total / 2.0
    else:
        cx = x
    base = _baseline(y_top, size, kind, lh, assets)
    for i, ch in enumerate(s):
        f = _char_font(ch, kind, size, assets)
        draw.text((cx, base), ch, font=f, fill=fill, anchor="ls")
        cx += draw.textlength(ch, font=f) + tracking
    return total


def fit_text(draw, s, kind, size, max_width, min_size=14, assets=None):
    """放不下就缩小字号，最小字号还放不下就截断加省略号。返回 (文本, 字号)。"""
    cur = size
    while cur > min_size and text_width(draw, s, kind, cur, 0, assets) > max_width:
        cur -= 2
    if text_width(draw, s, kind, cur, 0, assets) <= max_width:
        return s, cur
    while s and text_width(draw, s + "…", kind, cur, 0, assets) > max_width:
        s = s[:-1]
    return s + "…", cur


def wrap_text(draw, s, kind, size, max_width, assets=None):
    """按字符折行（中文排版），保留显式换行。"""
    lines = []
    for para in (s or "").split("\n"):
        cur = ""
        for ch in para:
            if not cur:
                cur = ch
                continue
            if text_width(draw, cur + ch, kind, size, 0, assets) <= max_width:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


def truncate_lines(draw, lines, kind, size, max_width, max_lines, assets=None):
    """行数超限时截断，最后一行加省略号。"""
    if max_lines <= 0:
        return []
    if len(lines) <= max_lines:
        return lines
    out = lines[:max_lines]
    last = out[-1]
    while last and text_width(draw, last + "…", kind, size, 0, assets) > max_width:
        last = last[:-1]
    out[-1] = last + "…"
    return out


# ---------------------------------------------------------------- 组件


def draw_module(draw, x, y, w, h, title, right="", assets=None):
    draw.rectangle([x, y, x + w - 1, y + h - 1], fill=WHITE, outline=BLACK, width=3)
    hy = y + 3
    draw.rectangle([x + 3, hy, x + w - 4, hy + HEADER_H - 1], fill=BLACK)
    put(draw, x + 3 + 16, hy + 5, title, "bold", 26, WHITE, tracking=3, assets=assets)
    if right:
        put(draw, x + w - 4 - 16, hy + 9, right, "regular", 22, WHITE,
            tracking=0, align="right", assets=assets)


def load_icon(name, assets=None):
    path = os.path.join(assets_root(assets), "icons", name + ".png")
    try:
        return Image.open(path).convert("1")
    except Exception:
        return None


def draw_qr(draw, img, x, y, url, assets=None):
    """160×160 的二维码框：3px 黑边 + 8px 内边距 + 版本 ≤3、模块 ≥4px、静区 2 模块。"""
    draw.rectangle([x, y, x + 159, y + 159], fill=WHITE, outline=BLACK, width=3)
    inner_x, inner_y, inner = x + 3 + 8, y + 3 + 8, 160 - 6 - 16  # 138
    if qrcode is None or not url:
        return
    try:
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                           border=2, box_size=1)
        qr.add_data(url)
        qr.make(fit=True)
        matrix = qr.get_matrix()
    except Exception:
        return
    n = len(matrix)
    box = max(2, inner // n)
    size = box * n
    ox = inner_x + (inner - size) // 2
    oy = inner_y + (inner - size) // 2
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                draw.rectangle([ox + c * box, oy + r * box,
                                ox + c * box + box - 1, oy + r * box + box - 1],
                               fill=BLACK)


def draw_tabs(draw, active, unread=0, assets=None):
    """底部常驻标签栏：top=1336，4px 顶边，三等分，当前页黑底白字。"""
    draw.rectangle([0, TAB_TOP, W - 1, TAB_TOP + 3], fill=BLACK)
    y0 = TAB_TOP + 4
    h = H - y0  # 108
    bounds = [0, 357, 715, W]
    for i, name in enumerate(TAB_NAMES):
        x0, x1 = bounds[i], bounds[i + 1]
        on = name == active
        if on:
            draw.rectangle([x0, y0, x1 - 1, H - 1], fill=BLACK)
        if i < 2 and not on:
            draw.line([(x1 - 1, y0), (x1 - 1, H - 1)], fill=BLACK, width=1)
        color = WHITE if on else BLACK
        size = 36
        tracking = 5
        tw = text_width(draw, name, "bold", size, tracking, assets)
        badge = unread if name == "投送" else 0
        badge_w = 0
        badge_text = ""
        if badge > 0:
            badge_text = str(badge) if badge < 100 else "99+"
            badge_w = max(36, int(text_width(draw, badge_text, "bold", 23, 0, assets)) + 16)
            gap = 12
        else:
            gap = 0
        group_w = tw + gap + badge_w
        gx = x0 + (x1 - x0 - group_w) / 2.0
        y_text = y0 + (h - size * 1.2) / 2.0
        put(draw, gx, y_text, name, "bold", size, color, tracking=tracking, assets=assets)
        if badge_w:
            bx = int(gx + tw + gap)
            by = y0 + (h - 36) // 2
            bg = WHITE if on else BLACK
            fg = BLACK if on else WHITE
            draw.rounded_rectangle([bx, by, bx + badge_w - 1, by + 35], radius=18, fill=bg)
            btw = text_width(draw, badge_text, "bold", 23, 0, assets)
            put(draw, bx + (badge_w - btw) / 2.0, by + (36 - 23 * 1.2) / 2.0,
                badge_text, "bold", 23, fg, assets=assets)


# ---------------------------------------------------------------- 主页


def _fmt_temp(v):
    return "—" if v is None else "%d°" % v


def render_home(draw, img, cfg, now, weather, ip, token, assets, data_dir):
    # 时间模块
    x, y, w, h = 56, 56, 600, 300
    ampm = "上午" if now.hour < 12 else "下午"
    draw_module(draw, x, y, w, h, "时间", ampm, assets)
    put(draw, x + 3 + 18, y + 3 + HEADER_H + 14, now.strftime("%H:%M"),
        "num", 186, BLACK, tracking=-5, lh=1.0, assets=assets)

    # 日期模块
    x, y, w, h = 684, 56, 332, 300
    info = lunar_mod.info(now.date())
    draw_module(draw, x, y, w, h, "日期", "第 %d 天" % info["day_of_year"], assets)
    bx, by = x + 3 + 18, y + 3 + HEADER_H + 14
    day_s = str(now.day)
    day_size = 112
    put(draw, bx, by, day_s, "num", day_size, BLACK, lh=0.95, assets=assets)
    day_w = text_width(draw, day_s, "num", day_size, 0, assets)
    m_size = 38
    m_lh = 1.15
    m_x = bx + day_w + 14
    m_top = by + day_size * 0.95 - 2 * m_size * m_lh
    put(draw, m_x, m_top, "%d月" % now.month, "bold", m_size, BLACK, lh=m_lh, assets=assets)
    put(draw, m_x, m_top + m_size * m_lh, str(now.year), "bold", m_size, BLACK,
        lh=m_lh, assets=assets)

    wd_y = by + day_size * 0.95 + 4
    wd_size = 44
    wd_w = put(draw, bx, wd_y, info["weekday"], "bold", wd_size, BLACK, assets=assets)
    if info.get("festival"):
        base = _baseline(wd_y, wd_size, "bold", LH["bold"], assets)
        fx = bx + wd_w + 10
        fx += put(draw, fx, wd_y, "· ", "regular", 32, DIM, assets=assets)
        f_txt, f_size = fit_text(draw, info["festival"], "regular", 32,
                                 x + w - 4 - 18 - fx, 20, assets)
        put(draw, fx, wd_y, f_txt, "regular", f_size, DIM, assets=assets)
        _ = base
    lunar_s = (info.get("lunar_year", "") + " " + info.get("lunar_date", "")).strip()
    if not lunar_s:
        lunar_s = "农历暂无"
    put(draw, bx, wd_y + wd_size * 1.2 + 2, lunar_s, "regular", 26, BLACK, assets=assets)

    # 天气模块
    x, y, w, h = 56, 384, 960, 200
    wx = weather or {}
    has = bool(wx) and wx.get("temp") is not None
    if has:
        right = wx.get("desc", "")
        if wx.get("feels_like") is not None:
            right = "%s · 体感 %s°" % (right, wx["feels_like"])
    else:
        right = ""
    draw_module(draw, x, y, w, h, "天气", right, assets)
    bx, by = x + 3 + 18, y + 3 + HEADER_H + 14
    body_h = h - 6 - HEADER_H - 28  # 120
    icon_name = wx.get("icon") if has else "cloud"
    icon = load_icon(icon_name or "cloud", assets)
    if icon is not None:
        img.paste(icon, (bx, by + (body_h - 110) // 2))
    cx = bx + 110 + 26
    temp_s = ("%d°" % wx["temp"]) if has else "--°"
    tw = put(draw, cx, by + (body_h - 104 * 1.0) / 2.0, temp_s, "num", 104, BLACK,
             lh=1.0, assets=assets)
    cx += tw + 26
    desc = wx.get("desc", "暂无天气") if has else "暂无天气"
    dw = put(draw, cx, by + (body_h - 32 * 1.2) / 2.0, desc, "regular", 32, BLACK,
             tracking=2, assets=assets)
    cx += dw + 26
    col_x0 = cx
    col_x1 = x + w - 3 - 18  # 995
    col_w = (col_x1 - col_x0) / 4.0
    cols = [
        ("最高", _fmt_temp(wx.get("high")) if has else "—", "num", 40, 1.15),
        ("最低", _fmt_temp(wx.get("low")) if has else "—", "num", 40, 1.15),
        ("湿度", ("%d%%" % wx["humidity"]) if has and wx.get("humidity") is not None else "—",
         "num", 40, 1.15),
        ("空气", (wx.get("aqi_level") or "—") if has else "—", "bold", 36, 1.25),
    ]
    label_h = 22 * 1.2
    val_h = 40 * 1.15
    block_h = label_h + val_h
    col_top = by + (body_h - block_h) / 2.0
    for i, (label, val, kind, size, lh) in enumerate(cols):
        ccx = col_x0 + col_w * (i + 0.5)
        put(draw, ccx, col_top, label, "regular", 22, DIM, align="center", assets=assets)
        put(draw, ccx, col_top + label_h, val, kind, size, BLACK, align="center",
            lh=lh, assets=assets)

    # 今日课程模块
    x, y, w, h = 56, 612, 960, 500
    courses = store.courses_today(cfg, now.date())
    hm = now.strftime("%H:%M")
    nxt = None
    for c in courses:
        if c.get("end", "") > hm:
            nxt = c
            break
    if not courses:
        right = "今日无课"
    elif nxt is not None:
        right = "%d 节 · 下一节 %s" % (len(courses), nxt.get("start", ""))
    else:
        right = "%d 节 · 今日已结束" % len(courses)
    draw_module(draw, x, y, w, h, "今日课程", right, assets)
    row_x = x + 3
    row_w = w - 6  # 954
    row_y0 = y + 3 + HEADER_H + 14  # 675
    row_h = 105
    inner_x = row_x + 18  # 77
    col_time, col_loc, col_status = 250, 250, 130
    col_name = row_w - 36 - col_time - col_loc - col_status  # 288
    for i, c in enumerate(courses[:4]):
        ry = row_y0 + i * row_h
        is_next = c is nxt
        ended = c.get("end", "") <= hm
        color = DIM if ended else BLACK
        if is_next:
            draw.rectangle([row_x, ry, row_x + row_w - 1, ry + row_h - 1],
                           outline=BLACK, width=3)
        elif i < min(len(courses), 4) - 1:
            draw.line([(row_x, ry + row_h - 1), (row_x + row_w - 1, ry + row_h - 1)],
                      fill=BLACK, width=1)
        time_s = "%s–%s" % (c.get("start", ""), c.get("end", ""))
        put(draw, inner_x, ry + (row_h - 34 * 1.2) / 2.0, time_s, "num", 34, color,
            assets=assets)
        name_size = 38 if is_next else 36
        name_kind = "bold" if is_next else "regular"
        name_s, name_size = fit_text(draw, c.get("name", ""), name_kind, name_size,
                                     col_name, 18, assets)
        name_w = put(draw, inner_x + col_time, ry + (row_h - name_size * 1.2) / 2.0,
                     name_s, name_kind, name_size, color, assets=assets)
        if ended:
            mid = ry + row_h / 2.0
            draw.line([(inner_x + col_time, mid),
                       (inner_x + col_time + name_w, mid)], fill=DIM, width=2)
        loc_s, loc_size = fit_text(draw, c.get("location", ""), "regular", 28,
                                   col_loc - 12, 18, assets)
        put(draw, inner_x + col_time + col_name, ry + (row_h - 28 * 1.2) / 2.0,
            loc_s, "regular", loc_size, color, assets=assets)
        sx = inner_x + col_time + col_name + col_loc + col_status  # right edge
        if is_next:
            tag = "下一节"
            tag_size = 22
            tag_tw = text_width(draw, tag, "bold", tag_size, 2, assets)
            tag_w = int(tag_tw) + 20
            tag_h = int(tag_size * 1.25) + 6
            tx0 = sx - tag_w
            ty0 = ry + (row_h - tag_h) / 2.0
            draw.rectangle([tx0, ty0, tx0 + tag_w - 1, ty0 + tag_h - 1], fill=BLACK)
            put(draw, tx0 + 10, ty0 + 2, tag, "bold", tag_size, WHITE, tracking=2,
                lh=1.25, assets=assets)
        elif ended:
            put(draw, sx, ry + (row_h - 22 * 1.2) / 2.0, "已结束", "regular", 22, DIM,
                align="right", assets=assets)

    # 页脚
    put(draw, 56, 1150, "更新于", "regular", 28, BLACK, assets=assets)
    w1 = text_width(draw, "更新于", "regular", 28, 0, assets)
    base = _baseline(1150, 28, "regular", 1.2, assets)
    put(draw, 56 + w1 + 8, 1150, now.strftime("%H:%M"), "num", 32, BLACK, assets=assets)
    _ = base
    line1 = "天气 Open-Meteo · 农历 cnlunar"
    interval = cfg.get("settings", {}).get("refresh", {}).get("interval_sec", 60)
    full_min = cfg.get("settings", {}).get("refresh", {}).get("full_refresh_min", 10)
    failed = bool(weather) and bool(weather.get("failed_at")) and bool(weather.get("updated_at"))
    if failed:
        ts = datetime.datetime.fromtimestamp(weather["updated_at"]).strftime("%H:%M")
        line2 = "天气 更新于 %s · 每 %d 秒刷新" % (ts, interval)
    else:
        line2 = "每 %d 秒刷新 · 每 %d 分钟全刷" % (interval, full_min)
    put(draw, 56, 1202, line1, "regular", 22, DIM, lh=1.6, assets=assets)
    put(draw, 56, 1202 + 22 * 1.6, line2, "regular", 22, DIM, lh=1.6, assets=assets)

    port = cfg.get("settings", {}).get("http", {}).get("port", 8080)
    tok = token if token is not None else cfg.get("settings", {}).get("http", {}).get("token", "")
    url = ""
    if ip and tok:
        url = "http://%s:%s/?t=%s" % (ip, port, tok)
    draw_qr(draw, img, 856, 1140, url, assets)
    put(draw, 836, 1172, "扫码设置", "regular", 26, BLACK, align="right", assets=assets)
    put(draw, 836, 1172 + 36, "手机管理页", "regular", 21, DIM, align="right", assets=assets)


# ---------------------------------------------------------------- 投送页


def _load_push_image(path, data_dir, size):
    if not path:
        return None
    p = path
    if p.startswith("/data/"):
        base = data_dir or os.environ.get("INFOSCREEN_DATA", "/data")
        p = os.path.join(base, p[len("/data/"):])
    try:
        im = Image.open(p).convert("L")
    except Exception:
        return None
    im = ImageOps.autocontrast(im)
    return ImageOps.fit(im, size, method=Image.LANCZOS, centering=(0.5, 0.5))


def _draw_tag(draw, x, y, text, size=26, assets=None):
    tw = text_width(draw, text, "bold", size, 3, assets)
    w = int(tw) + 28
    h = int(size * 1.25) + 10
    draw.rectangle([x, y, x + w - 1, y + h - 1], fill=BLACK)
    put(draw, x + 14, y + 4, text, "bold", size, WHITE, tracking=3, lh=1.25, assets=assets)
    return w, h


def _fit_block(draw, title, body, x, y, width, avail_h, title_sizes, body_sizes,
               title_lh, body_lh, gap_title=44, gap_rule=44, rule_h=8, gap_body=44,
               assets=None):
    """在给定区域里排版「标题 + 短线 + 正文」，自动缩字号 / 截断。

    返回 (title_lines, title_size, body_lines, body_size)。
    """
    has_title = bool(title)
    has_body = bool(body)

    def measure(ts, bs):
        t_lines = wrap_text(draw, title, "bold", ts, width, assets) if has_title else []
        b_lines = wrap_text(draw, body, "kai", bs, width, assets) if has_body else []
        h = 0.0
        if has_title:
            h += len(t_lines) * ts * title_lh + gap_title
            h += rule_h + gap_rule
        if has_body:
            h += len(b_lines) * bs * body_lh
        return t_lines, b_lines, h

    for ts in title_sizes:
        for bs in body_sizes:
            t_lines, b_lines, h = measure(ts, bs)
            if h <= avail_h:
                return t_lines, ts, b_lines, bs
    ts = title_sizes[-1]
    bs = body_sizes[-1]
    t_lines, b_lines, _ = measure(ts, bs)
    # 截断：先算正文能放几行
    fixed = 0.0
    if has_title:
        fixed += len(t_lines) * ts * title_lh + gap_title + rule_h + gap_rule
    max_body = int((avail_h - fixed) // (bs * body_lh)) if has_body else 0
    b_lines = truncate_lines(draw, b_lines, "kai", bs, width, max_body, assets)
    return t_lines, ts, b_lines, bs


def _draw_block(draw, x, y, width, t_lines, ts, b_lines, bs, title_lh, body_lh,
                gap_title, gap_rule, rule_h, gap_body, assets=None):
    cy = y
    for ln in t_lines:
        put(draw, x, cy, ln, "bold", ts, BLACK, lh=title_lh, assets=assets)
        cy += ts * title_lh
    if t_lines:
        cy += gap_title
        if rule_h > 0:
            draw.rectangle([x, cy, x + 119, cy + rule_h - 1], fill=BLACK)
        cy += rule_h + gap_rule
    for ln in b_lines:
        put(draw, x, cy, ln, "kai", bs, BLACK, lh=body_lh, assets=assets)
        cy += bs * body_lh
    return cy


def _draw_arrows(draw, count, index, assets=None):
    """右上角 ◀ ▶（多于一條投送时）；命中区 ◀ x 872–972 / ▶ x 972–1072，y 20–120。"""
    if count <= 1:
        return
    items = [
        ("prev", 922, index < count - 1),  # ◀ 更早（index+1）
        ("next", 1022, index > 0),         # ▶ 更新（index-1）
    ]
    for kind, cx, enabled in items:
        x0, y0, s = cx - 42, 28, 84
        draw.rectangle([x0, y0, x0 + s - 1, y0 + s - 1], fill=WHITE, outline=BLACK, width=3)
        col = BLACK if enabled else DIM
        cy = y0 + s // 2
        if kind == "prev":
            pts = [(cx + 14, cy - 22), (cx - 14, cy), (cx + 14, cy + 22)]
        else:
            pts = [(cx - 14, cy - 22), (cx + 14, cy), (cx - 14, cy + 22)]
        draw.polygon(pts, fill=col)


def render_push(draw, img, cfg, now, assets, data_dir):
    pushes = cfg.get("push", [])
    if not pushes:
        put(draw, W / 2, 560, "暂无投送", "bold", 48, DIM, align="center", assets=assets)
        put(draw, W / 2, 650, "在手机管理页投送文字或图片", "regular", 26, DIM,
            align="center", assets=assets)
        return
    idx = store.clamp_push_index(cfg)
    p = pushes[idx]
    ptype = p.get("type", "text")
    created = p.get("created_at")
    try:
        ts = datetime.datetime.fromtimestamp(int(created)).strftime("%H:%M")
    except Exception:
        ts = "--:--"
    if ptype == "image":
        im = _load_push_image(p.get("image"), data_dir, (W, CONTENT_H))
        if im is not None:
            img.paste(im, (0, 0))
        else:
            put(draw, W / 2, 600, "图片缺失", "bold", 44, DIM, align="center", assets=assets)
        _draw_tag(draw, 40, 40, "图片投送 · %s" % ts, 26, assets)
    elif ptype == "mixed":
        im = _load_push_image(p.get("image"), data_dir, (W, 700))
        if im is not None:
            img.paste(im, (0, 0))
        else:
            put(draw, W / 2, 300, "图片缺失", "bold", 44, DIM, align="center", assets=assets)
        draw.rectangle([0, 700, W - 1, 703], fill=BLACK)
        tx, ty = 120, 704 + 60
        width = W - 240
        avail = CONTENT_H - ty - 60
        t_lines, ts_size, b_lines, bs_size = _fit_block(
            draw, p.get("title", ""), p.get("body", ""), tx, ty, width, avail,
            [60, 52, 46, 40, 34], [44, 40, 36, 32, 28, 24],
            title_lh=1.25, body_lh=1.7, gap_title=30, gap_rule=0, rule_h=0,
            gap_body=30, assets=assets)
        _draw_block(draw, tx, ty, width, t_lines, ts_size, b_lines, bs_size,
                    1.25, 1.7, 30, 0, 0, 30, assets)
    else:  # text
        label = "文字投送 · 来自手机 · %s" % ts
        put(draw, 120, 400, label, "regular", 26, DIM, tracking=6, assets=assets)
        ty = 400 + 26 * 1.2 + 44
        width = 832
        avail = CONTENT_H - ty - 40
        t_lines, ts_size, b_lines, bs_size = _fit_block(
            draw, p.get("title", ""), p.get("body", ""), 120, ty, width, avail,
            [80, 72, 64, 56, 48, 40], [52, 46, 40, 36, 32, 28, 24],
            title_lh=1.25, body_lh=1.7, gap_title=44, gap_rule=44, rule_h=8,
            gap_body=44, assets=assets)
        _draw_block(draw, 120, ty, width, t_lines, ts_size, b_lines, bs_size,
                    1.25, 1.7, 44, 44, 8, 44, assets)
    _draw_arrows(draw, len(pushes), idx, assets)


# ---------------------------------------------------------------- 入口


def render_page(cfg, now, weather, ip, token=None, data_dir=None, assets=None):
    """渲染整页，返回 1072×1448 的 "L" 模式图像。"""
    page = cfg.get("runtime", {}).get("page", "home")
    img = Image.new("L", (W, H), WHITE)
    draw = ImageDraw.Draw(img)
    if page == "push":
        render_push(draw, img, cfg, now, assets, data_dir)
        active = "投送"
    else:
        render_home(draw, img, cfg, now, weather, ip, token, assets, data_dir)
        active = "主页"
    draw_tabs(draw, active, store.unread_count(cfg), assets)
    return img
