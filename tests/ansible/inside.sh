#!/usr/bin/env bash
set -euo pipefail
umask 022     # docker exec may hand over 0000; a world-writable /etc/yoda would fail sshd's StrictModes
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; exit 1; }
for i in $(seq 1 30); do systemctl is-system-running 2>/dev/null | grep -qE 'running|degraded' && break; sleep 1; done
# Non-root logins (the inbox over SSH) wait for /run/nologin to go, as on a booted host.
systemctl start systemd-user-sessions.service 2>/dev/null || true
# EL keeps /etc/shadow at mode 0000. On the EL9 CI runner PAM's account check then cannot read it
# ("Authentication service cannot retrieve authentication info"; see the runuser change in the
# roles), which refuses the inbox's SSH login. Real hosts read it; 0400 root is what Ubuntu has.
[ "$(stat -c %a /etc/shadow)" != 0 ] || chmod 0400 /etc/shadow
# Behind a TLS-intercepting proxy (local runs only), trust its CA for downloads.
if [ -f /build/ca.crt ]; then
  if [ -d /etc/pki/ca-trust/source/anchors ]; then cp /build/ca.crt /etc/pki/ca-trust/source/anchors/ && update-ca-trust
  else cp /build/ca.crt /usr/local/share/ca-certificates/build.crt && update-ca-certificates >/dev/null; fi
fi
# TLS for the iRODS link: a private CA and a provider certificate (the quickstart does the same).
mkdir -p /etc/yoda/tls && cd /etc/yoda/tls
openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj "/CN=test CA" -keyout ca.key -out ca.crt 2>/dev/null
openssl req -newkey rsa:3072 -nodes -subj "/CN=provider.yoda.test" -keyout provider.key -out p.csr 2>/dev/null
printf "subjectAltName=DNS:provider.yoda.test,DNS:localhost\n" > ext.cnf
openssl x509 -req -in p.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 30 -extfile ext.cnf -out provider.crt 2>/dev/null
cat ca.crt >> provider.crt
openssl genpkey -genparam -algorithm DH -pkeyopt group:ffdhe2048 -out dhparams.pem 2>/dev/null
rm -f p.csr ext.cnf ca.srl ca.key; chmod 600 provider.key; cd /

# The site's repository URL is file:///srv/repo; publishing a release = pointing it elsewhere.
ln -sfn /srv/repo-current /srv/repo

# DataCite for publication: a local mock (site.yml points datacite.url at it).
systemd-run -q --unit datacite-mock python3 /test/datacite-mock.py 8099

export ANSIBLE_COLLECTIONS_PATH=/collections ANSIBLE_STDOUT_CALLBACK=default ANSIBLE_FORCE_COLOR=0
# DavRODS reaches iRODS at zone.host, so the provider sees it coming from one of this host's
# addresses (IPv4 or IPv6, depending on the Docker network): permit them all.
IPS="$(getent ahosts provider.yoda.test | awk '{print $1}' | sort -u | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().split()))')"
printf '{"yoda_config_dropins": {"20-site": {"instance": {"name": "vm-test"}}, "30-davrods": {"davrods": {"anonymous_client_addresses": %s}}}}' "$IPS" > /tmp/extra.json
run() { /opt/ansible/bin/ansible-playbook -i localhost, -c local -e ansible_python_interpreter=/usr/bin/python3 \
  -e @/test/site.yml -e @/tmp/extra.json yoda.deploy.single_host -e yoda_hosts=localhost "$@"; }
changed() { grep -oE 'changed=[0-9]+' "$1" | tail -1 | cut -d= -f2; }
echo "== first run"
diag() { echo "-- diagnostics"; ls -l /etc/shadow; journalctl -n 40 --no-pager 2>/dev/null | grep -iE 'pam|sudo|postgres' || true; }
run > /tmp/run1.log 2>&1 || { tail -40 /tmp/run1.log; diag; fail "first run"; }
pass "playbook installed and configured Yoda ($(grep -oE 'changed=[0-9]+' /tmp/run1.log | tail -1))"

