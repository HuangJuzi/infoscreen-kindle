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

run mkdir -p "$DST/bin" "$DST/app" "$DST/bootstrap" "$DST/upstart" "$DST/config" "$DST/data/logs" "$DST/logs" "$DST/push"
run mkdir -p "$DST/assets/fonts" "$DST/assets/icons" "$DST/web"
run mkdir -p "$USB/documents"
run cp "$REPO"/device/bin/*.sh "$REPO"/device/bin/framework.lib "$DST/bin/"
run cp "$REPO"/device/app/*.py "$DST/app/"
run cp "$REPO"/device/app/*.json "$DST/app/" 2>/dev/null || true
run cp "$REPO"/device/bootstrap/bootstrap.sh "$REPO"/device/bootstrap/*.html "$DST/bootstrap/"
run cp "$REPO"/device/upstart/infoscreen.conf "$DST/upstart/"
run cp "$REPO"/device/config/screen.default.json "$DST/config/"
# 字体 / 图标 / 手机管理页：vfat 上的普通文件，chroot 里通过 bind 挂成 /assets、/web
run cp "$REPO"/device/assets/fonts/*.ttf "$DST/assets/fonts/"
run cp "$REPO"/device/assets/icons/*.png "$DST/assets/icons/"
if [ -d "$REPO/device/web" ]; then
  run cp -R "$REPO/device/web/." "$DST/web/"
fi
# 入口：书库里可点的脚本条目 + emergency 启动器目标 + 老式 ;log runme（同一份 entry.sh）
run cp "$REPO"/device/entry/entry.sh "$USB/documents/infoscreen.sh"
run cp "$REPO"/device/entry/entry.sh "$USB/emergency.sh"
run cp "$REPO"/device/entry/entry.sh "$USB/RUNME.sh"
# 删掉旧的 .run_emergency 书库条目：emergency 启动器会直接执行 /bin/sh /mnt/us/emergency.sh，
# 脚本按设计立刻退出，appmgrd 认为应用没起来，每次都弹「应用程序错误」（syslog 13:27:22 executable_not_running）。
# /mnt/us/emergency.sh 本身保留：kmc bridge 在 framework_ready 时直接跑它。
run rm -f "$USB/documents/infoscreen.run_emergency"
if [ "$WITH_IMAGE" = 1 ]; then
  run cp "$BUILD/alpine.img" "$DST/alpine.img"
fi
run ls -l "$DST/bin" "$DST/app"
echo "[deploy] 完成：$DST"
