#!/bin/sh
# 挂载 rootfs 镜像并 bind 挂载宿主目录（幂等，可重复执行）。
# 用法：sh /mnt/us/infoscreen/bin/mount-rootfs.sh [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
IMG=$BASE/alpine.img
MNT=$BASE/rootfs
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

is_mounted() { grep -qs " $1 " "$MOUNTS"; }

dev_of() { stat -c %d "$1" 2>/dev/null || echo "?"; }

# 已挂载但源和目标的 st_dev 不一致：说明是 USB 拔插前留下的旧 bind 挂载
# （/mnt/us 重新挂载后换了 superblock），必须卸掉重挂。
is_stale_bind() {  # is_stale_bind SRC DST
  [ "$DRY" = 1 ] && return 1
  is_mounted "$2" || return 1
  s=$(dev_of "$1")
  d=$(dev_of "$2")
  [ "$s" != "?" ] && [ "$d" != "?" ] && [ "$s" != "$d" ]
}

bind() {  # bind SRC DST
  if is_stale_bind "$1" "$2"; then
    run umount -l "$2" 2>/dev/null || true
  fi
  if ! is_mounted "$2"; then
    if [ -f "$1" ]; then
      # 绑定单个文件时，目标必须是个文件；mkdir 会把它变成目录导致 mount 失败。
      run touch "$2"
    else
      run mkdir -p "$2"
    fi
    run mount --bind "$1" "$2"
  fi
}

if ! is_mounted "$MNT"; then
  run mkdir -p "$MNT"
  # 显式写 -t ext3：Kindle 3.0.35 内核不认 ext4，auto 探测也不可靠
  run mount -t ext3 -o loop "$IMG" "$MNT"
fi

bind /proc "$MNT/proc"
bind /sys "$MNT/sys"
bind /dev "$MNT/dev"
bind /tmp "$MNT/tmp"
bind / "$MNT/host"
bind /mnt/us "$MNT/host/mnt/us"
if [ "$DRY" = 0 ] && is_mounted "$MNT/host"; then
  mount -o remount,ro,bind "$MNT/host" 2>/dev/null || echo "[mount] /host 保持可写（remount ro 失败）"
fi
bind "$BASE/data" "$MNT/data"
bind "$BASE/app" "$MNT/app"
bind "$BASE/assets" "$MNT/assets"
bind "$BASE/web" "$MNT/web"
if [ -f /etc/resolv.conf ] && [ -d "$MNT/etc" ]; then
  bind /etc/resolv.conf "$MNT/etc/resolv.conf"
fi

echo "[mount] ok: $MNT"
