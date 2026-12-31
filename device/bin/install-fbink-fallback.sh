#!/bin/sh
# 回退方案：把 fbink 和宿主 libc/libm/loader 拷进镜像 /opt/fbink，
# 并写 /mnt/us/infoscreen/data/fbink.env 让 chroot-run.sh 改用镜像内的副本。
# 用法：sh /mnt/us/infoscreen/bin/install-fbink-fallback.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
MNT=$BASE/rootfs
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
run mkdir -p "$MNT/opt/fbink/lib"
run cp /mnt/us/libkh/bin/fbink "$MNT/opt/fbink/fbink"
run cp /lib/ld-linux.so.3 /lib/libc.so.6 /lib/libm.so.6 "$MNT/opt/fbink/lib/"
run sh -c "printf '%s\n' \
  'INFOSCREEN_FBINK_LOADER=/opt/fbink/lib/ld-linux.so.3' \
  'INFOSCREEN_FBINK_LIBPATH=/opt/fbink/lib' \
  'INFOSCREEN_FBINK_BIN=/opt/fbink/fbink' > $BASE/data/fbink.env"
run sh "$BASE/bin/umount-rootfs.sh"
