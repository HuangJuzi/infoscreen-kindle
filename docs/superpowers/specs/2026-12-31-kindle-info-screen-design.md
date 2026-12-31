# Kindle 信息屏设计文档

日期：2026-12-31
状态：已实现（PC 侧 215 个测试通过，2026-12-31 18:37 部署到设备；设备验证 B1–B8 待执行，见验证报告与 `docs/HANDOFF.md`）

## 1. 背景与目标

把一台越狱过的 Kindle Paperwhite 3 改造成桌面信息屏：

- 显示时间（今天日期 + 农历）、天气、今日课程
- 可设置：地址、课程表（增删改）
- 可投送文字、图片
- 留有接口，让 AI 能设置这些信息
- 手机扫二维码即可进入管理页设置

所有服务跑在 Kindle 本机，不依赖电脑常开。

## 2. 已确认的设备与环境事实

| 项目 | 值 |
|---|---|
| 型号 | Kindle Paperwhite 3（第 7 代，2015），序列号 `G090G105625301N8` |
| 固件 | `Kindle 5.16.2.1.1 (409747 002)`，soft-float（用 `kindlepw2` / `coplate` 包，不用 `kindlehf`） |
| CPU / 内存 | i.MX 6SoloLite 单核 Cortex-A9 ~1 GHz，502 MB RAM |
| 内核 | 3.0.35-lab126，armv7l |
| 屏幕 | 1072×1448，300 ppi，6 寸墨水屏 |
| 用户分区 | vfat，挂载点 `/mnt/us`，3.1 G 总 / 2.5 G 可用；USB 挂载在 `/media/zhijuhuang/KINDLE` |
| 越狱 | WinterBreak2 成功（`documents/JAILBROKEN.txt`，jb.sh v2.7.0） |
| fbink | `libkh/bin/fbink`，版本 1.25.0（从二进制内的帮助文本确认） |
| KUAL | 尚未安装（无 `/mnt/us/extensions/`） |

fbink 1.25.0 具备的能力（实现要用到的）：

- `-g, --image file=PATH,x=NUM,y=NUM,halign=,valign=,w=,h=,dither`：画图
- `-s, --refresh [top=NUM,left=NUM,width=NUM,height=NUM]`：只刷新指定区域
- `-W, --waveform A2|DU|GL16|GC16|AUTO`：波形
- `-D, --dither PASSTHROUGH|FLOYD_STEINBERG|ATKINSON|ORDERED|QUANT_ONLY|LEGACY`：硬件抖动
- `-f, --flash`：闪烁刷新；`-c, --clear`：清屏；`-b, --norefresh`：只写帧缓冲不刷屏；`-w, --wait`：等刷新完成

## 3. 范围

### 做

- 主页：时间、日期 + 农历、天气、今日课程
- 投送页：整页显示文字 / 图片 / 图文混排
- 底部常驻标签栏：主页 / 投送（未读角标）/ 看书
- 手机管理页（扫码进入）：地址、课程表、投送、模式切换、设置
- HTTP API + OpenAPI 描述，AI 可直接调用
- 可选的 MCP stdio 包装（跑在电脑上）
- 每分钟至少刷新一次；不休眠；手动按电源键休眠 / 唤醒

### 不做（v1）

- **待办**：主页已去掉，接口和数据结构里也不保留
- **自动 / 定时休眠**：需要 RTC 唤醒闹钟，风险高；v1 只支持手动休眠
- **设备内置 LLM 聊天端点**：AI 通过 API / MCP 设置即可
- 课程的学期周次、单双周
- HTTPS、公网暴露、多用户登录

## 4. 总体架构

```
手机(扫码) ─┐
AI / 脚本 ──┼─ HTTP :8080 ──> Python 守护进程（Alpine chroot 内，root）
            │                   ├─ store.py    读写 JSON 配置（原子写）
            │                   ├─ weather.py  Open-Meteo + 缓存
            │                   ├─ lunar.py    农历 / 节日
            │                   ├─ render.py   Pillow 画 1072×1448 灰度 PNG
            │                   ├─ screen.py   调 fbink 画屏 / 局部刷新
            │                   ├─ touch.py    读 /dev/input 触摸
            │                   └─ server.py   HTTP API + 手机管理页
            └─ 屏幕：fbink → framebuffer
```

