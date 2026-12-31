"""store.py 单测。"""
import datetime
import json
import os
import sys
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import store  # noqa: E402


def test_default_config_shape():
    cfg = store.default_config()
    assert cfg["version"] == 1
    assert cfg["settings"]["location"] == {"name": "", "latitude": None, "longitude": None}
    assert cfg["settings"]["weather"]["interval_min"] == 15
    assert cfg["settings"]["refresh"] == {"interval_sec": 60, "full_refresh_min": 10}
    assert cfg["settings"]["http"]["port"] == 8080
    assert len(cfg["settings"]["http"]["token"]) == 16
    assert cfg["courses"] == [] and cfg["push"] == []
    assert cfg["runtime"] == {"mode": "info", "page": "home", "push_index": 0}
    assert store.new_token() != store.new_token()


def test_save_and_load_roundtrip(tmp_path):
    p = tmp_path / "config.json"
    cfg = store.default_config()
    store.add_course(cfg, {"name": "数学", "day": 1, "start": "08:00", "end": "09:40"})
    store.save(str(p), cfg)
    loaded = store.load(str(p))
    assert loaded == cfg
    # 没有残留 tmp 文件
    assert [x.name for x in tmp_path.iterdir()] == ["config.json"]


def test_load_missing_generates_token_and_file_defaults(tmp_path):
    p = tmp_path / "config.json"
    cfg = store.load(str(p))
    assert len(cfg["settings"]["http"]["token"]) == 16
    assert cfg["courses"] == []


def test_load_bad_json_backs_up_and_resets(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{broken", encoding="utf-8")
    cfg = store.load(str(p))
    assert (tmp_path / "config.json.bak").exists()
    assert cfg["version"] == 1
    assert cfg["settings"]["refresh"]["interval_sec"] == 60


def test_load_fills_missing_fields_keeps_existing(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "settings": {"http": {"token": "abc"}, "location": {"name": "杭州"}},
        "courses": [{"id": "c1", "name": "数学", "day": 1, "start": "08:00", "end": "09:40", "location": ""}],
    }), encoding="utf-8")
    cfg = store.load(str(p))
    assert cfg["settings"]["http"]["token"] == "abc"
    assert cfg["settings"]["http"]["port"] == 8080
    assert cfg["settings"]["location"] == {"name": "杭州", "latitude": None, "longitude": None}
    assert cfg["settings"]["refresh"]["interval_sec"] == 60
    assert cfg["courses"][0]["name"] == "数学"
    assert cfg["push"] == []


def test_validate_course_rejects_bad_fields():
    good = {"name": "数学", "day": 1, "start": "08:00", "end": "09:40"}
    assert store.validate_course(good) == dict(good, location="")
    bad_cases = [
        dict(good, day=0), dict(good, day=8), dict(good, day="1"),
        dict(good, start="8:00"), dict(good, end="24:00"),
        dict(good, start="10:00", end="09:00"),
        dict(good, start="09:00", end="09:00"),
        dict(good, name=""), dict(good, name="x" * 21),
        dict(good, location="y" * 21),
        {"name": "数学", "day": 1, "start": "08:00"},
    ]
    for c in bad_cases:
        with pytest.raises(store.ValidationError):
            store.validate_course(c)


def test_validate_course_partial():
    assert store.validate_course({"name": "语文"}, partial=True) == {"name": "语文"}
    assert store.validate_course({"location": ""}, partial=True) == {"location": ""}
    with pytest.raises(store.ValidationError):
        store.validate_course({"day": 9}, partial=True)
    with pytest.raises(store.ValidationError):
        store.validate_course({"start": "10:00", "end": "09:00"}, partial=True)


def test_next_id():
    items = [{"id": "c1"}, {"id": "c3"}, {"id": "x9"}, {"id": "c"}]
    assert store.next_id("c", items) == "c4"
    assert store.next_id("p", []) == "p1"


def test_course_crud():
    cfg = store.default_config()
    c1 = store.add_course(cfg, {"name": "数学", "day": 1, "start": "08:00", "end": "09:40"})
    c2 = store.add_course(cfg, {"name": "英语", "day": 1, "start": "10:00", "end": "11:40", "location": "A101"})
    assert c1["id"] == "c1" and c2["id"] == "c2"
    assert c2["location"] == "A101"
    # 更新单个字段
    upd = store.update_course(cfg, "c1", {"location": "B202"})
    assert upd["location"] == "B202" and upd["name"] == "数学"
    # 更新导致时间顺序不合法
    with pytest.raises(store.ValidationError):
        store.update_course(cfg, "c1", {"end": "07:00"})
    with pytest.raises(KeyError):
        store.update_course(cfg, "nope", {"name": "x"})
    assert store.delete_course(cfg, "c2") is True
    assert store.delete_course(cfg, "c2") is False
    assert [c["id"] for c in cfg["courses"]] == ["c1"]


