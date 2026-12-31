"""device/app/touchmap.py：四点仿射标定（纯 Python，PC 上测）。"""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

from touchmap import WIDTH, HEIGHT, apply_affine, fit_affine  # noqa: E402


def test_identity():
    pts = [(0, 0, 0, 0), (100, 0, 100, 0), (0, 100, 0, 100), (100, 100, 100, 100)]
    coef = fit_affine(pts)
    assert apply_affine(coef, 50, 25) == (50, 25)


def test_swapped_axes():
    pts = [(0, 0, 0, 0), (0, 100, 100, 0), (100, 0, 0, 100), (100, 100, 100, 100)]
    coef = fit_affine(pts)
    assert apply_affine(coef, 0, 100) == (100, 0)
    assert apply_affine(coef, 100, 0) == (0, 100)


def test_mirrored_and_scaled():
    # raw 0..1023 x 0..767 -> screen 1071..0 x 0..1447
    pts = [(0, 0, 1071, 0), (1023, 0, 0, 0), (0, 767, 1071, 1447), (1023, 767, 0, 1447)]
    coef = fit_affine(pts)
    assert apply_affine(coef, 0, 0) == (1071, 0)
    assert apply_affine(coef, 1023, 767) == (0, 1447)


def test_clamps_out_of_screen():
    coef = fit_affine([(0, 0, 0, 0), (10, 0, 10, 0), (0, 10, 0, 10)])
    assert apply_affine(coef, -100, -100) == (0, 0)
    assert apply_affine(coef, 99999, 99999) == (WIDTH - 1, HEIGHT - 1)


def test_rejects_collinear_points():
    with pytest.raises(ValueError):
        fit_affine([(0, 0, 0, 0), (1, 1, 1, 1), (2, 2, 2, 2)])


def test_requires_three_points():
    with pytest.raises(ValueError):
        fit_affine([(0, 0, 0, 0), (1, 0, 1, 0)])
