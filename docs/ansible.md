# Ansible: the yoda.deploy collection

The collection `yoda.deploy` (in `deploy/ansible/`) installs Yoda on Ubuntu 24.04 and EL9 (Rocky,
Alma, RHEL 9) VMs from the signed package repository. It does what [packages.md](packages.md)
describes by hand, and it is meant to run regularly: a run on a host that matches the inventory
changes nothing, so a check run is a drift report.

The roles only install packages, write `/etc/yoda` and enable services. Every Yoda setting is in
`/etc/yoda/yoda.yml`, rendered and checked by `yoda-admin`, the same as in the containers. The
roles never write the files `yoda-admin` generates, and they read settings back with
`yoda-admin config show`, so each setting has one place to change it: `yoda_config` in your
inventory. What each setting does: [configuration.md](configuration.md).

TLS termination, bot protection and the OS baseline stay with your own proxy and tooling; see
[production.md](production.md).

## Requirements

- A control node with ansible-core 2.15 or newer. The collection uses only `ansible.builtin`
  modules, so no other collections are needed.
- Target hosts: Ubuntu 24.04 or EL9, with systemd, Python 3, SSH access and `sudo`. On EL9 the
  repository role enables EPEL.
- The hosts reach the Yoda package repository (`yoda_repo_url`) and `packages.irods.org`, or
  your mirrors of them.
- DNS: `zone.host` in `yoda_config` is the provider's host name, and the provider role checks
  that it is this host. The URLs in `urls` point at your TLS proxy.
- TLS certificates for the provider (iRODS speaks TLS to its clients) and the CA that signed
  them.

## Installing the collection

Each release has the collection as an asset, `yoda-deploy-<version>.tar.gz`, next to the
packages. Pin it to the Yoda release you deploy:

```yaml
# requirements.yml
collections:
  - name: https://github.com/rwiermer/yoda-packaging/releases/download/v2.1.4/yoda-deploy-2.1.4.tar.gz
    type: url
```

```sh
ansible-galaxy collection install -r requirements.yml
```

From a checkout (for testing a branch): `ansible-galaxy collection install ./deploy/ansible`.

The collection version equals the Yoda release. A newer collection can install an older channel,
but test that before relying on it; the simple rule is one collection version per Yoda release.

## Roles

| Role | Does |
|------|------|
| `yoda.deploy.repository` | Adds the signed Yoda repository (channel = major.minor) and the iRODS repository (plus EPEL on EL9) |
| `yoda.deploy.config` | Installs `yoda-admin`, writes `yoda.yml`, drop-ins, secrets and TLS files, validates and renders; installs and updates the Yoda packages |
| `yoda.deploy.database` | Reference PostgreSQL for the iRODS catalog on the provider host (leave it out to bring your own) |
| `yoda.deploy.provider` | iRODS 5 provider at `yoda_irods_version`, iRODS plugins, the Yoda ruleset and PAM stack, first-time zone setup, `zone upgrade`, the jobs timer |
| `yoda.deploy.portal` | The portal service (HTTP on `portal.listen`, behind your TLS proxy) |
| `yoda.deploy.davrods` | DavRODS (HTTP on `davrods.listen` and `davrods.anonymous_listen`, behind your TLS proxy) |
| `yoda.deploy.public` | The public host: landing pages and OAI-PMH (HTTP on `public.listen`), the harvest timer and the SSH inbox (system sshd, user `inbox`) |
| `yoda.deploy.publication_keys` | Pins the publication SSH keys both ways: the provider's key on the inbox, the inbox's host key on the provider |
| `yoda.deploy.hardening` | Opt-in host baseline (sysctl, kernel modules, firewalld): not in the playbooks, add it to your play ([hardening.md](hardening.md)) |

Two playbooks combine them:

| Playbook | Hosts | For |
|---|---|---|
| `yoda.deploy.single_host` | group `yoda` (or `-e yoda_hosts=...`) | everything on one VM; with `publication.enabled` also the public host on the same VM |
| `yoda.deploy.multi_host` | groups `yoda` (provider) and `yoda_public` (public host) | the usual production layout: the public host on its own VM |

You can also write your own play from the roles. Keep the order of the playbooks: repository,
config, database, provider, then portal, davrods and public; publication_keys last, in a play
over both groups.

## Inventory

A minimal setup is an inventory, a site variables file with the configuration, and a vault
with the secrets:

