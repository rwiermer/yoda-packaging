#!/usr/bin/env bash
# Build an iRODS plugin from source as a deb or rpm, against the iRODS release Yoda pins
# (IRODS_VERSION in versions.env), in a clean container of the target distro.
#
#   build/build-plugin.sh [--deps "pkg ..."] <git-url> <ref> noble|el9 [outdir]
#
#   --deps   build dependencies beyond irods-dev and irods-server: the irods-externals-* packages
#            the plugin's CMakeLists.txt names (IRODS_MACRO_CHECK_DEPENDENCY_SET_FULLPATH...),
#            e.g. --deps irods-externals-qpid-proton0.36.0-3
#   outdir   default dist/<target>; the packages are named as the plugin's CMake packaging names
#            them. build/make-repo.sh then publishes them in the Yoda repository with the rest.
#
# Then describe the plugin in a catalog entry (components/plugins/<name>.yml, or /etc/yoda/plugins on a
# site) and enable it in yoda.yml: docs/plugins.md. Rebuild for every iRODS upgrade: a plugin
# depends on one exact irods-runtime.
# BUILD_CA_BUNDLE=/path/ca.crt adds an extra CA for downloads during the build only.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEPS=
if [ "${1:-}" = --deps ]; then DEPS="${2:?--deps needs package names}"; shift 2; fi
URL="${1:?usage: build-plugin.sh [--deps PKGS] <git-url> <ref> noble|el9 [outdir]}"
REF="${2:?git ref (tag, branch or commit)}"
TARGET="${3:?target: noble or el9}"
OUT="${4:-$HERE/dist/$TARGET}"
. "$HERE/versions.env"
DOCKER="${DOCKER:-docker}"
case "$TARGET" in
  noble) IMAGE=ubuntu:24.04 ;;
  el9)   IMAGE=rockylinux/rockylinux:9 ;;
  *) echo "unknown target $TARGET" >&2; exit 2 ;;
esac
SRC="$(mktemp -d)"; trap 'rm -rf "$SRC"' EXIT
git -c advice.detachedHead=false clone -q "$URL" "$SRC/src"
git -C "$SRC/src" checkout -q "$REF"
mkdir -p "$OUT"
CA=(); [ -z "${BUILD_CA_BUNDLE:-}" ] || CA=(-v "$BUILD_CA_BUNDLE:/build/ca.crt:ro")

$DOCKER run --rm -e TARGET="$TARGET" -e IRODS_VERSION="$IRODS_VERSION" -e DEPS="$DEPS" -e HOST_UID="$(id -u)" \
  ${CA[@]+"${CA[@]}"} -v "$SRC/src:/build/src:ro" -v "$OUT:/build/out" "$IMAGE" bash -euo pipefail -c '
  V="$IRODS_VERSION"
  if [ "$TARGET" = noble ]; then
    export DEBIAN_FRONTEND=noninteractive
    [ ! -f /build/ca.crt ] || { cp /build/ca.crt /usr/local/share/ca-certificates/build.crt; APTCA=(-o Acquire::https::CAInfo=/build/ca.crt); }
    apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates wget gnupg >/dev/null
    wget -q ${APTCA:+--ca-certificate=/build/ca.crt} -O /etc/apt/trusted.gpg.d/irods.asc https://packages.irods.org/irods-signing-key.asc
    echo "deb [arch=amd64] https://packages.irods.org/apt/ noble main" > /etc/apt/sources.list.d/irods.list
    apt-get ${APTCA[@]+"${APTCA[@]}"} update -qq
    apt-get ${APTCA[@]+"${APTCA[@]}"} install -y -qq --no-install-recommends cmake ninja-build dpkg-dev file \
      "irods-dev=$V-0~noble" "irods-runtime=$V-0~noble" "irods-server=$V-0~noble" $DEPS >/dev/null
  else
    [ ! -f /build/ca.crt ] || { cp /build/ca.crt /etc/pki/ca-trust/source/anchors/build.crt; update-ca-trust; }
    dnf -q -y install epel-release dnf-plugins-core >/dev/null && dnf config-manager --set-enabled crb
    rpm --import https://packages.irods.org/irods-signing-key.asc
    printf "[renci-irods]\nname=iRODS\nbaseurl=https://packages.irods.org/yum/pool/el9/x86_64\ngpgcheck=1\ngpgkey=https://packages.irods.org/irods-signing-key.asc\n" \
      > /etc/yum.repos.d/renci-irods.repo
    dnf -q -y install cmake ninja-build rpm-build gcc-c++ file \
      "irods-devel-$V-0.el9" "irods-runtime-$V-0.el9" "irods-server-$V-0.el9" $DEPS >/dev/null
  fi
  mkdir -p /tmp/b && cd /tmp/b
  cmake -G Ninja -DCMAKE_BUILD_TYPE=Release /build/src >/tmp/cmake.log || { tail -40 /tmp/cmake.log; exit 1; }
  ninja package >/tmp/ninja.log || { tail -60 /tmp/ninja.log; exit 1; }
  cp -v ./*.deb ./*.rpm /build/out/ 2>/dev/null || true
  chown "$HOST_UID" /build/out/* || true
  compgen -G "./*.deb" >/dev/null || compgen -G "./*.rpm" >/dev/null \
    || { echo "the build made no package (does the plugin use the iRODS CPack packaging?)"; exit 1; }'
echo "built into $OUT (iRODS $IRODS_VERSION)"
