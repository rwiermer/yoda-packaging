#!/usr/bin/env bash
set -euo pipefail
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; exit 1; }

if [ -f /build/ca.crt ] && [ -d /etc/pki/ca-trust/source/anchors ]; then
  cp /build/ca.crt /etc/pki/ca-trust/source/anchors/ && update-ca-trust
fi

echo "== install on a clean $TARGET"
if [ "$TARGET" = noble ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq curl /dist/yoda-admin_*.deb /dist/yoda-ruleset_*.deb /dist/yoda-portal_*.deb >/tmp/install.log 2>&1 \
    || { tail -30 /tmp/install.log; fail "apt install"; }
else
  dnf -q -y install /dist/yoda-admin-*.rpm /dist/yoda-ruleset-*.rpm /dist/yoda-portal-*.rpm >/tmp/install.log 2>&1 \
    || { tail -30 /tmp/install.log; fail "dnf install"; }
fi
pass "packages installed with their distro dependencies"

yoda-admin --version | grep -q "release 2" && pass "yoda-admin runs: $(yoda-admin --version)"
yoda-admin config validate >/dev/null && pass "default /etc/yoda/yoda.yml is valid"
# The plugin catalog ships with yoda-admin: Yoda's microservices always, the audit plugin on request.
yoda-admin plugins list | grep -qE '^irods-uu-microservices +always ' && yoda-admin plugins list | grep -qE '^audit-amqp +- ' \
  || fail "plugin catalog: $(yoda-admin plugins list 2>&1)"
. /etc/os-release; case "$ID" in ubuntu) d=noble ;; *) d=el9 ;; esac
yoda-admin plugins packages audit-amqp --dist "$d" | grep -q '^irods-rule-engine-plugin-audit-amqp[-=]5' \
  || fail "plugin packages: $(yoda-admin plugins packages audit-amqp --dist "$d" 2>&1)"
pass "plugin catalog installed ($(yoda-admin plugins list | wc -l) entries)"
for s in flask_secret_key irods_admin_password; do
  [ -f /etc/yoda/secrets/$s ] || fail "secret $s not generated"
done
[ "$(stat -c %a /etc/yoda/secrets/irods_admin_password)" = 600 ] && pass "generated secrets are 0600"
[ -f /etc/yoda/generated/ruleset/rules_uu.cfg ] && [ -f /etc/yoda/generated/portal/flask.cfg ] \
  && pass "postinst rendered rules_uu.cfg and flask.cfg"
[ "$(stat -c %a /etc/yoda/generated/ruleset/rules_uu.cfg)" = 640 ] && pass "rules_uu.cfg (holds secrets) is 0640"
grep -q "SECRET_KEY = _secret('flask_secret_key')" /etc/yoda/generated/portal/flask.cfg \
  && ! grep -q "$(cat /etc/yoda/secrets/flask_secret_key)" /etc/yoda/generated/portal/flask.cfg \
  && pass "flask.cfg holds no secret value"

