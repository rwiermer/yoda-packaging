# yoda-packaging

The core of [Yoda](https://github.com/UtrechtUniversity/yoda) (ruleset, portal and a
`yoda-admin` tool) as deb/rpm packages and container images, plus a quickstart reference
deployment. Upstream Yoda is pulled in at the release pinned in `versions.env` and packaged
unchanged ("stock Yoda" on stock iRODS 5); nothing here forks the Yoda code.

This repository runs next to the upstream Ansible playbook for now. It may later replace
the deployment part of the main Yoda repository.

Status: prototype, packaging Yoda v2.1.4 on iRODS 5.0.2. Design: [Yoda as packages and containers](https://claude.ai/artifact/AnnBNM8GnGLmZRQvrU4x4E).

| Path | What it is |
|---|---|
| `versions.env` | Pinned upstream refs (ruleset, portal, Ansible) and iRODS/plugin versions |
| `yoda-admin/` | `yoda-admin` CLI: config (`/etc/yoda/yoda.yml` + `yoda.d/` + `YODA__SECTION__KEY`), secrets, zone migrations, jobs, checks |
| `pkg/`, `nfpm/` | Package scripts, systemd units and nFPM specs for `yoda-admin`, `yoda-ruleset`, `yoda-portal` |
| `build/` | `build-packages.sh noble|el9` (packages into `dist/`, RPMs signed with `YODA_SIGNING_KEY`), `make-repo.sh` (signed apt and dnf repository), `build-images.sh`, `update-upstream.sh` (show or pin the upstream Yoda release) |
| `images/` | `yoda-provider` (iRODS 5 + ruleset; also the `jobs` role) and `yoda-portal` (non-root, mod_wsgi-express) |
| `quickstart/` | All-in-one Compose stack: PostgreSQL, provider, jobs, portal, Caddy TLS edge |
| `tests/` | `test-packages.sh noble|el9`, `test-repo.sh <repo>`, `test-quickstart.sh`; unit tests in `yoda-admin/tests` |
| `.github/workflows/` | `build.yml` (every push and PR), `release.yml` (tags), `upstream.yml` (daily upstream watch) |

## Quick start

```sh
build/build-packages.sh noble          # needs docker and nfpm
build/build-images.sh
cd quickstart && ./yoda init && ./yoda up
# https://localhost  (user rods, password in config/secrets/irods_admin_password)
```

Behind a TLS-intercepting proxy set `BUILD_CA_BUNDLE=/path/ca.crt` for both build scripts.

## Installing from the package repository

Replace `REPO` with where the `gh-pages` branch is served (see [docs/releasing.md](docs/releasing.md)).
The component is the release channel (`2.1`), so upgrades stay within patch releases.

Ubuntu 24.04:

```sh
curl -fsSL REPO/yoda-packaging.asc | sudo gpg --dearmor -o /usr/share/keyrings/yoda.gpg
sudo tee /etc/apt/sources.list.d/yoda.sources <<SRC
Types: deb
URIs: REPO/apt
Suites: noble
Components: 2.1
Signed-By: /usr/share/keyrings/yoda.gpg
SRC
sudo apt update && sudo apt install yoda-ruleset yoda-portal
```

Rocky/Alma/RHEL 9:

```sh
sudo tee /etc/yum.repos.d/yoda.repo <<REPO
[yoda]
name=Yoda 2.1
baseurl=REPO/rpm/2.1/el9/\$basearch
gpgcheck=1
repo_gpgcheck=1
gpgkey=REPO/yoda-packaging.asc
REPO
sudo dnf install yoda-ruleset yoda-portal
```

Images: `ghcr.io/rwiermer/yoda-provider:2.1` and `ghcr.io/rwiermer/yoda-portal:2.1`, signed with
cosign; verification steps are in [docs/releasing.md](docs/releasing.md).

## Day-2 commands

```sh
yoda-admin config validate|render|show|import-ansible
yoda-admin zone status|upgrade [--dry-run]
yoda-admin jobs list|run <job>
yoda-admin check [--zone --http --json]
```

In the quickstart, prefix them with `./yoda admin`.

## Following upstream releases

```sh
build/update-upstream.sh           # pinned vs newest upstream tags
build/update-upstream.sh v2.1.5    # pin a new release, then build and run the tests
```

Set `YODA_UPSTREAM` in `versions.env` to build from a fork. A daily workflow opens a pull request
when upstream tags a new release. CI runs the unit tests, builds and tests the packages for Ubuntu
24.04 and Rocky 9, builds a signed repository and installs from it, and runs the quickstart
end-to-end test on every push and pull request. Releasing: [docs/releasing.md](docs/releasing.md).

## License

GPL-3.0, the same as Yoda. See [LICENSE](LICENSE).
