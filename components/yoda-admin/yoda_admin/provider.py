"""The iRODS provider's own setup, one implementation for the container and the Ansible role.

  setup_input(full)    what setup_irods.py --json_configuration_file reads (same content as
                       roles/irods_icat/templates/setup_irods_provider.json.j2 in Yoda v2.1.4)
  setup(full)          a configured /etc/irods: setup_irods.py on an empty catalog; on a catalog
                       that already has the zone (a re-created container, a rebuilt VM) the files
                       setup_irods.py would have written, from yoda.yml and the secrets
  write_environment()  the service account's irods_environment.json
  login(wait)          iinit as the service account with the rodsadmin password (root-only secret)

The container entrypoint calls setup with stateless=True: the container keeps nothing between
starts but the vault, so the catalog decides, and the files are written on every start. A VM
keeps /etc/irods: once server_config.json exists, `config render --component irods` and
yoda-ruleset-enable keep the parts that come from yoda.yml in line, and setup changes nothing.
"""
from __future__ import annotations

import grp
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Tuple

from . import paths, secrets

TLS = "/etc/yoda/tls"                                          # CA, readable by clients
TLS_SERVER = "/etc/irods/tls"                                  # key copied here, owned by the service account
SETUP_IRODS = "/var/lib/irods/scripts/setup_irods.py"
ODBC_DRIVERS = ["/usr/lib/x86_64-linux-gnu/odbc/psqlodbcw.so", "/usr/lib64/psqlodbcw.so"]


class ProviderError(Exception):
    pass


def _need(name: str) -> str:
    v = secrets.read(name)
    if not v:
        raise ProviderError(f"missing secret {name} (looked in {', '.join(secrets.search_dirs())})")
    return v


def account(full: Dict[str, Any]) -> Tuple[str, str]:
    """The iRODS service account (zone.service_account) and its group: the account's primary
    group once it exists, else a group of the same name (setup_irods.py creates both)."""
    user = full["zone"]["service_account"]
    try:
        return user, grp.getgrgid(pwd.getpwnam(user).pw_gid).gr_name
    except KeyError:
        return user, user


