# Kindle 信息屏 · 守护进程 / 渲染 / API / 手机页 Implementation Plan（计划 B+C）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把计划 A 验证过的运行环境变成完整的信息屏：配置存储、农历、天气、1072×1448 渲染、fbink 局部刷新、触摸、HTTP API + OpenAPI、手机管理页、可选 MCP 包装。

**Architecture:** 单进程多线程守护进程（`device/app/main.py` 装配，`daemon.py` 持共享状态与锁，`server.py` 用 `ThreadingHTTPServer`，`touch.py` 读 `/dev/input/event*`，天气线程拉 Open-Meteo）。所有模块在 chroot 的 `/app`（平铺，无 `app` 包）；字体/图标/手机页从 vfat 的 `assets/`、`web/` bind 挂载。模式切换沿用退出码 42 协议。

**Tech Stack:** Python 3.12（设备）/ 3.8（PC 单测）、Pillow 11 / 10、cnlunar 0.2.5、qrcode 8.2、标准库 HTTP、fbink 1.25.0、pytest。

**设计文档：** `docs/superpowers/specs/2026-12-31-kindle-info-screen-design.md` 第 4、6–11、14 节。

**约定：**
- 代码同时兼容 Python 3.8（PC）与 3.12（设备），不用 3.9+ 语法（如 `dict | dict`、`list[str]`）。
- 测试：`python3 -m pytest -q tests/`（PC 的 `pytest` 是 2.7，不能用）。
- 每个任务末尾 commit，提交信息末尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- 设备文件只读不执行；所有资源路径可被环境变量覆盖，便于单测。

---

### Task 1: 资源（字体 / 图标）与部署、挂载

**Files:**
- Create: `device/assets/fonts/{NotoSansSC-Regular,NotoSansSC-Bold,LXGWWenKai-Regular,BarlowCondensed-Bold}.ttf`
- Create: `tools/make_icons.py`、`device/assets/icons/*.png`（8 个 110×110 1-bit）
- Modify: `tools/deploy.sh`（拷 `assets/`、`web/`、`openapi.json`）
- Modify: `device/bin/mount-rootfs.sh` / `umount-rootfs.sh`（bind `$BASE/assets`→`/assets`、`$BASE/web`→`/web`）
- Test: `tests/test_scripts.py`（已有 deploy 全覆盖测试自动验证）、`tests/test_assets.py`

- [ ] 子集化字体（GB2312 + ASCII + 常用符号），Barlow Condensed 直接取上游 TTF。
- [ ] `tools/make_icons.py` 生成 8 个天气图标（sun / cloud / c-sun / fog / rain / heavy-rain / snow / thunder）。
- [ ] deploy 拷贝新目录；mount/umount 增加两个 bind；测试通过。

### Task 2: `store.py`（配置、校验、投送队列）

**Files:** Create `device/app/store.py`、`tests/test_store.py`

- [ ] `default_config()`、`new_token()`、`load(path)`（缺字段补默认、坏 JSON 备份后重置、首次生成 token）、`save(path, cfg)`（tmp + fsync + os.replace）。
- [ ] `ValidationError`；`validate_course(data, partial=False)`：day 1–7、`HH:MM`、start<end、name 1–20 字、location 0–20 字。
- [ ] `next_id(prefix, items)` → `c1`/`p1`…；`add_course` / `update_course` / `delete_course` / `replace_schedule`。
- [ ] `add_push`（insert(0)，超 20 条裁掉并返回被删项以便删图）、`mark_read`、`delete_push`、`clear_push`、`unread_count`、`clamp_push_index`。
- [ ] `courses_on_day(cfg, day)`、`courses_today(cfg, date)`（按 start 排序）。
- [ ] `update_settings(cfg, patch)`：location（name/latitude/longitude）、weather.interval_min（5–240）、refresh.interval_sec（30–60）、refresh.full_refresh_min（1–240）；拒绝 `http`。
- [ ] `public_settings(cfg)`（去掉 http）。

### Task 3: `lunar.py`

**Files:** Create `device/app/lunar.py`、`tests/test_lunar.py`

- [ ] `info(date)` → `{weekday, lunar_year, lunar_date, festival, day_of_year}`。
- [ ] 用 cnlunar：`year8Char+"年"`、`lunarMonthCn` 去「大/小」+ `lunarDayCn`（闰月保留「闰」）、`weekDayCn`。
- [ ] 节日优先级：法定节日（去「节」字尾）> 节气 > 其他农历节日；2026-12-31 = 丙午年 冬月廿三 星期四（第 365 天）。
- [ ] cnlunar 异常时降级（星期 + 空农历）。

### Task 4: `weather.py`

**Files:** Create `device/app/weather.py`、`tests/test_weather.py`

