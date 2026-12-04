# Where each setting lives

Every Yoda setting has exactly one place where you change it, and exactly one tool that turns it
into the files the software reads. Change the source, then let that tool apply it; never edit the
files it writes.

| You want to change | Change it in | Applied by | Written to (do not edit) |
|--------------------|--------------|------------|--------------------------|
| Any Yoda setting: zone, URLs, features, portal, DavRODS, jobs, `ruleset` keys | `/etc/yoda/yoda.yml` and drop-ins in `/etc/yoda/yoda.d/` | `yoda-admin config render` | `/etc/yoda/generated/` (`rules_uu.cfg`, `core.re`, `flask.cfg`, DavRODS `httpd.conf`, `pam.json`), `/etc/pam.d/irods` |
| Catalog database connection (host, port, name, user) | `database:` in `yoda.yml` | `yoda-admin config render` (component `irods`) | `plugin_configuration.database` in `/etc/irods/server_config.json` |
| iRODS plugins: which run, their settings ([plugins.md](plugins.md)) | `irods.plugins` in `yoda.yml` | `yoda-admin config render` (component `irods`); packages: the Ansible provider role, the quickstart site image | `plugin_configuration.rule_engines`, `.authentication`, `.network`, `.resource` and `rule_engine_namespaces` in `/etc/irods/server_config.json` |
| Which plugins exist and the package versions | the plugin catalog (`plugins/` here, `/usr/share/yoda/admin/plugins`; site entries in `/etc/yoda/plugins`) | the package manager | — |
| A secret (passwords, keys, client secrets) | `/etc/yoda/secrets/<name>`, set with `yoda-admin secrets set <name>` (value on stdin) | the services read it at start; `rules_uu.cfg` and `server_config.json` get it on render | — |
| Who may read a secret | nowhere: fixed in `yoda-admin` (`secrets.READERS`) | `yoda-admin secrets init` (packages and Ansible run it) | modes and groups in `/etc/yoda/secrets/` |
| TLS certificate, key, DH parameters, CA | `/etc/yoda/tls/` | `yoda-admin config render` (component `irods`) | `/etc/irods/tls/` |
| Which Yoda release | the package repository channel (`yoda_channel`) | the package manager | `/usr/...` |
| Which iRODS release | `yoda_irods_version` (Ansible) / `IRODS_VERSION` (`versions.env`, images) | the package manager | — |
| Zone content and schema (collections, groups, metadata schemas) | the ruleset package (migrations) | `yoda-admin zone upgrade` | the iRODS catalog |

There are no other sources. Environment variables do not override `yoda.yml`, and the
containers read the same `yoda.yml`, secrets and TLS directory as the packages.

## Who writes `/etc/yoda`

**Ansible hosts.** The inventory is the source and the `yoda.deploy` roles write it:
- `yoda_config` → `yoda.yml`
- `yoda_config_dropins` → `yoda.d/` (marked as managed)
- `yoda_secrets` → `yoda-admin secrets set`
- `yoda_tls` → `/etc/yoda/tls`

A hand edit there is drift. `--check` reports it and the next run puts the inventory back. Drop-ins
you place yourself, without the managed marker, are left alone.

**Hosts without Ansible.** Edit `/etc/yoda` yourself, then run `yoda-admin config validate` and
`yoda-admin config render`, and restart the services.

**Quickstart.** `./yoda init` writes `config/`, which the containers mount as `/etc/yoda`. Edit
`config/`, then run `./yoda up`.

The Ansible roles never write a Yoda or iRODS file themselves. They write the sources above and
call `yoda-admin` to apply them. They read settings back with `yoda-admin config show`, so the
database role and the provider role use the same values as everything else.

## Set once by iRODS

`setup_irods.py` writes `server_config.json` on the first install. After that, the catalog
connection and the rule engines and plugin settings ([plugins.md](plugins.md)) are kept in line
with `yoda.yml`. Everything else in that file belongs to iRODS. That
includes the zone key, the negotiation key and the rodsadmin password, which are written once
from their secrets. Rotating those three needs a change inside iRODS that no tool here makes
yet.
