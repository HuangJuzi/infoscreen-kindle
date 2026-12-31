#!/bin/sh
# 信息屏宿主侧包装：挂载 rootfs，按 /data/mode 停 / 启 framework，跑守护进程，
# 守护进程以 42 退出时翻转模式并重启。
# 用法：
#   sh /mnt/us/infoscreen/bin/infoscreen.sh start|stop|status [--dry-run]
#   sh /mnt/us/infoscreen/bin/infoscreen.sh supervise|loop   （内部使用）
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
RUN=$BASE/run
PIDFILE=$RUN/infoscreen.pid
SUPERVISORPID=$RUN/supervisor.pid
DAEMONPID=$RUN/daemon.pid
MODEFILE=$BASE/data/mode
LOGFILE=$BASE/logs/infoscreen.log
UPSTART_DIR=${INFOSCREEN_UPSTART_DIR:-/etc/upstart}
USB_ROOT=${INFOSCREEN_USB_ROOT:-/mnt/us}
MOUNTS=${INFOSCREEN_MOUNTS:-/proc/mounts}
MNT=$BASE/rootfs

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

# loop/supervise 内部写日志：/mnt/us 不在时静默失败，绝不能因此退出
log() {
  [ "$DRY" = 1 ] && return 0
  printf '%s\n' "[loop] $(date '+%m-%d %H:%M:%S' 2>/dev/null) $*" >> "$LOGFILE" 2>/dev/null || true
}

# 列出残留的守护进程 pid（按命令行匹配 /app/main.py；entry.sh/dispatch.sh 里没有这个串）
daemon_pids() {
  if [ -f "$DAEMONPID" ]; then
    pid=$(cat "$DAEMONPID" 2>/dev/null || true)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      echo "$pid"
    fi
  fi
  # ps 的输出格式随 busybox 版本不同（有的第一列是 USER），取行里第一个纯数字字段当 pid
  ps 2>/dev/null | grep "[a]pp/main.py" | while read -r line; do
    for f in $line; do
      case "$f" in
        *[!0-9]*) ;;
        *) echo "$f"; break ;;
      esac
    done
  done
}

# 杀掉 pid 并等它退出，等不到就 KILL（PIDFILE 里的 pid 可能是旧进程，绝不能留着）
kill_wait() {  # kill_wait PID
  pid=$1
  [ -n "$pid" ] || return 0
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  run kill "$pid" 2>/dev/null || true
  if [ "$DRY" = 1 ]; then
    run sleep 1
    return 0
  fi
  i=0
  while [ "$i" -lt 5 ] && kill -0 "$pid" 2>/dev/null; do
    sleep 1
    i=$((i + 1))
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
    sleep 1
  fi
}

# 清掉旧 supervisor、loop 和守护进程。USB 拔插后 /mnt/us 换了挂载，旧进程的 bind 挂载和
# 日志 fd 都指向旧挂载：只靠 pidfile 判断「已在运行」会留下一个什么也写不进去的僵尸循环。
cleanup_old() {
  if [ -f "$SUPERVISORPID" ]; then
    kill_wait "$(cat "$SUPERVISORPID" 2>/dev/null || true)"
  fi
  if [ -f "$PIDFILE" ]; then
    kill_wait "$(cat "$PIDFILE" 2>/dev/null || true)"
  fi
  for pid in $(daemon_pids); do
    kill_wait "$pid"
  done
  if [ "$DRY" = 1 ]; then
    run rm -f "$PIDFILE" "$SUPERVISORPID" "$DAEMONPID"
  else
    rm -f "$PIDFILE" "$SUPERVISORPID" "$DAEMONPID"
  fi
}

# 设备上装的 upstart 配置与仓库版本不一致时同步过去（旧版配置会直接 /sbin/stop framework）
sync_upstart() {
  src=$BASE/upstart/infoscreen.conf
  dst=$UPSTART_DIR/infoscreen.conf
  if [ -f "$src" ] && [ -d "$UPSTART_DIR" ] && ! cmp -s "$src" "$dst" 2>/dev/null; then
    run sh "$BASE/bin/install-autostart.sh" install
  fi
}

# 跑掉 data/next-action 里排队的动作（USB 插拔后 kmc bridge 不一定再跑 emergency.sh）
run_pending() {
  if [ -f "$BASE/data/next-action" ] && [ -s "$BASE/data/next-action" ]; then
    run sh "$BASE/bin/dispatch.sh"
  fi
}

# /mnt/us 可用且 rootfs 里的 bind 挂载还指向当前 /mnt/us（不是 USB 拔插前留下的旧挂载）。
# 判断方法：在 /mnt/us 上建一个探针文件，看 rootfs/host/mnt/us 里能否看到它。
# USB 插着时 /mnt/us 是卸掉的；拔出后重新挂载换了 superblock，旧 bind 挂载就看不到新文件了。
mounts_fresh() {
  [ -f "$USB_ROOT/infoscreen/alpine.img" ] || return 1
  grep -qs " $MNT " "$MOUNTS" || return 1
  probe=".mount-probe.$$"
  if ! touch "$USB_ROOT/infoscreen/run/$probe" 2>/dev/null; then
    return 1
  fi
  if [ -f "$MNT/host/mnt/us/infoscreen/run/$probe" ]; then
    rm -f "$USB_ROOT/infoscreen/run/$probe" "$MNT/host/mnt/us/infoscreen/run/$probe" 2>/dev/null || true
    return 0
  fi
  rm -f "$USB_ROOT/infoscreen/run/$probe" 2>/dev/null || true
  return 1
}

