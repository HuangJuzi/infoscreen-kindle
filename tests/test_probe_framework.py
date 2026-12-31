"""probe-framework.sh 的 dry-run 必须覆盖全部检查动作。"""
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "device" / "bin" / "probe-framework.sh"


def test_dry_run_covers_all_checks():
    r = subprocess.run(["sh", str(SCRIPT), "--dry-run"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    for needle in (
        "framework_stop",
        "framework_start",
        "223.5.5.5",
        "setsid",
        "survivor.txt",
        "/proc/bus/input/devices",
    ):
        assert needle in out, needle
