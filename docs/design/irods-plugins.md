# Plan: custom iRODS plugins (audit AMQP and others)

Status: implemented (phases 1 to 5; phase 6 waits for a site that needs it). How to use it:
[../plugins.md](../plugins.md).

**Where the implementation differs from this plan.**

- `irods.plugins` is a mapping of plugin name to settings, not a list beside a separate
  `rule_engines` list. Drop-ins then merge per plugin: one file enables the audit plugin, another
  sets its broker. The settings of a plugin are `rule_engine`, `rule_engine_namespaces`,
  `plugin_configuration`, `version` and `enabled`.
- There are no apt holds or dnf version locks. Every Ansible run installs the pinned builds in the
  same transaction as `irods-server`, which is how `irods-server` itself is pinned today.
- The audit plugin needs no `audit_` namespace: it matches `pep_...` names itself and always lets
  the next engine run. The catalog narrows its default to `pep_api_.*`, because every match opens
  a broker connection.
- The quickstart broker signs the plugin in with SASL ANONYMOUS (RabbitMQ's
  `anonymous_login_user`), so it needs no secret. The plugin cannot send PLAIN credentials over an
  unencrypted connection. There is no `audit-log` consumer service:
  `rabbitmqctl list_queues` shows the messages.
- The setup input (`provider-config.py`) keeps only the engines `setup_irods.py` needs.
  `yoda-ruleset-enable` then writes the full set through yoda-admin, on VMs and in containers.
- The Ansible role takes the plugin list from `yoda.yml` through
  `yoda-admin plugins packages --enabled`, so there is no `yoda_irods_plugins` variable and no
  copy of the catalog in the collection. Covers how a site adds an iRODS plugin that Yoda does not
ship (the audit AMQP rule engine plugin is the worked example) in the quickstart and on Ansible
hosts, and how it is built, configured, tested and upgraded.

## 1. Where things stand today

- **Plugins are hard-wired.** The provider gets `irods-rule-engine-plugin-python` and the two Yoda
  microservice packages: in `images/provider/Dockerfile` (apt and `wget`), and in
  `ansible/roles/provider` (pinned package list plus `yoda_microservices` URLs with checksums).
  `tests/check-versions.py` keeps the pins in `versions.env`, the Dockerfile and the role in step.
- **`server_config.json` has two writers, and they differ by flavor.**
  - Containers: `provider-config.py` renders the whole file from `yoda.yml` on every start. Then
    `yoda-ruleset-enable` inserts `rules-uu` and the Python engine.
  - VMs: `setup_irods.py` writes it once. After that, `yoda-admin config render --component irods`
    keeps only `plugin_configuration.database` in line, and `yoda-ruleset-enable` edits
    `rule_engines`.
  - Anything a site adds by hand survives on a VM, but is lost on the next container start.
    `docs/configuration.md` says the rest of the file "belongs to iRODS".
- **The quickstart has a pattern for optional services.** `--oidc` adds Keycloak through a compose
  profile and files under `config/oidc/`. `tests/test-quickstart.sh --oidc` tests it in CI.

So a plugin needs four things. Its package must be on the host or in the image. Its stanza must
be in `server_config.json` on both flavors and survive a container restart. Any service it talks
to must be running. And it must survive an iRODS upgrade, because every plugin package depends on
one exact `irods-runtime` version.

## 2. Design in one paragraph

Plugins get one source, as every other setting already does. That source is a new `irods:`
section in `yoda.yml` (or a drop-in). `yoda-admin config render --component irods` becomes the
only writer of the plugin-related parts of `server_config.json`, on VMs and in containers alike.
Which packages to install comes from a small **plugin catalog** in this repository
(`plugins/<name>.yml`), with a pinned version per iRODS release. The Dockerfile build arguments,
the Ansible role, the quickstart and CI all read that catalog. A site can still add a package the
catalog does not know (a locally built `.deb`/`.rpm`, or a URL plus checksum), on the same path
the Yoda microservices use today.

## 3. Configuration: `irods:` in `yoda.yml`

```yaml
# /etc/yoda/yoda.d/50-audit.yml (or the Ansible inventory, yoda_config_dropins)
irods:
  plugins: [audit-amqp]                  # catalog names: packages and defaults come from plugins/
  rule_engine_namespaces: ["", "audit_"]
  rule_engines:
    - instance_name: irods_rule_engine_plugin-audit_amqp-instance
      plugin_name: irods_rule_engine_plugin-audit_amqp
      position: first                    # first | before_python | last (default: last, before cpp_default_policy)
      plugin_specific_configuration:
        amqp_location: "yoda@broker:5672"
        amqp_topic: audit_messages
        pep_regex_to_match: "audit_.+"
        amqp_password: {secret: amqp_password}   # resolved from /etc/yoda/secrets at render time
  plugin_configuration:                  # merged into authentication / network / resource
    authentication: {}
```

