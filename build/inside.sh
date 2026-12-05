#!/usr/bin/env bash
# Runs inside a clean container of the target distro. Never run on a host.
set -euo pipefail
: "${TARGET:?}" "${YODA_VERSION:?}"
S=/build/sources
P=/build/src/packaging
ST=/build/stage
rm -rf "$ST"; mkdir -p "$ST"

trust_extra_ca() {
  [ -f /build/ca.crt ] || return 0
  if [ -d /etc/pki/ca-trust/source/anchors ]; then
    cp /build/ca.crt /etc/pki/ca-trust/source/anchors/build-extra.crt && update-ca-trust
  else
    :  # apt fetches over plain HTTP with signed indexes; pip uses PIP_CERT below
  fi
  export PIP_CERT=/build/ca.crt SSL_CERT_FILE=/build/ca.crt
}

echo "== build dependencies ($TARGET)"
if [ "$TARGET" = noble ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends ca-certificates >/dev/null
  trust_extra_ca
  apt-get install -y -qq --no-install-recommends python3 python3-venv python3-dev gcc make rsync \
    apache2-dev libmagic1 libsqlcipher-dev libsqlite3-dev git ca-certificates >/dev/null
  PY_RULESET=/usr/bin/python3; PY_PORTAL=/usr/bin/python3.12; PKG=deb; ARCH=amd64
else
  trust_extra_ca
  dnf -q -y install python3 python3-devel python3.12 python3.12-devel gcc make rsync httpd-devel file-libs \
    redhat-rpm-config sqlite-devel git >/dev/null
  PY_RULESET=/usr/bin/python3; PY_PORTAL=/usr/bin/python3.12; PKG=rpm; ARCH=x86_64
fi
VER="$YODA_VERSION-$YODA_PKG_RELEASE"

echo "== yoda-admin"
mkdir -p "$ST/admin/usr/lib/yoda/admin"
rsync -a --exclude __pycache__ "$P/components/yoda-admin/yoda_admin" "$ST/admin/usr/lib/yoda/admin/"
# The iRODS plugin catalog (components/plugins/*.yml): what `yoda-admin plugins` installs and configures.
mkdir -p "$ST/admin/usr/share/yoda/admin/plugins"
cp "$P"/components/plugins/*.yml "$ST/admin/usr/share/yoda/admin/plugins/"
echo "$VER" > "$ST/admin/VERSION"

echo "== yoda-ruleset $YODA_RULESET_REF (Python $($PY_RULESET -V))"
R="$ST/ruleset/usr/share/yoda/ruleset"
mkdir -p "$R"
# The /-anchored excludes are what a development tree (./yoda dev) adds; a pinned checkout has none.
rsync -a --exclude .git --exclude .github --exclude tests --exclude unit-tests --exclude __pycache__ \
  --exclude /rules-uu.re --exclude /rules_uu.cfg --exclude /VERSION "$S/yoda-ruleset/" "$R/"
make -s -C "$R" rules-uu.re
echo "$VER" > "$R/VERSION"
$PY_RULESET -m venv /tmp/pipvenv-ruleset
/tmp/pipvenv-ruleset/bin/pip install -q --upgrade pip
/tmp/pipvenv-ruleset/bin/pip install -q --no-compile --target "$ST/ruleset/usr/lib/yoda/ruleset/site-packages" \
  -r "$R/requirements.txt"
# Yoda's iRODS core.re, with the default resource filled in by `yoda-admin config render`.
sed -e '1{/ansible_managed/d}' -e 's/{{ *irods_default_resc *}}/@DEFAULT_RESC@/g' \
  "$S/yoda/roles/irods_icat/templates/core.re.j2" > "$ST/ruleset/core.re.in"
# Yoda's patched genquery.py for the Python rule engine (roles/irods_genquery).
cp "$S/yoda/roles/irods_genquery/files/genquery.py" "$ST/ruleset/genquery.py"
if grep -q '{{' "$ST/ruleset/core.re.in"; then echo "core.re.j2 has unhandled template variables" >&2; exit 1; fi

echo "== yoda-davrods (Yoda configuration for DavRODS $DAVRODS_VERSION)"
D="$ST/davrods/usr/share/yoda/davrods"
mkdir -p "$D"
for f in head header footer; do
  sed -e '1{/ansible_managed/d}' "$S/yoda/roles/yoda_davrods/templates/$f.html.j2" > "$D/$f.html.in"
done
if grep -h -o '{{[^}]*}}' "$D"/*.html.in | grep -v -E 'yoda_portal_fqdn|yoda_davrods_logo_link'; then
  echo "DavRODS HTML templates have unhandled variables" >&2; exit 1
fi
python3 "$P/build/lockdb-from-hexdump.py" "$S/yoda/roles/yoda_davrods/defaults/main.yml" "$D/lockdb_empty"
echo "$VER" > "$D/VERSION"

echo "== yoda-pam (PAM stack of the iRODS provider: OIDC, data access tokens, external users)"
M="$ST/pam/usr/lib/yoda/pam"
mkdir -p "$M"
python3 "$P/build/pam-from-templates.py" "$S/yoda/roles/irods_icat/templates" "$M"
for f in "$M"/*.py; do python3 -m py_compile "$f"; done
find "$M" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 0755 "$M/external-auth.py"
# Yoda's prebuilt pam_python3 module (roles/pam_python), for this distribution's Python.
if [ "$TARGET" = noble ]; then pp=Debian; else pp=RedHat; fi
install -m 0755 "$S/yoda/roles/pam_python/files/$pp/pam_python3.so" "$M/pam_python3.so"
mkdir -p "$ST/pam/usr/share/yoda/pam"
echo "$VER" > "$ST/pam/usr/share/yoda/pam/VERSION"

echo "== yoda-portal $YODA_PORTAL_REF (Python $($PY_PORTAL -V))"
W="$ST/portal/usr/share/yoda/portal"
mkdir -p "$W"
rsync -a --exclude .git --exclude .github --exclude unit-tests --exclude __pycache__ --exclude node_modules \
  --exclude /flask.cfg --exclude /VERSION "$S/yoda-portal/" "$W/"
echo "$VER" > "$W/VERSION"
# The virtualenv is built at its final path so its scripts and paths are correct when installed.
$PY_PORTAL -m venv /usr/lib/yoda/portal/venv
/usr/lib/yoda/portal/venv/bin/pip install -q --upgrade pip
/usr/lib/yoda/portal/venv/bin/pip install -q --no-compile -r "$W/requirements.txt"
mkdir -p "$ST/portal/usr/lib/yoda/portal"
cp -a /usr/lib/yoda/portal/venv "$ST/portal/usr/lib/yoda/portal/"

echo "== yoda-public: moai $YODA_MOAI_REF (Python $($PY_PORTAL -V)) and the landing pages"
U="$ST/public/usr/share/yoda/public"
mkdir -p "$U"
# Yoda's landing page assets and themes (roles/yoda_landingpages/files).
rsync -a "$S/yoda/roles/yoda_landingpages/files/" "$U/landingpages/"
echo "$VER" > "$U/VERSION"
# With its .git: moai's build (setuptools_scm) finds its subpackages and its version through git.
rm -rf /tmp/moai-src && rsync -a "$S/yoda-moai/" /tmp/moai-src/
git config --global --add safe.directory /tmp/moai-src
$PY_PORTAL -m venv /usr/lib/yoda/moai/venv
/usr/lib/yoda/moai/venv/bin/pip install -q --upgrade pip
/usr/lib/yoda/moai/venv/bin/pip install -q --no-compile /tmp/moai-src psycopg2-binary==2.9.10
test -f /usr/lib/yoda/moai/venv/lib/python3.12/site-packages/moai/provider/file.py
mkdir -p "$ST/public/usr/lib/yoda/moai"
cp -a /usr/lib/yoda/moai/venv "$ST/public/usr/lib/yoda/moai/"
find "$ST" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "== packages ($PKG)"
export PKG_ARCH=$ARCH
# One directory per package: components/packages/<name>/ (nfpm.yaml, scripts, units).
cd "$P/components/packages"
for c in admin ruleset portal davrods pam public; do
  nfpm pkg --packager "$PKG" --config "$c/nfpm.yaml" --target /build/out/ >/dev/null
done
# Tests only (YODA_NEXT_RELEASE=1): the same code once more as the next package release, in
# out/next/, so the update path (an older release installed, then this one) can be tested.
if [ -n "${YODA_NEXT_RELEASE:-}" ]; then
  NEXT="$YODA_VERSION-$((YODA_PKG_RELEASE + 1))"
  grep -rlx --include VERSION -F "$VER" "$ST" | while read -r f; do echo "$NEXT" > "$f"; done
  mkdir -p /build/out/next
  for c in admin ruleset portal davrods pam public; do
    YODA_PKG_RELEASE=$((YODA_PKG_RELEASE + 1)) nfpm pkg --packager "$PKG" --config "$c/nfpm.yaml" --target /build/out/next/ >/dev/null
  done
fi
chown -R "${HOST_UID:-0}" /build/out
ls -l /build/out
