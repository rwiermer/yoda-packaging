#!/bin/sh
set -e
# The paths are fixed in the ruleset (publication.py): the provider writes to them over SSH.
install -d -o inbox -g inbox -m 0755 /var/www/landingpages
install -d -m 0755 /var/www/moai
install -d -o inbox -g yoda-moai -m 2750 /var/www/moai/metadata
install -d -o inbox -g inbox -m 0700 /var/lib/yoda/inbox
install -d -o yoda-moai -g yoda-moai -m 0750 /var/lib/yoda/public
/usr/bin/yoda-admin secrets init >/dev/null
if /usr/bin/yoda-admin config validate >/dev/null; then
  /usr/bin/yoda-admin config render --component public
else
  echo "yoda-public: /etc/yoda/yoda.yml is not valid; fix it and run 'yoda-admin config render'" >&2
fi
if [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  systemctl try-restart yoda-moai.service || true
  # The inbox drop-in (Match User inbox): reload sshd when it runs.
  systemctl try-reload-or-restart ssh.service sshd.service 2>/dev/null || true
fi
exit 0
