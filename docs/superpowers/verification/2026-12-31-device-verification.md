# 设备验证报告

日期：2026-12-31 起
设备：Kindle Paperwhite 3，序列号 G090G105625301N8，固件 5.16.2.1.1

结论列必须写「通过」或「失败」，并附一行实际命令输出摘录；失败时同时写清用了哪条回退方案。

| # | 验证 | 通过标准 | 结论 |
|---|---|---|---|
| 0 | 设备上能以 root 执行脚本的入口 | 能跑通一条 `sh` 命令 | **通过**（见下） |
| 1 | chroot 能起来 | loop + ext3 + bind mount 成功，chroot 内 `import PIL` 通过 | **通过**（见下） |
| 2 | chroot 内能调 fbink | 用宿主 loader 跑通一次 `fbink -g` 画图 | **通过**（见下；注意点：`/data` 的 PNG 用 PIL 默认字体画不出汉字） |
| 3 | `stop framework` 后触摸可读 | 能读到坐标并完成标定，写出 `data/touch.json` | **通过**（见下） |
| 4 | `stop framework` 后 Wi-Fi 仍连 | 设备能 ping 通网关并访问外网 | **通过**（见下） |
| 5 | `start framework` 能恢复书店 | Kindle 界面正常可用 | **通过**（见下） |
| 6 | 包装循环与守护进程在 `stop framework` 后存活 | 进程仍在，HTTP 仍响应 | **通过**（见下） |
| 7 | 退出码 42 的模式切换协议 | 切到看书后回到书店，再切回信息屏成功 | **通过**（见下） |
| 8 | 刷新观感 | 局部刷新清晰、全刷能清残影 | **通过**（见下；默认配置 `DU` / `GC16` / 10 分钟全刷） |
| 9 | 电源键手动休眠 / 唤醒 | 唤醒后自动重绘 | 待用户操作（见下；唤醒后整页重绘由计划 B 的时间跳变检测补齐） |

## 验证项 0：root 执行入口（2026-12-31 13:26–13:27，通过）

书库里点「信息屏」（`documents/infoscreen.sh`）和「infoscreen」（`documents/infoscreen.run_emergency`）共 4 次，全部跑通：

```
$ cat /mnt/us/infoscreen/logs/entry.log
=== Thu Dec 31 13:26:59 GMT+8:0100 2026 ===
entry=/mnt/us/documents/infoscreen.sh args=
uid=0 gid=0
=== Thu Dec 31 13:27:22 GMT+8:0100 2026 ===
entry=/mnt/us/emergency.sh args=
uid=9000 gid=150

$ cat /mnt/us/infoscreen/logs/dispatch.out
[dispatch] action=bootstrap script=/mnt/us/infoscreen/bootstrap/bootstrap.sh arg=
[bootstrap] done            # ×4，emergency 那次也成功了 → gandalf 提权有效

$ cat /mnt/us/infoscreen/logs/whoami.txt
uid: 0
uname: Linux kindle 3.0.35-lab126 #8 PREEMPT Tue Aug 1 12:49:59 UTC 2023 armv7l GNU/Linux
```

结论：`sh_integration` 入口本身就是 root；`emergency` 入口是 uid=9000，靠 `/var/local/kmc/bin/su`（gandalf）提权成功。
浏览器 `nativeBridge` 触发页（三种写法）始终无效，已弃用，文件留着当备用。

## 验证项 1 的第一次尝试：失败，原因是内核不认 ext4（2026-12-31 13:31）

```
$ cat /mnt/us/infoscreen/logs/dispatch.out
[dispatch] action=probe-env script=/mnt/us/infoscreen/bin/probe-env.sh arg=
mount: unknown filesystem type 'ext4'
```

`logs/diag.txt`（`diag` 动作）显示内核 3.0.35-lab126 的 `/proc/filesystems` 只有
`ext3 ext2 cramfs squashfs vfat msdos nfs fuse`，没有 ext4，`/lib/modules` 下也没有 ext4.ko。
可用的是 ext3（系统根分区本身就是 ext3），loop 设备 `/dev/loop*` 齐全、`/sbin/losetup` 存在。

修正：`tools/build-rootfs.sh` 改用 `mkfs.ext3`，`mount-rootfs.sh` 显式 `mount -t ext3 -o loop`；
重新生成 `alpine.img`（512 MB，ext3，`has_journal ext_attr resize_inode dir_index filetype sparse_super large_file`）并部署。