def test_replace_schedule():
    cfg = store.default_config()
    out = store.replace_schedule(cfg, [
        {"name": "数学", "day": 1, "start": "08:00", "end": "09:40"},
        {"name": "物理", "day": 2, "start": "08:00", "end": "09:40", "location": "理教"},
    ])
    assert [c["id"] for c in out] == ["c1", "c2"]
    assert cfg["courses"] == out
    with pytest.raises(store.ValidationError):
        store.replace_schedule(cfg, "bad")
    with pytest.raises(store.ValidationError):
        store.replace_schedule(cfg, [{"name": "x", "day": 1, "start": "10:00", "end": "09:00"}])


def test_courses_on_day_sorted():
    cfg = store.default_config()
    store.add_course(cfg, {"name": "晚课", "day": 4, "start": "19:00", "end": "20:40"})
    store.add_course(cfg, {"name": "早课", "day": 4, "start": "08:00", "end": "09:40"})
    store.add_course(cfg, {"name": "别的天", "day": 5, "start": "08:00", "end": "09:40"})
    today = [c["name"] for c in store.courses_on_day(cfg, 4)]
    assert today == ["早课", "晚课"]
    # 2026-12-31 是星期四 → day=4
    d = datetime.date(2026, 12, 31)
    assert [c["name"] for c in store.courses_today(cfg, d)] == ["早课", "晚课"]


def test_push_queue_and_trim():
    cfg = store.default_config()
    pushes = []
    dropped = []
    for i in range(22):
        p, d = store.add_push(cfg, {"type": "text", "title": "t%d" % i, "body": "b"})
        pushes.append(p)
        dropped.extend(d)
    assert len(cfg["push"]) == store.MAX_PUSH == 20
    # 最新在最前
    assert cfg["push"][0]["id"] == "p22"
    assert [x["id"] for x in dropped] == ["p1", "p2"]
    assert store.unread_count(cfg) == 20
    store.mark_read(cfg, "p22")
    assert store.unread_count(cfg) == 19
    assert store.mark_read(cfg, "nope") is None
    removed = store.delete_push(cfg, "p21")
    assert removed["id"] == "p21"
    assert store.unread_count(cfg) == 18
    assert store.delete_push(cfg, "nope") is None
    all_removed = store.clear_push(cfg)
    assert len(all_removed) == 19 and cfg["push"] == []
    assert store.unread_count(cfg) == 0


def test_clamp_push_index():
    cfg = store.default_config()
    store.add_push(cfg, {"type": "text", "title": "a"})
    store.add_push(cfg, {"type": "text", "title": "b"})
    cfg["runtime"]["push_index"] = 5
    assert store.clamp_push_index(cfg) == 1
    cfg["runtime"]["push_index"] = -3
    assert store.clamp_push_index(cfg) == 0
    cfg["push"] = []
    cfg["runtime"]["push_index"] = 3
    assert store.clamp_push_index(cfg) == 0


def test_update_settings_partial_and_limits():
    cfg = store.default_config()
    token = cfg["settings"]["http"]["token"]
    out = store.update_settings(cfg, {"refresh": {"interval_sec": 45}})
    assert out["refresh"] == {"interval_sec": 45, "full_refresh_min": 10}
    assert cfg["settings"]["refresh"]["interval_sec"] == 45
    store.update_settings(cfg, {"location": {"name": "杭州", "latitude": 30.27, "longitude": 120.15}})
    assert cfg["settings"]["location"]["name"] == "杭州"
    assert cfg["settings"]["location"]["latitude"] == 30.27
    store.update_settings(cfg, {"weather": {"interval_min": 30}})
    assert cfg["settings"]["weather"]["interval_min"] == 30
    assert cfg["settings"]["http"]["token"] == token
    for bad in [
        {"http": {"port": 9000}},
        {"refresh": {"interval_sec": 10}},
        {"refresh": {"interval_sec": 61}},
        {"refresh": {"full_refresh_min": 0}},
        {"weather": {"interval_min": 4}},
        {"location": {"latitude": 91}},
        {"location": {"longitude": "x"}},
        {"nope": 1},
        "x",
    ]:
        with pytest.raises(store.ValidationError):
            store.update_settings(cfg, bad)


def test_public_settings_hides_http():
    cfg = store.default_config()
    pub = store.public_settings(cfg)
    assert "http" not in pub
    assert pub["refresh"]["interval_sec"] == 60
    assert "http" in cfg["settings"]
