"""device/app/modefile.py：模式文件的读写与翻转（PC 上测）。"""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import modefile  # noqa: E402


def test_other_flips():
    assert modefile.other("info") == "read"
    assert modefile.other("read") == "info"


def test_valid():
    assert modefile.valid("info") is True
    assert modefile.valid("read") is True
    assert modefile.valid("home") is False


def test_read_mode_default(tmp_path):
    assert modefile.read_mode(str(tmp_path / "missing")) == "info"


def test_read_mode_ignores_garbage(tmp_path):
    p = tmp_path / "mode"
    p.write_text("nonsense\n", encoding="utf-8")
    assert modefile.read_mode(str(p)) == "info"


def test_write_then_read(tmp_path):
    p = str(tmp_path / "mode")
    modefile.write_mode(p, "read")
    assert modefile.read_mode(p) == "read"
    assert (tmp_path / "mode").read_text(encoding="utf-8") == "read\n"


def test_write_rejects_unknown_mode(tmp_path):
    with pytest.raises(ValueError):
        modefile.write_mode(str(tmp_path / "mode"), "home")


def test_exit_code_is_42():
    assert modefile.EXIT_SWITCH == 42