echo "== checks"
su irods -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "yoda-admin check"; }
pass "yoda-admin check --zone"
su irods -s /bin/bash -c "yoda-admin zone status" | grep -q '"pending": \[\]' || fail "zone not at the packaged version"
pass "zone at the packaged version"
for s in irods postgresql yoda-portal yoda-davrods yoda-jobs; do
  systemctl is-active --quiet "$s" || { journalctl -u "$s" --no-pager | tail -20; fail "$s not active"; }
done
pass "services active: irods postgresql yoda-portal yoda-davrods yoda-jobs"
for i in $(seq 1 30); do [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/user/gate)" = 200 ] && break; sleep 2; done
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/user/gate)" = 200 ] || fail "portal login gate"
pass "portal serves the login gate"
pw="$(cat /etc/yoda/secrets/irods_admin_password)"
head -c 1000000 /dev/urandom > /tmp/up.bin
code="$(curl -s -u "rods:$pw" -T /tmp/up.bin -o /dev/null -w '%{http_code}' http://127.0.0.1:8081/rods/vm-test.bin)"
[ "$code" = 201 ] || [ "$code" = 204 ] || fail "WebDAV upload (HTTP $code)"
curl -s -u "rods:$pw" -o /tmp/down.bin http://127.0.0.1:8081/rods/vm-test.bin
[ "$(sha256sum < /tmp/up.bin)" = "$(sha256sum < /tmp/down.bin)" ] || fail "WebDAV download differs from the upload"
pass "WebDAV upload and download as rods"
code="$(curl -s -X PROPFIND -H 'Depth: 0' -o /dev/null -w '%{http_code}' http://127.0.0.1:8082/)"
[ "$code" = 207 ] || { echo "permitted: $IPS"; journalctl -n 300 --no-pager 2>/dev/null | grep -iE 'anonymous|client.addr|error' | tail -15
  journalctl -u yoda-davrods -n 15 --no-pager 2>/dev/null; fail "anonymous WebDAV (HTTP $code)"; }
pass "anonymous WebDAV answers"

echo "== publication: the provider's SSH path to the inbox, landing page and OAI-PMH"
for s in yoda-moai yoda-moai-update.timer; do
  systemctl is-active --quiet "$s" || { journalctl -u "${s%.timer}" --no-pager | tail -20; fail "$s not active"; }
done
grep -q '^  public_host_key: ssh-ed25519 ' /etc/yoda/yoda.d/60-publication-keys.yml || fail "host key not pinned"
grep -q "$(yoda-admin publication pubkey | awk '{print $2}')" /etc/yoda/generated/public/inbox_authorized_keys   || fail "the provider's key is not in the inbox's authorized keys"
pass "yoda-moai and its harvest timer active; keys pinned both ways"
# Exactly what the ruleset runs for a publication (tools/securecopy.sh as the iRODS service account).
SC=/var/lib/irods/msiExecCmd_bin/securecopy.sh
printf '<html><body>10.0000/VM-TEST-1</body></html>\n' > /tmp/VM-TEST-1.html
cp /test/fixtures/publication.json /tmp/VM-TEST-1.json; chmod 644 /tmp/VM-TEST-1.*
( cd / && runuser -u irods -- "$SC" /tmp/VM-TEST-1.html public.yoda.test inbox /var/www/landingpages/vm-test/VM/TEST-1.html \
  && runuser -u irods -- "$SC" /tmp/VM-TEST-1.json public.yoda.test inbox /var/www/moai/metadata/vm-test/VM/TEST-1.json ) \
  > /tmp/securecopy.log 2>&1 || { cat /tmp/securecopy.log; journalctl -u ssh -u sshd -n 20 --no-pager
  { echo "-- PAM account state"; ls -l /run/nologin /etc/nologin /etc/shadow; systemctl is-system-running
    getent passwd inbox; grep '^inbox:' /etc/shadow; chage -l inbox; grep -v '^#' /etc/pam.d/sshd | grep account
    journalctl -n 60 --no-pager | grep -iE 'pam|sshd|nologin' | tail -15; } 2>&1 || true
  fail "securecopy.sh as irods"; }