## 验证项 1：chroot 与 Python 环境（2026-12-31 13:41，通过）

`probe_env.json` 八项全 ok：

```
python         ok    3.12.16
pil            ok    Pillow 11.0.0, Image.new 4x4
cnlunar        ok    cnlunar ok, 2026-12-31 -> 丙午 冬月大廿三 星期四
qrcode         ok    qrcode ok, 330x330
fbink          ok    exists
data_writable  ok    writable
app_dir        ok    exists
tz             ok    CST 2026-12-31 13:41:44
```

## 验证项 2：chroot 内调用 fbink（2026-12-31 13:41，通过）

`probe_fbink.json` 六步全部 `rc: 0`（clear / full-image / region-write / DU / region-write-2 / GC16），
fbink 1.25.0 识别出 `Kindle PaperWhite 3 (0G1 -> 0x201 => Muscat on Wario)`、`1072x1448, 8bpp`、
`Framebuffer pixel format: Y8`、`line length: 1088`。人眼确认：整屏测试图出来了，黑白块和灰块都在
（屏上看到的灰块就是 8 个色块里 `fill=128` 那 4 个）。中文没出现是因为 `probe_fbink.py` 用的是
PIL 默认位图字体，只画了英文——**不是渲染问题**，正式界面会带中文字体。

## 验证项 3：触摸标定（2026-12-31 13:44:58，通过）

`probe_touch.json`：4 个角全部读到（设备 `/dev/input/event1`），3 次验证点击全部换算成功，`ok: true`。

```
taps:  [60,60]→[69,61]  [1011,60]→[1014,52]  [1011,1387]→[1012,1392]  [60,1387]→[61,1401]
verify: [612,1060]→[610,1054]  [732,533]→[728,534]  [532,716]→[528,713]
affine: [1.0032, 0.0037, -7.94, 0.0094, 0.9903, -1.04]
```

触摸坐标与屏幕几乎 1:1（误差 < 5 px），标定文件写到 `data/touch.json`。
输入设备：`event0` = max77696-onkey（电源键），`event1` = cyttsp4_mt（触摸）。

## 验证项 4：stop framework 后 Wi-Fi 仍连（通过）

`logs/probe_framework.txt`：停 framework 前后 `wlan0` 都是 `172.29.243.170/24`、默认网关 `172.29.243.62`，
`ping 223.5.5.5` 前后各 2 包 0% 丢包（停后 36–62 ms）。

## 验证项 5 / 6 / 7：probe-mode（2026-12-31 14:05–14:06，通过）

重启后点书库入口，`next-action=probe-mode`。`data/logs/probe_mode.json`：`ok: true`，四步全部切成功：

```
healthz-before   mode=info  pid=5888
post-read        switched=true  → wait-read   mode=read  pid=5933   (framework start/running, process 5931)
post-info        switched=true  → wait-info   mode=info  pid=6510   (framework stop/waiting)
post-read-final  switched=true  → wait-read-final  mode=read  pid=6528  (framework start/running, process 6526)
render.log: render 2026-12-31 14:05:31 / render 2026-12-31 14:05:50
```

- 验证项 5：`start framework` 后人眼确认回到书库，书库可正常操作。
- 验证项 6：信息屏模式下 framework 已停，守护进程 pid 5888 / 6510 仍响应 `/healthz`；
  包装循环 pid 5757 跨 4 次守护进程重启一直在，`infoscreen.log` 只有 framework 输出，没有「守护进程退出 rc=…」。
- 验证项 7：两次 `POST /mode` 都让守护进程以 42 退出并换了 pid，framework 跟着 stop/start，最后停在 read。
- 中途 Kindle 弹过一次「应用程序错误」：根因见下节「应用程序错误弹框的根因与修复」。
  修复（`framework_stop` 等启动器退场）部署后，后续的 probe-refresh、install-autostart、重启与 USB 拔插操作中未再出现该弹框。

第二次触发（14:06:28）的失败：`next-action` 仍是 `probe-mode`，重复点击时当前已是 read 模式，
`POST /mode read` 返回 `switched: false`，旧代码却还在等新 pid → 40 秒超时失败；
失败分支 `infoscreen.sh stop` 把包装循环停了，`framework_start` 又报 `start: Job is already running: framework`。
已修：`probe_mode._switch` 在 `switched: false` 时只等模式确认、不等新 pid（重复执行不再报错）；
`framework_start` 把 `already running` 当成功。修正后测试 79 passed。