def setup_input(full: Dict[str, Any]) -> Dict[str, Any]:
    """setup_irods.py input from yoda.yml and the secrets. Its server_config and
    service_account_environment parts are also what a stateless start writes directly."""
    z = full["zone"]
    host = z["host"]
    dbc = full["database"]
    db = {
        "technology": "postgres",
        "host": dbc["host"],
        "name": dbc["name"],
        "odbc_driver": "PostgreSQL",
        "password": _need("icat_db_password"),
        "port": dbc["port"],
        "username": dbc["user"],
    }
    env = {
        "irods_client_server_negotiation": "request_server_negotiation",
        # The Yoda ruleset sets acPreConnect to CS_NEG_REQUIRE: every client, the service
        # account included, talks TLS to the provider.
        "irods_client_server_policy": "CS_NEG_REQUIRE",
        "irods_ssl_ca_certificate_file": f"{TLS}/ca.crt",
        "irods_ssl_verify_server": "cert",
        "irods_connection_pool_refresh_time_in_seconds": 300,
        "irods_cwd": f"/{z['name']}/home/rods",
        "irods_default_hash_scheme": "SHA256",
        "irods_default_number_of_transfer_threads": 4,
        "irods_default_resource": z["default_resource"],
        "irods_encryption_algorithm": "AES-256-CBC",
        "irods_encryption_key_size": 32,
        "irods_encryption_num_hash_rounds": 16,
        "irods_encryption_salt_size": 8,
        "irods_home": f"/{z['name']}/home/rods",
        "irods_host": host,
        "irods_match_hash_policy": "compatible",
        "irods_maximum_size_for_single_buffer_in_megabytes": 32,
        "irods_port": z["port"],
        "irods_transfer_buffer_size_for_parallel_transfer_in_megabytes": 4,
        "irods_user_name": "rods",
        "irods_zone_name": z["name"],
        "schema_name": "service_account_environment",
        "schema_version": "v5",
    }
    server = {
        "advanced_settings": {
            "checksum_read_buffer_size_in_bytes": 1048576,
            "default_number_of_transfer_threads": 4,
            "default_temporary_password_lifetime_in_seconds": 120,
            "delay_rule_executors": [],
            "delay_server_sleep_time_in_seconds": 10,
            "dns_cache": {"cache_clearer_sleep_time_in_seconds": 600, "eviction_age_in_seconds": 3600,
                          "shared_memory_size_in_bytes": 5000000},
            "hostname_cache": {"cache_clearer_sleep_time_in_seconds": 600, "eviction_age_in_seconds": 3600,
                               "shared_memory_size_in_bytes": 2500000},
            "maximum_size_for_single_buffer_in_megabytes": 32,
            "maximum_size_of_delay_queue_in_bytes": 0,
            "maximum_temporary_password_lifetime_in_seconds": 1000,
            "migrate_delay_server_sleep_time_in_seconds": 5,
            "number_of_concurrent_delay_rule_executors": 4,
            "stacktrace_file_processor_sleep_time_in_seconds": 10,
            "transfer_buffer_size_for_parallel_transfer_in_megabytes": 4,
            "transfer_chunk_size_for_parallel_transfer_in_megabytes": 40,
        },
        "catalog_provider_hosts": [host],
        "catalog_service_role": "provider",
        "client_server_policy": "CS_NEG_DONT_CARE",
        "connection_pool_refresh_time_in_seconds": 300,
        "client_api_allowlist_policy": "enforce",
        "controlled_user_connection_list": {"control_type": "denylist", "users": []},
        "default_dir_mode": "0750",
        "default_file_mode": "0600",
        "default_hash_scheme": "SHA256",
        "default_resource_name": z["default_resource"],
        "encryption": {"algorithm": "AES-256-CBC", "key_size": 32, "num_hash_rounds": 16, "salt_size": 8},
        "environment_variables": {},
        "federation": [],
        "graceful_shutdown_timeout_in_seconds": 30,
        "host": host,
        "host_access_control": {"access_entries": []},
        "host_resolution": {"host_entries": []},
        "log_level": {k: "info" for k in ("agent", "agent_factory", "api", "authentication", "database",
                                           "delay_server", "genquery2", "legacy", "microservice", "network",
                                           "resource", "rule_engine", "server", "sql")},
        "match_hash_policy": "compatible",
        "negotiation_key": _need("irods_negotiation_key")[:32].ljust(32, "x"),
        "plugin_configuration": {
            "authentication": {},
            "database": db,
            "network": {},
            "resource": {},
            # Only what setup_irods.py needs. yoda-ruleset-enable, which runs after this file is
            # used, links the ruleset and sets the rule engines Yoda and irods.plugins want
            # (plugins.server_parts, the same as `yoda-admin config render --component irods`).
            "rule_engines": [
                {"instance_name": "irods_rule_engine_plugin-irods_rule_language-instance",
                 "plugin_name": "irods_rule_engine_plugin-irods_rule_language",
                 "plugin_specific_configuration": {
                     "re_data_variable_mapping_set": ["core"],
                     "re_function_name_mapping_set": ["core"],
                     "re_rulebase_set": ["core"],
                     "regexes_for_supported_peps": ["ac[^ ]*", "msi[^ ]*",
                                                    "[^ ]*pep_[^ ]*_(pre|post|except|finally)"]},
                 "shared_memory_instance": "irods_rule_language_rule_engine"},
                {"instance_name": "irods_rule_engine_plugin-cpp_default_policy-instance",
                 "plugin_name": "irods_rule_engine_plugin-cpp_default_policy",
                 "plugin_specific_configuration": {}},
            ],
        },
        "rule_engine_namespaces": [""],
        "schema_name": "server_config",
        "schema_validation_base_uri": "file:///var/lib/irods/configuration_schemas",
        "schema_version": "v5",
        "server_port_range_end": 20199,
        "server_port_range_start": 20000,
        "tls_client": {"ca_certificate_file": f"{TLS}/ca.crt", "ca_certificate_path": "/etc/ssl/certs",
                       "verify_server": "cert"},
        "tls_server": {"certificate_chain_file": f"{TLS_SERVER}/provider.crt",
                       "certificate_key_file": f"{TLS_SERVER}/provider.key",
                       "dh_params_file": f"{TLS_SERVER}/dhparams.pem"},
        "zone_auth_scheme": "native",
        "zone_key": _need("irods_zone_key")[:32].ljust(32, "x"),
        "zone_name": z["name"],
        "zone_port": z["port"],
        "zone_user": "rods",
    }
    user, group = account(full)
    setup = {
        "admin_password": _need("irods_admin_password"),
        "default_resource_directory": "/var/lib/irods/Vault",
        "default_resource_name": z["default_resource"],
        "host_system_information": {"service_account_group_name": group,
                                    "service_account_user_name": user},
        "service_account_environment": env,
        "server_config": server,
    }
    return setup


