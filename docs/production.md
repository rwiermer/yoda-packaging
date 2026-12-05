# Running Yoda in production

Recommendations for a production zone installed from the packages ([packages.md](packages.md)),
the Ansible collection ([ansible.md](ansible.md)) or the images ([images.md](images.md)). The
quickstart is not a production setup: it runs every component on one Docker host with test
certificates and generated secrets.

> **Read this first.** This packaging is an unofficial prototype, not supported by the Yoda
> development team. Running a production zone on it means your team supports it: test every
> release on a test zone, keep the upstream Yoda playbook as your fallback, and report problems
> here, not to the Yoda team.

## Topology

| Layout | Hosts | Status |
|---|---|---|
| One host | provider (iRODS, catalog database, jobs), portal, DavRODS and, with publication, the public host on one VM | tested in CI (`single_host`) |
| Separate public host | the provider VM as above, the public host (landing pages, OAI-PMH, SSH inbox) on its own VM, usually in a DMZ | tested in CI (`multi_host`) |
| External catalog database | either layout with the catalog on your PostgreSQL service (`yoda_local_database: false`) | works; the database is yours to run |
| Portal or DavRODS on other hosts | the packages install per host and read the same `yoda.yml` | possible, not tested |
| iRODS consumer (resource) servers | | not part of this packaging yet |

Recommended for most sites: the provider VM with a separate public host, and the catalog on the
provider unless you have a managed PostgreSQL service with backups. The public host is the only
part that must be reachable from the internet without login; keeping it separate means a
compromise of it does not reach iRODS or the catalog.

Sizing is the same as for an upstream Yoda of the same size: iRODS and PostgreSQL dominate, the
portal and DavRODS are light. Put the iRODS vault (`/var/lib/irods/Vault`, or your resources) on
its own file system.

## Several zones and environments

- One inventory (or one set of host variables) per environment: test, acceptance, production.
  Keep `yoda.yml` per zone in version control next to it, and the secrets in a vault per
  environment, never shared between test and production.
- Keep the differences in drop-ins (`yoda_config_dropins`), so `yoda.yml` stays readable and the
  diff between environments is small.
- Use the same `yoda_channel` and collection version in all environments, and move them in order:
  test first, production last. Updates within a channel are patch releases, but run them through
  test anyway; with `yoda_update: false` in production you decide when.
- Run the drift check (`--check --diff`) on a schedule, for example nightly from CI or AWX, and
  alert on `changed` > 0. Any change it reports was made outside the inventory.

## Security

### Network

| Port | Service | Open to |
|---|---|---|
| 1247/tcp | iRODS | iRODS clients (iCommands, Python clients); the portal and DavRODS hosts |
| 20000-20199/tcp | iRODS parallel transfers | the same clients |
| 443/tcp | your TLS proxy | users |
| 22/tcp (or `publication.public_ssh_port`) on the public host | the publication inbox | the provider only |
| 22/tcp elsewhere | administration | your management network |
| 5432/tcp | PostgreSQL | nothing, or only the provider with an external database |

Bind every HTTP service to localhost and put the TLS proxy on the same host. DavRODS
(`127.0.0.1:8081`, `:8082`) and the public host (`127.0.0.1:8083`) do so by default; the portal
listens on `0.0.0.0:8080` by default, so set `portal.listen: 127.0.0.1:8080` in production. If
the proxy runs on another host, bind to the internal address and set `trusted_proxies` in the
`portal`, `davrods` and `public` sections to the proxy's address, so forwarded client addresses
are trusted only from it.

### TLS proxy

TLS termination, HSTS and bot protection are the proxy's job; the services speak plain HTTP to
it. Any proxy works. The quickstart's `deploy/quickstart/Caddyfile` and `deploy/quickstart/anubis/`
are the worked example. What the proxy must do:

| Name (`urls`) | Forward to | Notes |
|---|---|---|
| `urls.portal` | `portal.listen`, through Anubis | timeouts of at least 10 minutes |
| `urls.davrods` | `davrods.listen` | no request size limit, no buffering, timeouts of hours (large uploads) |
| `urls.davrods_anonymous` (if set) | `davrods.anonymous_listen`, through Anubis | as above; read-only published data |
| `urls.public` | `public.listen` on the public host, through Anubis | landing pages and `/oai` |

And for all of them:

- TLS 1.2 or newer, certificates from your CA or ACME; HSTS (`max-age=31536000`).
- Send `X-Forwarded-Proto` and `X-Forwarded-For`; the portal builds its URLs from them.
- Hide the proxy's version (`ServerTokens Prod` or equivalent), disable `TRACE`.
- Anubis (or your own bot protection) in front of the portal, anonymous WebDAV and the landing
  pages: crawlers on these are the most common cause of load. Not in front of authenticated
  WebDAV, whose clients cannot solve challenges.

The provider's own TLS (iRODS on 1247) is separate: `provider.crt` and `provider.key` in
`/etc/yoda/tls`, from a CA your clients trust.

### Secrets

- Keep secrets in Ansible Vault (or your secret store) and set the important ones explicitly:
  `irods_admin_password`, `icat_db_password`, `irods_zone_key`, `irods_negotiation_key`,
  `publication_ssh_key`, `datacite_password`. A secret only generated on the host is lost with
  the host.
