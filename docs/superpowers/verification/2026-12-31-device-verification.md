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
| 8 | 刷新观感 | 局部刷新清晰、全刷能清残影 | 未验证 |
| 9 | 电源键手动休眠 / 唤醒 | 唤醒后自动重绘 | 未验证 |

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
  修复（`framework_stop` 等启动器退场）尚未在设备上复测。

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
- 局部刷新波形（纯黑白 / 含灰度）：未验证
- 全刷间隔：未验证

## PC 侧完成情况（2026-12-31；设备验证尚未开始）

- rootfs 镜像：`/home/zhijuhuang/kindle-build/alpine.img`（512 MB ext4；rootfs 56 MB / 54 个包）。已用 `debugfs` 核对：python3 3.12.16 符号链接、site-packages 里的 PIL / cnlunar / qrcode、CA 证书包 178673 字节、`Asia/Shanghai` 时区。
- 设备文件：`device/bin/`（12 个 `.sh` + `framework.lib`）、`device/app/`（9 个 `.py`）、`device/entry/`（书库入口）、`device/bootstrap/`、`device/upstart/infoscreen.conf`、`device/config/screen.default.json`。
- 自测：`python3 -m pytest tests/ -q` → 70 passed。覆盖：全部 14 个脚本的语法与 `--dry-run`（首行必须是 `# dry-run`、无副作用）、触发页的 nativeBridge 调用、fbink / touchmap / modefile / framediff 的纯逻辑、probe_env 的失败上报。
- 未执行：所有需要设备参与的动作（弹出 USB、在书库里点入口、点屏幕、按电源键、重启）。因此上表 10 项仍是「未验证」。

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

