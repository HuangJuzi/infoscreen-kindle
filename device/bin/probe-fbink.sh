#!/bin/sh
# 验证项 2：挂载 rootfs，在 chroot 里跑 probe_fbink.py。
# 用法：sh /mnt/us/infoscreen/bin/probe-fbink.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run sh "$BASE/bin/mount-rootfs.sh"
run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_fbink.py