单进程多线程：

- **主循环**：每 `refresh.interval_sec` 渲染一次并刷屏；被 `render_event` 唤醒时立即渲染
- **HTTP 服务**：`ThreadingHTTPServer`，改完数据后 `render_event.set()`
- **触摸线程**：读 `/dev/input/event*`，命中区域后改 `runtime` 并触发渲染
- **天气线程**：每 `weather.interval_min` 拉取，超时 10 秒，不阻塞渲染

共享状态由一把锁保护；配置文件每次变更后原子写盘（写临时文件 + `os.replace`）。

## 5. 运行环境与部署

### 5.1 rootfs

- Alpine armv7 rootfs 放在 ext4 镜像文件里：`/mnt/us/infoscreen/alpine.img`（约 512 MB），`losetup` + `mount` 到 `/mnt/us/infoscreen/rootfs` 后 `chroot`。
- 不用 vfat 直接放 rootfs：vfat 不支持符号链接和权限，Alpine 的 `/bin -> busybox` 这类链接会失败。
- chroot 内 bind 挂载：`/proc`、`/sys`、`/dev`、`/tmp`；宿主 `/` 只读 bind 到 `/host`；`/mnt/us/infoscreen/data` bind 到 `/data`（用户数据，留在 vfat 上，重做镜像不丢）。
- 时区：chroot 内 `TZ=Asia/Shanghai`。
- chroot 内不直接调 `stop/start framework`（upstart 走 D-Bus，套接字路径在 chroot 里对不上）：模式切换由宿主侧的包装脚本完成，见 6.5。

### 5.2 软件包

| 来源 | 包 |
|---|---|
| Alpine armv7 v3.21（已确认存在） | `python3` 3.12.16、`py3-pillow` 11.0.0、`busybox`、`ca-certificates` |
| PyPI（纯 Python，wheel 拷进镜像） | `cnlunar` 0.2.5（农历 / 节日 / 宜忌）、`qrcode`（二维码） |

HTTP 服务用标准库，不引入 Web 框架。

### 5.3 资源

- 字体随项目打包：Noto Sans SC（Regular / Bold，中文）、Barlow Condensed（Bold，数字，替代预览里的 Bahnschrift）、霞鹜文楷（投送正文）。
- 天气图标：把预览里用的 SVG 预先栅格化成 1-bit PNG（约 8 个：晴 / 多云 / 阴 / 雾 / 雨 / 大雨 / 雪 / 雷），构建时生成，运行时直接贴图。

### 5.4 构建与部署

- `tools/build-rootfs.sh`（WSL，sudo）：在 WSL 的 ext4 文件系统里组装 rootfs（不在 `/mnt/b` 上，NTFS 保留不了符号链接和权限），下载 Alpine minirootfs armv7 并校验 sha256，用 `apk.static --arch armv7 --no-scripts` 装包，拷入应用、字体、图标、wheel，最后 `mkfs.ext4 -d` 生成镜像。
- `tools/deploy.sh`：把 `alpine.img`、`infoscreen.sh` 拷到 `/media/zhijuhuang/KINDLE/infoscreen/`。
- 下载的 rootfs 和包只从官方源取（`dl-cdn.alpinelinux.org`，HTTPS + sha256 校验），解压到独立目录，不与脚本混放。校验值来自同一官方 CDN，能防传输损坏和第三方篡改，不能防源站被攻破。

### 5.5 调用宿主程序（fbink）

设备上的 fbink 是动态链接的（已用 `readelf` 确认）：解释器 `/lib/ld-linux.so.3`，只依赖 `libm.so.6` 和 `libc.so.6`。在 chroot 里通过宿主 loader 显式加载执行：

```
/host/lib/ld-linux.so.3 --library-path /host/lib:/host/usr/lib \
    /host/mnt/us/libkh/bin/fbink -g file=/data/frame.png -x 0 -y 0
```

fbink 只读写 `/dev/fb0`、`/proc`、`/sys`，这些已经在 chroot 里 bind 好；不需要拷字体（只用 `-g` 画图）。

回退：把 fbink 和这两个库拷进镜像的 `/opt/fbink/`，用同样的方式加载。

