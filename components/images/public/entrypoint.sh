#!/bin/sh
# yoda-public roles; the configuration is /etc/yoda (yoda.yml + secrets), rendered at start.
set -eu
role="${YODA_ROLE:-web}"
if [ "${1:-}" = health ]; then
  case "$role" in
    web)     exec python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/index.html', timeout=4)" ;;
    harvest) exec test -f /var/lib/yoda/public/moai.db ;;
    inbox)   exec python3 -c "import socket; socket.create_connection(('127.0.0.1', 2222), 4).close()" ;;
  esac
fi
case "$role" in
  web)     exec yoda-admin public run ;;
  harvest) exec yoda-admin public harvest --loop "${YODA_HARVEST_INTERVAL:-300}" ;;
  inbox)   exec yoda-admin public inbox --port 2222 ;;
  *) echo "unknown YODA_ROLE $role (web, harvest or inbox)" >&2; exit 2 ;;
esac
