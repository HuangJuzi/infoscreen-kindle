"""device/app/probe_mode.py 的流程：info→read→info→read，最后停在 read。"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import probe_mode  # noqa: E402


class FakeDaemon:
    def __init__(self, mode="info", pid=100):
        self.mode = mode
        self.pid = pid
        self.calls = []

    def get(self, path):
        self.calls.append(("GET", path))
        assert path == "/healthz"
        return {"mode": self.mode, "pid": self.pid}

    def post_mode(self, mode):
        self.calls.append(("POST", mode))
        switched = mode != self.mode
        if switched:
            self.mode = mode
            self.pid += 1
        return {"mode": mode, "switched": switched}


def run_with(daemon, monkeypatch, tmp_path):
    monkeypatch.setattr(probe_mode, "BASE", "http://fake")
    monkeypatch.setattr(probe_mode, "LOG", str(tmp_path / "probe_mode.json"))
    monkeypatch.setattr(probe_mode, "_sleep", lambda s: None)
    monkeypatch.setattr(probe_mode, "_get", daemon.get)
    monkeypatch.setattr(probe_mode, "_post_mode", daemon.post_mode)
    monkeypatch.setattr(probe_mode, "WAIT_SEC", 0.2)
    monkeypatch.setattr(probe_mode, "INTERVAL", 0)
    rc = probe_mode.main()
    data = json.loads((tmp_path / "probe_mode.json").read_text(encoding="utf-8"))
    return rc, data


def test_switches_and_ends_in_read(monkeypatch, tmp_path):
    d = FakeDaemon()
    rc, data = run_with(d, monkeypatch, tmp_path)
    assert rc == 0
    assert data["ok"] is True
    posts = [c for c in d.calls if c[0] == "POST"]
    assert posts == [("POST", "read"), ("POST", "info"), ("POST", "read")]
    assert d.mode == "read"
    assert d.pid == 103


def test_reports_failure_when_daemon_never_listens(monkeypatch, tmp_path):
    import urllib.error

    def boom(path):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(probe_mode, "BASE", "http://fake")
    monkeypatch.setattr(probe_mode, "LOG", str(tmp_path / "probe_mode.json"))
    monkeypatch.setattr(probe_mode, "_sleep", lambda s: None)
    monkeypatch.setattr(probe_mode, "_get", boom)
    monkeypatch.setattr(probe_mode, "WAIT_SEC", 0.05)
    monkeypatch.setattr(probe_mode, "INTERVAL", 0)
    assert probe_mode.main() == 1
    data = json.loads((tmp_path / "probe_mode.json").read_text(encoding="utf-8"))
    assert data["ok"] is False
    assert "没在监听" in data["error"]


def test_rerun_when_already_in_read_is_not_an_error(monkeypatch, tmp_path):
    """重复点书库入口时第一次「切到 read」是空操作，不该报「没等到新守护进程」。"""
    d = FakeDaemon(mode="read", pid=6528)
    rc, data = run_with(d, monkeypatch, tmp_path)
    assert rc == 0
    assert data["ok"] is True
    assert data["steps"][1] == {"step": "post-read", "resp": {"mode": "read", "switched": False}}
    # read 没切 → info 切了 → read 切了
    posts = [c for c in d.calls if c[0] == "POST"]
    assert posts == [("POST", "read"), ("POST", "info"), ("POST", "read")]
    assert d.mode == "read"
    assert d.pid == 6530
