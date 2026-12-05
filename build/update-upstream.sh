#!/usr/bin/env bash
# Show or bump the upstream Yoda release this repository packages.
#   build/update-upstream.sh            # list the newest upstream tags next to the pinned ones
#   build/update-upstream.sh v2.1.5     # pin ruleset, portal and Ansible refs to that tag, reset release to 1
#                                       # (and yoda-moai, when it has that tag: it is not tagged every release)
# Upstream is YODA_UPSTREAM in versions.env (UtrechtUniversity by default, a fork works too).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
source "$HERE/versions.env"
UP="${YODA_UPSTREAM:-https://github.com/UtrechtUniversity}"
latest() { git ls-remote --tags --refs "$UP/$1.git" 'v*' | awk -F/ '{print $3}' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1; }
if [ $# -eq 0 ]; then
  printf '%-14s %-10s %s\n' repo pinned latest
  printf '%-14s %-10s %s\n' yoda-ruleset "$YODA_RULESET_REF" "$(latest yoda-ruleset)"
  printf '%-14s %-10s %s\n' yoda-portal "$YODA_PORTAL_REF" "$(latest yoda-portal)"
  printf '%-14s %-10s %s\n' yoda "$YODA_ANSIBLE_REF" "$(latest yoda)"
  printf '%-14s %-10s %s\n' yoda-moai "$YODA_MOAI_REF" "$(latest yoda-moai)"
  exit 0
fi
TAG="$1"
for r in yoda-ruleset yoda-portal yoda; do
  git ls-remote --exit-code --tags "$UP/$r.git" "refs/tags/$TAG" >/dev/null || { echo "$r has no tag $TAG" >&2; exit 1; }
done
sed -i -e "s/^YODA_VERSION=.*/YODA_VERSION=${TAG#v}/" -e "s/^YODA_PKG_RELEASE=.*/YODA_PKG_RELEASE=1/" \
  -e "s/^YODA_RULESET_REF=.*/YODA_RULESET_REF=$TAG/" -e "s/^YODA_PORTAL_REF=.*/YODA_PORTAL_REF=$TAG/" \
  -e "s/^YODA_ANSIBLE_REF=.*/YODA_ANSIBLE_REF=$TAG/" "$HERE/versions.env"
if git ls-remote --exit-code --tags "$UP/yoda-moai.git" "refs/tags/$TAG" >/dev/null; then
  sed -i "s/^YODA_MOAI_REF=.*/YODA_MOAI_REF=$TAG/" "$HERE/versions.env"
else
  echo "yoda-moai has no tag $TAG: keeping $YODA_MOAI_REF (OAI-PMH server of the public host)"
fi
sed -i "s/^version: .*/version: ${TAG#v}/" "$HERE/deploy/ansible/galaxy.yml"
sed -i -E "s/(YODA_VERSION:-)[0-9.]+/\1${TAG#v}/" "$HERE/deploy/quickstart/compose.yml" "$HERE/deploy/quickstart/yoda"
echo "pinned $TAG. Check the iRODS and plugin versions in versions.env against the upstream release notes, then run the tests."
