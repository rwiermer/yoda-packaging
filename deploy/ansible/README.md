# yoda.deploy

Installs Yoda on Ubuntu 24.04 and EL9 hosts from the yoda-packaging repository. The roles only
install packages, write `/etc/yoda` and enable services: every Yoda setting is in
`/etc/yoda/yoda.yml`, rendered and checked by `yoda-admin`, the same as in the containers.
The roles never write the files `yoda-admin` generates, and they read settings back with
`yoda-admin config show`, so each setting has one place to change it: see
[docs/configuration.md](../../docs/configuration.md) in yoda-packaging.

| Role | Does |
|------|------|
| `yoda.deploy.repository` | Adds the signed Yoda repository (channel = major.minor) and the iRODS repository (plus EPEL on EL9) |
| `yoda.deploy.config` | Installs `yoda-admin`, writes `yoda.yml`, drop-ins, secrets and TLS files, validates and renders |
| `yoda.deploy.database` | Reference PostgreSQL for the iRODS catalog on the same host (bring your own instead) |
| `yoda.deploy.provider` | iRODS 5 provider, the Yoda ruleset and PAM stack, first-time zone setup, `zone upgrade`, jobs |
| `yoda.deploy.portal` | The portal service (HTTP on `portal.listen`, behind your TLS proxy) |
| `yoda.deploy.davrods` | DavRODS (HTTP on `davrods.listen`/`anonymous_listen`, behind your TLS proxy) |
| `yoda.deploy.public` | The public host: landing pages and OAI-PMH (HTTP on `public.listen`, behind your TLS proxy), the harvest timer and the SSH inbox (system sshd, user `inbox`) |
| `yoda.deploy.publication_keys` | Pins the publication SSH keys both ways: the provider's key on the inbox, the inbox's host key on the provider |

TLS termination, bot protection and OS hardening stay with your own proxy and baseline; the
quickstart's `Caddyfile` and Anubis policies are the reference.

```yaml
# playbooks/single_host.yml (yoda.deploy.single_host) is a complete example; the minimum is:
- hosts: yoda
  become: true
  vars:
    yoda_repo_url: https://example.org/yoda          # where the gh-pages repository is served
    yoda_config: "{{ lookup('file', 'yoda.yml') | from_yaml }}"
    yoda_secrets: "{{ vault_yoda_secrets }}"        # name -> value, from Ansible Vault
  roles: [yoda.deploy.repository, yoda.deploy.config, yoda.deploy.provider, yoda.deploy.portal, yoda.deploy.davrods]
```

Secrets missing from `yoda_secrets` are generated on the host by `yoda-admin secrets init`.

## iRODS plugins

Enable a plugin from the catalog (`yoda-admin plugins list`), such as the audit plugin, in the
configuration, and the provider role installs it with iRODS:

```yaml
yoda_config_dropins:
  50-audit:
    irods:
      plugins:
        audit-amqp:
          rule_engine:
            plugin_specific_configuration: {amqp_location: "ANONYMOUS@mq.example.org:5672"}
```

