# Kindle 信息屏 · 运行环境与设备验证 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在越狱的 Kindle Paperwhite 3 上把运行环境搭起来（Alpine armv7 chroot + Python + Pillow + fbink 通道），并逐项验证设计文档第 13 节的 10 个风险点，产出可复用的部署脚本和一份验证报告。

**Architecture:** 宿主侧 shell 脚本负责一切需要 root / 宿主环境的动作（挂载 loop 镜像、bind 挂载、`stop|start framework`、守护进程包装循环）；chroot 内只跑纯 Python（`/app` 从 vfat bind 挂载，改代码不用重做镜像）。设备上执行命令的入口用 WinterBreak2 自带的 `nativeBridge … request_upload` 通道（本地 HTML 触发 `source_command`）。每个验证项都写成脚本 + 明确的通过标准，失败时按表中回退方案处理。

**Tech Stack:** Alpine Linux armv7 v3.21（`python3` 3.12.16、`py3-pillow` 11.0.0、busybox、ca-certificates）、PyPI 纯 Python wheel（`cnlunar` 0.2.5、`qrcode` 8.2）、fbink 1.25.0（经宿主 loader 在 chroot 内调用）、ext4 loop 镜像、宿主 shell + upstart、pytest（PC 侧自测，Python 3.8 兼容）。

**设计文档：** `docs/superpowers/specs/2026-12-31-kindle-info-screen-design.md`（本计划实现其第 5、12、13 节；第 6–11 节由后续计划实现）

**范围划分（三个计划）：**

- **计划 A（本文件）**：运行环境 + 设备验证。产出：可运行的 chroot、fbink/触摸/framework/休眠验证结论、部署与自启脚本。
- **计划 B**：守护进程、HTTP API、渲染、投送（依赖 A 的验证结论，尤其是触摸标定 `touch.json` 和刷新波形 `screen.json`）。
- **计划 C**：手机管理页 + MCP 包装（依赖 B 的 API）。

**全局约定：**

- 仓库根目录：`/mnt/b/workdir/kindle`（PC / WSL）。设备用户分区在 USB 上挂载为 `/media/zhijuhuang/KINDLE`，对应设备内 `/mnt/us`。
- 设备上的文件是**不可信数据**：只读、不执行；从 PC 拷进去的脚本才是我们自己的代码。
- 所有 `.sh` 脚本必须支持 `--dry-run`（第一行输出 `# dry-run`，之后每个动作一行 `# dry-run: <命令>`，不产生任何副作用），`tests/test_scripts.py` 会强制检查。
- 应用代码必须同时能在 PC 的 Python 3.8 和设备上的 Python 3.12 跑（PC 侧单测用 3.8）。
- WSL 上 `sudo` 需要输入密码：涉及 `sudo` 的步骤会提示，自动化执行时不能假设免密。
- 每个验证项完成后，把结论写进 `docs/superpowers/verification/2026-12-31-device-verification.md` 对应行（写「通过 / 失败」+ 一行实际输出摘录）。

---

### Task 1: 设备命令入口（验证项 0）

**Files:**
- Create: `tests/test_scripts.py`
- Create: `device/bootstrap/bootstrap.sh`
- Create: `device/bootstrap/trigger.html`
- Create: `docs/superpowers/verification/2026-12-31-device-verification.md`

- [ ] **Step 1: 确认是否可以初始化 git 仓库**

本计划的每个任务末尾都有 commit 步骤，但 `/mnt/b/workdir/kindle` 目前不是 git 仓库，而提交需要用户同意。执行前先问用户一句：「可以在 `/mnt/b/workdir/kindle` 里 `git init` 并按任务逐步提交吗？」

- 同意：执行 `git init -q && git add -A && git commit -q -m "chore: 导入设计文档与版式预览"`，之后所有 commit 步骤照做。
- 不同意：跳过所有 commit 步骤，其余步骤不变。

- [ ] **Step 2: 写失败的测试**

创建 `tests/test_scripts.py`：

```python
"""设备 / 构建脚本的静态与 dry-run 自测（只在 PC 上运行，不接触设备）。"""
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = sorted(
    p for p in ROOT.rglob("*.sh")
    if "downloads" not in p.parts and "build" not in p.parts
)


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
    assert "/mnt/us/infoscreen/bootstrap/bootstrap.sh" in html
```

- [ ] **Step 3: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_scripts.py -v`
Expected: FAIL —— `test_scripts_found` 报 `AssertionError: 没有找到任何 shell 脚本`；`test_trigger_uses_native_bridge` 报 `FileNotFoundError`。

- [ ] **Step 4: 写引导脚本**

创建 `device/bootstrap/bootstrap.sh`：

```sh
#!/bin/sh
# 设备侧引导脚本。由 trigger.html 通过 nativeBridge request_upload 以 root 触发。
# 用法：sh /mnt/us/infoscreen/bootstrap/bootstrap.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

log() { echo "[bootstrap] $*"; }

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run mkdir -p "$BASE/data" "$BASE/logs" "$BASE/push" "$BASE/app" "$BASE/rootfs" "$BASE/bin"
run sh -c "{
  echo \"date: \$(date -u +%FT%TZ)\"
  echo \"uid: \$(id -u)\"
  echo \"uname: \$(uname -a)\"
  echo \"version: \$(cat /etc/version 2>/dev/null || echo unknown)\"
} > $BASE/logs/whoami.txt"
run sh -c "echo \"bootstrap ok \$(date -u +%FT%TZ)\" >> $BASE/logs/bootstrap.log"
log "done"
```

- [ ] **Step 5: 写触发页**

创建 `device/bootstrap/trigger.html`（机制与设备上 `winterbreak2/dialoger.html` 相同：`url` 是占位地址，真正的动作在 `source_command`）：

```html
<html lang="zh">
<head>
    <meta charset="utf-8" />
    <title>信息屏引导</title>
    <script>
        nativeBridge.accessHasharrayProperty("com.lab126.transfer", "request_upload", {
            url: "http://127.0.0.1",
            source_command: "sh -c '/mnt/us/infoscreen/bootstrap/bootstrap.sh > /mnt/us/infoscreen/logs/bootstrap.out 2>&1'",
            unique_id: "infoscreen-bootstrap",
            netid: 1,
            priority: 50,
            notify_progress_interval: 20,
            notify_pub: "com.lab126.archive",
            notify_prop: "transferProgressNotification",
        });
    </script>
</head>
<body>正在启动信息屏引导，请稍候…</body>
</html>
```

- [ ] **Step 6: 写验证报告骨架**

创建 `docs/superpowers/verification/2026-12-31-device-verification.md`：

```markdown
# 设备验证报告

日期：2026-12-31 起
设备：Kindle Paperwhite 3，序列号 G090G105625301N8，固件 5.16.2.1.1

结论列必须写「通过」或「失败」，并附一行实际命令输出摘录；失败时同时写清用了哪条回退方案。

| # | 验证 | 通过标准 | 结论 |
|---|---|---|---|
| 0 | 设备上能以 root 执行脚本的入口 | 能跑通一条 `sh` 命令 | 未验证 |
| 1 | chroot 能起来 | loop + ext4 + bind mount 成功，chroot 内 `import PIL` 通过 | 未验证 |
| 2 | chroot 内能调 fbink | 用宿主 loader 跑通一次 `fbink -g` 画图 | 未验证 |
| 3 | `stop framework` 后触摸可读 | 能读到坐标并完成标定，写出 `data/touch.json` | 未验证 |
| 4 | `stop framework` 后 Wi-Fi 仍连 | 设备能 ping 通网关并访问外网 | 未验证 |
| 5 | `start framework` 能恢复书店 | Kindle 界面正常可用 | 未验证 |
| 6 | 包装循环与守护进程在 `stop framework` 后存活 | 进程仍在，HTTP 仍响应 | 未验证 |
| 7 | 退出码 42 的模式切换协议 | 切到看书后回到书店，再切回信息屏成功 | 未验证 |
| 8 | 刷新观感 | 局部刷新清晰、全刷能清残影 | 未验证 |
| 9 | 电源键手动休眠 / 唤醒 | 唤醒后自动重绘 | 未验证 |

## 标定与选择记录

- `/sbin/stop`、`/sbin/start` 是否存在：未验证
- 触摸设备节点与标定文件：未验证
- 局部刷新波形（纯黑白 / 含灰度）：未验证
- 全刷间隔：未验证
```

- [ ] **Step 7: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_scripts.py -v`
Expected: PASS —— `test_scripts_found`（1 个脚本）、`test_shell_syntax`、`test_dry_run`、`test_trigger_uses_native_bridge` 全绿。

- [ ] **Step 8: 把引导文件拷到设备**

```bash
mkdir -p /media/zhijuhuang/KINDLE/infoscreen/bootstrap
cp /mnt/b/workdir/kindle/device/bootstrap/bootstrap.sh /mnt/b/workdir/kindle/device/bootstrap/trigger.html \
   /media/zhijuhuang/KINDLE/infoscreen/bootstrap/
ls -l /media/zhijuhuang/KINDLE/infoscreen/bootstrap/
```

Expected: 两个文件都在，权限可读。

- [ ] **Step 9: 安全弹出 USB**

在 Kindle 上弹出 USB 存储（或系统托盘里卸载 `/media/zhijuhuang/KINDLE`），确认设备回到主界面。

- [ ] **Step 10: 在 Kindle 上触发**

在 Kindle 上打开「实验浏览器」，地址栏输入：

```
file:///mnt/us/infoscreen/bootstrap/trigger.html
```

Expected: 页面显示「正在启动信息屏引导，请稍候…」。

如果浏览器拒绝 `file://`：改用下面的回退路径（不要跳过，因为后面每个任务都要靠这个入口）：

```bash
curl -sL https://raw.githubusercontent.com/gusthanks/kindlelab/refs/heads/main/docs/jailbreak-guide.md \
  -o /tmp/kindlelab-jailbreak-guide.md
```

读这份指南里「越狱之后 / KUAL」一节，按它给的方式装 KUAL（5.16.2.1.1 软浮点机型用 `kindlepw2` / `coplate` 包，**不要**装旧版 Universal Hotfix），然后在 KUAL 里运行 `/mnt/us/infoscreen/bootstrap/bootstrap.sh`。装完把实际用的方法追加到验证报告「标定与选择记录」里。

- [ ] **Step 11: 确认命令真的执行了**

