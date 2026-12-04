#!/bin/sh
set -e
# The `irods` PAM service is generated; remove it with the package (not on upgrade).
case "$1" in
  remove|purge|0) rm -f /etc/pam.d/irods; rm -rf /etc/yoda/generated/pam ;;
esac
exit 0
