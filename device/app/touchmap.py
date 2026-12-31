"""触摸坐标标定：四个角拟合仿射变换（纯 Python，PC 上可测）。

raw 坐标来自 /dev/input/event*，屏幕坐标是 1072x1448 的像素坐标。
仿射变换同时覆盖「交换轴 / 镜像 / 缩放 / 偏移」，不需要单独判断这几种情况。
"""
import json
import os

WIDTH = 1072
HEIGHT = 1448


def _solve3(m, v):
    """高斯消元解 3x3 方程组 m * x = v。"""
    a = [list(row) + [v[i]] for i, row in enumerate(m)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-9:
            raise ValueError("标定点共线，无法拟合")
        a[col], a[piv] = a[piv], a[col]
        for r in range(3):
            if r != col:
                factor = a[r][col] / a[col][col]
                for c in range(col, 4):
                    a[r][c] -= factor * a[col][c]
    return [a[i][3] / a[i][i] for i in range(3)]


def fit_affine(points):
    """points: [(raw_x, raw_y, screen_x, screen_y), ...]，至少 3 个。

    返回 [a, b, c, d, e, f]：
        screen_x = a*raw_x + b*raw_y + c
        screen_y = d*raw_x + e*raw_y + f
    """
    if len(points) < 3:
        raise ValueError("至少需要 3 个标定点")
    n = len(points)
    sxx = sum(p[0] * p[0] for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    syy = sum(p[1] * p[1] for p in points)
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    m = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]]
    vx = [
        sum(p[0] * p[2] for p in points),
        sum(p[1] * p[2] for p in points),
        sum(p[2] for p in points),
    ]
    vy = [
        sum(p[0] * p[3] for p in points),
        sum(p[1] * p[3] for p in points),
        sum(p[3] for p in points),
    ]
    a, b, c = _solve3(m, vx)
    d, e, f = _solve3(m, vy)
    return [a, b, c, d, e, f]


def apply_affine(coef, raw_x, raw_y):
    """raw 坐标 -> 屏幕像素坐标（越界时夹到屏幕内）。"""
    a, b, c, d, e, f = coef
    x = a * raw_x + b * raw_y + c
    y = d * raw_x + e * raw_y + f
    x = min(max(x, 0.0), WIDTH - 1.0)
    y = min(max(y, 0.0), HEIGHT - 1.0)
    return int(round(x)), int(round(y))


def load(path):
    with open(path) as fh:
        return json.load(fh)


def save(path, device, coef, points):
    """原子写标定文件。"""
    data = {
        "device": device,
        "affine": coef,
        "points": [list(p) for p in points],
        "width": WIDTH,
        "height": HEIGHT,
    }
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