echo "== the ruleset reads the rendered config with its own parser"
python3 - <<'PY' || fail "ruleset config parse"
import importlib.util
spec = importlib.util.spec_from_file_location("cfg", "/usr/share/yoda/ruleset/util/config.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
c = m.config
assert not c._loading_errors, c._loading_errors
assert c.resource_primary == ["irodsResc"], c.resource_primary
assert c.environment == "production"
print("PASS ruleset util/config.py loaded /usr/share/yoda/ruleset/rules_uu.cfg without errors")
PY

echo "== vendored ruleset dependencies import with the system Python ($(python3 -V))"
python3 -c "
import site; site.addsitedir('/usr/lib/yoda/ruleset/site-packages')
import jsonschema, deepdiff, orjson, psutil, magic, iteration_utilities, persistqueue, redis, dateutil, jinja2, jsonavu
" && pass "ruleset dependencies import" || fail "ruleset dependencies import"
[ -s /usr/share/yoda/ruleset/rules-uu.re ] && pass "rules-uu.re compiled at build time ($(wc -l < /usr/share/yoda/ruleset/rules-uu.re) lines)"
grep -q 'msiSetDefaultResc("irodsResc","forced")' /etc/yoda/generated/ruleset/core.re && pass "core.re rendered with the default resource"

echo "== a config error is caught before anything restarts"
cp /etc/yoda/yoda.yml /tmp/yoda.yml.bak
printf 'ruleset:\n  no_such_option: 1\n  smtp_password: x\n' > /etc/yoda/yoda.d/50-bad.yml
if yoda-admin config validate 2>/tmp/err; then fail "invalid config accepted"; fi
grep -q "no_such_option: not an option of the installed ruleset" /tmp/err && grep -q "smtp_password: secrets belong" /tmp/err \
  && pass "validate rejects unknown ruleset options and secrets in yoda.yml"
rm /etc/yoda/yoda.d/50-bad.yml

echo "== drop-in override and re-render"
printf 'portal:\n  title: Test Portal\nzone:\n  default_resource: demoResc\n' > /etc/yoda/yoda.d/10-site.yml
yoda-admin config render >/dev/null
grep -q "PORTAL_TITLE_TEXT = 'Test Portal'" /etc/yoda/generated/portal/flask.cfg \
  && grep -q "resource_primary *= 'demoResc'" /etc/yoda/generated/ruleset/rules_uu.cfg \
  && pass "yoda.d drop-ins override yoda.yml in every rendered file"

echo "== the portal starts as a non-root service and serves the login page"
# The packages set the secret permissions (yoda-admin secrets init), nothing else does.
[ "$(stat -c %a /etc/yoda/secrets)" = 711 ] && [ "$(stat -c '%a %G' /etc/yoda/secrets/flask_secret_key)" = "640 yoda-portal" ] \
  && [ "$(stat -c %a /etc/yoda/secrets/icat_db_password)" = 600 ] \
  || fail "secret permissions after install: $(stat -c '%n %a %G' /etc/yoda/secrets /etc/yoda/secrets/*)"
yoda-admin secrets init --check | grep -q "changed: none" || fail "secrets init --check reports changes after install"
pass "packages set the secret permissions (directory 0711, portal key 0640 yoda-portal, others 0600)"
su -s /bin/sh yoda-portal -c "YODA_PORTAL_RUN_DIR=/tmp/yoda-portal-run yoda-admin portal run" >/tmp/portal.log 2>&1 &
for i in $(seq 1 60); do
  code=$(curl -s -o /tmp/login.html -w '%{http_code}' -H 'X-Forwarded-Proto: https' http://127.0.0.1:8080/user/gate || true)
  [ "$code" = 200 ] && break; sleep 1
done
[ "$code" = 200 ] || { tail -40 /tmp/portal.log; fail "portal login gate (HTTP $code)"; }
grep -qi "Test Portal\|yoda" /tmp/login.html && pass "portal serves the login gate /user/gate (HTTP 200) as user yoda-portal"
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/static/img/logo.svg || true)
code2=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/assets/img/logo.svg || true)
echo "info: static probes /static -> $code, /assets -> $code2"
kill %1 2>/dev/null || true; sleep 1

echo "== yoda-davrods with the upstream DavRODS package (needs the iRODS repository for irods-runtime)"
if [ "$TARGET" = noble ]; then
  if [ -f /build/ca.crt ]; then cp /build/ca.crt /tmp/ca.crt; chmod 644 /tmp/ca.crt; echo 'Acquire::https::CAInfo "/tmp/ca.crt";' > /etc/apt/apt.conf.d/99ca; fi
  apt-get install -y -qq gnupg >/dev/null 2>&1
  curl -fsSL $( [ -f /tmp/ca.crt ] && echo --cacert /tmp/ca.crt ) https://packages.irods.org/irods-signing-key.asc \
    | gpg --dearmor > /usr/share/keyrings/irods.gpg
  echo "deb [arch=amd64 signed-by=/usr/share/keyrings/irods.gpg] https://packages.irods.org/apt/ noble main" > /etc/apt/sources.list.d/irods.list
  apt-get update -qq >/dev/null
  apt-get install -y -qq "irods-runtime=${IRODS_VERSION:?}-0~noble" /dist/davrods-*.deb /dist/yoda-davrods_*.deb >/tmp/dav.log 2>&1 \
    || { tail -20 /tmp/dav.log; fail "install yoda-davrods"; }