### 5.6 路径约定

| 宿主路径 | chroot 内 | 内容 |
|---|---|---|
| `/mnt/us/infoscreen/alpine.img` | — | rootfs 镜像 |
| `/mnt/us/infoscreen/rootfs` | `/` | 挂载点 |
| `/mnt/us/infoscreen/data` | `/data` | `config.json`、`mode`、`weather.json`、`touch.json`、`push/`、`logs/` |
| `/mnt/us/extensions/infoscreen/` | — | KUAL 扩展：`bin/infoscreen.sh`、`menu.json` |

## 6. 屏幕与交互

### 6.1 版式

以 `preview/layout.html` 为准（已确认）。渲染器按真实像素坐标绘制，画布 1072×1448：

- 页边距 56 px；模块边框 3 px 黑；模块标题为黑底白字条（26 px 粗体）；正文内边距 14/18 px；行通栏
- 只用纯黑、纯白和次要文字的灰色 `#7a7a7a`；不用大面积灰（墨水屏抖动会脏）
- 主页四个模块：时间（`56,56,600×300`）、日期（`684,56,332×300`）、天气（`56,384,960×200`）、今日课程（`56,612,960×500`）
- 页脚：更新于、来源说明、右下角二维码（`856,1140`，160×160）
- 标签栏：`top=1336`，高 112，三等分

### 6.2 页面

- **主页**：四个模块 + 页脚 + 二维码。不显示投送内容。
- **投送**：整页显示一条投送（文字 / 图片 / 图文混排）。有历史时右上角画 ◀ ▶（约 60 px，位置与 6.4 的命中区一致；预览里没有这两个箭头，实现时补上）用于翻页。显示满 5 秒标记为已读，角标减 1。没有任何投送时显示"暂无投送"占位页。
- **看书**：退出信息屏，`start framework` 回到 Kindle 自己的界面；服务继续在后台运行（API 可用），不再画屏、不再读触摸。

### 6.3 回到信息屏

- KUAL 菜单项"信息屏"
- 手机管理页的"回到信息屏"按钮
- `POST /api/screen/mode {"mode": "info"}`

### 6.4 触摸

- 读 `/dev/input/event*`：`struct input_event` 在 32 位 ARM 上是 16 字节，用 `struct.unpack('=llHHi', buf)`；事件为 `EV_ABS` 的 `ABS_MT_POSITION_X/Y` 加 `EV_SYN` 的 `SYN_REPORT`。
- 坐标映射在设备上标定一次：点四个角记录原始值，推导出交换 / 镜像 / 缩放，写入 `data/touch.json`。
- 命中区域：
  - 标签栏（`y ≥ 1336`）：按 x 三等分 → 主页 / 投送 / 看书
  - 投送页右上角：◀（`x 872–972, y 20–120`）、▶（`x 972–1072, y 20–120`）
  - 其他位置：忽略

### 6.5 模式切换（守护进程重启协议）

模式切换由宿主侧的 `infoscreen.sh` 包装循环完成，chroot 内的守护进程不直接碰 framework：

```sh
mode=$(cat /mnt/us/infoscreen/data/mode 2>/dev/null || echo info)
while true; do
  if [ "$mode" = info ]; then stop framework; else start framework; fi
  chroot /mnt/us/infoscreen/rootfs /usr/bin/python3 -m app.main --mode "$mode"
  rc=$?
  if [ $rc -eq 42 ]; then
    mode=$([ "$mode" = info ] && echo read || echo info)   # 下次循环执行相反的 framework 命令
    continue
  fi
  sleep 5    # 崩溃退避
done
```

- 守护进程要切模式时：先把 `runtime.mode` 写进 `config.json`、把新模式写进 `/data/mode`（单行纯文本），HTTP 响应先发出去并 flush，然后 `os._exit(42)`。
- 包装循环看到 42 就翻转模式、停 / 启 framework、重启守护进程。切换期间 API 有几秒不可用（管理页按钮要能容忍一次连接失败并重试）。
- 守护进程以 `--mode` 启动：`info` 时清屏、渲染、启动触摸线程；`read` 时不画屏、不读触摸，只跑 HTTP 服务。
- `runtime.mode` 与 `/data/mode` 持久化：重启后若上次是看书模式，包装脚本只启动服务，不打断 framework。
- 包装循环用 `setsid` 脱离 framework 的进程组，否则 `stop framework` 时会被一起杀掉。
- `stop` / `start` 用宿主绝对路径（预期 `/sbin/stop`、`/sbin/start`，实现时在设备上确认），不依赖 PATH。