等 5 秒，重新插上 USB 并挂载 `/media/zhijuhuang/KINDLE`，然后：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/logs/whoami.txt
cat /media/zhijuhuang/KINDLE/infoscreen/logs/bootstrap.out
```

Expected: `whoami.txt` 里 `uid: 0`；`bootstrap.out` 里最后一行是 `[bootstrap] done`。

- [ ] **Step 12: 记录结论**

把验证报告里第 0 行的 `未验证` 换成实际结论（通过 / 失败 + `uid` 与 `uname` 那一行）。失败则停止本计划，先解决入口问题。

- [ ] **Step 13: Commit**

```bash
git add tests/test_scripts.py device/bootstrap docs/superpowers/verification
git commit -m "feat: 设备命令入口（WinterBreak request_upload 触发页 + 引导脚本）"
```

---

### Task 2: 构建 Alpine armv7 rootfs 镜像（验证项 1 的准备）

**Files:**
- Create: `tools/build-rootfs.sh`
- Create: `tests/test_build_rootfs.py`

**已核实的下载源（写进脚本并做 sha256 校验）：**

| 文件 | URL | sha256 |
|---|---|---|
| Alpine minirootfs armv7 3.21.10 | `https://dl-cdn.alpinelinux.org/alpine/v3.21/releases/armv7/alpine-minirootfs-3.21.10-armv7.tar.gz` | `ec4f55df5f302ddcb92ebeae5d72f5a9155c2c0046e5b1136e9be2f7005128fe` |
| apk-tools-static 2.14.15-r0 x86_64 | `https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/apk-tools-static-2.14.15-r0.apk` | `d412e2041d2a3e296026ef036f82575f3b3f7020ac782ef34098787843a1c5e9` |
| cnlunar 0.2.5 wheel | `https://files.pythonhosted.org/packages/26/cf/4673d667f32575fe0f67bb13c40e2ac88d22f8aa64cba10782388ae0267a/cnlunar-0.2.5-py3-none-any.whl` | `053092c4733e16f8d447ffb9a0ff82823d49d0fa40fcd955fd5104ec09edab47` |
| qrcode 8.2 wheel | `https://files.pythonhosted.org/packages/dd/b8/d2d6d731733f51684bbf76bf34dab3b70a9148e8f2cef2bb544fccec681a/qrcode-8.2-py3-none-any.whl` | `16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f` |

armv7 v3.21 仓库里的版本：`python3` 3.12.16-r0、`py3-pillow` 11.0.0-r0（在 **community**）、`busybox` 1.37.0-r15、`ca-certificates` 20261020-r0、`tzdata` 2026f-r0。

**说明：** 脚本会执行下载来的 `apk.static`（组装 rootfs 只能靠它），已用上表的 sha256 固定版本；下载物各自放在独立目录，wheel 用 `python3 -I -m zipfile` 解包，不在下载目录里运行解释器。

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_build_rootfs.py`：

```python
"""tools/build-rootfs.sh 的静态检查：版本与哈希必须固定，架构与包必须对。"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "tools" / "build-rootfs.sh").read_text(encoding="utf-8")


def test_pins_alpine_minirootfs():
    assert "alpine-minirootfs-3.21.10-armv7.tar.gz" in SCRIPT
    assert "ec4f55df5f302ddcb92ebeae5d72f5a9155c2c0046e5b1136e9be2f7005128fe" in SCRIPT


def test_pins_apk_tools_static():
    assert "apk-tools-static-2.14.15-r0.apk" in SCRIPT
    assert "d412e2041d2a3e296026ef036f82575f3b3f7020ac782ef34098787843a1c5e9" in SCRIPT


def test_pins_wheels():
    assert "cnlunar-0.2.5-py3-none-any.whl" in SCRIPT
    assert "053092c4733e16f8d447ffb9a0ff82823d49d0fa40fcd955fd5104ec09edab47" in SCRIPT
    assert "qrcode-8.2-py3-none-any.whl" in SCRIPT
    assert "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f" in SCRIPT


def test_installs_armv7_packages_without_scripts():
    assert "--arch armv7" in SCRIPT
    assert "--no-scripts" in SCRIPT
    for pkg in ("python3", "py3-pillow", "busybox", "ca-certificates", "tzdata"):
        assert re.search(r"\b%s\b" % re.escape(pkg), SCRIPT), pkg


def test_uses_both_repositories():
    assert "https://dl-cdn.alpinelinux.org/alpine/v3.21/main" in SCRIPT
    assert "https://dl-cdn.alpinelinux.org/alpine/v3.21/community" in SCRIPT


def test_workdir_is_not_on_windows_mount():
    assert "INFOSCREEN_BUILD_DIR" in SCRIPT
    assert "/mnt/b" not in SCRIPT
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_build_rootfs.py -v`
Expected: FAIL —— 全部用例报 `FileNotFoundError: .../tools/build-rootfs.sh`。

- [ ] **Step 3: 写构建脚本**

创建 `tools/build-rootfs.sh`：

```sh
#!/bin/sh
# 在 WSL 上组装 Alpine armv7 rootfs 并打成 ext4 镜像。
# 用法：sh tools/build-rootfs.sh [--dry-run]
# 需要 sudo（会提示输入密码）。工作目录必须在 ext4 文件系统上，
# 不要放在 /mnt 下的 Windows 分区（保留不了符号链接和权限）。
set -eu

WORK=${INFOSCREEN_BUILD_DIR:-$HOME/kindle-build}
DL=$WORK/downloads
ROOTFS=$WORK/rootfs
IMG=$WORK/alpine.img
IMG_SIZE_MB=512

ALPINE_URL=https://dl-cdn.alpinelinux.org/alpine/v3.21/releases/armv7/alpine-minirootfs-3.21.10-armv7.tar.gz
ALPINE_SHA=ec4f55df5f302ddcb92ebeae5d72f5a9155c2c0046e5b1136e9be2f7005128fe
APKTOOLS_URL=https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/apk-tools-static-2.14.15-r0.apk
APKTOOLS_SHA=d412e2041d2a3e296026ef036f82575f3b3f7020ac782ef34098787843a1c5e9
CNLUNAR_URL=https://files.pythonhosted.org/packages/26/cf/4673d667f32575fe0f67bb13c40e2ac88d22f8aa64cba10782388ae0267a/cnlunar-0.2.5-py3-none-any.whl
CNLUNAR_SHA=053092c4733e16f8d447ffb9a0ff82823d49d0fa40fcd955fd5104ec09edab47
QRCODE_URL=https://files.pythonhosted.org/packages/dd/b8/d2d6d731733f51684bbf76bf34dab3b70a9148e8f2cef2bb544fccec681a/qrcode-8.2-py3-none-any.whl
QRCODE_SHA=16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f
REPO_MAIN=https://dl-cdn.alpinelinux.org/alpine/v3.21/main
REPO_COMMUNITY=https://dl-cdn.alpinelinux.org/alpine/v3.21/community

DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

say() { echo "[build-rootfs] $*"; }

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

fetch() {  # fetch URL OUT SHA256
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: curl -fsSL $1 -o $2 (sha256 $3)"
    return 0
  fi
  if [ -f "$2" ] && [ "$(sha256sum "$2" | cut -d' ' -f1)" = "$3" ]; then
    say "已缓存 $2"
    return 0
  fi
  curl -fsSL "$1" -o "$2"
  got=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$got" != "$3" ]; then
    echo "sha256 不匹配：$2" >&2
    echo "  期望 $3" >&2
    echo "  实际 $got" >&2
    exit 1
  fi
  say "已下载并校验 $2"
}

[ "$DRY" = 1 ] && echo "# dry-run"

run mkdir -p "$DL/alpine" "$DL/apk-tools" "$DL/wheels" "$WORK"

fetch "$ALPINE_URL" "$DL/alpine/alpine-minirootfs-3.21.10-armv7.tar.gz" "$ALPINE_SHA"
fetch "$APKTOOLS_URL" "$DL/apk-tools/apk-tools-static-2.14.15-r0.apk" "$APKTOOLS_SHA"
fetch "$CNLUNAR_URL" "$DL/wheels/cnlunar-0.2.5-py3-none-any.whl" "$CNLUNAR_SHA"
fetch "$QRCODE_URL" "$DL/wheels/qrcode-8.2-py3-none-any.whl" "$QRCODE_SHA"

APK=$DL/apk-tools/sbin/apk.static
run tar -xzf "$DL/apk-tools/apk-tools-static-2.14.15-r0.apk" -C "$DL/apk-tools" sbin/apk.static

run sudo rm -rf "$ROOTFS"
run mkdir -p "$ROOTFS"
run sudo tar -xzf "$DL/alpine/alpine-minirootfs-3.21.10-armv7.tar.gz" -C "$ROOTFS"

run sudo "$APK" --root "$ROOTFS" --arch armv7 --no-scripts --update-cache \
  --repository "$REPO_MAIN" --repository "$REPO_COMMUNITY" \
  add python3 py3-pillow busybox ca-certificates tzdata

run sudo mkdir -p "$ROOTFS/etc/ssl/certs" "$ROOTFS/app" "$ROOTFS/data" "$ROOTFS/host/mnt/us"
run sudo sh -c "cat $ROOTFS/usr/share/ca-certificates/mozilla/*.crt > $ROOTFS/etc/ssl/certs/ca-certificates.crt"
run sudo python3 -I -m zipfile -e "$DL/wheels/cnlunar-0.2.5-py3-none-any.whl" \
  "$ROOTFS/usr/lib/python3.12/site-packages"
run sudo python3 -I -m zipfile -e "$DL/wheels/qrcode-8.2-py3-none-any.whl" \
  "$ROOTFS/usr/lib/python3.12/site-packages"

if [ "$DRY" = 0 ]; then
  used=$(sudo du -sm "$ROOTFS" | cut -f1)
  say "rootfs 占用 ${used} MB"
  if [ "$used" -gt $((IMG_SIZE_MB - 32)) ]; then
    echo "rootfs 太大（${used} MB），镜像只有 ${IMG_SIZE_MB} MB" >&2
    exit 1
  fi
fi

run rm -f "$IMG"
run truncate -s "${IMG_SIZE_MB}M" "$IMG"
run sudo mkfs.ext4 -F -q -L infoscreen -d "$ROOTFS" "$IMG"
run ls -l "$IMG"
say "完成：$IMG"
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_build_rootfs.py` 的 7 个用例 + `test_scripts.py` 里新增的 `build-rootfs.sh` 语法 / dry-run 用例全绿。

- [ ] **Step 5: 真正构建镜像**

```bash
cd /mnt/b/workdir/kindle
sh tools/build-rootfs.sh 2>&1 | tail -30
```

Expected: 首次运行会提示输入 sudo 密码；最后两行是 `-rw-r--r-- ... alpine.img` 和 `[build-rootfs] 完成：/home/<你>/kindle-build/alpine.img`；中间出现 `[build-rootfs] rootfs 占用 <N> MB`（N 应在 120–300 之间）。

如果报 `sha256 不匹配`：不要改哈希，重新下载；仍不匹配则说明 CDN 内容变了，先核对 Alpine 官方发布页再更新脚本里的版本号与哈希。

- [ ] **Step 6: 不挂载检查镜像内容**

```bash
IMG=$HOME/kindle-build/alpine.img
debugfs -R "stat /usr/bin/python3" "$IMG" 2>/dev/null | head -5
debugfs -R "ls -l /usr/lib/python3.12/site-packages" "$IMG" 2>/dev/null | head -20
```

Expected: 第一条输出里有 `Size: ...` 且文件名是 `python3`；第二条能看到 `PIL`、`cnlunar`、`qrcode` 三个目录。

- [ ] **Step 7: 把镜像拷到设备**

```bash
cp "$HOME/kindle-build/alpine.img" /media/zhijuhuang/KINDLE/infoscreen/alpine.img
ls -l /media/zhijuhuang/KINDLE/infoscreen/alpine.img
```

Expected: 大小 536870912 字节。

- [ ] **Step 8: Commit**

```bash
git add tools/build-rootfs.sh tests/test_build_rootfs.py
git commit -m "feat: Alpine armv7 rootfs 构建脚本（固定版本与 sha256）"
```

---

### Task 3: 挂载、chroot 与环境自检（验证项 1）

**Files:**
- Create: `device/bin/mount-rootfs.sh`
- Create: `device/bin/umount-rootfs.sh`
- Create: `device/bin/chroot-run.sh`
- Create: `device/bin/dispatch.sh`
- Create: `device/bin/probe-env.sh`
- Create: `device/app/probe_env.py`
- Create: `tests/test_probe_env.py`
- Modify: `device/bootstrap/trigger.html`

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_probe_env.py`：

```python
"""device/app/probe_env.py 在 PC 上也能跑（缺依赖时只报 ok=false，不崩）。"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROBE = ROOT / "device" / "app" / "probe_env.py"