```
site/
  inventory.yml
  site.yml            # yoda_config and the other variables below
  vault.yml           # ansible-vault encrypted: vault_yoda_secrets, vault_yoda_tls
  tls/                # optional: certificates, if you keep them out of the vault
```

```yaml
# inventory.yml
all:
  children:
    yoda:
      hosts:
        yoda.example.org:
    yoda_public:            # only for multi_host
      hosts:
        public.yoda.example.org:
```

```yaml
# site.yml
yoda_repo_url: https://packages.example.org/yoda      # where the repository is served
yoda_channel: "2.1"

yoda_config:
  instance: {name: Example University}
  zone: {name: exampleZone, host: yoda.example.org}
  urls:                     # host names served by your TLS proxy
    portal: portal.yoda.example.org
    davrods: data.yoda.example.org
    public: public.yoda.example.org
  portal: {listen: 127.0.0.1:8080}
  ruleset: {smtp_server: smtp.example.org}
  # ... see `yoda-admin config show` for every key and its default

yoda_secrets: "{{ vault_yoda_secrets }}"
yoda_tls:
  provider.crt: "{{ lookup('file', 'tls/provider.crt') }}"   # certificate plus chain
  provider.key: "{{ vault_yoda_tls.provider_key }}"
  dhparams.pem: "{{ lookup('file', 'tls/dhparams.pem') }}"
  ca.crt: "{{ lookup('file', 'tls/ca.crt') }}"
```

```yaml
# vault.yml (ansible-vault create vault.yml)
vault_yoda_secrets:
  irods_admin_password: "..."
  icat_db_password: "..."
vault_yoda_tls:
  provider_key: |
    -----BEGIN PRIVATE KEY-----
    ...
```

Run it with both files:

```sh
ansible-playbook -i site/inventory.yml yoda.deploy.single_host \
  -e @site/site.yml -e @site/vault.yml --ask-vault-pass
```

You can also put the same variables in `group_vars/yoda/`; nothing in the roles depends on
where they come from.

To start from an existing Yoda inventory, `yoda-admin config import-ansible` converts its
variables to a `yoda.yml`: see [migrating.md](migrating.md).

### Configuration: `yoda_config` and drop-ins

`yoda_config` is written as `/etc/yoda/yoda.yml`. Keep it the same for every host of a zone: each
component reads the sections it needs. Write it inline, or keep a real `yoda.yml` next to the
inventory and load it, which keeps it usable with `yoda-admin config validate` on its own:

```yaml
yoda_config: "{{ lookup('file', 'yoda.yml') | from_yaml }}"
```

`yoda_config_dropins` adds files to `/etc/yoda/yoda.d/`, which override `yoda.yml` key by key in
name order. Use them for what differs per host group or per environment, so `yoda.yml` stays
shared:

```yaml
yoda_config_dropins:
  50-audit:                       # becomes /etc/yoda/yoda.d/50-audit.yml
    irods:
      plugins:
        audit-amqp: {}
```

The role marks the drop-ins it writes on their first line. A drop-in you remove from
`yoda_config_dropins` is removed from the host; files in `yoda.d/` the role did not write are
left alone (`60-publication-keys.yml` belongs to the publication_keys role).

After writing `/etc/yoda`, the config role runs `yoda-admin config validate`; a wrong key or
value stops the run with yoda-admin's message, before anything is rendered or restarted.

### Secrets: `yoda_secrets`

A dict of name to value, written to `/etc/yoda/secrets/<name>`. Keep it in Ansible Vault. The
names are listed by `yoda-admin secrets list` and in [configuration.md](configuration.md).
Secrets missing from `yoda_secrets` are generated on the host by `yoda-admin secrets init` on the
first run and then kept; who may read each secret (owner and mode) is decided by `yoda-admin`, not
by the roles.

Generated secrets exist only on the host. For a production zone, set at least
`irods_admin_password`, `icat_db_password`, `irods_zone_key` and `irods_negotiation_key` in the
vault, so a rebuilt host gets the same values; copy any generated ones into the vault after the
first run (`sudo cat /etc/yoda/secrets/<name>`).

### TLS: `yoda_tls`

