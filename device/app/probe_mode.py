"""验证项 6 / 7：包装循环存活 + 退出码 42 的模式切换协议。

在 chroot 里跑，走本机 HTTP（127.0.0.1:8080）与守护进程对话：
1. 读一次 /healthz 记下 pid 和 mode；
2. POST /mode {"mode":"read"} → 等 pid 变化且 mode=read（守护进程 os._exit(42)，
   宿主侧 infoscreen.sh 翻转 framework 状态并重启）；
3. POST /mode {"mode":"info"} → 再等一次 pid 变化且 mode=info；
4. 最后切回 read，把 Kindle 界面留在前台。

结果写 /data/logs/probe_mode.json。
"""
import json
import os
import time
import urllib.error
import urllib.request

BASE = os.environ.get("INFOSCREEN_BASE_URL", "http://127.0.0.1:8080")
LOG = os.environ.get("INFOSCREEN_PROBE_MODE_LOG", "/data/logs/probe_mode.json")
RENDER_LOG = "/data/logs/render.log"
WAIT_SEC = 40
SETTLE_SEC = 5
INTERVAL = 0.5

_sleep = time.sleep  # 测试里替换成空函数，免得真等


def _get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_mode(mode):
    data = json.dumps({"mode": mode}).encode("utf-8")
    req = urllib.request.Request(
        BASE + "/mode", data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _wait(pred, timeout=None):
    if timeout is None:
        timeout = WAIT_SEC
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            h = _get("/healthz")
        except (urllib.error.URLError, OSError) as exc:
            last = {"error": "%s: %s" % (type(exc).__name__, exc)}
            _sleep(INTERVAL)
            continue
        last = h
        if pred(h):
            return h
        _sleep(INTERVAL)
    return last


def _recover(before_pid):
    """中途失败时尽量把模式切回 read，别把 Kindle 界面留在停 framework 的状态。"""
    try:
        _post_mode("read")
        return _wait(lambda x: x.get("mode") == "read" and x.get("pid") != before_pid)
    except (urllib.error.URLError, OSError) as exc:
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


def _switch(target, before):
    """POST 目标模式并等它生效；已经是目标模式（switched=False）时不等新 pid。

    这样 probe-mode 可以重复执行：重复点书库入口时第一次「切到 read」是空操作，
    不应该因为等不到新进程就报错。
    """
    post = _post_mode(target)
    if post.get("switched"):
        h = _wait(lambda x: x.get("mode") == target and x.get("pid") != before.get("pid"))
        ok = isinstance(h, dict) and h.get("mode") == target and h.get("pid") != before.get("pid")
    else:
        h = _wait(lambda x: x.get("mode") == target)
        ok = isinstance(h, dict) and h.get("mode") == target
    return post, h, ok


def main():
    steps = []
    result = {"steps": steps, "ok": False}

    # 包装循环刚起时 framework 还在停、守护进程还没监听，先等它起来
    before = _wait(lambda x: isinstance(x, dict) and x.get("pid") is not None)
    if not (isinstance(before, dict) and before.get("pid") is not None):
        result["error"] = "守护进程没在监听：%s" % (before,)
        _write(result)
        return 1
    steps.append({"step": "healthz-before", "resp": before})

    for target in ("read", "info"):
        try:
            post, h, ok = _switch(target, before)
        except (urllib.error.URLError, OSError) as exc:
            result["error"] = "POST /mode %s 失败：%s: %s" % (
                target, type(exc).__name__, exc
            )
            _write(result)
            return 1
        steps.append({"step": "post-" + target, "resp": post})
        steps.append({"step": "wait-" + target, "resp": h})
        if not ok:
            result["error"] = "切到 %s 后没等到新守护进程" % target
            if target == "info":
                result["recover"] = _recover(before.get("pid"))
            _write(result)
            return 1
        before = h
        # 给 framework 一点时间落稳：刚 start 完马上又 stop，/sbin/stop 可能撞上启动过程
        _sleep(SETTLE_SEC)

    # 回到 read：framework 启回来，Kindle 界面在前台
    try:
        post, final, _ok = _switch("read", before)
        steps.append({"step": "post-read-final", "resp": post})
    except (urllib.error.URLError, OSError) as exc:
        final = {"error": "%s: %s" % (type(exc).__name__, exc)}
    steps.append({"step": "wait-read-final", "resp": final})

    if os.path.isfile(RENDER_LOG):
        with open(RENDER_LOG) as fh:
            result["render_log_tail"] = fh.read().splitlines()[-10:]

    result["ok"] = isinstance(final, dict) and final.get("mode") == "read"
    _write(result)
    return 0 if result["ok"] else 1


def _write(result):
    if os.path.isdir(os.path.dirname(LOG)):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