- [ ] `WMO` 表（code → (中文描述, 图标名)），`aqi_level(us_aqi)`。
- [ ] `fetch(lat, lon, timeout=10)` → 合并 forecast + air-quality；空气接口失败不致命（aqi=None）。
- [ ] `geocode(q, timeout=10)` → `[{name, admin1, country, latitude, longitude}]`。
- [ ] `load_cache(path)` / `save_cache(path, data)`（原子写）。
- [ ] 所有 URL 为模块常量，测试里 monkeypatch `urllib.request.urlopen`。

### Task 5: `render.py`

**Files:** Create `device/app/render.py`、`tests/test_render.py`

- [ ] 常量与字体加载（`/assets/fonts`，环境变量 `INFOSCREEN_ASSETS` 覆盖；`font(kind, size)` 带缓存）。
- [ ] 主页四模块 + 页脚 + 二维码 + 底栏（按 `preview/layout.html` 的真实像素坐标）：
  - 时间 `(56,56,600,300)`：`HH:MM` 186 num（字距 -5），表头右侧 上午/下午。
  - 日期 `(684,56,332,300)`：日 112 num、`12月/2026` 38 bold、星期 44 bold（有节日时旁接 32 px 节日）、农历 26；表头右侧 `第 N 天`。
  - 天气 `(56,384,960,200)`：图标 110、温度 104 num、描述 32、最高/最低/湿度/空气 四列；无数据时占位；表头右侧 `多云 · 体感 10°`。
  - 今日课程 `(56,612,960,500)`：行高 105，时间 34 num 宽 250、课名 36（下一节 38 bold + 3px 框 + 「下一节」标签）、地点 28 宽 250、状态 130 右对齐（已结束 dim + 删除线）；最多显示 4 行，表头 `N 节 · 下一节 HH:MM` / `今日已结束` / `今日无课`。
  - 页脚 `更新于 HH:MM`、说明行（天气来源 / 农历来源 / 刷新间隔 / 失败时 `天气 更新于 HH:MM`）、二维码 `(856,1140)` 160×160 边框 3 内边距 8（内容 `http://<ip>:<port>/?t=<token>`，版本 ≤3、模块 4 px、静区 2、ECC M）、`扫码设置 / 手机管理页`。
  - 底栏 `top=1336` 高 112，三等分；当前页黑底白字；投送未读角标。
- [ ] 投送页：图片（cover 裁剪 1072×1336 + 左上「图片投送 · HH:MM」标签）、文字（`(120,400)` 宽 832：dim 标签 26 字距 6、标题 80 bold、8px 短线、正文 52 楷体 行高 1.7；自动换行 + 缩小 + 截断省略号）、图文混排（图 0–700，下 700–1336 4px 分隔、内边距 60/120、标题 60 bold、正文 44 楷体）、空页「暂无投送」；多于一條时右上角画 ◀ ▶（与命中区一致，到头变灰）。
- [ ] `render_page(cfg, now, weather, ip, token=None)` 按 `runtime.page` 分派。

### Task 6: `screen.py`

**Files:** Create `device/app/screen.py`、`tests/test_screen.py`

- [ ] `decide(prev, curr, now_ts, last_full_ts, refresh_cfg, screen_cfg, force_full=False)` 纯函数：
  首帧/强制/页面切换/变化面积 > 半屏/距上次全刷 ≥ full_refresh_min → `full`；无变化 → `none`；否则 `partial`，含灰度 `waveform_gray`，纯黑白 `waveform_bw`。
- [ ] `Screen(data_dir, screen_cfg, runner=fbink.run)`：`apply(img, force_full=False, page_changed=False)`：
  full → `-k`（或 `-fk` 若 `full_refresh_flash`）+ 整页 `-g`；partial → 裁图存 PNG + `-b -g` + `-s -W`；保存 `frame.png`；写 `render.log`。
- [ ] 失败（rc≠0）保留旧 `prev` 并在结果里标记，不抛异常。
- [ ] 加载 `data/screen.json`（缺省用 `config/screen.default.json` 的值）。

### Task 7: `touch.py`

**Files:** Create `device/app/touch.py`、`tests/test_touch.py`

- [ ] `hit_test(x, y, page, push_count, push_index)`：底栏三等分 → `("tab", name)`；投送页右上 ◀/▶ → `("push_prev",)`/`("push_next",)`（越界返回 None 由调用方忽略或变灰）；其他 None。
- [ ] `parse_events(buf, state)` 纯函数：解析 `=llHHi` 16 字节事件，`EV_ABS` 记录 x/y，`EV_SYN/SYN_REPORT` 且有 x、y → 产出原始点。
- [ ] `TouchReader(callback, cal_path, device_glob="/dev/input/event*", debounce=0.35)`：select 循环，仿射换算（`touchmap`），去抖后回调屏幕坐标；无标定文件或设备时静默不启动。

### Task 8: `server.py` + `openapi.json`

