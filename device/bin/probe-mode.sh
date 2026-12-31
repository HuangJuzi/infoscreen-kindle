#!/bin/sh
# 验证项 6 / 7：先启动包装循环，再用本机 HTTP 把模式来回切一次。
# 结束后停在 read 模式（framework 在前台，书库入口还能用），包装循环留在后台。
# 用法：sh /mnt/us/infoscreen/bin/probe-mode.sh [--dry-run]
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

# 先把模式写死成 info，再启动包装循环（start 会挂 rootfs；loop 按 info 停 framework、起守护进程）
run sh -c "mkdir -p $BASE/data && echo info > $BASE/data/mode"
run sh "$BASE/bin/infoscreen.sh" start
run sleep 8
if ! run sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/probe_mode.py; then
  # 守护进程根本没起来时，循环会把 framework 留在停止状态——停掉循环把界面拉回来
  run sh "$BASE/bin/infoscreen.sh" stop
  run framework_start
  exit 1
fi
# 最后 probe_mode.py 已切回 read；留点时间让 framework 落稳
run sleep 8
