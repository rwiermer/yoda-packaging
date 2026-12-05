#!/usr/bin/env bash
# The VM flavor end to end: the yoda.deploy collection installs Yoda on a clean systemd host
# (Ubuntu 24.04 or Rocky 9) from a signed repository tree, including PostgreSQL, the iRODS
# provider, the portal and DavRODS. Then: health checks, WebDAV, and a second run that must
# change nothing.
#   tests/test-ansible.sh <noble|el9> <repo-dir> [next-repo-dir]   (from build/make-repo.sh)
# With next-repo-dir (the repository plus the next package release, see YODA_NEXT_RELEASE in
# build/inside.sh) the test also updates the installed host to that release.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:?usage: test-ansible.sh <noble|el9> <repo-dir>}"
REPO="$(cd "${2:?usage: test-ansible.sh <noble|el9> <repo-dir> [next-repo-dir]}" && pwd)"
NEXT=()
if [ -n "${3:-}" ]; then
  # apt's file: method takes an index with the same mtime as the cached one for unchanged. CI
  # downloads both repositories in the same second, so give the next one newer timestamps, as a
  # web server would (Last-Modified).
  find "$3" -type f -exec touch -d "+1 minute" {} +
  NEXT=(-v "$(cd "$3" && pwd):/srv/repo-next:ro")
fi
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
$DOCKER run -d --name "$NAME" --hostname provider.yoda.test --add-host public.yoda.test:127.0.0.1 --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw \
  --tmpfs /run:exec --tmpfs /run/lock "${CA[@]}" -v "$REPO:/srv/repo-current:ro" "${NEXT[@]}" \
  -v "$HERE/deploy/ansible:/collections/ansible_collections/yoda/deploy:ro" -v "$HERE/tests/ansible:/test:ro" \
  "$NAME" >/dev/null
$DOCKER exec "$NAME" bash /test/inside.sh
