#!/bin/bash
# End-to-end test of the quickstart: clean init, first start, zone bootstrap, idempotent
# re-run, health checks, and a portal login plus ruleset API calls through the TLS edge.
# Usage: tests/test-quickstart.sh [--oidc] [--plugin NAME] [--keep]   (needs images from build/build-images.sh)
#   --oidc: OIDC sign-in with the test IdP, PAM in iRODS, data access tokens for WebDAV
#   --plugin audit-amqp: ./yoda plugin add, the site image, the broker, audit messages, a restart
#     that keeps the plugin configured, and ./yoda plugin remove
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
qs="$here/quickstart"
port="${YODA_HTTPS_PORT:-8443}"
OIDC=; KEEP=; PLUGIN=
while [ $# -gt 0 ]; do case "$1" in --oidc) OIDC=1 ;; --keep) KEEP=1 ;; --plugin) PLUGIN="${2:?--plugin NAME}"; shift ;; esac; shift; done
# Without OIDC, every service gets a port of its own: WebDAV, anonymous WebDAV and iRODS.
dport="$port"; aport="$port"; iport=1247
[ -n "$OIDC" ] || { dport=$((port + 1)); aport=$((port + 2)); iport=11247; }
cd "$qs"
fail() { echo "FAIL: $*"; docker compose logs --tail 40 provider portal davrods anubis-portal anubis-davrods edge || true; exit 1; }
docker compose --profile oidc down -v --remove-orphans >/dev/null 2>&1 || true
rm -rf config
./yoda init ${OIDC:+--oidc} --https-port "$port" --davrods-port "$dport" --davrods-anonymous-port "$aport" \
  --irods-port "$iport" >/dev/null
[ "$(stat -c '%a %u' config/secrets/flask_secret_key)" = "600 10001" ] || fail "flask_secret_key mode/owner"
[ "$(stat -c '%a %u' config/secrets/anubis_key)" = "600 1000" ] || fail "anubis_key mode/owner"
if [ -n "$PLUGIN" ]; then
  ./yoda plugin add "$PLUGIN" || fail "./yoda plugin add $PLUGIN"
  ./yoda plugin list | grep -E "^$PLUGIN +on " >/dev/null || fail "./yoda plugin list does not show $PLUGIN on: $(./yoda plugin list)"
  # The plain docker compose calls below see the stack as ./yoda does.
  export COMPOSE_FILE="compose.yml"; [ -f "plugins/$PLUGIN.compose.yml" ] && COMPOSE_FILE="$COMPOSE_FILE:plugins/$PLUGIN.compose.yml"
fi
./yoda up >/tmp/yoda-up.log 2>&1 || { tail -5 /tmp/yoda-up.log; fail "./yoda up"; }
echo "waiting for services to become healthy"
for i in $(seq 1 90); do
  st="$(docker compose ps --format '{{.Service}} {{.Health}}')"
  if ! grep -qv ' healthy$' <<<"$(grep -E '^(provider|jobs|portal|davrods|db) ' <<<"$st")"; then break; fi
  sleep 5
  [ "$i" = 90 ] && fail "not healthy: $st"
done
./yoda admin zone status | tee /tmp/zs.txt | grep -q "\"pending\": \[\]" || fail "zone not at latest version: $(cat /tmp/zs.txt)"
./yoda admin zone upgrade | grep -q "changes: 0" || fail "zone upgrade not idempotent"
./yoda admin check --zone || fail "yoda-admin check"
docker compose logs jobs | grep -q "jobs enabled" || fail "job scheduler did not start"
if [ -n "$PLUGIN" ]; then
  wait_healthy() {
    for i in $(seq 1 90); do
      [ "$(docker compose ps --format '{{.Service}} {{.Health}}' | awk '$1=="provider"{print $2}')" = healthy ] && return 0; sleep 5
    done; fail "provider not healthy again"; }
  engines() { docker compose exec -T provider python3 -c 'import json
print(" ".join(e["plugin_name"] for e in json.load(open("/etc/irods/server_config.json"))["plugin_configuration"]["rule_engines"]))'; }
  docker compose images provider | grep -q yoda-provider-site || fail "the provider does not run the site image: $(docker compose images provider)"
  case "$PLUGIN" in
  audit-amqp)
    audit=irods_rule_engine_plugin-audit_amqp
    queued() { docker compose exec -T broker rabbitmqctl -q list_queues name messages 2>/dev/null | awk '$1=="audit_messages"{print $2}'; }
    put() { docker compose exec -T -u irods provider bash -c "echo $1 > /tmp/$1.txt && iput -f /tmp/$1.txt /tempZone/home/rods/$1.txt"; }
    [ "$(engines | awk '{print $1}')" = "$audit" ] || fail "the audit plugin is not the first rule engine: $(engines)"
    put audit1 || fail "iput with the audit plugin"
    n=0; for i in $(seq 1 30); do n="$(queued)"; [ "${n:-0}" -gt 0 ] && break; sleep 2; done
    [ "${n:-0}" -gt 0 ] || { docker compose logs --tail 30 provider broker; fail "no audit messages on the broker"; }
    echo "PASS audit plugin: $n messages on audit_messages after an iput"
    # A restart renders server_config.json again from yoda.yml: the plugin stays configured.
    docker compose restart provider >/dev/null; wait_healthy
    [ "$(engines | awk '{print $1}')" = "$audit" ] || fail "the audit plugin was lost on a restart: $(engines)"
    put audit2 || fail "iput after the restart"
    for i in $(seq 1 30); do m="$(queued)"; [ "${m:-0}" -gt "$n" ] && break; sleep 2; done
    [ "${m:-0}" -gt "$n" ] || fail "no new audit messages after the restart ($n -> ${m:-0})"
    echo "PASS audit plugin still configured and sending after a provider restart ($n -> $m messages)" ;;
  esac
  # From here on the stack has no plugin files (./yoda would keep a COMPOSE_FILE it is given).
  export COMPOSE_FILE=compose.yml
  ./yoda plugin remove "$PLUGIN" >/dev/null || fail "./yoda plugin remove"
  ./yoda up >/tmp/yoda-up2.log 2>&1 || { tail -5 /tmp/yoda-up2.log; fail "./yoda up after removing the plugin"; }
  wait_healthy
  engines | grep -q "${audit:-$PLUGIN}" && fail "plugin still configured after its removal: $(engines)"
  [ -z "$(docker ps -q --filter label=com.docker.compose.project=yoda --filter label=com.docker.compose.service=broker)" ] \
    || fail "the plugin's broker still runs after its removal"
  docker compose images provider | grep -q yoda-provider-site && fail "still the site image after removing the plugin"
  echo "PASS ./yoda plugin remove: back on the Yoda image, plugin and its services gone"
fi
if [ -n "$OIDC" ]; then
  # Users exist in iRODS before they sign in (Yoda creates them through group management).
  docker compose exec -T -u irods provider iadmin mkuser researcher@yoda.test rodsuser
  for i in $(seq 1 60); do curl -sk --noproxy '*' --resolve "idp.localhost:$port:127.0.0.1" -o /dev/null \
    "https://idp.localhost:$port/realms/yoda/.well-known/openid-configuration" && break; sleep 3; done
  python3 "$here/tests/oidc-smoke.py" "$port" researcher@yoda.test config/secrets/oidc_test_user_password || fail "OIDC"
  echo "QUICKSTART (OIDC) PASSED"
  [ -n "$KEEP" ] || docker compose --profile oidc down -v >/dev/null
  exit 0
fi
# The configured ports: published on the host, printed by ./yoda info, nothing on the default ones.
./yoda info > /tmp/info.txt
for want in "https://localhost:$port" "https://data.localhost:$dport" "https://public.data.localhost:$aport" "port $iport,"; do
  grep -qF "$want" /tmp/info.txt || fail "./yoda info does not show $want: $(cat /tmp/info.txt)"
done
pub="$(docker compose ps --format '{{.Service}} {{.Ports}}')"
grep -q "^edge .*:443->" <<<"$pub" && fail "edge still published on 443: $pub"
grep -q "^provider .*:$iport->1247/tcp" <<<"$pub" || fail "iRODS not on host port $iport: $pub"
# iCommands from the host network on the iRODS host port.
cat > /tmp/qs-ienv.json <<ENV
{"irods_host": "localhost", "irods_port": $iport, "irods_user_name": "rods", "irods_zone_name": "tempZone",
 "irods_client_server_policy": "CS_NEG_REQUIRE", "irods_ssl_ca_certificate_file": "/ca.crt", "irods_ssl_verify_server": "cert",
 "irods_encryption_algorithm": "AES-256-CBC", "irods_encryption_key_size": 32, "irods_encryption_num_hash_rounds": 16,
 "irods_encryption_salt_size": 8}
ENV
docker run --rm --network host -v /tmp/qs-ienv.json:/e.json:ro -v "$qs/config/tls/ca.crt:/ca.crt:ro" \
  -v "$qs/config/secrets/irods_admin_password:/pw:ro" -e IRODS_ENVIRONMENT_FILE=/e.json -e IRODS_AUTHENTICATION_FILE=/tmp/a \
  --entrypoint bash "${YODA_REGISTRY:-}yoda-provider:${YODA_VERSION:-2.1.4}" -c 'iinit < /pw >/dev/null && ils /tempZone/home' \
  | grep -q "/tempZone/home" || fail "iCommands on localhost:$iport"
echo "PASS ports: portal $port, WebDAV $dport, anonymous WebDAV $aport, iRODS $iport"
python3 "$here/tests/portal-smoke.py" "https://localhost:$port" config/secrets/irods_admin_password | tee /tmp/smoke.txt
grep -q '^api 200 {"status":"ok"' /tmp/smoke.txt || fail "portal API call"
# WebDAV through the edge: upload and download as rods, then anonymous read-only access.
pw="$(cat config/secrets/irods_admin_password)"
dav=(curl -sk --noproxy '*' --resolve "data.localhost:$dport:127.0.0.1" --resolve "public.data.localhost:$aport:127.0.0.1")
head -c 3000000 /dev/urandom > /tmp/dav-up.bin
code="$("${dav[@]}" -u "rods:$pw" -T /tmp/dav-up.bin -o /dev/null -w '%{http_code}' "https://data.localhost:$dport/rods/dav-test.bin")"
[ "$code" = 201 ] || [ "$code" = 204 ] || fail "WebDAV upload (HTTP $code)"
"${dav[@]}" -u "rods:$pw" -o /tmp/dav-down.bin "https://data.localhost:$dport/rods/dav-test.bin"
cmp -s /tmp/dav-up.bin /tmp/dav-down.bin || fail "WebDAV download differs from upload"
echo "PASS WebDAV upload and download (3 MB) as rods"
code="$("${dav[@]}" -o /dev/null -w '%{http_code}' "https://data.localhost:$dport/rods/")"
[ "$code" = 401 ] || fail "WebDAV without credentials should be 401 (HTTP $code)"
code="$("${dav[@]}" -X PROPFIND -H 'Depth: 1' -o /tmp/dav-anon.xml -w '%{http_code}' "https://public.data.localhost:$aport/")"
[ "$code" = 207 ] || fail "anonymous WebDAV listing (HTTP $code)"
code="$("${dav[@]}" -T /tmp/dav-up.bin -o /dev/null -w '%{http_code}' "https://public.data.localhost:$aport/x.bin")"
[ "$code" = 403 ] || fail "anonymous WebDAV upload not refused (HTTP $code)"
echo "PASS anonymous WebDAV lists published data and refuses uploads (HTTP $code)"
# Demo content: users, groups and sample data, idempotent, and the research-to-vault flow with them.
./yoda demo >/tmp/demo.txt 2>&1 || { cat /tmp/demo.txt; fail "./yoda demo"; }
grep -q "metadata saved" /tmp/demo.txt || fail "./yoda demo did not save the sample metadata: $(cat /tmp/demo.txt)"
./yoda demo >/tmp/demo2.txt 2>&1 || { cat /tmp/demo2.txt; fail "./yoda demo (second run)"; }
! grep -qiE " (created|uploaded|saved)|error" /tmp/demo2.txt || fail "./yoda demo is not idempotent: $(cat /tmp/demo2.txt)"
python3 "$here/tests/demo-smoke.py" "https://localhost:$port" config/demo_user_password || fail "demo users and data"
# Portal themes (docs/portal-themes.md): a copy of a portal theme passes the check on every page as
# every demo user; a template error fails it, and the stock theme comes back.
./yoda theme new citest --from vu >/dev/null || fail "./yoda theme new"
./yoda theme use citest >/dev/null || fail "./yoda theme use"
./yoda theme check >/tmp/theme.txt 2>&1 || { cat /tmp/theme.txt; fail "./yoda theme check (vu copy)"; }
grep -q "PASS 6/6 theme assets served from the theme" /tmp/theme.txt || fail "theme assets: $(cat /tmp/theme.txt)"
printf '{%% if %%}\n' >> config/themes/citest/index.html
! ./yoda theme check citest --users anonymous >/tmp/theme2.txt 2>&1 || fail "./yoda theme check passed a broken template"
grep -q "^ERROR index.html:" /tmp/theme2.txt && grep -q "TemplateSyntaxError" /tmp/theme2.txt \
  || fail "theme check did not report the template error: $(cat /tmp/theme2.txt)"
./yoda theme use uu >/dev/null && rm -rf config/themes/citest
echo "PASS ./yoda theme: new, use, check (and a broken template fails the check)"
# Anubis: browsers get a proof-of-work page, AI crawlers are refused, API clients pass (smoke test above).
# A browser accepts gzip: Anubis spot-checks that a challenged client does and denies one that
# does not (about 1 request in 80 without --compressed).
ua='Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0'
browser=("${dav[@]}" --compressed -A "$ua")
r="$("${browser[@]}" -w '\nHTTP %{http_code}' "https://localhost:$port/")"
grep -q "not a bot" <<<"$r" || fail "Anubis did not challenge a browser on the portal: $(tail -c 400 <<<"$r")"
r="$("${browser[@]}" -w '\nHTTP %{http_code}' "https://public.data.localhost:$aport/")"
grep -q "not a bot" <<<"$r" || fail "Anubis did not challenge a browser on public WebDAV: $(tail -c 400 <<<"$r")"
"${dav[@]}" -A "GPTBot/1.0" "https://localhost:$port/" | grep -q "Oh noes" || fail "Anubis did not refuse an AI crawler"
code="$("${dav[@]}" -A "$ua" -u "rods:$pw" -o /dev/null -w '%{http_code}' "https://data.localhost:$dport/rods/dav-test.bin")"
[ "$code" = 200 ] || fail "authenticated WebDAV must not be challenged (HTTP $code)"
echo "PASS Anubis challenges browsers on the portal and public WebDAV, refuses AI crawlers, leaves WebDAV clients alone"
echo "QUICKSTART PASSED"
[ -n "$KEEP" ] || docker compose down -v >/dev/null
