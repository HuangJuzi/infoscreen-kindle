"""device/app/fbink.py 的命令行拼装测试（PC 上跑，不执行 fbink）。"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

import fbink  # noqa: E402


def test_argv_uses_host_loader():
    assert fbink.argv(["-k"]) == [
        "/host/lib/ld-linux.so.3",
        "--library-path",
        "/host/lib:/host/usr/lib",
        "/host/mnt/us/libkh/bin/fbink",
        "-k",
    ]


def test_image_args_is_single_string():
    assert fbink.image_args("/data/frame.png", 0, 0) == [
        "-g",
        "file=/data/frame.png,x=0,y=0",
    ]


def test_image_args_norefresh():
    assert fbink.image_args("/data/crop.png", 56, 1000, norefresh=True) == [
        "-b",
        "-g",
        "file=/data/crop.png,x=56,y=1000",
    ]


def test_refresh_args():
    assert fbink.refresh_args(1000, 56, 960, 300, "DU") == [
        "-s",
        "top=1000,left=56,width=960,height=300",
        "-W",
        "DU",
    ]


def test_clear_args():
    assert fbink.clear_args() == ["-k"]
    assert fbink.clear_args(flash=True) == ["-fk"]


def test_screen_size():
    assert (fbink.WIDTH, fbink.HEIGHT) == (1072, 1448)
