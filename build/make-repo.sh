#!/usr/bin/env bash
# Add built packages to a signed apt + dnf repository tree (a static directory for any web server).
#   build/make-repo.sh <repo-dir> [distdir...]   (distdir default: dist/, with noble/ and el9/ inside)
# With several distdirs, the packages of all of them are added (e.g. a release and the next one).
# Signing key: YODA_SIGNING_KEY=<armored private key file>, passphrase in YODA_SIGNING_PASSPHRASE.
# Packages of earlier releases already in <repo-dir> are kept; metadata is regenerated.
#
# Layout (CHANNEL = major.minor of YODA_VERSION, so `apt upgrade` only brings patch releases):
#   <repo>/yoda-packaging.asc                          public key
#   <repo>/apt/dists/noble/<CHANNEL>/binary-amd64/     Packages, Packages.gz
#   <repo>/apt/dists/noble/{Release,InRelease,Release.gpg}
#   <repo>/apt/pool/<CHANNEL>/*.deb
#   <repo>/rpm/<CHANNEL>/el9/x86_64/{*.rpm,repodata/}  repomd.xml.asc signed
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(mkdir -p "${1:?usage: make-repo.sh <repo-dir> [distdir...]}" && cd "$1" && pwd)"
shift
[ $# -gt 0 ] || set -- "$HERE/dist"
DIST_ARGS=(); DEBS=0; RPMS=0; i=0
for d in "$@"; do
  d="$(cd "$d" && pwd)"
  DIST_ARGS+=(-v "$d:/dist/$i:ro"); i=$((i + 1))
  if compgen -G "$d/noble/*.deb" >/dev/null; then DEBS=1; fi
  if compgen -G "$d/el9/*.rpm" >/dev/null; then RPMS=1; fi
done
source "$HERE/versions.env"
CHANNEL="${YODA_VERSION%.*}"
DOCKER="${DOCKER:-docker}"
: "${YODA_SIGNING_KEY:?set YODA_SIGNING_KEY to an armored OpenPGP private key file}"
KEY="$(cd "$(dirname "$YODA_SIGNING_KEY")" && pwd)/$(basename "$YODA_SIGNING_KEY")"
CA_ARGS=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then CA_ARGS=(-v "$BUILD_CA_BUNDLE:/build/ca.crt:ro"); fi
common=(--rm "${CA_ARGS[@]}" -v "$REPO:/repo" "${DIST_ARGS[@]}" -v "$KEY:/signing.key:ro"
        -v "$HERE/build/repo-inside.sh:/repo-inside.sh:ro" -e CHANNEL="$CHANNEL" -e HOST_UID="$(id -u)"
        -e YODA_SIGNING_PASSPHRASE)
if [ "$DEBS" = 1 ]; then
  $DOCKER run "${common[@]}" -e KIND=apt ubuntu:24.04 bash /repo-inside.sh
fi
if [ "$RPMS" = 1 ]; then
  $DOCKER run "${common[@]}" -e KIND=rpm rockylinux/rockylinux:9 bash /repo-inside.sh
fi
echo "repository updated in $REPO (channel $CHANNEL)"
