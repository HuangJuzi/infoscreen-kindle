"""在 chroot 里通过宿主 loader 调用设备上的 fbink 1.25.0。

只封装本项目用到的动作：清屏、写图（可只写帧缓冲）、区域刷新。

fbink 的规矩（照做，别自己发明）：
- `-g` 的子选项是一整个逗号分隔字符串，路径里不能有逗号。
- `-s`（刷新）优先于 `-g`（画图），所以「先写帧缓冲再刷新」必须分两次调用。
- `-k`（清屏）优先于一切，且必须放在短选项组的最后（`-fk`）。
- `-s` 的矩形必须完全落在屏幕内，否则 ioctl 失败。
"""
import os
import subprocess

LOADER = os.environ.get("INFOSCREEN_FBINK_LOADER", "/host/lib/ld-linux.so.3")
LIBRARY_PATH = os.environ.get("INFOSCREEN_FBINK_LIBPATH", "/host/lib:/host/usr/lib")
FBINK = os.environ.get("INFOSCREEN_FBINK_BIN", "/host/mnt/us/libkh/bin/fbink")

WIDTH = 1072
HEIGHT = 1448


def argv(args):
    """拼出完整命令行（list）。args 是 fbink 自己的参数。"""
    return [LOADER, "--library-path", LIBRARY_PATH, FBINK] + list(args)


def clear_args(flash=False):
    """清屏。flash=True 时先闪一下再清（`-fk`，-k 必须在最后）。"""
    return ["-fk"] if flash else ["-k"]


def image_args(path, x=0, y=0, norefresh=False):
    """画图。norefresh=True 时只写帧缓冲（配合后续 -s 区域刷新）。"""
    args = []
    if norefresh:
        args.append("-b")
    args += ["-g", "file=%s,x=%d,y=%d" % (path, x, y)]
    return args


def refresh_args(top, left, width, height, waveform="DU"):
    """刷新一个矩形区域。waveform: A2 | DU | GL16 | GC16 | AUTO。"""
    return [
        "-s",
        "top=%d,left=%d,width=%d,height=%d" % (top, left, width, height),
        "-W",
        waveform,
    ]


def run(args, timeout=60):
    """执行一次 fbink，返回 (returncode, stdout, stderr)。"""
    proc = subprocess.run(argv(args), capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout, proc.stderr
