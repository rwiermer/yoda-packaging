# yoda-packaging

The core of [Yoda](https://github.com/UtrechtUniversity/yoda) (ruleset, portal, DavRODS
configuration, the provider's PAM stack, the public host for data publication and a `yoda-admin` tool) as deb/rpm packages and container
images, an Ansible collection for VMs, and a quickstart reference deployment. Upstream Yoda is pulled in at the release pinned in `versions.env` and packaged
unchanged ("stock Yoda" on stock iRODS 5); nothing here forks the Yoda code.

This repository runs next to the upstream Ansible playbook for now. It may later replace
the deployment part of the main Yoda repository.

> **Unofficial prototype.** This repository is not an official part of Yoda and is not supported
> by the Yoda development team at Utrecht University. It is a prototype: interfaces, packages and
> configuration may still change without notice. For a supported Yoda, use the upstream
> [Yoda](https://github.com/UtrechtUniversity/yoda) repository and its Ansible playbook.

Status: prototype, packaging Yoda v2.1.4 on iRODS 5.0.2. Design: [Yoda as packages and containers](https://claude.ai/artifact/AnnBNM8GnGLmZRQvrU4x4E).

## Start here

Pick the way you run Yoda; each guide starts from a fresh host. The [user manual](docs/README.md)
has all chapters in reading order.

| You want to | Use | Guide |
|---|---|---|
| Try Yoda, demo it, or develop the ruleset, portal or a theme | the quickstart: `deploy/quickstart/yoda` on one Docker host | [docs/quickstart.md](docs/quickstart.md), then [docs/development.md](docs/development.md) |
| Run Yoda on VMs | the Ansible collection `yoda.deploy` (installs the packages) | [docs/ansible.md](docs/ansible.md), then [docs/production.md](docs/production.md) |
| Install the packages yourself, or move from the Yoda playbook | the deb/rpm repository | [docs/packages.md](docs/packages.md), [docs/migrating.md](docs/migrating.md) |
| Run the images on your own container platform | the images from `ghcr.io/rwiermer` | [docs/images.md](docs/images.md) |

What you adapt is the same in all three: `/etc/yoda` (the quickstart's `config/`). Everything else
is generated from it or ships in the packages and images, so you do not edit or fork this repository
for a site.

| To change | Edit | Guide |
|---|---|---|
| Any Yoda setting (zone, URLs, features, portal, DavRODS, publication) | `yoda.yml` and drop-ins in `yoda.d/` | [docs/configuration.md](docs/configuration.md) |
| Passwords and keys | `secrets/` (`yoda-admin secrets set`) | [docs/configuration.md](docs/configuration.md) |
| The portal's look | a theme in `themes/` | [docs/portal-themes.md](docs/portal-themes.md) |
| iRODS plugins (audit log, your own) | `irods.plugins` in `yoda.yml`; site entries in `plugins/` | [docs/plugins.md](docs/plugins.md) |
| TLS, bot protection | your own proxy; `deploy/quickstart/Caddyfile` and `anubis/` are the reference | [docs/production.md](docs/production.md#tls-proxy) |
| Host hardening (firewall, sysctl, iRODS hold) | Ansible variables, or the opt-in role `yoda.deploy.hardening` | [docs/hardening.md](docs/hardening.md) |

## Repository layout

Upstream Yoda sources (pinned in `versions.env`) and `components/` are built into packages, the
images are built from those packages, and `deploy/` runs them. How the parts fit together and
where configuration flows: [docs/architecture.md](docs/architecture.md).

| Path | What it is |
|---|---|
| `deploy/quickstart/` | **Start here to try Yoda.** All-in-one Compose stack and its `./yoda` CLI: PostgreSQL, provider, jobs, portal, DavRODS, Caddy TLS edge, Anubis, publication (public host, DataCite mock); `--oidc` adds a Keycloak test IdP |
| `deploy/ansible/` | **Start here for VMs.** Collection `yoda.deploy`: repository, config, database, provider, portal, davrods, public, publication_keys roles; `single_host` and `multi_host` playbooks |
| `components/yoda-admin/` | `yoda-admin` CLI, in every package and image: config (`/etc/yoda/yoda.yml` + `yoda.d/`; where each setting lives: [docs/configuration.md](docs/configuration.md)), secrets, iRODS setup, zone migrations, jobs, checks, plugins |
| `components/plugins/` | The iRODS plugin catalog (audit plugin, Yoda's microservices), shipped in `yoda-admin`: packages pinned per iRODS release ([docs/plugins.md](docs/plugins.md)) |
| `components/packages/<name>/` | One directory per package (`admin`, `ruleset`, `portal`, `davrods`, `pam`, `public`): its nFPM spec (`nfpm.yaml`), maintainer scripts and systemd units |
| `components/images/<name>/` | `provider` (iRODS 5 + ruleset + PAM stack; also the `jobs` role), `portal` (non-root, mod_wsgi-express), `davrods` (non-root, read-only), `public` (roles web, harvest, inbox; non-root), `datacite-mock` (tests and the quickstart only) |
| `versions.env` | Pinned upstream refs (ruleset, portal, Ansible, moai, the DataCite mock), iRODS and plugin versions, the image list |
| `build/` | `build-packages.sh noble|el9` (packages into `dist/`, RPMs signed with `YODA_SIGNING_KEY`), `make-repo.sh` (signed apt and dnf repository), `build-images.sh [--plugins ...]`, `scan-images.sh [--gate]`, `update-upstream.sh` (show or pin the upstream Yoda release), `build-plugin.sh` (an iRODS plugin from source), `plugin-builds.py` (catalog builds for an iRODS release) |
| `tests/` | `test-packages.sh noble|el9`, `test-repo.sh <repo>`, `test-quickstart.sh [--oidc] [--datacite-test] [--plugin NAME]`, `test-ansible.sh noble|el9 <repo> [next-repo]` (install, drift check and repair, update); unit tests in `components/yoda-admin/tests` |
| `docs/` | The [user manual](docs/README.md): [architecture.md](docs/architecture.md), [quickstart.md](docs/quickstart.md) (from a fresh host, prerequisites included), [configuration.md](docs/configuration.md), [development.md](docs/development.md) (edit, debug and test with live reload), [portal-themes.md](docs/portal-themes.md), [plugins.md](docs/plugins.md), [releasing.md](docs/releasing.md), [migrating.md](docs/migrating.md) (from the Yoda playbook), [packages.md](docs/packages.md), [images.md](docs/images.md), [ansible.md](docs/ansible.md), [production.md](docs/production.md), [hardening.md](docs/hardening.md) |
| `.github/workflows/` | `build.yml` (every push and PR; nightly also a publication on DataCite's test system), `release.yml` (tags), `upstream.yml` (daily upstream watch) |

## Quick start

From a fresh Ubuntu 24.04 or Rocky/Alma/RHEL 9 host, including installing Docker and the other
prerequisites: [docs/quickstart.md](docs/quickstart.md). In short, from a checkout of `main`
(needs Docker with Buildx, git and curl):

```sh
build/build-packages.sh noble && build/build-images.sh   # the images of this checkout, about 10 minutes
cd deploy/quickstart
./yoda init                                    # --oidc: also a test IdP
./yoda up
./yoda demo                                    # optional: demo users, groups and sample data
```

`main` is usually ahead of the last release, and its `./yoda` needs images built from the same
sources. To skip the build, check out a release and use its published images instead:
`./yoda init --registry ghcr.io/rwiermer` ([docs/quickstart.md](docs/quickstart.md#the-released-images-no-build)).
`./yoda init` checks that the images match the checkout and says so when they do not.

`./yoda up` waits until the stack is healthy, then prints the URLs and how to sign in (`./yoda info`
prints it again): the portal at https://localhost as `rods`, with the password in
`config/secrets/irods_admin_password`.

Behind a TLS-intercepting proxy set `BUILD_CA_BUNDLE=/path/ca.crt` for both build scripts.

To work on the ruleset, the portal or `yoda-admin`, `./yoda dev up` runs the same stack with your
source trees mounted, so an edit is live without a rebuild: see [docs/development.md](docs/development.md).

## Installing from the package repository

The signed apt and dnf repositories, which packages go on which host, and a complete installation
by hand: [docs/packages.md](docs/packages.md). On VMs the Ansible collection does all of it:
[docs/ansible.md](docs/ansible.md) (release asset `yoda-deploy-<version>.tar.gz`). The images
(`ghcr.io/rwiermer/yoda-provider`, `yoda-portal`, `yoda-davrods`, `yoda-public`, signed with
cosign) outside the quickstart: [docs/images.md](docs/images.md).

## Day-2 commands

```sh
yoda-admin config validate|render|show|import-ansible
yoda-admin zone status|upgrade [--dry-run]
yoda-admin jobs list|run <job>
yoda-admin check [--zone --http --publication --json]
yoda-admin plugins list|show|packages|install|verify
yoda-admin publication pubkey|hostkey     # the SSH keys to pin between provider and public host
yoda-admin public harvest                 # read new metadata into OAI-PMH now (the timer does it every minute)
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
end-to-end tests (default and OIDC) and the Ansible collection on clean Ubuntu 24.04 and Rocky 9
hosts (install, an idempotent rerun, a drift check and repair, and an update to the next package
release) on every push and pull request. Releasing: [docs/releasing.md](docs/releasing.md).

## License

GPL-3.0, the same as Yoda. See [LICENSE](LICENSE).
