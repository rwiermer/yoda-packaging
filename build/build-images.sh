#!/bin/bash
# Build the yoda-provider, yoda-portal and yoda-davrods images from the noble packages in dist/noble.
# Usage: build/build-images.sh [registry-prefix]   (e.g. ghcr.io/example/)
# BUILD_CA_BUNDLE=/path/ca.crt adds an extra CA for downloads during the build only.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/versions.env"
reg="${1:-}"
tag="${YODA_VERSION}"
secret=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then secret=(--secret "id=extra_ca,src=$BUILD_CA_BUNDLE"); fi
for img in provider portal davrods; do
  rm -rf "$here/images/$img/dist" && mkdir -p "$here/images/$img/dist"
  cp "$here"/dist/noble/yoda-admin_*.deb "$here/images/$img/dist/"
  case $img in
    provider) cp "$here"/dist/noble/yoda-ruleset_*.deb "$here"/dist/noble/yoda-pam_*.deb "$here/images/$img/dist/" ;;
    portal)   cp "$here"/dist/noble/yoda-portal_*.deb "$here/images/$img/dist/" ;;
    davrods)  cp "$here"/dist/noble/yoda-davrods_*.deb "$here"/dist/noble/davrods-*.deb "$here/images/$img/dist/" ;;
  esac
  DOCKER_BUILDKIT=1 docker build "${secret[@]}" \
    --label org.opencontainers.image.version="$tag" \
    --label org.opencontainers.image.revision="$(git -C "$here" rev-parse HEAD 2>/dev/null || echo unknown)" \
    --label org.opencontainers.image.licenses=GPL-3.0-only \
    ${YODA_IMAGE_SOURCE:+--label org.opencontainers.image.source="$YODA_IMAGE_SOURCE"} \
    -t "${reg}yoda-$img:$tag" "$here/images/$img"
done
echo "built ${reg}yoda-provider:$tag ${reg}yoda-portal:$tag ${reg}yoda-davrods:$tag"
