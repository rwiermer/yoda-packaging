#!/usr/bin/env bash
# Runs inside a distro container for make-repo.sh. KIND=apt|rpm.
set -euo pipefail
if [ -f /build/ca.crt ]; then
  cp /build/ca.crt /tmp/extra-ca.crt; chmod 0644 /tmp/extra-ca.crt
  if [ "$KIND" = apt ]; then echo "Acquire::https::CAInfo \"/tmp/extra-ca.crt\";" > /etc/apt/apt.conf.d/99ca
  else echo "sslcacert=/tmp/extra-ca.crt" >> /etc/dnf/dnf.conf; fi
fi
export GNUPGHOME="$(mktemp -d)"
case "$KIND" in
  apt) apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends apt-utils gnupg >/dev/null ;;
  rpm) dnf install -y -q createrepo_c gnupg2 rpm-sign >/dev/null ;;
esac
gpg --batch --quiet --import /signing.key
FPR="$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^fpr:/{print $10; exit}')"
gpg_sign() {  # extra gpg args...
  if [ -n "${YODA_SIGNING_PASSPHRASE:-}" ]; then
    printf '%s' "$YODA_SIGNING_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 -u "$FPR" "$@"
  else
    gpg --batch --yes -u "$FPR" "$@"
  fi
}
gpg --batch --yes --armor --export "$FPR" > /repo/yoda-packaging.asc

if [ "$KIND" = apt ]; then
  A=/repo/apt
  mkdir -p "$A/pool/$CHANNEL" "$A/dists/noble/$CHANNEL/binary-amd64"
  for f in /dist/*/noble/*.deb; do if [ -e "$f" ]; then cp "$f" "$A/pool/$CHANNEL/"; fi; done
  cd "$A"
  apt-ftparchive packages "pool/$CHANNEL" > "dists/noble/$CHANNEL/binary-amd64/Packages"
  gzip -9nkf "dists/noble/$CHANNEL/binary-amd64/Packages"
  comps="$(cd dists/noble && ls -d */ | tr -d / | sort -V | tr '\n' ' ')"
  apt-ftparchive \
    -o APT::FTPArchive::Release::Origin=yoda-packaging \
    -o APT::FTPArchive::Release::Label="Yoda" \
    -o APT::FTPArchive::Release::Suite=noble \
    -o APT::FTPArchive::Release::Codename=noble \
    -o APT::FTPArchive::Release::Architectures=amd64 \
    -o "APT::FTPArchive::Release::Components=${comps% }" \
    -o APT::FTPArchive::Release::Description="Yoda core packages" \
    release dists/noble > /tmp/Release
  mv /tmp/Release dists/noble/Release
  gpg_sign --clearsign -o dists/noble/InRelease dists/noble/Release
  gpg_sign --armor --detach-sign -o dists/noble/Release.gpg dists/noble/Release
else
  R="/repo/rpm/$CHANNEL/el9/x86_64"
  mkdir -p "$R"
  for f in /dist/*/el9/*.rpm; do if [ -e "$f" ]; then cp "$f" "$R/"; fi; done
  # Refuse unsigned or wrongly signed RPMs: the repo promises gpgcheck=1.
  rpm --import /repo/yoda-packaging.asc
  # Mirrored upstream RPMs (DavRODS) are signed with the repository key here; anything else
  # that is not signed by it is refused.
  printf '%%_gpg_name %s\n%%__gpg /usr/bin/gpg\n' "$FPR" > ~/.rpmmacros
  if [ -n "${YODA_SIGNING_PASSPHRASE:-}" ]; then
    printf '%%_gpg_sign_cmd_extra_args --pinentry-mode loopback --passphrase-fd 3\n' >> ~/.rpmmacros
  fi
  for f in "$R"/*.rpm; do
    rpm -K "$f" | grep -q "digests signatures OK" && continue
    case "$(basename "$f")" in
      davrods-*)
        if [ -n "${YODA_SIGNING_PASSPHRASE:-}" ]; then
          rpmsign --addsign "$f" 3<<<"$YODA_SIGNING_PASSPHRASE" >/dev/null
        else
          rpmsign --addsign "$f" >/dev/null
        fi ;;
      *) echo "not signed by the repository key: $f" >&2; exit 1 ;;
    esac
    rpm -K "$f" | grep -q "digests signatures OK" || { echo "signing failed: $f" >&2; exit 1; }
  done
  createrepo_c -q --update "$R"
  gpg_sign --armor --detach-sign -o "$R/repodata/repomd.xml.asc" "$R/repodata/repomd.xml"
fi
chown -R "${HOST_UID:-0}" /repo
