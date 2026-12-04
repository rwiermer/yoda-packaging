# Plan: several quickstart instances on one host

Status: plan, nothing implemented yet. Covers running more than one quickstart stack side by
side on the same host, each with its own configuration (`yoda.yml`, secrets, certificates,
images, ports, host names and data directories). Typical uses: a stable demo next to a
development stack, a test of the next release next to the current one, or two stacks with
different settings (OIDC or not, another zone name, another theme) to compare.

## 1. Where things stand today

`./yoda` drives exactly one stack, and several things in it assume that there is only one:

| What | Where | Why it clashes with a second stack |
|---|---|---|
| Configuration directory | `quickstart/config/`, hard-coded in `./yoda` and as `./config/...` in `compose.yml` | a second `./yoda init` refuses ("config/ exists") |
| Compose project name | `name: yoda` in `compose.yml` | the second stack would take over the first one's containers, network and volumes |
| Docker network | `subnet: 172.31.250.0/24` in `compose.yml` | Docker refuses a second network with the same subnet |
| DavRODS address | `ipv4_address: 172.31.250.10`, repeated in `davrods.anonymous_client_addresses` in `yoda.yml` | follows from the subnet |
| Host ports | edge: the ports in `urls:` (default 443); provider: `YODA_IRODS_PORT` (default 1247); dev mode: 5678 and 5679 | "port is already allocated" |
| Parallel transfer ports | `server_port_range_start/end` = 20000-20199, fixed in `pkg/ruleset/provider-config.py`; not published | not a clash today, but nothing can be published 1:1 per stack until the range is configurable |
| Host names | `--domain` (default `localhost`): `localhost`, `data.localhost`, `public.data.localhost`, `idp.localhost` | browsers keep cookies per host name, not per port: two portals on `localhost:443` and `localhost:8443` share (and overwrite) each other's session cookie |
| Data | named volumes `db`, `vault`, ... (prefixed with the project name) | isolated once the project name differs; no way to put them in a directory of your choice |

