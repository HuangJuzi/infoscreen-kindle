#!/bin/sh
# 卸载 mount-rootfs.sh 挂的所有东西（逆序）。卸不掉时退到懒卸载（-l），单个失败不中止。
# 用法：sh /mnt/us/infoscreen/bin/umount-rootfs.sh [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
MNT=$BASE/rootfs
IMG=$BASE/alpine.img
MOUNTS=${INFOSCREEN_MOUNTS:-/proc/mounts}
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
  "$MNT/etc/resolv.conf" "$MNT/app" "$MNT/assets" "$MNT/web" "$MNT/data" \
  "$MNT/host/mnt/us" "$MNT/host" \
  "$MNT/tmp" "$MNT/dev" "$MNT/sys" "$MNT/proc" "$MNT"
do
  if grep -qs " $m " "$MOUNTS"; then
    if [ "$DRY" = 1 ]; then
      run umount "$m"
      continue
    fi
    # 设备忙时普通 umount 会失败；退到懒卸载，下次 mount-rootfs 会重新 bind
    if ! umount "$m" 2>/dev/null; then
      if ! umount -l "$m" 2>/dev/null; then
        echo "[umount] $m 卸不掉（继续）" >&2
      fi
    fi
  fi
done

# 卸掉镜像对应的 loop 设备：USB 拔插后旧的 loop 设备还占着旧 vfat 上的文件，
# 不释放的话每次拔插泄漏一个 loop，十几次后就没 loop 可用了。
if [ "$DRY" = 0 ] && command -v losetup >/dev/null 2>&1; then
  for dev in $(losetup -a 2>/dev/null | grep -F "($IMG)" | cut -d: -f1); do
    losetup -d "$dev" 2>/dev/null || true
  done
fi

echo "[umount] ok"