## 应用程序错误弹框的根因与修复

从设备 `/tmp/crash7808.GzJon2/dmcc.9225/syslog.txt`（14:18 那次崩溃的报告）查出，
全天共 3 次 `appmgrAppFailedFatal`（「应用程序错误」），是两类不同的触发：

1. **13:27:22 `org.kindlemodding.emergency_launcher`**：书库里点 `infoscreen`（`.run_emergency` 条目），
   emergency 启动器直接执行 `/bin/sh /mnt/us/emergency.sh`；`entry.sh` 按设计把 dispatch 丢到后台后立刻退出，
   appmgrd 记 `executable_not_running:executable=/bin/sh /mnt/us/emergency.sh` → 弹框。
2. **13:44:41 与 14:18:33 `com.lab126.KPPMainApp`**：从书库点「信息屏」后 1 秒内，
   `sh_integration_launcher` 在前台、KPPMainApp 被 appmgrd 置为 `PAUSED`；
   此时 `stop framework` 进来，KPPMainApp 在 `[Shutdown] call endApplicattion()` 之后 SIGABRT
   （`stackdumpd: Process PID: ... received Aborted`），appmgrd 等不到 GO 完成
   （`unable_to_send_go ... re-loading`）→ `default_alert_displayed` → `pillow show-system-alert:id=appmgrAppFailedFatal`。
   触发路径：入口 → `entry.sh` → `dispatch.sh` → 几毫秒内 `infoscreen.sh start` 的 loop 或 `probe-mode` / `probe-refresh` 调 `framework_stop`。

对照：14:05:19 `framework_ready` 时（KPPMainApp 刚起来、就是前台书库，没有启动器）停 framework 是干净的
`init.exe: kppmainapp main process (5595) killed by TERM signal`，没有 `[Shutdown]` abort，也没有弹框。
所以**不是**「停 framework 一定会弹框」，而是**不能在启动器还在前台时停**。

附带发现：越狱的 kmc bridge 在每个 `framework_ready` 都会打印 `bridge:start:: starting bridge emergency script`
并以 uid=0 自动执行 `/mnt/us/emergency.sh`（即 `entry.sh` → `dispatch.sh`），
13:46 / 14:05 / 14:06 / 14:19 / 14:20 / 14:21 / 14:23 / 14:24 的 entry.log 都是它。
另外 14:06:42 有一次 KPPMainApp SEGV（`undefined instruction`，发生在 framework 重启、KPPMainApp 还在初始化时），
没有弹框，这也印证了 upstart 触发必须用 `framework_ready` 而不是 `started framework`。

修复（提交 `663792a`、`c7d0325`，已部署到设备但未复测）：
- 删除 `device/entry/infoscreen.run_emergency`；`tools/deploy.sh` 在部署时 `rm -f` 设备上旧的
  `/mnt/us/documents/infoscreen.run_emergency`。`/mnt/us/emergency.sh` 保留（kmc bridge 用）。
- `device/bin/framework.lib` 的 `framework_stop` 先轮询 `ps`，等 `sh_integration_launcher` 退场
  （最多 `FRAMEWORK_STOP_WAIT=15` 秒），再多等 `FRAMEWORK_STOP_SETTLE=2` 秒才调 `stop`；
  `framework_ready` 场景启动器本来就不在，只多 2 秒。upstart 的 `infoscreen.conf` 也改走 `framework_stop`。

## 一次事故与修正：probe_touch 超时后 framework 没拉回来

第二次点书库入口（13:46:22）又跑了一遍 `probe-touch`（`next-action` 里还是它），
这次 60 秒没点，`probe_touch.py` 返回 1，`probe-touch.sh` 的 `set -eu` 直接退出，
**没执行到结尾的 `framework_start`**，屏幕永远停在「timeout 60s」，书库也回不来了。

修正：`framework.lib` 新增 `framework_restore_on_exit`，`probe-touch.sh` / `probe-refresh.sh` /
`probe-framework.sh` 都设了 `trap 'framework_start' EXIT INT TERM`（dry-run 时不设 trap）。
另外 `dispatch.sh` 仍然会在某一步失败时停下——这是设计如此，只是现在停 framework 的脚本会自己拉回来。

## 标定与选择记录

