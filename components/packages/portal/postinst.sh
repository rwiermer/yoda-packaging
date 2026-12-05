#!/bin/sh
set -e
install -d -o yoda-portal -g yoda-portal -m 0750 /var/lib/yoda/portal /var/lib/yoda/portal/sessions \
  /var/lib/yoda/portal/config /var/lib/yoda/portal/monitor /var/lib/yoda/portal/themes
# The portal reads its secrets itself: now that its group exists, give it read access.
/usr/bin/yoda-admin secrets init >/dev/null
if /usr/bin/yoda-admin config validate >/dev/null; then
  /usr/bin/yoda-admin config render --component portal
else
  echo "yoda-portal: /etc/yoda/yoda.yml is not valid; fix it and run 'yoda-admin config render'" >&2
fi
if [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  systemctl try-restart yoda-portal.service || true
fi
exit 0
