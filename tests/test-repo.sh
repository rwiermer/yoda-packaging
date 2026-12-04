#!/usr/bin/env bash
# Install from a repository tree made by build/make-repo.sh the way a customer would:
# signed-by / gpgcheck on, then check that a tampered index is refused.
#   tests/test-repo.sh <repo-dir>
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "${1:?usage: test-repo.sh <repo-dir>}" && pwd)"
source "$HERE/versions.env"
CHANNEL="${YODA_VERSION%.*}"
DOCKER="${DOCKER:-docker}"
CA_ARGS=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then CA_ARGS=(-v "$BUILD_CA_BUNDLE:/build/ca.crt:ro"); fi

$DOCKER run --rm "${CA_ARGS[@]}" -v "$REPO:/srv/repo:ro" -e CHANNEL="$CHANNEL" ubuntu:24.04 bash -euo pipefail -c '
  if [ -f /build/ca.crt ]; then cp /build/ca.crt /tmp/ca.crt; chmod 644 /tmp/ca.crt; echo "Acquire::https::CAInfo \"/tmp/ca.crt\";" > /etc/apt/apt.conf.d/99ca; fi
  apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends gnupg >/dev/null
  gpg --dearmor < /srv/repo/yoda-packaging.asc > /usr/share/keyrings/yoda.gpg
  cat > /etc/apt/sources.list.d/yoda.sources <<SRC
Types: deb
URIs: file:/srv/repo/apt
Suites: noble
Components: $CHANNEL
Signed-By: /usr/share/keyrings/yoda.gpg
SRC
  apt-get update -qq 2>&1 | grep -i -E "yoda|err|warn" && exit 1 || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq yoda-admin >/dev/null
  yoda-admin config validate
  echo "PASS apt: signed repository installs"
  # A copy with a modified index must be refused.
  cp -a /srv/repo /tmp/bad
  # Both signed indexes are changed: apt falls back from InRelease to Release + Release.gpg.
  sed -i "s/^Label: .*/Label: tampered/" /tmp/bad/apt/dists/noble/InRelease /tmp/bad/apt/dists/noble/Release
  sed -i "s#file:/srv/repo/apt#file:/tmp/bad/apt#" /etc/apt/sources.list.d/yoda.sources
  out="$(apt-get update 2>&1 || true)"
  if grep -q -E "BADSIG|is not signed" <<<"$out"; then echo "PASS apt: tampered index refused"
  else echo "FAIL apt: tampered index accepted"; exit 1; fi
'

$DOCKER run --rm "${CA_ARGS[@]}" -v "$REPO:/srv/repo:ro" -e CHANNEL="$CHANNEL" rockylinux/rockylinux:9 bash -euo pipefail -c '
  if [ -f /build/ca.crt ]; then cp /build/ca.crt /tmp/ca.crt; chmod 644 /tmp/ca.crt; echo "sslcacert=/tmp/ca.crt" >> /etc/dnf/dnf.conf; fi
  cat > /etc/yum.repos.d/yoda.repo <<REPO
[yoda]
name=Yoda $CHANNEL
baseurl=file:///srv/repo/rpm/$CHANNEL/el9/\$basearch
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///srv/repo/yoda-packaging.asc
REPO
  dnf install -y -q yoda-admin >/dev/null
  yoda-admin config validate
  rpm -q --qf "%{SIGPGP:pgpsig}\n" yoda-admin | grep -q "Key ID" && echo "PASS dnf: signed repository installs, package signature recorded"
  dnf remove -y -q yoda-admin >/dev/null
  cp -a /srv/repo /tmp/bad
  printf "<!-- tampered -->\n" >> /tmp/bad/rpm/$CHANNEL/el9/x86_64/repodata/repomd.xml
  sed -i "s#file:///srv/repo/rpm#file:///tmp/bad/rpm#" /etc/yum.repos.d/yoda.repo
  dnf clean all -q
  if dnf install -y -q yoda-admin >/dev/null 2>&1; then echo "FAIL dnf: tampered metadata accepted"; exit 1
  else echo "PASS dnf: tampered metadata refused"; fi
'
echo "REPO TESTS PASSED"
