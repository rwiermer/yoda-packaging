#!/bin/sh
set -e
# Only on removal ("remove" for deb, 0 for rpm), not on upgrades: an upgrade keeps it running and
# postinst restarts it.
case "${1:-}" in
  remove|0) if [ -d /run/systemd/system ]; then systemctl stop yoda-davrods.service 2>/dev/null || true; fi ;;
esac
exit 0