What already works per stack and needs no change: container names (Compose derives them from
the project name), the Caddy CA and certificates (in each project's `caddy` volume), the
`hostname: provider` and service names (resolved inside each project's own network), and the
images (shared read-only by all stacks).

PR 13 gave each service its own host port, and PR 15 put the image choice in
`config/images.env`. This plan builds on both: everything that differs between stacks moves into
that stack's configuration directory, and `./yoda` only has to know which directory to use.

## 2. Design in one paragraph

An **instance** is a named configuration directory plus a Compose project of the same name. The
instance that exists today, `quickstart/config/`, becomes the instance `default` and keeps
working unchanged: same directory, project name `yoda`, ports and volumes. Other instances live
in `quickstart/instances/<name>/`, with the same layout as `config/` plus one new file,
`instance.env`, which holds everything that must be unique on the host: project name, network,
DavRODS address, host ports and the parallel port range. `./yoda init` allocates those from a
**slot number**, so instances do not clash by construction, and checks the host before writing
them. Every other `./yoda` command selects an instance with `-i NAME` (or `YODA_INSTANCE`),
loads its files and runs `docker compose` with its project name. `compose.yml` stays one file,
with its fixed values replaced by variables whose defaults are today's values.

## 3. Naming and selecting an instance

```sh
./yoda init -i test --registry ghcr.io/rwiermer --version 2.1.5
./yoda -i test up
YODA_INSTANCE=test ./yoda demo      # the same, for a shell session or a script
./yoda up                          # no -i: the default instance, as today
```

- **Name:** `^[a-z][a-z0-9-]{0,19}$`. Lowercase because Compose project names must be; short
  because it appears in host names, container names and volume names. `default` is reserved
  for `config/`.
- **Selection:** `-i NAME` / `--instance NAME` as the first argument, or `YODA_INSTANCE`. `-i`
  wins over the variable. Without either, the default instance.
- **No "current instance" file** (no `./yoda use test`). A hidden pointer makes
  `./yoda down -v` dangerous: it would remove the data of whichever instance was selected last.
  The choice is visible in each command, or in the environment of the shell that runs it.
- **Every command says which instance it acts on.** `up`, `info`, `demo` and `down` print
  `Instance test (yoda-test)` as their first line; for the default instance they print nothing
  new, so today's output does not change.
- An unknown name is an error ("no instance test: ./yoda init -i test"), never an implicit init.

## 4. Where each instance's files live

```text
quickstart/
  config/                     the default instance (unchanged)
  instances/
    test/
      config/                 same layout as config/: yoda.yml, yoda.d/, secrets/, tls/, themes/,
                              oidc/, ports.env, images.env, dev.env, demo_user_password, .applied
      instance.env            new: what must be unique on the host (below)
    demo/
      config/
      instance.env
```

`instances/` goes into `.gitignore` next to `quickstart/config/`. To keep instances outside the
checkout (for example on a larger disk), `YODA_INSTANCES_DIR=/srv/yoda-instances` moves the
whole tree; `./yoda` reads it like `YODA_INSTANCE`.

`instance.env`, written by `./yoda init -i` and read by every command, like `ports.env` and
`images.env` today:

```sh
# Instance test: values that must be unique on this host (./yoda instances shows them all).
COMPOSE_PROJECT_NAME=yoda-test
YODA_SLOT=1
YODA_SUBNET=172.31.249.0/24
YODA_DAVRODS_IP=172.31.249.10
YODA_IRODS_PARALLEL=20200-20239        # empty: parallel transfers off (the default)
YODA_DEBUG_PORTS=5680-5681             # dev mode only, on 127.0.0.1
YODA_DATA_DIR=                         # empty: Docker named volumes (the default)
```

The portal, WebDAV and iRODS ports stay where they are today (`urls:` in `yoda.yml` and
`YODA_IRODS_PORT` in `ports.env`), so there is still exactly one place for each setting. The
default instance gets no `instance.env`; the defaults in `compose.yml` are its values.

### Changes to `./yoda`

The script already starts with `cd "$(dirname "$0")"` and reads `config/...` with relative
paths. Instead:

1. Parse `-i`/`--instance`, then set `CFG=config` (default) or `CFG=$INSTANCES/<name>/config`.
2. Load `$CFG/../instance.env` (if any), `$CFG/dev.env`, `$CFG/ports.env`, `$CFG/images.env`.
3. Export `YODA_CONFIG_DIR=$CFG` (absolute) for `compose.yml`, and `COMPOSE_PROJECT_NAME`, which
   takes precedence over `name: yoda` in the file. Every `docker compose` call in the script
   then acts on the right project without a `-p` on each line.
4. Replace the literal `config/` in the script with `$CFG/` (about 85 places, mechanical).

`compose.dev.yml` and the `src/` trees of dev mode stay shared: two instances may run in dev
mode from the same sources (or from other trees, with `--ruleset`/`--portal`, as today).

### Changes to `compose.yml`

Only variables, each with today's value as its default, so the default instance and existing
`config/` directories keep working:

| Today | After |
|---|---|
| `./config/yoda.yml` (and the other `./config/...` mounts and `secrets:` files) | `${YODA_CONFIG_DIR:-./config}/yoda.yml` |
| `subnet: 172.31.250.0/24` | `subnet: ${YODA_SUBNET:-172.31.250.0/24}` |
| `ipv4_address: 172.31.250.10` | `ipv4_address: ${YODA_DAVRODS_IP:-172.31.250.10}` |
| `ports: ["${YODA_IRODS_PORT:-1247}:1247"]` | unchanged; plus the parallel range (section 7) |
| `127.0.0.1:5678:5678`, `127.0.0.1:5679:5678` (`compose.dev.yml`) | from `YODA_DEBUG_PORTS` |

`./Caddyfile` and `./anubis/` stay shared: they are the same for every instance and take their
host names from the environment already.

## 5. Docker Compose isolation

With a project name per instance, Compose isolates everything else by itself:

- **Containers:** `yoda-test-provider-1`, `yoda-test-portal-1`, ... next to `yoda-provider-1`.
  No `container_name:` is set anywhere, and none should be.
- **Volumes:** `yoda-test_vault`, `yoda-test_db`, ... `./yoda -i test down -v` removes only
  those.
- **Networks:** `yoda-test_default`, with the subnet from `instance.env`. Service names
  (`provider`, `db`, `portal` ...) resolve within each project's network only, so `zone.host:
  provider` and `database.host: db` in `yoda.yml` stay the same in every instance.
- **Profiles:** `--profile oidc` per instance, as today (Keycloak runs only where `oidc/`
  exists).

The subnet is the one network value Docker cannot choose for us, because the DavRODS address
must be known in advance (it is in `davrods.anonymous_client_addresses`). Slot *k* gets
`172.31.(250−k).0/24` and DavRODS `.10` in it; `./yoda init -i` writes the address into the
new instance's `yoda.yml` from `yoda.yml.example` (a new `@DAVRODS_IP@` placeholder), and checks
that no existing Docker network uses the subnet (`docker network inspect` over
`docker network ls -q`) before writing it.

## 6. Ports: allocation and clash detection

### Allocation by slot

`./yoda init -i NAME` takes the lowest free slot *k* ≥ 1 (slot 0 is the default instance) and
derives every default from it. All options of PR 13 still override a single value.

| Port | Slot 0 (default instance) | Slot *k* ≥ 1 | Slots 1, 2, 3 |
|---|---|---|---|
| HTTPS: portal, IdP (`--https-port`) | 443 | 8443 + 10(*k*−1) | 8443, 8453, 8463 |
| WebDAV, anonymous WebDAV | the HTTPS port, by host name | the HTTPS port, by host name | the same |
| iRODS (`--irods-port`) | 1247 | 11247 + 10(*k*−1) | 11247, 11257, 11267 |
| iRODS parallel range (opt-in, section 7) | 20000-20199 | 20000 + 200*k*, *n* ports | 20200-, 20400-, 20600- |
| debugpy (dev mode, 127.0.0.1) | 5678, 5679 | 5678 + 2*k*, +1 | 5680, 5682, 5684 |
| Subnet | 172.31.250.0/24 | 172.31.(250−*k*).0/24 | .249, .248, .247 |

Blocks of 10 leave room for PR 13's separate WebDAV ports (`--davrods-port 8444` in slot 1 does
not reach slot 2's 8453). The parallel blocks stay below 32768, the start of Linux's default
ephemeral range, for 63 instances.

The slot is recorded in `instance.env`; the instance keeps its slot (and so its ports) for its
lifetime, and a removed instance's slot is free again.

### Clash detection

One function, `port_check`, run by `./yoda init` (before it writes anything) and by `./yoda up`
(before `docker compose up`, which otherwise fails half-way with "port is already allocated").
It collects the **wanted** ports of this instance (the ports in `urls:`, `YODA_IRODS_PORT`, the
parallel range, the debug ports in dev mode) and compares them with:

1. **The other instances' configuration**, running or not: their `urls:`, `ports.env` and
   `instance.env`. A stopped instance still owns its ports; otherwise starting it later fails.
   Ranges are compared as intervals, so a single port inside another instance's parallel range
   is a clash too.
2. **What listens on the host now**, minus this instance's own containers:
   `ss -Htln` on Linux, `lsof -nP -iTCP -sTCP:LISTEN` on macOS. If neither is available, a
   warning and no check.
3. **The ephemeral range** (`/proc/sys/net/ipv4/ip_local_port_range`): a warning only, since a
   parallel range inside it can collide with outgoing connections at random.

The error names the port, what holds it (an instance name, or the process from `ss -p` when
readable), and the option that changes it:

```text
port 8453 (portal of instance test) is used by instance demo: ./yoda init -i test --https-port 8473
```

Two URLs of one instance sharing a port is allowed, as today, when their host names differ
(`edge_env` already enforces the one rule for `davrods`/`davrods_anonymous`).

## 7. The iRODS parallel transfer range

Today only port 1247 is published, and `docs/quickstart.md` tells users to use `iput -N 0` for
files over 32 MB. Publishing the parallel ports is useful (it is how iCommands move large files
fastest), but needs three things, and the third needs a spike before we commit to it.

1. **A configurable range, mapped 1:1.** iRODS picks a free port in
   `server_port_range_start`-`server_port_range_end` and tells the client its number; the client
   connects to that number. So host port = container port, and the ranges of two instances must
   not overlap. New keys in the `yoda.yml` schema, `zone.port_range_start` and
   `zone.port_range_end` (defaults 20000 and 20199, today's values), rendered by
   `provider-config.py` instead of the literals. `./yoda init -i` writes the instance's range to
   both `yoda.yml` and `YODA_IRODS_PARALLEL`, and `compose.yml` publishes
   `"${YODA_IRODS_PARALLEL}:${YODA_IRODS_PARALLEL}"` only when it is set (an override file
   `compose.parallel.yml` added to `COMPOSE_FILE` by `./yoda`, so the default stays
   "nothing published").
2. **A small range.** Each published port costs a `docker-proxy` process with Docker's default
   userland proxy, and Compose is slow with hundreds of ports. iRODS uses up to 4 ports per
   transfer (`default_number_of_transfer_threads: 4`), so 40 ports serve 10 concurrent large
   transfers, enough for a quickstart. Option: `./yoda init --irods-parallel-ports 40` (0, the
   default, keeps today's behaviour). The range is then the first 40 ports of the slot's block
   of 200.
3. **An address the client can reach (spike).** The server does not send the client its own
   IP address; it sends the canonical name of its configured host (`createSrvPortal` in
   `miscServerFunct.cpp`: `get_canonical_name(LocalServerHost->hostName->name)`). In the
   quickstart that is `provider`, which does not resolve on the client's machine. The name must
   resolve to the container inside the stack and to the Docker host outside it. Two candidates,
   to try in the spike:
   - **A network alias.** Give the provider service an alias equal to the instance's external
     iRODS host name (for example `irods.test.localhost`), and make that name the first local
     entry in `host_resolution.host_entries`, while `zone.host: provider` stays for the
     services inside. Must check which name `LocalServerHost` ends up with, and that the zone's
     resource (registered with host `provider` at bootstrap) still counts as local.
   - **`zone.host` = the external name** at bootstrap for instances with parallel transfers,
     with the same network alias so that portal, DavRODS and jobs reach it inside the stack.
     Simpler for iRODS, but it can only be chosen at `./yoda init`, like `--oidc` today.

   Either way the provider's TLS certificate needs the external name in its subjectAltName
   (`./yoda init` writes `DNS:provider,DNS:localhost` today), and the spike must run
   `iput -N 4` and `iget -N 4` from the host against two instances at once.

Until the spike is done, instances work without parallel transfers, exactly like the
quickstart today.

## 8. Host names and TLS

- **Default domain per instance: `<name>.localhost`.** `./yoda init -i test` (without
  `--domain`) gives `test.localhost`, `data.test.localhost`, `public.data.test.localhost` and
  `idp.test.localhost`. Browsers resolve every `*.localhost` name to the loopback address, so
  this needs no DNS or `/etc/hosts`, and each instance gets its own cookies, which fixes the
  shared-session problem of section 1. The ports from the slot still differ, because only one
  edge can listen on 443.
- **`--domain` per instance**, as today, for instances reached from other machines
  (`--domain test.yoda.example.org`). Each instance then needs its own DNS names; several
  instances can point at the same host address, on different ports.
- **Certificates:** each instance's Caddy issues its own `tls internal` certificates from its
  own local CA (in the `caddy` volume), so the browser warns once per instance and address, as
  today. A shared CA (trust once for all instances) would mean one Caddy CA directory mounted
  into several edges, which Caddy does not coordinate between processes; not in this plan.
- **The iRODS CA** (`config/tls/ca.crt`) is per instance, as it is generated by `init`.
  iCommands of one instance need that instance's CA.
- **One edge for all instances on 443** (a host-level proxy routing by host name/SNI to each
  instance's edge) would let every instance use port 443. It is a later option, not part of
  this plan: it adds a shared component outside any instance, and the per-port setup already
  works.

## 9. Data directories

By default an instance's data is in Docker named volumes, isolated by the project name. To put
the data of an instance in a directory of your choice (another disk, or easy to back up):

```sh
./yoda init -i big --data-dir /srv/yoda/big
```

`./yoda` then adds an override file, `compose.data.yml`, which redefines the volumes that hold
data as bind-backed local volumes, so `compose.yml` and the mounts in each service stay the
same:

```yaml
volumes:
  db:    {driver: local, driver_opts: {type: none, o: bind, device: "${YODA_DATA_DIR}/db"}}
  vault: {driver: local, driver_opts: {type: none, o: bind, device: "${YODA_DATA_DIR}/vault"}}
  ruleset-data: {driver: local, driver_opts: {type: none, o: bind, device: "${YODA_DATA_DIR}/ruleset-data"}}
```

- Only `db`, `vault` and `ruleset-data` hold data worth keeping; the others (`portal`,
  `davrods`, `*-generated`, `caddy`) are rebuilt at start and stay named volumes.
- `init` creates the directories with the owners the containers need (PostgreSQL's UID 999, the
  provider's `irods` UID), using the image, as it already does for the secrets.
- `./yoda down -v` removes the Docker volumes but **not** the data on disk; `./yoda remove`
  (below) says so and has `--purge-data` for that.
- The directory must not be inside another instance's data directory; `init` checks.

## 10. Listing and removing instances

```text
$ ./yoda instances
NAME      STATE     PORTAL                         IRODS   PARALLEL      IMAGES                   DATA
default   running   https://localhost              1247    -             yoda-*:2.1.4 (local)     volumes
test      running   https://test.localhost:8443    11247   20200-20239   ghcr.io/rwiermer 2.1.5   volumes
big       stopped   https://big.localhost:8453     11257   -             ghcr.io/rwiermer 2.1.4   /srv/yoda/big
```

The list comes from the directories (`config/`, `instances/*/`) joined with
`docker compose ls --all --format json` for the state. A Compose project named `yoda-*` without
a directory is shown as `orphan` (its configuration was deleted by hand), with how to remove it.

```sh
./yoda -i test remove            # asks you to type "test"; --yes for scripts
./yoda -i test remove --purge-data
```

`remove` runs `docker compose --profile oidc down -v --remove-orphans` for the instance,
deletes `instances/test/` and frees its slot. It keeps `--data-dir` contents unless
`--purge-data`, and never removes images (they are shared). The default instance cannot be
removed this way; `./yoda down -v` and deleting `config/` stay the way to reset it, as today.

`./yoda -i test down -v` (without `remove`) keeps working as today: an empty zone, same
configuration, same ports.

## 11. Creating an instance like another one

Instances usually differ in a few settings only. `--like` copies the settings, not the
identity:

```sh
./yoda init -i next --like default --registry ghcr.io/rwiermer --version 2.1.5
```

- Copied: `yoda.yml` (with the URLs, ports and DavRODS address replaced by the new instance's),
  `yoda.d/`, `themes/`, `images.env` (unless `--registry`/`--version` are given), and whether
  OIDC is on.
- Not copied: `secrets/`, `tls/`, `oidc/` (all generated fresh), `demo_user_password`,
  `.applied`, `dev.env`, data.

That makes "the same stack, the next version" one command, which is the most common reason to
run two instances.

## 12. Other commands

- `./yoda info` prints the instance name and, for iCommands, the `irods_environment.json`
  values of that instance (host, port, zone, CA file). A new `./yoda irods-env` writes the file,
  so switching iCommands between instances is `export IRODS_ENVIRONMENT_FILE=...`.
- `./yoda theme check` reaches the portal through `https://$(url portal)`, so it already works
  per instance.
- `./yoda dev up` in two instances at once works once the debug ports come from the slot.
- Resources: each instance needs about the memory of one quickstart (the guide asks 4 GB for
  one; to be measured for the second, the provider and PostgreSQL dominate). `./yoda init -i`
  warns when `MemAvailable` is below 2 GB per running instance.

## 13. Implementation steps

Each step is one PR and leaves the default instance unchanged; CI runs `test-quickstart.sh` as
today after every step.

1. **Variables in `compose.yml` and `$CFG` in `./yoda`** (sections 4 and 5): no new behaviour,
   only today's values as defaults. Proves the default instance is unaffected.
2. **`-i`, `instances/`, `instance.env`, slots** (sections 3, 4, 6 allocation): `init -i`,
   every command with `-i`, `<name>.localhost` default.
3. **Clash detection** (section 6) for `init` and `up`.
4. **`./yoda instances` and `./yoda remove`** (section 10), and `--like` (section 11).
5. **`--data-dir`** (section 9).
6. **Parallel transfers**: spike first (section 7, point 3), then `zone.port_range_*` in the
   `yoda-admin` schema and `provider-config.py` (with unit tests), `--irods-parallel-ports`, and
   the docs change from "use `-N 0`" to "use `--irods-parallel-ports`".
7. **Docs**: a section "Several instances on one host" in `docs/quickstart.md`, and `./yoda`'s
   help text.

### Tests

- `tests/test-quickstart.sh` gains `--instance NAME`, which runs the whole existing test against
  `-i NAME` instead of `config/`.
- A new `tests/test-instances.sh` (in the nightly run; two stacks need the time and memory):
  init and start `default` and `t1` side by side; check that both are healthy, that each
  answers on its own ports and host names, that a portal login in one does not end the session
  in the other, that `./yoda -i t1 down -v` leaves `default`'s containers and data alone, that
  `init -i t2 --https-port <a port of t1>` fails with the clash message, and that
  `./yoda -i t1 remove --yes` leaves no container, volume or network named `yoda-t1*`.
- With step 6: `iput -N 4`/`iget -N 4` of a 100 MB file from the runner against both instances
  at once, checksums compared.

## 14. Open questions

- **Parallel transfer address** (section 7, point 3): which of the two candidates works with
  iRODS 5, or whether parallel transfers stay a default-instance-only feature.
- **Location of `instances/`**: in the checkout (this plan, next to `config/`) or under
  `~/.local/share/yoda` by default. The checkout keeps everything of the quickstart in one place
  and matches `config/`; a home directory survives deleting the checkout.
- **A shared edge on 443** (section 8): worth a later plan if instances are reached from other
  machines by name and the extra ports are a problem (firewalls, URLs with ports).