else
  dnf -q -y install epel-release >/dev/null   # irods-runtime needs fmt and spdlog from EPEL
  rpm --import https://packages.irods.org/irods-signing-key.asc
  curl -fsSL -o /etc/yum.repos.d/renci-irods.yum.repo https://packages.irods.org/renci-irods.yum.repo
  dnf -q -y install "irods-runtime-${IRODS_VERSION:?}" /dist/davrods-*.rpm /dist/yoda-davrods-*.rpm >/tmp/dav.log 2>&1 \
    || { tail -20 /tmp/dav.log; fail "install yoda-davrods"; }
fi
pass "yoda-davrods installed with davrods and irods-runtime"
[ -f /etc/yoda/generated/davrods/httpd.conf ] && [ -f /etc/yoda/generated/davrods/head.html ] \
  && [ -f /var/lib/yoda/davrods/lockdb_locallock ] && pass "postinst rendered httpd.conf and HTML, created the lock database"
grep -q 'href="https://portal.yoda.test/' /etc/yoda/generated/davrods/head.html && pass "DavRODS HTML points at the portal URL"
su -s /bin/sh yoda-davrods -c "YODA_DAVRODS_RUN_DIR=/tmp/davrods-run yoda-admin davrods run" >/tmp/davrods.log 2>&1 &
for i in $(seq 1 30); do
  hdr=$(curl -s -o /dev/null -D - http://127.0.0.1:8081/ || true)
  echo "$hdr" | grep -q "^HTTP/1.1 401" && break; sleep 1
done
echo "$hdr" | grep -q '^HTTP/1.1 401' && echo "$hdr" | grep -qi 'WWW-Authenticate: Basic realm="DAV"' \
  && pass "DavRODS runs as yoda-davrods and asks for iRODS credentials (HTTP 401, realm DAV)" \
  || { cat /tmp/davrods.log; fail "DavRODS did not answer"; }
kill %2 2>/dev/null || pkill -f "davrods/httpd.conf" || true; sleep 1

echo "== yoda-pam: the provider's PAM stack signs in an OIDC user through pam_python3"
if [ "$TARGET" = noble ]; then
  apt-get install -y -qq pamtester /dist/yoda-pam_*.deb >/tmp/pam.log 2>&1 || { tail -20 /tmp/pam.log; fail "install yoda-pam"; }
else
  dnf -q -y install pamtester /dist/yoda-pam-*.rpm >/tmp/pam.log 2>&1 || { tail -20 /tmp/pam.log; fail "install yoda-pam"; }
fi
[ -f /etc/pam.d/irods ] && [ -f /etc/yoda/generated/pam/pam.json ] && ! grep -q pam_python3 /etc/pam.d/irods \
  && pass "postinst rendered /etc/pam.d/irods (unix only without OIDC or tokens)"
ldd /usr/lib/yoda/pam/pam_python3.so | grep -q "not found" && fail "pam_python3.so has missing libraries"
# A stand-in identity provider: userinfo answers for one access token only.
cat > /tmp/userinfo.py <<'PY'
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer good-token"
        self.send_response(200 if ok else 401); self.end_headers()
        if ok: self.wfile.write(json.dumps({"sub": "sub-1", "email": "Alice@Example.org"}).encode())
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 9999), H).serve_forever()
PY
python3 /tmp/userinfo.py & sleep 1
cat > /etc/yoda/yoda.d/30-oidc.yml <<'YML'
portal:
  oidc: {client_id: yoda, userinfo_uri: "http://127.0.0.1:9999/userinfo", auth_base_uri: "http://127.0.0.1:9999/auth"}