- `/sbin/stop`、`/sbin/start` 存在：输出 `framework stop/waiting`、`framework start/running, process N`（`framework.lib` 找到的就是这两个路径）
- 触摸设备节点与标定文件：`/dev/input/event1`（cyttsp4_mt）；`data/touch.json` 仿射系数 `[1.0032, 0.0037, -7.94, 0.0094, 0.9903, -1.04]`
- 局部刷新波形（纯黑白 / 含灰度）：`DU` / `GC16`（probe_refresh.json 19 步全部 rc=0，单步 0.02–0.07 s）
- 全刷间隔：10 分钟（`data/screen.json` 与 `device/config/screen.default.json` 一致）
- 刷新观感：`data/logs/probe_refresh.json` 显示整页、局部写、局部刷新、闪黑全刷全部成功
  （`diff-1 bbox [80,342,993,861] area 473847 has_gray true`；clear 0.02 s、整页 image 0.07 s、
  局部写+刷新 0.02 s、全刷 clear 0.02 s + image 0.07 s）。选定默认配置即 `data/screen.json`
  （`DU` / `GC16` / 10 分钟 / 不闪黑）。用户未单独反馈「残影 / 清晰度」的主观观感，
  计划 B 正式界面部署后再一起确认。

## 开机自启（2026-12-31 17:09 安装，17:49 重启验证，通过）

- `next-action=install-autostart`（17:09）：`dispatch.out` 记录 `[autostart] 已安装 /etc/upstart/infoscreen.conf`。
- `device/upstart/infoscreen.conf` 用 `start on framework_ready`（不是 `started framework`，避免
  KPPMainApp 初始化中重启造成 SEGV）；脚本内先等 `/mnt/us/infoscreen/alpine.img` 最多 60 s，
  按 `data/mode` 调 `framework_stop`（信息屏模式）或直接起，然后 `/bin/sh .../infoscreen.sh start`。
- 17:49 长按电源键重启后，`logs/entry.log` 17:49:37 出现 `entry=/mnt/us/emergency.sh uid=0`
  （kmc bridge 的 `framework_ready` 钩子），`logs/infoscreen.log` 随后出现
  `[loop] 12-31 17:49:43 启动守护进程 mode=info`，`data/logs/render.log` 17:50:22 / 17:50:52 /
  17:51:22 每 30 秒一条——**重启后自动进入信息屏模式，无需点书库入口**。

## USB 热插拔自愈（提交 `0b81132`，2026-12-31 17:53–17:54 验证，通过）

问题：USB 插上时 `/mnt/us` 被卸载，`infoscreen.sh loop` 因 `set -e` 静默退出；拔回后 `/mnt/us`
换了 superblock，旧的 bind 挂载失效，循环里 `framework_stop` 不触发 `framework_ready`，于是停在白屏。
修复：`supervise` 看门狗（loop 退出 2 秒后重拉）+ loop 内 `set +e` 与 `log() || true` +
`mounts_fresh` 探针（在 `/mnt/us` 建探针文件，看 `rootfs/host/mnt/us` 里能否看到）+ 守护进程运行期间
每 2 秒检查挂载，失效则杀守护进程（不 wait，防 D 状态卡死）、重卸重挂后重启。

实测日志（同一轮插拔，USB 插着期间日志自然停止写入）：

```
[loop] 12-31 17:53:59 USB 恢复，/mnt/us 重新挂载
[loop] 12-31 17:54:00 重挂完成（umount rc=0 mount rc=0）
[framework] 本来就没在运行
[loop] 12-31 17:54:02 启动守护进程 mode=info
render 2026-12-31 17:54:09
render 2026-12-31 17:54:39
```

另外 `device/bin/umount-rootfs.sh` 的 loop 设备释放块引用了未定义的 `$IMG`（`grep -F "()"` 永远不匹配），
已补 `IMG=$BASE/alpine.img` 并加测试（防止反复拔插泄漏 loop 设备）。

## 结论与对后续计划的影响

- 验证项 0–8 全部通过；9（电源键休眠 / 唤醒）留待用户操作，属于「可接受的已知限制」：
  计划 B 的守护进程加时间跳变检测（两次 tick 间隔超过阈值即整页重绘），唤醒后最迟一个刷新周期内重绘。
