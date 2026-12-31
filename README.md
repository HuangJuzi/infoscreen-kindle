# infoscreen-kindle

把越狱的 Kindle Paperwhite 3（1072×1448 墨水屏）改造成常亮桌面信息屏：

- **主页**：时间、日期 + 农历、天气、今日课程，右下角二维码（手机扫码进管理页），底部常驻标签栏「主页 / 投送 / 看书」
- **投送页**：整页显示文字 / 图片 / 图文混排（最多 20 条，右上角 ◀ ▶ 翻页，停留 5 秒自动标已读）
- **手机管理页**：扫码打开，改城市、增删改课程、投送、切模式、调刷新间隔
- **AI 接口**：HTTP API（OpenAPI 3.1）+ 可选 MCP 包装（15 个工具）
- 所有服务跑在 Kindle 本机（Alpine armv7 chroot + Python 守护进程 + fbink），不依赖电脑常开
- 每分钟至少刷新一次；不做自动休眠，按电源键手动休眠 / 唤醒；点「看书」可回到 Kindle 书库，再切回信息屏

## 当前进度（2026-12-31）

| 阶段 | 状态 |
|---|---|
| 计划 A：运行环境（入口、chroot、fbink、触摸、framework 停启、退出码 42 切模式、刷新、开机自启、USB 热插拔自愈） | 完成，设备验证项 0–8 通过；9（电源键休眠）待用户操作 |
| 计划 B/C：守护进程 / 渲染 / 触摸 / HTTP API / 手机页 / MCP | 代码完成，`python3 -m pytest -q tests/` → 215 passed；2026-12-31 18:37 已部署到设备 |
| 设备验证 B1–B8（主页渲染、扫码、改城市/课程、投送、触摸切页、看书/回信息屏、每分钟刷新、休眠唤醒） | **待执行** |

**交接请看 [`docs/HANDOFF.md`](docs/HANDOFF.md)**（现状、待办、设备状态、环境、如何继续）。

## 架构

```
手机(扫码) ─┐
AI / 脚本 ──┼─ HTTP :8080 ──> Python 守护进程（Alpine chroot 内，root）
            │                   ├─ store.py    读写 JSON 配置（原子写）
            │                   ├─ weather.py  Open-Meteo + 缓存
            │                   ├─ lunar.py    农历 / 节日（cnlunar）
            │                   ├─ render.py   Pillow 画 1072×1448 灰度 PNG
            │                   ├─ screen.py   调 fbink 画屏 / 局部刷新
            │                   ├─ touch.py    读 /dev/input 触摸
            │                   ├─ server.py   HTTP API + 手机管理页
            │                   └─ daemon.py   主循环 / 天气线程 / 模式切换
            └─ 屏幕：fbink → framebuffer
```

宿主侧（Kindle 系统）由 `device/bin/infoscreen.sh` 包装循环管理：挂载 ext3 rootfs 镜像、停 / 启 framework、
启动 chroot 内的守护进程、看门狗重拉、USB 拔插后重挂。`mode=read`（看书）时守护进程只跑 HTTP + 天气，
不画屏不读触摸；模式切换用退出码 42 通知宿主包装脚本。开机自启由 upstart 任务 `/etc/upstart/infoscreen.conf` 负责。

## 仓库结构

```
device/
  app/                 守护进程与全部 Python 模块（平铺挂载为 chroot 的 /app）
    main.py daemon.py server.py render.py screen.py touch.py touchmap.py
    store.py weather.py lunar.py fbink.py framediff.py modefile.py
    openapi.json        OpenAPI 3.1.0 描述
    probe_*.py          计划 A 的环境 / 触摸 / 刷新探针
  bin/                 宿主侧脚本（14 个 .sh + framework.lib）：入口、dispatch、挂载、模式、探针、自启
  entry/entry.sh       书库入口脚本（documents/infoscreen.sh、emergency.sh、RUNME.sh 同一份）
  bootstrap/           引导脚本与备用触发页
  upstart/             开机自启配置
  config/              screen.default.json（刷新波形与全刷间隔默认值）
  assets/fonts/        4 个 TTF（Noto Sans SC、霞鹜文楷、Barlow Condensed）
  assets/icons/        8 个 1-bit 天气图标 PNG（tools/make_icons.py 生成）
  web/index.html       手机管理页（单文件、ES5、无外部依赖）
tools/
  build-rootfs.sh      构建 Alpine armv7 ext3 镜像（需要 sudo，产物 ~/kindle-build/alpine.img）
  deploy.sh            把仓库设备文件拷到 USB 挂载的 Kindle（不覆盖 data/）
  make_icons.py        生成天气图标
mcp/infoscreen_mcp.py  MCP stdio 包装（Client + 15 个工具，延迟导入 mcp SDK）
preview/layout.html    定稿的版式预览（浏览器打开）
tests/                 21 个测试文件（pytest，PC 上 215 passed）
docs/superpowers/
  specs/2026-12-31-kindle-info-screen-design.md        设计文档
  plans/2026-12-31-kindle-runtime.md                   计划 A（运行环境）
  plans/2026-12-31-info-screen-daemon.md               计划 B+C（守护进程/API/手机页/MCP）
  verification/2026-12-31-device-verification.md       设备验证报告（含操作步骤与排查）
docs/HANDOFF.md        进度交接文档
```

