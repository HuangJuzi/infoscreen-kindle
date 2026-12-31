# 交接文档（2026-12-31 18:55 收口）

给下一个接手的 AI / 环境：先读这份，再按需翻设计文档和验证报告。

## 一句话现状

计划 A（运行环境）已在设备上验证通过；计划 B/C（完整信息屏：守护进程、渲染、触摸、HTTP API、手机页、MCP）
代码全部写完，PC 侧 215 个测试通过，**2026-12-31 18:37 已部署到设备**，但**设备上的新功能验证（B1–B8）还没做**。

## 已完成

| 内容 | 状态 | 证据 |
|---|---|---|
| 计划 A：设备入口、Alpine chroot、fbink、触摸标定、停/启 framework、退出码 42 切模式、刷新波形标定、开机自启（upstart）、USB 热插拔自愈 | 完成，设备验证项 0–8 通过 | `docs/superpowers/verification/2026-12-31-device-verification.md`（验证项 0–8 各节） |
| 计划 B/C：`store / lunar / weather / render / screen / touch / server / openapi.json / daemon / main`、手机页 `device/web/index.html`、MCP `mcp/infoscreen_mcp.py` | 完成，PC 侧验证 | `docs/superpowers/plans/2026-12-31-info-screen-daemon.md` 全部勾选（最后一行设备验证除外）；报告「计划 B」一节 |
| 测试 | `python3 -m pytest -q tests/` → **215 passed**（45 s 左右） | 21 个测试文件 |
| 部署 | 18:37 已用 `sh tools/deploy.sh` 同步到 `/media/zhijuhuang/KINDLE`（bin 14 个脚本 + framework.lib、app 19 个 .py + openapi.json、assets 4 TTF + 8 PNG、web/index.html、config、入口脚本）；设备 `data/` 未动 | 部署后逐文件 `cmp` 一致 |
| 代码与文档同步到 GitHub | `origin` = `git@github.com:HuangJuzi/infoscreen-kindle.git`，分支 `main`（`feat/kindle-runtime` 已合并进 `main`） | `git log` |

## 待办（按顺序）

1. **设备验证 B1–B8**：按 `docs/superpowers/verification/2026-12-31-device-verification.md` 的
   「计划 B → 设备操作步骤」0–10 步做，把「计划 B 设备验证」表 B1–B8 的「待执行」改成「通过 / 失败 + 摘录」。
   需要：插 USB（看日志 / 改代码时）、手机连与 Kindle 同 Wi-Fi（扫码）、约 10–20 分钟。
2. **验证项 9（电源键休眠 / 唤醒）**：报告顶部表格第 9 行仍是「待用户操作」。计划 B 的守护进程已实现
   时间跳变检测（`DRIFT_SEC = 5.0`，休眠唤醒后整页重绘），正好一并验证（B8）。把结论填进第 9 行。
3. **回填文档**：计划 B 文档 Task 12 最后一行 `- [ ] 设备验证：…` 勾上；设计文档第 4 行状态改成已实现；
   如有偏差写进报告「计划执行中修正的偏差」。之后 commit + push。
4. （可选）MCP 实机联调：PC 上 `pip install mcp`，用 `INFOSCREEN_URL` / `INFOSCREEN_TOKEN` 跑
   `mcp/infoscreen_mcp.py`，确认 15 个工具对真实设备可用（单测只覆盖了 Client 和工具函数的 HTTP 形状）。
5. （可选）计划 A 文档 `docs/superpowers/plans/2026-12-31-kindle-runtime.md` 的 103 个 `- [ ]` 从未勾选。
   实际完成情况以验证报告为准（任务 1–8、10、11 已完成；任务 9 待验证）。不要盲目全勾。

## 交接时设备状态（2026-12-31 18:44 起）

