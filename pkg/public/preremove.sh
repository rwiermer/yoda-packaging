#!/bin/sh
set -e
case "${1:-}" in
  remove|0)
    if [ -d /run/systemd/system ]; then
      systemctl stop yoda-moai.service yoda-moai-update.timer 2>/dev/null || true
    fi
    # Without the inbox shell the drop-in would lock sshd out of the inbox anyway; remove it.
    rm -f /etc/ssh/sshd_config.d/50-yoda-inbox.conf ;;
esac
exit 0
