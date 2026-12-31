"""设备 / 构建脚本的静态与 dry-run 自测（只在 PC 上运行，不接触设备）。"""
import pathlib
import re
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
    assert "/mnt/us/infoscreen/bin/dispatch.sh" in html


def test_script_app_references_exist():
    """脚本里写的 /app/xxx.py 必须真的存在于 device/app/。

    镜像里 /app 是平铺目录（PYTHONPATH=/app），没有 app 包，
    所以也不能用 `python3 -m app.main` 这种写法——那条路径在设备上必然 ModuleNotFoundError。
    """
    for script in SCRIPTS:
        text = script.read_text(encoding="utf-8")
        for name in sorted(set(re.findall(r"/app/([A-Za-z0-9_]+\.py)", text))):
            assert (ROOT / "device" / "app" / name).exists(), (script.name, name)
        assert "-m app." not in text, script.name