## 7. 渲染与刷新

- **每分钟**：整页重绘成 8 位灰度 PNG → 与上一帧逐像素比较得到变化区域 → 先 `fbink -b -g file=<区域裁剪图>,x=,y=` 只写帧缓冲，再 `fbink -s top=,left=,width=,height= -W <波形>` 只刷新该区域。含灰度的区域用 `GC16`，纯黑白区域用 `DU`（具体参数在设备上标定）。
- **全刷**：变化区域超过半个屏幕，或距上次全刷 ≥ `refresh.full_refresh_min`（默认 10 分钟）→ `fbink -c` + 整页 `-g`，清残影。切换页面时也全刷。
- **事件驱动**：投送、设置、课程、模式变更立即渲染，不等下一分钟。
- **天气**：每 `weather.interval_min`（默认 15 分钟）后台拉取；失败保留旧数据，页脚显示"天气 更新于 HH:MM"。
- **不休眠**：停掉 framework 后没有东西触发挂起；页面常亮。手动按电源键休眠，唤醒后主循环发现时间跳变立即重绘。
- **时间**：用系统时钟，时区由 chroot 环境变量固定。

## 8. 数据模型

`/data/config.json`（vfat 上，原子写）：

```json
{
  "version": 1,
  "settings": {
    "location": {"name": "北京", "latitude": 39.9042, "longitude": 116.4074},
    "weather": {"interval_min": 15},
    "refresh": {"interval_sec": 60, "full_refresh_min": 10},
    "http": {"port": 8080, "token": "3f9a1c2e7b4d8065"}
  },
  "courses": [
    {"id": "c1", "name": "数据结构", "day": 4, "start": "10:00", "end": "11:40", "location": "教三 201"}
  ],
  "push": [
    {"id": "p3", "type": "text", "title": "晚点记得取快递", "body": "…", "image": null,
     "created_at": "2026-12-31T08:12:00+08:00", "read": false}
  ],
  "runtime": {"mode": "info", "page": "home", "push_index": 0}
}
```

约束：

- `courses[].day`：1 = 周一 … 7 = 周日；按周循环
- `courses[].start/end`：`HH:MM`，`start < end`
- `courses[].name` ≤ 20 字，`location` ≤ 20 字（可为空）
- `push[].type`：`text` | `image` | `mixed`；`image` 是 `/data/push/<id>.png` 的文件名
- 投送最多保留最近 20 条，超出自动删除（连同图片）
- `settings.refresh.interval_sec`：30–60，默认 60（必须每分钟至少一次）
- `settings.http.token`：首次启动随机生成 16 位十六进制；`GET /api/state` 不返回它
- 渲染缓存：`weather.json`（最近一次天气）、`touch.json`（触摸标定）

## 9. HTTP 接口

