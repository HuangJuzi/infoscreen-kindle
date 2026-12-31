"""模式切换协议的纯逻辑部分（PC 上可测）。

- 模式只有两种：info（信息屏）/ read（看书）。
- /data/mode 是单行纯文本，包装脚本和守护进程都读它。
- 守护进程切模式时以退出码 42 退出，包装脚本据此翻转模式。
"""
import os

MODE_INFO = "info"
MODE_READ = "read"
EXIT_SWITCH = 42


def valid(mode):
    return mode in (MODE_INFO, MODE_READ)


def other(mode):
    return MODE_READ if mode == MODE_INFO else MODE_INFO


def read_mode(path, default=MODE_INFO):
    try:
        with open(path) as fh:
            value = fh.read().strip()
    except OSError:
        return default
    return value if valid(value) else default


def write_mode(path, mode):
    """原子写：先写临时文件，fsync，再 os.replace。"""
    if not valid(mode):
        raise ValueError("未知模式：%r" % (mode,))
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(mode + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
