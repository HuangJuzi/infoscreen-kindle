"""设备 / 构建脚本的静态与 dry-run 自测（只在 PC 上运行，不接触设备）。"""
import os
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = sorted(
    p for p in ROOT.rglob("*.sh")
    if "downloads" not in p.parts and "build" not in p.parts
)

# device/entry/ 下的文件不走 infoscreen/，而是落到 userstore 根目录和书库
ENTRY_TARGETS = {
    "entry/entry.sh": ["documents/infoscreen.sh", "emergency.sh", "RUNME.sh"],
}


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
    # 触发页要反复用（验证流程十几次），unique_id 必须每次不同
    assert 'unique_id: "infoscreen-" + Date.now()' in html
    # 重定向目标目录必须由命令自己建，否则 shell 在重定向这一步就失败、命令不执行
    assert "mkdir -p /mnt/us/infoscreen/logs" in html
    assert "triggered.txt" in html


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


def test_deploy_copies_every_device_file(tmp_path):
    """把 deploy.sh 真跑进一个临时目录（不碰设备），device/ 下每个文件都要落地。

    漏拷一个文件在设备上就是「脚本不存在」，而这一步在 PC 上完全能测。
    device/entry/ 下的入口文件例外：它们必须落在 userstore 根目录和书库里，
    不在 infoscreen/ 下面（书库条目要能被 framework 扫到）。
    """
    usb = tmp_path / "usb"
    usb.mkdir()
    env = dict(os.environ)
    env["INFOSCREEN_USB"] = str(usb)
    r = subprocess.run(
        ["sh", str(ROOT / "tools" / "deploy.sh")], capture_output=True, text=True, env=env
    )
    assert r.returncode == 0, r.stdout + r.stderr

    dst = usb / "infoscreen"
    files = [
        p for p in sorted((ROOT / "device").rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    ]
    assert files
    for path in files:
        rel = path.relative_to(ROOT / "device")
        targets = ENTRY_TARGETS.get(str(rel))
        if targets is None:
            assert (dst / rel).exists(), rel
        else:
            for target in targets:
                assert (usb / target).exists(), target
    # .run_emergency 书库条目点一次弹一次「应用程序错误」，deploy 要把它清掉
    assert not (usb / "documents" / "infoscreen.run_emergency").exists()
    assert (dst / "data" / "logs").is_dir()
    assert (dst / "logs").is_dir()
    assert (dst / "push").is_dir()


def test_dispatch_runs_multiple_actions_in_order(tmp_path):
    """next-action 里写多个动作时要按顺序全跑完。

    每触发一次都要人工插拔一次 USB，所以能一次跑完的验证项必须能串起来。
    """
    base = tmp_path / "infoscreen"
    (base / "data").mkdir(parents=True)
    (base / "data" / "next-action").write_text("probe-env probe-fbink\n", encoding="utf-8")

    env = dict(os.environ)
    env["INFOSCREEN_BASE"] = str(base)
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh"), "--dry-run"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[0] == "# dry-run"
    assert r.stdout.index("action=probe-env") < r.stdout.index("action=probe-fbink")
    assert "bin/probe-env.sh" in r.stdout and "bin/probe-fbink.sh" in r.stdout


def test_dispatch_rejects_unknown_action(tmp_path):
    base = tmp_path / "infoscreen"
    (base / "data").mkdir(parents=True)
    (base / "data" / "next-action").write_text("rm-rf-everything\n", encoding="utf-8")

    env = dict(os.environ)
    env["INFOSCREEN_BASE"] = str(base)
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh"), "--dry-run"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode != 0
    assert "未知动作" in r.stderr


def test_entry_script_escalates_and_detaches():
    """入口脚本的两个硬要求：提权到 root、脱离会话后台运行。

    少了提权：挂载/chroot/停 framework 全部失败。
    少了 setsid：启动器卸载应用时 kill -9 子进程，活儿干到一半就被杀。
    """
    text = (ROOT / "device" / "entry" / "entry.sh").read_text(encoding="utf-8")
    assert "/var/local/kmc/bin/su" in text
    assert "setsid" in text
    assert "dispatch.sh" in text
    assert "# Name:" in text  # sh_integration 用它当书库里的显示名


def _fake_dispatch_base(tmp_path):
    base = tmp_path / "infoscreen"
    (base / "data").mkdir(parents=True)
    (base / "bin").mkdir(parents=True)
    (base / "bin" / "probe-env.sh").write_text("#!/bin/sh\necho ran-env\n", encoding="utf-8")
    (base / "bin" / "probe-fbink.sh").write_text("#!/bin/sh\necho ran-fbink\n", encoding="utf-8")
    return base


def test_dispatch_consumes_action_before_running(tmp_path):
    """动作执行前就从 next-action 划掉：入口被重复拉起时不能重跑同一个动作。"""
    base = _fake_dispatch_base(tmp_path)
    (base / "data" / "next-action").write_text("probe-env\n", encoding="utf-8")
    env = dict(os.environ)
    env["INFOSCREEN_BASE"] = str(base)

    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ran-env" in r.stdout
    assert (base / "data" / "next-action").read_text(encoding="utf-8").strip() == ""

    # 再触发一次：什么都不做
    r2 = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "ran-env" not in r2.stdout


def test_upstart_conf_uses_verified_trigger():
    """开机自启的触发事件和脚本内容。

    startup 太早（framework 之后还会被拉起）；started framework 时 KPPMainApp 还在初始化，
    停 framework 会把它打崩（SEGV）；framework_ready 时书库已加载完，停 framework 是干净的。
    脚本里不能写死 /sbin/stop：要按 data/mode 判断，并且 info 模式下先停 framework 再启动循环。
    """
    text = (ROOT / "device" / "upstart" / "infoscreen.conf").read_text(encoding="utf-8")
    assert "start on framework_ready" in text
    assert "infoscreen.sh start" in text
    assert "data/mode" in text
    assert "framework_stop" in text
    assert "framework.lib" in text
    # 不能 exec 常驻的 loop：否则作业一直 running，下次 framework_ready 被 upstart 跳过
    assert "exec /bin/sh" not in text


def test_local_ip_prefers_wlan0():
    """chroot 里没有外网路由时 UDP connect 会失败；先问 wlan0，不能退成 127.0.0.1。"""
    sys.path.insert(0, str(ROOT / "device" / "app"))
    import main  # noqa: E402

    orig = main.iface_ip
    try:
        main.iface_ip = lambda name: "172.29.243.170" if name == "wlan0" else None
        assert main.local_ip() == "172.29.243.170"
        main.iface_ip = lambda name: None
        # 没 wlan0 时退到 UDP connect，再不行才是 127.0.0.1；PC 上至少不能抛异常
        ip = main.local_ip()
        assert isinstance(ip, str) and ip
    finally:
        main.iface_ip = orig


def test_dispatch_puts_failed_action_back(tmp_path):
    """失败的动作放回 next-action，下次触发从它重试，后面的动作不丢。"""
    base = _fake_dispatch_base(tmp_path)
    (base / "bin" / "probe-env.sh").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (base / "data" / "next-action").write_text("probe-env probe-fbink\n", encoding="utf-8")
    env = dict(os.environ)
    env["INFOSCREEN_BASE"] = str(base)

    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode != 0
    assert "ran-fbink" not in r.stdout
    assert (base / "data" / "next-action").read_text(encoding="utf-8").split() == ["probe-env", "probe-fbink"]


def test_framework_stop_waits_for_library_launcher(tmp_path):
    """书库入口触发时，stop framework 必须等 sh_integration 启动器退场。

    实测 13:44:41 / 14:18:33：从书库点「信息屏」后 1 秒内停 framework，
    KPPMainApp 还在 PAUSED（启动器在前台），shutdown 里 SIGABRT，弹「应用程序错误」。
    framework_stop 在调用 stop 之前要轮询 ps，等 [s]h_integration 消失后再 settle。
    """
    lib = (ROOT / "device" / "bin" / "framework.lib").read_text(encoding="utf-8")
    assert "[s]h_integration_launcher" in lib
    assert "wait_framework_stop_safe" in lib
    stop_fn = lib[lib.index("framework_stop()"):]
    stop_fn = stop_fn[: stop_fn.index("framework_start()")]
    assert "wait_framework_stop_safe" in stop_fn

    # 行为：启动器一开始在，1 秒后消失，stop 必须发生在它消失之后
    log = tmp_path / "calls.log"
    fake_ps = tmp_path / "ps"
    # 第一次 ps 看到启动器，之后看不到
    fake_ps.write_text(
        "#!/bin/sh\n"
        f"if [ ! -f {tmp_path}/seen ]; then touch {tmp_path}/seen; echo '/var/local/kmc/bin/sh_integration_launcher'; exit 0; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_ps.chmod(0o755)
    fake_stop = tmp_path / "stop"
    fake_stop.write_text(f"#!/bin/sh\necho stopped >> {log}\n", encoding="utf-8")
    fake_stop.chmod(0o755)
    env = dict(os.environ)
    env.update({
        "PATH": f"{tmp_path}:{env['PATH']}",
        "FRAMEWORK_STOP_WAIT": "5",
        "FRAMEWORK_STOP_SETTLE": "0",
        "INFOSCREEN_STOP_BIN": str(fake_stop),
        "INFOSCREEN_START_BIN": "/bin/true",
    })
    r = subprocess.run(
        ["sh", "-c", f". {ROOT}/device/bin/framework.lib; framework_stop"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert log.read_text(encoding="utf-8").strip() == "stopped"
    # 启动器在的时候绝不能调 stop
    assert not r.stderr.startswith("stopped")


def test_framework_stop_tolerates_already_stopped(tmp_path):
    """upstart 已经停过 framework 时，loop 再停会得到 Unknown instance，不应报错。"""
    fake_stop = tmp_path / "stop"
    fake_stop.write_text("#!/bin/sh\necho 'stop: Unknown instance: ' >&2\nexit 1\n", encoding="utf-8")
    fake_stop.chmod(0o755)
    env = dict(os.environ)
    env.update({
        "FRAMEWORK_STOP_WAIT": "0",
        "FRAMEWORK_STOP_SETTLE": "0",
        "INFOSCREEN_STOP_BIN": str(fake_stop),
        "INFOSCREEN_START_BIN": "/bin/true",
    })
    r = subprocess.run(
        ["sh", "-c", f". {ROOT}/device/bin/framework.lib; framework_stop"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0
    assert "stop 失败" not in r.stderr
    assert "本来就没在运行" in r.stdout


# ---- USB 拔插恢复：/mnt/us 重新挂载后旧进程/旧挂载必须清干净 ----

def _fake_infoscreen_base(tmp_path):
    base = tmp_path / "infoscreen"
    (base / "bin").mkdir(parents=True)
    (base / "data").mkdir()
    (base / "logs").mkdir()
    (base / "run").mkdir()
    (base / "data" / "mode").write_text("info\n", encoding="utf-8")
    (base / "bin" / "framework.lib").write_text(
        (ROOT / "device" / "bin" / "framework.lib").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    calls = tmp_path / "calls.log"
    for name in ("umount-rootfs.sh", "mount-rootfs.sh"):
        p = base / "bin" / name
        p.write_text(f"#!/bin/sh\necho {name} >> {calls}\n", encoding="utf-8")
    daemon_started = tmp_path / "daemon.log"
    (base / "bin" / "chroot-run.sh").write_text(
        f"#!/bin/sh\necho daemon-start >> {daemon_started}\nexec sleep 30\n",
        encoding="utf-8",
    )
    # loop 会按 $BASE/bin/infoscreen.sh 重新拉起自己，所以测试里也把它拷进去
    (base / "bin" / "infoscreen.sh").write_text(
        (ROOT / "device" / "bin" / "infoscreen.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    # loop 用探针文件检查 rootfs 里的 bind 挂载是否还指向当前 /mnt/us；用符号链接模拟 bind
    (base / "alpine.img").write_text("", encoding="utf-8")
    (base / "rootfs" / "host" / "mnt").mkdir(parents=True)
    (base / "rootfs" / "host" / "mnt" / "us").symlink_to(tmp_path)
    (tmp_path / "mounts").write_text(f"dev {base}/rootfs ext3 rw 0 0\n", encoding="utf-8")
    return base, calls, daemon_started


def test_loop_remounts_when_usb_replug_changes_superblock(tmp_path):
    """USB 拔出再插入后 /mnt/us 换了 superblock；framework 已停、不会再触发 framework_ready，
    循环自己要发现 bind 挂载失效并重挂，然后才起守护进程。"""
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    # 先把 /mnt/us 挪走（模拟 USB 插着时 /mnt/us 卸载）
    usb_img = tmp_path / "infoscreen" / "alpine.img"
    usb_img.unlink()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ps").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {"PATH": f"{fake_bin}:{os.environ['PATH']}"})
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert _wait_for(lambda: (base / "run" / "infoscreen.pid").exists())
        # /mnt/us 不在时绝不能起守护进程，而且要反复尝试重挂
        import time
        time.sleep(1.5)
        assert not daemon_started.exists()
        assert calls.read_text().splitlines().count("mount-rootfs.sh") >= 2
        # USB 拔出后 /mnt/us 回来了
        usb_img.write_text("", encoding="utf-8")
        assert _wait_for(daemon_started.exists, timeout=10), calls.read_text()
    finally:
        subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )


def test_loop_kills_daemon_when_usb_plugged_and_restarts_after_unplug(tmp_path):
    """守护进程跑着的时候 USB 插上：/mnt/us 卸载、旧挂载失效，守护进程必须被停掉，
    拔掉 USB 重挂后再重新起一个（旧守护进程卡在失效挂载上，写不进也刷不了屏）。"""
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ps").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {"PATH": f"{fake_bin}:{os.environ['PATH']}"})
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert _wait_for(daemon_started.exists)
        assert _wait_for(lambda: (base / "run" / "daemon.pid").exists())
        first_daemon = int((base / "run" / "daemon.pid").read_text().strip())
        before = calls.read_text().splitlines().count("mount-rootfs.sh")

        # USB 插上：/mnt/us 卸载（alpine.img 不可见）
        (base / "alpine.img").unlink()
        assert _wait_for(lambda: not _alive(first_daemon), timeout=10)
        assert _wait_for(lambda: not (base / "run" / "daemon.pid").exists())

        # USB 拔掉：/mnt/us 回来，循环重挂并重新起守护进程
        (base / "alpine.img").write_text("", encoding="utf-8")
        assert _wait_for(lambda: (base / "run" / "daemon.pid").exists(), timeout=10)
        second_daemon = int((base / "run" / "daemon.pid").read_text().strip())
        assert second_daemon != first_daemon
        assert calls.read_text().splitlines().count("mount-rootfs.sh") > before
    finally:
        subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )


def _wait_for(pred, timeout=5.0):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.1)
    return False


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _start_env(base, tmp_path, extra=None):
    env = dict(os.environ)
    env.update({
        "INFOSCREEN_BASE": str(base),
        "INFOSCREEN_UPSTART_DIR": str(tmp_path / "no-upstart"),
        "INFOSCREEN_USB_ROOT": str(tmp_path),
        "INFOSCREEN_MOUNTS": str(tmp_path / "mounts"),
        "INFOSCREEN_STOP_BIN": "/bin/true",
        "INFOSCREEN_START_BIN": "/bin/true",
        "FRAMEWORK_STOP_WAIT": "0",
        "FRAMEWORK_STOP_SETTLE": "0",
    })
    if extra:
        env.update(extra)
    return env


def test_infoscreen_start_restarts_stale_loop(tmp_path):
    """USB 拔插后旧 loop 进程还活着（pidfile 有效），start 不能只看到「已在运行」就返回。

    旧 loop 继承的 /mnt/us 挂载和日志 fd 都指向旧挂载，必须停掉旧 loop/守护进程、
    重卸重挂 rootfs，再起新循环，否则 framework 被停而屏幕全白。
    """
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    stale = subprocess.Popen(["sleep", "60"])
    stale_daemon = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", "/app/main.py"]
    )
    (fake_bin / "ps").write_text(
        f"#!/bin/sh\necho '{stale_daemon.pid} python3 /app/main.py --mode info'\n",
        encoding="utf-8",
    )
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {"PATH": f"{fake_bin}:{os.environ['PATH']}"})
    (base / "run" / "infoscreen.pid").write_text(f"{stale.pid}\n", encoding="utf-8")
    new_loop_pid = None
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr

        def new_loop_up():
            try:
                pid = int((base / "run" / "infoscreen.pid").read_text().strip())
            except (OSError, ValueError):
                return False
            return pid != stale.pid and _alive(pid)

        assert _wait_for(new_loop_up), r.stdout + r.stderr
        new_loop_pid = int((base / "run" / "infoscreen.pid").read_text().strip())
        assert _wait_for(daemon_started.exists)
        assert _wait_for(lambda: stale.poll() is not None)
        assert _wait_for(lambda: stale_daemon.poll() is not None)
        assert calls.read_text().splitlines() == ["umount-rootfs.sh", "mount-rootfs.sh"]
        assert _wait_for(lambda: (base / "run" / "daemon.pid").exists())
        daemon_pid = int((base / "run" / "daemon.pid").read_text().strip())

        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert _wait_for(lambda: not _alive(new_loop_pid))
        assert _wait_for(lambda: not _alive(daemon_pid))
        assert not (base / "run" / "infoscreen.pid").exists()
        assert not (base / "run" / "daemon.pid").exists()
    finally:
        for p in (stale, stale_daemon):
            if _alive(p.pid):
                p.kill()
        if new_loop_pid and _alive(new_loop_pid):
            os.kill(new_loop_pid, 9)


def test_infoscreen_start_dry_run_cleans_before_mounting(tmp_path):
    base, calls, _ = _fake_infoscreen_base(tmp_path)
    stale = subprocess.Popen(["sleep", "60"])
    try:
        (base / "run" / "infoscreen.pid").write_text(f"{stale.pid}\n", encoding="utf-8")
        env = dict(os.environ)
        env["INFOSCREEN_BASE"] = str(base)
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start", "--dry-run"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        out = r.stdout
        assert out.splitlines()[0] == "# dry-run"
        assert f"# dry-run: kill {stale.pid}" in out
        assert out.index("umount-rootfs.sh") < out.index("mount-rootfs.sh") < out.index("infoscreen.sh supervise")
    finally:
        stale.kill()


def test_umount_rootfs_tolerates_failures_with_lazy_fallback(tmp_path):
    """USB 拔插后旧挂载可能卸不掉（设备忙），单个失败不能让整个脚本中止。"""
    base = tmp_path / "infoscreen"
    mnt = base / "rootfs"
    mounts = [
        f"{mnt}/etc/resolv.conf", f"{mnt}/app", f"{mnt}/data",
        f"{mnt}/host/mnt/us", f"{mnt}/host", f"{mnt}/tmp", f"{mnt}/dev",
        f"{mnt}/sys", f"{mnt}/proc", str(mnt),
    ]
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text("".join(f"dev {m} ext3 rw 0 0\n" for m in mounts), encoding="utf-8")
    log = tmp_path / "umount.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "umount").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = -l ]; then echo lazy $2 >> {log}; exit 0; fi\n'
        f'case "$1" in */app) echo fail $1 >> {log}; exit 1 ;; esac\n'
        f"echo normal $1 >> {log}\n",
        encoding="utf-8",
    )
    (fake_bin / "umount").chmod(0o755)
    env = dict(os.environ)
    env.update({
        "INFOSCREEN_BASE": str(base),
        "INFOSCREEN_MOUNTS": str(mounts_file),
        "PATH": f"{fake_bin}:{env['PATH']}",
    })
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "umount-rootfs.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[umount] ok" in r.stdout
    lines = log.read_text().splitlines()
    assert f"fail {mnt}/app" in lines
    assert f"lazy {mnt}/app" in lines
    assert f"normal {mnt}/data" in lines
    assert f"normal {mnt}" in lines


def test_umount_rootfs_detaches_image_loop_device(tmp_path):
    """USB 拔插后要释放镜像占的 loop 设备，否则十几次后 loop 耗尽。"""
    base = tmp_path / "infoscreen"
    base.mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text("", encoding="utf-8")
    log = tmp_path / "losetup.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "losetup").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = -a ]; then\n'
        f'  echo "/dev/loop1: [2049]:1234 ({base}/alpine.img)"\n'
        f'  echo "/dev/loop0: [2049]:99 (/mnt/us/system/base-us.img)"\n'
        f"  exit 0\n"
        f"fi\n"
        f'echo "$*" >> {log}\n',
        encoding="utf-8",
    )
    (fake_bin / "losetup").chmod(0o755)
    env = dict(os.environ)
    env.update({
        "INFOSCREEN_BASE": str(base),
        "INFOSCREEN_MOUNTS": str(mounts_file),
        "PATH": f"{fake_bin}:{env['PATH']}",
    })
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "umount-rootfs.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert log.read_text().splitlines() == ["-d /dev/loop1"]


def test_mount_rootfs_rebinds_stale_bind_mounts(tmp_path):
    """USB 拔插后 /mnt/us 换了 superblock，旧 bind 挂载 st_dev 对不上，要卸掉重挂。"""
    base = tmp_path / "infoscreen"
    mnt = base / "rootfs"
    (base / "data").mkdir(parents=True)
    (base / "app").mkdir()
    mnt.mkdir()
    mounts = [
        str(mnt), f"{mnt}/proc", f"{mnt}/sys", f"{mnt}/dev", f"{mnt}/tmp",
        f"{mnt}/host", f"{mnt}/host/mnt/us", f"{mnt}/data", f"{mnt}/app",
    ]
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text("".join(f"dev {m} ext3 rw 0 0\n" for m in mounts), encoding="utf-8")
    log = tmp_path / "ops.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "mount").write_text(f"#!/bin/sh\necho mount $* >> {log}\n", encoding="utf-8")
    (fake_bin / "umount").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = -l ]; then echo "umount $*" >> {log}; '
        f'grep -v " $2 " {mounts_file} > {mounts_file}.tmp; mv {mounts_file}.tmp {mounts_file}; exit 0; fi\n'
        f"echo umount $* >> {log}\n",
        encoding="utf-8",
    )
    (fake_bin / "stat").write_text(
        "#!/bin/sh\n"
        'for a in "$@"; do p=$a; done\n'
        f'case "$p" in {mnt}/data) echo 10:1 ;; {base}/data) echo 20:1 ;; *) echo 1:1 ;; esac\n',
        encoding="utf-8",
    )
    for f in ("mount", "umount", "stat"):
        (fake_bin / f).chmod(0o755)
    env = dict(os.environ)
    env.update({
        "INFOSCREEN_BASE": str(base),
        "INFOSCREEN_MOUNTS": str(mounts_file),
        "PATH": f"{fake_bin}:{env['PATH']}",
    })
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "mount-rootfs.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    ops = log.read_text().splitlines()
    assert f"umount -l {mnt}/data" in ops
    assert f"mount --bind {base}/data {mnt}/data" in ops
    assert f"mount --bind /proc {mnt}/proc" not in ops


