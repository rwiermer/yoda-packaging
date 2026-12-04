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
| `build/` | `build-packages.sh noble|el9` (packages into `dist/`), `build-images.sh` (images from the noble packages), `update-upstream.sh` (show or pin the upstream Yoda release) |
| `images/` | `yoda-provider` (iRODS 5 + ruleset; also the `jobs` role) and `yoda-portal` (non-root, mod_wsgi-express) |
| `quickstart/` | All-in-one Compose stack: PostgreSQL, provider, jobs, portal, Caddy TLS edge |
| `tests/` | `test-packages.sh noble|el9`, `test-quickstart.sh` |

## Quick start

```sh
build/build-packages.sh noble          # needs docker and nfpm
build/build-images.sh
cd quickstart && ./yoda init && ./yoda up
# https://localhost  (user rods, password in config/secrets/irods_admin_password)
```

Behind a TLS-intercepting proxy set `BUILD_CA_BUNDLE=/path/ca.crt` for both build scripts.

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

Set `YODA_UPSTREAM` in `versions.env` to build from a fork. CI (`.github/workflows/build.yml`)
builds and tests the packages for Ubuntu 24.04 and Rocky 9, builds the images and runs the
quickstart end-to-end test on every push and pull request.

## License

GPL-3.0, the same as Yoda. See [LICENSE](LICENSE).
