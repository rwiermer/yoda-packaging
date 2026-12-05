# yoda.deploy

> **Unofficial prototype.** This collection is not an official part of Yoda and is not supported
> by the Yoda development team at Utrecht University. It is a prototype: interfaces, packages and
> configuration may still change without notice. For a supported Yoda, use the upstream
> [Yoda](https://github.com/UtrechtUniversity/yoda) repository and its Ansible playbook.

Installs Yoda on Ubuntu 24.04 and EL9 hosts from the yoda-packaging package repository: the
catalog database, the iRODS provider with the Yoda ruleset, the portal, DavRODS and the public
host for publication. The roles install packages, write `/etc/yoda` and enable services; every
Yoda setting is in `/etc/yoda/yoda.yml`, rendered and checked by `yoda-admin`.

| Role | Does |
|------|------|
| `yoda.deploy.repository` | the signed Yoda repository and the iRODS repository |
| `yoda.deploy.config` | `yoda-admin`, `/etc/yoda` (configuration, secrets, TLS), the Yoda packages and their updates |
| `yoda.deploy.database` | reference PostgreSQL for the catalog |
| `yoda.deploy.provider` | iRODS provider, plugins, ruleset, zone setup and upgrade, jobs |
| `yoda.deploy.portal`, `yoda.deploy.davrods` | the portal and DavRODS, behind your TLS proxy |
| `yoda.deploy.public` | the public host: landing pages, OAI-PMH, SSH inbox |
| `yoda.deploy.publication_keys` | pins the publication SSH keys both ways |
| `yoda.deploy.hardening` | opt-in host baseline (sysctl, kernel modules, firewalld); not in the playbooks |

Playbooks: `yoda.deploy.single_host` (everything on one host) and `yoda.deploy.multi_host`
(a separate public host).

```sh
ansible-playbook -i inventory yoda.deploy.single_host -e @site.yml            # install or converge
ansible-playbook -i inventory yoda.deploy.single_host -e @site.yml --check --diff   # drift check
```

The complete guide (inventory, every variable, publication, plugins, drift checks, updates,
secrets) is [docs/ansible.md](../../docs/ansible.md) in yoda-packaging; production
recommendations are in [docs/production.md](../../docs/production.md).
