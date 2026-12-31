"""设备 / 构建脚本的静态与 dry-run 自测（只在 PC 上运行，不接触设备）。"""
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = sorted(
    p for p in ROOT.rglob("*.sh")
    if "downloads" not in p.parts and "build" not in p.parts
)


def test_scripts_found():
    assert SCRIPTS, "没有找到任何 shell 脚本"


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_shell_syntax(script):
    r = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_dry_run(script):
    r = subprocess.run(
        ["sh", str(script), "--dry-run"], capture_output=True, text=True, cwd=str(ROOT)
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[0] == "# dry-run"


def test_trigger_uses_native_bridge():
    html = (ROOT / "device" / "bootstrap" / "trigger.html").read_text(encoding="utf-8")
    assert 'nativeBridge.accessHasharrayProperty("com.lab126.transfer", "request_upload"' in html
    assert 'url: "http://127.0.0.1"' in html
    assert "/mnt/us/infoscreen/bootstrap/bootstrap.sh" in html
