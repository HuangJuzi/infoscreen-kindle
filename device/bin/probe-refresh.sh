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
  framework_restore_on_exit() { :; }
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

framework_restore_on_exit

run sh "$BASE/bin/infoscreen.sh" stop
run framework_stop
run sleep 3
run sh "$BASE/bin/mount-rootfs.sh"
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_refresh.py
run framework_start
