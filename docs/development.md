# Developing and debugging Yoda with the packaging

This guide is for working on the Yoda ruleset, the portal and this repository's `yoda-admin`
and package scripts. It sets up a loop where an edit is live in seconds, with no package or
image build, on the same images that ship.

The setup is the quickstart stack in development mode. `./yoda dev up` mounts your source
trees read-only over the packaged code in the provider, jobs, portal and DavRODS containers.
Everything else stays as it ships: iRODS 5, PostgreSQL, the vendored Python dependencies, the
portal virtualenv, the TLS edge and the configuration that `yoda-admin` renders from
`config/yoda.yml`. A change that works here therefore behaves the same once it is packaged.

## What you need

- Docker with Compose v2 and Buildx, `git` and `make`. How to install them on Ubuntu, Rocky/RHEL 9
  and macOS: [quickstart.md](quickstart.md#install-the-prerequisites).
- To build packages and images, nothing more: `build/build-packages.sh` runs nfpm from its official
  image, pinned in `versions.env`.
- `python3` with `pytest` and `pyyaml` for the `yoda-admin` unit tests.
- Optional: an editor with a Debug Adapter Protocol client, such as VS Code with the Python extension.

## One-time setup

```sh
build/build-packages.sh noble && build/build-images.sh   # the images of this checkout, once
cd deploy/quickstart
./yoda init                 # config/: yoda.yml, secrets, TLS
./yoda dev up               # clones the pinned ruleset and portal into src/, starts the stack
```

Development mode mounts your trees over the images, so an edit to the ruleset, the portal or
`yoda-admin` needs no rebuild. Build the images again when you change what is inside them (the PAM
stack, DavRODS, the vendored Python packages). On a checkout of a release, the released images do
instead of the build: `./yoda init --registry ghcr.io/rwiermer`
([quickstart.md](quickstart.md#get-the-images)).

`./yoda dev up` clones `yoda-ruleset` and `yoda-portal` at the refs pinned in `versions.env` into
`deploy/quickstart/src/` (git-ignored). If you already have clones, point to them instead:

```sh
./yoda dev up --ruleset ~/src/yoda-ruleset --portal ~/src/yoda-portal
```

Your clones should be at, or close to, the pinned release. The images contain the iRODS version and
the Python dependencies of that release.

Then open <https://localhost> and sign in as `rods`. The password is in
`config/secrets/irods_admin_password`. If port 443 is taken, run `./yoda init --https-port 8443`
(other ports: [quickstart.md](quickstart.md#ports)). On the first visit, Anubis shows its proof-of-work page once.

`./yoda dev up` also runs a `sync` step on each tree. This step does what the package build does,
but in place. It compiles `rules-uu.re`, links `rules_uu.cfg` and `flask.cfg` to the files that
`yoda-admin` renders, and writes a `VERSION` file of `<release>-dev`. All of these are ignored by
git (`VERSION` is added to `.git/info/exclude`), so `git status` stays clean.

Development mode is remembered in `config/dev.env`. After that, `./yoda up`, `logs`, `admin`
and `compose` all use the development override (`deploy/quickstart/compose.dev.yml`). To go back to the
packaged code, run `./yoda dev off`.

## The edit loop

| You edit | Then | Live after |
|---|---|---|
| Ruleset Python (`*.py`) | nothing | the next iRODS connection. The portal keeps one connection per signed-in session and replaces it after 60 s idle, so sign in again or wait a minute. |
| Ruleset rule language (`*.r`) | `./yoda dev sync` | about 3 s. It recompiles `rules-uu.re` and sends iRODS a SIGHUP, which reloads the rule engines without restarting the container. |
| Portal Python | nothing | about 1 s. mod_wsgi restarts the portal process (`--reload-on-changes`), and you need to sign in again. |
| Portal templates | nothing | the next request (`TEMPLATES_AUTO_RELOAD`) |
| Portal static files (CSS, JS) | nothing (rebuild a JS bundle with `npm` as upstream describes) | the next request |
| `yoda-admin` (`components/yoda-admin/yoda_admin/`) | nothing for commands (`./yoda admin ...`). For what runs at container start, such as rendering: `./yoda compose restart <service>` | the next command or restart |
| `components/images/provider/entrypoint.sh`, `components/packages/ruleset/yoda-ruleset-enable` | `./yoda compose restart provider` | the restart |
| `components/packages/ruleset/core.py` | nothing | the next iRODS connection |
| `config/yoda.yml` | `./yoda compose restart provider jobs portal davrods` | the restart (each container renders its config at start) |
| Ruleset `requirements.txt`, portal `requirements.txt`, iRODS version | rebuild the packages and images (see below) | the new images |

A portal theme (logo, colours, home page text, template overrides) needs none of this: see
[portal-themes.md](portal-themes.md) for `./yoda theme`, which also tests a theme on every page.

Two settings make the portal reload. Both are on only when `environment: development`, which the
quickstart's `yoda.yml` already sets. They are the mod_wsgi `--reload-on-changes` flag and
`TEMPLATES_AUTO_RELOAD` in `flask.cfg`. With any other environment, the portal runs exactly as in
production.

Things that are not mounted come from the images: the PAM stack (`yoda-pam`), the DavRODS module
and HTML templates, and the vendored Python packages. Changing those needs a package build.

## Logs

Every component logs to its container's stdout:

```sh
./yoda logs provider portal          # follow; Ctrl-C to stop
./yoda logs jobs                     # scheduled jobs
```

The provider runs `irodsServer --stdout`, which writes one JSON object per line. This shows the
rule engine messages only, which is where `log.write(ctx, ...)` and `writeLine("serverLog", ...)`
output goes, without the connection noise:

```sh
./yoda compose logs -f --no-log-prefix provider | jq -Rr 'fromjson? | select(.log_category=="rule_engine")
  | select(.log_message | test("Agent process started") | not) | "\(.server_timestamp) \(.log_message)"'
```

Portal tracebacks and `print()` output show up in `./yoda logs portal` as `[wsgi:error]` lines.
The access log is in the same stream.

## Attaching a debugger

Both the ruleset (inside the iRODS agent process) and the portal (inside the mod_wsgi process)
can stop at a breakpoint for a Debug Adapter Protocol client such as VS Code or nvim-dap.

```sh
./yoda dev debugpy      # once: debugpy + yoda_debug.py into config/dev/python (mounted, no restart)
```

Put this where you want to stop:

```python
import yoda_debug; yoda_debug.breakpoint()
```

The request then waits until a debugger attaches. Attach to `localhost:5678` for the ruleset or
`localhost:5679` for the portal. For VS Code, `.vscode/launch.json`:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "Yoda ruleset (provider)",
      "type": "debugpy", "request": "attach",
      "connect": {"host": "localhost", "port": 5678},
      "pathMappings": [{"localRoot": "${workspaceFolder}/quickstart/src/yoda-ruleset", "remoteRoot": "/etc/irods/rules_uu"}],
      "justMyCode": false
    },
    {
      "name": "Yoda portal",
      "type": "debugpy", "request": "attach",
      "connect": {"host": "localhost", "port": 5679},
      "pathMappings": [{"localRoot": "${workspaceFolder}/quickstart/src/yoda-portal", "remoteRoot": "/usr/share/yoda/portal"}],
      "justMyCode": false
    }
  ]
}
```

Things to know:

- The ruleset path inside iRODS is `/etc/irods/rules_uu`, the link `yoda-ruleset-enable` makes. The
  debugger reports frames under that path, so map that, not `/usr/share/yoda/ruleset`.
- iRODS runs one agent process per client connection. The first agent that reaches
  `yoda_debug.breakpoint()` owns port 5678 until its connection ends. Another agent that reaches
  it meanwhile logs `cannot listen` and carries on.
- `breakpoint()` waits for a debugger every time it runs while none is attached, and the portal
  request hangs until then. Remove the line when you are done, or use `breakpoint(wait=False)`.
- The ports are published on 127.0.0.1 only, and only in development mode.

For a quick check without the portal or a debugger, call a rule directly with `irule`. The
Python rules (`rule_*`) can be called from the rule language:

```sh
./yoda compose exec -u irods provider irule -r irods_rule_engine_plugin-irods_rule_language-instance \
  '*out = ""; rule_user_exists("rods", *out); writeLine("stdout", *out)' null ruleExecOut
```

## Running the tests

```sh
# yoda-admin (this repository): fast, no containers
python3 -m pytest -q components/yoda-admin/tests

# Upstream unit tests, inside the running containers, so they use the release's Python and dependencies
./yoda dev test                      # ruleset and portal unit tests
./yoda dev test ruleset | portal

# Ruleset integration tests (rules against the running zone), by name or prefix
./yoda dev test integration 'util.collection.*'
```

Many integration tests expect Yoda's test data, which the upstream development VM and Docker setup
load. The quickstart has no such data, so expect failures in tests that need it. The full suite
stops with `RULE_ENGINE_ERROR` on the quickstart, so run the tests by prefix.

For this repository, CI runs the following on every push. They run locally the same way:

```sh
bash -n build/*.sh tests/*.sh tests/ansible/*.sh components/images/*/entrypoint.sh deploy/quickstart/yoda deploy/quickstart/demo/*.sh components/packages/*/*.sh
python3 tests/check-versions.py
tests/test-packages.sh noble             # install, configure, run and remove the packages in a clean container
tests/test-quickstart.sh [--oidc]        # end to end through the TLS edge
build/make-repo.sh /tmp/repo && tests/test-ansible.sh noble /tmp/repo   # the VM flavor
```

`tests/test-quickstart.sh` starts from a clean slate: it runs `docker compose down -v` and deletes
`deploy/quickstart/config/`. That removes your development stack, its data and `config/dev.env`. Your
source trees in `src/` are kept. Afterwards, run `./yoda init` and `./yoda dev up` again.

## From a change to a package

**Changes in this repository** (`components/`, `build/`): build and test as CI
does, then open a pull request.

```sh
build/build-packages.sh noble && build/build-images.sh
./yoda dev off                     # the stack now runs your freshly built images
tests/test-packages.sh noble
```

If you started from the released images, first set `YODA_REGISTRY=` (empty) in
`deploy/quickstart/config/images.env`, so `./yoda` uses the images you built rather than the released ones.

**Changes to the ruleset or the portal** belong upstream. Commit on a branch in your clone, push
it to your fork and open a pull request against `UtrechtUniversity/yoda-ruleset` or `yoda-portal`.
Before that, you can test the change as a package. `YODA_RULESET_SRC` and `YODA_PORTAL_SRC` make
the build take a working tree instead of the pinned ref:

```sh
YODA_RULESET_SRC=deploy/quickstart/src/yoda-ruleset YODA_PORTAL_SRC=deploy/quickstart/src/yoda-portal \
  build/build-packages.sh noble
build/build-images.sh
cd deploy/quickstart && ./yoda dev off    # run the stack on the packages built from your trees
```

This build skips the files the `sync` step adds to a tree. Such packages carry the normal release
number, so use them only for local testing and never publish them.

Once upstream has tagged a release with your change, pin it:

```sh
build/update-upstream.sh v2.1.5   # updates versions.env; then build and run the tests
```

To ship from a fork before upstream releases, set `YODA_UPSTREAM` in `versions.env` to your
GitHub organisation and the refs to a tag there. `build-packages.sh` clones into `.cache/src` once
per repository, so delete `.cache/src` after changing `YODA_UPSTREAM`.

## When something does not work

- **`run ./yoda dev up`** from Compose: `config/dev.env` is missing or points to a tree that no
  longer exists. Run `./yoda dev up` again.
- **Permission denied inside a container**: the containers read your trees as other users
  (`irods`, UID 10001 for the portal). Files need to be world-readable, and directories
  world-searchable, as with a default umask of 022.
- **A rule change has no effect**: for `.r` files, run `./yoda dev sync`. For Python, the
  connection may be one the portal still holds: sign in again. To check what iRODS has loaded:
  `./yoda compose exec provider ls -l /etc/irods/rules_uu/`.
- **The portal returns 500 after an edit**: a syntax or import error. The traceback is in
  `./yoda logs portal`.
- **The provider is unhealthy after a restart**: read `./yoda logs provider`. The entrypoint
  logs each step (`[yoda-provider] ...`), and `./yoda admin check --zone` reports the
  configuration, secrets, versions and zone state.