def run_probe():
    r = subprocess.run(
        [sys.executable, str(PROBE), "--json"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def test_probe_reports_python_and_pillow():
    data = run_probe()
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["python"]["ok"] is True
    assert checks["pil"]["ok"] is True
    assert checks["pil"]["detail"].startswith("Pillow ")


def test_probe_check_names_are_stable():
    data = run_probe()
    names = {c["name"] for c in data["checks"]}
    assert names == {
        "python",
        "pil",
        "cnlunar",
        "qrcode",
        "fbink",
        "data_writable",
        "app_dir",
        "tz",
    }


def test_probe_reports_failures_without_raising():
    data = run_probe()
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["fbink"]["ok"] is False  # PC 上没有 /host
    assert "FileNotFoundError" in checks["fbink"]["detail"] or checks["fbink"]["detail"] == "missing"
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_probe_env.py -v`
Expected: FAIL —— 三个用例都因 `device/app/probe_env.py` 不存在而在 `subprocess.run` 后断言失败（`r.returncode == 2`，stderr 里有 `No such file or directory`）。

- [ ] **Step 3: 写 chroot 内自检脚本**

创建 `device/app/probe_env.py`：

```python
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
    return "exists" if os.path.exists(path) else "missing"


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
```

- [ ] **Step 4: 写挂载 / 卸载 / chroot 入口 / 派发脚本**

创建 `device/bin/mount-rootfs.sh`：

```sh
#!/bin/sh
# 挂载 rootfs 镜像并 bind 挂载宿主目录（幂等，可重复执行）。
# 用法：sh /mnt/us/infoscreen/bin/mount-rootfs.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
IMG=$BASE/alpine.img
MNT=$BASE/rootfs
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

is_mounted() { grep -qs " $1 " /proc/mounts; }

bind() {  # bind SRC DST
  if ! is_mounted "$2"; then
    run mkdir -p "$2"
    run mount --bind "$1" "$2"
  fi
}

if ! is_mounted "$MNT"; then
  run mkdir -p "$MNT"
  run mount -o loop "$IMG" "$MNT"
fi

bind /proc "$MNT/proc"
bind /sys "$MNT/sys"
bind /dev "$MNT/dev"
bind /tmp "$MNT/tmp"
bind / "$MNT/host"
bind /mnt/us "$MNT/host/mnt/us"
if [ "$DRY" = 0 ] && is_mounted "$MNT/host"; then
  mount -o remount,ro,bind "$MNT/host" 2>/dev/null || echo "[mount] /host 保持可写（remount ro 失败）"
fi
bind "$BASE/data" "$MNT/data"
bind "$BASE/app" "$MNT/app"
if [ -f /etc/resolv.conf ]; then
  bind /etc/resolv.conf "$MNT/etc/resolv.conf"
fi

echo "[mount] ok: $MNT"
```

创建 `device/bin/umount-rootfs.sh`：

```sh
#!/bin/sh
# 卸载 mount-rootfs.sh 挂的所有东西（逆序）。
# 用法：sh /mnt/us/infoscreen/bin/umount-rootfs.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
MNT=$BASE/rootfs
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

for m in \
  "$MNT/etc/resolv.conf" "$MNT/app" "$MNT/data" \
  "$MNT/host/mnt/us" "$MNT/host" \
  "$MNT/tmp" "$MNT/dev" "$MNT/sys" "$MNT/proc" "$MNT"
do
  if grep -qs " $m " /proc/mounts; then
    run umount "$m"
  fi
done

echo "[umount] ok"
```

创建 `device/bin/chroot-run.sh`：

```sh
#!/bin/sh
# 在 chroot 里执行命令（清空环境，只留 TZ / PYTHONPATH / PATH）。
# 用法：sh /mnt/us/infoscreen/bin/chroot-run.sh <命令...>
#       sh /mnt/us/infoscreen/bin/chroot-run.sh --dry-run <命令...>
set -eu

BASE=/mnt/us/infoscreen
ENV_ARGS="-i TZ=Asia/Shanghai PYTHONPATH=/app PATH=/usr/bin:/bin"

if [ "${1:-}" = "--dry-run" ]; then
  echo "# dry-run"
  echo "# dry-run: chroot $BASE/rootfs /usr/bin/env $ENV_ARGS ${2:-}"
  exit 0
fi

exec chroot "$BASE/rootfs" /usr/bin/env $ENV_ARGS "$@"
```

创建 `device/bin/dispatch.sh`：

```sh
#!/bin/sh
# 由 trigger.html 触发：读 /mnt/us/infoscreen/data/next-action，执行对应脚本。
# 用法：sh /mnt/us/infoscreen/bin/dispatch.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

action=$(cat "$BASE/data/next-action" 2>/dev/null || echo bootstrap)
case "$action" in
  bootstrap) script=$BASE/bootstrap/bootstrap.sh ;;
  mount) script=$BASE/bin/mount-rootfs.sh ;;
  probe-env) script=$BASE/bin/probe-env.sh ;;
  probe-fbink) script=$BASE/bin/probe-fbink.sh ;;
  probe-touch) script=$BASE/bin/probe-touch.sh ;;
  probe-framework) script=$BASE/bin/probe-framework.sh ;;
  probe-refresh) script=$BASE/bin/probe-refresh.sh ;;
  start) script=$BASE/bin/infoscreen.sh ;;
  *) echo "未知动作：$action" >&2; exit 1 ;;
esac

echo "[dispatch] action=$action script=$script"
run sh "$script"
```

创建 `device/bin/probe-env.sh`：

```sh
#!/bin/sh
# 验证项 1：挂载 rootfs，在 chroot 里跑 probe_env.py。
# 用法：sh /mnt/us/infoscreen/bin/probe-env.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/mount-rootfs.sh"
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_env.py
```

- [ ] **Step 5: 让触发页走派发脚本**

修改 `device/bootstrap/trigger.html`，把 `source_command` 那一行：

```html
            source_command: "sh -c '/mnt/us/infoscreen/bootstrap/bootstrap.sh > /mnt/us/infoscreen/logs/bootstrap.out 2>&1'",
```

改成：

```html
            source_command: "sh -c '/mnt/us/infoscreen/bin/dispatch.sh > /mnt/us/infoscreen/logs/dispatch.out 2>&1'",
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_probe_env.py` 3 个用例通过（PC 上 `cnlunar` / `qrcode` / `data_writable` / `app_dir` 报 `ok=false`，这是预期的），`test_scripts.py` 现在覆盖 6 个脚本的语法与 dry-run。

- [ ] **Step 7: 部署到设备**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
mkdir -p "$DST/bin" "$DST/app" "$DST/data/logs"
cp /mnt/b/workdir/kindle/device/bin/*.sh "$DST/bin/"
cp /mnt/b/workdir/kindle/device/app/probe_env.py "$DST/app/"
cp /mnt/b/workdir/kindle/device/bootstrap/trigger.html "$DST/bootstrap/trigger.html"
printf 'probe-env\n' > "$DST/data/next-action"
ls -l "$DST/bin" "$DST/app" "$DST/data/next-action"
```

Expected: `bin/` 下有 `chroot-run.sh dispatch.sh mount-rootfs.sh probe-env.sh umount-rootfs.sh`；`app/probe_env.py` 存在；`next-action` 内容为 `probe-env`。

- [ ] **Step 8: 弹出 USB 后在 Kindle 上触发**

弹出 USB，等 Kindle 回到主界面，打开实验浏览器输入 `file:///mnt/us/infoscreen/bootstrap/trigger.html`。

- [ ] **Step 9: 读回自检结果**

等 20 秒（首次挂载 + chroot 启动会慢），重新插 USB 挂载后：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/logs/dispatch.out
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/probe_env.json
```

Expected: `dispatch.out` 里有 `[mount] ok: /mnt/us/infoscreen/rootfs`；`probe_env.json` 里 `"ok": true`，8 项全部 `ok: true`（`tz` 那项应显示 `CST 2026-…`，说明 `TZ=Asia/Shanghai` 生效）。

失败时的回退（按顺序试）：

1. `mount -o loop` 失败 → 看 `dispatch.out` 的报错；确认 `alpine.img` 在 `/mnt/us/infoscreen/` 且大小 512 MB。
2. `import PIL` 失败 → 说明 apk 装的包没进镜像，回 PC 重跑 `tools/build-rootfs.sh` 并重新拷贝。
3. `data_writable` 失败 → 说明 `/data` 没 bind 上，检查 `mount-rootfs.sh` 的 `$BASE/data` 是否存在。

- [ ] **Step 10: 记录结论**

把验证报告第 1 行 `未验证` 换成实际结论（通过 / 失败 + `probe_env.json` 里 `"ok"` 的值和 Python 版本那行）。

- [ ] **Step 11: Commit**

```bash
git add device/bin device/app/probe_env.py device/bootstrap/trigger.html tests/test_probe_env.py
git commit -m "feat: rootfs 挂载 / chroot 入口 / 派发脚本与环境自检"
```

---

### Task 4: chroot 内调用 fbink（验证项 2）

**Files:**
- Create: `device/app/fbink.py`
- Create: `device/app/probe_fbink.py`
- Create: `device/bin/probe-fbink.sh`
- Create: `device/bin/install-fbink-fallback.sh`
- Create: `tests/test_fbink.py`
- Modify: `device/bin/chroot-run.sh`

**fbink 1.25.0 的实际规矩（从设备上二进制里的帮助文本确认，实现必须照做）：**

- `-g, --image file=PATH,x=NUM,y=NUM,...`：子选项是**一个**逗号分隔字符串；路径里不能有逗号。
- `-s, --refresh [top=NUM,left=NUM,width=NUM,height=NUM]`：区域刷新；**矩形必须完全在屏幕内**，否则 ioctl 失败。
- **`-s` 优先于 `-g`**：所以「先写帧缓冲、再刷新」必须分两次调用（第一次带 `-b`）。
- `-k, --cls`：只清屏（清屏并提前结束），优先于一切；放在短选项组最后（`-fk` = 闪一下再清）。
- `-b, --norefresh`：只更新帧缓冲不刷屏；`-W MODE`：`A2|DU|GL16|GC16|AUTO`。

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_fbink.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_fbink.py -v`
Expected: FAIL —— `ModuleNotFoundError: No module named 'fbink'`。

- [ ] **Step 3: 写 fbink 封装**

创建 `device/app/fbink.py`：

```python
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
```

- [ ] **Step 4: 写 fbink 探针**

创建 `device/app/probe_fbink.py`：

