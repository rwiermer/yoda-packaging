# Releasing and publishing

## One-time setup

1. **Signing key.** Create an OpenPGP key used only for this repository, on a trusted machine:

   ```sh
   gpg --quick-gen-key "Yoda packaging <you@example.org>" rsa4096 sign 3y
   gpg --armor --export-secret-keys <fingerprint> > yoda-signing.key   # keep offline as backup
   ```

   Add it as repository secrets (Settings > Secrets and variables > Actions):
   `YODA_SIGNING_KEY` (the armored private key) and `YODA_SIGNING_PASSPHRASE`. Then delete
   `yoda-signing.key` from disk. The public key is published with the repository
   (`yoda-packaging.asc`).

2. **Package repository hosting.** The release workflow commits the apt and dnf tree to the
   `gh-pages` branch. Serve it with GitHub Pages (Settings > Pages > branch `gh-pages`; private
   repositories need a paid plan) or sync the branch to any static web server.

3. **Upstream watch.** Allow GitHub Actions to create pull requests (Settings > Actions >
   General). Without it the daily watch opens an issue instead.

4. **Images** go to `ghcr.io/<owner>/yoda-provider`, `ghcr.io/<owner>/yoda-portal` and `ghcr.io/<owner>/yoda-davrods`. Set the
   package visibility in GitHub > Packages when you want them public.

## A release

1. A new upstream Yoda tag opens the pull request "Pin upstream Yoda vX.Y.Z" (or bump
   `YODA_PKG_RELEASE` in `versions.env` for a packaging-only fix or a rebuild for a CVE).
2. CI on that pull request builds, signs with a throwaway key, tests the packages on Ubuntu
   24.04 and Rocky 9, builds a repository and installs from it, and runs the quickstart.
   A new iRODS release (`IRODS_VERSION`) moves the plugin catalog in the same change:
   `build/plugin-builds.py <version> --pin` ([plugins.md](plugins.md#upgrading-irods)).
3. Merge, then tag: `git tag v2.1.4-1 && git push origin v2.1.4-1`. The tag must equal
   `v<YODA_VERSION>-<YODA_PKG_RELEASE>`.
4. The release workflow signs the RPMs, rebuilds the repositories with the new packages (older
   releases stay installable), pushes images tagged `2.1.4`, `2.1.4-1` and `2.1`, signs them with
   cosign (keyless, GitHub OIDC), attaches SPDX SBOM attestations (packages only, since the public
   Rekor log refuses entries above about 16 MB; the full SBOMs with every file are release assets), blocks on fixable critical
   vulnerabilities (Trivy; accepted exceptions go in `.trivyignore` with a reason and an end
   date) and creates a GitHub release with packages, SBOMs and checksums.

## Verifying

```sh
cosign verify ghcr.io/<owner>/yoda-portal:2.1.4 \
  --certificate-identity-regexp 'https://github.com/<owner>/yoda-packaging/.github/workflows/release.yml@.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
cosign verify-attestation --type spdxjson ...   # same flags, prints the SBOM
rpm -K yoda-admin-2.1.4-1.noarch.rpm            # after rpm --import yoda-packaging.asc
```