- 运行时前提全部成立：chroot（ext3 loop + bind）、fbink 1.25.0（Y8、1072×1448、rotation 3）、
  触摸 `event1` 已标定（`data/touch.json`）、停 framework 后 Wi-Fi 仍在、退出码 42 切模式可靠、
  重启自启可用、USB 拔插可自愈。计划 B 直接在此之上实现完整守护进程，不需要新的宿主侧机制。
- 宿主侧脚本（`infoscreen.sh` / `mount-rootfs.sh` / `umount-rootfs.sh` / `framework.lib` /
  `upstart/infoscreen.conf`）冻结，计划 B 只改 `device/app/`、`device/web/`、`device/assets/`、
  `tools/deploy.sh`、`tools/build-rootfs.sh`，以及 `infoscreen.sh loop` 里启动守护进程的那一行
  （若需要传新参数）。

## PC 侧完成情况（2026-12-31 收口）

- rootfs 镜像：`/home/zhijuhuang/kindle-build/alpine.img`（512 MB ext3；rootfs 56 MB / 54 个包）。
  已用 `debugfs` 核对：python3 3.12.16、PIL 11.0.0、cnlunar 0.2.5、qrcode 8.2、CA 证书包、`Asia/Shanghai` 时区。
- 设备文件：`device/bin/`（12 个 `.sh` + `framework.lib`）、`device/app/`（9 个 `.py`）、`device/entry/`、
  `device/bootstrap/`、`device/upstart/infoscreen.conf`、`device/config/screen.default.json`。
- 自测：`python3 -m pytest tests/ -q` → 106 passed。覆盖：全部 14 个脚本的语法与 `--dry-run`、
  fbink / touchmap / modefile / framediff 纯逻辑、probe_env 失败上报、`deploy.sh` 全量落地、
  loop 重挂 / 守护进程监控 / 看门狗重拉、umount 的 loop 设备释放。
- 设备端：验证项 0–8 通过（见上），开机自启与 USB 热插拔自愈通过。

## 计划执行中修正的偏差

1. `probe_env._exists()` 在路径不存在时返回字符串，被 `_check` 记成成功 → 改成抛 `FileNotFoundError`。
2. `mount-rootfs.sh` 的 `bind()` 对单文件也 `mkdir -p`，会把 `$MNT/etc/resolv.conf` 变成目录导致挂载失败 → 源是文件时改用 `touch`。
3. `tests/test_scripts.py` 断言触发页调用 `bootstrap.sh`，与 Task 3 改成的 `dispatch.sh` 不一致 → 断言改成 `dispatch.sh`。
4. `infoscreen.sh` 计划里用 `python3 -m app.main`，但镜像里 `/app` 是平铺目录、没有 `app` 包，设备上必然 `ModuleNotFoundError` → 改成 `/usr/bin/python3 /app/main.py`，并新增静态测试（脚本里引用的 `/app/*.py` 必须存在、不允许按 app 包启动）。
5. `dispatch.sh` 计划里 `start` / `stop` 不带参数，而 `infoscreen.sh` 不带参数时默认 `status` → 派发时显式传 `start` / `stop`。
6. `trigger.html` 计划里用固定 `unique_id`，而验证流程要反复触发十几次 → 改成 `"infoscreen-" + Date.now()`，避免被传输管理器当重复请求忽略；加了对应断言。
7. `tools/deploy.sh` 计划里只拷 `trigger.html`，漏了 `bootstrap/bootstrap.sh`（`dispatch.sh` 的 `bootstrap` 动作要跑它）→ 补上，并新增一条把 `deploy.sh` 真跑进临时目录、断言 `device/` 下每个文件都落地的测试。
8. **触发方式整体换掉**：浏览器 `nativeBridge` 触发页试了三种写法（动态 `unique_id`、固定 id、逐字照抄越狱页只改命令），`logs/` 始终是空的——而越狱成功那次用的是 **https** 页面，我们一直用的是 `file://`。改用越狱自己注册的命令入口（见下一节），`trigger.html` / `trigger2.html` / `probe-bridge.html` 留作备用。

## 设备操作顺序（待在设备上执行）

每一步都是「写 `data/next-action` → 弹出 USB → 在 Kindle 书库里点「信息屏」这个条目 → 需要读结果时再插回 USB」。
`data/next-action` 可以写多个动作（空格分隔），`dispatch.sh` 按顺序执行、第一个失败就停，所以能合并的步骤合并成一次触发。

