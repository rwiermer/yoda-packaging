# Migrating from the Yoda Ansible playbook

This guide moves an existing Yoda 2.1 zone that the
[Yoda playbook](https://github.com/UtrechtUniversity/yoda) set up to the packaged core. The zone,
its catalog and the vault stay where they are: only the way the Yoda code is installed,
configured and upgraded changes. Every step can be rolled back until you remove the old checkout.

## What changes

| Today (playbook) | Packaged |
|---|---|
| Roles clone `yoda-ruleset` and `yoda-portal` from git, `make` and `pip install` on the server | `yoda-ruleset`, `yoda-portal`, `yoda-davrods`, `yoda-pam` packages from a signed apt/dnf repository |
| Hundreds of `group_vars` | One `/etc/yoda/yoda.yml` (plus `yoda.d/` drop-ins); secrets in `/etc/yoda/secrets/` |
| Templates (`rules_uu.cfg`, `flask.cfg`, DavRODS vhosts, `/etc/pam.d/irods`) | Rendered by `yoda-admin config render`, validated first |
| Zone tasks in `yoda_rulesets` and `irods_icat` (groups, collections, schemas, terms, AVUs, anonymous user…) | Versioned, idempotent migrations: `yoda-admin zone upgrade` |
| `yoda_database_indexes` (`irods_database_enable_yoda_indexes`, off by default upstream) | `database.yoda_indexes` (on by default): `yoda-admin zone upgrade` creates the same five indexes with `CREATE INDEX CONCURRENTLY` |
| `irods` crontab entries (copy-to-vault, publication, revisions, notifications…) | `yoda-jobs.service` (`yoda-admin jobs list`) |
| Portal and DavRODS inside the system Apache | `yoda-portal.service` (HTTP 8080) and `yoda-davrods.service` (HTTP 8081/8082) behind your TLS proxy |
| Public server (`yoda_public`, `yoda_moai`, `yoda_landingpages`): Apache, moai, the `inbox` account | `yoda-public` package: `yoda-moai.service` (HTTP 8083, landing pages and `/oai`), `yoda-moai-update.timer`, the inbox in the system sshd |

These stay yours (the playbook roles keep working for them, or use your own tooling): PostgreSQL,
the TLS proxy and certificates, Anubis, OS hardening, monitoring (Zabbix), OpenSearch, the external user service, extra resources (S3, NFS) and the optional
Yoda database indexes (`yoda_database_indexes`).

## 1. Convert the configuration

On a machine with `yoda-admin` installed (any host, or `docker run --rm -v $PWD:/w --entrypoint yoda-admin
ghcr.io/rwiermer/yoda-provider:2.1 ...`):

```sh
# Merge your inventory's variables into one file first (e.g. ansible-inventory --host <icat> --yaml).
yoda-admin config import-ansible group_vars.yml > yoda.yml
```

The output ends with two comment lines:

- **not converted**: variables of the reference components listed above, derived values and Jinja
  expressions. Check that none of them is a Yoda setting you changed; if one is, set the matching key
  in `yoda.yml` (`yoda-admin config show` lists them all with defaults) or under `ruleset:`, which
  passes any `rules_uu.cfg` key through and is validated against the installed ruleset.
- **secrets found**: write each value with `yoda-admin secrets set <name>` (value on stdin), with the renames
  shown (`irods_password` becomes `irods_admin_password`, `irods_database_password` becomes
  `icat_db_password`). They never go into `yoda.yml`; `config validate` refuses them there.

Three secrets the playbook keeps elsewhere must keep their current values, or existing sessions,
federation or tokens break:

| Secret | Where the current value is |
|---|---|
| `irods_zone_key`, `irods_negotiation_key` | `/etc/irods/server_config.json` (`zone_key`, `negotiation_key`) |
| `flask_secret_key` | `SECRET_KEY` in the portal's `flask.cfg` |
| `token_database_password` | `token_database_password` in `rules_uu.cfg` |

Then `yoda-admin config validate` must pass.

## 2. Pick the flavor

- **Same VMs** (this guide): install the packages on the existing hosts, by hand or with the
  `yoda.deploy` Ansible collection (`deploy/ansible/` in this repository). Use the collection's
  `repository`, `config`, `provider`, `portal` and `davrods` roles; skip `database` because the
  catalog already exists. The provider role sees `/etc/irods/server_config.json` and does not run
  `setup_irods.py` again. Run it with `--check --diff` first: it lists every change it would
  make to the host before it makes any (see [ansible.md](ansible.md#day-to-day-drift-checks-and-updates)).
- **Containers**: run the `yoda-provider`, `yoda-portal` and `yoda-davrods` images against the same
  database, with the vault volume mounted at `/var/lib/irods/Vault`. Same `yoda.yml` and secrets.
  The quickstart's `compose.yml` shows every mount.

## 3. Switch a VM over (in a maintenance window)

On the provider (iCAT) host, as root:

```sh
# 0. Back up: catalog dump, /etc/irods, the current yoda-ruleset checkout and the token database.
pg_dump -Fc ICAT > /root/icat-before-packages.dump
tar czf /root/etc-irods-before-packages.tgz /etc/irods

# 1. Stop the playbook's jobs: they are replaced by yoda-jobs.service.
crontab -u irods -l > /root/irods-crontab.before && crontab -u irods -r

# 2. Repository and configuration (or the collection's repository + config roles).
#    Add the repository as in the README, then:
apt install yoda-admin            # dnf install yoda-admin
cp yoda.yml /etc/yoda/yoda.yml    # the catalog connection goes in its database: section
printf '%s' "$ICAT_DB_PASSWORD" | yoda-admin secrets set icat_db_password   # and so on, from step 1
yoda-admin config validate

# 3. Keep the data access tokens: the database moves to /var/lib/yoda/ruleset.
install -d -o irods -g irods -m 0750 /var/lib/yoda/ruleset
install -o irods -g irods -m 0600 /etc/irods/yoda-ruleset/accesstokens.db /var/lib/yoda/ruleset/

# 4. The packaged ruleset and PAM stack. yoda-ruleset-enable (run by the package) moves the git
#    checkout links in /etc/irods to *.pre-yoda and links the packaged files instead.
apt install yoda-ruleset yoda-pam     # also gives the iRODS account read access to its secret

# 5. See what the zone upgrade would do, then do it. On a zone the playbook maintained, the
#    migrations find their work done and only record the version; the sync steps update
#    schemas, terms and templates to the packaged release, as the playbook would.
sudo -u irods yoda-admin zone upgrade --dry-run
sudo -u irods yoda-admin zone upgrade
systemctl enable --now yoda-jobs
```

On the portal and DavRODS host(s):

```sh
# Disable the playbook's portal and DavRODS vhosts in the system Apache (keep TLS there if you like).
a2dissite yoda-portal davrods-vhost davrods-anonymous-vhost   # names as in your /etc/apache2/sites-enabled
apt install yoda-portal yoda-davrods      # DavRODS needs irods-runtime from the iRODS repository
systemctl enable --now yoda-portal yoda-davrods
```

Then point the TLS proxy at the services: portal `http://127.0.0.1:8080`, WebDAV
`http://127.0.0.1:8081`, anonymous WebDAV `http://127.0.0.1:8082`. The quickstart `Caddyfile` is a
complete example (headers, body size, timeouts, Anubis); for Apache it is `ProxyPass` with
`ProxyPreserveHost On`, `RequestHeader set X-Forwarded-Proto https` and the proxy's address in
`portal.trusted_proxies` and `davrods.trusted_proxies`. If anonymous WebDAV runs on another host
than the provider, put its address in `davrods.anonymous_client_addresses`.

## 4. Verify

```sh
yoda-admin check --zone --http      # configuration, secrets, versions, zone version, HTTP endpoints
sudo -u irods yoda-admin zone status
yoda-admin jobs list
```

Sign in to the portal (local and OIDC users), upload through WebDAV with a data access token, and
check that a scheduled job ran (`journalctl -u yoda-jobs`).

## Rolling back

Until you delete the backups: `systemctl disable --now yoda-jobs yoda-portal yoda-davrods`, remove
the packages, restore `/etc/irods` from the tarball (the `*.pre-yoda` files are the old links),
re-enable the Apache vhosts, restore the crontab (`crontab -u irods /root/irods-crontab.before`) and
run the playbook again. The zone upgrade only adds and updates what Yoda itself manages, so the
catalog needs no restore unless you want the exact previous state.

## Upgrades afterwards

`apt upgrade` (or `dnf upgrade`) brings patch releases of the channel in `yoda.yml`'s repository
(2.1.x), then `sudo -u irods yoda-admin zone upgrade`. With the collection that is one play. A new
minor release is a channel change in the repository definition.

## Publication

The published data stays where it is: the landing pages in `/var/www/landingpages` and the
metadata in `/var/www/moai/metadata` on the public server keep their paths, and so do DOIs and
`org_*` AVUs. `config import-ansible` converts the DataCite settings (`datacite_*`), the public
host and the landing page theme, and reads the playbook's publication keys:

- `upload_priv_key` (the provider's key, base64) is the secret `publication_ssh_key`: write it with
  `base64 -d | yoda-admin secrets set publication_ssh_key`. Keeping it means the public server
  needs no change to accept the provider.
- `upload_pub_key` goes into `public.inbox_authorized_keys`.
- `publication.public_host_key` is new: pin the public server's host key with
  `yoda-admin publication hostkey` on that server (or `ssh-keyscan -t ed25519` once, checked by hand).
  The packages never fetch a host key themselves.

On the public server: install `yoda-public` with the same `yoda.yml`, stop and disable the
playbook's Apache vhost for the public site and its moai cron entry, then point your TLS proxy at
`public.listen` (127.0.0.1:8083). The OAI-PMH database is rebuilt from the metadata files by the
first harvest (`yoda-admin public harvest`); its default is now SQLite in `/var/lib/yoda/public`
(`public.oai_database: postgresql` keeps a PostgreSQL database). Check the result with
`yoda-admin check --publication` on both hosts.
