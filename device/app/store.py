"""配置存储：/data/config.json 的读写、校验与投送队列操作。

配置结构（设计文档 §8）：
    {
      "version": 1,
      "settings": {
        "location": {"name": "", "latitude": None, "longitude": None},
        "weather": {"interval_min": 15},
        "refresh": {"interval_sec": 60, "full_refresh_min": 10},
        "http": {"port": 8080, "token": "<16 hex>"}
      },
      "courses": [{"id": "c1", "name": "...", "day": 1, "start": "08:00", "end": "09:40", "location": ""}],
      "push": [{"id": "p1", "type": "text", "title": "...", "body": "...", "image": None,
                "created_at": 1700000000, "read": false}],
      "runtime": {"mode": "info", "page": "home", "push_index": 0}
    }
"""
import copy
import json
import os
import re
import secrets
import time

VERSION = 1
MAX_COURSES = 200
MAX_PUSH = 20
MAX_NAME = 20
MAX_LOCATION = 20
MAX_TITLE = 20
MAX_BODY = 300
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


class ValidationError(ValueError):
    """请求数据不合法，server 层映射为 400。"""


def default_config():
    return {
        "version": VERSION,
        "settings": {
            "location": {"name": "", "latitude": None, "longitude": None},
            "weather": {"interval_min": 15},
            "refresh": {"interval_sec": 60, "full_refresh_min": 10},
            "http": {"port": 8080, "token": new_token()},
        },
        "courses": [],
        "push": [],
        "runtime": {"mode": "info", "page": "home", "push_index": 0},
    }


def new_token():
    return secrets.token_hex(8)


def _merge_defaults(cfg, defaults):
    """把缺失的键补上默认值（只补缺，不覆盖已有值）。"""
    for k, v in defaults.items():
        if k not in cfg or cfg[k] is None and isinstance(v, dict):
            cfg[k] = copy.deepcopy(v)
        elif isinstance(v, dict):
            if not isinstance(cfg[k], dict):
                cfg[k] = copy.deepcopy(v)
            else:
                _merge_defaults(cfg[k], v)
    return cfg


def load(path):
    """读取配置。文件不存在 / 坏 JSON → 默认配置（坏文件先备份成 .bak）。"""
    cfg = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        cfg = None
    except (ValueError, OSError):
        try:
            os.replace(path, path + ".bak")
        except OSError:
            pass
        cfg = None
    if not isinstance(cfg, dict):
        cfg = default_config()
    else:
        defaults = default_config()
        _merge_defaults(cfg, defaults)
        # 首次生成的 token 要保留（_merge_defaults 不会覆盖已有的 http.token）
        if not isinstance(cfg.get("settings", {}).get("http", {}).get("token"), str) \
                or not cfg["settings"]["http"]["token"]:
            cfg["settings"]["http"]["token"] = new_token()
    if not isinstance(cfg.get("courses"), list):
        cfg["courses"] = []
    if not isinstance(cfg.get("push"), list):
        cfg["push"] = []
    if not isinstance(cfg.get("runtime"), dict):
        cfg["runtime"] = {"mode": "info", "page": "home", "push_index": 0}
    cfg["version"] = VERSION
    return cfg


def save(path, cfg):
    """原子写：tmp + fsync + os.replace。"""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------- 校验


def _check_text(value, field, max_len, min_len=1):
    if not isinstance(value, str):
        raise ValidationError("%s 必须是字符串" % field)
    value = value.strip()
    if len(value) < min_len:
        raise ValidationError("%s 不能为空" % field)
    if len(value) > max_len:
        raise ValidationError("%s 不能超过 %d 个字" % (field, max_len))
    return value


def _check_time(value, field):
    if not isinstance(value, str) or not TIME_RE.match(value):
        raise ValidationError("%s 必须是 HH:MM 格式" % field)
    return value


