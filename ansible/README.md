# yoda.deploy

Installs Yoda on Ubuntu 24.04 and EL9 hosts from the yoda-packaging repository. The roles only
install packages, write `/etc/yoda` and enable services: every Yoda setting is in
`/etc/yoda/yoda.yml`, rendered and checked by `yoda-admin`, the same as in the containers.

| Role | Does |
|------|------|
| `yoda.deploy.repository` | Adds the signed Yoda repository (channel = major.minor) and the iRODS repository (plus EPEL on EL9) |
| `yoda.deploy.config` | Installs `yoda-admin`, writes `yoda.yml`, drop-ins, secrets and TLS files, validates and renders |
| `yoda.deploy.database` | Reference PostgreSQL for the iRODS catalog on the same host (bring your own instead) |
| `yoda.deploy.provider` | iRODS 5 provider, the Yoda ruleset and PAM stack, first-time zone setup, `zone upgrade`, jobs |
| `yoda.deploy.portal` | The portal service (HTTP on `portal.listen`, behind your TLS proxy) |
| `yoda.deploy.davrods` | DavRODS (HTTP on `davrods.listen`/`anonymous_listen`, behind your TLS proxy) |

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
Coming from the Yoda playbook: see `docs/migrating.md` in yoda-packaging.