A dict of file name to PEM content for `/etc/yoda/tls/`. The provider needs `provider.crt`
(certificate with chain), `provider.key` and `dhparams.pem`; every component needs `ca.crt`, the
CA that signed the provider certificate, to verify iRODS. See
[packages.md](packages.md#5-configure) for what each file is used for. Keep the key in the vault.

## Variables

Every variable with its default. Settings of Yoda itself are not variables: they are keys in
`yoda_config`.

| Variable | Default | Role | Meaning |
|---|---|---|---|
| `yoda_repo_url` | (required) | repository | URL of the Yoda package repository (the published `gh-pages` tree or your mirror) |
| `yoda_channel` | `"2.1"` | repository | major.minor to follow; updates stay within its patch releases |
| `yoda_repo_key_url` | `{{ yoda_repo_url }}/yoda-packaging.asc` | repository | signing key of the repository |
| `yoda_irods_repo` | `true` | repository | add the iRODS repository (false if you mirror it yourself) |
| `yoda_irods_key_url` | `https://packages.irods.org/irods-signing-key.asc` | repository | signing key of the iRODS repository |
| `yoda_package_cache_valid_time` | `3600` | repository | seconds before a run refreshes the package index |
| `yoda_irods_version` | `5.0.2` | repository, provider, davrods | the iRODS release every role installs; change it to upgrade iRODS |
| `yoda_irods_plugin_version` | `5.0.1` | provider | release of the iRODS plugins built for it |
| `yoda_irods_hold` | `true` | repository | hold the iRODS packages at `yoda_irods_version` (apt pin, dnf versionlock) so OS updates cannot move them |
| `yoda_update` | `true` | config | install Yoda updates within the channel on every run |
| `yoda_packages` | all Yoda packages | config | the Yoda packages the roles may install and update |
| `yoda_service_account` | `irods` | config, provider | the account iRODS, the ruleset and the jobs run as (`zone.service_account`); see [The service account](#the-service-account) |
| `yoda_service_group` | the account's name | provider | its primary group |
| `yoda_service_uid`, `yoda_service_gid` | none (next free system IDs) | provider | fixed IDs for a new account and group, e.g. for a vault on NFS |
| `yoda_service_account_migrate` | `false` | provider | allow moving a host that already runs iRODS to another account |
| `yoda_service_account_migrate_paths` | `[]` | provider | with it, more paths to give to the new account (vaults outside `/var/lib/irods`) |
| `yoda_config` | `{}` | config | `/etc/yoda/yoda.yml` as a dict |
| `yoda_config_dropins` | `{}` | config | `/etc/yoda/yoda.d/<name>.yml`, name to dict |
| `yoda_secrets` | `{}` | config | secrets, name to value |
| `yoda_tls` | `{}` | config | TLS files, name to PEM |
| `yoda_local_database` | `true` | playbooks | run the database role (false: external PostgreSQL) |
| `yoda_local_public` | `true` | single_host | with publication, run the public host on the same VM |
| `yoda_hosts` | `yoda` | single_host | the hosts of the play |
| `yoda_zone_upgrade` | `true` | provider | run `yoda-admin zone upgrade` (first install and every update) |
| `yoda_jobs` | `true` | provider | enable the Yoda jobs timer |
| `yoda_microservices` | `[]` | provider | deprecated: extra packages; use `irods.plugins` instead |
| `yoda_provider_firewall` | `true` | provider | open `zone.port` and the transfer ports 20000-20199 in firewalld, when firewalld runs |
| `yoda_tcp_keepalive` | `{}` | provider | TCP keepalive drop-in, e.g. `{time: 600, intvl: 60}`; empty: kernel defaults |
| `yoda_portal_state` | `started` | portal | state of the portal service |
| `yoda_public_firewall` | `true` | public | open a non-standard `publication.public_ssh_port` in firewalld on EL9 |
| `yoda_publication_provider` | first host in `yoda` | publication_keys | the provider whose key is pinned |
| `yoda_publication_public` | first host in `yoda_public`, else the provider | publication_keys | the public host whose key is pinned |
| `yoda_hardening_*` | see [hardening.md](hardening.md#the-yodadeployhardening-role) | hardening | each part of the opt-in baseline |

## One host

```sh
ansible-playbook -i site/inventory.yml yoda.deploy.single_host -e @site/site.yml -e @site/vault.yml
```

The first run, in order:

1. adds the repositories and installs `yoda-admin`;
2. writes `/etc/yoda`, generates missing secrets, validates and renders the configuration;
3. installs PostgreSQL and creates the catalog role and database (database role);
4. installs iRODS at `yoda_irods_version` and the plugins in `irods.plugins`, runs
   `yoda-admin provider setup`, hooks in the ruleset, starts iRODS, and runs
   `yoda-admin zone upgrade`, which creates the Yoda groups, metadata schemas and policies;
5. starts the jobs timer, the portal and DavRODS;
6. with `publication.enabled`, sets up the public host on the same VM and pins the keys.

Then put your TLS proxy in front of `portal.listen`, `davrods.listen`, `davrods.anonymous_listen`
and `public.listen` (see [production.md](production.md#tls-proxy)), and check the result:

```sh
ssh yoda.example.org sudo -u irods yoda-admin check --zone --http
```

### The service account

iRODS, the Yoda ruleset that runs inside it and the scheduled jobs (`yoda-jobs`) all run as one
system account, `irods` by default. To use another one, for example to follow a site naming
scheme or to give the account fixed IDs for a vault on NFS, set it in the inventory before the
first run:

```yaml
# site.yml
yoda_service_account: yoda
yoda_service_group: yoda          # default: the account's name
yoda_service_uid: 950             # optional, both
yoda_service_gid: 950
```

The config role writes it to `yoda.yml` as `zone.service_account` (not when it is `irods`, so an
existing `yoda.yml` stays the same), which is where `yoda-admin` takes it from. Set it there only
through `yoda_service_account`; a different `yoda_config.zone.service_account` stops the run. The
provider role then:

- creates the group and the account (system account, shell `/bin/bash`, home `/var/lib/irods`,
  which the iRODS packages and `setup_irods.py` expect); an existing local account of that name
  is used, but gets this primary group and that home;
- runs iRODS as it (`User=` and `Group=` in `irods.service`, which the role writes) and passes it
  to `setup_irods.py`, which gives it `/etc/irods`, `/var/lib/irods` and the default vault
  `/var/lib/irods/Vault`, and writes `/etc/irods/service_account.config` (the iRODS packages read
  that file on every upgrade);
- has `yoda-admin config render` give it the ruleset's directories (`/var/lib/yoda/ruleset`,
  `/var/log/yoda/jobs`), the TLS files in `/etc/irods/tls`, read access to `rules_uu.cfg` and the
  secret `token_database_password`, the publication SSH key in its home, and a drop-in
  `/etc/systemd/system/yoda-jobs.service.d/50-yoda-service-account.conf` that runs `yoda-jobs` as
  it (the packaged unit says `irods`; the packages are the same on every host);
- runs `yoda-admin zone upgrade` as it.

Commands this manual shows as `sudo -u irods ...` then run as your account:
`sudo -u yoda yoda-admin check --zone`.

The portal (`yoda-portal`), DavRODS (`yoda-davrods`) and the public host (`yoda-moai`, `inbox`)
keep their own accounts, which the packages create. The catalog role in PostgreSQL is
`database.user`, also `irods` by default, and is not affected.

**Changing it on a running host.** A run that finds `/etc/irods/server_config.json` owned by
another account stops and says so. Set `yoda_service_account_migrate: true` for one run to move
the host: the role stops iRODS and `yoda-jobs`, gives everything the old account owns in
`/etc/irods`, `/var/lib/irods` (the default vault included), `/var/lib/yoda/ruleset` and
`/var/log/yoda/jobs` to the new account (`chown -R --from=<old uid>`), and starts them again.
Vaults of other resources are yours to name in `yoda_service_account_migrate_paths`; a vault on
NFS is often easier to keep by giving the new account the old UID. On a large vault the `chown`
takes a while, and iRODS is down meanwhile. The old account stays; remove it yourself once
nothing runs as it (`crontab -u irods -l`, `ps -u irods`).

### External catalog database

Set `yoda_local_database: false` and point the `database` section of `yoda_config` at your
PostgreSQL server. Create the role and database first, as in
[packages.md](packages.md#3-the-catalog-database); the password is `icat_db_password` in
`yoda_secrets`. The roles then leave the catalog role and database alone, so their drift is
yours to watch.

## Publication

With `publication.enabled: true` in `yoda_config`, published data packages get a DOI from
DataCite, a landing page and an OAI-PMH record on the public host. Set the DataCite account in
`yoda_config` (`datacite.username`, `datacite.publisher`, `instance.datacite_prefix`) and its
password as the secret `datacite_password` in `yoda_secrets`; see
[configuration.md](configuration.md#publication).

- **One host** (`yoda.deploy.single_host`): the public host runs on the provider host. Point
  `urls.public` (for example `public.yoda.example.org`) at it; the provider reaches its own inbox
  over SSH at that name, so it must resolve on the host too. Set `yoda_local_public: false` to
  leave the public host out (and add it with `multi_host` instead).
- **Separate public host** (`yoda.deploy.multi_host`): the provider in group `yoda`, the public
  host in group `yoda_public`, both with the same `yoda_config`. The provider connects to
  `publication.public_host` (default: the host name of `urls.public`) on port
  `publication.public_ssh_port` (22): allow that from the provider only.

```sh
ansible-playbook -i site/inventory.yml yoda.deploy.multi_host -e @site/site.yml -e @site/vault.yml
```

`yoda.deploy.publication_keys` reads `yoda-admin publication pubkey` on the provider and
`yoda-admin publication hostkey` on the public host (its system sshd's ed25519 key) and writes
both into `/etc/yoda/yoda.d/60-publication-keys.yml` on each, so nobody copies keys by hand and
`ssh-keyscan` is never needed. To pin them yourself, set `publication.public_host_key` and
`public.inbox_authorized_keys` in `yoda_config` and leave the role out. The provider's key is the
secret `publication_ssh_key`: generated on the host, or set it in `yoda_secrets` (for example
the key of an existing Yoda, see [migrating.md](migrating.md)).

On EL9 the public web server and the inbox run unconfined (systemd services and an SSH forced
command), so no SELinux changes are needed; firewalld allows SSH by default, and the role opens a
non-standard `publication.public_ssh_port` (`yoda_public_firewall: false` to leave the firewall
alone).

Check publication end to end, including DataCite and the inbox:

```sh
ssh yoda.example.org sudo yoda-admin check --publication
```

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

Details, secrets and plugins of your own: [plugins.md](plugins.md#ansible-vms).
`yoda_microservices` is deprecated: the catalog has Yoda's microservices.

## Day to day: drift checks and updates

Run the playbook regularly, not just once. A run on a host that matches the inventory changes
nothing (`changed=0`), so any change it reports is real.

```sh
# Drift check: what a run would change, without changing anything (read changed=).
ansible-playbook -i site/inventory.yml yoda.deploy.single_host -e @site/site.yml -e @site/vault.yml --check --diff

# Converge: put the drift back and install updates within the channel.
ansible-playbook -i site/inventory.yml yoda.deploy.single_host -e @site/site.yml -e @site/vault.yml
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

A check does not start stopped services or wait for them, so a stopped iRODS shows up as drift in
the service task and in the zone task. Check mode needs an installed host; on a new host run the
playbook normally first.

### Updating Yoda

With `yoda_update: true` (the default) every run installs the newest Yoda packages of
`yoda_channel`, which are patch releases only. They require each other's exact release, so they
update together in one transaction; then iRODS, the portal, DavRODS and the jobs restart and the
zone upgrade applies new migrations.

A new major.minor is a deliberate change of `yoda_channel` (and of the collection version):
read the release notes, try it on a test zone, then change the variable.

With `yoda_update: false` a run only enforces the configuration and installs what is missing,
for example during a change freeze; the check then no longer reports pending updates.

### Upgrading iRODS

iRODS stays at `yoda_irods_version`. To upgrade it, change `yoda_irods_version` (and
`yoda_irods_plugin_version` if the plugins have a new release) to versions the Yoda release
supports; the run installs them together with the matching plugins and restarts the server.
The repository role holds the iRODS packages at that version
(`/etc/apt/preferences.d/yoda-irods.pref`, or a marked block in
`/etc/dnf/plugins/versionlock.list`) and moves the hold in the same run, so `apt upgrade` or
`dnf upgrade` between runs cannot move iRODS away from its plugins. All other OS updates stay on.
Which versions fit and what to check first: [plugins.md](plugins.md#upgrading-irods).

### Rotating secrets

A secret changed in `yoda_secrets` is written, and the services that read it restart.

- `icat_db_password`: complete. The database role sets the new password on the catalog role
  and `yoda-admin config render` puts it into `server_config.json`. With an external database,
  change the password there first.
- `irods_admin_password`, `irods_zone_key`, `irods_negotiation_key`: these also need a change
  inside iRODS that the roles do not make yet. Change them by hand in iRODS, then update the
  vault.
- `publication_ssh_key`: the publication_keys role pins the new key on the next run of
  `multi_host` or `single_host`.

## Testing your inventory

`tests/test-ansible.sh noble|el9 <repo> [next-repo]` in this repository runs the collection
against a clean systemd container: install, a drift check that must report nothing, a repair
after deliberate drift, and an update to `next-repo`. Use it as a template for testing your own
inventory before production; see [development.md](development.md).
