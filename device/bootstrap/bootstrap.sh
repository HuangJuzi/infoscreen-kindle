#!/bin/sh
# 设备侧引导脚本。由 trigger.html 通过 nativeBridge request_upload 以 root 触发。
# 用法：sh /mnt/us/infoscreen/bootstrap/bootstrap.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

log() { echo "[bootstrap] $*"; }

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

run mkdir -p "$BASE/data" "$BASE/logs" "$BASE/push" "$BASE/app" "$BASE/rootfs" "$BASE/bin"
run sh -c "{
  echo \"date: \$(date -u +%FT%TZ)\"
  echo \"uid: \$(id -u)\"
  echo \"uname: \$(uname -a)\"
  echo \"version: \$(cat /etc/version 2>/dev/null || echo unknown)\"
} > $BASE/logs/whoami.txt"
run sh -c "echo \"bootstrap ok \$(date -u +%FT%TZ)\" >> $BASE/logs/bootstrap.log"
log "done"
