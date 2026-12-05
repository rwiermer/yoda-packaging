# Hardening a Yoda host

The upstream Yoda playbook also sets up the host: a firewall, kernel settings, package holds,
catalog indexes, an Apache with AppArmor or SELinux rules, log files, a mail relay. This chapter
says what became of each of those here, and gives the settings as a checklist, for hosts with
and without Ansible.

The rule is the one the packages follow everywhere: they stay independent of the host.

| Layer | Contains | Does not contain |
|---|---|---|
| Packages | what one Yoda service needs on any host: its unit with a systemd sandbox, its files and their modes | host policy: sysctl, firewall, kernel modules, repositories, other services' configuration |
| `yoda-admin` | what Yoda needs in iRODS and its catalog | anything about the OS |
| Ansible `yoda.deploy` | host settings a Yoda host needs (on by default), and an opt-in baseline (`yoda.deploy.hardening`) | anything your own baseline should own by default |
| This chapter | the same settings as a checklist, for hosts without Ansible | |

So nothing below is forced on a host by installing a package. What a Yoda host needs is on by
default in the Ansible roles; the general OS baseline is opt-in, because sites usually enforce
their own (CIS benchmarks, a central role), and two tools owning the same sysctl conflict.

## Contents

- [What is on by default](#what-is-on-by-default)
- [Opt-in baseline](#opt-in-baseline)
- [The yoda.deploy.hardening role](#the-yodadeployhardening-role)
- [SELinux and AppArmor](#selinux-and-apparmor)
- [TLS proxy](#tls-proxy)
- [Logging](#logging)
- [Mail](#mail)
- [Monitoring](#monitoring)
- [From the Yoda playbook](#from-the-yoda-playbook)

## What is on by default

### In the packages: a sandbox for every service

Every Yoda unit (`yoda-portal`, `yoda-davrods`, `yoda-jobs`, `yoda-moai`, `yoda-moai-update`)
runs as its own unprivileged user with the same systemd sandbox:

```ini
UMask=0027
NoNewPrivileges=true
ProtectSystem=strict            # yoda-jobs: full (it writes as irods in several places)
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectKernelLogs=true
ProtectControlGroups=true
ProtectClock=true
ProtectHostname=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
RestrictNamespaces=true
RestrictRealtime=true
RestrictSUIDSGID=true
LockPersonality=true
CapabilityBoundingSet=
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
```

`UMask=0027` replaces the playbook's global umask in `/etc/profile.d`: files a service creates
are not readable for other users, and logins on the host keep their own umask. See the result
with `systemd-analyze security yoda-portal`. To loosen one setting for a site, use a drop-in
(`systemctl edit yoda-portal`), never an edited unit file.

The images run non-root with a read-only root file system, no capabilities and
`no-new-privileges` (see [images.md](images.md)).

### In yoda-admin: the catalog indexes

`yoda-admin zone upgrade` creates Yoda's five trigram indexes on the catalog (`idx_yoda_coll1`,
`idx_yoda_coll2`, `idx_yoda_data1`, `idx_yoda_meta1`, `idx_yoda_meta2`) and the `pg_trgm`
extension they need. The portal's search and browse use them; without them, each search reads
whole catalog tables. They are built with `CREATE INDEX CONCURRENTLY`, so the zone stays
writable while a large catalog is indexed (that can take minutes), and a build that was
interrupted is redone on the next run.

- `database.yoda_indexes: false` in `yoda.yml` drops them again.
- `pg_trgm` comes with PostgreSQL's contrib modules: on EL9 that is the `postgresql-contrib`
  package (the database role installs it), on Ubuntu it is part of `postgresql`.
- The catalog role creates `pg_trgm` itself on PostgreSQL 13 and newer (a trusted extension; the
  role must own the database or have `CREATE` on it). If your DBA does not allow that, have a
  superuser run `CREATE EXTENSION pg_trgm;` in the catalog database once; `zone upgrade` says so
  when it is needed.

The upstream playbook has these indexes too, but off by default (`irods_database_enable_yoda_indexes`).

### In the Ansible roles

| Setting | Role | Variable | Without Ansible |
|---|---|---|---|
| iRODS held at its release | repository | `yoda_irods_hold` (default `true`) | [hold iRODS](#hold-irods) |
| iRODS ports in firewalld, if it runs | provider | `yoda_provider_firewall` (default `true`) | [firewall](#firewall) |
| TCP keepalive for long transfers | provider | `yoda_tcp_keepalive` (default `{}`: kernel defaults) | [keepalive](#tcp-keepalive) |
| Catalog login with `scram-sha-256` | database | always | [catalog database](#catalog-database) |
| Inbox SSH port in firewalld (public host, non-standard port only) | public | `yoda_public_firewall` | [firewall](#firewall) |

#### Hold iRODS

Every iRODS plugin package depends on one exact `irods-runtime`. An `apt upgrade` or `dnf
upgrade` that moves iRODS to a new release without its plugins leaves the server unable to
start, so iRODS is held at the release the deployment pins. Other OS updates, security updates
included, stay on: the playbook's switching off of unattended upgrades is not carried over.

Ubuntu, `/etc/apt/preferences.d/yoda-irods.pref` (5.0.2 and plugin release 5.0.1 as an example):

```
Package: irods-runtime irods-icommands irods-server irods-database-plugin-postgres irods-dev
Pin: version 5.0.2-0~*
Pin-Priority: 1001

Package: irods-rule-engine-plugin-python
Pin: version 5.0.1-0+5.0.2~*
Pin-Priority: 1001
```

EL9, with `python3-dnf-plugin-versionlock` installed, in `/etc/dnf/plugins/versionlock.list`:

```
irods-runtime-0:5.0.2-0.el9.*
irods-icommands-0:5.0.2-0.el9.*
irods-server-0:5.0.2-0.el9.*
irods-database-plugin-postgres-0:5.0.2-0.el9.*
irods-dev-0:5.0.2-0.el9.*
irods-rule-engine-plugin-python-0:5.0.1-0.el9+5.0.2.*
```

To upgrade iRODS, change the hold in the same step ([plugins.md](plugins.md#upgrading-irods)).
The Ansible repository role does that when `yoda_irods_version` changes.

#### Firewall

Open on the provider: the iRODS port (`zone.port`, 1247) and the parallel transfer range
20000-20199 (fixed in `server_config.json` by `yoda-admin provider setup`). On the public host:
the inbox SSH port, from the provider only. The portal, DavRODS and the public web server listen
on localhost behind the TLS proxy, so nothing else is opened for them. All ports:
[production.md](production.md#network).

```sh
firewall-cmd --permanent --add-port=1247/tcp --add-port=20000-20199/tcp && firewall-cmd --reload
```

The roles only add ports to a firewalld that runs; they do not install or start one. That is
part of the [opt-in baseline](#opt-in-baseline).

#### TCP keepalive

Long iRODS transfers through a stateful firewall or NAT can be cut when the connection is idle
for longer than the firewall keeps its state. If yours drops idle connections sooner than the
kernel's first keepalive (7200 seconds), set it lower. The playbook sets 7200 and 75, which are
the kernel defaults, so nothing is set by default here.

```
# /etc/sysctl.d/60-yoda-irods.conf (Ansible: yoda_tcp_keepalive: {time: 600, intvl: 60})
net.ipv4.tcp_keepalive_time = 600
net.ipv4.tcp_keepalive_intvl = 60
```

#### Catalog database

The reference database role keeps PostgreSQL on localhost and has the catalog role log in with
`scram-sha-256`: Ubuntu's PostgreSQL 16 does so already; on EL9 (PostgreSQL 13) the role writes
`scram-sha-256` lines into `pg_hba.conf` for `127.0.0.1/32` and `::1/128` and sets the password
with `password_encryption = 'scram-sha-256'`. A password still stored as an md5 hash, from an
earlier run or the playbook, is set again from `icat_db_password`. By hand on EL9:

```sh
sed -ri 's/^(host\s+all\s+all\s+(127\.0\.0\.1\/32|::1\/128)\s+)(md5|ident)$/\1scram-sha-256/' /var/lib/pgsql/data/pg_hba.conf
runuser -u postgres -- psql -c "SET password_encryption = 'scram-sha-256'" -c "\password irods"
systemctl restart postgresql
```

For a database on another host, also require TLS (`hostssl` lines, `ssl = on`) and allow only
the provider's address. Tuning and backups: [production.md](production.md#the-catalog-database).

## Opt-in baseline

General host hardening from the playbook's `common` role, for hosts without a baseline of their
own. With Ansible, it is the [`yoda.deploy.hardening`](#the-yodadeployhardening-role) role;
without, apply the same files.

### Kernel and network (sysctl)

`/etc/sysctl.d/61-yoda-hardening.conf`, applied with `sysctl -e -p` on that file:

```
# No ICMP redirects or source routing; reverse path filtering; log martians
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.secure_redirects = 0
net.ipv4.conf.default.secure_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv4.conf.default.accept_source_route = 0
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.log_martians = 1
net.ipv4.conf.default.log_martians = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
net.ipv4.icmp_ignore_bogus_error_responses = 1
net.ipv4.tcp_syncookies = 1
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv6.conf.default.accept_source_route = 0
net.ipv6.conf.all.accept_ra = 0          # leave out if the host uses IPv6 router advertisements
net.ipv6.conf.default.accept_ra = 0
# Kernel self-protection
kernel.dmesg_restrict = 1
kernel.kptr_restrict = 2
kernel.unprivileged_bpf_disabled = 1     # cannot be undone without a reboot
net.core.bpf_jit_harden = 2
kernel.sysrq = 0
fs.suid_dumpable = 0
fs.protected_fifos = 2
dev.tty.ldisc_autoload = 0
```

The playbook applies the kernel part on Ubuntu only; here it is the same on both. Nothing in Yoda
needs a setting that this list turns off.

### Kernel modules

`/etc/modprobe.d/yoda-hardening.conf`, a `blacklist` and an `install <module> /bin/false` line
for each of: `freevxfs hfs hfsplus jffs2 udf` (file systems), `usb-storage`, `dccp sctp rds tipc`
(network protocols). The playbook also blocks `squashfs`; add it only if the host runs no snaps
(Ubuntu needs it for them).

### Firewall running

firewalld installed, enabled and running, with `ssh` and, for a TLS proxy on the same host,
`https` open. Run this before the Yoda roles (or open the ports in [Firewall](#firewall) by hand),
because they only add ports to a firewalld that runs.

### SSH and accounts

Not in the role, because every site has its own rules: keys only, no root login, SSH from the
management network only. The publication inbox on the public host is a forced command for the
provider's key ([production.md](production.md#publication)).

## The yoda.deploy.hardening role

Not in the playbooks: add it to your play, first, on the hosts where you want the baseline.

```yaml
- hosts: yoda
  become: true
  roles:
    - yoda.deploy.hardening      # first: the roles after it open their ports in firewalld
    - yoda.deploy.repository
    - yoda.deploy.config
    # ... as in playbooks/single_host.yml
```

Or a play of its own before `yoda.deploy.single_host`. Each part can be switched off:

| Variable | Default | Meaning |
|---|---|---|
| `yoda_hardening_sysctl` | `true` | write `/etc/sysctl.d/61-yoda-hardening.conf` (false removes it; a reboot restores the defaults) |
| `yoda_hardening_sysctl_settings` | the list above | the settings, key to value |
| `yoda_hardening_ipv6_ignore_ra` | `true` | add `accept_ra = 0`; false for hosts that use IPv6 router advertisements |
| `yoda_hardening_sysctl_extra` | `{}` | your own settings merged over the list; a value of `null` drops one |
| `yoda_hardening_modules` | `true` | write `/etc/modprobe.d/yoda-hardening.conf` |
| `yoda_hardening_blocked_modules` | the list above | modules that cannot be loaded |
| `yoda_hardening_firewalld` | `true` | install, enable and start firewalld |
| `yoda_hardening_firewalld_services` | `[ssh, https]` | firewalld services to open |

A drift check (`--check --diff`) shows a changed setting like any other drift.

## SELinux and AppArmor

The playbook confines the system Apache with AppArmor on Ubuntu and sets SELinux booleans, port
labels and file contexts on EL9 for the portal, DavRODS and the public host. These packages run
no system Apache: each service is its own unit with the sandbox above, so the Apache profiles do
not apply.

**EL9 with SELinux enforcing has not been tested yet.** `yoda-davrods`, `yoda-portal` and
`yoda-moai` start `/usr/sbin/httpd` (as mod_wsgi-express or the DavRODS configuration) from a
unit. Under the targeted policy that can make httpd run as `httpd_t`, which then needs the
listen ports labelled (`http_port_t`) and, to reach iRODS, `httpd_can_network_connect`, as the
playbook sets for DavRODS. Before you enforce SELinux on a production host, try it on a test
zone:

```sh
ps -eZ | grep httpd                       # which domain the services run in
ausearch -m avc -ts recent                # what was denied
```

If something is denied, report it; the fix belongs in the packages (an EL-only `yoda-selinux`
policy package), not in a site's own rules. Until then, a host that must enforce can allow it in
a local module made with `audit2allow`.

## TLS proxy

The playbook's Apache settings (`ssl.conf`, `security.conf`, bad bots, Anubis, certificates) are
now the TLS proxy's job, which is yours to run. What it must do, per URL and for all of them, is
in [production.md](production.md#tls-proxy); the quickstart's `deploy/quickstart/Caddyfile` and
`deploy/quickstart/anubis/` are the worked example.

## Logging

The playbook turns the iRODS JSON log into files with rsyslog (and an AppArmor profile for it).
Here iRODS and every Yoda service log to the journal, so nothing is set up:

```sh
journalctl -u irods -o cat | jq 'select(.log_level != "info")'      # iRODS, as JSON
journalctl -u yoda-portal -u yoda-davrods -u yoda-jobs --since today
```

The jobs also write one file per job run in `/var/log/yoda/jobs`. Forward the journal to your log
platform (systemd-journal-upload, or your agent reading the journal), and set its retention in
`journald.conf` (`SystemMaxUse`).

## Mail

The ruleset sends notification mail itself, to `ruleset.smtp_server` in `yoda.yml` with the
secret `smtp_password`. The playbook's local Postfix relay is not needed. If your site wants a
local relay (queueing, one outgoing address), install one and set `smtp_server` to it; that is a
site choice.

## Monitoring

The playbook's Zabbix templates are not carried over. `yoda-admin check --json` is the hook for
any monitoring system: exit code 0 is healthy; `--zone`, `--http` and `--publication` add the
zone version, the portal URL and publication end to end
([production.md](production.md#monitoring)).

## From the Yoda playbook

Every host setting of the playbook (v2.1.4) and where it is now:

| Playbook | Here |
|---|---|
| `yoda_database_indexes` | `yoda-admin zone upgrade` (`database.yoda_indexes`, on) |
| apt pin / dnf versionlock on `irods-*` | repository role (`yoda_irods_hold`) |
| unattended upgrades disabled | not carried over: OS updates stay on, iRODS is held |
| firewalld ports 1247 and 20000-20199 | provider role, when firewalld runs |
| `common/kernel.yml`: TCP keepalive | provider role (`yoda_tcp_keepalive`, kernel defaults) |
| `common/kernel.yml`: sysctl hardening, blocked modules | `yoda.deploy.hardening` (opt-in) |
| firewalld installed everywhere | `yoda.deploy.hardening` (opt-in) |
| `common/set_umask.yml` | `UMask=0027` in every unit |
| AppArmor and SELinux rules for Apache | the systemd sandbox; [SELinux on EL9](#selinux-and-apparmor) still to be tested |
| PostgreSQL `md5` | `scram-sha-256` |
| Apache TLS, security headers, bad bots, Anubis, certificates | your TLS proxy ([production.md](production.md#tls-proxy)) |
| `irods_log` (rsyslog) | the journal |
| Postfix relay | `ruleset.smtp_server` |
| custom DNS, host name | yours; the provider role checks that `zone.host` is this host |
| Zabbix | `yoda-admin check --json` |
| `irods_consistency_check`, `icat_database_checker` | not yet (a candidate for an optional tools package) |
| `postgresqltuner.pl` | not carried over; tune as in [production.md](production.md#the-catalog-database) |
