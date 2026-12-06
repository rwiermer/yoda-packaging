#!/bin/sh
set -e
# Owned by the iRODS service account (zone.service_account): `config render` below gives them to
# it, and again once the account exists (the provider role, the container entrypoint).
install -d -m 0750 /var/lib/yoda/ruleset /var/lib/yoda/ruleset/pregenerated /var/log/yoda/jobs
# The service account reads token_database_password (once the iRODS account exists).
/usr/bin/yoda-admin secrets init >/dev/null
if /usr/bin/yoda-admin config validate >/dev/null; then
  /usr/bin/yoda-admin config render --component ruleset
else
  echo "yoda-ruleset: /etc/yoda/yoda.yml is not valid; fix it and run 'yoda-admin config render'" >&2
fi
/usr/sbin/yoda-ruleset-enable || true
if [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  # New iRODS agents load the new rules; restart the scheduler so it uses the new tools.
  systemctl try-restart yoda-jobs.service || true
fi
echo "yoda-ruleset installed. Next: 'yoda-admin zone upgrade' as the iRODS service account, e.g. 'sudo -u irods yoda-admin zone upgrade' (first install and every upgrade)."
exit 0