Details, secrets, plugins of your own and iRODS upgrades: [docs/plugins.md](../../docs/plugins.md).
`yoda_microservices` is deprecated (the catalog has Yoda's microservices).

## Publication

With `publication.enabled: true` in `yoda_config`, published data packages get a DOI from
DataCite, a landing page and an OAI-PMH record on the public host. Set the DataCite account in
`yoda_config` (`datacite.username`, `datacite.publisher`, `instance.datacite_prefix`) and its
password as the secret `datacite_password` in `yoda_secrets`; see
[configuration.md](../../docs/configuration.md#publication).

- **One host** (`yoda.deploy.single_host`): the public host runs on the provider host. Point
  `urls.public` (for example `public.yoda.example.org`) at it; the provider reaches its own inbox
  over SSH at that name, so it must resolve on the host too. Set `yoda_local_public: false` to
  leave the public host out (and add it with `multi_host.yml` instead).
- **Separate public host** (`yoda.deploy.multi_host`): the provider in group `yoda`, the public
  host in group `yoda_public`, both with the same `yoda_config`. The provider connects to
  `publication.public_host` (default: the host name of `urls.public`) on port
  `publication.public_ssh_port` (22): allow that from the provider only.

`yoda.deploy.publication_keys` reads `yoda-admin publication pubkey` on the provider and
`yoda-admin publication hostkey` on the public host (its system sshd's ed25519 key) and writes
both into `/etc/yoda/yoda.d/60-publication-keys.yml` on each, so nobody copies keys by hand and
`ssh-keyscan` is never needed. To pin them yourself, set `publication.public_host_key` and
`public.inbox_authorized_keys` in `yoda_config` and leave the role out. The provider's key is the
secret `publication_ssh_key`: generated on the host, or set it in `yoda_secrets` (for example
the key of an existing Yoda, see [migrating.md](../../docs/migrating.md)).

On EL9 the public web server and the inbox run unconfined (systemd services and an SSH forced
command), so no SELinux changes are needed; firewalld allows SSH by default, and the role opens a
non-standard `publication.public_ssh_port` (`yoda_public_firewall: false` to leave the firewall alone).

## Day to day: drift checks and updates

The playbook is meant to run regularly, not just once. A run on a host that matches the
inventory changes nothing (`changed=0`), so any change it reports is real.

```sh
# Drift check: what a run would change, without changing anything (exit code 0; read changed=).
ansible-playbook -i inventory yoda.deploy.single_host -e @site.yml --check --diff

# Converge: put the drift back and install updates within the channel.
ansible-playbook -i inventory yoda.deploy.single_host -e @site.yml
```

What a check reports, and a run then repairs:

| Drift | Where it shows up |
|-------|-------------------|
| `yoda.yml`, drop-ins, secrets, TLS files differ from the inventory | the copy tasks, with `--diff` (secrets and keys are never shown) |
| Hand edits or wrong modes of generated files (`/etc/yoda/generated`, `/etc/pam.d/irods`) | *Generated files match the configuration* (`yoda-admin config render --check`) |
| Ruleset links, rule bases or exec scripts in `/etc/irods` | *Ruleset hooked into iRODS* (`yoda-ruleset-enable --check`) |
| Catalog role, password, database or setting | *Catalog state* (prints what is off) |
| Pending zone migrations or content out of sync | *Zone at the packaged version* (`yoda-admin zone upgrade --dry-run`) |
| A Yoda service stopped or disabled | the service tasks |
| Yoda updates available in the channel | *Yoda updates within the channel* |
| A drop-in taken out of `yoda_config_dropins` | *Obsolete drop-ins removed* (only files the role wrote, marked by their first line) |
| Catalog password in `server_config.json` differs from the secret | *Catalog password in server_config.json matches the secret* |

**Updates.** With `yoda_update: true` (the default) every run installs the newest Yoda packages
of `yoda_channel` (patch releases only; a new major.minor is a deliberate `yoda_channel`
change). They require each other's exact release, so they update together in one transaction;
then iRODS, the portal, DavRODS and the jobs restart and the zone upgrade applies new
migrations. With `yoda_update: false` a run only enforces the configuration and installs what is
missing, for example during a change freeze; the check then no longer reports pending updates.
The package index is refreshed once it is older than `yoda_package_cache_valid_time` (seconds,
default 3600), also in check mode. iRODS itself stays at `yoda_irods_version`: change it to
upgrade iRODS (the server restarts).

**Secrets.** A secret changed in `yoda_secrets` is written, and the services that read it
restart. Who may read which secret is decided by `yoda-admin secrets init`, not by the roles. Rotating `icat_db_password` is complete: the database role sets the new
password on the catalog role and `yoda-admin config render` puts it into `server_config.json`. Rotating
`irods_admin_password`, `irods_zone_key` or `irods_negotiation_key` also needs a change inside
iRODS that the roles do not make yet; change those by hand, then update the inventory.

A check does not start stopped services or wait for them, so a stopped iRODS shows up as drift
in the service task and in the zone task. Check mode needs an installed host; on a new host run
the playbook normally first.
Coming from the Yoda playbook: see `docs/migrating.md` in yoda-packaging.
