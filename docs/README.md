# Yoda packaging: user manual

> **Unofficial prototype.** This repository is not an official part of Yoda and is not supported
> by the Yoda development team at Utrecht University. It is a prototype: interfaces, packages and
> configuration may still change without notice. For a supported Yoda, use the upstream
> [Yoda](https://github.com/UtrechtUniversity/yoda) repository and its Ansible playbook.

This manual covers running Yoda from the packages, images and Ansible collection in this
repository. Read the first two chapters in order; after that, go to the chapter for the way you
run Yoda. Each chapter is one file in `docs/`, and the reference chapters are shared, so nothing
is described twice.

## Part I: Getting started

1. [Architecture](architecture.md): what is built from what, how configuration flows, what runs where.
2. [Quick start](quickstart.md): a complete Yoda on one Docker host in about ten minutes, with
   demo data, publication and an optional test identity provider.

## Part II: Running Yoda

3. [Packages](packages.md): the deb/rpm packages by hand, on Ubuntu 24.04 and EL9, for sites
   that use their own configuration management.
4. [Container images](images.md): the images outside the quickstart: roles, mounts, ports, health,
   site images with plugins, verifying signatures.
5. [Ansible](ansible.md): the `yoda.deploy` collection, from inventory to day-two operations,
   on one host or with a separate public host.

## Part III: Configuring Yoda

6. [Configuration](configuration.md): every setting, where it lives and what applies it.
7. [Portal themes](portal-themes.md): develop, test and ship a theme.
8. [iRODS plugins](plugins.md): the plugin catalog, enabling plugins, your own plugins, iRODS upgrades.

## Part IV: Production

9. [Production](production.md): topology, security, hardening, backups, monitoring, updates and
   recovery, with the recommended settings for a production zone.
10. [Hardening](hardening.md): the host settings of the Yoda playbook and where each one is now:
    on by default, the opt-in `yoda.deploy.hardening` role, or a checklist for hosts without Ansible.
11. [Migrating](migrating.md): from a zone the upstream Yoda playbook set up.

## Part V: Working on Yoda

12. [Development](development.md): live-reload development of the ruleset, portal and `yoda-admin`.
13. [Releasing](releasing.md): versions, tags, the signed repository and images.

## Conventions

- `/etc/yoda` is the configuration directory on a host. In the quickstart it is
  `deploy/quickstart/config/`, mounted into every container.
- Commands shown as `yoda-admin ...` run as root on a host. In the quickstart, prefix them with
  `./yoda admin`. Commands that talk to iRODS (`zone ...`) run as the iRODS service account:
  `sudo -u irods yoda-admin zone status`.
- Version numbers in examples (2.1.4, iRODS 5.0.2) are those of the current release; the pinned
  versions are in `versions.env`.