Base：`http://<kindle-ip>:8080`
认证：`Authorization: Bearer <token>` 或查询参数 `t=<token>`；缺失或错误返回 401。
错误：`{"error": {"code": "invalid_request", "message": "…"}}`，状态码 400 / 401 / 404 / 409 / 413 / 500。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 手机管理页：带 token 访问后写 cookie；无 token 返回 401 和一句"扫 Kindle 屏幕上的二维码" |
| GET | `/api/state` | 全量快照：时间、模式、页面、设置、天气、今日课程、投送列表与未读数 |
| PUT | `/api/settings` | 局部更新：`location` / `weather` / `refresh`（`http` 的端口和 token 只能直接改 `config.json`，v1 不开放） |
| GET | `/api/geocode?q=城市` | 城市搜索（设备代理 Open-Meteo geocoding） |
| GET | `/api/courses?day=4` | 课程列表（省略 `day` 返回全部） |
| POST | `/api/courses` | 新增课程 → 201 |
| PUT | `/api/courses/{id}` | 局部更新 |
| DELETE | `/api/courses/{id}` | 删除 → 204 |
| PUT | `/api/schedule` | 整表替换：`{"courses": [...]}`，id 重新生成，校验同 POST |
| GET | `/api/push` | 投送列表与未读数 |
| POST | `/api/push/text` | `{"title", "body"}` |
| POST | `/api/push/image` | multipart `file=`，或 `{"image_base64"}`，或 `{"image_url"}` |
| POST | `/api/push/mixed` | 图片（同上三种来源）+ `{"title", "body"}` |
| POST | `/api/push/{id}/read` | 标记已读 |
| DELETE | `/api/push/{id}` | 删除一条 |
| DELETE | `/api/push` | 清空 |
| POST | `/api/screen/mode` | `{"mode": "info" \| "read"}` |
| POST | `/api/screen/page` | `{"page": "home" \| "push", "push_id": "p3"}` |
| POST | `/api/screen/refresh` | 立即渲染一帧；`{"full": true}` 强制全刷 |
| GET | `/api/screen.png` | 当前画面截图（最近一帧 PNG） |
| GET | `/api/openapi.json` | OpenAPI 3.1 描述 |

示例：

```bash
# 换地址（只给城市名，设备自己查经纬度）
curl -X PUT http://192.168.1.23:8080/api/settings \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"location": {"name": "上海"}}'

# 加一节课
curl -X POST http://192.168.1.23:8080/api/courses \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "操作系统", "day": 5, "start": "14:00", "end": "15:40", "location": "教二 305"}'

# 投一段文字
curl -X POST http://192.168.1.23:8080/api/push/text \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"title": "晚点记得取快递", "body": "驿站 22:00 关门"}'
```

投送限制：标题 ≤ 20 字，正文 ≤ 300 字（自动换行，放不下时自动缩小字号，仍放不下截断加省略号）；图片 ≤ 5 MB、≤ 4000×4000 像素，上传时转 8 位灰度并缓存为 PNG。`image_url` 只允许 http/https，最多 3 次跳转，≤ 5 MB（设备在局域网内，只对持 token 者开放，接受这个 SSRF 风险）。

### 9.1 AI 接入

- 任何 AI 拿到 `/api/openapi.json` 或上面的 curl 示例即可调用。
- 可选 MCP 包装 `mcp/infoscreen_mcp.py`：官方 MCP Python SDK，stdio 传输，跑在电脑上，通过环境变量 `INFOSCREEN_URL`、`INFOSCREEN_TOKEN` 指向设备。工具：`get_state`、`set_location`、`list_courses`、`add_course`、`update_course`、`delete_course`、`replace_schedule`、`push_text`、`push_image_url`、`list_pushes`、`delete_push`、`set_screen_mode`、`show_page`、`refresh_screen`、`get_screen_image`。

## 10. 手机管理页与二维码

- 主页二维码内容：`http://<kindle-ip>:8080/?t=<token>`。每次渲染读当前 IP，IP 变了自动重画。建议路由器给 Kindle 固定 IP。
- 二维码参数：版本 ≤ 3，模块 ≥ 4 px，静区 2 模块，容错 M。
- 管理页：单文件 HTML + 原生 JS，无外部依赖（局域网离线可用）。分区：
  1. 状态：当前模式 / 页面，"回到信息屏" / "去看书"按钮
  2. 位置：城市搜索 → 选择 → 保存
  3. 课程表：按天列出，增 / 改 / 删
  4. 投送：发文字、上传图片、列表与删除
  5. 设置：刷新间隔、全刷间隔、天气间隔
  6. 关于：API 地址、本次会话使用的 token（取自 URL / cookie，不额外请求）、OpenAPI 链接

## 11. 数据源

- **天气**：Open-Meteo（免 key；forecast / air-quality / geocoding 三个接口已测通，200，1–1.5 秒）
  - `https://api.open-meteo.com/v1/forecast?latitude=..&longitude=..&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code&daily=temperature_2m_max,temperature_2m_min&timezone=Asia%2FShanghai&forecast_days=1`
  - `https://air-quality-api.open-meteo.com/v1/air-quality?latitude=..&longitude=..&current=us_aqi`
  - WMO 天气码 → 中文描述 + 图标；`us_aqi` → 优 / 良 / 轻度污染 / 中度污染 / 重度污染 / 严重污染
