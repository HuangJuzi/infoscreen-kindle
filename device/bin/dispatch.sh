#!/bin/sh
# 由书库入口 entry.sh 触发：读 /mnt/us/infoscreen/data/next-action，执行对应脚本。
# next-action 里可以写多个动作（空格或换行分隔），按顺序执行，第一个失败就停——
# 每触发一次都要人工插拔一次 USB，能一次跑完的就不拆成两次。
#
# 每个动作在「执行之前」就从 next-action 里划掉（失败再放回去）：
# framework 重启后书库入口 app 可能被自动重新拉起（实测约 30 秒后重跑一次），
# 如果动作还留在 next-action 里，就会一遍遍重跑（probe-refresh 会一直停 framework）。
# 用法：sh /mnt/us/infoscreen/bin/dispatch.sh [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
ACTION_FILE=$BASE/data/next-action
LOCKDIR=$BASE/run/dispatch.lock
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

# 开机时 kmc bridge 的 emergency.sh 和 upstart 的 start 可能同时跑 dispatch，
# 不加锁两边会互相覆盖 next-action（实测 17:09 跑完了但队列又变回原样）。
# 用 mkdir 原子抢锁；持锁进程已经不在了（断电/被 kill）就把锁清掉重抢。
if [ "$DRY" = 0 ]; then
  mkdir -p "$BASE/run"
  if ! mkdir "$LOCKDIR" 2>/dev/null; then
    holder=$(cat "$LOCKDIR/pid" 2>/dev/null || true)
    if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
      echo "[dispatch] 已有 dispatch 在运行 pid=$holder，跳过"
      exit 0
    fi
    rm -rf "$LOCKDIR"
    mkdir "$LOCKDIR" 2>/dev/null || { echo "[dispatch] 抢锁失败，跳过"; exit 0; }
  fi
  echo $$ > "$LOCKDIR/pid"
  trap 'rm -rf "$LOCKDIR"' EXIT INT TERM
fi

if [ -f "$ACTION_FILE" ]; then
  actions=$(cat "$ACTION_FILE" 2>/dev/null || true)
else
  actions=bootstrap
fi

set -- $actions
if [ $# -eq 0 ]; then
  echo "[dispatch] next-action 为空，没有要执行的动作"
  exit 0
fi

while [ $# -gt 0 ]; do
  action=$1
  shift
  script=""
  arg=""
  case "$action" in
    bootstrap) script=$BASE/bootstrap/bootstrap.sh ;;
    mount) script=$BASE/bin/mount-rootfs.sh ;;
    probe-env) script=$BASE/bin/probe-env.sh ;;
    probe-fbink) script=$BASE/bin/probe-fbink.sh ;;
    probe-touch) script=$BASE/bin/probe-touch.sh ;;
    probe-framework) script=$BASE/bin/probe-framework.sh ;;
    probe-refresh) script=$BASE/bin/probe-refresh.sh ;;
    probe-mode) script=$BASE/bin/probe-mode.sh ;;
    diag) script=$BASE/bin/diag.sh ;;
    install-fbink-fallback) script=$BASE/bin/install-fbink-fallback.sh ;;
    install-autostart) script=$BASE/bin/install-autostart.sh; arg=install ;;
    remove-autostart) script=$BASE/bin/install-autostart.sh; arg=remove ;;
    start) script=$BASE/bin/infoscreen.sh; arg=start ;;
    stop) script=$BASE/bin/infoscreen.sh; arg=stop ;;
    restore) script=$BASE/bin/restore.sh ;;
    *) echo "未知动作：$action" >&2; exit 1 ;;
  esac

  echo "[dispatch] action=$action script=$script arg=$arg"
  if [ "$DRY" = 0 ]; then
    if [ $# -gt 0 ]; then
      printf '%s\n' "$*" > "$ACTION_FILE"
    else
      : > "$ACTION_FILE"
    fi
  fi
  if [ -n "$arg" ]; then
    if ! run sh "$script" "$arg"; then failed=1; else failed=0; fi
  else
    if ! run sh "$script"; then failed=1; else failed=0; fi
  fi
  if [ "$failed" = 1 ]; then
    # 失败的动作放回去，下次触发从它重试
    if [ "$DRY" = 0 ]; then
      if [ $# -gt 0 ]; then printf '%s\n' "$action $*" > "$ACTION_FILE"; else printf '%s\n' "$action" > "$ACTION_FILE"; fi
    fi
    exit 1
  fi
done
