#!/bin/sh
# 在 WSL 上组装 Alpine armv7 rootfs 并打成 ext3 镜像。
# 注意：Kindle 3.0.35 内核只支持 ext3/ext2/cramfs/squashfs/vfat，不认 ext4（实测
# `mount -o loop alpine.img` 报 unknown filesystem type 'ext4'），所以用 ext3。
# 用法：sh tools/build-rootfs.sh [--dry-run]
# 需要 sudo（会提示输入密码）。工作目录必须在 ext4 文件系统上，
# 不要放在 /mnt 下的 Windows 分区（保留不了符号链接和权限）。
set -eu

WORK=${INFOSCREEN_BUILD_DIR:-$HOME/kindle-build}
DL=$WORK/downloads
ROOTFS=$WORK/rootfs
IMG=$WORK/alpine.img
IMG_SIZE_MB=512

ALPINE_URL=https://dl-cdn.alpinelinux.org/alpine/v3.21/releases/armv7/alpine-minirootfs-3.21.10-armv7.tar.gz
ALPINE_SHA=ec4f55df5f302ddcb92ebeae5d72f5a9155c2c0046e5b1136e9be2f7005128fe
APKTOOLS_URL=https://dl-cdn.alpinelinux.org/alpine/v3.21/main/x86_64/apk-tools-static-2.14.15-r0.apk
APKTOOLS_SHA=d412e2041d2a3e296026ef036f82575f3b3f7020ac782ef34098787843a1c5e9
CNLUNAR_URL=https://files.pythonhosted.org/packages/26/cf/4673d667f32575fe0f67bb13c40e2ac88d22f8aa64cba10782388ae0267a/cnlunar-0.2.5-py3-none-any.whl
CNLUNAR_SHA=053092c4733e16f8d447ffb9a0ff82823d49d0fa40fcd955fd5104ec09edab47
QRCODE_URL=https://files.pythonhosted.org/packages/dd/b8/d2d6d731733f51684bbf76bf34dab3b70a9148e8f2cef2bb544fccec681a/qrcode-8.2-py3-none-any.whl
QRCODE_SHA=16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f
REPO_MAIN=https://dl-cdn.alpinelinux.org/alpine/v3.21/main
REPO_COMMUNITY=https://dl-cdn.alpinelinux.org/alpine/v3.21/community

DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

say() { echo "[build-rootfs] $*"; }

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

fetch() {  # fetch URL OUT SHA256
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: curl -fsSL $1 -o $2 (sha256 $3)"
    return 0
  fi
  if [ -f "$2" ] && [ "$(sha256sum "$2" | cut -d' ' -f1)" = "$3" ]; then
    say "已缓存 $2"
    return 0
  fi
  curl -fsSL "$1" -o "$2"
  got=$(sha256sum "$2" | cut -d' ' -f1)
  if [ "$got" != "$3" ]; then
    echo "sha256 不匹配：$2" >&2
    echo "  期望 $3" >&2
    echo "  实际 $got" >&2
    exit 1
  fi
  say "已下载并校验 $2"
}

[ "$DRY" = 1 ] && echo "# dry-run"

run mkdir -p "$DL/alpine" "$DL/apk-tools" "$DL/wheels" "$WORK"

fetch "$ALPINE_URL" "$DL/alpine/alpine-minirootfs-3.21.10-armv7.tar.gz" "$ALPINE_SHA"
fetch "$APKTOOLS_URL" "$DL/apk-tools/apk-tools-static-2.14.15-r0.apk" "$APKTOOLS_SHA"
fetch "$CNLUNAR_URL" "$DL/wheels/cnlunar-0.2.5-py3-none-any.whl" "$CNLUNAR_SHA"
fetch "$QRCODE_URL" "$DL/wheels/qrcode-8.2-py3-none-any.whl" "$QRCODE_SHA"

APK=$DL/apk-tools/sbin/apk.static
run tar -xzf "$DL/apk-tools/apk-tools-static-2.14.15-r0.apk" -C "$DL/apk-tools" sbin/apk.static

run sudo rm -rf "$ROOTFS"
run mkdir -p "$ROOTFS"
run sudo tar -xzf "$DL/alpine/alpine-minirootfs-3.21.10-armv7.tar.gz" -C "$ROOTFS"

run sudo "$APK" --root "$ROOTFS" --arch armv7 --no-scripts --update-cache \
  --repository "$REPO_MAIN" --repository "$REPO_COMMUNITY" \
  add python3 py3-pillow busybox ca-certificates tzdata

run sudo mkdir -p "$ROOTFS/etc/ssl/certs" "$ROOTFS/app" "$ROOTFS/data" "$ROOTFS/host/mnt/us"
run sudo sh -c "cat $ROOTFS/usr/share/ca-certificates/mozilla/*.crt > $ROOTFS/etc/ssl/certs/ca-certificates.crt"
run sudo python3 -I -m zipfile -e "$DL/wheels/cnlunar-0.2.5-py3-none-any.whl" \
  "$ROOTFS/usr/lib/python3.12/site-packages"
run sudo python3 -I -m zipfile -e "$DL/wheels/qrcode-8.2-py3-none-any.whl" \
  "$ROOTFS/usr/lib/python3.12/site-packages"

if [ "$DRY" = 0 ]; then
  used=$(sudo du -sm "$ROOTFS" | cut -f1)
  say "rootfs 占用 ${used} MB"
  if [ "$used" -gt $((IMG_SIZE_MB - 32)) ]; then
    echo "rootfs 太大（${used} MB），镜像只有 ${IMG_SIZE_MB} MB" >&2
    exit 1
  fi
fi

run rm -f "$IMG"
run truncate -s "${IMG_SIZE_MB}M" "$IMG"
run sudo mkfs.ext3 -F -q -L infoscreen -d "$ROOTFS" "$IMG"
run ls -l "$IMG"
say "完成：$IMG"
