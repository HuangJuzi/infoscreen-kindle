#!/bin/sh
# 在 chroot 里执行命令（清空环境，只留 TZ / PYTHONPATH / PATH 和 fbink 路径）。
# 用法：sh /mnt/us/infoscreen/bin/chroot-run.sh <命令...>
#       sh /mnt/us/infoscreen/bin/chroot-run.sh --dry-run <命令...>
set -eu

BASE=/mnt/us/infoscreen

if [ "${1:-}" = "--dry-run" ]; then
  echo "# dry-run"
  echo "# dry-run: chroot $BASE/rootfs /usr/bin/env -i TZ=Asia/Shanghai PYTHONPATH=/app PATH=/usr/bin:/bin <命令...>"
  exit 0
fi

if [ -f "$BASE/data/fbink.env" ]; then
  . "$BASE/data/fbink.env"
fi

LOADER=${INFOSCREEN_FBINK_LOADER:-/host/lib/ld-linux.so.3}
LIBPATH=${INFOSCREEN_FBINK_LIBPATH:-/host/lib:/host/usr/lib}
FBINK_BIN=${INFOSCREEN_FBINK_BIN:-/host/mnt/us/libkh/bin/fbink}

exec chroot "$BASE/rootfs" /usr/bin/env -i \
  TZ=Asia/Shanghai \
  PYTHONPATH=/app \
  PATH=/usr/bin:/bin \
  INFOSCREEN_FBINK_LOADER="$LOADER" \
  INFOSCREEN_FBINK_LIBPATH="$LIBPATH" \
  INFOSCREEN_FBINK_BIN="$FBINK_BIN" \
  "$@"