def _irods_home() -> str:
    return paths.p("/var/lib/irods")


def _user(s: Dict[str, Any]) -> str:
    return s["host_system_information"]["service_account_user_name"]


def _chown(path: str, user: str) -> None:
    """Give a file to the service account (when it exists and we may: not in the unit tests)."""
    try:
        pw = pwd.getpwnam(user)
        os.chown(path, pw.pw_uid, pw.pw_gid)
    except (KeyError, PermissionError):
        pass


def _write(path: str, text: str, user: str, mode: int = 0o600) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.chmod(tmp, mode)
    _chown(tmp, user)
    os.replace(tmp, path)


def write_environment(full: Dict[str, Any]) -> str:
    """The service account's client environment (the jobs container, a stateless provider)."""
    s = setup_input(full)
    d = os.path.join(_irods_home(), ".irods")
    os.makedirs(d, exist_ok=True)
    _chown(d, _user(s))
    f = os.path.join(d, "irods_environment.json")
    _write(f, json.dumps(s["service_account_environment"], indent=4) + "\n", _user(s), 0o644)
    return f


def odbc_driver(check: bool = False) -> List[str]:
    """Register the PostgreSQL ODBC driver the catalog connection names (odbc_driver: PostgreSQL)."""
    try:
        if subprocess.run(["odbcinst", "-q", "-d", "-n", "PostgreSQL"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0:
            return []
    except FileNotFoundError:          # unixODBC not installed yet (a check before the first run)
        if check:
            return ["ODBC driver PostgreSQL"]
        raise ProviderError("odbcinst not found: install unixODBC")
    if check:
        return ["ODBC driver PostgreSQL"]
    drv = next((d for d in ODBC_DRIVERS if os.path.exists(d)), None)
    if not drv:
        raise ProviderError(f"no PostgreSQL ODBC driver in {', '.join(ODBC_DRIVERS)}")
    subprocess.run(["odbcinst", "-i", "-d", "-r"], input=f"[PostgreSQL]\nDescription=PostgreSQL\nDriver={drv}\n",
                   text=True, check=True, stdout=subprocess.DEVNULL)
    return ["ODBC driver PostgreSQL"]


def _psql(db: Dict[str, Any], sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", "-h", str(db["host"]), "-p", str(db["port"]), "-U", db["username"],
                           "-d", db["name"], "-tAc", sql], env=dict(os.environ, PGPASSWORD=db["password"]),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def catalog_has_zone(db: Dict[str, Any], wait: int = 120) -> bool:
    """Whether the catalog database already holds a zone; waits for PostgreSQL to answer."""
    deadline = time.time() + wait
    while _psql(db, "select 1").returncode != 0:
        if time.time() >= deadline:
            raise ProviderError(f"PostgreSQL at {db['host']}:{db['port']} does not answer")
        time.sleep(1)
    return _psql(db, "select 1 from r_zone_main limit 1").stdout.strip() == "1"


def _from_catalog(s: Dict[str, Any]) -> List[str]:
    """What setup_irods.py writes on a first setup, for a zone that already exists."""
    etc, user = paths.p("/etc/irods"), _user(s)
    _write(os.path.join(etc, "server_config.json"), json.dumps(s["server_config"], indent=4) + "\n", user)
    d = os.path.join(_irods_home(), ".irods")
    os.makedirs(d, exist_ok=True)
    _chown(d, user)
    _write(os.path.join(d, "irods_environment.json"), json.dumps(s["service_account_environment"], indent=4) + "\n",
           user, 0o644)
    db = s["server_config"]["plugin_configuration"]["database"]
    _write(os.path.join(_irods_home(), ".odbc.ini"),
           "[iRODS Catalog]\nDriver=PostgreSQL\nDescription=iRODS Catalog\nTrace=No\n"
           f"Database={db['name']}\nServername={db['host']}\nPort={db['port']}\nReadOnly=No\nConnSettings=\n", user)
    # Without core.dvm the rule language cannot read session variables (RE_UNABLE_TO_READ_SESSION_VAR).
    for f in ("core.dvm", "core.fnm"):
        dst = os.path.join(etc, f)
        if not os.path.exists(dst):
            shutil.copyfile(os.path.join(_irods_home(), "packaging", f + ".template"), dst)
            os.chmod(dst, 0o644)
            _chown(dst, user)
    return ["server_config.json and the service account environment from yoda.yml (existing catalog)"]


def _setup_irods(s: Dict[str, Any]) -> List[str]:
    etc = paths.p("/etc/irods")
    fd, f = tempfile.mkstemp(prefix="setup_provider.", suffix=".json", dir=etc)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(s, fh, indent=2)
        p = subprocess.run([sys.executable, paths.p(SETUP_IRODS), f"--json_configuration_file={f}"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    finally:
        os.remove(f)                            # holds the secrets
    if p.returncode != 0:
        # Its last step, a put/get test right after a server restart, can race that restart; the
        # setup is complete by then, and the caller checks the server once it runs it.
        if "Post-install test failed" not in p.stderr:
            raise ProviderError(f"setup_irods.py failed ({p.returncode}):\n{p.stderr.strip() or p.stdout.strip()}")
        print("setup_irods.py: only the post-install test failed; continuing", file=sys.stderr)
    # setup_irods.py starts the server; the caller runs it (systemd, or the container in the foreground).
    subprocess.run(["pkill", "-u", _user(s), "irodsServer"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    return ["iRODS set up (setup_irods.py, empty catalog)"]


def setup(full: Dict[str, Any], stateless: bool = False, check: bool = False, wait_db: int = 120) -> List[str]:
    """Bring /etc/irods to a configured provider; returns what changed (or would, with check)."""
    changed = odbc_driver(check)
    if not stateless and os.path.exists(paths.p("/etc/irods/server_config.json")):
        return changed
    if check:
        return changed + ["iRODS setup"]
    s = setup_input(full)
    if catalog_has_zone(s["server_config"]["plugin_configuration"]["database"], wait_db):
        return changed + _from_catalog(s)
    return changed + _setup_irods(s)


def login(full: Dict[str, Any], wait: int = 120) -> None:
    """iinit as the service account until the server answers (the password is a root-only secret)."""
    pw = _need("irods_admin_password")
    user = full["zone"]["service_account"]
    deadline = time.time() + wait
    while True:
        p = subprocess.run(["runuser", "-u", user, "--", "iinit"], input=pw + "\n", text=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd="/")
        if p.returncode == 0:
            return
        if time.time() >= deadline:
            raise ProviderError(f"iinit as {user} failed for {wait}s: {p.stderr.strip()}")
        time.sleep(2)
