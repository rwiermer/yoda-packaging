#!/bin/sh
set -e
getent group yoda-davrods >/dev/null || groupadd --system yoda-davrods
getent passwd yoda-davrods >/dev/null || useradd --system --gid yoda-davrods --home-dir /var/lib/yoda/davrods \
  --shell /usr/sbin/nologin yoda-davrods
exit 0
