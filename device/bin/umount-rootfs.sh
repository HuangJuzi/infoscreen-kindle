#!/bin/sh
# 卸载 mount-rootfs.sh 挂的所有东西（逆序）。
# 用法：sh /mnt/us/infoscreen/bin/umount-rootfs.sh [--dry-run]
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

for m in \
  "$MNT/etc/resolv.conf" "$MNT/app" "$MNT/data" \
  "$MNT/host/mnt/us" "$MNT/host" \
  "$MNT/tmp" "$MNT/dev" "$MNT/sys" "$MNT/proc" "$MNT"
do
  if grep -qs " $m " /proc/mounts; then
    run umount "$m"
  fi
done

echo "[umount] ok"
