"""农历 / 星期 / 节日信息（基于 cnlunar，设备与 PC 都已安装 0.2.5）。

info(date) 返回：
    {
      "weekday": "星期四",
      "lunar_year": "丙午年",
      "lunar_date": "冬月廿三",   # 闰月为 "闰六月廿三"
      "festival": "元旦",         # 无节日时为 ""
      "day_of_year": 365,
    }
"""
import datetime

try:
    import cnlunar
except ImportError:  # pragma: no cover - 设备镜像里已装
    cnlunar = None

_WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

# 法定节日在 cnlunar 里带「节」字尾（元旦节 / 清明节 / 国庆节 / 春节 / 端午节 / 中秋节）
_LEGAL_STRIP = {
    "元旦节": "元旦",
    "清明节": "清明",
    "国际劳动节": "劳动节",
    "国庆节": "国庆",
    "春节": "春节",
    "端午节": "端午",
    "中秋节": "中秋",
}


def _strip_size(month_cn):
    """'冬月大' → '冬月'；'闰六月小' → '闰六月'。"""
    s = month_cn or ""
    for suffix in ("大", "小"):
        if s.endswith(suffix):
            return s[:-1]
    return s


def _fallback(date):
    return {
        "weekday": _WEEKDAYS[date.weekday()],
        "lunar_year": "",
        "lunar_date": "",
        "festival": "",
        "day_of_year": date.timetuple().tm_yday,
    }


def info(date):
    """date 为 datetime.date（或 datetime.datetime，取其日期部分）。"""
    if isinstance(date, datetime.datetime):
        date = date.date()
    result = _fallback(date)
    if cnlunar is None:
        return result
    try:
        lunar = cnlunar.Lunar(datetime.datetime(date.year, date.month, date.day), godType="8char")
    except Exception:
        return result
    try:
        result["lunar_year"] = (lunar.year8Char or "") + "年"
        result["lunar_date"] = _strip_size(lunar.lunarMonthCn) + (lunar.lunarDayCn or "")
        result["weekday"] = lunar.weekDayCn or result["weekday"]
        festival = ""
        try:
            legal = lunar.get_legalHolidays() or ""
        except Exception:
            legal = ""
        if legal:
            festival = _LEGAL_STRIP.get(legal, legal)
        else:
            try:
                term = lunar.todaySolarTerms or ""
            except Exception:
                term = ""
            if term and term != "无":
                festival = term
            else:
                try:
                    other = lunar.get_otherLunarHolidays() or ""
                except Exception:
                    other = ""
                # 其他农历节日很多（各种神仙诞辰，如「腊八节-释迦如来成佛之辰」），
                # 只取「-」前的名字，且只在常见节日表里时展示
                name = (other or "").split("-")[0].strip()
                if name in _OTHER_FESTIVALS:
                    festival = name
        result["festival"] = festival
    except Exception:
        pass
    return result


# 常见农历节日（cnlunar 的「其他农历节日」里只保留这些）
_OTHER_FESTIVALS = {
    "元宵节", "七夕节", "重阳节", "腊八节", "小年", "除夕", "中元节",
    "寒衣节", "下元节", "龙抬头", "春龙节", "上巳节",
}
