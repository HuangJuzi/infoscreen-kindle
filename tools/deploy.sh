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
run cp "$REPO"/device/bin/*.sh "$REPO"/device/bin/framework.lib "$DST/bin/"
run cp "$REPO"/device/app/*.py "$DST/app/"
run cp "$REPO"/device/bootstrap/bootstrap.sh "$REPO"/device/bootstrap/trigger.html "$DST/bootstrap/"
run cp "$REPO"/device/upstart/infoscreen.conf "$DST/upstart/"
run cp "$REPO"/device/config/screen.default.json "$DST/config/"
if [ "$WITH_IMAGE" = 1 ]; then
  run cp "$BUILD/alpine.img" "$DST/alpine.img"
fi
run ls -l "$DST/bin" "$DST/app"
echo "[deploy] 完成：$DST"
