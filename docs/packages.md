# Packages

This chapter installs Yoda from the deb/rpm packages by hand, on Ubuntu 24.04 or Rocky/Alma/RHEL 9
(x86_64). Use it if you manage hosts with your own tooling. The [Ansible collection](ansible.md)
does every step below for you, and is the tested way to run the packages.

## The packages

| Package | Contents | Runs as | Listens |
|---|---|---|---|
| `yoda-admin` | The `yoda-admin` CLI, `/etc/yoda/yoda.yml`, the iRODS plugin catalog. A dependency of all the others. | (tool) | |
| `yoda-ruleset` | The Yoda ruleset for the iRODS provider, `yoda-ruleset-enable`, `yoda-jobs.service` (scheduled jobs) | `irods` | |
| `yoda-pam` | The `irods` PAM stack for `zone.auth_scheme: pam_password` (OIDC, data access tokens) | | |
| `yoda-portal` | The portal with its own Python environment, `yoda-portal.service` | `yoda-portal` | `portal.listen`, default `0.0.0.0:8080` |
| `yoda-davrods` | DavRODS configuration and `yoda-davrods.service`; needs upstream `davrods` (mirrored in the Yoda repository) and `irods-runtime` | `yoda-davrods` | `davrods.listen` `127.0.0.1:8081`, `davrods.anonymous_listen` `127.0.0.1:8082` |
| `yoda-public` | The public host: landing pages and OAI-PMH (`yoda-moai.service`), the harvest timer, the SSH inbox account | `yoda-moai`, `inbox` | `public.listen` `127.0.0.1:8083`, SSH |

All Yoda packages of one release require each other's exact version, so they are always updated
together. All of them serve plain HTTP: TLS is your proxy's job (see [Production](production.md#tls-proxy)).

Which packages go where:

| Host | Packages | Also needed |
|---|---|---|
| Provider | `yoda-ruleset`, `yoda-pam` | iRODS 5 server from packages.irods.org, PostgreSQL (local or remote) |
| Portal | `yoda-portal` | network access to the provider (iRODS port) |
| WebDAV | `yoda-davrods`, `davrods` | `irods-runtime` |
| Public host (publication) | `yoda-public` | OpenSSH server |

The portal and DavRODS usually run on the provider host. They can run elsewhere, as long as
`/etc/yoda` there has the same `yoda.yml` and the provider's CA certificate.

## 1. Repositories

Replace `REPO` with the URL where the repository (the `gh-pages` branch) is served
([releasing.md](releasing.md)). The component is the release channel (`2.1`), so updates stay
within patch releases.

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
# iRODS
curl -fsSL https://packages.irods.org/irods-signing-key.asc | sudo gpg --dearmor -o /usr/share/keyrings/irods.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/irods.gpg] https://packages.irods.org/apt/ noble main" \
  | sudo tee /etc/apt/sources.list.d/irods.list
sudo apt update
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
# iRODS, and EPEL (irods-runtime needs fmt and spdlog from it)
sudo dnf install -y epel-release
sudo rpm --import https://packages.irods.org/irods-signing-key.asc
sudo curl -fsSL -o /etc/yum.repos.d/renci-irods.yum.repo https://packages.irods.org/renci-irods.yum.repo
```

## 2. iRODS, pinned

Install the iRODS release this Yoda release is built for (`IRODS_VERSION` and
`IRODS_PLUGIN_VERSION` in `versions.env`: 5.0.2 and 5.0.1 for Yoda 2.1.4), **before** the Yoda
packages, so the package manager does not pick a newer one:

```sh
# Ubuntu, on the provider
V=5.0.2; PV=5.0.1
sudo apt install irods-runtime=$V-0~noble irods-icommands=$V-0~noble irods-server=$V-0~noble \
  irods-database-plugin-postgres=$V-0~noble irods-rule-engine-plugin-python=$PV-0+$V~noble \
  unixodbc odbc-postgresql postgresql-client
sudo apt-mark hold irods-runtime irods-icommands irods-server irods-database-plugin-postgres \
  irods-rule-engine-plugin-python

# EL9, on the provider
sudo dnf install irods-runtime-$V-0.el9 irods-icommands-$V-0.el9 irods-server-$V-0.el9 \
  irods-database-plugin-postgres-$V-0.el9 irods-rule-engine-plugin-python-$PV-0.el9+$V \
  unixODBC postgresql-odbc postgresql
