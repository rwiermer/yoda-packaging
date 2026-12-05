# Container images

The images install the same packages a VM gets (Ubuntu 24.04 base), so a container and a VM of
the same release run the same code and read the same `/etc/yoda`. The quickstart's
`deploy/quickstart/compose.yml` is the complete, tested example of every mount and setting
below; use it as the template for your own Compose files or Kubernetes manifests.

## The images

| Image | Runs | User | Ports (container) | Health |
|---|---|---|---|---|
| `yoda-provider` | iRODS 5 provider with the Yoda ruleset and PAM stack. With `YODA_ROLE=jobs`: the scheduled jobs | root entrypoint, iRODS as `irods` | 1247, 20000-20199 | iRODS answers and the zone is at the packaged version |
| `yoda-portal` | The portal (mod_wsgi-express) | 10001 | 8080 | `/user/gate` answers |
| `yoda-davrods` | DavRODS in its own httpd | 10002 | `davrods.listen` / `anonymous_listen` (quickstart: 8080 and 8090) | 8080 asks for authentication |
| `yoda-public` | `YODA_ROLE=web`: landing pages and OAI-PMH; `harvest`: loads new metadata every 5 minutes (`YODA_HARVEST_INTERVAL`, seconds); `inbox`: sshd for the publication inbox | 10003 | web 8080, inbox 2222 | per role |
| `yoda-datacite-mock` | A DataCite stand-in for tests and the quickstart; never in production | | 8080 | |

Released images are at `ghcr.io/rwiermer/yoda-<name>`, tagged with the Yoda release (`2.1.4`),
the release with its packaging release (`2.1.4-1`) and the channel (`2.1`, moves with patch
releases). Pin an exact tag in production and move it on purpose. They are signed with cosign
and carry an SBOM attestation: verify them as in [quickstart.md](quickstart.md#verifying-the-images-optional).

## What every container needs

Each container renders its configuration from `/etc/yoda` when it starts. Mount:

| Path | From | Provider, jobs | Portal | DavRODS | Public |
|---|---|---|---|---|---|
| `/etc/yoda/yoda.yml`, `/etc/yoda/yoda.d/` | your configuration, read-only | yes | yes | yes | yes |
| `/etc/yoda/secrets/` | the secrets, read-only (or Docker/Kubernetes secrets at `/run/secrets/<name>`) | all | `flask_secret_key`, `oidc_client_secret` | | inbox: `public_inbox_host_key` |
| `/etc/yoda/tls/` | the provider's certificate, key, DH parameters and CA | all | `ca.crt` | `ca.crt` | |
| `/etc/yoda/themes/` | site portal themes | | optional | | |
| `/etc/yoda/plugins/` | site plugin catalog entries | optional | | | |

A secret file must be readable by the container's user: the portal runs as UID 10001 and the
public inbox as 10003, so give those files that owner and mode 0600. The provider reads its
secrets as root.

State, on volumes:

| Container | Volume | Holds |
|---|---|---|
| provider | `/var/lib/irods/Vault` | the default resource's data: **the data of the zone** |
| provider | `/var/lib/yoda/ruleset` | the data access token database, pregenerated data |
| portal | `/var/lib/yoda/portal`, `/etc/yoda/generated/portal` | sessions, admin settings; the rendered `flask.cfg` |
| davrods | `/var/lib/yoda/davrods`, `/etc/yoda/generated/davrods` | the lock database; the rendered `httpd.conf` |
| public | `/var/www/landingpages`, `/var/www/moai/metadata`, `/var/lib/yoda/public` | published landing pages, metadata, the OAI-PMH database (shared between the three roles as in the quickstart) |

Everything else in the provider comes from the catalog database and `/etc/yoda`: a re-created
provider container finds its zone in the catalog and configures itself to match. Give the
provider 100 MB of shared memory (`shm_size`); the iRODS rule language needs more than Docker's
default.

Containers other than the provider run read-only, without capabilities and with
`no-new-privileges`; the portal and public web also need an executable `/tmp` (tmpfs). Copy those
settings from `compose.yml`.

## Environment

| Variable | Image | Default | Meaning |
|---|---|---|---|
| `YODA_ROLE` | provider | `provider` | `jobs`: the scheduled jobs against the provider (one container per zone) |
| `YODA_ZONE_UPGRADE` | provider | `1` | `0`: do not run `zone upgrade` at start (run it yourself) |
| `YODA_ROLE` | public | `web` | `web`, `harvest` or `inbox` |
| `YODA_HARVEST_INTERVAL` | public | `300` | seconds between harvests |

There are no other settings in the environment: everything is in `yoda.yml`, the same as on a VM.

## Starting a zone

1. A PostgreSQL database for the catalog (role, database and `standard_conforming_strings = off`,
   see [packages.md](packages.md#3-the-catalog-database)), with its password as the secret
   `icat_db_password`.
2. `/etc/yoda` with `yoda.yml`, secrets and TLS files. `yoda-admin` in any image creates the
   secrets for you: `docker run --rm -v $PWD/config:/etc/yoda --entrypoint yoda-admin
   ghcr.io/rwiermer/yoda-provider:2.1.4 secrets init`.
3. Start the provider. On an empty catalog it runs the iRODS setup, then `zone upgrade`; it reports
   healthy when the zone is at the packaged version (allow five minutes on the first start).
4. Start jobs, portal, DavRODS and, for publication, the three public roles; put your TLS proxy
   and Anubis in front of portal, DavRODS and the public web role.

An upgrade is a new tag: re-create the containers. The provider runs the new migrations at start.
After a change in `/etc/yoda`, restart the containers that read it.

## A provider with iRODS plugins

The release image has Yoda's own microservices. For other plugins, such as the audit plugin,
build a site image on top of it (a three-line Dockerfile) and enable the plugin in `yoda.yml`:
[plugins.md](plugins.md#images-built-from-this-repository). A provider whose `yoda.yml` enables a
plugin the image does not have refuses to start and names it.

## Building the images yourself

```sh
build/build-packages.sh noble          # the packages, into dist/noble
build/build-images.sh [registry/]      # the images, from those packages
build/scan-images.sh [--gate]          # Trivy: report, or fail on fixable critical findings
```

`BUILD_CA_BUNDLE=/path/ca.crt` adds a CA for a TLS-intercepting proxy during the build only.
