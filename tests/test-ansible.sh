#!/usr/bin/env bash
# The VM flavor end to end: the yoda.deploy collection installs Yoda on a clean systemd host
# (Ubuntu 24.04 or Rocky 9) from a signed repository tree, including PostgreSQL, the iRODS
# provider, the portal and DavRODS. Then: health checks, WebDAV, and a second run that must
# change nothing.
#   tests/test-ansible.sh <noble|el9> <repo-dir>     (repo-dir from build/make-repo.sh)
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:?usage: test-ansible.sh <noble|el9> <repo-dir>}"
REPO="$(cd "${2:?usage: test-ansible.sh <noble|el9> <repo-dir>}" && pwd)"
DOCKER="${DOCKER:-docker}"
NAME="yoda-ansible-$TARGET"
case "$TARGET" in
  noble) BASE=ubuntu:24.04 ;;
  el9)   BASE=rockylinux/rockylinux:9 ;;
  *) echo "unknown target $TARGET"; exit 2 ;;
esac
SECRET=(); CA=()
if [ -n "${BUILD_CA_BUNDLE:-}" ]; then SECRET=(--secret "id=extra_ca,src=$BUILD_CA_BUNDLE"); CA=(-v "$BUILD_CA_BUNDLE:/build/ca.crt:ro"); fi
DOCKER_BUILDKIT=1 $DOCKER build -q "${SECRET[@]}" --build-arg BASE="$BASE" -t "$NAME" -f "$HERE/tests/ansible/Dockerfile" "$HERE/tests/ansible" >/dev/null
$DOCKER rm -f "$NAME" >/dev/null 2>&1 || true
trap '[ -n "${KEEP:-}" ] || $DOCKER rm -f "$NAME" >/dev/null 2>&1' EXIT
$DOCKER run -d --name "$NAME" --hostname provider.yoda.test --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw \
  --tmpfs /run:exec --tmpfs /run/lock "${CA[@]}" -v "$REPO:/srv/repo:ro" \
  -v "$HERE/ansible:/collections/ansible_collections/yoda/deploy:ro" -v "$HERE/tests/ansible:/test:ro" \
  "$NAME" >/dev/null
$DOCKER exec "$NAME" bash /test/inside.sh
