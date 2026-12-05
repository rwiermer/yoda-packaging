"""Load, merge and validate /etc/yoda/yoda.yml.

One file (plus drop-ins in yoda.d/) configures every Yoda core component. The
renderer (render.py) turns it into the files the unchanged upstream code reads.
Secrets are never in this file: they are read from SECRETS_DIR (see secrets.py).
"""
from __future__ import annotations

import ast
import copy
import glob
import os
import re
from typing import Any, Dict, List, Optional

import yaml

ETC = os.environ.get("YODA_ETC", "/etc/yoda")
CONFIG_VERSION = 1

ENVIRONMENTS = ("development", "testing", "acceptance", "production")
AUTH_SCHEMES = ("pam_password", "native")

# The schema: section -> key -> (type, default). `None` default with type means optional.
# Types: str, int, bool, list, dict. Unknown keys are errors.
SCHEMA: Dict[str, Dict[str, tuple]] = {
    "zone": {
        "name": (str, "tempZone"),
        "host": (str, "localhost"),
        "port": (int, 1247),
        "default_resource": (str, "irodsResc"),
        "replication_resources": (list, ["irodsRescRepl"]),
        "research_resource": (str, None),
        "vault_resource": (str, None),
        "auth_scheme": (str, "pam_password"),
        "ca_certificate_file": (str, None),  # default: the distro CA bundle
        "ssl_verify_server": (str, "cert"),
        "service_account": (str, "irods"),
        "pam_password_min_time": (int, 1209600),
        "pam_fail_delay": (int, 1000000),   # microseconds
    },
    # The iRODS catalog database. The password is the secret icat_db_password.
    "database": {
        "host": (str, "localhost"),
        "port": (int, 5432),
        "name": (str, "ICAT"),
        "user": (str, "irods"),
        # Yoda's trigram indexes for portal search and browse (`zone upgrade` creates them,
        # with the pg_trgm extension); false drops them again.
        "yoda_indexes": (bool, True),
    },
    "urls": {
        "portal": (str, "portal.yoda.test"),
        "davrods": (str, "data.yoda.test"),
        "davrods_anonymous": (str, None),
        "public": (str, "public.yoda.test"),
        "eus": (str, None),
        "eus_port": (int, 8443),
    },
    "instance": {
        "name": (str, "yoda"),
        "prefix": (str, "YODA"),
        "datacite_prefix": (str, ""),
        "random_id_length": (int, 6),
    },
    "features": {
        "research": (bool, True),
        "deposit": (bool, False),
        "datarequest": (bool, False),
        "open_search": (bool, False),
        "tokens": (bool, False),
        "sram": (bool, False),
        "revisions": (bool, True),
        "async_checksum": (bool, True),
        "notifications": (bool, True),
        "portal_caching": (bool, False),
    },
    "portal": {
        "title": (str, "Yoda Portal"),
        "theme": (str, "uu"),
        "theme_mapping": (dict, {"uu": "Utrecht University - default"}),
        "listen": (str, "0.0.0.0:8080"),
        "trusted_proxies": (list, ["127.0.0.1"]),
        "threads": (int, 15),
        "session_lifetime": (int, 1800),
        "session_cookie_samesite": (str, "Strict"),
        "upload_part_files": (bool, True),
        "log_api_call_duration": (bool, False),
        "token_lifetime": (int, 72),                  # data access tokens (features.tokens), hours
        "token_length": (int, 32),
        "token_expiration_notification": (int, 24),   # hours before expiry
        "datarequest_help_contact_name": (str, ""),
        "datarequest_help_contact_email": (str, ""),
        "oidc": (dict, None),
    },
    "content": {
        "default_schema": (str, "default-3"),
        # name -> {active: bool}. Empty means: every schema the ruleset ships, active.
        "schemas": (dict, {}),
    },
    "jobs": {
        "revision_strategy": (str, "B"),
        "replication_batch_size": (int, 1000),
        "revision_batch_size": (int, 1000),
        "revision_cleanup": (bool, True),
        "data_package_archive": (bool, False),
        "inactivity_notification": (bool, False),
        "rum": (bool, True),
    },
    "davrods": {
        # Plain HTTP behind the edge proxy (TLS, HSTS and bot protection are the edge's job).
        "listen": (str, "127.0.0.1:8081"),
        "anonymous_listen": (str, "127.0.0.1:8082"),   # "" disables anonymous read-only access
        "auth_scheme": (str, None),                       # Native | PAM; default follows zone.auth_scheme
        "auth_ttl_hours": (int, 336),
        "exposed_root": (str, "Home"),
        "logo_link": (str, "https://www.uu.nl"),
        "trusted_proxies": (list, ["127.0.0.1"]),
        "threads": (int, 25),
        # Addresses the anonymous DavRODS connects to iRODS from. The ruleset lets the
        # anonymous account in only from these and 127.0.0.1 (rules_uu.cfg remote_anonymous_access).
        "anonymous_client_addresses": (list, []),
    },
    # iRODS plugins beyond Yoda's own: name -> settings (catalog: `yoda-admin plugins list`).
    # yoda-admin writes their part of server_config.json (docs/plugins.md).
    "irods": {
        "plugins": (dict, {}),
    },
    # Data publication (vault -> DOI -> landing page and OAI-PMH). The provider pushes landing
    # pages and metadata over SSH to inbox@public_host (tools/securecopy.sh in the ruleset).
    "publication": {
        "enabled": (bool, False),
        "public_host": (str, None),        # SSH target (AVU org_public_host); default: host of urls.public
        "public_ssh_port": (int, 22),
        "public_host_key": (str, None),    # "ssh-ed25519 AAAA...": pinned in known_hosts, no ssh-keyscan
        "verbose": (bool, False),          # AVU org_publication_verbose_mode
    },
    # DOI registration. The password is the secret datacite_password.
    "datacite": {
        "mode": (str, "datacite"),          # datacite | test | mock
        "url": (str, None),                 # default per mode, see DATACITE_URLS
        "username": (str, ""),              # DataCite repository ID
        "publisher": (str, ""),
        "tls_verify": (bool, True),
    },
    # The public host (package/image yoda-public): landing pages, moai (OAI-PMH) and the SSH inbox.
    "public": {
        "listen": (str, "127.0.0.1:8083"),  # landing pages and /oai, plain HTTP behind the edge
        "trusted_proxies": (list, ["127.0.0.1"]),
        "threads": (int, 5),
        "landingpage_theme": (str, "uu"),
        "oai": (bool, True),
        "oai_repository_name": (str, "Yoda"),
        "oai_admin_email": (str, ""),
        "oai_database": (str, "sqlite"),    # sqlite | postgresql
        # With oai_database: postgresql. The password is the secret moai_db_password.
        "oai_database_host": (str, "localhost"),
        "oai_database_port": (int, 5432),
        "oai_database_name": (str, "moai"),
        "oai_database_user": (str, "moai"),
        "inbox_authorized_keys": (list, []),   # public keys of the providers that publish here
    },
    # Escape hatch: any rules_uu.cfg key, validated against the installed ruleset.
    "ruleset": {},
}

