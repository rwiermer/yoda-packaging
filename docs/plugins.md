# iRODS plugins

Yoda runs iRODS with its own rule engines (the rule language with the Yoda rule base, the Python
rule engine) and its own microservices. This page shows how to add more iRODS plugins, such as the
[audit plugin](https://github.com/irods/irods_rule_engine_plugin_audit_amqp), in the quickstart and
on hosts managed with Ansible. The design behind it: [design/irods-plugins.md](design/irods-plugins.md).

In short:

- **Which plugins exist:** the plugin catalog. `yoda-admin plugins list` shows it.
- **Which plugins run, and their settings:** `irods.plugins` in `yoda.yml`. This is the one place
  you change them.
- **The rest is done for you.** The package comes from the catalog, pinned to the iRODS release of
  this Yoda release. `yoda-admin` writes the plugin into `server_config.json`.

## The catalog

```console
$ yoda-admin plugins list            # in the quickstart: ./yoda plugin list
audit-amqp                   -       rule_engine   5.0.1 (iRODS 5.0.2)      Audit log, an AMQP 1.0 message per policy enforcement point
irods-sudo-microservices     always  microservice  1.0.0 (iRODS 5.0.2)      Sudo microservices (Yoda ruleset, group manager)
irods-uu-microservices       always  microservice  1.3.1 (iRODS 5.0.2)      Utrecht University microservices (Yoda ruleset)
$ yoda-admin plugins show audit-amqp # the entry: package, defaults, secrets
```

The catalog ships with `yoda-admin`, in `/usr/share/yoda/admin/plugins/`. Its source is
[`components/plugins/`](../components/plugins) in this repository. Each entry says:

- where the package comes from: a `package` in the iRODS repository, or `files` (a URL and a
  sha256) for release assets such as Yoda's microservices;
- the `version` and the iRODS release (`irods_version`) it is built for;
- the plugin's default settings (`defaults`);
- the secrets it uses (`secrets`).

A site adds entries of its own in `/etc/yoda/plugins/<name>.yml`. Use these for plugins you build or
package yourself (see [Your own plugins](#your-own-plugins)). A site entry with the same name as a
Yoda entry wins.

## Enabling a plugin

Add the plugin under `irods.plugins` in `yoda.yml` or in a drop-in. You only write what differs
from the catalog's defaults:

```yaml
# /etc/yoda/yoda.d/50-audit.yml
irods:
  plugins:
    audit-amqp:
      rule_engine:
        plugin_specific_configuration:
          amqp_location: ANONYMOUS@mq.example.org:5672
```

Each plugin entry takes these keys:

| Key | What it does |
|---|---|
| `rule_engine` | The plugin's stanza in `plugin_configuration.rule_engines`: `instance_name`, `plugin_name`, `plugin_specific_configuration`, and `position`. The position is `first`, `before_python` or `last`, and defaults to `last` (before the C++ default policy). It is merged over the catalog default. |
| `rule_engine_namespaces` | Extra rule engine namespaces (`rule_engine_namespaces` in `server_config.json`). |
| `plugin_configuration` | Settings under `authentication`, `network` and `resource` in `plugin_configuration`. |
| `version` | Install this plugin version instead of the catalog's pin, for example one built for an iRODS release you run ahead of this Yoda release. |
| `enabled` | Set it to `false` to switch off a plugin that another file enables. |

Drop-ins merge per key, so one file can enable a plugin and another can set its broker.

**Secrets.** Write `{secret: <name>}` for a password or a key. `yoda-admin` reads the secret from
`/etc/yoda/secrets/<name>` when it renders `server_config.json`. Set it with
`yoda-admin secrets set <name>`, or with `yoda_secrets` in Ansible. A literal value under a key
such as `password`, `secret`, `token` or `key` is refused by `yoda-admin config validate`.

On a host without Ansible, `yoda-admin plugins enable <name>` writes such a drop-in
(`yoda.d/40-plugin-<name>.yml`, empty settings, so the catalog defaults apply), validates the
configuration and generates the plugin's own secrets; `yoda-admin plugins disable <name>` removes it.

**Plugins outside the catalog.** These work too: give the whole `rule_engine` stanza (or the
`plugin_configuration`). In that case you install the package yourself.

### What yoda-admin owns in server_config.json

`yoda-admin` writes these parts of `/etc/irods/server_config.json`:

- `plugin_configuration.rule_engines`, the whole array, Yoda's own engines included;
- `rule_engine_namespaces`;
- `plugin_configuration.authentication`, `.network` and `.resource`.

It writes them on VMs (`yoda-admin config render`, run by Ansible on every run) and in containers
(on every start). A hand edit there is drift. `yoda-admin config render --check` and Ansible's
`--check` report it, and the next render puts it back. The rest of the file still belongs to
iRODS.

**Moving a host whose server_config.json was edited by hand.** Run this once:

```sh
yoda-admin config import-server-config > /etc/yoda/yoda.d/50-plugins.yml
```

It prints the plugin settings of the current file that Yoda does not make itself, as a drop-in.
For catalog plugins, it keeps only what differs from the catalog defaults. Review the drop-in, and
replace any literal secrets with `{secret: ...}`.

## Quickstart

```sh
./yoda plugin add audit-amqp     # config/yoda.d/40-plugin-audit-amqp.yml, config/plugins/
./yoda up                        # builds the provider image with the plugin, starts its broker
./yoda plugin list
./yoda plugin remove audit-amqp && ./yoda up
```

`./yoda plugin add` does three things:

- It writes a drop-in with the catalog's quickstart settings, for example the broker address
  `ANONYMOUS@broker:5672`, and generates any secrets the plugin generates itself
  (`yoda-admin plugins enable <name> --profile quickstart`).
- It copies `deploy/quickstart/plugins/Dockerfile` to `config/plugins/Dockerfile`, where a site can
  change it.

`./yoda up` then builds a site image, `yoda-provider-site:<version>-<hash>`, which is the provider
image plus the plugin packages. The provider and the jobs service run it. The hash covers the base
image and everything in `config/plugins/`. So adding or removing a plugin, or moving to another
`--version`, rebuilds the image, and nothing else does. `BUILD_CA_BUNDLE` works as it does for the
other builds.

A plugin can bring services of its own. These are in `deploy/quickstart/plugins/<name>.compose.yml`, which
`./yoda` adds for every enabled plugin. The audit plugin brings a RabbitMQ 4 broker. It is not
published on the host. To see the messages:

```sh
./yoda compose exec broker rabbitmqctl list_queues name messages
```

The broker is a reference, like Caddy and Anubis. In production, point `amqp_location` at your own
broker, or at the Elastic/OpenSearch pipeline the audit plugin is usually paired with.

A `.deb` of your own goes in the same way: `./yoda plugin add ./my-plugin.deb`, plus a catalog
entry `./yoda plugin add ./my-plugin.yml` that describes it (see below).

## Ansible (VMs)

Plugins are part of the configuration, so you enable them in `yoda_config` or
`yoda_config_dropins` (the same `irods.plugins` as above), and set their secrets in `yoda_secrets`.
The `yoda.deploy.provider` role then does the following:

- asks `yoda-admin plugins packages --enabled` what to install, which gives Yoda's microservices
  plus the enabled plugins, pinned to builds for `yoda_irods_version`;
- installs the repository packages **in the same transaction as `irods-server`**, so an iRODS
  upgrade and the matching plugin builds land together;
- downloads release assets with their checksum verified;
- checks that every enabled plugin is installed (`yoda-admin plugins verify`), then restarts
  iRODS.

`yoda-admin config render` writes the configuration (the config role, on every run). Taking a
plugin out of the configuration takes it out of `server_config.json`. The package stays installed,
and you can remove it by hand.

`yoda_microservices` is deprecated: Yoda's microservices come from the catalog now. Packages that
you still list there are installed as before.

## Images built from this repository

```sh
build/build-images.sh --plugins audit-amqp     # yoda-provider:<version>-audit-amqp
```

The provider image then has the plugin packages too. It is tagged with the plugin names, so it is
never taken for the release image. To add plugins to the released images, build a site image on
top of them instead. Any registry pipeline can do it with a Dockerfile like the one
`./yoda plugin add` writes:

```Dockerfile
FROM ghcr.io/rwiermer/yoda-provider:2.1.4
RUN yoda-admin plugins install audit-amqp && rm -rf /var/lib/apt/lists/*
```

Mount your `yoda.yml` with `irods.plugins` as usual. When a container starts, `yoda-admin plugins
verify` stops it with a clear message if `yoda.yml` enables a plugin that the image does not have.

## Your own plugins

`build/build-plugin.sh` builds a plugin from source, in a clean container of the target distro,
against `IRODS_VERSION`:

```sh
build/build-plugin.sh --deps irods-externals-qpid-proton0.36.0-3 \
  https://github.com/irods/irods_rule_engine_plugin_audit_amqp.git 5.0.1 noble
```

- `--deps` lists the `irods-externals-*` packages that the plugin's `CMakeLists.txt` needs.
- The package lands in `dist/<target>/`, and `build/make-repo.sh` publishes it in the Yoda
  repository with the rest. Hosts then install it like any other package.

Describe the plugin in a catalog entry. Put it in `components/plugins/` if you maintain this repository, or
in `/etc/yoda/plugins/` (quickstart: `./yoda plugin add ./entry.yml`) on a site:

```yaml
name: my-plugin
description: What it does
kind: rule_engine           # rule_engine | microservice | resource | authentication | network | api
package: irods-rule-engine-plugin-my-plugin
version: 1.0.0
irods_version: 5.0.2        # its packages are named <version>-0+<irods>~<dist> / <version>-0.<dist>+<irods>
# or, for a package you install from a file:   local: true
shared_objects: [rule_engines/libirods_rule_engine_plugin-my_plugin.so]
defaults:
  rule_engine:
    instance_name: irods_rule_engine_plugin-my_plugin-instance
    plugin_name: irods_rule_engine_plugin-my_plugin
    plugin_specific_configuration: {}
secrets:
  my_plugin_token: {description: Token for the my-plugin service, generated: false}
```

Rebuild your plugins for every iRODS upgrade: a plugin package depends on one exact
`irods-runtime`.

## Upgrading iRODS

Every catalog entry pins a build for `IRODS_VERSION`, and `tests/check-versions.py` fails when one
is left behind. To move to a new iRODS release:

```sh
build/plugin-builds.py 5.1.0          # which builds the iRODS repository has for 5.1.0
build/plugin-builds.py 5.1.0 --pin    # write them into components/plugins/*.yml
```

Bump `IRODS_VERSION` in the same change. If a plugin has no build yet, mark its entry
`available: false` with an `unavailable_reason`. Then `yoda-admin config validate` refuses a site
that enables the plugin, with that reason, instead of failing in apt. The daily upstream workflow
shows in its job summary which catalog builds exist for the pinned release.