**Files:** Create `device/app/server.py`、`device/app/openapi.json`、`tests/test_server.py`

- [ ] 路由（认证：`Authorization: Bearer` / `?t=` / cookie `token`；`/api/*` 未认证 401；`GET /` 无 token 401 文本「请扫描 Kindle 屏幕上的二维码」，带 `?t=` 写 cookie）：
  `GET /`、`GET /healthz`（无认证，兼容旧探针）、`POST /mode`（旧探针兼容）、
  `GET /api/state`、`PUT /api/settings`、`GET /api/geocode`、`GET/POST /api/courses`、`PUT/DELETE /api/courses/{id}`、`PUT /api/schedule`、
  `GET/POST /api/push`（DELETE 清空）、`POST /api/push/{text,image,mixed}`、`POST /api/push/{id}/read`、`DELETE /api/push/{id}`、
  `POST /api/screen/{mode,page,refresh}`、`GET /api/screen.png`、`GET /api/openapi.json`。
- [ ] 错误格式 `{"error": {"code", "message"}}`，状态码 400/401/404/413/500；请求体 > 8 MB → 413。
- [ ] 图片三种来源：multipart `file=`、`image_base64`（支持 data URL 前缀）、`image_url`（http/https、≤3 次跳转、≤5 MB）；≤4000×4000，转 8 位灰度 PNG 存 `/data/push/<id>.png`。
- [ ] 文字限制：标题 ≤20、正文 ≤300；投送只保留 20 条，删除时清理图片文件。
- [ ] 设置 `location` 只给 `name` 时用 `geocode` 查经纬度；查不到 400。
- [ ] `openapi.json`：OpenAPI 3.1.0，全部路径与 schema，bearerAuth。

### Task 9: `daemon.py` + `main.py`

**Files:** Create `device/app/daemon.py`、重写 `device/app/main.py`、`tests/test_daemon.py`

- [ ] `Daemon`：持 `cfg`、锁、`render_event`、`weather_event`、`weather` 缓存、`Screen`、`last_full`、`pending_read`；所有写操作 `store.save` 后 `request_render()`。
- [ ] 主循环（info）：每 `refresh.interval_sec` 渲染；`render_event` 立即唤醒；墙钟与单调钟漂移 > 5 s（休眠唤醒）→ 整页重绘；投送页停留满 5 s → 标已读并重绘角标。
- [ ] read 模式：不画屏、不读触摸，只跑 HTTP + 天气。
- [ ] 触摸命中：底栏 主页/投送/看书；看书 → `switch_mode("read")` + `os._exit(42)`；投送 ◀ ▶ 翻页。
- [ ] `switch_mode(target)`：写 `config.json` 的 `runtime.mode` + `/data/mode`，返回 `switched`；HTTP 先回包再 `os._exit(42)`。
- [ ] 天气线程：启动即拉，之后每 `interval_min` 或 `weather_event`；失败保留旧缓存并记录 `failed_at`（页脚显示）。
- [ ] `main.py`：解析 `--mode`，环境变量 `INFOSCREEN_DATA`/`INFOSCREEN_WEB`/`INFOSCREEN_ASSETS`/`INFOSCREEN_PORT`；装配各线程；`addr.txt`。

### Task 10: 手机管理页 `device/web/index.html`

**Files:** Create `device/web/index.html`、`tests/test_web.py`

- [ ] 单文件、无外部依赖；token 取自 URL 或 cookie；分区：状态、位置、课程表、投送（文字/图片/图文、列表、删除）、设置、关于（API 地址、token、OpenAPI 链接）。
- [ ] 模式切换按钮容忍一次连接失败并重试（切换期间 API 有几秒不可用）。

### Task 11: MCP 包装 `mcp/infoscreen_mcp.py`

**Files:** Create `mcp/infoscreen_mcp.py`、`tests/test_mcp.py`

- [ ] `Client`（urllib，`INFOSCREEN_URL` / `INFOSCREEN_TOKEN`）与 15 个工具函数：`get_state`、`set_location`、`list_courses`、`add_course`、`update_course`、`delete_course`、`replace_schedule`、`push_text`、`push_image_url`、`list_pushes`、`delete_push`、`set_screen_mode`、`show_page`、`refresh_screen`、`get_screen_image`。
- [ ] `build_server()` 延迟导入 `mcp.server.fastmcp.FastMCP`，stdio 运行；未安装 SDK 时给出安装提示。

### Task 12: 全量测试 + 部署 + 设备验证清单

- [ ] `python3 -m pytest -q tests/` 全绿。
- [ ] `sh tools/deploy.sh` 同步到设备；更新验证报告「计划 B」一节与设备操作步骤。
- [ ] 设备验证：渲染主页、二维码扫码、手机页改城市/课程、投送文字/图片/混排、触摸切页、看书/回信息屏、每分钟刷新。
