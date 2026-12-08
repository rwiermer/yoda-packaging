# Quickstart from a fresh host

This guide takes a freshly installed machine to a running Yoda quickstart stack: prerequisites,
getting the images (the released ones, or your own build), and starting the stack. It ends with development mode
(`./yoda dev up`), which [development.md](development.md) describes in depth.

Supported hosts are Ubuntu 24.04 and Rocky, Alma or RHEL 9, on x86_64. macOS works for
development with the caveats in [macOS](#macos-development-machines).

## What the quickstart needs

| Tool | Used by | Why |
|---|---|---|
| Docker Engine with the Compose v2 plugin | everything | `./yoda` runs `docker compose` |
| `git` | getting this repository; `build/build-packages.sh`, `./yoda dev up` | clones this repository, and the pinned Yoda ruleset, portal and Ansible sources |
| `bash` 4.4 or newer | `./yoda` and the build scripts | the default on Linux; macOS needs a newer one (see below) |
| Only to build the images yourself: the Docker Buildx plugin, `curl`, `sha256sum` | `build/build-images.sh`, `build/build-packages.sh` | BuildKit secrets; download and verify the upstream DavRODS package |
| Only for development mode: `make` | `./yoda dev up` and `./yoda dev sync` | compiles the ruleset's `rules-uu.re` |
| Optional: `python3` with `pytest` and `pyyaml`; `jq`; `cosign` | the `yoda-admin` unit tests; reading the provider's JSON log; verifying the released images | development, and checking signatures |

You do not need nfpm, iRODS, PostgreSQL, Python packages, OpenSSL or a web server on the host:
they all run in containers. `build/build-packages.sh` takes nfpm from its official image, pinned in
`versions.env`, and `./yoda init` makes the secrets and certificates with the tools inside the
provider image.

The host also needs:

- Network access to GitHub, Docker Hub, `ghcr.io` and `quay.io` (only for `--oidc`). To build
  the images yourself, also `packages.irods.org` and your distribution's package mirrors.
- About 4 GB of free disk space with the released images (10 GB to build them yourself, for the
  build cache), and 4 GB of RAM.
- Free TCP ports 443 and 1247 (iRODS), or the ports you choose (see [Ports](#ports)).

Docker Hub limits anonymous image pulls per IP address. If `./yoda up` or a build fails with
`429 Too Many Requests`, run `docker login` with a (free) Docker Hub account and try again.

## Install the prerequisites

### Ubuntu 24.04

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl git make

# Docker Engine from Docker's repository (Ubuntu's own docker.io lacks the Compose v2 plugin)
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources <<SRC
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
SRC
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

### Rocky, Alma or RHEL 9

```sh
sudo dnf -y install dnf-plugins-core git make
# Podman and Buildah conflict with Docker's packages; remove them if they are installed
sudo dnf -y remove podman buildah runc || true

# Docker Engine from Docker's repository (the RHEL repository works on Rocky and Alma too)
sudo dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

`curl` and `sha256sum` are part of the base system. When `dnf` asks to accept Docker's GPG key,
check that its fingerprint is `060A 61C5 1B55 8A7F 742B 77AA C52F EB6B 621E 9F35`.

### Then, on both

Start Docker, and let your user run it without `sudo`. Log out and in again (or run `newgrp
docker`) for the group to take effect. Membership of the `docker` group is equivalent to root
access on the host.

```sh
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Check the result. Each command must print a version:

```sh
docker version --format '{{.Server.Version}}'
docker compose version        # v2 or newer; the old docker-compose v1 does not work
docker buildx version
git --version && make --version | head -1
```

Get this repository:

```sh
git clone https://github.com/rwiermer/yoda-packaging.git
cd yoda-packaging
```

Behind a TLS-intercepting proxy, also set `BUILD_CA_BUNDLE=/path/ca.crt` for the build scripts
below, and give Docker itself the proxy settings
([Docker daemon proxy configuration](https://docs.docker.com/engine/daemon/proxy/)).

### Podman

The scripts call `docker` and `docker compose` and build with BuildKit secrets. Podman is not
tested with them; use Docker Engine as above.

## Get the images

The stack runs the Yoda images `yoda-provider`, `yoda-portal`, `yoda-davrods`, `yoda-public` and
`yoda-datacite-mock`. Build them from your checkout, or use the released ones with a checkout of
that release.

The images and the quickstart files of a checkout (`compose.yml`, the `./yoda` script,
`yoda.yml.example`) go together: `./yoda` runs `yoda-admin` commands in the provider image, and
`compose.yml` expects the services those images have. A checkout of `main` is usually ahead of the
last release, so on `main` build the images ([Your own build](#your-own-build)). `./yoda init
--registry` compares the commit an image was built from (its `org.opencontainers.image.revision`
label) with your checkout, and stops before it writes anything when the images' sources
(`components/`, `versions.env`) changed since.

### The released images (no build)

Each release of this repository publishes the images to the GitHub Container Registry, signed
with cosign:

| Image | Tags |
|---|---|
| `ghcr.io/rwiermer/yoda-provider` | `2.1.4`, `2.1.4-1`, `2.1` |
| `ghcr.io/rwiermer/yoda-portal` | the same |
| `ghcr.io/rwiermer/yoda-davrods` | the same |
| `ghcr.io/rwiermer/yoda-public` | the same, from the first release with publication |
| `ghcr.io/rwiermer/yoda-datacite-mock` | the same, from the first release with publication (quickstart only) |

A release from before publication has no `yoda-public` and `yoda-datacite-mock`: run
`./yoda init --registry ghcr.io/rwiermer --version <that release> --no-publication`.

The tags are: `2.1.4`, the Yoda release; `2.1.4-1`, that release in packaging release 1 (a
rebuild, for example for a security fix, gets `-2`); and `2.1`, which moves to the newest 2.1.x.

Tell `./yoda init` where to get them. It writes the choice to `config/images.env`, so every later
command (`up`, `demo`, `dev up` ...) uses the same images, and Compose pulls them on the first
`./yoda up`:

```sh
cd deploy/quickstart
./yoda init --registry ghcr.io/rwiermer --version 2.1.4
./yoda up
```

Which version to choose:

- The quickstart files belong to a release too: check out the tag of the release you run
  (`git checkout v2.1.4-1`), and use the version in its `versions.env` (`YODA_VERSION`).
- Pin an exact tag (`2.1.4` or `2.1.4-1`) for a stack that changes only when you decide. `2.1`
  gets each patch release when you next pull.

To update to newer images of the same tag (for `2.1`, the newest patch release), or after changing
`YODA_VERSION` in `config/images.env`:

```sh
./yoda compose pull
./yoda up
```

The provider upgrades the zone at start when a new ruleset needs it; `./yoda admin zone status`
shows its state.

To switch an existing `config/` between released and local images, edit `config/images.env`:
`YODA_REGISTRY=ghcr.io/rwiermer/` (with the slash) for the released images, empty for local ones.

#### Verifying the images (optional)

The release workflow signs each image with cosign (keyless, with the workflow's GitHub identity)
and attaches an SPDX SBOM as a signed attestation. Check both before you run them. Use cosign
3 or newer: cosign 2 does not find these signatures and reports "no signatures found". Install it
from the [cosign releases](https://github.com/sigstore/cosign/releases), or run its image:

```sh
cosign() { docker run --rm ghcr.io/sigstore/cosign/cosign:v3.0.5 "$@"; }
for img in provider portal davrods; do
  cosign verify "ghcr.io/rwiermer/yoda-$img:2.1.4" \
    --certificate-identity-regexp '^https://github.com/rwiermer/yoda-packaging/.github/workflows/release.yml@' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com > /dev/null && echo "yoda-$img: verified"
done
```

Each image prints "The cosign claims were validated" and "verified". To print the SBOM of one:

```sh
cosign verify-attestation --type spdxjson ghcr.io/rwiermer/yoda-provider:2.1.4 \
  --certificate-identity-regexp '^https://github.com/rwiermer/yoda-packaging/.github/workflows/release.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r '.payload' | base64 -d | jq '.predicate.packages[] | {name, versionInfo}'
```

A signature proves that the image was built and pushed by this repository's release workflow.
A tag can move to a newer image later, so to check the images you have actually pulled, verify
them by digest:

```sh
for img in provider portal davrods; do
  ref="$(docker image inspect --format '{{index .RepoDigests 0}}' "ghcr.io/rwiermer/yoda-$img:2.1.4")"
  cosign verify "$ref" \
    --certificate-identity-regexp '^https://github.com/rwiermer/yoda-packaging/.github/workflows/release.yml@' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com > /dev/null && echo "$ref: verified"
done
```

### Your own build

For a checkout of `main`, a change of your own in the images, or a version that has not been
released:

```sh
build/build-packages.sh noble    # deb packages into dist/noble (the images are built from these)
build/build-images.sh            # the images, from those packages
cd deploy/quickstart
./yoda init                      # without --registry: the images you just built
./yoda up
```

The first build takes about 10 minutes.

## Start

Whichever images you chose, `./yoda init` creates `config/` (`--oidc` adds a test identity
provider; the options for host ports are under [Ports](#ports)), and `./yoda up` starts the stack.
`./yoda up` waits until every service is healthy (a
minute or two on the first start, which bootstraps the zone; `./yoda up --no-wait` returns at
once) and then prints where to go and how to sign in:

```text
Yoda is running. The certificate is self-signed, so the browser warns once per address.
  Portal:            https://localhost
  WebDAV:            https://data.localhost  (drive mapping, rclone, Cyberduck, curl)
  Public WebDAV:     https://public.data.localhost  (anonymous, read-only)
  Published data:    https://public.localhost  (landing pages; OAI-PMH: https://public.localhost/oai/oai?verb=Identify)
  DataCite:          mock, registers nothing (./yoda logs datacite-mock)
  iRODS (iCommands): host localhost, port 1247, zone tempZone

  Sign in as:        rods (administrator)
  Its password:      cat config/secrets/irods_admin_password

  For a demo with sample users, groups and data: ./yoda demo
```

`./yoda info` prints this again at any time.

### Sign in to the portal

1. Open <https://localhost> and accept the self-signed certificate.
2. On the first visit, Anubis (the bot protection) shows a proof-of-work page for a few seconds.
3. Enter the user name `rods`, then the password from `cat config/secrets/irods_admin_password`.

`rods` is the iRODS administrator: it sees the administration pages but is in no research group,
so the research area starts empty. For something to show, add the demo content below.

Browsers resolve `*.localhost` to your own machine. To reach the stack from other machines, run
`./yoda init --domain yoda.example.org` (on a fresh `config/`) and point the DNS names
`yoda.example.org`, `data.yoda.example.org`, `public.data.yoda.example.org` and
`public.yoda.example.org` at the host.

### Ports

By default the portal and both WebDAV addresses share port 443 (told apart by their host names),
and iRODS uses port 1247. Each can have a host port of its own, chosen at `./yoda init`:

```sh
./yoda init --https-port 8443 --davrods-port 8444 --davrods-anonymous-port 8445 --public-port 8446 --irods-port 11247
./yoda up
```

| Option | Default | What listens there |
|---|---|---|
| `--https-port` | 443 | the portal (and the test IdP with `--oidc`) |
| `--davrods-port` | the `--https-port` | WebDAV |
| `--davrods-anonymous-port` | the `--davrods-port` | anonymous read-only WebDAV |
| `--public-port` | the `--https-port` | published data: landing pages and OAI-PMH |
| `--irods-port` | 1247 | iRODS, for iCommands and other iRODS clients |

`./yoda init` prints the ports, and `./yoda up` and `./yoda info` print the addresses with them.
Nothing listens on the ports you did not choose.

Where they are kept, so you can change them later:

- **Portal and WebDAV:** in the URLs in `config/yoda.yml`, as `host:port` (no port means 443).
  Yoda itself uses these URLs, for example to show the WebDAV address in the portal and as
  DavRODS's server name, so the port belongs there. The TLS edge listens on the port in each URL and
  publishes it on the host. Change a URL and run `./yoda up`: it sees that `yoda.yml` changed and
  restarts the services that use it.

  ```yaml
  urls:
    portal: yoda.example.org:8443
    davrods: yoda.example.org:8444            # the same host name works, on another port
    davrods_anonymous: yoda.example.org:8445
    public: yoda.example.org:8446
  ```

  Two URLs may share a port only if their host names differ. With one host name and three ports,
  as above, you need a single DNS name.
- **iRODS:** `YODA_IRODS_PORT` in `config/ports.env`. Inside the stack iRODS stays on 1247; only
  the host port changes. Change it and run `./yoda up`.

Things to know:

- iCommands connect to the host port, for example `"irods_port": 11247` in
  `irods_environment.json`. The portal's *Data transfer* page shows port 1247 whatever you choose:
  that page is fixed in the upstream portal.
- Only port 1247 of iRODS is published, not its parallel transfer ports (20000-20199). For files
  larger than 32 MB, use `iput -N 0` and `iget -N 0` (a single stream over the iRODS port), or WebDAV.
- With `--oidc`, choose the ports at `./yoda init`: the test identity provider's configuration
  contains the portal port. To change it later, start over with a fresh `config/`.
- Ports below 1024 need Docker's default rootful setup, which this guide installs.
- The earlier `YODA_HTTPS_PORT=8443 ./yoda init` still works: it is the default of `--https-port`.

### When it does not start

- `./yoda up` reports a service as unhealthy: `./yoda logs provider` shows each startup step
  (`[yoda-provider] ...`), and `./yoda admin check --zone` reports the configuration, secrets and
  zone state.
- `port is already allocated`: another service uses one of the ports. Choose other ports (see
  [Ports](#ports)).
- The browser shows "502" or "connection refused" right after a start: the portal is still
  starting; wait until `./yoda up` has returned.

## A demo instance

```sh
./yoda demo
```

This adds content for a demonstration. It is idempotent, so you can run it again at any time,
and it only adds: nothing that exists is changed or removed.

| User | Role in the demo |
|---|---|
| `researcher` | member of `research-demo-project` and `research-demo-lab`: uploads data, fills in metadata, submits to the vault |
| `viewer` | read-only member of `research-demo-project` |
| `groupmanager` | manager of both research groups: adds and removes members in the group manager |
| `datamanager` | data manager of the `demo` category (`datamanager-demo`): accepts or rejects vault submissions |

All four have the password in `config/demo_user_password`. `research-demo-project` holds sample
data, uploaded as `researcher`: a `README.md` and two experiment folders with a CSV of
measurements, a protocol and, in `experiment-01`, an image. `experiment-01` already has valid
metadata, so you can submit it right away.

A demo walk-through, best with two browser windows (or a private window) for the two users:

1. **Researcher.** Sign in as `researcher`. Open *Research*, then `research-demo-project`, and
   browse the files. View `experiment-01/overview.png` from its menu, download a CSV, and upload
   a file of your own.
2. **Metadata.** Open `experiment-01` and choose *Metadata*: the form is filled in. Edit a field
   and save; the form checks it against the group's metadata schema.
3. **Submit.** On `experiment-01`, choose *Submit*. The folder is now locked for changes.
4. **Data manager.** Sign in as `datamanager` and open the same folder: *Accept* it (or
   *Reject* it to show the way back).
5. **Vault.** Within a minute, the jobs service copies the accepted folder into
   `vault-demo-project`. Open *Vault* as `researcher` to see the archived copy, its metadata and its
   provenance.
6. **Publication.** In the vault, as `researcher`, choose *Submit for publication* and accept the
   terms; as `datamanager`, *Approve* it. Within a minute the package is *Published*: it has a DOI
   (from the DataCite mock), a landing page on <https://public.localhost> and a record in OAI-PMH.
   `./yoda demo` publishes `experiment-01` this way too and prints its DOI and landing page.
7. **Groups.** Sign in as `groupmanager`, open *Group Manager* and add `viewer` to
   `research-demo-lab`, or change a member's role.
8. **WebDAV.** Mount <https://data.localhost> as a network drive (or use Cyberduck or rclone) as
   `researcher`: the same folders appear under `research-demo-project`.

Things to know:

- Published data is public and permanent in a real Yoda; in the quickstart it lives in the stack's
  volumes and goes with `./yoda down -v`.
- With `./yoda init --oidc`, the zone uses PAM instead of native passwords, so the demo users'
  passwords are not checked the same way and are not tested in that mode. `./yoda demo` then also adds the OIDC test
  user `researcher@yoda.test` to `research-demo-project`. Sign in with that user for the demo
  (password in `config/secrets/oidc_test_user_password`).
- To start over with an empty zone: `./yoda down -v`, then `./yoda up` and `./yoda demo`. The
  `-v` removes all data in the stack.
- One stack per host: `./yoda init` stops when a stack exists already (its containers or data
  volumes, also from another checkout or directory), because its zone keeps the passwords of the
  `config/` that made it. Use that `config/`, or remove the old stack with `./yoda down -v`.

### Publication

`./yoda init` turns publication on by default and writes it into
`config/yoda.d/30-publication.yml`. Four more services run then:

| Service | What it does |
|---|---|
| `public` | the public web server: landing pages and OAI-PMH (moai), behind Anubis and the TLS edge |
| `public-harvest` | reads new metadata into the OAI-PMH database every minute |
| `public-inbox` | the SSH inbox the provider copies landing pages and metadata to; both SSH keys are pinned |
| `datacite-mock` | answers the DataCite REST API; it registers nothing, and its DOIs use the placeholder prefix `10.0000` |

Options of `./yoda init`:

- `--no-publication`: no public host and no DataCite; the vault is the end of the line.
- `--datacite test`: real DOIs on DataCite's test system (<https://doi.test.datacite.org>, free,
  DOIs there do not resolve). It asks for your test repository ID, prefix and password, or reads
  them from `DATACITE_USERNAME`, `DATACITE_PREFIX` and `DATACITE_PASSWORD`. The password goes to
  `config/secrets/datacite_password`.

To turn publication off later, set `enabled: false` in `config/yoda.d/30-publication.yml` (or
remove the file) and run `./yoda up`. Production DataCite is for real deployments, set up as in
[configuration.md](configuration.md#publication).

### Stop and remove

`./yoda down` stops the stack; your data stays in Docker volumes and is there again after the
next `./yoda up`. `./yoda down -v` removes the volumes too, and with them all data.

## iRODS plugins

`./yoda plugin add audit-amqp`, then `./yoda up`: the provider runs with the iRODS audit plugin and
a RabbitMQ broker receives its messages. Other plugins, your own packages and the settings:
[plugins.md](plugins.md).

## Development mode

To work on the ruleset, the portal or `yoda-admin`, you need `make` (installed above) and, for
the `yoda-admin` unit tests, Python 3 with `pytest` and `pyyaml`:

```sh
sudo apt-get install -y python3-pytest python3-yaml jq           # Ubuntu 24.04
sudo dnf -y install python3-pip jq && pip3 install --user pytest pyyaml   # Rocky, Alma or RHEL 9
```

Then, in `deploy/quickstart/`:

```sh
./yoda dev up       # clones the pinned ruleset and portal into src/ and starts the stack with them
```

The edit loop, debugging and tests are in [development.md](development.md).

## macOS development machines

The images are x86_64 only, and the stack has been tested only on Linux. On a Mac it is expected
to run under Docker Desktop, but this guide's steps are not verified there:

- Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/). It
  includes Compose v2 and Buildx. On Apple silicon, turn on "Use Rosetta for x86_64/amd64
  emulation" in its settings, and give it at least 4 GB of memory.
- Install the command line tools and a current bash with [Homebrew](https://brew.sh). macOS ships
  bash 3.2, and with it `./yoda up` stops with "unbound variable":

  ```sh
  xcode-select --install                 # git and make
  brew install bash coreutils            # bash 5; sha256sum for build/build-packages.sh
  ```

  Open a new terminal and check that `bash --version` reports 5.x.
- On Apple silicon, build and run the x86_64 images:

  ```sh
  export DOCKER_DEFAULT_PLATFORM=linux/amd64
  ```

  Without it, the package build and the image build use arm64 base images, and the image build
  fails on the x86_64-only iRODS packages.
- Keep the repository under your home directory, which Docker Desktop shares with containers by
  default.

Everything runs under emulation on Apple silicon, so expect the build and the stack to be
several times slower than on Linux.
