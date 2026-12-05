#!/usr/bin/env bash
# yoda-provider entrypoint: configuration is a function of /etc/yoda (yoda.yml + secrets + tls)
# and the database. The container keeps no state of its own except the vault volume.
set -euo pipefail
log() { echo "[yoda-provider] $*"; }
# Health = server answers AND the zone is at the packaged version (marker written below).
READY=/run/yoda-provider.ready
rm -f "$READY"

log "validating and rendering /etc/yoda/yoda.yml"
yoda-admin config validate
yoda-admin config render --component ruleset
chown irods:irods /etc/yoda/generated/ruleset/rules_uu.cfg
# The `irods` PAM service for zone.auth_scheme pam_password (OIDC, data access tokens).
yoda-admin config render --component pam

# The TLS key is mounted root-only; iRODS runs as irods and needs its own copy (the same
# component keeps the catalog connection in server_config.json in line with yoda.yml).
yoda-admin config render --component irods
if [ "${YODA_ROLE:-provider}" = jobs ]; then
  # Same image, second role: the scheduled jobs, as the iRODS service account, against the provider.
  yoda-admin provider environment
  install -d -o irods -g irods /var/log/yoda/jobs
  log "jobs: waiting for the provider"
  yoda-admin provider login --wait 86400
  touch "$READY"
  exec su irods -s /bin/bash -c "exec yoda-admin jobs scheduler"
fi

# The container keeps no /etc/irods between starts: the catalog decides between setup_irods.py
# (empty catalog, first start of the zone) and writing what it would have written (the same as
# the Ansible provider role, which runs this without --stateless).
log "iRODS setup from yoda.yml (waits for PostgreSQL)"
yoda-admin provider setup --stateless
chown -R irods:irods /etc/irods /var/lib/irods/.irods

log "hooking the Yoda ruleset into iRODS (rule engines and irods.plugins from yoda.yml)"
/usr/sbin/yoda-ruleset-enable
chown -h irods:irods /etc/irods/* || true
# An enabled plugin that is not in this image would stop iRODS from starting: say which.
if ! yoda-admin plugins verify; then
  log "irods.plugins in yoda.yml enables a plugin this image does not have: build a site image (docs/plugins.md)"
  exit 1
fi

install -d -o irods -g irods /var/run/irods /var/lib/irods/log
chown irods:irods /var/lib/irods && find /var/lib/irods -path /var/lib/irods/Vault -prune -o -exec chown -h irods:irods {} +
log "starting iRODS"
su irods -s /bin/bash -c "exec irodsServer --stdout" &
SERVER=$!
trap 'kill -TERM $SERVER; wait $SERVER' TERM INT

yoda-admin provider login --wait 120 || log "iRODS does not answer yet; the zone upgrade waits for it"

if [ "${YODA_ZONE_UPGRADE:-1}" = 1 ]; then
  log "yoda-admin zone upgrade"
  # The secrets are root-only; the zone upgrade (as irods) gets the one it needs, systemd-style.
  CRED=/run/yoda-credentials; install -d -o irods -g irods -m 0700 "$CRED"
  for f in token_database_password; do
    if [ -f "/etc/yoda/secrets/$f" ]; then install -o irods -g irods -m 0400 "/etc/yoda/secrets/$f" "$CRED/"; fi
  done
  if su irods -s /bin/bash -c "CREDENTIALS_DIRECTORY=$CRED yoda-admin zone upgrade --wait 120"; then touch "$READY"
  else log "zone upgrade failed; see above (the server keeps running, the container reports unhealthy)"; fi
else
  touch "$READY"
fi
log "ready"
wait $SERVER
