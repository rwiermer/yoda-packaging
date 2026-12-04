#!/bin/sh
set -e
# inbox: the account the provider copies landing pages and metadata to (the ruleset uses this
# name). It needs a shell for sshd's forced command; logins get yoda-inbox-shell only.
getent group inbox >/dev/null || groupadd --system inbox
getent passwd inbox >/dev/null || useradd --system --gid inbox --home-dir /var/lib/yoda/inbox \
  --shell /bin/sh inbox
# yoda-moai: runs moai and its harvester; reads the metadata inbox through the inbox group.
getent group yoda-moai >/dev/null || groupadd --system yoda-moai
getent passwd yoda-moai >/dev/null || useradd --system --gid yoda-moai --groups inbox \
  --home-dir /var/lib/yoda/public --shell /usr/sbin/nologin yoda-moai
exit 0