- Do not change the owner or mode of files in `/etc/yoda/secrets`; `yoda-admin secrets init` sets
  them so each service reads only its own.
- Secrets never go in `yoda.yml` or drop-ins, so `yoda.yml` can be in version control.
- Rotation: see [ansible.md](ansible.md#rotating-secrets).

### Publication

- Pin both SSH keys (the publication_keys role, or by hand as in
  [packages.md](packages.md#7-the-public-host-publication)); never rely on trust on first use.
- Allow the inbox port from the provider only. The inbox account has only a forced command.

### Packages and images

- Install only from the signed repository; the repository role checks its key.
- Hold iRODS at its version (the repository role pins it, `yoda_irods_hold`; for hand installs see
  [packages.md](packages.md#2-irods-pinned) and [hardening.md](hardening.md#hold-irods)). Leave OS
  security updates on.
- Images: deploy by full version tag or digest, never `latest`, and verify signatures with cosign
  ([quickstart.md](quickstart.md#verifying-the-images-optional)). Rebuild site images when a
  release or scan reports fixed vulnerabilities (`build/scan-images.sh`).

## Hardening

What the packages already do:

- Every Yoda service runs as its own unprivileged user under a systemd unit with sandboxing
  (`NoNewPrivileges`, `ProtectSystem`, `PrivateTmp`, `UMask=0027` and more); the images run non-root with a
  read-only root file system, no capabilities and `no-new-privileges`.
- Generated configuration and secrets are owned and readable per service.

What stays with your OS baseline, because it is host policy that sites usually enforce with
their own tooling (CIS benchmarks, a central baseline):

- kernel and network sysctl settings (redirects, source routing, `rp_filter`, `kptr_restrict`,
  `dmesg_restrict`, unprivileged BPF);
- unused file systems and network protocols disabled as kernel modules;
- a host firewall with only the ports in [Network](#network) open;
- SELinux enforcing on EL9 (not yet tested with these packages: test it on a test zone first) or
  AppArmor on Ubuntu;
- SSH: keys only, no root login, management network only.

[Hardening](hardening.md) has each of these as a checklist, what the Ansible roles set by default
(iRODS held at its release, its ports in firewalld, `scram-sha-256` for the catalog), and the
opt-in `yoda.deploy.hardening` role for hosts without a baseline of their own.

## The catalog database

- Run PostgreSQL from the distribution or a managed service; the database role is the reference.
  Use `scram-sha-256` passwords, and TLS if the database is on another host.
- Tune it for the catalog size (`shared_buffers`, `work_mem`, `effective_cache_size`), as for any
  iRODS catalog.
- `yoda-admin zone upgrade` creates Yoda's indexes for portal search and browsing (the
  playbook's `yoda_database_indexes`) and the `pg_trgm` extension they need, without blocking
  writes. On a large zone the first run takes a while. With an external database whose catalog
  role may not create extensions, a superuser runs `CREATE EXTENSION pg_trgm;` once
  ([hardening.md](hardening.md#in-yoda-admin-the-catalog-indexes)).

## Backups

| What | Where | How |
|---|---|---|
| The catalog | PostgreSQL database `ICAT` | `pg_dump` (or your database backup), consistent with the vault |
| The data | the iRODS vault (`/var/lib/irods/Vault` or your resources) | file system or storage snapshots |
| Configuration and secrets | `/etc/yoda` (including `secrets/` and `tls/`) | from the inventory and vault; back up the host copy if any secret was generated there |
| Ruleset state | `/var/lib/yoda/ruleset` (data access tokens) and the portal's `/var/lib/yoda/portal` | file backup |
| Publication | on the public host: `/var/www/landingpages`, `/var/www/moai/metadata`, `/var/lib/yoda/public` | file backup; the OAI-PMH database can be rebuilt with `yoda-admin public harvest` |

Test the restore: a new provider against a restored catalog and vault (see
[Recovery](#recovery)).

## Monitoring

- `yoda-admin check --json` reports the configuration, the services and, with `--zone`, `--http`
  and `--publication`, the zone version, the portal URL and publication end to end. Exit code 0
  means healthy. Run it from your monitoring agent (as `irods` for `--zone`).
- All services log to the journal: `journalctl -u irods -u yoda-portal -u yoda-davrods -u
  yoda-jobs`. Forward the journal to your log platform.
- Watch disk space of the vault and the database, certificate expiry (provider and proxy), and
  the drift check.

## Updates and change control

- Within a channel: patch releases, applied by a converge run (`yoda_update: true`) or by the
  package manager. The zone upgrade runs after them. Plan a short outage: iRODS and the services
  restart.
- A new channel (major.minor): read the release notes and [migrating.md](migrating.md), change
  `yoda_channel` on test first.
- iRODS upgrades: [plugins.md](plugins.md#upgrading-irods), then `yoda_irods_version`.
- OS updates: normal; iRODS is held at its version.

## Recovery

A provider can be rebuilt from its inventory against an existing catalog and vault: restore or
reattach the database and the vault, run the playbook (or install the packages and run
`yoda-admin provider setup`, which recognises an existing catalog and does not reinitialise it),
then `sudo -u irods yoda-admin check --zone`. The secrets must be the same as before, which is
why they belong in the vault.
