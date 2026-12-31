#!/bin/sh
# 在 chroot 里执行命令（清空环境，只留 TZ / PYTHONPATH / PATH）。
# 用法：sh /mnt/us/infoscreen/bin/chroot-run.sh <命令...>
#       sh /mnt/us/infoscreen/bin/chroot-run.sh --dry-run <命令...>
set -eu

BASE=/mnt/us/infoscreen
ENV_ARGS="-i TZ=Asia/Shanghai PYTHONPATH=/app PATH=/usr/bin:/bin"

if [ "${1:-}" = "--dry-run" ]; then
  echo "# dry-run"
  echo "# dry-run: chroot $BASE/rootfs /usr/bin/env $ENV_ARGS ${2:-}"
  exit 0
fi

exec chroot "$BASE/rootfs" /usr/bin/env $ENV_ARGS "$@"