pass "securecopy.sh as irods: landing page and metadata copied to inbox@public.yoda.test (host key pinned)"
! (cd / && runuser -u irods -- ssh inbox@public.yoda.test rm -rf /var/www/landingpages) 2>/dev/null \
  && [ -d /var/www/landingpages/vm-test ] || fail "the inbox ran a command outside its shell"
pass "the inbox refuses other commands"
curl -s http://127.0.0.1:8083/vm-test/VM/TEST-1.html | grep -q 10.0000/VM-TEST-1 || fail "landing page not served"
pass "landing page served on public.listen"
systemctl start yoda-moai-update.service || { journalctl -u yoda-moai-update --no-pager | tail -20; fail "OAI-PMH harvest"; }
oai() { curl -s -H 'Host: public.yoda.test' -H 'X-Forwarded-Proto: https' "http://127.0.0.1:8083/oai/oai?$1"; }
oai 'verb=GetRecord&metadataPrefix=oai_datacite&identifier=oai:10.0000/VM-TEST-1' | grep -q 'identifierType="DOI">10.0000/VM-TEST-1<' \
  || { oai 'verb=Identify' | head -20; fail "OAI-PMH has no record for 10.0000/VM-TEST-1"; }
pass "OAI-PMH GetRecord after the harvest"
yoda-admin check --publication > /tmp/checkpub.log 2>&1; cat /tmp/checkpub.log | grep -E 'publication|public\.' || true
grep -qE '^\[FAIL\] (publication\.(datacite|inbox)|public\.)' /tmp/checkpub.log && fail "yoda-admin check --publication"
grep -q '^\[OK  \] publication.inbox' /tmp/checkpub.log && grep -q '^\[OK  \] public.oai' /tmp/checkpub.log \
  || fail "yoda-admin check --publication: inbox or OAI-PMH not checked"
pass "yoda-admin check --publication: DataCite (mock), inbox and public web server"

echo "== host settings (docs/hardening.md)"
n="$(runuser -u postgres -- psql -d ICAT -tAc "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
     WHERE c.relname LIKE 'idx_yoda_%' AND i.indisvalid")"
[ "$n" = 5 ] || fail "catalog indexes: $n of 5"
[ "$(runuser -u postgres -- psql -d postgres -tAc "SELECT rolpassword LIKE 'SCRAM-SHA-256\$%' FROM pg_authid WHERE rolname = 'irods'")" = t ] \
  || fail "catalog password not stored as scram-sha-256"
if command -v apt-get >/dev/null; then
  pol="$(apt-cache policy irods-runtime)"     # not piped into grep -q: SIGPIPE under pipefail
  grep -q "Candidate: $(dpkg-query -W -f '${Version}' irods-runtime)\$" <<<"$pol" && [ -f /etc/apt/preferences.d/yoda-irods.pref ] \
    || { echo "$pol"; fail "irods-runtime not held"; }
else
  grep -q '^irods-runtime-0:' /etc/dnf/plugins/versionlock.list && grep -q irods-runtime <<<"$(dnf -q versionlock list)" \
    || fail "irods-runtime not held"
fi
for u in yoda-portal yoda-davrods yoda-jobs yoda-moai; do
  [ "$(systemctl show -p UMask --value "$u")" = 0027 ] || fail "$u: UMask"
  systemd-analyze security "$u" 2>/dev/null | tail -1 || true
done
pass "catalog indexes, scram-sha-256, iRODS held, unit sandboxes"

echo "== second run changes nothing"
run > /tmp/run2.log 2>&1 || { tail -40 /tmp/run2.log; fail "second run"; }
grep -E 'changed=0 ' /tmp/run2.log >/dev/null || { grep -B3 'changed:' /tmp/run2.log | head -30; fail "second run changed something"; }
pass "second run: changed=0"

