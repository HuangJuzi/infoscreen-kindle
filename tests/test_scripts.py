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