- **农历**：`cnlunar`。日期模块显示干支年 + 农历月日（如"丙午年 冬月廿三"）；当天有节日时在星期旁追加（如"星期四 · 元旦"）。实现时用 `lunar-javascript` 的已知结果校验：2026-12-31 = 丙午年 冬月廿三 星期四。

## 12. 开机自启

- 首选：upstart 任务（`mntroot rw` 后写 `/etc/upstart/infoscreen.conf`），开机启动 `infoscreen.sh` 包装循环，按 `/data/mode` 进入对应模式。
- 备选：KUAL 菜单项手动启动。
- 守护进程崩溃由包装循环重启（5 秒退避）。日志写 `/data/logs/infoscreen.log`（2 个文件 × 1 MB 轮转）。

## 13. 实现第一步必须验证的事项

每一项都有回退方案；全部通过后再写正式功能。

| # | 验证 | 通过标准 | 回退 |
|---|---|---|---|
| 0 | 设备上能以 root 执行脚本的入口 | 能跑通一条 `sh` 命令 | 首选装 KUAL（5.16.2.1.1 软浮点用 `kindlepw2` / `coplate` 包）；备选复用 WinterBreak 的 `dialoger.html` 执行通道 |
| 1 | chroot 能起来 | loop 设备 + ext4 镜像 + bind mount 成功，chroot 内 `python3 -c "import PIL"` 通过 | 换 loop 镜像以外的方式（如在设备上直接 `apk add`） |
| 2 | chroot 内能调 fbink | 用宿主 loader 跑通一次 `fbink -g` 画图 | 把 fbink 和 `libc.so.6`、`libm.so.6` 拷进镜像 `/opt/fbink/` |
| 3 | `stop framework` 后触摸可读 | 能读到坐标并完成标定 | 去掉触摸：用手机 / API 切页，投送页无操作自动回主页 |
| 4 | `stop framework` 后 Wi-Fi 仍连 | 手机能访问管理页 | 保留 framework，`EVIOCGRAB` 抢触摸 + fbink 叠画 |
| 5 | `start framework` 能恢复书店 | Kindle 界面正常可用 | 只能重启设备 |
| 6 | 包装循环与守护进程在 `stop framework` 后存活 | 进程仍在，API 仍响应 | 改由 upstart 启动 |
| 7 | 退出码 42 的模式切换协议 | 点"看书"后回到书店，API 再切回信息屏成功 | 改成宿主侧 watcher 轮询 `/data/mode` |
| 8 | 刷新观感 | `DU` 局部刷新清晰、10 分钟全刷能清残影 | 调整波形 / 全刷间隔 |
| 9 | 电源键手动休眠 / 唤醒 | 唤醒后自动重绘 | 记录为已知限制 |

## 14. 目录结构

```
/mnt/b/workdir/kindle/
  docs/superpowers/specs/2026-12-31-kindle-info-screen-design.md
  device/
    bin/infoscreen.sh        # 启动 / 停止 / 切模式（KUAL 与 upstart 共用）
    app/                     # server / render / screen / touch / store / weather / lunar
    app/openapi.json
    web/index.html           # 手机管理页
    assets/fonts/  assets/icons/
  tools/
    build-rootfs.sh          # 生成 alpine ext4 镜像
    deploy.sh                # 拷到 Kindle 并启动
  mcp/infoscreen_mcp.py      # 可选 MCP 包装
  preview/layout.html        # 已定稿的版式预览
```

## 15. 已知限制与后续可扩展

已知限制：

- 背光（前光）亮度由 framework 管理，信息屏模式下保持 framework 停止前的亮度；要在"看书"模式下用 Kindle 设置调整。
- 模式切换的几秒内 API 不可用。

后续可扩展：

- 定时休眠（需要 RTC 唤醒闹钟）
- 背光亮度定时调节（需要 `lipc-set-prop`，走宿主侧包装脚本）
- 课程的单双周 / 学期周次
- 投送到达时自动切到投送页
- 天气数据源可插拔（Open-Meteo 不可达时换源）
