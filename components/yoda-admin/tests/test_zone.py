import sys
import os

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import paths, zone

from conftest import write
from fake_irods import FakeIrods


@pytest.fixture
def irods(root, monkeypatch):
    fake = FakeIrods()
    monkeypatch.setattr(zone.subprocess, "run", fake)
    for s in ("default-3", "core-2"):
        os.makedirs(os.path.join(paths.RULESET_ROOT, "schemas", s))
        for f in ("metadata.json", "uischema.json"):
            with open(os.path.join(paths.RULESET_ROOT, "schemas", s, f), "w") as fh:
                fh.write(f'{{"schema": "{s}", "file": "{f}"}}')
    for d in ("terms", "templates", "licenses", "file_formats"):
        os.makedirs(os.path.join(paths.RULESET_ROOT, d))
    write(os.path.join(paths.SECRETS, "icat_db_password"), "dbpw", 0o600)
    return fake


def test_fresh_zone_reaches_latest_and_second_run_changes_nothing(irods):
    full = cfgmod.with_defaults({})
    c = zone.upgrade(full)
    assert zone.status(full) == {"zone": "tempZone", "version": zone.LATEST, "latest": zone.LATEST, "pending": []}
    assert "/tempZone/yoda/revisions" in irods.colls
    assert {"/tempZone/yoda/schemas/default-3", "/tempZone/yoda/schemas/core-2",
            "/tempZone/yoda/terms", "/tempZone/yoda/file_formats"} <= irods.colls
    assert irods.avus[("/tempZone/yoda", "org_yoda_instance")] == "yoda"
    assert c.changed
    assert ("/tempZone", zone.LOCK_ATTR) not in irods.avus  # lock released

    again = zone.upgrade(full)
    assert again.changed == []


def test_migrations_run_once_in_order(irods):
    full = cfgmod.with_defaults({})
    irods.avus[("/tempZone", zone.VERSION_ATTR)] = "1"
    zone.upgrade(full)
    assert not any(a[0].endswith("group-manager-setup.sh") for a in irods.log)
    sets = [a[-1] for a in irods.log if a[:2] == ["imeta", "set"] and a[4] == zone.VERSION_ATTR]
    assert sets == [str(n) for n in range(2, zone.LATEST + 1)]


def test_held_lock_blocks_a_second_upgrade(irods):
    import time
    irods.avus[("/tempZone", zone.LOCK_ATTR)] = f"other:1:{int(time.time())}"
    with pytest.raises(zone.ZoneError, match="already running"):
        zone.upgrade(cfgmod.with_defaults({}))
    assert ("/tempZone", zone.VERSION_ATTR) not in irods.avus


def test_stale_lock_is_taken_over(irods):
    irods.avus[("/tempZone", zone.LOCK_ATTR)] = "other:1:1000"
    zone.upgrade(cfgmod.with_defaults({}))
    assert irods.avus[("/tempZone", zone.VERSION_ATTR)] == str(zone.LATEST)


def test_dry_run_writes_nothing(irods, capsys):
    zone.upgrade(cfgmod.with_defaults({}), dry_run=True)
    assert irods.log == []
    assert "would run:" in capsys.readouterr().out


def test_failed_step_releases_lock_and_keeps_version(irods, monkeypatch):
    def boom(c):
        raise zone.ZoneError("boom")
    monkeypatch.setattr(zone, "MIGRATIONS", zone.MIGRATIONS[:1] + [(2, "boom", boom)] + zone.MIGRATIONS[2:])
    with pytest.raises(zone.ZoneError):
        zone.upgrade(cfgmod.with_defaults({}))
    assert irods.avus[("/tempZone", zone.VERSION_ATTR)] == "1"
    assert ("/tempZone", zone.LOCK_ATTR) not in irods.avus


def test_selected_schemas_and_unknown_schema(irods):
    full = cfgmod.with_defaults({"content": {"schemas": {"core-2": {"active": False}}}})
    zone.upgrade(full)
    assert irods.avus[("/tempZone/yoda/schemas/core-2", "org_schema_user_selectable")] == "False"
    assert "/tempZone/yoda/schemas/default-3" not in irods.colls
    with pytest.raises(zone.ZoneError, match="not shipped"):
        zone.upgrade(cfgmod.with_defaults({"content": {"schemas": {"nope": {}}}}))


def test_instance_avus_follow_config(irods):
    zone.upgrade(cfgmod.with_defaults({}))
    zone.upgrade(cfgmod.with_defaults({"instance": {"name": "acme", "datacite_prefix": "10.1234"}}))
    assert irods.avus[("/tempZone/yoda", "org_yoda_instance")] == "acme"
    assert irods.avus[("/tempZone/yoda", "org_datacite_prefix")] == "10.1234"


def test_migration_numbers_are_unique_and_increasing():
    nums = [n for n, _t, _f in zone.MIGRATIONS]
    assert nums == sorted(set(nums)) and nums[0] == 1


