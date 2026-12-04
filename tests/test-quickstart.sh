#!/bin/bash
# End-to-end test of the quickstart: clean init, first start, zone bootstrap, idempotent
# re-run, health checks, and a portal login plus ruleset API calls through the TLS edge.
# Usage: tests/test-quickstart.sh [--oidc] [--keep]   (needs images from build/build-images.sh)
#   --oidc: OIDC sign-in with the test IdP, PAM in iRODS, data access tokens for WebDAV
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
qs="$here/quickstart"
port="${YODA_HTTPS_PORT:-8443}"
export YODA_HTTPS_PORT="$port"
OIDC=; KEEP=
for a in "$@"; do case "$a" in --oidc) OIDC=1 ;; --keep) KEEP=1 ;; esac; done
cd "$qs"
fail() { echo "FAIL: $*"; docker compose logs --tail 40 provider portal davrods anubis-portal anubis-davrods edge || true; exit 1; }
docker compose --profile oidc down -v >/dev/null 2>&1 || true
rm -rf config
./yoda init ${OIDC:+--oidc} >/dev/null
[ "$(stat -c '%a %u' config/secrets/flask_secret_key)" = "600 10001" ] || fail "flask_secret_key mode/owner"
[ "$(stat -c '%a %u' config/secrets/anubis_key)" = "600 1000" ] || fail "anubis_key mode/owner"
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
python3 "$here/tests/portal-smoke.py" "https://localhost:$port" config/secrets/irods_admin_password | tee /tmp/smoke.txt
grep -q '^api 200 {"status":"ok"' /tmp/smoke.txt || fail "portal API call"
# WebDAV through the edge: upload and download as rods, then anonymous read-only access.
pw="$(cat config/secrets/irods_admin_password)"
dav=(curl -sk --noproxy '*' --resolve "data.localhost:$port:127.0.0.1" --resolve "public.data.localhost:$port:127.0.0.1")
head -c 3000000 /dev/urandom > /tmp/dav-up.bin
code="$("${dav[@]}" -u "rods:$pw" -T /tmp/dav-up.bin -o /dev/null -w '%{http_code}' "https://data.localhost:$port/rods/dav-test.bin")"
[ "$code" = 201 ] || [ "$code" = 204 ] || fail "WebDAV upload (HTTP $code)"
"${dav[@]}" -u "rods:$pw" -o /tmp/dav-down.bin "https://data.localhost:$port/rods/dav-test.bin"
cmp -s /tmp/dav-up.bin /tmp/dav-down.bin || fail "WebDAV download differs from upload"
echo "PASS WebDAV upload and download (3 MB) as rods"
code="$("${dav[@]}" -o /dev/null -w '%{http_code}' "https://data.localhost:$port/rods/")"
[ "$code" = 401 ] || fail "WebDAV without credentials should be 401 (HTTP $code)"
code="$("${dav[@]}" -X PROPFIND -H 'Depth: 1' -o /tmp/dav-anon.xml -w '%{http_code}' "https://public.data.localhost:$port/")"
[ "$code" = 207 ] || fail "anonymous WebDAV listing (HTTP $code)"
code="$("${dav[@]}" -T /tmp/dav-up.bin -o /dev/null -w '%{http_code}' "https://public.data.localhost:$port/x.bin")"
[ "$code" = 403 ] || fail "anonymous WebDAV upload not refused (HTTP $code)"
echo "PASS anonymous WebDAV lists published data and refuses uploads (HTTP $code)"
# Demo content: users, groups and sample data, idempotent, and the research-to-vault flow with them.
./yoda demo >/tmp/demo.txt 2>&1 || { cat /tmp/demo.txt; fail "./yoda demo"; }
grep -q "metadata saved" /tmp/demo.txt || fail "./yoda demo did not save the sample metadata: $(cat /tmp/demo.txt)"
./yoda demo >/tmp/demo2.txt 2>&1 || { cat /tmp/demo2.txt; fail "./yoda demo (second run)"; }
! grep -qiE " (created|uploaded|saved)|error" /tmp/demo2.txt || fail "./yoda demo is not idempotent: $(cat /tmp/demo2.txt)"
python3 "$here/tests/demo-smoke.py" "https://localhost:$port" config/demo_user_password || fail "demo users and data"
# Anubis: browsers get a proof-of-work page, AI crawlers are refused, API clients pass (smoke test above).
# A browser accepts gzip: Anubis spot-checks that a challenged client does and denies one that
# does not (about 1 request in 80 without --compressed).
ua='Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0'
browser=("${dav[@]}" --compressed -A "$ua")
r="$("${browser[@]}" -w '\nHTTP %{http_code}' "https://localhost:$port/")"
grep -q "not a bot" <<<"$r" || fail "Anubis did not challenge a browser on the portal: $(tail -c 400 <<<"$r")"
r="$("${browser[@]}" -w '\nHTTP %{http_code}' "https://public.data.localhost:$port/")"
grep -q "not a bot" <<<"$r" || fail "Anubis did not challenge a browser on public WebDAV: $(tail -c 400 <<<"$r")"
"${dav[@]}" -A "GPTBot/1.0" "https://localhost:$port/" | grep -q "Oh noes" || fail "Anubis did not refuse an AI crawler"
code="$("${dav[@]}" -A "$ua" -u "rods:$pw" -o /dev/null -w '%{http_code}' "https://data.localhost:$port/rods/dav-test.bin")"
[ "$code" = 200 ] || fail "authenticated WebDAV must not be challenged (HTTP $code)"
echo "PASS Anubis challenges browsers on the portal and public WebDAV, refuses AI crawlers, leaves WebDAV clients alone"
echo "QUICKSTART PASSED"
[ -n "$KEEP" ] || docker compose down -v >/dev/null
