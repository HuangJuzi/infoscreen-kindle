#!/bin/sh
# 验证项 4 / 5 / 6：stop framework 后的 Wi-Fi 与进程存活、start framework 能否恢复。
# 结果写 /mnt/us/infoscreen/logs/probe_framework.txt。
# 用法：sh /mnt/us/infoscreen/bin/probe-framework.sh [--dry-run]
set -eu

BASE=/mnt/us/infoscreen
LOG=$BASE/logs/probe_framework.txt
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
  framework_restore_on_exit() { :; }
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

note() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: note $*"
  else
    echo "$*" >> "$LOG"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

framework_restore_on_exit

run rm -f "$LOG" "$BASE/logs/survivor.txt"
note "== stop / start 路径"
note "STOP_BIN=$STOP_BIN START_BIN=$START_BIN"
note "== 输入设备"
run sh -c "cat /proc/bus/input/devices >> $LOG 2>&1"
note "== 网络（停 framework 之前）"
run sh -c "ip -4 addr show >> $LOG 2>&1 || ifconfig -a >> $LOG 2>&1"
run sh -c "ip route >> $LOG 2>&1"
run sh -c "ping -c 2 -W 3 223.5.5.5 >> $LOG 2>&1 || echo 'ping 失败（停 framework 之前）' >> $LOG"
note "== 起一个脱离进程组的哨兵（25 秒后写 survivor.txt）"
run sh -c "setsid sh -c 'sleep 25; echo alive > $BASE/logs/survivor.txt' >/dev/null 2>&1 &"
note "== stop framework"
run framework_stop
run sleep 5
note "== 停 framework 之后"
run sh -c "ps >> $LOG 2>&1"
run sh -c "ip -4 addr show >> $LOG 2>&1 || ifconfig -a >> $LOG 2>&1"
run sh -c "ping -c 2 -W 3 223.5.5.5 >> $LOG 2>&1 || echo 'ping 失败（停 framework 之后）' >> $LOG"
run sleep 25
run sh -c "cat $BASE/logs/survivor.txt >> $LOG 2>&1 || echo '哨兵没活下来' >> $LOG"
note "== start framework"
run framework_start
run sleep 10
run sh -c "ps >> $LOG 2>&1"
note "== 结束（请人眼确认 Kindle 界面是否恢复）"
