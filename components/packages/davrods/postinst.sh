#!/bin/sh
set -e
install -d -o yoda-davrods -g yoda-davrods -m 0750 /var/lib/yoda/davrods
if [ ! -f /var/lib/yoda/davrods/lockdb_locallock ]; then
  install -o yoda-davrods -g yoda-davrods -m 0660 /usr/share/yoda/davrods/lockdb_empty /var/lib/yoda/davrods/lockdb_locallock
fi
if /usr/bin/yoda-admin config validate >/dev/null; then
  /usr/bin/yoda-admin config render --component davrods
else
  echo "yoda-davrods: /etc/yoda/yoda.yml is not valid; fix it and run 'yoda-admin config render'" >&2
fi
if [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  systemctl try-restart yoda-davrods.service || true
fi
exit 0