echo "== day to day: drift check (check mode)"
run --check --diff > /tmp/check1.log 2>&1 || { tail -40 /tmp/check1.log; fail "check mode on a converged host"; }
[ "$(changed /tmp/check1.log)" = 0 ] || { grep -B3 -A8 '^changed:' /tmp/check1.log | head -60; fail "check mode reports drift on a converged host"; }
pass "check mode on a converged host: changed=0"

# Drift by hand: a generated file edited, a file mode loosened, a service stopped, a ruleset
# link removed, a catalog setting dropped, a secret made world-readable.
FLASK=/etc/yoda/generated/portal/flask.cfg RULES=/etc/yoda/generated/ruleset/rules_uu.cfg
echo "DEBUG = True  # hand edit" >> "$FLASK"
chmod 0644 "$RULES"
systemctl stop yoda-davrods
rm /etc/irods/genquery.py
chmod 0644 /etc/yoda/secrets/irods_zone_key
runuser -u postgres -- psql -d postgres -qc 'ALTER DATABASE "ICAT" RESET standard_conforming_strings'
run --check --diff > /tmp/check2.log 2>&1 || { tail -40 /tmp/check2.log; fail "check mode with drift"; }
for t in "Generated files match the configuration" "Ruleset hooked into iRODS" "DavRODS service" "Catalog state" \
         "Generated secrets and the permissions of all secrets"; do
  grep -A1 "TASK \[.*$t" /tmp/check2.log | grep -q '^changed' || { grep -A4 "TASK \[.*$t" /tmp/check2.log; fail "check mode missed drift: $t"; }
done
grep -q "hand edit" "$FLASK" && [ "$(stat -c %a "$RULES")" = 644 ] && [ ! -e /etc/irods/genquery.py ] \
  && ! systemctl is-active -q yoda-davrods || fail "check mode changed the host"
pass "check mode reports the drift ($(changed /tmp/check2.log) changes) and changes nothing"

run > /tmp/run3.log 2>&1 || { tail -40 /tmp/run3.log; fail "repair run"; }
! grep -q "hand edit" "$FLASK" && [ "$(stat -c %a "$RULES")" = 640 ] && [ -L /etc/irods/genquery.py ] \
  && systemctl is-active -q yoda-davrods && [ "$(stat -c %a /etc/yoda/secrets/irods_zone_key)" = 600 ] \
  || fail "a run did not repair the drift"
[ "$(runuser -u postgres -- psql -d ICAT -tAc 'SHOW standard_conforming_strings')" = off ] || fail "catalog setting not repaired"
run --check > /tmp/check3.log 2>&1 && [ "$(changed /tmp/check3.log)" = 0 ] || { tail -30 /tmp/check3.log; fail "drift left after the repair"; }
pass "a run repairs the drift; check mode is clean again"

echo "== day to day: rotate the catalog password, add a drop-in, then take it out again"
python3 - <<'PY'
import json
x = json.load(open("/tmp/extra.json"))
x["yoda_config_dropins"]["40-test"] = {"portal": {"token_lifetime": 30}}
x["yoda_secrets"] = {"icat_db_password": "Rotated'Pass-0123456789"}
json.dump(x, open("/tmp/extra2.json", "w"))
PY
run -e @/tmp/extra2.json > /tmp/run5.log 2>&1 || { tail -40 /tmp/run5.log; fail "rotation run"; }
grep -q "^# Managed by Ansible" /etc/yoda/yoda.d/40-test.yml || fail "drop-in not written with its header"
PGPASSWORD="Rotated'Pass-0123456789" psql -h 127.0.0.1 -U irods -d ICAT -tAc 'SELECT 1' >/dev/null || fail "catalog role password not rotated"
grep -q "Rotated'Pass-0123456789" /etc/irods/server_config.json || fail "server_config.json kept the old catalog password"
su irods -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "zone unhealthy after the rotation"; }
run -e @/tmp/extra2.json --check > /tmp/check6.log 2>&1 && [ "$(changed /tmp/check6.log)" = 0 ] \
  || { grep -B3 -A8 '^changed:' /tmp/check6.log | head -40; fail "drift right after the rotation run"; }
