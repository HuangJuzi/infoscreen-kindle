#!/bin/sh
# 设备环境诊断：只读，不改任何东西。把文件系统/内核模块/loop 设备的情况写到 logs/diag.txt。
# 起因：probe-env 第一步 `mount -o loop alpine.img` 报 `unknown filesystem type 'ext4'`。
# 用法：sh /mnt/us/infoscreen/bin/diag.sh [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
OUT=$BASE/logs/diag.txt
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ "$DRY" = 1 ]; then
  echo "# dry-run"
  echo "# dry-run: 写诊断信息到 $OUT"
  exit 0
fi

mkdir -p "$BASE/logs"
{
  echo "=== date ==="; date
  echo "=== uname ==="; uname -a
  echo "=== /proc/filesystems ==="; cat /proc/filesystems
  echo "=== lsmod ==="; cat /proc/modules 2>&1 | head -50
  echo "=== /lib/modules ==="; ls -l /lib/modules 2>&1; find /lib/modules -name '*.ko*' 2>/dev/null | head -60
  echo "=== /lib/modules/ext4 search ==="; find / -name 'ext4.ko*' -o -name 'ext3.ko*' -o -name 'ext2.ko*' -o -name 'loop.ko*' 2>/dev/null | head
  echo "=== loop devices ==="; ls -l /dev/loop* 2>&1; ls -l /dev/block 2>&1 | head
  echo "=== losetup ==="; which losetup 2>&1; losetup -f 2>&1; losetup -a 2>&1 | head
  echo "=== network ==="; ip -4 addr 2>&1 || ifconfig -a 2>&1; ip route 2>&1
  echo "=== /proc/net/dev ==="; cat /proc/net/dev
  echo "=== /proc/mounts ==="; cat /proc/mounts
  echo "=== df ==="; df -h 2>&1
  echo "=== meminfo ==="; head -5 /proc/meminfo
  echo "=== mount binaries ==="; ls -l /sbin/mount /bin/mount /usr/sbin/mount /usr/bin/mount 2>&1
  echo "=== mkfs tools ==="; which mke2fs mkfs.ext4 mkfs.ext3 mkfs.ext2 e2fsck tune2fs mksquashfs 2>&1
  echo "=== busybox ==="; which busybox 2>&1; busybox 2>&1 | head -3
  echo "=== insmod ==="; which insmod modprobe 2>&1
} > "$OUT" 2>&1

echo "[diag] wrote $OUT"
