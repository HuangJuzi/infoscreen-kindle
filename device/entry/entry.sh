#!/bin/sh
# Name: 信息屏
# Author: kindle
#
# Kindle 书库里的「入口」：点一下就把 dispatch.sh 拉起来。
#
# 设备上有三条路都会跑到这份脚本（deploy.sh 把它拷到三个位置）：
#   1. /mnt/us/documents/infoscreen.sh  —— sh_integration 脚本条目，书库里显示为「信息屏」
#   2. /mnt/us/emergency.sh             —— kmc bridge 在 framework_ready 时自动跑它（uid=0）
#   3. /mnt/us/RUNME.sh                 —— 老式 ;log runme（5.12.2 以后原生已失效，留着不花钱）
# 注意：不要把它挂成 .run_emergency 书库条目——emergency 启动器直接执行 /bin/sh emergency.sh，
# 脚本立刻退出会被 appmgrd 判成 executable_not_running 并弹「应用程序错误」。
#
# 两个必须注意的点：
#   * 实测两种入口身份不同：sh_integration（documents/infoscreen.sh）已经是 uid=0；
#     emergency（/mnt/us/emergency.sh）是 uid=9000。挂载、chroot、停 framework 都要 root，
#     所以非 root 时用越狱装的 gandalf（setuid root，链接名 su）提权。
#   * 启动器在应用卸载时会 kill -9 自己起的子进程（unloadPolicy=unloadOnPause），
#     所以真正干活的那一步必须脱离会话（setsid）丢到后台，脚本自己立刻退出。
#
# 用法：sh entry.sh [--dry-run]   —— --dry-run 只打印要执行的命令，不碰设备。

BASE=/mnt/us/infoscreen
LOGS=$BASE/logs
SU=/var/local/kmc/bin/su
[ -x "$SU" ] || SU=/var/local/mkk/su

if [ "${1:-}" = "--dry-run" ]; then
  echo "# dry-run"
  echo "# dry-run: mkdir -p $LOGS"
  echo "# dry-run: { date; id; } >> $LOGS/entry.log"
  echo "# dry-run: setsid $SU -c 'sh $BASE/bin/dispatch.sh' >> $LOGS/dispatch.out 2>&1 &"
  exit 0
fi

mkdir -p "$LOGS"
{
  echo "=== $(date) ==="
  echo "entry=$0 args=$*"
  echo "uid=$(id -u) gid=$(id -g)"
} >> "$LOGS/entry.log" 2>&1

# 脱离会话 + 后台：启动器卸载应用时只杀它自己起的那个 pid，杀不到这里。
spawn() {
  if command -v setsid >/dev/null 2>&1; then
    setsid "$@" >> "$LOGS/dispatch.out" 2>&1 &
  else
    nohup "$@" >> "$LOGS/dispatch.out" 2>&1 &
  fi
}

if [ "$(id -u)" = "0" ]; then
  spawn sh "$BASE/bin/dispatch.sh"
else
  spawn "$SU" -c "sh $BASE/bin/dispatch.sh"
fi

echo "信息屏：已在后台启动 dispatch.sh，日志在 $LOGS/dispatch.out"
exit 0