# 进程还活着（排除已退出但还没 wait 的僵尸）
alive() {
  [ -r "/proc/$1/stat" ] && ! grep -q ') Z ' "/proc/$1/stat" 2>/dev/null
}

loop() {
  # 循环里任何一步失败都不能让整个循环退出（set -e 会让 echo/重定向失败直接杀死 loop）
  set +e
  mkdir -p "$RUN" 2>/dev/null
  echo $$ > "$PIDFILE" 2>/dev/null
  child=""
  trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null || true; fi; exit 0' TERM INT
  mode=$(cat "$MODEFILE" 2>/dev/null || echo info)
  need_remount=0
  waiting=0
  while true; do
    # 1. /mnt/us 不在（USB 插着 / 正在切换）就等它回来
    if ! touch "$LOGFILE" 2>/dev/null; then
      if [ "$waiting" = 0 ]; then
        waiting=1
        need_remount=1
      fi
      sleep 2
      continue
    fi
    if [ "$waiting" = 1 ]; then
      log "USB 恢复，/mnt/us 重新挂载"
      waiting=0
    fi
    # 2. USB 拔插后 /mnt/us 换了挂载，旧 bind 挂载失效；framework 已停，
    #    不会再触发 framework_ready，循环自己重卸重挂
    if [ "$need_remount" = 1 ] || ! mounts_fresh; then
      uo=$(sh "$BASE/bin/umount-rootfs.sh" 2>&1); urc=$?
      mo=$(sh "$BASE/bin/mount-rootfs.sh" 2>&1); mrc=$?
      need_remount=0
      if ! mounts_fresh; then
        log "重挂后挂载仍无效（umount rc=$urc mount rc=$mrc）$mo"
        need_remount=1
        sleep 2
        continue
      fi
      log "重挂完成（umount rc=$urc mount rc=$mrc）"
    fi
    if [ "$mode" = info ]; then
      framework_stop >> "$LOGFILE" 2>&1
    else
      framework_start >> "$LOGFILE" 2>&1
    fi
    log "启动守护进程 mode=$mode"
    # 注意：这里按脚本路径启动，而不是按模块名启动——镜像里 /app 是平铺的模块目录，
    # 没有 app 包，直接按路径跑才能 import 到同目录的 fbink / modefile。
    sh "$BASE/bin/chroot-run.sh" /usr/bin/python3 /app/main.py --mode "$mode" >> "$LOGFILE" 2>&1 &
    child=$!
    echo "$child" > "$DAEMONPID" 2>/dev/null
    # 守护进程跑着的时候也要盯着 /mnt/us：USB 插上/拔出后挂载失效，
    # 立刻停掉守护进程（否则它会卡在失效的 /data 上写不进去），等重挂后重启
    lost=0
    while alive "$child"; do
      if ! mounts_fresh; then
        log "挂载失效，停止守护进程 pid=$child"
        # 不能 wait：USB 插着时守护进程可能卡在旧挂载的 I/O 上（D 状态），
        # wait 会永远等下去；直接放弃这个子进程，重挂后另起新的
        kill "$child" 2>/dev/null
        child=""
        need_remount=1
        lost=1
        break
      fi
      sleep 2
    done
    if [ "$lost" = 1 ]; then
      rm -f "$DAEMONPID" 2>/dev/null
      continue
    fi
    rc=0
    wait "$child" 2>/dev/null || rc=$?
    child=""
    rm -f "$DAEMONPID" 2>/dev/null
    if [ "$rc" -eq 42 ]; then
      if [ "$mode" = info ]; then mode=read; else mode=info; fi
      continue
    fi
    log "守护进程退出 rc=$rc，5 秒后重启"
    sleep 5
  done
}

# 看门狗：loop 万一因为未知原因退出，2 秒后重新拉起（USB 插拔时最怕没人看着）
supervise() {
  set +e
  mkdir -p "$RUN" 2>/dev/null
  echo $$ > "$SUPERVISORPID" 2>/dev/null
  while true; do
    sh "$BASE/bin/infoscreen.sh" loop
    log "loop 退出 rc=$?，2 秒后重启"
    sleep 2
  done
}

start() {
  run mkdir -p "$RUN" "$BASE/logs"
  cleanup_old
  # 先卸掉旧挂载（USB 拔插后旧的 /mnt/us bind 和 rootfs 挂载都失效了），再重挂。
  # 不卸只靠 mount-rootfs 的幂等判断会把旧挂载当成还在，chroot 里看到的是旧 /mnt/us。
  run sh "$BASE/bin/umount-rootfs.sh"
  run sh "$BASE/bin/mount-rootfs.sh"
  sync_upstart || echo "[infoscreen] 同步 upstart 配置失败（继续）" >&2
  run_pending || echo "[infoscreen] 执行排队动作失败（继续）" >&2
  if [ "$DRY" = 0 ] && [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "[infoscreen] 已启动"
    return 0
  fi
  run sh -c "setsid nohup sh $BASE/bin/infoscreen.sh supervise >> $LOGFILE 2>&1 &"
  echo "[infoscreen] 已启动"
}

stop() {
  cleanup_old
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
  supervise)
    if [ "$DRY" = 1 ]; then
      echo "# dry-run: 进入看门狗（不执行）"
    else
      supervise
    fi
    ;;
  loop)
    if [ "$DRY" = 1 ]; then
      echo "# dry-run: 进入模式循环（不执行）"
    else
      loop
    fi
    ;;
  *)
    echo "用法：infoscreen.sh {start|stop|status|supervise|loop}" >&2
    exit 1
    ;;
esac