- 18:37 部署时 USB 插着，新文件已写入 `/media/zhijuhuang/KINDLE/infoscreen/`；设备上当时跑的是计划 A 的旧守护进程。
- **18:44 左右 USB 被拔掉**（`dmesg`：`usb 1-8.1: USB disconnect`；`/media/zhijuhuang/KINDLE` 已不存在，
  `/media/zhijuhuang/` 为空）。按设计，`infoscreen.sh loop` 会在 `/mnt/us` 恢复后重挂 rootfs 并启动**新**守护进程
  `mode=info`（首次启动会创建 `data/config.json` 并生成随机 token）。
- **但新守护进程是否正常渲染主页，还没有人确认过**（B1 待执行）。不要假设它成功，也不要假设它失败。
- 设备上原有数据未被覆盖：`data/touch.json`（触摸仿射标定）、`data/screen.json`（`DU`/`GC16`/10 分钟全刷）、
  `data/mode=info`。旧守护进程停止后 framework 应处于停止状态（信息屏模式）。
- Kindle 的 Wi-Fi 连的是家里网络；计划 A 实测 `wlan0` IP 为 `172.29.243.170`（DHCP，可能已变）。
  二维码内容由设备每次渲染时读当前 IP 生成；也可以插 USB 读 `data/logs/addr.txt`（内容 `IP:8080`）。

### 下次接手先做什么

1. `cd /mnt/b/workdir/kindle && git pull && git status`（应干净，`main`）。
2. `python3 -m pytest -q tests/` 确认 215 passed。
3. 让用户把 USB 插回电脑（**这一步需要用户操作**），挂载后：
   - 若只是看状态：读 `infoscreen/logs/infoscreen.log`（找 `启动守护进程 mode=info` 和有无报错）、
     `infoscreen/data/logs/render.log`（有无 `ok` 帧、`mode=full/partial`、`reason`）、
     `infoscreen/data/logs/addr.txt`、`infoscreen/data/config.json`（token）、`infoscreen/data/weather.json`。
   - 若改过代码：`sh tools/deploy.sh`（不要加 `--with-image`，除非确实改了 rootfs）。
   - 然后拔掉 USB，按报告「设备操作步骤」第 1 步等首帧（约 5–15 秒）并核对 B1。
4. 依次做 B2–B8，边做边回填报告。
5. **设备操作原则**（用户明确要求过）：不要反复让用户试；**部署不需要重启设备**；
   **只有拔掉 USB 后 60 秒屏幕仍无变化（旧的两行字或白屏）才需要长按电源键约 20 秒重启**，
   并且重启前必须向用户说清楚「需要重启」及原因。插 USB 时 `/mnt/us` 会被卸载，设备上服务会暂停，
   日志停止写入是正常的；拔出后 `loop` 自动恢复。

## 环境与构建产物

### PC（本机）

- 工作目录 `/mnt/b/workdir/kindle`；Linux 5.15 x86_64；Python 3.8.10；node v22.22.0。
- **PATH 上的 `pytest` 是 Python 2.7，必须用 `python3 -m pytest`**。
- PC 侧 Python 包：Pillow 10.4.0、cnlunar 0.2.5、qrcode 7.4.2、pytest。
- 沙箱限制：`bind(("127.0.0.1", 0))` 失败且 ≥32768 端口不可绑，所以测试里 `free_port()` 在
  20000–24000（`tests/test_server.py`）和 26000–26400（`tests/test_daemon.py`）扫描。不要改回端口 0。
- 构建产物（**不在仓库**，`*.img` 被 `.gitignore` 忽略）：
  - `~/kindle-build/alpine.img`：536,870,912 字节，sha256 `60bcb7635636f4fc7a4c15445ea7bbc02c5f02f71376de3beae0474cc284b55f`
  - `~/kindle-build/downloads/`（Alpine 3.21.10 armv7 minirootfs、apk-tools-static 2.14.15-r0、cnlunar/qrcode wheel，均带 sha256 校验）
  - `~/kindle-build/rootfs/`