features: {tokens: true}
YML
yoda-admin config render --component pam >/dev/null
grep -q "/usr/lib/yoda/pam/oidc.py" /etc/pam.d/irods && grep -q token-auth.py /etc/pam.d/irods && pass "OIDC and token modules enabled in /etc/pam.d/irods"
python3 /usr/lib/yoda/pam/token-auth.py && python3 /usr/lib/yoda/pam/oidc.py && pass "PAM modules load their settings and the vendored sqlcipher3"
echo "++oidc_token++sub-1end_subgood-token" | pamtester irods alice@example.org authenticate >/tmp/pt.log 2>&1 \
  && pass "PAM accepts a valid OIDC access token for its user" || { cat /tmp/pt.log; fail "OIDC token rejected"; }
if echo "++oidc_token++sub-1end_subbad-token" | pamtester irods alice@example.org authenticate >/dev/null 2>&1 \
  || echo "++oidc_token++sub-1end_subgood-token" | pamtester irods bob@example.org authenticate >/dev/null 2>&1; then
  fail "PAM accepted a bad token or another user's token"
fi
pass "PAM refuses a bad token and another user's token"
kill %% 2>/dev/null || true
rm /etc/yoda/yoda.d/30-oidc.yml

echo "== jobs"
yoda-admin jobs list | grep -q "copy-to-vault" && pass "job catalogue ($(yoda-admin jobs list | grep -c ' on$') enabled)"

echo "== yoda-public: the SSH inbox, landing pages and moai (OAI-PMH)"
if [ "$TARGET" = noble ]; then
  apt-get install -y -qq /dist/yoda-public_*.deb >/tmp/public.log 2>&1 || { tail -20 /tmp/public.log; fail "install yoda-public"; }
else
  dnf -q -y install /dist/yoda-public-*.rpm >/tmp/public.log 2>&1 || { tail -20 /tmp/public.log; fail "install yoda-public"; }
fi
ssh-keygen -q -t ed25519 -N '' -C provider -f /tmp/provider
cat > /etc/yoda/yoda.d/40-public.yml <<YML
urls: {public: public.example.org}
public:
  inbox_authorized_keys: ["$(cat /tmp/provider.pub)"]
YML
yoda-admin config render --component public >/dev/null
grep -q 'restrict,command="/usr/lib/yoda/public/yoda-inbox-shell" ssh-ed25519' /etc/yoda/generated/public/inbox_authorized_keys \
  && grep -q "Match User inbox" /etc/ssh/sshd_config.d/50-yoda-inbox.conf && pass "inbox keys and sshd drop-in rendered"
[ -f /var/www/landingpages/static/css/landingpage.css ] && [ -f /var/www/landingpages/index.html ] \
  && pass "landing page theme and assets in /var/www/landingpages"
ssh-keygen -A >/dev/null; mkdir -p /run/sshd; /usr/sbin/sshd -t && /usr/sbin/sshd || fail "sshd with the inbox drop-in"
ssh_() { ssh -i /tmp/provider -o StrictHostKeyChecking=no -o BatchMode=yes inbox@localhost "$@"; }
scp_() { scp -q -i /tmp/provider -o StrictHostKeyChecking=no -o BatchMode=yes "$@"; }
# What tools/securecopy.sh runs, for a landing page and for metadata.
echo '<html>landing page</html>' > /tmp/page.html
python3 - > /tmp/meta.json <<'PY'
import json
print(json.dumps({"System": {"Persistent_Identifier_Datapackage": {"Identifier_Scheme": "DOI", "Identifier": "10.0000/TEST-PKG"}},
                  "Title": "Package test", "Creator": [{"Name": {"Given_Name": "A", "Family_Name": "B"}}]}))
PY
ssh_ mkdir -p /var/www/landingpages/yoda/TEST && scp_ /tmp/page.html inbox@localhost:/var/www/landingpages/yoda/TEST/PKG.html \
  && ssh_ chmod go+r /var/www/landingpages/yoda/TEST/PKG.html || fail "securecopy steps for a landing page"
ssh_ mkdir -p /var/www/moai/metadata/yoda/TEST && scp_ /tmp/meta.json inbox@localhost:/var/www/moai/metadata/yoda/TEST/PKG.json \
  || fail "securecopy steps for metadata"