run > /tmp/run6.log 2>&1 || { tail -40 /tmp/run6.log; fail "run without the drop-in"; }
[ ! -e /etc/yoda/yoda.d/40-test.yml ] || fail "obsolete drop-in left in place"
[ -e /etc/yoda/yoda.d/20-site.yml ] || fail "a current drop-in was removed"
pass "catalog password rotated (role, server, zone healthy); obsolete drop-in removed"

echo "== day to day: enable an iRODS plugin (audit), drift in its configuration, then disable it"
# No broker on this host: the plugin's test mode also writes every message to a file, and a
# message it cannot send is logged, not an error for the client.
python3 - <<'PY'
import json
x = json.load(open("/tmp/extra.json"))
x["yoda_config_dropins"]["50-audit"] = {"irods": {"plugins": {"audit-amqp": {"rule_engine": {
    "plugin_specific_configuration": {"test_mode": "true", "log_path_prefix": "/var/lib/irods/log/audit"}}}}}}
json.dump(x, open("/tmp/extra3.json", "w"))
PY
AUDIT=irods_rule_engine_plugin-audit_amqp
engines() { python3 -c 'import json
print(" ".join(e["plugin_name"] for e in json.load(open("/etc/irods/server_config.json"))["plugin_configuration"]["rule_engines"]))'; }
run -e @/tmp/extra3.json > /tmp/run7.log 2>&1 || { tail -40 /tmp/run7.log; fail "run enabling the audit plugin"; }
ls /usr/lib*/irods/plugins/rule_engines/lib$AUDIT.so >/dev/null 2>&1 \
  || { grep -A3 -E "TASK \[.*(plugin|iRODS server)" /tmp/run7.log | head -40; fail "audit plugin package not installed"; }
[ "$(engines | awk '{print $1}')" = "$AUDIT" ] || fail "audit plugin not the first rule engine: $(engines)"
grep -q "RUNNING HANDLER \[.*restart" /tmp/run7.log || fail "iRODS not restarted for the plugin"
code="$(curl -s -u "rods:$pw" -T /tmp/up.bin -o /dev/null -w '%{http_code}' http://127.0.0.1:8081/rods/vm-audit.bin)"
[ "$code" = 201 ] || [ "$code" = 204 ] || fail "WebDAV upload with the audit plugin (HTTP $code)"
for i in $(seq 1 15); do grep -rqsE "pep_api_data_obj_(put|open|create)" /var/lib/irods/log/audit && break; sleep 1; done
grep -rqsE "pep_api_data_obj_(put|open|create)" /var/lib/irods/log/audit || { journalctl -u irods -n 30 --no-pager; fail "no audit message for the upload"; }
su irods -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "zone unhealthy with the plugin"; }
run -e @/tmp/extra3.json --check > /tmp/check7.log 2>&1 && [ "$(changed /tmp/check7.log)" = 0 ] \
  || { grep -B3 -A8 '^changed:' /tmp/check7.log | head -40; fail "drift right after enabling the plugin"; }
pass "audit plugin installed, first rule engine, messages for an upload; check mode clean"
# A hand edit of the rule engines is drift, and a run puts it back.
python3 - <<'PY'
import json
p = "/etc/irods/server_config.json"; sc = json.load(open(p))
sc["plugin_configuration"]["rule_engines"] = sc["plugin_configuration"]["rule_engines"][1:]
json.dump(sc, open(p, "w"), indent=4)
PY
run -e @/tmp/extra3.json --check > /tmp/check8.log 2>&1 || { tail -30 /tmp/check8.log; fail "check mode with plugin drift"; }
grep -A1 "TASK \[.*Generated files match the configuration" /tmp/check8.log | grep -q '^changed' || fail "check mode missed the removed rule engine"
run -e @/tmp/extra3.json > /tmp/run8.log 2>&1 || { tail -40 /tmp/run8.log; fail "repair run (plugin)"; }
[ "$(engines | awk '{print $1}')" = "$AUDIT" ] || fail "the run did not put the audit engine back: $(engines)"
pass "a hand-removed rule engine is reported by check mode and put back by a run"
run > /tmp/run9.log 2>&1 || { tail -40 /tmp/run9.log; fail "run without the plugin"; }
engines | grep -q "$AUDIT" && fail "audit engine still configured after disabling it: $(engines)"
su irods -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "zone unhealthy after disabling the plugin"; }
pass "disabling the plugin takes its engine out of server_config.json; zone healthy"