## 测试与构建（PC 侧）

- 代码需同时兼容 PC 的 Python 3.8 与设备的 Python 3.12（不用 `dict | dict`、`list[str]` 等 3.9+ 语法）。
- 测试：`python3 -m pytest -q tests/`（注意：本机 PATH 上的 `pytest` 是 Python 2.7，不能用）
- 构建 rootfs 镜像：`sh tools/build-rootfs.sh`（需要 sudo，会提示输入密码；工作目录必须在 ext4 文件系统上，
  默认 `~/kindle-build`，可用 `INFOSCREEN_BUILD_DIR` 覆盖；产物 `alpine.img` 512 MB ext3，**不入库**）
- 部署到 Kindle：插上 USB 后 `sh tools/deploy.sh [--with-image] [--dry-run]`（默认挂载点
  `/media/zhijuhuang/KINDLE`，可用 `INFOSCREEN_USB` 覆盖）。不会覆盖设备上的 `data/`。
  所有 `device/bin/*.sh` 都支持 `--dry-run`。

## 使用

- 主页二维码内容：`http://<kindle-ip>:8080/?t=<token>`；token 在设备
  `/mnt/us/infoscreen/data/config.json` 的 `settings.http.token`。
- API Base：`http://<kindle-ip>:8080`；认证 `Authorization: Bearer <token>` 或 `?t=<token>`。
  完整接口见 `/api/openapi.json` 或设计文档第 9 节。示例：

```bash
TOKEN=<token>; IP=<kindle-ip>
# 换城市（只给名字，设备自己 geocode）
curl -X PUT http://$IP:8080/api/settings -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"location": {"name": "上海"}}'
# 加一节课
curl -X POST http://$IP:8080/api/courses -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name": "操作系统", "day": 5, "start": "14:00", "end": "15:40", "location": "教二 305"}'
# 投一段文字
curl -X POST http://$IP:8080/api/push/text -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"title": "取快递", "body": "驿站 22:00 关门"}'
# 切模式：info（信息屏）/ read（看书）
curl -X POST http://$IP:8080/api/screen/mode -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"mode": "read"}'
```

- MCP（可选，跑在电脑上）：

```bash
pip install mcp
INFOSCREEN_URL=http://<kindle-ip>:8080 INFOSCREEN_TOKEN=<token> python3 mcp/infoscreen_mcp.py
```

## 设备与运行环境要点

- 设备：Kindle Paperwhite 3（第 7 代），序列号 `G090G105625301N8`，固件 5.16.2.1.1，内核 3.0.35-lab126 armv7l，
  1072×1448 屏幕，502 MB 内存；用户分区 vfat（`/mnt/us`，USB 挂载时 `/media/zhijuhuang/KINDLE`）。
- rootfs：Alpine armv7 v3.21 的 **ext3** 镜像（内核不认 ext4），挂在 `/mnt/us/infoscreen/rootfs`；
  chroot 内 python3 3.12.16、Pillow 11.0.0、cnlunar 0.2.5、qrcode 8.2；`/app` 是平铺目录（没有 `app` 包）。
- fbink 1.25.0 通过宿主 loader 调用：
  `/host/lib/ld-linux.so.3 --library-path /host/lib:/host/usr/lib /host/mnt/us/libkh/bin/fbink`。
- 用户数据在设备 `data/`（不在仓库）：`config.json`、`touch.json`（触摸仿射标定）、`screen.json`（波形配置）、
  `mode`、`weather.json`、`push/`、`logs/`（`render.log`、`addr.txt`）。
- 设备操作要尽量少：部署不需要重启；**只有拔掉 USB 后 60 秒屏幕仍无变化才需要长按电源键约 20 秒重启**，
  且重启前要明确告知用户。

## 文档

- 设计文档：`docs/superpowers/specs/2026-12-31-kindle-info-screen-design.md`
- 设备验证报告（含操作步骤、排查文件、已知问题）：`docs/superpowers/verification/2026-12-31-device-verification.md`
- 实现计划：`docs/superpowers/plans/2026-12-31-kindle-runtime.md`、`docs/superpowers/plans/2026-12-31-info-screen-daemon.md`
- 交接：`docs/HANDOFF.md`

## 已知限制

- 背光亮度由 framework 管理，信息屏模式下保持停 framework 前的亮度；调整亮度需先切回「看书」。
- 模式切换的几秒内 API 不可用。
- 天气依赖外网（Open-Meteo）；失败时保留旧缓存并在页脚标注失败时间。
- 不做待办、不做自动 / 定时休眠、不做 HTTPS / 公网暴露 / 多用户；`image_url` 投送接受局域网内的 SSRF 风险（仅持 token 者可调）。
- 更多见设计文档第 15 节。