scp_ -O /tmp/page.html inbox@localhost:/var/www/landingpages/yoda/TEST/LEGACY.html || fail "legacy scp protocol"
pass "inbox accepts mkdir -p, scp (SFTP and legacy) and chmod go+r under its two roots"
for bad in "cat /etc/passwd" "mkdir -p /tmp/x" "mkdir -p /var/www/landingpages/../x" "chmod 777 /var/www/landingpages"; do
  if ssh_ "$bad" 2>/dev/null; then fail "inbox allowed: $bad"; fi
done
if ln -s /etc /var/www/landingpages/escape && ssh_ mkdir -p /var/www/landingpages/escape/x 2>/dev/null; then fail "inbox followed a symlink out"; fi
rm -f /var/www/landingpages/escape
pass "inbox refuses other commands, paths outside its roots, '..' and symlinks out"
su yoda-moai -s /bin/sh -c "yoda-admin public harvest" >/dev/null || fail "update_moai"
(su yoda-moai -s /bin/sh -c "YODA_PUBLIC_RUN_DIR=/tmp/yoda-public exec yoda-admin public run" >/tmp/moai.log 2>&1 &)
for i in $(seq 1 30); do curl -sf -o /dev/null http://127.0.0.1:8083/ && break; sleep 1; done
oai() { curl -sf -H "Host: public.example.org" -H "X-Forwarded-Proto: https" "http://127.0.0.1:8083/oai/oai?$1"; }
curl -sf http://127.0.0.1:8083/yoda/TEST/PKG.html | grep -q "landing page" && pass "landing page served" \
  || { tail -20 /tmp/moai.log; fail "landing page"; }
oai "verb=Identify" | grep -q "<repositoryName>Yoda</repositoryName>" && pass "OAI-PMH Identify" || { tail -20 /tmp/moai.log; fail "Identify"; }
oai "verb=ListIdentifiers&metadataPrefix=oai_dc" | grep -q "oai:10.0000/TEST-PKG" && pass "OAI-PMH lists the harvested record" \
  || { oai "verb=ListIdentifiers&metadataPrefix=oai_dc"; tail -20 /tmp/moai.log; fail "ListIdentifiers"; }
# Stop moai and sshd (no pkill on a minimal EL9).
for p in /proc/[0-9]*; do
  if tr '\0' ' ' < "$p/cmdline" 2>/dev/null | grep -q -e '^/usr/sbin/sshd' -e 'httpd.conf'; then kill "${p#/proc/}" 2>/dev/null || true; fi
done
rm /etc/yoda/yoda.d/40-public.yml

echo "== reinstall is idempotent, remove keeps configuration and secrets"
if [ "$TARGET" = noble ]; then
  apt-get install -y -qq --reinstall /dist/yoda-admin_*.deb /dist/yoda-ruleset_*.deb /dist/yoda-portal_*.deb >/dev/null 2>&1
  apt-get remove -y -qq yoda-public yoda-pam yoda-davrods yoda-portal yoda-ruleset yoda-admin >/dev/null 2>&1
else
  dnf -q -y reinstall /dist/yoda-admin-*.rpm /dist/yoda-ruleset-*.rpm /dist/yoda-portal-*.rpm >/dev/null 2>&1
  dnf -q -y remove yoda-public yoda-pam yoda-davrods yoda-portal yoda-ruleset yoda-admin >/dev/null 2>&1
fi
[ ! -e /etc/pam.d/irods ] || fail "yoda-pam left /etc/pam.d/irods behind"
[ ! -e /etc/ssh/sshd_config.d/50-yoda-inbox.conf ] || fail "yoda-public left its sshd drop-in behind"
[ -f /etc/yoda/yoda.d/10-site.yml ] && [ -f /etc/yoda/secrets/flask_secret_key ] && [ ! -e /usr/share/yoda/portal/app.py ] \
  && pass "removed code, kept /etc/yoda configuration and secrets"
echo "ALL PASSED ($TARGET)"
