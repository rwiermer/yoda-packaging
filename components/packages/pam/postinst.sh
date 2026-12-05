#!/bin/sh
set -e
if /usr/bin/yoda-admin config validate >/dev/null; then
  /usr/bin/yoda-admin config render --component pam
else
  echo "yoda-pam: /etc/yoda/yoda.yml is not valid; fix it and run 'yoda-admin config render'" >&2
fi
exit 0