def test_home_access_anonymous_user_and_empty_public_removed(irods):
    zone.upgrade(cfgmod.with_defaults({}))
    assert "anonymous" in irods.users
    assert ("/tempZone/home", "read", "public") in irods.acls
    assert ("/tempZone/home", "read", "anonymous") in irods.acls
    assert "/tempZone/home/public" not in irods.colls
    assert irods.sq == {"keepThisOne"}


def test_non_empty_public_collection_is_kept(irods):
    irods.colls.add("/tempZone/home/public/data")
    zone.upgrade(cfgmod.with_defaults({}))
    assert "/tempZone/home/public" in irods.colls


def test_pam_grid_configuration(irods):
    zone.upgrade(cfgmod.with_defaults({"zone": {"auth_scheme": "pam_password", "pam_password_min_time": 3600}}))
    assert irods.grid[("authentication", "password_min_time")] == "3600"
    assert zone.upgrade(cfgmod.with_defaults({"zone": {"auth_scheme": "pam_password",
                                                       "pam_password_min_time": 3600}})).changed == []


def test_native_auth_leaves_grid_configuration(irods):
    zone.upgrade(cfgmod.with_defaults({"zone": {"auth_scheme": "native"}}))
    assert irods.grid == {}


def test_token_database_created_once(irods, monkeypatch):
    from yoda_admin import secrets
    from conftest import write
    write(os.path.join(paths.SECRETS, "token_database_password"), "pw\n", 0o600)
    # Stand-in for the ruleset's vendored sqlcipher3: plain sqlite3 (PRAGMA key is ignored).
    site = paths.p("/usr/lib/yoda/ruleset/site-packages/sqlcipher3")
    write(os.path.join(site, "__init__.py"), "", 0o644)
    write(os.path.join(site, "dbapi2.py"), "from sqlite3 import *\n", 0o644)
    from fake_irods import REAL_RUN as real_run
    monkeypatch.setattr(zone.subprocess, "run",
                        lambda args, **kw: real_run(args, **kw) if args[0] == sys.executable else irods(args, **kw))
    full = cfgmod.with_defaults({"features": {"tokens": True}})
    c = zone.upgrade(full)
    assert "token database" in c.changed
    assert os.path.exists(os.path.join(paths.RULESET_VAR, "accesstokens.db"))
    db = os.path.join(paths.RULESET_VAR, "accesstokens.db")
    import sqlite3
    cols = [r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(tokens)")]
    assert cols == ["user", "label", "token", "gen_time", "exp_time"]
    assert oct(os.stat(db).st_mode & 0o777) == "0o600"
    assert "token database" not in zone.upgrade(full).changed


def test_token_database_needs_secret(irods):
    with pytest.raises(zone.ZoneError, match="token_database_password"):
        zone.upgrade(cfgmod.with_defaults({"features": {"tokens": True}}))


def _schema_tool_calls(irods):
    return [a for a in irods.log if a[0] == "python3" and a[1].endswith("update-schema.py")]


def test_converged_schemas_are_checked_with_three_queries(irods):
    full = cfgmod.with_defaults({})
    zone.upgrade(full)
    assert len(_schema_tool_calls(irods)) == 3          # core-2, default-3 and default
    irods.log.clear()
    irods.queries = 0
    again = zone.upgrade(full)
    assert again.changed == []
    assert _schema_tool_calls(irods) == []
    assert irods.queries == 3


def test_changed_schema_file_is_synced_again(irods):
    full = cfgmod.with_defaults({})
    zone.upgrade(full)
    with open(os.path.join(paths.RULESET_ROOT, "schemas", "core-2", "uischema.json"), "a") as fh:
        fh.write(" ")
    irods.log.clear()
    c = zone.upgrade(full)
    assert [a[-1] for a in _schema_tool_calls(irods)] == ["/tempZone/yoda/schemas/core-2"]
    assert c.changed == ["schema core-2"]


def test_schema_replica_out_of_date_or_missing_is_synced(irods):
    full = cfgmod.with_defaults({})
    zone.upgrade(full)
    irods.objs["/tempZone/yoda/schemas/core-2/metadata.json"].append("sha2:stale")
    del irods.objs["/tempZone/yoda/schemas/default/uischema.json"]
    irods.log.clear()
    zone.upgrade(full)
    assert sorted(a[-1] for a in _schema_tool_calls(irods)) == ["/tempZone/yoda/schemas/core-2",
                                                               "/tempZone/yoda/schemas/default"]


def test_schema_selectable_avu_follows_config_without_a_sync(irods):
    zone.upgrade(cfgmod.with_defaults({}))
    irods.log.clear()
    zone.upgrade(cfgmod.with_defaults({"content": {"schemas": {"core-2": {"active": False},
                                                                "default-3": {}}}}))
    assert _schema_tool_calls(irods) == []
    assert irods.avus[("/tempZone/yoda/schemas/core-2", "org_schema_user_selectable")] == "False"


def test_failed_query_falls_back_to_the_tool_per_schema(irods):
    full = cfgmod.with_defaults({})
    zone.upgrade(full)
    irods.iquest_fails = True
    irods.log.clear()
    assert zone.upgrade(full).changed == []
    assert len(_schema_tool_calls(irods)) == 3


def test_dry_run_reports_a_schema_out_of_sync(irods):
    full = cfgmod.with_defaults({})
    zone.upgrade(full)
    with open(os.path.join(paths.RULESET_ROOT, "schemas", "default-3", "metadata.json"), "a") as fh:
        fh.write(" ")
    irods.log.clear()
    c = zone.upgrade(full, dry_run=True)
    assert irods.log == []
    assert sorted(c.changed) == ["default schema", "schema default-3"]


def test_public_host_avus_and_verbose_mode(irods):
    zone.upgrade(cfgmod.with_defaults({"urls": {"public": "public.example.org"},
                                       "publication": {"public_host": "inbox.internal", "verbose": True}}))
    assert irods.avus[("/tempZone/yoda", "org_public_host")] == "inbox.internal"
    assert irods.avus[("/tempZone/yoda", "org_public_vhost")] == "public.example.org"
    assert irods.avus[("/tempZone/yoda", "org_moai_host")] == "public.example.org"
    assert irods.avus[("/tempZone/yoda", "org_publication_verbose_mode")] == "Yes"
    zone.upgrade(cfgmod.with_defaults({"urls": {"public": "public.example.org:8443"}}))
    assert ("/tempZone/yoda", "org_publication_verbose_mode") not in irods.avus
    assert irods.avus[("/tempZone/yoda", "org_public_host")] == "public.example.org"


def test_catalog_indexes_created_once_with_the_extension(irods):
    zone.upgrade(cfgmod.with_defaults({}))
    assert irods.pg_ext == {"pg_trgm"}
    assert set(irods.pg_idx) == set(zone.CATALOG_INDEXES)
    assert irods.pg_env["PGPASSWORD"] == "dbpw"
    n = len(irods.log)
    assert zone.upgrade(cfgmod.with_defaults({})).changed == []
    assert not [a for a in irods.log[n:] if a[0] == "psql"]


def test_invalid_catalog_index_is_rebuilt(irods):
    irods.pg_ext.add("pg_trgm")
    irods.pg_idx = {n: "t" for n in zone.CATALOG_INDEXES}
    irods.pg_idx["idx_yoda_meta1"] = "f"      # an interrupted CREATE INDEX CONCURRENTLY
    c = zone.upgrade(cfgmod.with_defaults({}))
    assert "catalog index idx_yoda_meta1" in c.changed
    assert irods.pg_idx["idx_yoda_meta1"] == "t"
    assert [a[1].split()[0] for a in irods.log if a[0] == "psql"] == ["DROP", "CREATE"]


def test_catalog_indexes_off_drops_them(irods):
    irods.pg_ext.add("pg_trgm")
    irods.pg_idx = {n: "t" for n in zone.CATALOG_INDEXES}
    zone.upgrade(cfgmod.with_defaults({"database": {"yoda_indexes": False}}))
    assert irods.pg_idx == {}


def test_catalog_password_from_server_config(irods):
    import json
    os.remove(os.path.join(paths.SECRETS, "icat_db_password"))
    write(paths.p("/etc/irods/server_config.json"),
          json.dumps({"plugin_configuration": {"database": {"password": "fromcfg"}}}))
    zone.upgrade(cfgmod.with_defaults({}))
    assert irods.pg_env["PGPASSWORD"] == "fromcfg"


def test_extension_denied_says_what_to_do(irods):
    irods.pg_ext_denied = True
    with pytest.raises(zone.ZoneError, match="CREATE EXTENSION pg_trgm.*yoda_indexes: false"):
        zone.upgrade(cfgmod.with_defaults({}))
    assert ("/tempZone", zone.LOCK_ATTR) not in irods.avus


def test_unreadable_secret_falls_back_to_server_config(irods, monkeypatch):
    import json
    from yoda_admin import secrets

    def denied(name):
        raise PermissionError(13, "Permission denied", name)
    monkeypatch.setattr(secrets, "read", denied)
    write(paths.p("/etc/irods/server_config.json"),
          json.dumps({"plugin_configuration": {"database": {"password": "fromcfg"}}}))
    zone.upgrade(cfgmod.with_defaults({}))
    assert irods.pg_env["PGPASSWORD"] == "fromcfg"


def test_missing_contrib_says_to_install_it(irods, monkeypatch):
    real = irods._psql

    def no_control(sql):
        if sql.startswith("CREATE EXTENSION"):
            return 3, ""
        return real(sql)
    monkeypatch.setattr(irods, "_psql", no_control)
    orig = zone.subprocess.run

    def run(args, **kw):
        p = orig(args, **kw)
        if args[0] == "psql" and p.returncode:
            p.stderr = 'ERROR:  could not open extension control file "/usr/share/pgsql/extension/pg_trgm.control"'
        return p
    monkeypatch.setattr(zone.subprocess, "run", run)
    with pytest.raises(zone.ZoneError, match="postgresql-contrib.*yoda_indexes: false"):
        zone.upgrade(cfgmod.with_defaults({}))
