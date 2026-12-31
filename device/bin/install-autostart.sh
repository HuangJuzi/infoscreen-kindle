#!/bin/sh
# 安装 / 删除开机自启：mntroot rw 后写 /etc/upstart/infoscreen.conf，再 mntroot ro。
# 用法：sh /mnt/us/infoscreen/bin/install-autostart.sh install|remove [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
SRC=$BASE/upstart/infoscreen.conf
DST=${INFOSCREEN_UPSTART_DIR:-/etc/upstart}/infoscreen.conf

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