if [ -d /srv/repo-next ]; then
  echo "== day to day: update to the next package release"
  before="$(yoda-admin --version)"
  ln -sfn /srv/repo-next /srv/repo
  # apt's file: method treats an index file with the same modification time as the copy it has as
  # unchanged. CI builds both repositories at once, so their InRelease files can share the second:
  # forget the copies, as a published release (a new mtime) would make apt do.
  rm -f /var/lib/apt/lists/_srv_repo_* 2>/dev/null || true
  # As if the index had aged past yoda_package_cache_valid_time since the last run.
  run --check -e yoda_package_cache_valid_time=0 > /tmp/check4.log 2>&1 || { tail -40 /tmp/check4.log; fail "check mode with an update available"; }
  grep -A1 "TASK \[.*Yoda updates within the channel" /tmp/check4.log | grep -q '^changed' \
    || { grep -A4 -E "Yoda updates within|Package index is recent|Refresh the package index" /tmp/check4.log
         (apt-cache policy yoda-admin || dnf -q list --showduplicates yoda-admin) 2>&1 | head -20
         ls -l --time-style=full-iso /var/lib/apt/periodic/ /var/lib/apt/lists/ 2>/dev/null | head; date
         fail "check mode did not report the update"; }
  [ "$(yoda-admin --version)" = "$before" ] || fail "check mode installed the update"
  pass "check mode reports the update and installs nothing"
  run -e yoda_package_cache_valid_time=0 > /tmp/run4.log 2>&1 || { tail -40 /tmp/run4.log; fail "update run"; }
  after="$(yoda-admin --version)"
  [ "$after" != "$before" ] || fail "update run left $before"
  for p in yoda-admin yoda-ruleset yoda-pam yoda-portal yoda-davrods yoda-public; do
    if command -v dpkg-query >/dev/null; then v="$(dpkg-query -W -f '${Version}' "$p")"; else v="$(rpm -q --qf '%{VERSION}-%{RELEASE}' "$p")"; fi
    echo "$v" | grep -q -- "-$(echo "$after" | sed -E 's/.*release [0-9.]+-([0-9]+).*/\1/')" || fail "$p not updated ($v)"
  done
  grep -q "RUNNING HANDLER \[yoda.deploy.config : yoda restart all\]" /tmp/run4.log || fail "no restart after the update"
  for s in irods postgresql yoda-portal yoda-davrods yoda-jobs yoda-moai; do systemctl is-active -q "$s" || fail "$s not active after the update"; done
  su irods -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "yoda-admin check after the update"; }
  run --check -e yoda_package_cache_valid_time=0 > /tmp/check5.log 2>&1 && [ "$(changed /tmp/check5.log)" = 0 ] || { grep -B3 -A8 '^changed:' /tmp/check5.log | head -40; fail "drift after the update"; }
  pass "update: $before -> $after, services restarted, zone healthy, check mode clean"