DATACITE_MODES = ("datacite", "test", "mock")
DATACITE_URLS = {
    "datacite": "https://api.datacite.org",
    "test": "https://api.test.datacite.org",
    "mock": "http://datacite-mock:8080",    # the quickstart's mock service
}
LANDINGPAGE_THEMES = ("uu", "vu", "wur")
OAI_DATABASES = ("sqlite", "postgresql")
# rules_uu.cfg keys that have a structured home: setting them under `ruleset:` is an error.
RULESET_OWNED = {
    "datacite_rest_api_url": "datacite.url (or datacite.mode)",
    "datacite_username": "datacite.username",
    "datacite_publisher": "datacite.publisher",
    "datacite_tls_verify": "datacite.tls_verify",
}
SSH_KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521")


def _ssh_public_key_ok(v: str) -> bool:
    import base64
    import binascii
    parts = v.split()
    if len(parts) < 2 or parts[0] not in SSH_KEY_TYPES:
        return False
    try:
        base64.b64decode(parts[1], validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def host_of(hostport: str) -> str:
    """host[:port] -> host."""
    return hostport.rsplit(":", 1)[0] if ":" in hostport else hostport

TOP_LEVEL = {"version": int, "environment": str, "text_file_extensions": list}
TOP_DEFAULTS = {"version": CONFIG_VERSION, "environment": "production",
                "text_file_extensions": ["txt", "csv", "json", "md", "py", "r", "sh", "xml", "yaml"]}


class ConfigError(Exception):
    def __init__(self, errors: List[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def _deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("theme_mapping", "schemas"):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def config_files(etc: str = ETC) -> List[str]:
    files = []
    main = os.path.join(etc, "yoda.yml")
    if os.path.exists(main):
        files.append(main)
    files += sorted(glob.glob(os.path.join(etc, "yoda.d", "*.yml")))
    return files


def load(etc: str = ETC) -> Dict[str, Any]:
    """yoda.yml, then the drop-ins in yoda.d/ in name order. These files are the only source of
    settings: no environment variables, no defaults elsewhere (see SCHEMA)."""
    merged: Dict[str, Any] = {}
    for f in config_files(etc):
        with open(f) as fh:
            data = yaml.safe_load(fh) or {}
        if not isinstance(data, dict):
            raise ConfigError([f"{f}: top level must be a mapping"])
        merged = _deep_merge(merged, data)
    return merged


def with_defaults(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(TOP_DEFAULTS)
    for k in TOP_LEVEL:
        if k in cfg:
            out[k] = copy.deepcopy(cfg[k])
    for section, keys in SCHEMA.items():
        given = cfg.get(section) or {}
        sec = {k: copy.deepcopy(d) for k, (_t, d) in keys.items()}
        sec.update(copy.deepcopy(given))
        out[section] = sec
    z = out["zone"]
    z["research_resource"] = z["research_resource"] or z["default_resource"]
    z["vault_resource"] = z["vault_resource"] or z["default_resource"]
    d = out["davrods"]
    if not d["auth_scheme"]:
        d["auth_scheme"] = "Native" if z["auth_scheme"] == "native" else "PAM"
    pub = out["publication"]
    if not pub["public_host"]:
        pub["public_host"] = host_of(out["urls"]["public"])
    dc = out["datacite"]
    if not dc["url"]:
        dc["url"] = DATACITE_URLS.get(dc["mode"], DATACITE_URLS["datacite"])
    if not z["ca_certificate_file"]:
        z["ca_certificate_file"] = next((f for f in DISTRO_CA_BUNDLES if os.path.exists(f)), DISTRO_CA_BUNDLES[0])
    return out


DISTRO_CA_BUNDLES = ["/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu
                     "/etc/pki/tls/certs/ca-bundle.crt"]     # EL


def _typecheck(path: str, value: Any, typ: type) -> Optional[str]:
    if value is None:
        return None
    if typ is int and isinstance(value, bool):
        return f"{path}: expected integer, got boolean"
    if not isinstance(value, typ):
        return f"{path}: expected {typ.__name__}, got {type(value).__name__}"
    return None


# Keys that hold secrets must never appear in yoda.yml.
SECRET_KEYS = {"smtp_password", "datacite_password", "eus_api_secret", "sram_api_key",
               "token_database_password", "flask_secret_key", "oidc_client_secret",
               "sram_oidc_client_secret", "client_secret", "password", "moai_db_password"}


def ruleset_options(ruleset_root: str) -> Dict[str, Any]:
    """Valid rules_uu.cfg keys and their default values, read from the *installed*
    ruleset's util/config.py without importing it (it needs the iRODS rule engine).
    This keeps validation in step with whatever ruleset version is installed."""
    path = os.path.join(ruleset_root, "util", "config.py")
    with open(path) as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_get_default_values":
            for stmt in ast.walk(node):
                if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Dict):
                    keys = [ast.literal_eval(k) for k in stmt.value.keys]
                    vals = []
                    for v in stmt.value.values:
                        try:
                            vals.append(ast.literal_eval(v))
                        except ValueError:
                            vals.append(None)
                    return dict(zip(keys, vals))
    raise RuntimeError(f"could not find _get_default_values() in {path}")


def validate(cfg: Dict[str, Any], ruleset_root: Optional[str] = None) -> List[str]:
    """Return a list of error strings; empty means valid. `cfg` is the raw merged config."""
    errors: List[str] = []
    for k in cfg:
        if k not in TOP_LEVEL and k not in SCHEMA:
            errors.append(f"{k}: unknown top-level key")
    for k, t in TOP_LEVEL.items():
        if k in cfg:
            e = _typecheck(k, cfg[k], t)
            if e:
                errors.append(e)
    if cfg.get("version", CONFIG_VERSION) != CONFIG_VERSION:
        errors.append(f"version: this yoda-admin reads config version {CONFIG_VERSION}, file has {cfg.get('version')}")
    if cfg.get("environment", "production") not in ENVIRONMENTS:
        errors.append(f"environment: must be one of {', '.join(ENVIRONMENTS)}")

    for section, keys in SCHEMA.items():
        given = cfg.get(section)
        if given is None:
            continue
        if not isinstance(given, dict):
            errors.append(f"{section}: must be a mapping")
            continue
        if section == "ruleset":
            continue
        for k, v in given.items():
            if k not in keys:
                errors.append(f"{section}.{k}: unknown key")
                continue
            e = _typecheck(f"{section}.{k}", v, keys[k][0])
            if e:
                errors.append(e)

    if errors:
        # Structural errors first: the semantic checks below need well-typed sections.
        return errors
    full = with_defaults(cfg)
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", full["zone"]["service_account"]):
        errors.append("zone.service_account: expected an account name, e.g. irods")
    if full["zone"]["auth_scheme"] not in AUTH_SCHEMES:
        errors.append(f"zone.auth_scheme: must be one of {', '.join(AUTH_SCHEMES)}")
    if full["davrods"]["auth_scheme"] not in ("Native", "PAM"):
        errors.append("davrods.auth_scheme: must be Native or PAM")
    for k in ("listen", "anonymous_listen"):
        v = full["davrods"][k]
        if v and (":" not in v or not v.rsplit(":", 1)[1].isdigit()):
            errors.append(f"davrods.{k}: expected host:port")
    if full["portal"]["session_cookie_samesite"] not in ("Strict", "Lax"):
        errors.append("portal.session_cookie_samesite: must be Strict or Lax")
    oidc = full["portal"].get("oidc") or {}
    if any(k in SECRET_KEYS for k in oidc):
        errors.append("portal.oidc: put the client secret in the secrets directory, not in yoda.yml")

    if full["datacite"]["mode"] not in DATACITE_MODES:
        errors.append(f"datacite.mode: must be one of {', '.join(DATACITE_MODES)}")
    if full["datacite"]["url"] and not full["datacite"]["url"].startswith(("https://", "http://")):
        errors.append("datacite.url: expected an http(s):// URL")
    pub = full["publication"]
    if pub["public_host_key"] and not _ssh_public_key_ok(pub["public_host_key"]):
        errors.append("publication.public_host_key: expected an SSH public key (\"ssh-ed25519 AAAA...\")")
    if not 0 < pub["public_ssh_port"] < 65536:
        errors.append("publication.public_ssh_port: expected a port number")
    if pub["enabled"] and full["datacite"]["mode"] != "mock" and not full["datacite"]["username"]:
        errors.append("datacite.username: required when publication.enabled (or use datacite.mode: mock)")
    if pub["enabled"] and not full["instance"]["datacite_prefix"]:
        errors.append("instance.datacite_prefix: required when publication.enabled")
    pc = full["public"]
    if pc["landingpage_theme"] not in LANDINGPAGE_THEMES:
        errors.append(f"public.landingpage_theme: must be one of {', '.join(LANDINGPAGE_THEMES)}")
    if pc["oai_database"] not in OAI_DATABASES:
        errors.append(f"public.oai_database: must be one of {', '.join(OAI_DATABASES)}")
    v = pc["listen"]
    if ":" not in v or not v.rsplit(":", 1)[1].isdigit():
        errors.append("public.listen: expected host:port")
    for i, k in enumerate(pc["inbox_authorized_keys"]):
        if not isinstance(k, str) or not _ssh_public_key_ok(k):
            errors.append(f"public.inbox_authorized_keys[{i}]: expected an SSH public key")
    from . import plugins
    errors += plugins.validate(cfg.get("irods"))

    rs = cfg.get("ruleset") or {}
    for k in rs:
        if k in RULESET_OWNED:
            errors.append(f"ruleset.{k}: set {RULESET_OWNED[k]} instead")
        if k in SECRET_KEYS:
            errors.append(f"ruleset.{k}: secrets belong in the secrets directory (/etc/yoda/secrets/{k}), not in yoda.yml")
    if ruleset_root and os.path.exists(os.path.join(ruleset_root, "util", "config.py")):
        opts = ruleset_options(ruleset_root)
        for k, v in rs.items():
            if k in SECRET_KEYS or k in RULESET_OWNED:
                continue
            if k not in opts:
                errors.append(f"ruleset.{k}: not an option of the installed ruleset")
                continue
            d = opts[k]
            if isinstance(d, bool) and not isinstance(v, bool):
                errors.append(f"ruleset.{k}: expected boolean")
            elif isinstance(d, list) and not isinstance(v, (list, str)):
                errors.append(f"ruleset.{k}: expected list")
            elif isinstance(d, int) and not isinstance(d, bool) and (isinstance(v, bool) or not isinstance(v, int)):
                errors.append(f"ruleset.{k}: expected integer")
    return errors
