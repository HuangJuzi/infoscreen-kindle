"""device/app/probe_env.py 在 PC 上也能跑（缺依赖时只报 ok=false，不崩）。"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROBE = ROOT / "device" / "app" / "probe_env.py"


def run_probe():
    r = subprocess.run(
        [sys.executable, str(PROBE), "--json"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def test_probe_reports_python_and_pillow():
    data = run_probe()
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["python"]["ok"] is True
    assert checks["pil"]["ok"] is True
    assert checks["pil"]["detail"].startswith("Pillow ")


def test_probe_check_names_are_stable():
    data = run_probe()
    names = {c["name"] for c in data["checks"]}
    assert names == {
        "python",
        "pil",
        "cnlunar",
        "qrcode",
        "fbink",
        "data_writable",
        "app_dir",
        "tz",
    }


def test_probe_reports_failures_without_raising():
    data = run_probe()
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["fbink"]["ok"] is False  # PC 上没有 /host
    assert "FileNotFoundError" in checks["fbink"]["detail"] or checks["fbink"]["detail"] == "missing"