sudo dnf install python3-dnf-plugin-versionlock && sudo dnf versionlock add 'irods-*'
```

The hold matters: every iRODS plugin, Yoda's microservices included, is built for one exact iRODS
release, and an unattended OS update must not move iRODS alone. On a DavRODS-only host, install
and hold only `irods-runtime`. See [plugins.md](plugins.md#upgrading-irods) for an iRODS upgrade.

The iRODS 5 packages do not create the service account. On the provider:

```sh
sudo groupadd --system irods
sudo useradd --system --gid irods --home-dir /var/lib/irods --shell /bin/bash irods
```

Another name works too: create that account the same way (home `/var/lib/irods`), set
`zone.service_account` in `yoda.yml` (step 5) and use it for `User=`, `Group=` in `irods.service`
and for every `sudo -u irods` below. `yoda-admin config render` then gives it the ruleset's
directories and writes a drop-in that runs `yoda-jobs` as it.

## 3. The catalog database

Skip this if your DBA provides the database. On the provider, with the distribution's PostgreSQL
(on EL9: install `postgresql-server` and `postgresql-contrib`, which has the `pg_trgm` extension
of Yoda's catalog indexes, run `postgresql-setup --initdb`, and switch `ident` to `scram-sha-256` for
`127.0.0.1/32` and `::1/128` in `pg_hba.conf`):

```sh
sudo -u postgres psql <<'SQL'
CREATE ROLE irods LOGIN;
\password irods
CREATE DATABASE "ICAT" OWNER irods;
ALTER DATABASE "ICAT" SET standard_conforming_strings = off;
SQL
```

Use the password you give here as the secret `icat_db_password` (step 5). Host, port, database
and role go into the `database:` section of `yoda.yml`.

## 4. The Yoda packages

```sh
sudo apt install yoda-ruleset yoda-pam yoda-portal yoda-davrods      # dnf install on EL9
```

The package scripts create the service accounts and directories, generate the secrets Yoda can
make itself (`yoda-admin secrets init`) and render the configuration. They do not start iRODS. If
one says `/etc/yoda/yoda.yml` is not valid, that is expected until the next step.

## 5. Configure

Everything Yoda reads comes from `/etc/yoda` ([configuration.md](configuration.md)):

```sh
sudo $EDITOR /etc/yoda/yoda.yml          # zone, urls, database, features; `yoda-admin config show` lists every key
printf '%s' 'the catalog password' | sudo yoda-admin secrets set icat_db_password
sudo yoda-admin secrets list             # what is set; the rest are generated or optional
```

TLS between iRODS and its clients: put these files in `/etc/yoda/tls/` (mode 0600 for the key):

| File | What |
|---|---|
| `provider.crt` | the provider's certificate with its chain; its name must match `zone.host` |
| `provider.key` | its key |
| `dhparams.pem` | DH parameters (`openssl genpkey -genparam -algorithm DH -pkeyopt group:ffdhe2048`) |
| `ca.crt` | the CA that signed it, on every host that talks to iRODS (portal, DavRODS, clients) |

Set `zone.ca_certificate_file: /etc/yoda/tls/ca.crt` when that CA is not in the system trust
store. Then:

```sh
sudo yoda-admin config validate
sudo yoda-admin config render
```

## 6. Set up iRODS and the zone

```sh
sudo yoda-admin provider setup     # setup_irods.py on an empty catalog (or the files it writes, for an existing zone)
sudo yoda-ruleset-enable           # hook the ruleset into iRODS
```

iRODS 5 needs a systemd unit; the Ansible role installs this one:

```ini
# /etc/systemd/system/irods.service
[Unit]
Description=iRODS
After=local-fs.target network.target postgresql.service

[Service]
Type=notify-reload
ExecStart=/usr/sbin/irodsServer
KillMode=mixed
Restart=on-failure
User=irods
Group=irods
RuntimeDirectory=irods
WorkingDirectory=/var/lib/irods
RestartPreventExitStatus=255
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload && sudo systemctl enable --now irods
sudo yoda-admin provider login               # the service account signs in (waits for the server)
sudo -u irods yoda-admin zone upgrade        # groups, collections, schemas, AVUs: first install and every upgrade
sudo systemctl enable --now yoda-jobs yoda-portal yoda-davrods
sudo -u irods yoda-admin check --zone
```

Put your TLS proxy in front of the portal and DavRODS ports, and open the iRODS ports (1247 and
20000-20199) to your clients: see [Production](production.md).

## 7. The public host (publication)

On the public host, after step 1:

```sh
sudo apt install yoda-public              # dnf on EL9
sudo $EDITOR /etc/yoda/yoda.yml           # the same yoda.yml as the provider, with publication.enabled: true
sudo yoda-admin config validate && sudo yoda-admin config render
sudo systemctl enable --now yoda-moai yoda-moai-update.timer
```

Then pin the SSH keys both ways (the [Ansible role](ansible.md#publication) does this for you):

```sh
# on the provider                         -> on the public host: public.inbox_authorized_keys
sudo yoda-admin publication pubkey
# on the public host                      -> on the provider: publication.public_host_key
sudo yoda-admin publication hostkey
```

Put each value into `yoda.yml` (or a drop-in in `yoda.d/`) on the other host, run
`yoda-admin config render` on both, and check with `sudo yoda-admin check --publication` on the
provider. Settings: [configuration.md](configuration.md#publication).

## Day to day

```sh
yoda-admin config validate|render|show       # after every change in /etc/yoda, then restart the service
yoda-admin check [--http --publication --json]   # --zone as irods: sudo -u irods yoda-admin check --zone
yoda-admin jobs list|run <job>
yoda-admin plugins list|show|enable|disable|packages|install|verify
yoda-admin secrets list|set <name>|init
sudo -u irods yoda-admin zone status|upgrade [--dry-run]
yoda-admin public harvest                    # public host: load new metadata into OAI-PMH now
```

**Updates.** `apt upgrade` / `dnf upgrade` installs new patch releases of the channel; the
package scripts re-render the configuration and restart the Yoda services. Then run
`sudo -u irods yoda-admin zone upgrade`. A new channel (2.1 to 2.2) is a change of the repository
line, on purpose.

**Logs.** Every service logs to the journal: `journalctl -u irods -u yoda-portal -u yoda-davrods
-u yoda-jobs -u yoda-moai`. iRODS logs through syslog, which the journal collects under its unit.

**Removing.** `apt remove` stops a service and leaves `/etc/yoda`, `/var/lib/yoda` and the
catalog alone; `apt purge` removes the package's own files too.
