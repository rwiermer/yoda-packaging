#!/bin/sh
set -e
install -d -m 0755 /etc/yoda/yoda.d /etc/yoda/generated /var/lib/yoda /var/log/yoda
# Generate the secrets Yoda can create itself (never overwrites existing ones) and set the
# permissions of the directory and every secret: yoda-admin is the only place they are decided.
/usr/bin/yoda-admin secrets init >/dev/null
exit 0