```python
"""验证项 2：chroot 内通过宿主 loader 调 fbink。

用法：python3 probe_fbink.py
依次做：清屏 → 整屏画测试图 → 局部只写帧缓冲 + DU 刷新 → 局部只写帧缓冲 + GC16 刷新。
结果写 /data/logs/probe_fbink.json；屏幕观感要人眼确认。
"""
import json
import os
import time

from PIL import Image, ImageDraw

import fbink

W, H = fbink.WIDTH, fbink.HEIGHT
FRAME = "/data/probe_fbink.png"
CROP = "/data/probe_fbink_crop.png"
LOG = "/data/logs/probe_fbink.json"
REGION = (1000, 56, 960, 300)  # top, left, width, height


def build_frame():
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, 120], fill=0)
    d.text((40, 50), "fbink probe %s" % time.strftime("%Y-%m-%d %H:%M:%S"), fill=255)
    d.rectangle([56, 200, 1016, 600], outline=0, width=3)
    d.rectangle([56, 200, 1016, 260], fill=0)
    for i in range(8):
        d.rectangle(
            [56 + i * 120, 700, 56 + i * 120 + 100, 900],
            fill=0 if i % 2 == 0 else 128,
        )
    d.rectangle([56, 1000, 1016, 1300], outline=0, width=3)
    d.text((80, 1040), "region refresh test", fill=0)
    return img


def step(name, args):
    t0 = time.time()
    try:
        rc, _out, err = fbink.run(args)
        return {
            "step": name,
            "args": args,
            "rc": rc,
            "stderr": err.strip(),
            "sec": round(time.time() - t0, 2),
        }
    except Exception as exc:  # noqa: BLE001 - 探针要报告而不是崩
        return {
            "step": name,
            "args": args,
            "rc": -1,
            "stderr": "%s: %s" % (type(exc).__name__, exc),
            "sec": round(time.time() - t0, 2),
        }


def main():
    img = build_frame()
    img.save(FRAME)
    top, left, width, height = REGION
    img.crop((left, top, left + width, top + height)).save(CROP)

    steps = [
        step("clear", fbink.clear_args()),
        step("full-image", fbink.image_args(FRAME, 0, 0)),
        step("region-write", fbink.image_args(CROP, left, top, norefresh=True)),
        step("region-refresh-du", fbink.refresh_args(top, left, width, height, "DU")),
        step("region-write-2", fbink.image_args(CROP, left, top, norefresh=True)),
        step("region-refresh-gc16", fbink.refresh_args(top, left, width, height, "GC16")),
    ]
    result = {"frame": FRAME, "region": list(REGION), "steps": steps}
    result["ok"] = all(s["rc"] == 0 for s in steps)

    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: 写宿主侧探针脚本与回退脚本**

创建 `device/bin/probe-fbink.sh`：

```sh
#!/bin/sh
# 验证项 2：挂载 rootfs，在 chroot 里跑 probe_fbink.py。
# 用法：sh /mnt/us/infoscreen/bin/probe-fbink.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/mount-rootfs.sh"
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_fbink.py
```

创建 `device/bin/install-fbink-fallback.sh`（仅在宿主 loader 方案失败时用）：

```sh
#!/bin/sh
# 回退方案：把 fbink 和宿主 libc/libm/loader 拷进镜像 /opt/fbink，
# 并写 /mnt/us/infoscreen/data/fbink.env 让 chroot-run.sh 改用镜像内的副本。
# 用法：sh /mnt/us/infoscreen/bin/install-fbink-fallback.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
MNT=$BASE/rootfs
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/mount-rootfs.sh"
run mkdir -p "$MNT/opt/fbink/lib"
run cp /mnt/us/libkh/bin/fbink "$MNT/opt/fbink/fbink"
run cp /lib/ld-linux.so.3 /lib/libc.so.6 /lib/libm.so.6 "$MNT/opt/fbink/lib/"
run sh -c "printf '%s\n' \
  'INFOSCREEN_FBINK_LOADER=/opt/fbink/lib/ld-linux.so.3' \
  'INFOSCREEN_FBINK_LIBPATH=/opt/fbink/lib' \
  'INFOSCREEN_FBINK_BIN=/opt/fbink/fbink' > $BASE/data/fbink.env"
run sh "$BASE/bin/umount-rootfs.sh"
```

- [ ] **Step 6: 让 chroot-run.sh 转发 fbink 路径环境变量**

把 `device/bin/chroot-run.sh` 整个替换成：

```sh
#!/bin/sh
# 在 chroot 里执行命令（清空环境，只留 TZ / PYTHONPATH / PATH 和 fbink 路径）。
# 用法：sh /mnt/us/infoscreen/bin/chroot-run.sh <命令...>
#       sh /mnt/us/infoscreen/bin/chroot-run.sh --dry-run <命令...>
set -eu

BASE=/mnt/us/infoscreen

if [ "${1:-}" = "--dry-run" ]; then
  echo "# dry-run"
  echo "# dry-run: chroot $BASE/rootfs /usr/bin/env -i TZ=Asia/Shanghai PYTHONPATH=/app PATH=/usr/bin:/bin <命令...>"
  exit 0
fi

if [ -f "$BASE/data/fbink.env" ]; then
  . "$BASE/data/fbink.env"
fi

LOADER=${INFOSCREEN_FBINK_LOADER:-/host/lib/ld-linux.so.3}
LIBPATH=${INFOSCREEN_FBINK_LIBPATH:-/host/lib:/host/usr/lib}
FBINK_BIN=${INFOSCREEN_FBINK_BIN:-/host/mnt/us/libkh/bin/fbink}

exec chroot "$BASE/rootfs" /usr/bin/env -i \
  TZ=Asia/Shanghai \
  PYTHONPATH=/app \
  PATH=/usr/bin:/bin \
  INFOSCREEN_FBINK_LOADER="$LOADER" \
  INFOSCREEN_FBINK_LIBPATH="$LIBPATH" \
  INFOSCREEN_FBINK_BIN="$FBINK_BIN" \
  "$@"
```

- [ ] **Step 7: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_fbink.py` 6 个用例通过；`test_scripts.py` 现在覆盖 8 个脚本（新增 `probe-fbink.sh`、`install-fbink-fallback.sh`）。