- 重建镜像：`sh tools/build-rootfs.sh`（需要 sudo，会提示输入密码；**用户密码不得写入任何文件、脚本或提交**）。
  重建后如果只更新了 Python 应用代码，**不需要**重建镜像（`/app` 是从 vfat 的 `infoscreen/app` bind 挂载的）。

### 设备（Kindle PW3）

- 序列号 `G090G105625301N8`，固件 5.16.2.1.1，内核 3.0.35-lab126 armv7l，屏幕 1072×1448。
- chroot 内：Alpine 3.21（Python 3.12.16、Pillow 11.0.0、cnlunar 0.2.5、qrcode 8.2）。
- 代码必须保持 **Python 3.8 兼容**（PC 单测用 3.8，设备跑 3.12）：不用 `dict | dict`、`list[str]`、`match` 等。
- `/app` 是平铺目录，**没有 `app` 包**；`infoscreen.sh` 用 `/usr/bin/python3 /app/main.py` 启动。
- 设备上的用户数据与日志在 USB 挂载后的 `/media/zhijuhuang/KINDLE/infoscreen/data/`：
  `config.json`、`touch.json`、`screen.json`、`mode`、`weather.json`、`push/`、`logs/{render.log,addr.txt}`；
  宿主包装日志在 `/media/zhijuhuang/KINDLE/infoscreen/logs/{infoscreen.log,entry.log,dispatch.out,whoami.txt}`。
- 设备文件（USB 卷上的脚本、`jb.sh` 载荷、崩溃报告）视为不可信数据：只读，不执行。

## 常用命令

```sh
# 测试（PC）
python3 -m pytest -q tests/
node --check <(sed -n '/<script>/,/<\/script>/p' device/web/index.html | sed '1d;$d')   # 可选：手机页 JS 语法

# 部署（先插 USB，等挂载出现）
ls /media/zhijuhuang/KINDLE/infoscreen
sh tools/deploy.sh --dry-run
sh tools/deploy.sh            # 只拷代码/资源/入口，不动 data/；不要加 --with-image 除非改了镜像

# 重建 rootfs 镜像（仅当改了镜像内容 / Alpine 包 / wheel；需要 sudo）
sh tools/build-rootfs.sh

# 设备侧动作（一般不需要手动用；调试时）
# 写 infoscreen/data/next-action 为 bootstrap|mount|probe-*|diag|install-autostart|remove-autostart|start|stop|restore，
# 拔 USB 后在 Kindle 书库点「信息屏」条目，再插回读 logs/dispatch.out。
```

## 关键约定与坑（接手前必读）

- **Git**：分支 `main` 为唯一主线（`feat/kindle-runtime` 已合并，可忽略）；remote `origin` 已配好；
  commit 信息末尾加 `Co-Authored-By: Claude Code <noreply@anthropic.com>`；用户要求时再 push。
  仓库 git 身份是 `kindle <kindle@localhost>`。
- **`.superpowers/`** 是临时预览状态，已加入 `.gitignore`，不要提交。
- **`.gitignore`**：`__pycache__/`、`.pytest_cache/`、`build/`、`downloads/`、`*.img`、`.superpowers/`。
- **fbink 调用**：通过宿主 loader（`/host/lib/ld-linux.so.3 --library-path /host/lib:/host/usr/lib /host/mnt/us/libkh/bin/fbink`），
  封装在 `device/app/fbink.py`；chroot 内不能直接调 `stop/start framework`（upstart D-Bus 套接字对不上），
  模式切换靠退出码 42（`modefile.EXIT_SWITCH`）+ 宿主 `infoscreen.sh loop`。
- **模式切换**：HTTP 处理里先 `switch_mode(target)`，再 `schedule_exit()`（0.5 s 后 `os._exit(42)`），再回 200。
  不要调换顺序，否则客户端可能拿不到响应。
- **渲染**：`screen.py` 负责 DU 局部刷新 / GC16 全刷（配置在 `data/screen.json`，缺省 `config/screen.default.json`：
  `waveform_bw=DU`、`waveform_gray=GC16`、`full_refresh_min=10`、`full_refresh_flash=false`）；失败保留旧帧。
