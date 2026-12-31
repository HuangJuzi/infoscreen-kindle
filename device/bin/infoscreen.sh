#!/bin/sh
# 信息屏宿主侧包装：挂载 rootfs，按 /data/mode 停 / 启 framework，跑守护进程，
# 守护进程以 42 退出时翻转模式并重启。
# 用法：
#   sh /mnt/us/infoscreen/bin/infoscreen.sh start|stop|status [--dry-run]
#   sh /mnt/us/infoscreen/bin/infoscreen.sh loop [--dry-run]   （内部使用）
set -eu

BASE=/mnt/us/infoscreen
RUN=$BASE/run
PIDFILE=$RUN/infoscreen.pid
MODEFILE=$BASE/data/mode
LOGFILE=$BASE/logs/infoscreen.log

DRY=0
for a in "$@"; do
  [ "$a" = "--dry-run" ] && DRY=1
done
CMD=${1:-status}
[ "$CMD" = "--dry-run" ] && CMD=status

if [ -f "$BASE/bin/framework.lib" ]; then
  . "$BASE/bin/framework.lib"
else
  [ "$DRY" = 1 ] || { echo "缺少 $BASE/bin/framework.lib" >&2; exit 1; }
  STOP_BIN=/sbin/stop
  START_BIN=/sbin/start
fi

run() {
  if [ "$DRY" = 1 ]; then
    echo "# dry-run: $*"
  else
    "$@"
  fi
}

loop() {
  mkdir -p "$RUN"
  echo $$ > "$PIDFILE"
  child=""
  trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null || true; fi; exit 0' TERM INT
  mode=$(cat "$MODEFILE" 2>/dev/null || echo info)
  while true; do
    if [ "$mode" = info ]; then
      framework_stop
    else
      framework_start
    fi
    # 注意：这里按脚本路径启动，而不是按模块名启动——镜像里 /app 是平铺的模块目录，
    # 没有 app 包，直接按路径跑才能 import 到同目录的 fbink / modefile。
    sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/main.py --mode "$mode" &
    child=$!
    rc=0
    wait "$child" || rc=$?
    child=""
    if [ "$rc" -eq 42 ]; then
      if [ "$mode" = info ]; then mode=read; else mode=info; fi
      continue
    fi
    echo "[infoscreen] 守护进程退出 rc=$rc，5 秒后重启" >> "$LOGFILE"
    sleep 5
  done
}

start() {
  run mkdir -p "$RUN" "$BASE/logs"
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "[infoscreen] 已在运行 pid=$(cat "$PIDFILE")"
    return 0
  fi
  # 重启后 rootfs 还没挂（probe 脚本都是自己挂的，包装循环之前没人管）；
  # loop 里的 chroot-run 依赖挂载，所以在这里挂好再起循环。mount-rootfs.sh 是幂等的。
  run sh "$BASE/bin/mount-rootfs.sh"
  run sh -c "setsid nohup sh $BASE/bin/infoscreen.sh loop >> $LOGFILE 2>&1 &"
  echo "[infoscreen] 已启动"
}

stop() {
  if [ -f "$PIDFILE" ]; then
    pid=$(cat "$PIDFILE")
    run kill "$pid" 2>/dev/null || true
    run sleep 2
    run rm -f "$PIDFILE"
  fi
  echo "[infoscreen] 已停止"
}

status() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "[infoscreen] 运行中 pid=$(cat "$PIDFILE") mode=$(cat "$MODEFILE" 2>/dev/null || echo info)"
  else
    echo "[infoscreen] 未运行"
  fi
}

[ "$DRY" = 1 ] && echo "# dry-run"

case "$CMD" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  loop)
    if [ "$DRY" = 1 ]; then
      echo "# dry-run: 进入模式循环（不执行）"
    else
      loop
    fi
    ;;
  *)
    echo "用法：infoscreen.sh {start|stop|status|loop}" >&2
    exit 1
    ;;
esac