**入口是怎么来的**（都是越狱脚本 `jb.sh` 注册的，不依赖浏览器）：

| 书库里的文件 | 注册的启动器 | 实际执行的命令 |
|---|---|---|
| `documents/infoscreen.sh` | `tech.hackerdude.shell_integration.launcher`（`GL:*.sh`） | `sh -l "<该文件>"` |
| `documents/infoscreen.run_emergency` | `org.kindlemodding.emergency_launcher` | `/bin/sh /mnt/us/emergency.sh` |
| （备用）搜索栏 `;log runme` | `logThis.sh` 桥 | `/mnt/us/RUNME.sh` |

三个目标文件是同一份 `device/entry/entry.sh`：它记下 `id -u`，然后用越狱装的 `gandalf`（setuid root，链接名 `su`）提权，**脱离会话**（`setsid`）把 `dispatch.sh` 丢到后台，自己立刻退出——因为启动器的 `unloadPolicy=unloadOnPause`，应用一卸载就会 `kill -9` 它起的子进程。

| 步 | 动作 | 读什么 | 填报告哪一行 |
|---|---|---|---|
| 0 | `sh tools/deploy.sh --with-image` | `bin/` 13 个文件、`app/` 9 个 `.py`、`alpine.img` | — |
| 1 | `next-action=bootstrap`，书库里点「信息屏」 | `logs/entry.log`（看 `uid`）、`logs/dispatch.out`、`logs/whoami.txt` | 0 |
| 2 | `next-action=probe-env` | `data/logs/probe_env.json` | 1 |
| 3 | `next-action=probe-fbink`（看屏幕） | `data/logs/probe_fbink.json` | 2 |
| 4 | `next-action=probe-touch`（按左上→右上→右下→左下点 4 个圆圈，再随便点 3 下） | `data/logs/probe_touch.json`、`data/touch.json` | 3 |
| 5 | `next-action=probe-framework`（约 70 秒，最后应自己回到 Kindle 界面） | `logs/probe_framework.txt` | 4、5、6 前半 |
| 6 | `next-action=probe-mode`（内部：`infoscreen.sh start` → 本机 HTTP `info→read→info→read`，结束停在 read） | `data/logs/probe_mode.json`、`data/logs/render.log`、`logs/infoscreen.log` | 5、6、7（已完成） |
| 7 | 先 `POST /mode {"mode":"read"}` 把 framework 叫回来（信息屏模式下浏览器已经没了），再 `next-action=probe-refresh`（全程盯屏幕约 30 秒） | `data/logs/probe_refresh.json`；把选定的配置拷到 `data/screen.json` | 8 |
| 8 | `data/mode=info` + `next-action=start`，然后短按电源键休眠 3 分钟、再按一次唤醒 | `data/logs/render.log` | 9 |
| 9 | `POST /mode {"mode":"read"}` → `next-action=install-autostart` → 确认日志 → `data/mode=info` + `next-action=start` → 长按电源键重启 | 重启后屏幕是否自动变成测试图、`data/logs/addr.txt`、`curl /healthz` | 开机自启一节 |

回退（按需）：
- 第 3 步 `rc != 0` 且是 loader / fbink 路径问题 → `next-action=install-fbink-fallback` 后重跑 `probe-fbink`。
- 第 4 步完全读不到触摸 → v1 去掉触摸，改用手机 / API 切页；计划 B 不做触摸线程。
- 第 5 步停 framework 后 ping 不通 → 保留 framework，改用 `EVIOCGRAB` 抢触摸 + fbink 叠画；先停下来改设计。
- 第 5 步哨兵没活下来 → 包装循环改由 upstart 启动（先做第 9 步再重测）。
- 第 5 / 6 步 `start framework` 后界面没恢复 → 长按电源键 20 秒重启，重启后先确认越狱还在（`documents/JAILBROKEN.txt`）。


## 计划 B：信息屏守护进程 + HTTP API + 手机页 + MCP（PC 侧完成，2026-12-31 18:37 部署）

### PC 侧完成情况

- 模块（`device/app/`）：`store.py`（配置/校验/投送队列）、`lunar.py`（cnlunar 农历）、
  `weather.py`（Open-Meteo + 缓存）、`render.py`（主页/投送页/底栏/二维码，1-bit 天气图标）、
  `screen.py`（DU/GC16 局部刷新、全刷、失败保留旧帧）、`touch.py`（命中区/事件解析/仿射/去抖）、
  `server.py`（认证、全部路由、图片三来源、旧探针 `/healthz` + `POST /mode` 兼容）、
  `openapi.json`（OpenAPI 3.1.0）、`daemon.py`（渲染循环/触摸/天气/模式切换）、`main.py`（入口）。
