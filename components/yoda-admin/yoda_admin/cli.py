"""yoda-admin command line."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from typing import Any, Dict, List

import yaml

from . import __version__, check, davrods, jobs, paths, plugins, portal, provider, public, render, secrets, zone
from . import config as cfgmod


def installed_components() -> List[str]:
    found = [c for c in ("ruleset", "portal", "davrods", "pam", "public")
             if os.path.exists(paths.p(f"/usr/share/yoda/{c}/VERSION"))]
    if "ruleset" in found:
        found.insert(1, "irods")       # the provider: iRODS settings that come from yoda.yml
    return found


def release_version() -> str:
    for c in ("ruleset", "portal", "davrods", "pam", "public", "admin"):
        f = paths.p(f"/usr/share/yoda/{c}/VERSION")
        if os.path.exists(f):
            with open(f) as fh:
                return fh.read().strip()
    return "unknown"


def _system_host_key() -> str:
    """The host's own ed25519 host key: the packaged inbox uses the system sshd."""
    f = paths.p("/etc/ssh/ssh_host_ed25519_key.pub")
    if os.path.exists(f):
        with open(f) as fh:
            return " ".join(fh.read().split()[:2])
    return ""


def _load(args) -> Dict[str, Any]:
    raw = cfgmod.load(paths.ETC)
    errors = cfgmod.validate(raw, paths.RULESET_ROOT)
    if errors:
        print("Configuration errors:", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        raise SystemExit(2)
    return raw


# Ansible group_vars name -> (section, key). Enough to convert the variables the core reads.
ANSIBLE_MAP = {
    "yoda_environment": (None, "environment"),
    "irods_zone": ("zone", "name"),
    "irods_anonymous_account_permit_addresses": ("davrods", "anonymous_client_addresses"),
    "irods_icat_fqdn": ("zone", "host"),
    "irods_icat_port": ("zone", "port"),
    "irods_database_fqdn": ("database", "host"),
    "irods_database_port": ("database", "port"),
    "irods_database_name": ("database", "name"),
    "irods_database_user": ("database", "user"),
    "irods_default_resc": ("zone", "default_resource"),
    "irods_repl_resc": ("zone", "replication_resources"),
    "resource_research": ("zone", "research_resource"),
    "resource_vault": ("zone", "vault_resource"),
    "irods_authentication_scheme": ("zone", "auth_scheme"),
    "irods_ssl_verify_server": ("zone", "ssl_verify_server"),
    "pam_password_min_time": ("zone", "pam_password_min_time"),
    "pam_fail_delay": ("zone", "pam_fail_delay"),
    "yoda_davrods_authentication_scheme": ("davrods", "auth_scheme"),
    "yoda_davrods_authentication_ttl_hours": ("davrods", "auth_ttl_hours"),
    "yoda_davrods_logo_link": ("davrods", "logo_link"),
    "irods_rum_job_enabled": ("jobs", "rum"),
    "yoda_portal_fqdn": ("urls", "portal"),
    "yoda_davrods_fqdn": ("urls", "davrods"),
    "yoda_davrods_anonymous_fqdn": ("urls", "davrods_anonymous"),
    "yoda_public_fqdn": ("urls", "public"),
    "yoda_eus_fqdn": ("urls", "eus"),
    "yoda_instance": ("instance", "name"),
    "yoda_prefix": ("instance", "prefix"),
    "datacite_prefix": ("instance", "datacite_prefix"),
    "yoda_random_id_length": ("instance", "random_id_length"),
    "enable_research": ("features", "research"),
    "enable_deposit": ("features", "deposit"),
    "enable_datarequest": ("features", "datarequest"),
    "enable_open_search": ("features", "open_search"),
    "enable_tokens": ("features", "tokens"),
    "enable_sram": ("features", "sram"),
    "enable_revisions": ("features", "revisions"),
    "enable_async_checksum": ("features", "async_checksum"),
    "send_notifications": ("features", "notifications"),
    "enable_portal_caching": ("features", "portal_caching"),
    "portal_title_text": ("portal", "title"),
    "yoda_theme": ("portal", "theme"),
    "yoda_theme_mapping": ("portal", "theme_mapping"),
    "yoda_portal_wsgi_daemon_threads": ("portal", "threads"),
    "portal_session_cookie_samesite": ("portal", "session_cookie_samesite"),
    "token_lifetime": ("portal", "token_lifetime"),
    "token_length": ("portal", "token_length"),
    "token_expiration_notification": ("portal", "token_expiration_notification"),
    "datarequest_help_contact_name": ("portal", "datarequest_help_contact_name"),
    "datarequest_help_contact_email": ("portal", "datarequest_help_contact_email"),
    "yoda_portal_upload_part_files": ("portal", "upload_part_files"),
    "default_yoda_schema": ("content", "default_schema"),
    "text_file_extensions": (None, "text_file_extensions"),
    # rules_uu.cfg pass-through
    "notifications_sender_email": ("ruleset", "notifications_sender_email"),
    "notifications_sender_name": ("ruleset", "notifications_sender_name"),
    "notifications_reply_to": ("ruleset", "notifications_reply_to"),
    "smtp_server": ("ruleset", "smtp_server"),
    "smtp_username": ("ruleset", "smtp_username"),
    "datacite_username": ("datacite", "username"),
    "datacite_publisher": ("datacite", "publisher"),
    "datacite_tls_verify": ("datacite", "tls_verify"),
    "yoda_public_host": ("publication", "public_host"),
    "landingpage_theme": ("public", "landingpage_theme"),
    "revision_strategy": ("jobs", "revision_strategy"),
    "async_replication_batch_size": ("jobs", "replication_batch_size"),
    "async_revision_batch_size": ("jobs", "revision_batch_size"),
    "enable_revision_cleanup": ("jobs", "revision_cleanup"),
    "enable_data_package_archive": ("jobs", "data_package_archive"),
    "enable_inactivity_notification": ("jobs", "inactivity_notification"),
    "async_checksum_delay_time": ("ruleset", "async_checksum_delay_time"),
    "async_replication_delay_time": ("ruleset", "async_replication_delay_time"),
    "async_revision_delay_time": ("ruleset", "async_revision_delay_time"),
}
ANSIBLE_SECRETS = {"smtp_password", "datacite_password", "eus_api_secret", "sram_api_key",
                   "token_database_password", "oidc_client_secret", "sram_oidc_client_secret",
                   "irods_password", "irods_database_password"}
# Ansible names of secrets that are called differently in /etc/yoda/secrets.
ANSIBLE_SECRET_RENAMES = {"irods_password": "irods_admin_password", "irods_database_password": "icat_db_password"}
# oidc_<key> group_vars -> portal.oidc.<key> (when oidc_active is true).
ANSIBLE_OIDC_KEYS = ["client_id", "domains", "always_redirect", "callback_uri", "auth_base_uri", "token_uri",
                     "userinfo_uri", "jwks_uri", "jwt_issuer", "scopes", "acr_values", "email_field", "login_hint"]


def import_ansible(path: str) -> int:
    with open(path) as fh:
        src = yaml.safe_load(fh) or {}
    out: Dict[str, Any] = {"version": cfgmod.CONFIG_VERSION}
    unmapped, secret_names = [], []
    if src.get("oidc_active") in (True, 1, "true", "yes"):
        oidc = {key: src[f"oidc_{key}"] for key in ANSIBLE_OIDC_KEYS
                if f"oidc_{key}" in src and not (isinstance(src[f"oidc_{key}"], str) and "{{" in src[f"oidc_{key}"])}
        out.setdefault("portal", {})["oidc"] = oidc
    for k, v in src.items():
        if k == "oidc_active" or (k.startswith("oidc_") and k[5:] in ANSIBLE_OIDC_KEYS):
            continue
        if isinstance(v, str) and "{{" in v:
            unmapped.append(f"{k} (Jinja expression)")
            continue
        if k == "datacite_rest_api_url":
            # The playbook's template adds the scheme.
            out.setdefault("datacite", {})["url"] = v if "://" in str(v) else f"https://{v}"
            continue
        if k == "upload_priv_key":
            # Base64 of the provider's private key: secret publication_ssh_key (decode it first).
            secret_names.append("upload_priv_key -> publication_ssh_key (base64-decode the value)")
            out.setdefault("publication", {})["enabled"] = True
            continue
        if k == "upload_pub_key":
            try:
                key = base64.b64decode(str(v)).decode().strip()
            except (ValueError, UnicodeDecodeError):
                unmapped.append(f"{k} (not base64)")
                continue
            out.setdefault("public", {})["inbox_authorized_keys"] = [key]
            continue
        if k in ANSIBLE_SECRETS:
            secret_names.append(f"{k} -> {ANSIBLE_SECRET_RENAMES[k]}" if k in ANSIBLE_SECRET_RENAMES else k)
            continue
        if k in ANSIBLE_MAP:
            sec, key = ANSIBLE_MAP[k]
            if k == "irods_repl_resc" and isinstance(v, str):
                v = [v]
            if k.startswith("enable_") or k in ("send_notifications", "datacite_tls_verify"):
                v = bool(int(v)) if not isinstance(v, bool) else v
            if sec is None:
                out[key] = v
            else:
                out.setdefault(sec, {})[key] = v
        else:
            unmapped.append(k)
    print(yaml.safe_dump(out, sort_keys=False), end="")
    print(f"# {len(unmapped)} variable(s) not converted (reference components or derived): "
          + ", ".join(sorted(unmapped)))
    if secret_names:
        print("# secrets found; set each with `yoda-admin secrets set <name>` (value on stdin): "
              + ", ".join(sorted(secret_names)))
    return 0


def import_server_config(path: str) -> int:
    """Once, when moving a host to this release: the plugin settings a server_config.json has
    beyond Yoda's own, as a drop-in. From then on yoda-admin writes that part of the file."""
    with open(path) as fh:
        sc = json.load(fh)
    found = plugins.foreign(sc)
    if not found:
        print(f"# {path}: no plugin settings beyond Yoda's own")
        return 0
    print(f"# From {path}. Review, then save as /etc/yoda/yoda.d/50-plugins.yml (or yoda_config_dropins).")
    print("# Replace passwords and keys by {secret: <name>} and set them with yoda-admin secrets set <name>.")
    print(yaml.safe_dump({"irods": {"plugins": found}}, sort_keys=False), end="")
    return 0


def _config_or_none() -> Any:
    try:
        raw = cfgmod.load(paths.ETC)
        if cfgmod.validate(raw, paths.RULESET_ROOT):
            return None
        return cfgmod.with_defaults(raw)
    except (OSError, yaml.YAMLError, cfgmod.ConfigError):
        return None


def plugins_cmd(a) -> int:
    try:
        if a.action == "list":
            full = _config_or_none() or {}
            rows = plugins.describe(full)
            if a.json:
                print(json.dumps(rows, indent=2))
                return 0
            for r in rows:
                state = "always" if r["always"] else ("on" if r["enabled"] else "-")
                ver = f"{r['version']} (iRODS {r['irods_version']})" if r["irods_version"] else (r["version"] or "")
                print(f"{r['name']:28} {state:7} {r['kind'] or '':13} {ver:24} {r['description']}")
            return 0
        if a.action == "show":
            print(json.dumps(plugins.show(a.name), indent=2))
            return 0
        if a.action == "enable":
            r = plugins.enable(a.name, a.profile)
            print(f"plugin {a.name} enabled: {r['dropin']}")
            for n in r["secrets"]:
                print(f"secret {n}: generated")
            return 0
        if a.action == "disable":
            print(f"plugin {a.name} " + ("disabled" if plugins.disable(a.name) else "had no drop-in"))
            return 0
        if a.action == "verify":
            full = cfgmod.with_defaults(_load(a))
            missing = plugins.missing_objects(full)
            for m in missing:
                print(f"missing: {m}", file=sys.stderr)
            names = [p["name"] for p in plugins.enabled(full)]
            if not missing:
                print(f"plugins installed: {', '.join(names) or 'none enabled'}")
            return 1 if missing else 0
        # packages, install
        cat = plugins.catalog()
        full = cfgmod.with_defaults(_load(a)) if a.enabled else _config_or_none()
        # Versions yoda.yml pins for a plugin (irods.plugins.<name>.version) apply to NAMES too.
        versions = {p["name"]: p["version"] for p in plugins.enabled(full or {}, cat)
                    if p["catalog"] is not None and p["version"] != p["catalog"].get("version")}
        names = plugins.wanted_names(full if a.enabled else None, cat)
        names += [n for n in a.names if n not in names]
        dist = a.dist or plugins.detect_dist()
        if a.action == "packages":
            pk = plugins.packages(names, dist, a.irods_version, versions, cat)
            if a.json:
                print(json.dumps(pk))
            else:
                for spec in pk["repo"]:
                    print(spec)
                for f in pk["files"]:
                    print(f"{f['url']} sha256:{f['sha256']}")
            return 0
        files = []
        if a.files:
            ext = ".deb" if plugins.is_deb(dist) else ".rpm"
            files = sorted(os.path.join(a.files, f) for f in os.listdir(a.files) if f.endswith(ext))
        plugins.install(names, dist, files, versions, dry_run=a.dry_run)
        return 0
    except plugins.PluginError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(prog="yoda-admin", description="Configure, bootstrap, upgrade and check Yoda.")
    ap.add_argument("--version", action="version", version=f"yoda-admin {__version__} (release {release_version()})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("config", help="validate, render or show the configuration")
    cs = c.add_subparsers(dest="action", required=True)
    cs.add_parser("validate")
    r = cs.add_parser("render")
    r.add_argument("--component", action="append", choices=["ruleset", "irods", "portal", "davrods", "pam", "public"],
                   help="default: the installed components")
    r.add_argument("--check", action="store_true",
                   help="write nothing; list the files that differ from the configuration (drift)")
    cs.add_parser("show", help="effective configuration with defaults (no secrets)")
    ia = cs.add_parser("import-ansible", help="convert an Ansible group_vars file to yoda.yml")
    ia.add_argument("file")
    isc = cs.add_parser("import-server-config",
                        help="print the plugins a hand-edited server_config.json has as a yoda.yml drop-in")
    isc.add_argument("file", nargs="?", default="/etc/irods/server_config.json")

    pl = sub.add_parser("plugins", help="iRODS plugins: catalog, packages, installation")
    pls = pl.add_subparsers(dest="action", required=True)
    pll = pls.add_parser("list", help="the plugin catalog and what is enabled in yoda.yml")
    pll.add_argument("--json", action="store_true")
    pls.add_parser("show", help="one catalog entry as JSON").add_argument("name")
    plp = pls.add_parser("packages", help="the packages to install: Yoda's own microservices, NAMES, "
                         "and with --enabled the plugins yoda.yml enables")
    plp.add_argument("names", nargs="*")
    plp.add_argument("--enabled", action="store_true", help="add the plugins enabled in yoda.yml")
    plp.add_argument("--dist", help="noble, el9 ... (default: this host)")
    plp.add_argument("--irods-version", help="the iRODS release the packages must be built for")
    plp.add_argument("--json", action="store_true")
    pli = pls.add_parser("install", help="install them with apt or dnf (images; Ansible uses `packages`)")
    pli.add_argument("names", nargs="*")
    pli.add_argument("--enabled", action="store_true", help="add the plugins enabled in yoda.yml")
    pli.add_argument("--dist")
    pli.add_argument("--files", metavar="DIR", help="also install the .deb or .rpm files in DIR")
    pli.add_argument("--dry-run", action="store_true")
    pls.add_parser("verify", help="fail when an enabled plugin's shared object is not installed")
    ple = pls.add_parser("enable", help="turn a catalog plugin on in yoda.d/40-plugin-NAME.yml, make its secrets")
    ple.add_argument("name")
    ple.add_argument("--profile", help="take the settings from the entry's <profile>.config, e.g. quickstart")
    pls.add_parser("disable", help="remove yoda.d/40-plugin-NAME.yml").add_argument("name")

    s = sub.add_parser("secrets", help="manage secret files")
    ss = s.add_subparsers(dest="action", required=True)
    si = ss.add_parser("init", help="create the missing generated secrets and set the permissions of all")
    si.add_argument("--dir")
    si.add_argument("--check", action="store_true", help="change nothing; report what would change")
    sset = ss.add_parser("set", help="write one secret from standard input (never as an argument)")
    sset.add_argument("name", choices=list(secrets.known()))
    sset.add_argument("--check", action="store_true", help="change nothing; report whether it differs")
    ss.add_parser("list")

    pv = sub.add_parser("provider", help="set up iRODS on the provider (container entrypoint and Ansible)")
    pvs = pv.add_subparsers(dest="action", required=True)
    pvu = pvs.add_parser("setup", help="setup_irods.py on an empty catalog, or the files it writes for an existing zone")
    pvu.add_argument("--stateless", action="store_true",
                     help="containers: ignore an existing server_config.json and let the catalog decide")
    pvu.add_argument("--check", action="store_true", help="change nothing; print what would change")
    pvu.add_argument("--wait-db", type=int, default=120, metavar="SECS", help="wait this long for PostgreSQL")
    pvs.add_parser("environment", help="write the service account's irods_environment.json")
    pvl = pvs.add_parser("login", help="iinit as the service account, retrying until the server answers")
    pvl.add_argument("--wait", type=int, default=120, metavar="SECS")

    z = sub.add_parser("zone", help="bootstrap and migrate the iRODS zone (run as the iRODS service account)")
    zs = z.add_subparsers(dest="action", required=True)
    zs.add_parser("status")
    zu = zs.add_parser("upgrade", help="apply pending migrations and sync content (idempotent)")
    zu.add_argument("--dry-run", action="store_true")
    zu.add_argument("--wait", type=int, default=0, metavar="SECS", help="wait for iRODS first")
    zu.add_argument("-v", "--verbose", action="store_true")

    j = sub.add_parser("jobs", help="scheduled jobs of the ruleset")
    js = j.add_subparsers(dest="action", required=True)
    js.add_parser("list")
    jr = js.add_parser("run")
    jr.add_argument("name")
    js.add_parser("scheduler", help="run due jobs every minute (containers)")
    jsd = js.add_parser("systemd", help="print or write systemd timer units (packages)")
    jsd.add_argument("--write", metavar="DIR")

    po = sub.add_parser("portal", help="run the portal (systemd unit and container entrypoint)")
    pos = po.add_subparsers(dest="action", required=True)
    pos.add_parser("run")
    pos.add_parser("command", help="print the command `run` would execute")

    dv = sub.add_parser("davrods", help="run DavRODS (systemd unit and container entrypoint)")
    dvs = dv.add_subparsers(dest="action", required=True)
    dvs.add_parser("run")
    dvs.add_parser("command", help="print the command `run` would execute")

    pb = sub.add_parser("publication", help="keys that connect the provider and the public host")
    pbs = pb.add_subparsers(dest="action", required=True)
    pbs.add_parser("pubkey", help="the provider's public key, for public.inbox_authorized_keys on the public host")
    pbs.add_parser("hostkey", help="the inbox host key, for publication.public_host_key on the provider")

    pu = sub.add_parser("public", help="run the public host's services (systemd units and container roles)")
    pus = pu.add_subparsers(dest="action", required=True)
    pus.add_parser("run", help="moai (OAI-PMH) and the landing pages")
    ph = pus.add_parser("harvest", help="load new metadata into moai (update_moai)")
    ph.add_argument("--loop", type=int, metavar="SECS", help="repeat every SECS seconds (containers)")
    pin = pus.add_parser("inbox", help="sshd for the inbox account, as that user (containers)")
    pin.add_argument("--port", type=int, default=2222)
    pus.add_parser("command", help="print the command `run` would execute")

    ch = sub.add_parser("check", help="conformance and health report")
    ch.add_argument("--zone", action="store_true", help="also query the zone version")
    ch.add_argument("--http", action="store_true", help="also probe the public portal URL")
    ch.add_argument("--publication", action="store_true",
                    help="also check DataCite, the SSH inbox and the public web server (network)")
    ch.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)

    if a.cmd == "config":
        if a.action == "import-ansible":
            return import_ansible(a.file)
        if a.action == "import-server-config":
            return import_server_config(a.file)
        raw = _load(a)
        if a.action == "validate":
            print(f"configuration valid ({len(cfgmod.config_files(paths.ETC))} file(s))")
            return 0
        if a.action == "show":
            print(yaml.safe_dump(cfgmod.with_defaults(raw), sort_keys=False), end="")
            return 0
        comps = a.component or installed_components()
        try:
            changed = render.render_all(raw, comps, release_version(), dry_run=a.check)
        except plugins.PluginError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        verb = "checked" if a.check else "rendered"
        print(f"{verb} {', '.join(comps) or 'nothing'}; changed: {', '.join(changed) or 'none'}")
        return 0

    if a.cmd == "plugins":
        return plugins_cmd(a)

    if a.cmd == "secrets":
        # Output ends in "changed: <what>|none", like `config render`.
        if a.action == "init":
            made = secrets.init(a.dir, check=a.check)
            fixed = secrets.permissions(a.dir, check=a.check)
            print("created: " + (", ".join(made) or "nothing (all present)"))
            if fixed:
                print("permissions: " + ", ".join(fixed))
            print("changed: " + (", ".join(made + fixed) or "none"))
        elif a.action == "set":
            changed = secrets.set_value(a.name, sys.stdin.read(), check=a.check)
            print("changed: " + (a.name if changed else "none"))
        else:
            for name, (desc, _g) in secrets.known().items():
                where = secrets.path_of(name)
                print(f"{name:26} {'set' if where else '-':4} {desc}")
        return 0

    if a.cmd == "provider":
        full = cfgmod.with_defaults(_load(a))
        try:
            if a.action == "setup":
                changed = provider.setup(full, stateless=a.stateless, check=a.check, wait_db=a.wait_db)
                print("changed: " + (", ".join(changed) or "none"))
            elif a.action == "environment":
                print(f"wrote {provider.write_environment(full)}")
            else:
                provider.login(full, a.wait)
            return 0
        except provider.ProviderError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1

    if a.cmd == "zone":
        full = cfgmod.with_defaults(_load(a))
        try:
            if a.action == "status":
                print(json.dumps(zone.status(full), indent=2))
                return 0
            if a.wait:
                zone.wait_for_irods(a.wait)
            ctx = zone.upgrade(full, dry_run=a.dry_run, verbose=a.verbose)
            print(f"zone upgrade done; changes: {len(ctx.changed)}")
            for ch_ in ctx.changed:
                print("  - " + ch_)
            return 0
        except zone.ZoneError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1

    if a.cmd == "jobs":
        full = cfgmod.with_defaults(_load(a))
        cat = jobs.catalogue(full)
        if a.action == "list":
            for jb in cat:
                print(f"{jb['name']:30} {jb['cron']:14} {'on' if jb['enabled'] else 'off'}")
            return 0
        if a.action == "run":
            match = [jb for jb in cat if jb["name"] == a.name]
            if not match:
                print(f"unknown job {a.name}", file=sys.stderr)
                return 2
            return jobs.run(match[0])
        if a.action == "scheduler":
            jobs.scheduler(cat)
            return 0
        units = jobs.systemd_units(cat, full["zone"]["service_account"])
        if a.write:
            os.makedirs(a.write, exist_ok=True)
            for name, body in units.items():
                with open(os.path.join(a.write, name), "w") as fh:
                    fh.write(body)
            print(f"wrote {len(units)} units to {a.write}")
        else:
            for name, body in units.items():
                print(f"# {name}\n{body}")
        return 0

    if a.cmd == "portal":
        raw = _load(a)
        full = cfgmod.with_defaults(raw)
        if a.action == "command":
            print(" ".join(portal.command(full)))
            return 0
        # As root (container entrypoint) render first; as the service user use what postinst rendered.
        if os.access(os.path.join(paths.GENERATED, "portal"), os.W_OK):
            render.render_all(raw, ["portal"], release_version())
        portal.run(full)
        return 0

    if a.cmd == "davrods":
        raw = _load(a)
        if a.action == "command":
            print(" ".join(davrods.command()))
            return 0
        if os.access(davrods.gen_dir(), os.W_OK) or os.access(paths.GENERATED, os.W_OK):
            render.render_all(raw, ["davrods"], release_version())
        davrods.run()
        return 0

    if a.cmd == "publication":
        if a.action == "pubkey":
            key = secrets.ssh_public_key("publication_ssh_key")
            what = "publication_ssh_key"
        else:
            # Packages: the system sshd serves the inbox (its drop-in is there), so its host key
            # counts. The container's inbox runs its own sshd with public_inbox_host_key.
            if os.path.exists(paths.p(public.SSHD_DROPIN)):
                key = _system_host_key()
            else:
                key = secrets.ssh_public_key("public_inbox_host_key") or _system_host_key()
            what = "public_inbox_host_key (or /etc/ssh/ssh_host_ed25519_key.pub)"
        if not key:
            print(f"no {what} on this host: run `yoda-admin secrets init`", file=sys.stderr)
            return 1
        print(key)
        return 0

    if a.cmd == "public":
        raw = _load(a)
        full = cfgmod.with_defaults(raw)
        if a.action == "command":
            print(" ".join(public.web_command(full)))
            return 0
        if os.access(public.gen_dir(), os.W_OK) or os.access(paths.GENERATED, os.W_OK):
            render.render_all(raw, ["public"], release_version())
        if a.action == "run":
            cmd = public.web_command(full)
            os.execv(cmd[0], cmd)
        if a.action == "harvest":
            return public.harvest(a.loop)
        public.inbox_run(full, a.port)
        return 0

    if a.cmd == "check":
        raw = cfgmod.load(paths.ETC)
        return check.report(check.checks(raw, a.zone, a.http, a.publication), a.json)
    return 2
