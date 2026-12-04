#!/usr/bin/env bash
# Build the Yoda core packages for one target distro, in a clean container of that distro.
#   ./build/build-packages.sh noble|el9 [outdir]
# Inputs are pinned in versions.env; sources are fetched at those refs, so a build of
# the same versions.env is the same Yoda code on every distro and in every image.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:?usage: build-packages.sh noble|el9 [outdir]}"
OUT="${2:-$HERE/dist/$TARGET}"
source "$HERE/versions.env"
DOCKER="${DOCKER:-docker}"
case "$TARGET" in
  noble) IMAGE=ubuntu:24.04 ;;
  el9)   IMAGE=rockylinux/rockylinux:9 ;;
  *) echo "unknown target $TARGET" >&2; exit 2 ;;
esac

SRC="$HERE/.cache/src"
mkdir -p "$SRC" "$OUT"
fetch() {  # repo ref dir
  if [ ! -d "$SRC/$3/.git" ]; then git clone -q "${YODA_UPSTREAM:-https://github.com/UtrechtUniversity}/$1.git" "$SRC/$3"; fi
  git -C "$SRC/$3" fetch -q --depth 1 origin "refs/tags/$2:refs/tags/$2" 2>/dev/null || git -C "$SRC/$3" fetch -q origin "$2"
  git -C "$SRC/$3" checkout -q "$2"
}
# Development: YODA_RULESET_SRC / YODA_PORTAL_SRC build from a local working tree instead of the
# pinned ref, to test a change as a package (docs/development.md). Never for a release.
DEV_SRC=()
if [ -n "${YODA_RULESET_SRC:-}" ]; then
  DEV_SRC+=(-v "$(cd "$YODA_RULESET_SRC" && pwd):/build/sources/yoda-ruleset:ro"); echo "ruleset from $YODA_RULESET_SRC"
else fetch yoda-ruleset "$YODA_RULESET_REF" yoda-ruleset; fi
if [ -n "${YODA_PORTAL_SRC:-}" ]; then
  DEV_SRC+=(-v "$(cd "$YODA_PORTAL_SRC" && pwd):/build/sources/yoda-portal:ro"); echo "portal from $YODA_PORTAL_SRC"
else fetch yoda-portal "$YODA_PORTAL_REF" yoda-portal; fi
fetch yoda "$YODA_ANSIBLE_REF" yoda
fetch yoda-moai "$YODA_MOAI_REF" yoda-moai

# Upstream DavRODS package for this distro, checksum-verified, published next to ours.
dav_tag="${DAVRODS_VERSION//-/_}"
case "$TARGET" in
  noble) dav_file="davrods-${DAVRODS_VERSION}.deb"; dav_sum="$DAVRODS_DEB_SHA256" ;;
  el9)   dav_file="davrods-${dav_tag}-1.rpm"; dav_sum="$DAVRODS_RPM_SHA256" ;;
esac
if [ ! -f "$SRC/$dav_file" ] || ! echo "$dav_sum  $SRC/$dav_file" | sha256sum -c --quiet; then
  curl -fsSL -o "$SRC/$dav_file" "https://github.com/UtrechtUniversity/davrods/releases/download/$dav_tag/$dav_file"
fi
echo "$dav_sum  $SRC/$dav_file" | sha256sum -c --quiet
cp "$SRC/$dav_file" "$OUT/"

# nfpm from its official image (NFPM_IMAGE, pinned by digest): the static binary is copied out
# once per digest and mounted into the build container. NFPM=/path/to/nfpm uses a binary of your own.
if [ -z "${NFPM:-}" ]; then
  NFPM="$HERE/.cache/nfpm/nfpm-${NFPM_IMAGE##*@sha256:}"
  if [ ! -x "$NFPM" ]; then
    mkdir -p "$HERE/.cache/nfpm"
    cid="$($DOCKER create "$NFPM_IMAGE")"
    $DOCKER cp "$cid:/usr/bin/nfpm" "$NFPM.tmp" && $DOCKER rm "$cid" >/dev/null
    chmod 0755 "$NFPM.tmp" && mv "$NFPM.tmp" "$NFPM"
  fi
fi

# Optional: an extra CA the build container must trust (a TLS-intercepting proxy).
CA_ARGS=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then CA_ARGS=(-v "$BUILD_CA_BUNDLE:/build/ca.crt:ro"); fi

# Optional: sign the RPMs with an armored OpenPGP private key (passphrase in NFPM_PASSPHRASE).
SIGN_ARGS=()
if [ -n "${YODA_SIGNING_KEY:-}" ] && [ "$TARGET" = el9 ]; then
  SIGN_ARGS=(-v "$YODA_SIGNING_KEY:/build/signing.key:ro" -e YODA_RPM_SIGNING_KEY=/build/signing.key -e NFPM_PASSPHRASE)
fi

$DOCKER run --rm "${CA_ARGS[@]}" "${SIGN_ARGS[@]}" \
  -v "$HERE:/build/src/packaging:ro" \
  -v "$SRC:/build/sources:ro" "${DEV_SRC[@]}" \
  -v "$OUT:/build/out" \
  -v "$NFPM:/usr/local/bin/nfpm:ro" \
  --env-file "$HERE/versions.env" \
  -e TARGET="$TARGET" -e HOST_UID="$(id -u)" -e YODA_NEXT_RELEASE \
  "$IMAGE" bash /build/src/packaging/build/inside.sh
ls -l "$OUT"
