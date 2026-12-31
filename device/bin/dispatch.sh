#!/bin/sh
# 由书库入口 entry.sh 触发：读 /mnt/us/infoscreen/data/next-action，执行对应脚本。
# next-action 里可以写多个动作（空格或换行分隔），按顺序执行，第一个失败就停——
# 每触发一次都要人工插拔一次 USB，能一次跑完的就不拆成两次。
# 用法：sh /mnt/us/infoscreen/bin/dispatch.sh [--dry-run]
set -eu

BASE=${INFOSCREEN_BASE:-/mnt/us/infoscreen}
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

actions=$(cat "$BASE/data/next-action" 2>/dev/null || echo bootstrap)
[ -n "$actions" ] || actions=bootstrap

for action in $actions; do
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
    *) echo "未知动作：$action" >&2; exit 1 ;;
  esac

  echo "[dispatch] action=$action script=$script arg=$arg"
  if [ -n "$arg" ]; then
    run sh "$script" "$arg"
  else
    run sh "$script"
  fi
done
