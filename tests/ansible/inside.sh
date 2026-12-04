#!/usr/bin/env bash
set -euo pipefail
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; exit 1; }
for i in $(seq 1 30); do systemctl is-system-running 2>/dev/null | grep -qE 'running|degraded' && break; sleep 1; done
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

export ANSIBLE_COLLECTIONS_PATH=/collections ANSIBLE_STDOUT_CALLBACK=default ANSIBLE_FORCE_COLOR=0
# DavRODS reaches iRODS at zone.host, so the provider sees it coming from one of this host's
# addresses (IPv4 or IPv6, depending on the Docker network): permit them all.
IPS="$(getent ahosts provider.yoda.test | awk '{print $1}' | sort -u | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().split()))')"
printf '{"yoda_config_dropins": {"20-site": {"instance": {"name": "vm-test"}}, "30-davrods": {"davrods": {"anonymous_client_addresses": %s}}}}' "$IPS" > /tmp/extra.json
run() { /opt/ansible/bin/ansible-playbook -i localhost, -c local -e ansible_python_interpreter=/usr/bin/python3 \
  -e @/test/site.yml -e @/tmp/extra.json yoda.deploy.single_host -e yoda_hosts=localhost; }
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

echo "== second run changes nothing"
run > /tmp/run2.log 2>&1 || { tail -40 /tmp/run2.log; fail "second run"; }
grep -E 'changed=0 ' /tmp/run2.log >/dev/null || { grep -B3 'changed:' /tmp/run2.log | head -30; fail "second run changed something"; }
pass "second run: changed=0"
echo "ALL PASSED (ansible, $(. /etc/os-release; echo "$ID $VERSION_ID"))"
