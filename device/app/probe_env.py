"""chroot 环境自检：Python / Pillow / 纯 Python 依赖 / 关键路径。

用法：python3 probe_env.py [--json]
在 chroot 里跑时会把结果写到 /data/logs/probe_env.json。
"""
import argparse
import json
import os
import platform
import time

DATA_LOG = "/data/logs/probe_env.json"


def _pil():
    import PIL
    from PIL import Image

    img = Image.new("L", (4, 4), 0)
    return "Pillow %s, Image.new %dx%d" % (PIL.__version__, img.width, img.height)


def _cnlunar():
    import datetime

    import cnlunar

    lunar = cnlunar.Lunar(datetime.datetime(2026, 12, 31, 12, 0), godType="8char")
    return "cnlunar ok, 2026-12-31 -> %s %s%s %s" % (
        lunar.year8Char,
        lunar.lunarMonthCn,
        lunar.lunarDayCn,
        lunar.weekDayCn,
    )


def _qrcode():
    import qrcode

    img = qrcode.make("http://127.0.0.1:8080/")
    return "qrcode ok, %dx%d" % img.size


def _exists(path):
    # 路径不存在时抛 FileNotFoundError，让 _check 把它记成 ok=false；
    # 只返回字符串的话，_check 会误判成成功。
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    return "exists"


def _data_writable():
    path = "/data/.probe_write_test"
    with open(path, "w") as fh:
        fh.write("ok")
    os.remove(path)
    return "writable"


def _tz():
    return "%s %s" % (time.tzname[0], time.strftime("%Y-%m-%d %H:%M:%S"))


def _check(name, fn):
    try:
        return {"name": name, "ok": True, "detail": fn()}
    except Exception as exc:  # noqa: BLE001 - 自检脚本要报告而不是崩
        return {"name": name, "ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)}


def collect():
    checks = [
        _check("python", lambda: platform.python_version()),
        _check("pil", _pil),
        _check("cnlunar", _cnlunar),
        _check("qrcode", _qrcode),
        _check("fbink", lambda: _exists("/host/mnt/us/libkh/bin/fbink")),
        _check("data_writable", _data_writable),
        _check("app_dir", lambda: _exists("/app")),
        _check("tz", _tz),
    ]
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="只向 stdout 输出 JSON")
    args = parser.parse_args()
    data = collect()
    if os.path.isdir("/data/logs"):
        with open(DATA_LOG, "w") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        for c in data["checks"]:
            print("%-14s %-5s %s" % (c["name"], "ok" if c["ok"] else "FAIL", c["detail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
