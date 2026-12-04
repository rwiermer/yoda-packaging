#!/usr/bin/env bash
# Install the nfpm release binary pinned in versions.env, checksum-verified (Linux x86_64).
#   build/install-nfpm.sh [bindir]      (default ~/.local/bin; on GitHub Actions it is added to PATH)
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
source "$HERE/versions.env"
BIN="${1:-$HOME/.local/bin}"
tgz="nfpm_${NFPM_VERSION}_Linux_x86_64.tar.gz"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 3 -o "$tmp/$tgz" "https://github.com/goreleaser/nfpm/releases/download/v${NFPM_VERSION}/$tgz"
echo "$NFPM_LINUX_X86_64_SHA256  $tmp/$tgz" | sha256sum -c --quiet
mkdir -p "$BIN"
tar -xzf "$tmp/$tgz" -C "$tmp" nfpm
install -m 0755 "$tmp/nfpm" "$BIN/nfpm"
if [ -n "${GITHUB_PATH:-}" ]; then echo "$BIN" >> "$GITHUB_PATH"; fi
"$BIN/nfpm" --version | grep -i gitversion || true