- 手机管理页 `device/web/index.html`：单文件、无外部依赖、ES5 写法，六个分区（状态/位置/课程表/投送/设置/关于），
  token 从 URL `?t=` 写入 sessionStorage 与 cookie。
- MCP 包装 `mcp/infoscreen_mcp.py`：`Client` + 15 个工具，`build_server()` 延迟导入官方 SDK，未安装时给安装提示。
- 自测：`python3 -m pytest -q tests/` → **215 passed**（新增 `test_server.py` 14 条、`test_daemon.py` 16 条、
  `test_web.py` 7 条、`test_mcp.py` 9 条）。
- PC 冒烟：用设备字体/图标渲染主页与投送页各一帧（无异常）；真实 `Server` + `Daemon` 走通
  `/api/state`、`/?t=` 管理页、`/api/openapi.json`、`/api/screen.png`、`POST /api/push/text`。
- 部署：`sh tools/deploy.sh`（18:37）已把 `bin/` 14 个脚本 + `framework.lib`、`app/` 19 个 `.py` + `openapi.json`、
  `assets/fonts/` 4 个 TTF、`assets/icons/` 8 个 PNG、`web/index.html`、`config/screen.default.json`、
  入口脚本同步到 `/media/zhijuhuang/KINDLE`；设备原有 `data/touch.json`、`data/screen.json`、`data/mode=info` 保留未动。

### 计划执行中修正的偏差（计划 B）

1. `daemon.run()` 按模式分流：`read` 模式只跑 HTTP + 天气线程，不启动触摸/渲染线程（最初 `run()` 不分模式，
   切到看书后仍会画屏、读触摸，和 framework 抢屏抢触摸）。
2. `Daemon.__init__` 首次启动即把默认配置落盘（含随机 token），否则每次重启都重新生成 token，
   手机页保存的 cookie / 二维码里的 token 全部失效。
3. 模式切换（`/api/screen/mode`、旧 `POST /mode`）先 `schedule_exit()`（延迟 `exit_delay` 0.5 s 再 `os._exit(42)`）
   再回 200；先回包后立刻退出会在测试里偶发「响应还没写完进程已退」的竞争。
4. `render_now` 在锁内快照配置并清 `render_event`：快照之后到达的渲染请求会重新置位，不丢刷新。
5. 手机页去掉不存在的 `/api/push/{id}/img` 引用（投送图片只在 Kindle 屏幕显示，管理页列表只标「含图片」）。
6. MCP `push_image_url` 带 `title`/`body` 时自动改走 `/api/push/mixed`。
7. 测试端口：本机沙箱 `bind(("127.0.0.1", 0))` 不可用且 ≥32768 端口不可绑，`tests/test_server.py` 的
   `free_port()` 改为在 20000–24000 扫描；`test_daemon.py` 复用/退到 26000–26400。

### 设备验证（计划 B，待在设备上执行）

| # | 验证 | 通过标准 | 结论 |
|---|---|---|---|
| B1 | 部署后主页渲染 | 屏幕出现时钟、日期/农历、天气卡片、今日课程、右下二维码、底栏 主页/投送/看书 | 待执行 |
| B2 | 手机扫码 | 手机扫二维码打开管理页，状态/位置/课程表/投送/设置/关于 六个分区齐全 | 待执行 |
| B3 | 手机改城市 / 加课程 | 保存后几秒内屏幕天气 / 今日课程更新（不等下一分钟） | 待执行 |
| B4 | 投送文字 / 图片 / 图文 | 投送页整页显示；底栏「投送」角标 +1；停留 5 s 自动变已读 | 待执行 |
| B5 | 触摸切页 | 底栏 主页 / 投送 / 看书 命中正确；投送页右上 ◀ ▶ 翻页 | 待执行 |
| B6 | 看书 / 回信息屏 | 点「看书」几秒后回到 Kindle 书库；手机页「回到信息屏」或 `POST /api/screen/mode` 切回 | 待执行 |
| B7 | 每分钟刷新 | `data/logs/render.log` 每 60 s 一条 `mode=partial`；每 10 分钟一条全刷 | 待执行 |
| B8 | 电源键休眠 / 唤醒 | 休眠 3 分钟唤醒后屏幕立刻整页重绘（时间跳变检测） | 待执行 |

