# Quickstart from a fresh host

This guide takes a freshly installed machine to a running Yoda quickstart stack: prerequisites,
building the packages and images, and starting the stack. It ends with development mode
(`./yoda dev up`), which [development.md](development.md) describes in depth.

Supported hosts are Ubuntu 24.04 and Rocky, Alma or RHEL 9, on x86_64. macOS works for
development with the caveats in [macOS](#macos-development-machines).

## What the quickstart needs

| Tool | Used by | Why |
|---|---|---|
| Docker Engine with the Compose v2 and Buildx plugins | everything | `./yoda` runs `docker compose`; `build/build-images.sh` builds with BuildKit secrets; `build/build-packages.sh` builds in a clean distro container |
| `git` | `build/build-packages.sh`, `./yoda dev up` | clones the pinned Yoda ruleset, portal and Ansible sources |
| `curl`, `sha256sum`, `tar` | `build/install-nfpm.sh`, `build/build-packages.sh` | download and verify nFPM and the upstream DavRODS package |
| `nfpm` | `build/build-packages.sh` | builds the deb and rpm packages; `build/install-nfpm.sh` installs the pinned release |
| `make` | `./yoda dev up` and `./yoda dev sync` | compiles the ruleset's `rules-uu.re` |
| `bash` 4.4 or newer | `./yoda` and the build scripts | the default on Linux; macOS needs a newer one (see below) |
| Optional: `python3` with `pytest` and `pyyaml`; `jq` | the `yoda-admin` unit tests; reading the provider's JSON log | only for development |

You do not need iRODS, PostgreSQL, Python packages, OpenSSL or a web server on the host: they all
run in containers, and `./yoda init` makes the secrets and certificates with the tools inside the
provider image.

The host also needs:

- Network access to GitHub, Docker Hub, `ghcr.io`, `quay.io` (only for `--oidc`) and
  `packages.irods.org`, plus your distribution's package mirrors during the image build.
- About 10 GB of free disk space for the images, build cache and data, and 4 GB of RAM.
- Free TCP ports 443 (or the port in `YODA_HTTPS_PORT`) and 1247 (iRODS).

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
sudo dnf -y install dnf-plugins-core git make tar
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

Get this repository and install the pinned nFPM. `build/install-nfpm.sh` puts it in
`~/.local/bin`; Ubuntu adds that directory to `PATH` at your next login if it exists, and on other
systems you add it yourself:

```sh
git clone https://github.com/rwiermer/yoda-packaging.git
cd yoda-packaging
build/install-nfpm.sh
export PATH="$HOME/.local/bin:$PATH"   # add to ~/.bashrc to keep it
nfpm --version
```

Behind a TLS-intercepting proxy, also set `BUILD_CA_BUNDLE=/path/ca.crt` for the build scripts
below, and give Docker itself the proxy settings
([Docker daemon proxy configuration](https://docs.docker.com/engine/daemon/proxy/)).

### Podman

The scripts call `docker` and `docker compose` and build with BuildKit secrets. Podman is not
tested with them; use Docker Engine as above.

## Build and start

```sh
build/build-packages.sh noble    # deb packages into dist/noble (the images are built from these)
build/build-images.sh            # yoda-provider, yoda-portal and yoda-davrods images
cd quickstart
./yoda init                      # config/: yoda.yml, secrets, TLS; --oidc adds a test IdP
./yoda up
```

The first build takes about 10 minutes. `./yoda up` returns at once; the provider needs about a
minute to bootstrap the zone. Follow it with `./yoda logs provider`, and check it with:

```sh
./yoda compose ps                # db, provider, jobs, portal and davrods become "healthy"
./yoda admin check --zone
```

Then open:

- <https://localhost>: the portal. Sign in as `rods`; the password is in
  `config/secrets/irods_admin_password`. On the first visit, Anubis shows its proof-of-work page once.
- <https://data.localhost>: WebDAV, and <https://public.data.localhost>: anonymous read-only WebDAV.

The certificate is self-signed, so the browser warns once per name. Browsers resolve
`*.localhost` to your own machine. For another host name, run `./yoda init --domain
yoda.example.org` and point the DNS names `yoda.example.org`, `data.yoda.example.org` and
`public.data.yoda.example.org` at the host.

If port 443 is taken, set `YODA_HTTPS_PORT=8443` (export it, or prefix both `./yoda init` and
`./yoda up`) and use `https://localhost:8443`.

To stop the stack, run `./yoda down`. Your data stays in Docker volumes. `./yoda down -v`
removes the volumes too.

## Development mode

To work on the ruleset, the portal or `yoda-admin`, you need `make` (installed above) and, for
the `yoda-admin` unit tests, Python 3 with `pytest` and `pyyaml`:

```sh
sudo apt-get install -y python3-pytest python3-yaml jq           # Ubuntu 24.04
sudo dnf -y install python3-pip jq && pip3 install --user pytest pyyaml   # Rocky, Alma or RHEL 9
```

Then, in `quickstart/`:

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
  brew install bash coreutils            # bash 5; sha256sum for build/install-nfpm.sh
  ```

  Open a new terminal and check that `bash --version` reports 5.x.
- On Apple silicon, build and run the x86_64 images:

  ```sh
  export DOCKER_DEFAULT_PLATFORM=linux/amd64
  ```

  Without it, the package build and the image build use arm64 base images, and the image build
  fails on the x86_64-only iRODS packages.
- `build/install-nfpm.sh` installs the Linux nFPM on purpose: it runs inside the build container.
  So `nfpm --version` fails on the Mac itself; that is expected.
- Keep the repository under your home directory, which Docker Desktop shares with containers by
  default.

Everything runs under emulation on Apple silicon, so expect the build and the stack to be
several times slower than on Linux.