- A catalog plugin brings its defaults (its `rule_engines` stanza and namespaces). A site only
  writes what differs, often just the broker address. Plugins outside the catalog are written in
  full.
- `{secret: name}` works anywhere in a plugin's configuration. The secret lives in
  `/etc/yoda/secrets` like every other secret, and Ansible sets it through `yoda_secrets`.
  `server_config.json` is already `0600 irods`.
- `yoda-admin config validate` checks two things. Every `plugin_name` must have its shared object
  installed (`/usr/lib/irods/plugins/rule_engines/lib<plugin_name>.so`, and likewise for
  `auth`/`network`/`resource`). And instance names must be unique. A missing plugin fails the
  validation instead of leaving iRODS unable to start.

### One writer for `server_config.json`

`render.irods_files()` takes over `register()` from `yoda-ruleset-enable` and owns these parts:

| Key | Owned by yoda-admin | Built from |
|---|---|---|
| `plugin_configuration.database` | yes (today) | `database:` + `icat_db_password` |
| `plugin_configuration.rule_engines` | **yes, the whole array** | Yoda's engines (IRL with `rules-uu`, Python, `cpp_default_policy`) + `irods.rule_engines` at their `position` |
| `rule_engine_namespaces` | **yes** | `[""]` + `irods.rule_engine_namespaces` |
| `plugin_configuration.{authentication,network,resource}` | **yes** | `irods.plugin_configuration` |
| everything else | no (iRODS's own, as today) | — |

`yoda-ruleset-enable` keeps the links and exec scripts, and calls the renderer for the
registration. The renderer orders the rule engines the same way on both flavors. That fixes the
current gap where a hand edit lives on a VM and vanishes in a container. A hand-added engine is
now drift: `config render --check` reports it, and Ansible's `--check` shows it as a change.
`yoda-admin config import-server-config` reads an existing VM's extra engines into a drop-in once,
so a migration loses nothing. Update `docs/configuration.md` with the new rows.

## 4. Getting the plugin onto the host or into the image

### Plugin catalog (`plugins/<name>.yml`)

```yaml
name: audit-amqp
description: Emits an AMQP 1.0 message per policy enforcement point
irods: "5.0.2"                           # must equal IRODS_VERSION; check-versions.py enforces it
packages:
  deb: ["irods-rule-engine-plugin-audit-amqp=5.0.1-0+5.0.2~noble"]
  rpm: ["irods-rule-engine-plugin-audit-amqp-5.0.1-0.el9+5.0.2"]   # exact EL name to confirm
provides: {rule_engines: [irods_rule_engine_plugin-audit_amqp]}
defaults:                                # merged under irods: when the plugin is listed
  rule_engine_namespaces: ["audit_"]
  rule_engines: [{instance_name: ..., plugin_name: ..., position: first, plugin_specific_configuration: {...}}]
secrets: [amqp_password]                 # optional ones; generated by ./yoda init when asked for
services: quickstart/plugins/audit-amqp.compose.yml   # optional extra services (section 5)
test: tests/plugins/audit-amqp.sh                     # optional; run by the plugin CI job
```

`irods-rule-engine-plugin-audit-amqp 5.0.1-0+5.0.2` is in the iRODS apt repository for noble today
(checked on packages.irods.org). It pulls in `irods-externals-qpid-proton`. The same applies to
logical quotas, metadata guard, unified storage tiering, the S3 resource and others. The Yoda
microservices move into the catalog as two more entries with a `url` and `sha256` instead of a
repository package. That removes the separate `yoda_microservices` list (kept as a deprecated alias
for one release).

### Three sources of a package

1. **From the iRODS repository** (catalog entry with `packages:`). This is the common case.
2. **From a URL with a checksum** (catalog entry with `url`/`sha256`, or the site's own list).
   This is how the Yoda microservices work today.
3. **Built locally** from a site's own plugin source. `build/build-plugin.sh <git-url> <ref>
   noble|el9` builds it in a builder image with `irods-dev` and the externals at
   `IRODS_VERSION`, and writes `dist/<target>/irods-plugin-*.deb|rpm`. `make-repo.sh` then signs
   it into the Yoda repository with the rest, so VMs install it from `yoda_repo_url` like any other
   package. A site that does not publish its own repository points the role at the file instead
   (`yoda_irods_extra_packages: [{deb: /path/x.deb}]`).

### Ansible (`yoda.deploy.provider`)

- New variables: `yoda_irods_plugins: [audit-amqp]`, resolved against the catalog that ships
  inside the collection (`ansible/roles/provider/vars/plugins/*.yml`, generated from `plugins/` at
  build time), and `yoda_irods_extra_packages` for anything outside it.
- The plugin packages go in the **same package task** as `irods-server`. An iRODS upgrade and the
  matching plugin builds then land in one transaction (section 7). Then `notify: restart irods`.
- The role also adds the plugin to `irods.plugins` in the managed drop-in it writes. The site's
  own configuration goes in `yoda_config` as usual, and the existing `config render --component
  irods` task applies it. No new template; the roles still never write iRODS files themselves.
- Pin the plugin packages: apt preferences on Debian, `versionlock` on EL. A plain `apt upgrade`
  could otherwise try to move them, and the exact `irods-runtime` dependency would then hold the
  upgrade back half way.

### Images

The official `yoda-provider` image stays as it is: no optional plugins. Two ways to add them:

- **Build argument** for those who build images: `build-images.sh --plugins audit-amqp,...`
  passes `IRODS_PLUGINS` to the provider Dockerfile. The Dockerfile installs the catalog packages
  in the existing apt layer, plus any `.deb` placed in `images/provider/plugins/`. The tag gets a
  suffix (`2.1.4-audit-amqp`) so it is never mistaken for the release image.
- **Site image on top of the release** (the quickstart default and the documented production
  path). This is a three-line Dockerfile, `FROM ghcr.io/rwiermer/yoda-provider:2.1.4@sha256:...`
  plus an `apt-get install` of the pinned packages and `COPY plugins/*.deb`. The quickstart
  generates it (section 5). The same file works in any registry pipeline. Signing stays with
  whoever builds the derived image.

The `jobs` service uses the same image, so it gets the plugin too. It does not run `irodsServer`,
so that is harmless.

## 5. Quickstart

```sh
./yoda plugin add audit-amqp          # or: ./yoda init --plugin audit-amqp
./yoda plugin add ./my-plugin.deb     # a locally built package
./yoda plugin list | remove <name>
./yoda up                             # builds the site image when the plugin set changed
```

`./yoda plugin add` does five things:

1. Writes `config/plugins/Dockerfile` (`FROM` the configured provider image) and copies local
   packages into `config/plugins/`.
2. Writes a drop-in `config/yoda.d/40-plugin-<name>.yml` with `irods.plugins: [<name>]` and the
   quickstart's values, such as `amqp_location: yoda@broker:5672`.
3. Creates the plugin's secrets in `config/secrets/`, as `init` does.
4. Enables the plugin's extra services. Each catalog entry may bring a compose fragment
   (`quickstart/plugins/<name>.compose.yml`), and `./yoda` adds `-f` for every enabled plugin, as
   it does for `compose.dev.yml`.
5. Adds a `compose.plugins.yml` override that sets `build: config/plugins` and
   `image: yoda-provider-site:<version>-<hash of the plugin set>` for `provider` and `jobs`.

`./yoda up` runs `docker compose build provider` when that hash changed. So adding or removing a
plugin, or moving to a new `--version`, rebuilds the site image, and nothing else does.

### Extra services: the audit example

`quickstart/plugins/audit-amqp.compose.yml` adds a `broker` service. RabbitMQ 4.x speaks AMQP 1.0
natively, so it needs no shovel plugin. The fragment contains:

- the image pinned by digest;
- `RABBITMQ_DEFAULT_USER=yoda` and the password from the `amqp_password` secret;
- a health check, with `provider` waiting on `broker: service_healthy`;
- a `broker` volume;
- no published ports by default. The management UI is published only on `127.0.0.1`, and only
  with `--expose`.

An optional `audit-log` consumer (a few lines of Python with `python-qpid-proton`) prints the
messages, so `./yoda logs audit-log` shows that it works. This is a reference, like Caddy and
Anubis. Production points `amqp_location` at its own broker or at the Elastic/OpenSearch pipeline
the audit plugin is usually paired with.

## 6. CI

- **Unit** (`yoda-admin/tests`): rendering of `irods:` covers engine order, positions,
  namespaces, `{secret:}` resolution, the drift report for a hand-added engine, a validation error
  for a missing `.so`, and identical output on a fresh container file and an existing VM file.
- **`check-versions.py`**: every catalog entry's `irods` equals `IRODS_VERSION`, and its package
  versions end in `+<IRODS_VERSION>`.
- **Upstream watch** (`upstream.yml`): when iRODS publishes a new release, the workflow also lists
  which catalog plugins have a build for it. A missing build is a blocker in the PR text.
- **Quickstart**: `tests/test-quickstart.sh --plugin audit-amqp`. Bring the stack up with the
  broker, `iput` a file, and assert that a message with `"rule_name": "audit_pep_api_data_obj_put_pre"`
  (or the like) arrives on `audit_messages`. Then restart the provider container and assert that
  the engine is still registered (the regression the single writer fixes).
- **Ansible**: `tests/ansible/site.yml` gets a variant with `yoda_irods_plugins: [audit-amqp]` and
  a RabbitMQ container next to the test host. It covers install, the idempotent rerun, a drift
  check after hand-removing the engine from `server_config.json`, and the update to the next
  release. Run it on noble and el9.
- **Change filter**: `plugins/*` and `tests/plugins/*` trigger the quickstart and Ansible jobs.
  The nightly run tests every catalog plugin. Pull requests test only the catalog entries they
  touch, plus audit-amqp as the canary.
- **Locally built plugins**: `build-plugin.sh` gets a smoke job that builds a tiny example
  microservice plugin (`plugins/examples/msi-hello`) against `IRODS_VERSION`. That proves the
  builder image works for sites that build their own.

## 7. Upgrades

- **An iRODS upgrade is one change.** `build/update-upstream.sh` (or a new `update-irods.sh`)
  bumps `IRODS_VERSION` and every catalog pin together. `check-versions.py` fails if a plugin is
  left behind. If a plugin has no build for the new iRODS yet, the catalog entry says
  `available: false`. Validation then refuses a site that enables it on that release, with a
  clear message, instead of failing in apt.
- **VMs**: the plugin packages and `irods-server` move in one package transaction (same task),
  followed by one restart. The holds are lifted and set again around that task.
- **Containers**: a new `--version` changes the site image's base, so `./yoda up` rebuilds it. In
  production, the derived image is rebuilt in the same pipeline that pulls the new release.
- **Plugins built locally** must be rebuilt against the new `irods-dev`. `build-plugin.sh` reads
  `IRODS_VERSION`, and the release notes for an iRODS bump say so.
- **Configuration changes between plugin versions** (keys renamed or added): a catalog entry
  carries its defaults per version. `config validate` warns about keys the installed version does
  not know, the same way `ruleset:` keys are checked today.
- **Removing a plugin**: `./yoda plugin remove` or dropping it from `yoda_irods_plugins` removes
  the stanza first (render, restart), then the package. A package removed while it is still
  configured would stop iRODS from starting.

## 8. Other plugin types, briefly

| Type | Example | Extra work beyond the above |
|---|---|---|
| Rule engine | audit AMQP, logical quotas, metadata guard | none (the worked example) |
| Microservice | Yoda's own two, `msi-curl` | package only, no `server_config` entry |
| Resource | S3 | resources live in the catalog: an optional `irods.resources` section applied by `yoda-admin zone upgrade` (`iadmin mkresc` with a context that can reference `{secret:}`). Separate step, after this plan |
| Authentication | `pam_interactive` | also needs the **client** plugin wherever iCommands or DavRODS connect, so the davrods image and role get the same `irods.plugins` handling. The portal uses python-irodsclient and is not affected |
| Network | — | same as rule engine, under `plugin_configuration.network` |

## 9. Phases

1. **Single writer.** `irods:` in the schema; the renderer owns `rule_engines`, namespaces and
   plugin configuration; `yoda-ruleset-enable` delegates to it; `{secret:}`; validation of
   installed `.so` files; `import-server-config`; unit tests; docs. Confirm the audit plugin's 5.0
   configuration keys and the `audit_` namespace setup against its README for that release. No
   new packages yet. This phase is worth doing even without plugins, because it makes VMs and
   containers render the same file.
2. **Catalog plus audit-amqp.** `plugins/`, `check-versions.py`, the Ansible variables and pins,
   the `build-images.sh --plugins` flag, and the microservices moved into the catalog.
3. **Quickstart.** `./yoda plugin add|remove|list`, the site image build, the broker fragment and
   the `audit-log` consumer, and `test-quickstart.sh --plugin`.
4. **CI and upgrades.** The Ansible test variant, the nightly plugin matrix, the upstream watch for
   plugin builds, and the update test across an iRODS bump.
5. **Locally built plugins.** `build-plugin.sh`, the example plugin, publishing into the Yoda
   repository.
6. Resource and authentication plugins (section 8), when a site needs them.

## 10. Decisions (accepted 2026-12-04)

All three recommendations below were accepted.

- **Does yoda-admin own the whole `rule_engines` array?** Recommended: yes. It is the only way
  containers and VMs agree, and it matches "one source per setting". The cost: a site that edited
  `server_config.json` by hand must move that edit into `yoda.yml` once, which the import command
  helps with.
- **Should the release image include popular plugins (installed, not enabled)?** Recommended: no.
  Every extra package ties the image to one more upstream build per iRODS release. The derived
  site image is three lines and is rebuilt automatically.
- **Should the quickstart broker be RabbitMQ 4.x or ActiveMQ Artemis?** Recommended: RabbitMQ.
  It is the most common broker in iRODS audit setups, and AMQP 1.0 is native since 4.0.