def validate_course(data, partial=False):
    """校验课程字段。partial=True 时只校验出现的字段；返回清洗后的 dict。"""
    if not isinstance(data, dict):
        raise ValidationError("课程必须是对象")
    out = {}
    if "name" in data or not partial:
        if "name" not in data:
            raise ValidationError("缺少课程名称 name")
        out["name"] = _check_text(data["name"], "name", MAX_NAME)
    if "day" in data or not partial:
        if "day" not in data:
            raise ValidationError("缺少星期 day")
        day = data["day"]
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 7:
            raise ValidationError("day 必须是 1-7（1=周一）")
        out["day"] = day
    for key in ("start", "end"):
        if key in data or not partial:
            if key not in data:
                raise ValidationError("缺少时间 %s" % key)
            out[key] = _check_time(data[key], key)
    if "location" in data or not partial:
        loc = data.get("location", "")
        if not isinstance(loc, str):
            raise ValidationError("location 必须是字符串")
        loc = loc.strip()
        if len(loc) > MAX_LOCATION:
            raise ValidationError("location 不能超过 %d 个字" % MAX_LOCATION)
        out["location"] = loc
    if "start" in out and "end" in out and out["start"] >= out["end"]:
        raise ValidationError("开始时间必须早于结束时间")
    return out


def _check_course_order(course):
    if course["start"] >= course["end"]:
        raise ValidationError("开始时间必须早于结束时间")


# ---------------------------------------------------------------- 课程


def next_id(prefix, items):
    """取已有 id 的最大数字后缀 +1：c1、c2…；p1、p2…"""
    top = 0
    for it in items:
        cid = it.get("id", "") if isinstance(it, dict) else ""
        if isinstance(cid, str) and cid.startswith(prefix):
            rest = cid[len(prefix):]
            if rest.isdigit():
                top = max(top, int(rest))
    return "%s%d" % (prefix, top + 1)


def add_course(cfg, data):
    course = validate_course(data)
    if len(cfg.get("courses", [])) >= MAX_COURSES:
        raise ValidationError("课程太多（最多 %d 节）" % MAX_COURSES)
    course["id"] = next_id("c", cfg.setdefault("courses", []))
    cfg["courses"].append(course)
    return course


def find_course(cfg, cid):
    for c in cfg.get("courses", []):
        if c.get("id") == cid:
            return c
    return None


def update_course(cfg, cid, data):
    course = find_course(cfg, cid)
    if course is None:
        raise KeyError(cid)
    patch = validate_course(data, partial=True)
    merged = dict(course)
    merged.update(patch)
    _check_course_order(merged)
    course.update(merged)
    return course


def delete_course(cfg, cid):
    courses = cfg.get("courses", [])
    for i, c in enumerate(courses):
        if c.get("id") == cid:
            del courses[i]
            return True
    return False


def replace_schedule(cfg, courses):
    if not isinstance(courses, list):
        raise ValidationError("courses 必须是数组")
    if len(courses) > MAX_COURSES:
        raise ValidationError("课程太多（最多 %d 节）" % MAX_COURSES)
    cleaned = []
    for item in courses:
        c = validate_course(item)
        c["id"] = "c%d" % (len(cleaned) + 1)
        cleaned.append(c)
    cfg["courses"] = cleaned
    return cleaned


def courses_on_day(cfg, day):
    items = [c for c in cfg.get("courses", []) if c.get("day") == day]
    return sorted(items, key=lambda c: (c.get("start", ""), c.get("end", "")))


def courses_today(cfg, date):
    return courses_on_day(cfg, date.isoweekday())


# ---------------------------------------------------------------- 投送


def add_push(cfg, data):
    """插入到队首；超过 MAX_PUSH 条时裁掉队尾。返回 (push, dropped_list)。"""
    push = {
        "id": next_id("p", cfg.get("push", [])),
        "type": data.get("type", "text"),
        "title": data.get("title", "") or "",
        "body": data.get("body", "") or "",
        "image": data.get("image"),
        "created_at": int(data.get("created_at", time.time())),
        "read": bool(data.get("read", False)),
    }
    pushes = cfg.setdefault("push", [])
    pushes.insert(0, push)
    dropped = []
    while len(pushes) > MAX_PUSH:
        dropped.append(pushes.pop())
    if not isinstance(cfg.get("runtime"), dict):
        cfg["runtime"] = {"mode": "info", "page": "home", "push_index": 0}
    return push, dropped