fi
echo "== service account: move the running zone from irods to another account (yoda_service_account)"
SVC=yodasvc
run -e yoda_service_account=$SVC > /tmp/run10.log 2>&1 && fail "a run moved the zone to $SVC without yoda_service_account_migrate"
grep -q "yoda_service_account_migrate: true" /tmp/run10.log || { tail -30 /tmp/run10.log; fail "no message about yoda_service_account_migrate"; }
systemctl is-active -q irods || fail "the refused run stopped iRODS"
pass "a changed yoda_service_account alone stops the run, iRODS keeps running"
run -e yoda_service_account=$SVC -e yoda_service_account_migrate=true > /tmp/run11.log 2>&1 || { tail -40 /tmp/run11.log; fail "run moving the zone to $SVC"; }
grep -q "^  service_account: $SVC" /etc/yoda/yoda.yml || fail "zone.service_account not in yoda.yml"
for p in /etc/irods/server_config.json /etc/irods/tls/provider.key /var/lib/irods /var/lib/irods/Vault /var/lib/irods/.irods \
         /var/lib/irods/.ssh/yoda_publication /var/lib/yoda/ruleset /var/log/yoda/jobs; do
  [ "$(stat -c %U:%G "$p")" = "$SVC:$SVC" ] || fail "$p is $(stat -c %U:%G "$p"), not $SVC:$SVC"
done
[ -z "$(find /etc/irods /var/lib/irods /var/lib/yoda/ruleset /var/log/yoda/jobs -user irods | head -3)" ] || fail "files left to irods"
grep -q "^IRODS_SERVICE_ACCOUNT_NAME=$SVC\$" /etc/irods/service_account.config || fail "service_account.config names another account"
[ "$(stat -c %G /etc/yoda/secrets/token_database_password /etc/yoda/generated/ruleset/rules_uu.cfg | sort -u)" = "$SVC" ] \
  || fail "token_database_password or rules_uu.cfg not readable by $SVC"
for u in irods yoda-jobs; do
  [ "$(systemctl show -p User --value $u)" = "$SVC" ] || fail "$u runs as $(systemctl show -p User --value $u)"
  systemctl is-active -q $u || { journalctl -u $u -n 20 --no-pager; fail "$u not active as $SVC"; }
done
[ -z "$(ps -u irods -o pid= | head -1)" ] || fail "processes left as irods: $(ps -u irods -o comm= | sort -u | tr '\n' ' ')"
pass "files, secrets, iRODS and yoda-jobs moved to $SVC"
su $SVC -s /bin/bash -c "yoda-admin check --zone" > /tmp/check.log 2>&1 || { cat /tmp/check.log; fail "yoda-admin check as $SVC"; }
curl -s -u "rods:$pw" -o /tmp/down2.bin http://127.0.0.1:8081/rods/vm-test.bin
[ "$(sha256sum < /tmp/up.bin)" = "$(sha256sum < /tmp/down2.bin)" ] || fail "WebDAV download after the move differs"
code="$(curl -s -u "rods:$pw" -T /tmp/up.bin -o /dev/null -w '%{http_code}' http://127.0.0.1:8081/rods/vm-svc.bin)"
[ "$code" = 201 ] || [ "$code" = 204 ] || fail "WebDAV upload after the move (HTTP $code)"
( cd / && runuser -u $SVC -- "$SC" /tmp/VM-TEST-1.html public.yoda.test inbox /var/www/landingpages/vm-test/VM/TEST-2.html ) \
  > /tmp/securecopy.log 2>&1 || { cat /tmp/securecopy.log; fail "securecopy.sh as $SVC"; }
su $SVC -s /bin/bash -c "yoda-admin zone status" | grep -q '"pending": \[\]' || fail "zone status as $SVC"
pass "zone healthy as $SVC: check, WebDAV (old and new data), publication copy, zone status"
run -e yoda_service_account=$SVC > /tmp/run12.log 2>&1 || { tail -40 /tmp/run12.log; fail "run as $SVC"; }
grep -E 'changed=0 ' /tmp/run12.log >/dev/null || { grep -B3 'changed:' /tmp/run12.log | head -30; fail "a second run as $SVC changed something"; }
run -e yoda_service_account=$SVC --check > /tmp/check12.log 2>&1 && [ "$(changed /tmp/check12.log)" = 0 ] \
  || { grep -B3 -A8 '^changed:' /tmp/check12.log | head -40; fail "check mode not clean as $SVC"; }
pass "next run as $SVC: changed=0, check mode clean"

echo "ALL PASSED (ansible, $(. /etc/os-release; echo "$ID $VERSION_ID"))"
