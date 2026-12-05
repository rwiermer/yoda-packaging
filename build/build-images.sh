#!/bin/bash
# Build the yoda-provider, yoda-portal, yoda-davrods and yoda-public images from the noble packages in
# dist/noble, and the test-only yoda-datacite-mock from UtrechtUniversity/yoda-web-mock (YODA_WEB_MOCK_REF).
# Usage: build/build-images.sh [--plugins name,...] [registry-prefix]   (e.g. ghcr.io/example/)
#   --plugins: iRODS plugins from the catalog (components/plugins/*.yml) in the provider image as well; that
#   image is then tagged <version>-<plugins> so it is never taken for the release image. To add
#   plugins to a released image instead, see docs/plugins.md (site image).
# BUILD_CA_BUNDLE=/path/ca.crt adds an extra CA for downloads during the build only.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/versions.env"
plugins=
if [ "${1:-}" = --plugins ]; then plugins="${2:?--plugins needs catalog names, e.g. audit-amqp}"; shift 2; fi
for p in ${plugins//,/ }; do
  [ -f "$here/components/plugins/$p.yml" ] || { echo "no plugin $p in components/plugins/ (the catalog)"; exit 2; }
done
reg="${1:-}"
tag="${YODA_VERSION}"
secret=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then secret=(--secret "id=extra_ca,src=$BUILD_CA_BUNDLE"); fi
for img in provider portal davrods public; do
  rm -rf "$here/components/images/$img/dist" && mkdir -p "$here/components/images/$img/dist"
  cp "$here"/dist/noble/yoda-admin_*.deb "$here/components/images/$img/dist/"
  case $img in
    provider) cp "$here"/dist/noble/yoda-ruleset_*.deb "$here"/dist/noble/yoda-pam_*.deb "$here/components/images/$img/dist/" ;;
    portal)   cp "$here"/dist/noble/yoda-portal_*.deb "$here/components/images/$img/dist/" ;;
    davrods)  cp "$here"/dist/noble/yoda-davrods_*.deb "$here"/dist/noble/davrods-*.deb "$here/components/images/$img/dist/" ;;
    public)   cp "$here"/dist/noble/yoda-public_*.deb "$here/components/images/$img/dist/" ;;
  esac
  t="$tag"; args=()
  if [ "$img" = provider ] && [ -n "$plugins" ]; then t="$tag-${plugins//,/-}"; args=(--build-arg "IRODS_PLUGINS=${plugins//,/ }"); fi
  DOCKER_BUILDKIT=1 docker build "${secret[@]}" ${args[@]+"${args[@]}"} \
    --label org.opencontainers.image.version="$tag" \
    --label org.opencontainers.image.revision="$(git -C "$here" rev-parse HEAD 2>/dev/null || echo unknown)" \
    --label org.opencontainers.image.licenses=GPL-3.0-only \
    ${YODA_IMAGE_SOURCE:+--label org.opencontainers.image.source="$YODA_IMAGE_SOURCE"} \
    -t "${reg}yoda-$img:$t" "$here/components/images/$img"
done

# The DataCite mock (tests and the quickstart only), from yoda-web-mock at its pinned commit.
mock="$here/components/images/datacite-mock/src"
if [ ! -d "$mock/.git" ]; then rm -rf "$mock"; git clone -q "${YODA_UPSTREAM:-https://github.com/UtrechtUniversity}/yoda-web-mock.git" "$mock"; fi
git -C "$mock" fetch -q origin "$YODA_WEB_MOCK_REF" 2>/dev/null || git -C "$mock" fetch -q origin
git -C "$mock" checkout -q "$YODA_WEB_MOCK_REF"
DOCKER_BUILDKIT=1 docker build "${secret[@]}" \
  --label org.opencontainers.image.revision="$YODA_WEB_MOCK_REF" \
  --label org.opencontainers.image.licenses=GPL-3.0-only \
  -t "${reg}yoda-datacite-mock:$tag" "$here/components/images/datacite-mock"
echo "built ${reg}yoda-provider:$tag${plugins:+-${plugins//,/-}} ${reg}yoda-portal:$tag ${reg}yoda-davrods:$tag ${reg}yoda-public:$tag ${reg}yoda-datacite-mock:$tag"