- [ ] **Step 8: 部署并触发**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/*.sh /mnt/b/workdir/kindle/device/bin/*.lib "$DST/bin/" 2>/dev/null || cp /mnt/b/workdir/kindle/device/bin/*.sh "$DST/bin/"
cp /mnt/b/workdir/kindle/device/app/fbink.py /mnt/b/workdir/kindle/device/app/probe_fbink.py "$DST/app/"
printf 'probe-fbink\n' > "$DST/data/next-action"
```

（此时 `framework.lib` 还不存在，命令里的 `2>/dev/null ||` 保证不会中断；Task 5 会创建它。）

弹出 USB，在 Kindle 浏览器打开 `file:///mnt/us/infoscreen/bootstrap/trigger.html`，然后**看屏幕**。

- [ ] **Step 9: 读回结果并确认观感**

等 15 秒，重新插 USB：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/logs/dispatch.out
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/probe_fbink.json
```

Expected: `probe_fbink.json` 里 6 个 step 的 `rc` 全是 0、`"ok": true`；屏幕上能看到黑顶栏、两个线框、8 个黑白灰相间的竖条，底部线框里的字清晰。

如果 `rc != 0`：看 `stderr`。常见两种：

1. `No such file or directory`（loader 或 fbink 路径不对）→ 在设备上跑 `sh /mnt/us/infoscreen/bin/install-fbink-fallback.sh`（用 trigger + `next-action` 触发不了这个脚本，先把它加进 `dispatch.sh` 的 `case`：`install-fbink-fallback) script=$BASE/bin/install-fbink-fallback.sh ;;`，改完重新部署 `dispatch.sh`），再重跑 `probe-fbink`。
2. 区域刷新的 ioctl 失败 → 矩形越界，检查 `probe_fbink.py` 里的 `REGION`。

- [ ] **Step 10: 记录结论**

把验证报告第 2 行 `未验证` 换成实际结论（通过 / 失败 + 各 step 的 rc 与耗时；失败时写用了回退方案）。

- [ ] **Step 11: Commit**

```bash
git add device/app/fbink.py device/app/probe_fbink.py device/bin tests/test_fbink.py
git commit -m "feat: chroot 内经宿主 loader 调 fbink（清屏 / 画图 / 区域刷新）"
```

---

### Task 5: 触摸读取与坐标标定（验证项 3）

**Files:**
- Create: `device/app/touchmap.py`
- Create: `device/app/probe_touch.py`
- Create: `device/bin/framework.lib`
- Create: `device/bin/probe-touch.sh`
- Create: `tests/test_touchmap.py`

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_touchmap.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_touchmap.py -v`
Expected: FAIL —— `ModuleNotFoundError: No module named 'touchmap'`。

- [ ] **Step 3: 写标定模块**

创建 `device/app/touchmap.py`：

```python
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
```

- [ ] **Step 4: 写触摸探针**

创建 `device/app/probe_touch.py`：

```python
"""验证项 3：stop framework 后读触摸，做四角标定，写 /data/touch.json。

用法：python3 probe_touch.py [--timeout 60]

流程：
1. 在屏幕四个角画靶心，提示依次点击 1-4；
2. 读到 4 次点击后拟合仿射变换，写 /data/touch.json；
3. 再提示点击 3 次任意位置，把换算结果画成十字，验证是否跟手。
结果写 /data/logs/probe_touch.json。
"""
import argparse
import glob
import json
import os
import select
import struct
import time

from PIL import Image, ImageDraw

import fbink
import touchmap

W, H = fbink.WIDTH, fbink.HEIGHT
CAL = "/data/touch.json"
LOG = "/data/logs/probe_touch.json"
SCREEN = "/data/probe_touch.png"

EV_SYN = 0x00
EV_ABS = 0x03
SYN_REPORT = 0x00
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
EVENT_SIZE = 16  # 32 位 ARM 上 struct input_event
FMT = "=llHHi"

TARGETS = [(60, 60), (W - 61, 60), (W - 61, H - 61), (60, H - 61)]
GAP_SEC = 0.4  # 两次点击间隔超过这个值就算新的一次点击


def open_devices():
    fds = {}
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        fds[fd] = path
    return fds


def read_positions(fds, timeout):
    """读 timeout 秒内所有 ABS_MT_POSITION 事件，返回 [(path, x, y, t)]。"""
    out = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select(list(fds), [], [], 0.2)
        for fd in ready:
            try:
                buf = os.read(fd, EVENT_SIZE * 64)
            except OSError:
                continue
            x = y = None
            for i in range(0, len(buf) - EVENT_SIZE + 1, EVENT_SIZE):
                _sec, _usec, etype, code, value = struct.unpack(
                    FMT, buf[i:i + EVENT_SIZE]
                )
                if etype == EV_ABS and code == ABS_MT_POSITION_X:
                    x = value
                elif etype == EV_ABS and code == ABS_MT_POSITION_Y:
                    y = value
                elif etype == EV_SYN and code == SYN_REPORT and x is not None and y is not None:
                    out.append((fds[fd], x, y, time.time()))
                    x = y = None
    return out


def wait_tap(fds, timeout):
    """等到一次完整点击，返回 (device_path, raw_x, raw_y)。"""
    deadline = time.time() + timeout
    events = []
    last = None
    while time.time() < deadline:
        batch = read_positions(fds, 0.2)
        if batch:
            events.extend(batch)
            last = batch[-1][3]
        elif events and time.time() - last > GAP_SEC:
            break
    if not events:
        return None
    first = events[0]
    return first[0], first[1], first[2]


def draw(img):
    img.save(SCREEN)
    fbink.run(fbink.clear_args())
    fbink.run(fbink.image_args(SCREEN, 0, 0))


def prompt(lines, marks=()):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    for i, text in enumerate(lines):
        d.text((80, 300 + i * 40), text, fill=0)
    for (x, y) in marks:
        d.ellipse([x - 30, y - 30, x + 30, y + 30], outline=0, width=4)
        d.line([x - 45, y, x + 45, y], fill=0, width=3)
        d.line([x, y - 45, x, y + 45], fill=0, width=3)
    draw(img)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    result = {"targets": [list(t) for t in TARGETS], "taps": [], "verify": []}
    fds = open_devices()
    result["devices"] = sorted(fds.values())
    if not fds:
        result["ok"] = False
        result["error"] = "没有可读的 /dev/input/event*"
        _write(result)
        return 1

    points = []
    device = None
    for i, target in enumerate(TARGETS):
        prompt(
            [
                "touch calibration  step %d / 4" % (i + 1),
                "tap the circle in the corner",
                "timeout %d s" % args.timeout,
            ],
            marks=[target],
        )
        tap = wait_tap(fds, args.timeout)
        if tap is None:
            result["ok"] = False
            result["error"] = "第 %d 个角超时没读到点击" % (i + 1)
            _write(result)
            return 1
        device, rx, ry = tap
        result["taps"].append({"target": list(target), "raw": [rx, ry], "device": device})
        points.append((rx, ry, target[0], target[1]))

    coef = touchmap.fit_affine(points)
    result["affine"] = coef
    touchmap.save(CAL, device, coef, points)

    for i in range(3):
        prompt(["verification  step %d / 3" % (i + 1), "tap anywhere"], marks=[])
        tap = wait_tap(fds, args.timeout)
        if tap is None:
            break
        _dev, rx, ry = tap
        sx, sy = touchmap.apply_affine(coef, rx, ry)
        result["verify"].append({"raw": [rx, ry], "screen": [sx, sy]})
        prompt(["mapped to %d, %d" % (sx, sy)], marks=[(sx, sy)])

    result["ok"] = len(result["verify"]) > 0
    _write(result)
    return 0 if result["ok"] else 1


def _write(result):
    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: 写 framework 辅助库与宿主侧探针脚本**

创建 `device/bin/framework.lib`（**被 source，不单独执行**，所以不参与 dry-run 检查）：

```sh
# 由各脚本 source：定位 stop / start 的绝对路径，提供 framework_stop / framework_start。
STOP_BIN=""
START_BIN=""
for p in /sbin/stop /usr/sbin/stop /bin/stop /usr/bin/stop; do
  if [ -x "$p" ]; then STOP_BIN=$p; break; fi
done
for p in /sbin/start /usr/sbin/start /bin/start /usr/bin/start; do
  if [ -x "$p" ]; then START_BIN=$p; break; fi
done

framework_stop() {
  if [ -n "$STOP_BIN" ]; then
    "$STOP_BIN" framework || echo "[framework] stop 失败（继续）" >&2
  else
    echo "[framework] 找不到 stop" >&2
  fi
}

framework_start() {
  if [ -n "$START_BIN" ]; then
    "$START_BIN" framework || echo "[framework] start 失败" >&2
  else
    echo "[framework] 找不到 start" >&2
  fi
}
```

创建 `device/bin/probe-touch.sh`：

```sh
#!/bin/sh
# 验证项 3：停掉 framework，在 chroot 里跑触摸标定，结束后把 framework 启回来。
# 用法：sh /mnt/us/infoscreen/bin/probe-touch.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/mount-rootfs.sh"
run framework_stop
run sleep 3
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_touch.py
run framework_start
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_touchmap.py` 6 个用例通过。

- [ ] **Step 7: 部署并触发**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/*.sh /mnt/b/workdir/kindle/device/bin/framework.lib "$DST/bin/"
cp /mnt/b/workdir/kindle/device/app/touchmap.py /mnt/b/workdir/kindle/device/app/probe_touch.py "$DST/app/"
printf 'probe-touch\n' > "$DST/data/next-action"
```

弹出 USB，在浏览器打开触发页。**屏幕会先变白并出现四个角上的圆圈**，按 1→4 顺序（先左上、再右上、再右下、再左下）每个点一下，然后随便点三下。

- [ ] **Step 8: 读回结果**

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/probe_touch.json
cat /media/zhijuhuang/KINDLE/infoscreen/data/touch.json
```

Expected: `probe_touch.json` 里 `taps` 有 4 条、`"ok": true`；`verify` 里每次点击的 `screen` 坐标与十字画的位置一致（偏差 ≤ 20 px）。标定结束后屏幕会自动恢复成 Kindle 界面（脚本最后 `framework_start`）。

失败时的回退：

1. `devices` 为空或读到的是按键而不是触摸 → 记下 `/proc/bus/input/devices` 的内容（Task 6 的 framework 探针会把它写进日志），再决定是否限定单个设备节点。
2. 4 个角都读到但换算偏差大 → 检查是不是点错了顺序；重跑一次。
3. 完全读不到触摸 → 按设计文档的回退：v1 去掉触摸，改用手机 / API 切页。把这个结论写进报告，计划 B 相应不做触摸线程。

- [ ] **Step 9: 记录结论**

把验证报告第 3 行 `未验证` 换成实际结论（通过 / 失败 + `devices` 与最大偏差）；同时在「标定与选择记录」里写清 `/sbin/stop`、`/sbin/start` 是否存在（`framework.lib` 找到的路径）。

- [ ] **Step 10: Commit**

```bash
git add device/app/touchmap.py device/app/probe_touch.py device/bin/framework.lib device/bin/probe-touch.sh tests/test_touchmap.py
git commit -m "feat: 触摸读取与四角仿射标定（写 data/touch.json）"
```

---

### Task 6: framework 停 / 启、Wi-Fi 与进程存活（验证项 4、5、6 的前半）

**Files:**
- Create: `device/bin/probe-framework.sh`
- Create: `tests/test_probe_framework.py`
- Modify: `device/bin/dispatch.sh`

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_probe_framework.py`：

```python
"""probe-framework.sh 的 dry-run 必须覆盖全部检查动作。"""
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "device" / "bin" / "probe-framework.sh"


def test_dry_run_covers_all_checks():
    r = subprocess.run(["sh", str(SCRIPT), "--dry-run"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout
    for needle in (
        "framework_stop",
        "framework_start",
        "223.5.5.5",
        "setsid",
        "survivor.txt",
        "/proc/bus/input/devices",
    ):
        assert needle in out, needle
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_probe_framework.py -v`
Expected: FAIL —— `sh: .../probe-framework.sh: No such file or directory`，`r.returncode == 127`。

- [ ] **Step 3: 写 framework 探针**

创建 `device/bin/probe-framework.sh`：

```sh
#!/bin/sh
# 验证项 4 / 5 / 6：stop framework 后的 Wi-Fi 与进程存活、start framework 能否恢复。
# 结果写 /mnt/us/infoscreen/logs/probe_framework.txt。
# 用法：sh /mnt/us/infoscreen/bin/probe-framework.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
LOG=$BASE/logs/probe_framework.txt
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

note() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: note $*"
  else
    echo "$*" >> "$LOG"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run rm -f "$LOG" "$BASE/logs/survivor.txt"
note "== stop / start 路径"
note "STOP_BIN=$STOP_BIN START_BIN=$START_BIN"
note "== 输入设备"
run sh -c "cat /proc/bus/input/devices >> $LOG 2>&1"
note "== 网络（停 framework 之前）"
run sh -c "ip -4 addr show >> $LOG 2>&1 || ifconfig -a >> $LOG 2>&1"
run sh -c "ip route >> $LOG 2>&1"
run sh -c "ping -c 2 -W 3 223.5.5.5 >> $LOG 2>&1 || echo 'ping 失败（停 framework 之前）' >> $LOG"
note "== 起一个脱离进程组的哨兵（25 秒后写 survivor.txt）"
run sh -c "setsid sh -c 'sleep 25; echo alive > $BASE/logs/survivor.txt' >/dev/null 2>&1 &"
note "== stop framework"
run framework_stop
run sleep 5
note "== 停 framework 之后"
run sh -c "ps >> $LOG 2>&1"
run sh -c "ip -4 addr show >> $LOG 2>&1 || ifconfig -a >> $LOG 2>&1"
run sh -c "ping -c 2 -W 3 223.5.5.5 >> $LOG 2>&1 || echo 'ping 失败（停 framework 之后）' >> $LOG"
run sleep 25
run sh -c "cat $BASE/logs/survivor.txt >> $LOG 2>&1 || echo '哨兵没活下来' >> $LOG"
note "== start framework"
run framework_start
run sleep 10
run sh -c "ps >> $LOG 2>&1"
note "== 结束（请人眼确认 Kindle 界面是否恢复）"
```

- [ ] **Step 4: 给派发脚本补上回退动作与参数支持**

把 `device/bin/dispatch.sh` 整个替换成下面这版。改动两处：新增 `install-fbink-fallback` 动作；部分动作需要带参数（`infoscreen.sh` 不带参数时默认是 `status`，所以 `start` / `stop` 必须显式传）。

```sh
#!/bin/sh
# 由 trigger.html 触发：读 /mnt/us/infoscreen/data/next-action，执行对应脚本。
# 用法：sh /mnt/us/infoscreen/bin/dispatch.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

action=$(cat "$BASE/data/next-action" 2>/dev/null || echo bootstrap)
script=""
arg=""
case "$action" in
  bootstrap) script=$BASE/bootstrap/bootstrap.sh ;;
  mount) script=$BASE/bin/mount-rootfs.sh ;;
  probe-env) script=$BASE/bin/probe-env.sh ;;
  probe-fbink) script=$BASE/bin/probe-fbink.sh ;;
  probe-touch) script=$BASE/bin/probe-touch.sh ;;
  probe-framework) script=$BASE/bin/probe-framework.sh ;;
  probe-refresh) script=$BASE/bin/probe-refresh.sh ;;
  install-fbink-fallback) script=$BASE/bin/install-fbink-fallback.sh ;;
  start) script=$BASE/bin/infoscreen.sh; arg=start ;;
  stop) script=$BASE/bin/infoscreen.sh; arg=stop ;;
  *) echo "未知动作：$action" >&2; exit 1 ;;
esac

echo "[dispatch] action=$action script=$script arg=$arg"
if [ -n "$arg" ]; then
  run sh "$script" "$arg"
else
  run sh "$script"
fi
```

（Task 4 Step 9 提到的手动改法在这里统一做掉。）

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_probe_framework.py` 通过；`test_scripts.py` 覆盖 10 个脚本。

- [ ] **Step 6: 部署并触发**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/*.sh /mnt/b/workdir/kindle/device/bin/framework.lib "$DST/bin/"
printf 'probe-framework\n' > "$DST/data/next-action"
```

弹出 USB，在浏览器打开触发页。整个过程约 70 秒：屏幕会先黑一下（framework 停了），最后应该自己回到 Kindle 界面。

- [ ] **Step 7: 读回结果**

```bash
sed -n '1,200p' /media/zhijuhuang/KINDLE/infoscreen/logs/probe_framework.txt
```

Expected（逐条对照）：

- `STOP_BIN=/sbin/stop START_BIN=/sbin/start`（或实际找到的路径）→ 记录到报告。
- 停 framework 之后那段里 `ping` 有 `2 packets transmitted, 2 packets received` → 验证项 4 通过。
- 末尾有 `alive`（哨兵活下来）→ 验证项 6 的「进程不被一起杀掉」通过（守护进程本身在 Task 7 验证）。
- `start framework` 之后屏幕回到 Kindle 界面、能进书店 → 验证项 5 通过。

失败时的回退：

1. 停 framework 后 ping 不通 → 按设计文档回退：保留 framework，改用 `EVIOCGRAB` 抢触摸 + fbink 叠画。这会改变计划 B 的做法，先停下来把结论写进报告。
2. 哨兵没活下来 → 说明 `setsid` 不够（可能被 cgroup 一起收走），把结论写进报告，Task 7 改用 upstart 启动包装循环（Task 10）。
3. `start framework` 后界面没恢复 → 长按电源键 20 秒重启设备；重启后先确认越狱还在（`documents/JAILBROKEN.txt`），再继续。

- [ ] **Step 8: 记录结论**

把验证报告第 4、5 行 `未验证` 换成实际结论；「标定与选择记录」里补上 `STOP_BIN` / `START_BIN` 的实际路径，以及 `/proc/bus/input/devices` 里触摸设备的名字与节点（Task 5 用得上）。

- [ ] **Step 9: Commit**

```bash
git add device/bin/probe-framework.sh device/bin/dispatch.sh tests/test_probe_framework.py
git commit -m "feat: framework 停启 / Wi-Fi / 进程存活探针"
```

---

### Task 7: 模式切换协议（验证项 6、7）

**Files:**
- Create: `device/app/modefile.py`
- Create: `device/app/main.py`
- Create: `device/bin/infoscreen.sh`
- Create: `tests/test_modefile.py`

**这一版 `main.py` 是最小实现**（只为验证协议）：不读配置、不渲染正式页面、不读触摸。计划 B 会整体替换它，但保留「写 `/data/mode` → 回 HTTP 响应 → `os._exit(42)`」这个协议。

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_modefile.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_modefile.py -v`
Expected: FAIL —— `ModuleNotFoundError: No module named 'modefile'`。

- [ ] **Step 3: 写模式文件模块**

创建 `device/app/modefile.py`：

```python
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
```

- [ ] **Step 4: 写最小守护进程**

创建 `device/app/main.py`：

```python
"""信息屏守护进程（计划 A 的最小版本，只为验证模式切换协议）。

当前行为：
- 按 --mode 启动；info 模式每 30 秒清屏并画一帧带时间的测试图，read 模式不碰屏幕。
- 极简 HTTP：GET /healthz 返回模式与 pid；POST /mode {"mode": "info"|"read"} 切模式。
- 切模式：先把新模式写进 /data/mode，回完 HTTP 响应再 os._exit(42)，
  由宿主侧 infoscreen.sh 翻转 framework 状态并重启本进程。

计划 B 会把它换成完整实现（配置、渲染、触摸、天气、完整 API），协议不变。
"""
import argparse
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fbink
import modefile

DATA = "/data"
MODE_PATH = os.path.join(DATA, "mode")
FRAME = os.path.join(DATA, "frame.png")
LOG_DIR = os.path.join(DATA, "logs")
RENDER_LOG = os.path.join(LOG_DIR, "render.log")
ADDR_FILE = os.path.join(LOG_DIR, "addr.txt")
PORT = int(os.environ.get("INFOSCREEN_PORT", "8080"))

STATE = {"mode": modefile.MODE_INFO}


def local_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("223.5.5.5", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def render_once():
    from PIL import Image, ImageDraw

    img = Image.new("L", (fbink.WIDTH, fbink.HEIGHT), 255)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, fbink.WIDTH - 1, 160], fill=0)
    draw.text((40, 60), "info screen  mode=%s" % STATE["mode"], fill=255)
    draw.text((40, 300), time.strftime("%Y-%m-%d %H:%M:%S"), fill=0)
    img.save(FRAME)
    fbink.run(fbink.clear_args())
    fbink.run(fbink.image_args(FRAME, 0, 0))
    with open(RENDER_LOG, "a") as fh:
        fh.write("render %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))


def _exit_soon():
    time.sleep(0.5)
    os._exit(modefile.EXIT_SWITCH)


class Handler(BaseHTTPRequestHandler):
    server_version = "infoscreen/0.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        if self.path == "/healthz":
            self._send(
                200,
                {
                    "mode": STATE["mode"],
                    "pid": os.getpid(),
                    "now": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            )
        else:
            self._send(404, {"error": {"code": "not_found", "message": self.path}})

    def do_POST(self):
        if self.path != "/mode":
            self._send(404, {"error": {"code": "not_found", "message": self.path}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            self._send(400, {"error": {"code": "invalid_request", "message": "不是 JSON"}})
            return
        target = payload.get("mode")
        if not modefile.valid(target):
            self._send(
                400,
                {"error": {"code": "invalid_request", "message": "mode 必须是 info 或 read"}},
            )
            return
        if target == STATE["mode"]:
            self._send(200, {"mode": target, "switched": False})
            return
        modefile.write_mode(MODE_PATH, target)
        STATE["mode"] = target
        self._send(200, {"mode": target, "switched": True})
        threading.Thread(target=_exit_soon, daemon=True).start()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default=modefile.read_mode(MODE_PATH))
    args = parser.parse_args()
    STATE["mode"] = args.mode if modefile.valid(args.mode) else modefile.MODE_INFO

    os.makedirs(LOG_DIR, exist_ok=True)
    modefile.write_mode(MODE_PATH, STATE["mode"])
    with open(ADDR_FILE, "w") as fh:
        fh.write("%s:%d\n" % (local_ip(), PORT))

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    if STATE["mode"] == modefile.MODE_INFO:
        while True:
            render_once()
            time.sleep(30)
    else:
        while True:
            time.sleep(30)


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: 写宿主侧包装脚本**

创建 `device/bin/infoscreen.sh`：

```sh
#!/bin/sh
# 信息屏宿主侧包装：挂载 rootfs，按 /data/mode 停 / 启 framework，跑守护进程，
# 守护进程以 42 退出时翻转模式并重启。
# 用法：
#   sh /mnt/us/infoscreen/bin/infoscreen.sh start|stop|status [--dry-run]
#   sh /mnt/us/infoscreen/bin/infoscreen.sh loop [--dry-run]   （内部使用）
set -eu

BASE=/mnt/us/infoscreen
RUN=$BASE/run
PIDFILE=$RUN/infoscreen.pid
MODEFILE=$BASE/data/mode
LOGFILE=$BASE/logs/infoscreen.log

DRY=0
for a in "$@"; do
  [ "$a" = "--dry-run" ] && DRY=1
done
CMD=${1:-status}
[ "$CMD" = "--dry-run" ] && CMD=status

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

loop() {
  mkdir -p "$RUN"
  echo $$ > "$PIDFILE"
  child=""
  trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null || true; fi; exit 0' TERM INT
  mode=$(cat "$MODEFILE" 2>/dev/null || echo info)
  while true; do
    if [ "$mode" = info ]; then
      framework_stop
    else
      framework_start
    fi
    sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 -m app.main --mode "$mode" &
    child=$!
    rc=0
    wait "$child" || rc=$?
    child=""
    if [ "$rc" -eq 42 ]; then
      if [ "$mode" = info ]; then mode=read; else mode=info; fi
      continue
    fi
    echo "[infoscreen] 守护进程退出 rc=$rc，5 秒后重启" >> "$LOGFILE"
    sleep 5
  done
}

start() {
  run mkdir -p "$RUN" "$BASE/logs"
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "[infoscreen] 已在运行 pid=$(cat "$PIDFILE")"
    return 0
  fi
  run sh -c "setsid nohup sh $BASE/bin/infoscreen.sh loop >> $LOGFILE 2>&1 &"
  echo "[infoscreen] 已启动"
}

stop() {
  if [ -f "$PIDFILE" ]; then
    pid=$(cat "$PIDFILE")
    run kill "$pid" 2>/dev/null || true
    run sleep 2
    run rm -f "$PIDFILE"
  fi
  echo "[infoscreen] 已停止"
}

status() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "[infoscreen] 运行中 pid=$(cat "$PIDFILE") mode=$(cat "$MODEFILE" 2>/dev/null || echo info)"
  else
    echo "[infoscreen] 未运行"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

case "$CMD" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  loop)
    if [ "$DRY" = 1 ]; then
      echo "# dry-run: 进入模式循环（不执行）"
    else
      loop
    fi
    ;;
  *)
    echo "用法：infoscreen.sh {start|stop|status|loop}" >&2
    exit 1
    ;;
esac
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_modefile.py` 7 个用例通过；`test_scripts.py` 覆盖 11 个脚本（含 `infoscreen.sh` 的 `status` dry-run）。

- [ ] **Step 7: 部署并启动**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/*.sh /mnt/b/workdir/kindle/device/bin/framework.lib "$DST/bin/"
cp /mnt/b/workdir/kindle/device/app/*.py "$DST/app/"
printf 'info\n' > "$DST/data/mode"
printf 'start\n' > "$DST/data/next-action"
```

弹出 USB，在浏览器打开触发页。约 15 秒后屏幕应变成黑顶栏 + 当前时间的测试图（framework 已停）。

- [ ] **Step 8: 从电脑验证 API 与模式切换**

重新插 USB 读出设备 IP，再拔掉（API 要在设备联网时访问）：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/addr.txt
```

假设得到 `192.168.1.23:8080`，在电脑上：

```bash
IP=192.168.1.23
curl -s "http://$IP:8080/healthz"; echo
curl -s -X POST "http://$IP:8080/mode" -H 'Content-Type: application/json' -d '{"mode":"read"}'; echo
```

Expected: 第一条返回 `{"mode": "info", "pid": ..., "now": "..."}`；第二条返回 `{"mode": "read", "switched": true}`，随后几秒内 Kindle 屏幕回到它自己的界面（framework 起来了）。

再切回信息屏：

```bash
curl -s -X POST "http://$IP:8080/mode" -H 'Content-Type: application/json' -d '{"mode":"info"}'; echo
sleep 12
curl -s "http://$IP:8080/healthz"; echo
```

Expected: 返回 `{"mode": "info", ...}`，屏幕又变回测试图。

- [ ] **Step 9: 验证守护进程在 framework 停止期间存活**

```bash
curl -s "http://$IP:8080/healthz"; echo
```

Expected: 在 info 模式（framework 已停）下仍然正常返回 → 验证项 6 通过。

- [ ] **Step 10: 记录结论**

把验证报告第 6、7 行 `未验证` 换成实际结论（第 6 行：通过 / 失败 + `healthz` 返回；第 7 行：通过 / 失败 + 两次切换各用了多少秒）。

失败时的回退：

1. 切到 read 后 framework 没起来 → 长按电源键 20 秒重启；重启后 framework 自启，再排查 `START_BIN`。
2. 守护进程在 `stop framework` 时被一起杀掉（`healthz` 连不上）→ 改由 upstart 启动包装循环（Task 10），先做 Task 10 再回来重测。
3. 退出码 42 没被识别（日志里出现 `守护进程退出 rc=42，5 秒后重启`）→ 检查 `infoscreen.sh` 里 `wait "$child" || rc=$?` 是否被 `set -e` 打断。

- [ ] **Step 11: Commit**

```bash
git add device/app/modefile.py device/app/main.py device/bin/infoscreen.sh tests/test_modefile.py
git commit -m "feat: 模式切换协议（/data/mode + 退出码 42 + 宿主包装循环）"
```

---

### Task 8: 刷新观感标定（验证项 8）

**Files:**
- Create: `device/app/framediff.py`
- Create: `device/app/probe_refresh.py`
- Create: `device/bin/probe-refresh.sh`
- Create: `device/config/screen.default.json`
- Create: `tests/test_framediff.py`

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_framediff.py`：

```python
"""device/app/framediff.py：两帧灰度图的差异区域与「含不含灰度」判定。"""
import pathlib
import sys

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device" / "app"))

from framediff import changed_area, changed_bbox, region_has_gray  # noqa: E402


def test_no_change_returns_none():
    a = Image.new("L", (100, 100), 255)
    assert changed_bbox(a, a.copy()) is None


def test_bbox_of_small_change():
    a = Image.new("L", (100, 100), 255)
    b = a.copy()
    b.putpixel((10, 20), 0)
    b.putpixel((12, 25), 0)
    assert changed_bbox(a, b) == (10, 20, 13, 26)


def test_changed_area():
    assert changed_area((10, 20, 13, 26)) == 18
    assert changed_area(None) == 0


def test_region_has_gray():
    white = Image.new("L", (10, 10), 255)
    assert region_has_gray(white, (0, 0, 10, 10)) is False

    gray = white.copy()
    gray.putpixel((5, 5), 128)
    assert region_has_gray(gray, (0, 0, 10, 10)) is True

    bw = Image.new("L", (10, 10), 0)
    bw.putpixel((1, 1), 255)
    assert region_has_gray(bw, (0, 0, 10, 10)) is False
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/test_framediff.py -v`
Expected: FAIL —— `ModuleNotFoundError: No module named 'framediff'`。

- [ ] **Step 3: 写帧差模块**

创建 `device/app/framediff.py`：

```python
"""两帧 8 位灰度图的差异区域（纯 Pillow，PC 上可测）。

渲染循环用它决定：刷哪一块、用哪种波形、要不要全刷。
"""
from PIL import ImageChops


def changed_bbox(prev, curr):
    """返回 (left, top, right, bottom)，右下为开区间；完全相同返回 None。

    prev / curr 必须是同尺寸同模式的图。
    """
    return ImageChops.difference(prev, curr).getbbox()


def changed_area(bbox):
    """差异矩形的像素数；None 表示没有变化。"""
    if bbox is None:
        return 0
    left, top, right, bottom = bbox
    return (right - left) * (bottom - top)


def region_has_gray(img, bbox):
    """区域内是否存在 0 < v < 255 的像素（有就说明要用 GC16 而不是 DU）。"""
    left, top, right, bottom = bbox
    hist = img.crop(bbox).histogram()
    return sum(hist[1:255]) > 0
```

- [ ] **Step 4: 写刷新探针**

创建 `device/app/probe_refresh.py`：

```python
"""验证项 8：局部刷新与全刷的观感 / 耗时标定。

用法：python3 probe_refresh.py
步骤：
1. 全刷（清屏 + 整屏画图）画第 1 帧；
2. 只改时间区域：-b -g 写裁剪图，再 -s DU 刷新该区域；
3. 只改灰度区域：-b -g 写裁剪图，再 -s GC16 刷新该区域；
4. 连续 5 次局部刷新时间区域（看残影）；
5. 带闪烁的全刷（-fk + 整屏 -g）。
每步记耗时，写 /data/logs/probe_refresh.json。观感要人眼确认。
"""
import json
import os
import time

from PIL import Image, ImageDraw

import fbink
import framediff

W, H = fbink.WIDTH, fbink.HEIGHT
FRAME = "/data/probe_refresh.png"
CROP = "/data/probe_refresh_crop.png"
LOG = "/data/logs/probe_refresh.json"

TIME_REGION = (300, 56, 960, 120)  # top, left, width, height：纯黑白
GRAY_REGION = (700, 56, 960, 200)  # 含灰度


def build_frame(tick):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, 160], fill=0)
    d.text((40, 60), "refresh probe  tick=%d" % tick, fill=255)
    d.rectangle([56, 300, 1016, 420], outline=0, width=3)
    d.text((80, 340), "time %s" % time.strftime("%H:%M:%S"), fill=0)
    d.rectangle([56, 700, 1016, 900], outline=0, width=3)
    shade = 128 if tick % 2 == 0 else 200
    d.rectangle([80, 740, 992, 860], fill=shade)
    d.text((80, 1000), "static footer", fill=0)
    return img


def run_step(steps, name, args):
    t0 = time.time()
    try:
        rc, _out, err = fbink.run(args)
        steps.append({"step": name, "rc": rc, "stderr": err.strip(), "sec": round(time.time() - t0, 2)})
    except Exception as exc:  # noqa: BLE001 - 探针要报告而不是崩
        steps.append({"step": name, "rc": -1, "stderr": "%s: %s" % (type(exc).__name__, exc), "sec": round(time.time() - t0, 2)})


def full(steps, img, name, flash=False):
    img.save(FRAME)
    run_step(steps, name + ":clear", fbink.clear_args(flash=flash))
    run_step(steps, name + ":image", fbink.image_args(FRAME, 0, 0))


def partial(steps, img, region, waveform, name):
    top, left, width, height = region
    img.crop((left, top, left + width, top + height)).save(CROP)
    run_step(steps, name + ":write", fbink.image_args(CROP, left, top, norefresh=True))
    run_step(steps, name + ":refresh", fbink.refresh_args(top, left, width, height, waveform))


def main():
    steps = []
    prev = build_frame(0)
    full(steps, prev, "full-1")

    curr = build_frame(1)
    bbox = framediff.changed_bbox(prev, curr)
    steps.append({
        "step": "diff-1",
        "bbox": list(bbox) if bbox else None,
        "area": framediff.changed_area(bbox),
        "has_gray": framediff.region_has_gray(curr, bbox) if bbox else False,
    })
    partial(steps, curr, TIME_REGION, "DU", "time-du")

    curr2 = build_frame(2)
    partial(steps, curr2, GRAY_REGION, "GC16", "gray-gc16")

    for i in range(3, 8):
        partial(steps, build_frame(i), TIME_REGION, "DU", "repeat-%d" % i)

    full(steps, build_frame(8), "full-2-flash", flash=True)

    result = {
        "time_region": list(TIME_REGION),
        "gray_region": list(GRAY_REGION),
        "steps": steps,
        "ok": all(s.get("rc", 0) == 0 for s in steps),
    }
    if os.path.isdir("/data/logs"):
        with open(LOG, "w") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: 写宿主侧探针脚本与默认屏幕配置**

创建 `device/bin/probe-refresh.sh`：

```sh
#!/bin/sh
# 验证项 8：停掉守护进程与 framework，在 chroot 里跑刷新标定，结束后把 framework 启回来。
# 用法：sh /mnt/us/infoscreen/bin/probe-refresh.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/infoscreen.sh" stop
run framework_stop
run sleep 3
run sh "$BASE/bin/mount-rootfs.sh"
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_refresh.py
run framework_start
```

创建 `device/config/screen.default.json`：

```json
{
  "waveform_bw": "DU",
  "waveform_gray": "GC16",
  "full_refresh_min": 10,
  "full_refresh_flash": false
}
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_framediff.py` 4 个用例通过；`test_scripts.py` 覆盖 12 个脚本。

- [ ] **Step 7: 部署并触发**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/probe-refresh.sh "$DST/bin/"
cp /mnt/b/workdir/kindle/device/app/framediff.py /mnt/b/workdir/kindle/device/app/probe_refresh.py "$DST/app/"
mkdir -p "$DST/config"
cp /mnt/b/workdir/kindle/device/config/screen.default.json "$DST/config/"
printf 'probe-refresh\n' > "$DST/data/next-action"
```

弹出 USB，打开触发页。**整个过程约 30 秒，全程盯着屏幕**：会看到整屏刷新 → 局部区域更新 → 连续 5 次局部更新 → 最后一次带闪烁的整屏刷新。

- [ ] **Step 8: 读回耗时并判断观感**

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/probe_refresh.json
```

Expected: 所有 step 的 `rc` 为 0；`diff-1` 的 `bbox` 非空、`has_gray` 为 true（因为灰度块也变了）；局部刷新每步 `sec` 在 0.1–1.5 秒之间，全刷在 1–4 秒之间。

人眼判断（记录到报告）：

- 局部刷新后的文字边缘清晰、没有明显残影 → 用默认配置（`DU` / `GC16` / 10 分钟全刷）。
- 局部刷新有残影或灰度块发脏 → 改成更保守的配置，把 `device/config/screen.default.json` 改成：

```json
{
  "waveform_bw": "GC16",
  "waveform_gray": "GC16",
  "full_refresh_min": 5,
  "full_refresh_flash": true
}
```

然后重新拷到设备并生效：

```bash
cp /mnt/b/workdir/kindle/device/config/screen.default.json /media/zhijuhuang/KINDLE/infoscreen/data/screen.json
```

（默认配置也要放一份到 `/mnt/us/infoscreen/data/screen.json`，计划 B 的 `screen.py` 会读它；上面的命令在选默认配置时同样要执行一次。）

- [ ] **Step 9: 记录结论**

把验证报告第 8 行 `未验证` 换成实际结论（通过 / 失败 + 局部刷新与全刷的耗时）；「标定与选择记录」里写清最终选的波形与全刷间隔。

- [ ] **Step 10: Commit**

```bash
git add device/app/framediff.py device/app/probe_refresh.py device/bin/probe-refresh.sh device/config/screen.default.json tests/test_framediff.py
git commit -m "feat: 帧差计算与刷新观感标定（DU / GC16 / 全刷间隔）"
```

---

### Task 9: 电源键休眠 / 唤醒（验证项 9）

**Files:** 无新文件（用 Task 7 的守护进程与 `render.log` 观察）

- [ ] **Step 1: 确认守护进程在信息屏模式运行**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
printf 'info\n' > "$DST/data/mode"
printf 'start\n' > "$DST/data/next-action"
```

弹出 USB，打开触发页，等屏幕变成测试图（约 15 秒）。

- [ ] **Step 2: 记下当前时间，然后按电源键休眠**

短按一次电源键（Paperwhite 3：短按 = 休眠 / 唤醒）。记下按下的时刻（精确到分）。等 3 分钟。

- [ ] **Step 3: 再按一次电源键唤醒**

记下唤醒时刻。等 60 秒，看屏幕上的时间是否已经更新。

- [ ] **Step 4: 读渲染日志**

重新插 USB：

```bash
tail -20 /media/zhijuhuang/KINDLE/infoscreen/data/logs/render.log
```

Expected: 休眠期间没有新的 `render` 行；唤醒后 30 秒内出现新的 `render` 行，且屏幕上的时间与实际时间一致。

- [ ] **Step 5: 记录结论**

把验证报告第 9 行 `未验证` 换成实际结论，三种情况都算可接受，但要写清是哪一种：

1. 能休眠、唤醒后自动重绘 → 通过。
2. 停掉 framework 后电源键不休眠（屏幕一直亮）→ 记为「不休眠，屏幕常亮」，符合设计文档「v1 不做自动休眠」的前提，可用。
3. 能休眠但唤醒后不重绘 → 记为已知限制；计划 B 的主循环要加「时间跳变检测 → 立即全刷」来补。

- [ ] **Step 6: Commit（只提交报告）**

```bash
git add docs/superpowers/verification/2026-12-31-device-verification.md
git commit -m "docs: 记录电源键休眠 / 唤醒验证结论"
```

---

### Task 10: 开机自启（upstart）

**Files:**
- Create: `device/upstart/infoscreen.conf`
- Create: `device/bin/install-autostart.sh`
- Modify: `device/bin/dispatch.sh`

- [ ] **Step 1: 写 upstart 任务**

创建 `device/upstart/infoscreen.conf`：

```
# 信息屏开机自启：等 /mnt/us 挂好再启动宿主侧包装循环。
description "Kindle info screen"

start on startup

script
  i=0
  while [ $i -lt 60 ] && [ ! -f /mnt/us/infoscreen/alpine.img ]; do
    sleep 1
    i=$((i + 1))
  done
  exec /bin/sh /mnt/us/infoscreen/bin/infoscreen.sh start
end script
```

- [ ] **Step 2: 写安装 / 卸载脚本**

创建 `device/bin/install-autostart.sh`：

```sh
#!/bin/sh
# 安装 / 删除开机自启：mntroot rw 后写 /etc/upstart/infoscreen.conf，再 mntroot ro。
# 用法：sh /mnt/us/infoscreen/bin/install-autostart.sh install|remove [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
SRC=$BASE/upstart/infoscreen.conf
DST=/etc/upstart/infoscreen.conf

DRY=0
for a in "$@"; do
  [ "$a" = "--dry-run" ] && DRY=1
done
CMD=${1:-install}
[ "$CMD" = "--dry-run" ] && CMD=install

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

case "$CMD" in
  install)
    run mntroot rw
    run cp "$SRC" "$DST"
    run mntroot ro
    echo "[autostart] 已安装 $DST"
    ;;
  remove)
    run mntroot rw
    run rm -f "$DST"
    run mntroot ro
    echo "[autostart] 已删除 $DST"
    ;;
  *)
    echo "用法：install-autostart.sh install|remove" >&2
    exit 1
    ;;
esac
```

- [ ] **Step 3: 给派发脚本补上自启动作**

把 `device/bin/dispatch.sh` 整个替换成下面这版（只多了 `install-autostart` / `remove-autostart` 两个动作）：

```sh
#!/bin/sh
# 由 trigger.html 触发：读 /mnt/us/infoscreen/data/next-action，执行对应脚本。
# 用法：sh /mnt/us/infoscreen/bin/dispatch.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

action=$(cat "$BASE/data/next-action" 2>/dev/null || echo bootstrap)
script=""
arg=""
case "$action" in
  bootstrap) script=$BASE/bootstrap/bootstrap.sh ;;
  mount) script=$BASE/bin/mount-rootfs.sh ;;
  probe-env) script=$BASE/bin/probe-env.sh ;;
  probe-fbink) script=$BASE/bin/probe-fbink.sh ;;
  probe-touch) script=$BASE/bin/probe-touch.sh ;;
  probe-framework) script=$BASE/bin/probe-framework.sh ;;
  probe-refresh) script=$BASE/bin/probe-refresh.sh ;;
  install-fbink-fallback) script=$BASE/bin/install-fbink-fallback.sh ;;
  install-autostart) script=$BASE/bin/install-autostart.sh; arg=install ;;
  remove-autostart) script=$BASE/bin/install-autostart.sh; arg=remove ;;
  start) script=$BASE/bin/infoscreen.sh; arg=start ;;
  stop) script=$BASE/bin/infoscreen.sh; arg=stop ;;
  *) echo "未知动作：$action" >&2; exit 1 ;;
esac

echo "[dispatch] action=$action script=$script arg=$arg"
if [ -n "$arg" ]; then
  run sh "$script" "$arg"
else
  run sh "$script"
fi
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_scripts.py` 覆盖 13 个脚本。

- [ ] **Step 5: 部署并安装**

```bash
DST=/media/zhijuhuang/KINDLE/infoscreen
cp /mnt/b/workdir/kindle/device/bin/install-autostart.sh /mnt/b/workdir/kindle/device/bin/dispatch.sh "$DST/bin/"
mkdir -p "$DST/upstart"
cp /mnt/b/workdir/kindle/device/upstart/infoscreen.conf "$DST/upstart/"
printf 'install-autostart\n' > "$DST/data/next-action"
```

弹出 USB，打开触发页。然后插回 USB 确认：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/logs/dispatch.out
```

Expected: 最后一行是 `[autostart] 已安装 /etc/upstart/infoscreen.conf`。（`/etc` 在设备内部，USB 上看不到，靠这行日志确认。）

- [ ] **Step 6: 重启设备验证自启**

把 `next-action` 写回 `start`（这样万一自启没起来，手动触发一次就能恢复）：

```bash
printf 'start\n' > /media/zhijuhuang/KINDLE/infoscreen/data/next-action
```

弹出 USB，然后长按电源键选「重新启动」。

Expected: 重启后 60–120 秒内屏幕自动变成测试图（信息屏模式），不需要任何手动操作。

再验证 API：

```bash
cat /media/zhijuhuang/KINDLE/infoscreen/data/logs/addr.txt
curl -s "http://<上面的IP>:8080/healthz"; echo
```

Expected: `{"mode": "info", "pid": ..., "now": "..."}`。

失败时的回退：自启没起来 → 用触发页手动 `start`，并把结论写进报告（v1 先靠手动启动，计划 B 再考虑 KUAL 菜单项）。

- [ ] **Step 7: 记录结论**

在验证报告末尾追加一节：

```markdown
## 开机自启

- upstart 任务：/etc/upstart/infoscreen.conf（已安装 / 未安装）
- 重启后是否自动进入信息屏：是 / 否（耗时约 N 秒）
- 备注：（失败时写清卡在哪一步、用了哪条回退）
```

- [ ] **Step 8: Commit**

```bash
git add device/upstart/infoscreen.conf device/bin/install-autostart.sh device/bin/dispatch.sh docs/superpowers/verification
git commit -m "feat: upstart 开机自启（等 /mnt/us 就绪后启动包装循环）"
```

---

### Task 11: 部署脚本与验证收口

**Files:**
- Create: `tools/deploy.sh`
- Modify: `docs/superpowers/verification/2026-12-31-device-verification.md`

- [ ] **Step 1: 写部署脚本**

创建 `tools/deploy.sh`：

```sh
#!/bin/sh
# 把仓库里的设备文件拷到 Kindle（USB 挂载点）。不会覆盖 /mnt/us/infoscreen/data（用户数据）。
# 用法：sh tools/deploy.sh [--with-image] [--dry-run]
# 挂载点可用 INFOSCREEN_USB 覆盖；镜像目录可用 INFOSCREEN_BUILD_DIR 覆盖。
set -eu

REPO=$(cd "$(dirname "$0")/.." && pwd)
USB=${INFOSCREEN_USB:-/media/zhijuhuang/KINDLE}
DST=$USB/infoscreen
BUILD=${INFOSCREEN_BUILD_DIR:-$HOME/kindle-build}

DRY=0
WITH_IMAGE=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --with-image) WITH_IMAGE=1 ;;
    *) echo "未知参数：$a" >&2; exit 1 ;;
  esac
done

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run mkdir -p "$DST/bin" "$DST/app" "$DST/bootstrap" "$DST/upstart" "$DST/config" "$DST/data/logs" "$DST/push"
run cp "$REPO"/device/bin/*.sh "$REPO"/device/bin/framework.lib "$DST/bin/"
run cp "$REPO"/device/app/*.py "$DST/app/"
run cp "$REPO"/device/bootstrap/trigger.html "$DST/bootstrap/"
run cp "$REPO"/device/upstart/infoscreen.conf "$DST/upstart/"
run cp "$REPO"/device/config/screen.default.json "$DST/config/"
if [ "$WITH_IMAGE" = 1 ]; then
  run cp "$BUILD/alpine.img" "$DST/alpine.img"
fi
run ls -l "$DST/bin" "$DST/app"
echo "[deploy] 完成：$DST"
```

- [ ] **Step 2: 运行测试，确认通过**

Run: `cd /mnt/b/workdir/kindle && python3 -m pytest tests/ -v`
Expected: PASS —— `test_scripts.py` 覆盖 14 个脚本（含 `tools/deploy.sh` 的 dry-run）。

- [ ] **Step 3: 用部署脚本做一次完整部署**

```bash
cd /mnt/b/workdir/kindle
sh tools/deploy.sh --dry-run
sh tools/deploy.sh
```

Expected: dry-run 输出第一行 `# dry-run`；真实部署最后一行 `[deploy] 完成：/media/zhijuhuang/KINDLE/infoscreen`，`bin/` 下 13 个文件（12 个 `.sh` + `framework.lib`）、`app/` 下 9 个 `.py`。

- [ ] **Step 4: 汇总验证报告**

把 `docs/superpowers/verification/2026-12-31-device-verification.md` 里所有 `未验证` 换成实际结论，确认 10 行都有结论，并在文件末尾追加：

```markdown
## 结论与对后续计划的影响

- 全部通过 / 存在回退（列出哪几项用了回退、回了什么）
- 触摸标定文件：/mnt/us/infoscreen/data/touch.json（存在 / 不存在）
- 屏幕刷新配置：/mnt/us/infoscreen/data/screen.json（波形与全刷间隔写在这里）
- 对计划 B 的约束：（例如：触摸不可用 → 不做触摸线程；`setsid` 不足 → 包装循环由 upstart 启动）
```

- [ ] **Step 5: 决定是否可以进入计划 B**

对照设计文档第 13 节：10 项里如果有**没有通过且没有可用回退**的项，停下来先解决它；否则进入计划 B（守护进程、渲染、HTTP API、投送）。

- [ ] **Step 6: Commit**

```bash
git add tools/deploy.sh docs/superpowers/verification
git commit -m "feat: 部署脚本；完成设备验证报告"
```

---

## 自查记录（写计划时已核对）

- **设计文档覆盖**：第 5 节（rootfs / 软件包 / 构建部署 / 调 fbink / 路径）→ Task 2、3、4；第 12 节（开机自启、日志）→ Task 7、10；第 13 节 10 个验证项 → Task 1（0）、3（1）、4（2）、5（3）、6（4、5、6 前半）、7（6、7）、8（8）、9（9）。第 6–11 节（页面、触摸命中区、渲染、API、管理页、MCP）不在本计划范围，由计划 B / C 实现。
- **与设计文档的两处有意偏差**（已在计划里写明原因）：
  1. 应用代码放 vfat `/mnt/us/infoscreen/app` 并 bind 到 chroot 的 `/app`，不在镜像里——改代码不用重做 512 MB 镜像。
  2. `main.py` 在本计划里是最小实现（只验证模式切换协议），计划 B 整体替换。
- **占位符检查**：每个代码步骤都给了完整文件内容；「记录结论」类步骤给了必须写进报告的具体字段。
- **类型与命名一致性**：`fbink.py` 的 `clear_args / image_args / refresh_args / run` 在 Task 4、5、8 里用法一致；`modefile.py` 的 `MODE_INFO / MODE_READ / EXIT_SWITCH / valid / other / read_mode / write_mode` 在 Task 7 的 `main.py` 与 `infoscreen.sh` 里一致；`touchmap.py` 的 `fit_affine / apply_affine / save` 在 Task 5 的探针里一致；`/data/mode`、`/data/touch.json`、`/data/screen.json`、`/data/logs/*` 的路径在所有脚本里一致。
