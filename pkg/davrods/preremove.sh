#!/bin/sh
set -e
if [ -d /run/systemd/system ]; then systemctl stop yoda-davrods.service 2>/dev/null || true; fi
exit 0