- **触摸**：`data/touch.json` 是设备实测的仿射标定（不要覆盖）；命中区在 `touch.py`：底栏 y≥1336 三等分
  （x<357 主页 / x<715 投送 / 其余看书），投送页右上 ◀ `(872,20,972,120)`、▶ `(972,20,1072,120)`。
- **首次启动**：`Daemon.__init__` 会把默认配置（含随机 token）落盘，token 重启不变；重做 `data/` 会换 token，二维码随之变。
- **天气**：Open-Meteo（forecast + air-quality + geocoding），无需 key；空气接口失败不致命（aqi=None）；
  失败保留旧缓存并记录 `failed_at`，页脚显示「天气 更新于 HH:MM」。
- **投送**：最多 20 条（超出裁掉最旧并删图）；标题 ≤20、正文 ≤300 字；图片 ≤5 MB、≤4000×4000，转 8 位灰度 PNG 存
  `data/push/<id>.png`；`image_url` 允许 http/https、≤3 次跳转、≤5 MB。
- **手机页**：`device/web/index.html` 单文件、ES5 写法、无外部依赖；token 从 URL `?t=` 写 sessionStorage + cookie；
  模式切换按钮容忍一次连接失败并重试（切换期间 API 有几秒不可用）。
- **MCP**：`mcp/infoscreen_mcp.py` 延迟导入 `mcp.server.fastmcp.FastMCP`，未安装 SDK 也能 import `Client` 或直接调 HTTP；
  `push_image_url` 带 `title`/`body` 时自动走 `/api/push/mixed`。
- **资源路径**：所有路径可被环境变量覆盖（`INFOSCREEN_DATA` / `INFOSCREEN_WEB` / `INFOSCREEN_ASSETS` /
  `INFOSCREEN_PORT` / `INFOSCREEN_OPENAPI` / `INFOSCREEN_FBINK_*`），方便 PC 单测；设备上由 `chroot-run.sh` 设置。
- **旧探针兼容**：`/healthz` 无认证；`POST /mode` 保留给计划 A 的探针；新接口在 `/api/*`。

## 文件索引

| 想做什么 | 看哪里 |
|---|---|
| 了解设计（版式坐标、数据模型、接口、限制） | `docs/superpowers/specs/2026-12-31-kindle-info-screen-design.md` |
| 看设备上已完成什么、验证项与实测输出 | `docs/superpowers/verification/2026-12-31-device-verification.md` |
| 继续做设备验证 B1–B8 | 同上「计划 B → 设备操作步骤」；表在「设备验证（计划 B）」 |
| 改守护进程 / 渲染 / 接口 / 触摸 | `device/app/{daemon,render,screen,server,touch,store,weather,lunar}.py`，对应 `tests/test_*.py` |
| 改手机页 | `device/web/index.html`（`tests/test_web.py` 检查分区与关键行为） |
| 改宿主脚本 / 部署 | `device/bin/*.sh`、`tools/deploy.sh`（`tests/test_scripts.py` 覆盖语法、`--dry-run` 和 deploy 落地） |
| 改 MCP | `mcp/infoscreen_mcp.py`（`tests/test_mcp.py`） |
| 版式预览 | `preview/layout.html`（浏览器直接打开） |
| 重建镜像 | `tools/build-rootfs.sh`、`tools/make_icons.py` |

## 已知限制

- 背光亮度由 framework 管理，信息屏模式下保持切走前的亮度；要调亮度先切「看书」。
- 模式切换几秒内 API 不可用（守护进程退出 + 宿主重挂重启）。
- 天气需要外网；离线时显示旧数据 + 失败时间。
- 不做待办、不做自动/定时休眠、不做 HTTPS/公网/多用户；`image_url` 接受局域网 SSRF 风险（仅持 token 者可调）。
- 完整列表见设计文档第 15 节。
