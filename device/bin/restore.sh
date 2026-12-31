#!/bin/sh
# 把 framework 拉回来（界面回到书库）。用于脚本被中途打断、framework 停在停止状态时。
# 用法：sh /mnt/us/infoscreen/bin/restore.sh [--dry-run]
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
  framework_start() { :; }
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

# 界面回书库：先停掉可能还在跑的包装循环（它会在 info 模式停 framework）
run sh "$BASE/bin/infoscreen.sh" stop
run framework_start
