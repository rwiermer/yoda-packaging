#!/usr/bin/env bash
# Scan the built images with Trivy (from its image, pinned below; nothing installed on the host).
#   build/scan-images.sh [--gate] [registry-prefix]
# Without --gate: a report of fixable HIGH and CRITICAL findings in every image; never fails (CI).
# With --gate: fail on a fixable CRITICAL finding not accepted in .trivyignore, in the images a
# release publishes for production (the DataCite mock is for tests only). The release workflow.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
. "$here/versions.env"
TRIVY_IMAGE=aquasec/trivy:0.77.0
gate=; if [ "${1:-}" = --gate ]; then gate=1; shift; fi
reg="${1:-}"
# One vulnerability database download for all images; BUILD_CA_BUNDLE as in the build scripts.
mkdir -p "$here/.cache/trivy"
run=(docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$here/.cache/trivy:/root/.cache/trivy"
     -v "$here/.trivyignore:/.trivyignore:ro")
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then run+=(-v "$BUILD_CA_BUNDLE:/extra-ca.crt:ro" -e SSL_CERT_FILE=/extra-ca.crt); fi
run+=("$TRIVY_IMAGE" image --quiet --ignore-unfixed)
rc=0
for img in ${YODA_IMAGES//,/ }; do
  ref="${reg}yoda-$img:$YODA_VERSION"
  if [ -n "$gate" ]; then
    [ "$img" != datacite-mock ] || continue
    echo "== $ref (gate: fixable CRITICAL)"
    "${run[@]}" --severity CRITICAL --ignorefile /.trivyignore --exit-code 1 "$ref" || rc=1
  else
    echo "== $ref (report: fixable HIGH and CRITICAL)"
    "${run[@]}" --severity HIGH,CRITICAL --ignorefile /dev/null "$ref" || true
  fi
done
exit "$rc"
