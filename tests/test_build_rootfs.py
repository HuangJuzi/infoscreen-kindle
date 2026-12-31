"""tools/build-rootfs.sh 的静态检查：版本与哈希必须固定，架构与包必须对。"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "tools" / "build-rootfs.sh").read_text(encoding="utf-8")


def test_pins_alpine_minirootfs():
    assert "alpine-minirootfs-3.21.10-armv7.tar.gz" in SCRIPT
    assert "ec4f55df5f302ddcb92ebeae5d72f5a9155c2c0046e5b1136e9be2f7005128fe" in SCRIPT


def test_pins_apk_tools_static():
    assert "apk-tools-static-2.14.15-r0.apk" in SCRIPT
    assert "d412e2041d2a3e296026ef036f82575f3b3f7020ac782ef34098787843a1c5e9" in SCRIPT


def test_pins_wheels():
    assert "cnlunar-0.2.5-py3-none-any.whl" in SCRIPT
    assert "053092c4733e16f8d447ffb9a0ff82823d49d0fa40fcd955fd5104ec09edab47" in SCRIPT
    assert "qrcode-8.2-py3-none-any.whl" in SCRIPT
    assert "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f" in SCRIPT


def test_installs_armv7_packages_without_scripts():
    assert "--arch armv7" in SCRIPT
    assert "--no-scripts" in SCRIPT
    for pkg in ("python3", "py3-pillow", "busybox", "ca-certificates", "tzdata"):
        assert re.search(r"\b%s\b" % re.escape(pkg), SCRIPT), pkg


def test_uses_both_repositories():
    assert "https://dl-cdn.alpinelinux.org/alpine/v3.21/main" in SCRIPT
    assert "https://dl-cdn.alpinelinux.org/alpine/v3.21/community" in SCRIPT


def test_workdir_is_not_on_windows_mount():
    assert "INFOSCREEN_BUILD_DIR" in SCRIPT
    assert "/mnt/b" not in SCRIPT