def test_install_autostart_honors_upstart_dir(tmp_path):
    base = tmp_path / "infoscreen"
    (base / "upstart").mkdir(parents=True)
    (base / "upstart" / "infoscreen.conf").write_text("conf\n", encoding="utf-8")
    upstart_dir = tmp_path / "etc-upstart"
    upstart_dir.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "mntroot").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "mntroot").chmod(0o755)
    env = dict(os.environ)
    env.update({
        "INFOSCREEN_BASE": str(base),
        "INFOSCREEN_UPSTART_DIR": str(upstart_dir),
        "PATH": f"{fake_bin}:{env['PATH']}",
    })
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "install-autostart.sh"), "install"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert (upstart_dir / "infoscreen.conf").read_text() == "conf\n"


def test_infoscreen_start_syncs_changed_upstart_conf(tmp_path):
    """设备上装的还是旧版 upstart 配置时，start 顺手同步成仓库版本并跑掉排队动作。"""
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    (base / "upstart").mkdir()
    new_conf = "# new conf\n"
    (base / "upstart" / "infoscreen.conf").write_text(new_conf, encoding="utf-8")
    upstart_dir = tmp_path / "etc-upstart"
    upstart_dir.mkdir()
    (upstart_dir / "infoscreen.conf").write_text("# old conf\n", encoding="utf-8")
    for name in ("install-autostart.sh", "dispatch.sh"):
        (base / "bin" / name).write_text(
            (ROOT / "device" / "bin" / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    (base / "data" / "next-action").write_text("probe-env\n", encoding="utf-8")
    (base / "bin" / "probe-env.sh").write_text(
        f"#!/bin/sh\necho ran-probe >> {tmp_path}/probe.log\n", encoding="utf-8"
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "mntroot").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "mntroot").chmod(0o755)
    (fake_bin / "ps").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {
        "INFOSCREEN_UPSTART_DIR": str(upstart_dir),
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
    })
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert (upstart_dir / "infoscreen.conf").read_text() == new_conf
        assert (tmp_path / "probe.log").read_text().strip() == "ran-probe"
        assert (base / "data" / "next-action").read_text().strip() == ""
        assert _wait_for(daemon_started.exists)
    finally:
        subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )


def test_dispatch_lock_prevents_concurrent_run(tmp_path):
    """开机时 emergency.sh 和 upstart 的 start 会同时跑 dispatch，必须加锁避免互相覆盖队列。"""
    base = _fake_dispatch_base(tmp_path)
    (base / "run").mkdir()
    (base / "run" / "dispatch.lock").mkdir()
    holder = subprocess.Popen(["sleep", "60"])
    try:
        (base / "run" / "dispatch.lock" / "pid").write_text(f"{holder.pid}\n", encoding="utf-8")
        (base / "data" / "next-action").write_text("probe-env\n", encoding="utf-8")
        env = dict(os.environ)
        env["INFOSCREEN_BASE"] = str(base)
        r = subprocess.run(
            ["sh", str(ROOT / "device" / "bin" / "dispatch.sh")],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "已有 dispatch 在运行" in r.stdout
        assert "ran-env" not in r.stdout
        assert (base / "data" / "next-action").read_text().strip() == "probe-env"
    finally:
        holder.kill()


def test_dispatch_clears_stale_lock(tmp_path):
    """持锁进程已经死了（断电等），锁要能自动清掉。"""
    base = _fake_dispatch_base(tmp_path)
    (base / "run" / "dispatch.lock").mkdir(parents=True)
    (base / "run" / "dispatch.lock" / "pid").write_text("999999\n", encoding="utf-8")
    (base / "data" / "next-action").write_text("probe-env\n", encoding="utf-8")
    env = dict(os.environ)
    env["INFOSCREEN_BASE"] = str(base)
    r = subprocess.run(
        ["sh", str(ROOT / "device" / "bin" / "dispatch.sh")],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ran-env" in r.stdout
    assert not (base / "run" / "dispatch.lock").exists()


def test_infoscreen_start_continues_when_pending_action_fails(tmp_path):
    """排队的动作失败（比如 diag 里缺工具）不能挡住循环启动，否则就是白屏。"""
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    (base / "bin" / "dispatch.sh").write_text(
        (ROOT / "device" / "bin" / "dispatch.sh").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (base / "bin" / "probe-env.sh").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (base / "data" / "next-action").write_text("probe-env\n", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ps").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {"PATH": f"{fake_bin}:{os.environ['PATH']}"})
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert _wait_for(daemon_started.exists)
    finally:
        subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )


def test_supervise_restarts_loop_after_it_dies(tmp_path):
    """loop 万一被意外杀掉（USB 插拔时最怕这个），看门狗 2 秒后重新拉起。"""
    base, calls, daemon_started = _fake_infoscreen_base(tmp_path)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ps").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake_bin / "ps").chmod(0o755)
    env = _start_env(base, tmp_path, {"PATH": f"{fake_bin}:{os.environ['PATH']}"})
    try:
        r = subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "start"],
            capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert _wait_for(lambda: (base / "run" / "supervisor.pid").exists())
        assert _wait_for(lambda: (base / "run" / "infoscreen.pid").exists())
        first_loop = int((base / "run" / "infoscreen.pid").read_text().strip())
        os.kill(first_loop, 9)
        assert _wait_for(
            lambda: (base / "run" / "infoscreen.pid").exists()
            and int((base / "run" / "infoscreen.pid").read_text().strip()) != first_loop,
            timeout=10,
        )
        # 新 loop 也把守护进程起起来了
        assert _wait_for(daemon_started.exists, timeout=10)
    finally:
        subprocess.run(
            ["sh", str(base / "bin" / "infoscreen.sh"), "stop"],
            capture_output=True, text=True, env=env,
        )
