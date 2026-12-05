# Architecture

yoda-packaging turns upstream Yoda into packages and container images, and runs them in two
reference deployments. It is built from one rule: **every setting has one source,
`/etc/yoda`, and one tool, `yoda-admin`, turns it into what the software reads.** The packages,
the images, the quickstart and the Ansible collection all follow it, so they behave the same.

## From sources to a running Yoda

```
 upstream Yoda (pinned in versions.env)      this repository
 ruleset, portal, moai, DavRODS package      components/
            │                                 yoda-admin/  plugins/  packages/<name>/
            └──────────────┬──────────────────────┘
                           ▼
              build/build-packages.sh noble|el9       one clean container per distro, nFPM
                           ▼
              deb/rpm packages (dist/)  ──►  build/make-repo.sh  ──►  signed apt/dnf repository
                           │                                                │
                           ▼                                                ▼
              build/build-images.sh                              deploy/ansible (yoda.deploy)
              components/images/<name>/                          installs the packages on VMs
              (images install the same packages)
                           ▼
              deploy/quickstart (./yoda, Compose)
```

- **Packages are the unit of delivery.** The images install the same `.deb` files a VM gets,
  never code from git, so a fix lands in both flavors at once.
- **Upstream code is packaged unchanged.** `versions.env` pins the refs; `build/update-upstream.sh`
  moves them, and a daily workflow opens a pull request when upstream tags a release.
- **`yoda-admin` is in every package and image.** Everything that would otherwise be scripted
  separately for containers and VMs lives there: rendering configuration, secrets, the iRODS
  setup (`provider setup`), zone migrations (`zone upgrade`), jobs, plugins and checks.

## Configuration flow

```
 /etc/yoda/yoda.yml + yoda.d/*.yml      ─┐
 /etc/yoda/secrets/<name>                ├─► yoda-admin config render ─► /etc/yoda/generated/…,
 /etc/yoda/tls/, themes/, plugins/      ─┘                              /etc/irods/server_config.json (Yoda's parts), PAM
```

Who writes `/etc/yoda`:

| Deployment | Source of `/etc/yoda` | Applies it |
|---|---|---|
| Quickstart | `deploy/quickstart/config/`, mounted into every container; `./yoda init` creates it | each container renders at start; `./yoda up` restarts on a change |
| Ansible | the inventory (`yoda_config`, `yoda_config_dropins`, `yoda_secrets`, `yoda_tls`) | the roles call `yoda-admin`; `--check` reports drift |
| Packages by hand | you | `yoda-admin config render`, then restart the services |

The full table of settings, and what is generated from them: [configuration.md](configuration.md).

## What runs where

| Service | Package | Image | Ansible role |
|---|---|---|---|
| iRODS provider, Yoda ruleset, PAM stack | `yoda-ruleset`, `yoda-pam` | `yoda-provider` | `provider` (+ `database` for a local PostgreSQL) |
| Scheduled jobs | `yoda-ruleset` (`yoda-jobs.service`) | `yoda-provider` with `YODA_ROLE=jobs` | `provider` |
| Portal | `yoda-portal` | `yoda-portal` | `portal` |
| WebDAV | `yoda-davrods` (+ upstream `davrods`) | `yoda-davrods` | `davrods` |
| Public host: landing pages, OAI-PMH, SSH inbox | `yoda-public` | `yoda-public` (roles web, harvest, inbox) | `public`, `publication_keys` |
| Configuration, secrets, setup, checks | `yoda-admin` | in all images | `config` |

TLS termination and bot protection are not part of Yoda here: put your own proxy in front. The
quickstart's Caddy and Anubis configuration (`deploy/quickstart/Caddyfile`, `anubis/`) is the
reference.

## Where to change what

| You want to | Change |
|---|---|
| Configure a site | `/etc/yoda` only ([configuration.md](configuration.md)); never this repository |
| Add a portal theme | `/etc/yoda/themes/` ([portal-themes.md](portal-themes.md)) |
| Add an iRODS plugin | `irods.plugins` in `yoda.yml`, and a catalog entry in `/etc/yoda/plugins/` for one of your own ([plugins.md](plugins.md)) |
| Fix or extend how Yoda is configured or set up | `components/yoda-admin/` (unit tests in its `tests/`) |
| Change what a package installs | `components/packages/<name>/` |
| Change an image | `components/images/<name>/`; keep logic in `yoda-admin` so VMs get it too |
| Move to a new upstream release | `build/update-upstream.sh vX.Y.Z` ([releasing.md](releasing.md)) |

Day-to-day development with live reload: [development.md](development.md).