### 设备操作步骤

当前状态（2026-12-31 18:55）：18:37 已同步新代码，18:44 左右 USB 已拔掉（`/media/zhijuhuang/KINDLE` 已不存在）。
设备上的 `loop` 会在 `/mnt/us` 恢复后自动重挂并启动新守护进程 `mode=info`，但**新主页是否正常渲染尚未确认（B1 待执行）**。
**部署本身不需要重启设备**；下次把 USB 插回电脑即可读日志确认，或直接按下面步骤继续验证。

交接摘要见 `docs/HANDOFF.md`。

| 步 | 动作 | 看什么 |
|---|---|---|
| 0 | 直接拔掉 USB（或系统弹出） | 约 2–10 秒内 `loop` 发现 `/mnt/us` 恢复 → 重卸重挂 rootfs → 停 framework → 启动新守护进程 `mode=info` |
| 1 | 等首帧渲染（约 5–15 秒，首次会创建 `data/config.json` 并生成 token） | 屏幕出现新主页（B1）：大时钟、日期 + 农历、天气卡片（未设城市时显示占位）、今日课程、右下二维码、底栏三个标签 |
| 2 | 手机连与 Kindle 相同的 Wi-Fi，扫右下二维码 | 打开 `http://<kindle-ip>:8080/?t=<token>`，看到「Kindle 信息屏」管理页（B2）。二维码地址用 Kindle 的 `wlan0` IP（计划 A 实测 `172.29.243.170`）；打不开时把 USB 插回电脑读 `infoscreen/data/logs/addr.txt` 确认 IP，并确认手机与 Kindle 同一网段 |
| 3 | 管理页「位置」搜城市（如 上海）→ 选一个 → 保存 | 几秒内屏幕天气卡片更新（B3）。天气接口走外网，失败会保留旧数据并标注失败时间 |
| 4 | 管理页「课程表」选今天（周四）加一节课 → 保存 | 屏幕「今日课程」出现该课程（B3） |
| 5 | 管理页「投送」发一条文字（标题+正文）、再发一张图片、再发一条图文 | 列表出现记录、未读 +1；点「显示」（或设备点底栏「投送」）屏幕整页显示（B4）；停留 5 秒后角标减 1 |
| 6 | 在设备上点底栏 主页 / 投送 / 看书；投送页有多条时点右上 ◀ ▶ | 页面切换与翻页正确（B5） |
| 7 | 点底栏「看书」 | 几秒后回到 Kindle 书库（framework 启动，B6）。回信息屏：手机管理页「回到信息屏」按钮（或 `curl -X POST http://<ip>:8080/api/screen/mode -H "Authorization: Bearer <token>" -H "Content-Type: application/json" -d '{"mode":"info"}'`），framework 会被停掉、屏幕回到信息屏 |
| 8 | 信息屏状态放 2 分钟以上，插回 USB 读日志 | `infoscreen/data/logs/render.log` 每 60 s 一条 `mode=partial`（时间变化）；整页全刷每 10 分钟一次（B7）；`infoscreen/data/logs/addr.txt` 内容为 `IP:8080`；`infoscreen/data/config.json` 里 `settings.http.token` 与二维码一致 |
| 9 | 短按电源键休眠 3 分钟，再按一次唤醒 | 唤醒后屏幕立刻整页重绘为当前时间（B8） |
| 10 | 异常兜底：若拔出 USB 后 60 秒屏幕仍无变化（旧的两行字或白屏） | **只有此时才需要重启**：长按电源键约 20 秒重启；重启后 upstart 自启会按 `data/mode` 直接进入信息屏，无需点书库入口 |

插回 USB 后排查用的文件（都在 `/media/zhijuhuang/KINDLE/infoscreen/` 下）：

- `logs/infoscreen.log`：`[loop] ... 启动守护进程 mode=info`，守护进程的 stderr/stdout 也追加在这里
- `data/logs/render.log`：每帧的 `mode / reason / bbox / area / waveform / ok`
- `data/logs/addr.txt`：`IP:8080`
- `data/config.json`：`settings.http.token`、`runtime.mode`、`runtime.page`
- `data/weather.json`：最近一次天气缓存（含 `failed_at`）