def find_push(cfg, pid):
    for p in cfg.get("push", []):
        if p.get("id") == pid:
            return p
    return None


def mark_read(cfg, pid):
    p = find_push(cfg, pid)
    if p is None:
        return None
    p["read"] = True
    return p


def delete_push(cfg, pid):
    pushes = cfg.get("push", [])
    for i, p in enumerate(pushes):
        if p.get("id") == pid:
            del pushes[i]
            clamp_push_index(cfg)
            return p
    return None


def clear_push(cfg):
    removed = cfg.get("push", [])
    cfg["push"] = []
    clamp_push_index(cfg)
    return removed


def unread_count(cfg):
    return sum(1 for p in cfg.get("push", []) if not p.get("read"))


def clamp_push_index(cfg):
    rt = cfg.setdefault("runtime", {})
    n = len(cfg.get("push", []))
    idx = rt.get("push_index", 0)
    if not isinstance(idx, int) or idx < 0:
        idx = 0
    if n == 0:
        idx = 0
    elif idx >= n:
        idx = n - 1
    rt["push_index"] = idx
    return idx


# ---------------------------------------------------------------- 设置


def _number(value, field, lo, hi, integer=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError("%s 必须是数字" % field)
    if integer and not isinstance(value, int):
        raise ValidationError("%s 必须是整数" % field)
    if not lo <= value <= hi:
        raise ValidationError("%s 必须在 %s-%s 之间" % (field, lo, hi))
    return value


def update_settings(cfg, patch):
    """部分更新设置。拒绝 http（端口 / token 不在 API 里改）。"""
    if not isinstance(patch, dict):
        raise ValidationError("settings 必须是对象")
    if "http" in patch:
        raise ValidationError("http 设置不能通过 API 修改")
    settings = cfg.setdefault("settings", {})
    new = copy.deepcopy(settings)
    if "location" in patch:
        loc = patch["location"]
        if not isinstance(loc, dict):
            raise ValidationError("location 必须是对象")
        cur = dict(new.get("location", {}))
        if "name" in loc:
            name = loc["name"]
            if not isinstance(name, str):
                raise ValidationError("location.name 必须是字符串")
            if len(name.strip()) > 40:
                raise ValidationError("地点名称太长")
            cur["name"] = name.strip()
        if "latitude" in loc:
            cur["latitude"] = _number(loc["latitude"], "latitude", -90.0, 90.0, integer=False)
        if "longitude" in loc:
            cur["longitude"] = _number(loc["longitude"], "longitude", -180.0, 180.0, integer=False)
        new["location"] = cur
    if "weather" in patch:
        w = patch["weather"]
        if not isinstance(w, dict):
            raise ValidationError("weather 必须是对象")
        cur = dict(new.get("weather", {}))
        if "interval_min" in w:
            cur["interval_min"] = _number(w["interval_min"], "weather.interval_min", 5, 240)
        new["weather"] = cur
    if "refresh" in patch:
        r = patch["refresh"]
        if not isinstance(r, dict):
            raise ValidationError("refresh 必须是对象")
        cur = dict(new.get("refresh", {}))
        if "interval_sec" in r:
            cur["interval_sec"] = _number(r["interval_sec"], "refresh.interval_sec", 30, 60)
        if "full_refresh_min" in r:
            cur["full_refresh_min"] = _number(r["full_refresh_min"], "refresh.full_refresh_min", 1, 240)
        new["refresh"] = cur
    unknown = set(patch) - {"location", "weather", "refresh"}
    if unknown:
        raise ValidationError("未知设置项：%s" % ", ".join(sorted(unknown)))
    cfg["settings"] = new
    return new


def public_settings(cfg):
    s = copy.deepcopy(cfg.get("settings", {}))
    s.pop("http", None)
    return s
