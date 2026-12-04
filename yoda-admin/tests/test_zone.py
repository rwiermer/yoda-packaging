import sys
import os

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import paths, zone

from fake_irods import FakeIrods


@pytest.fixture
def irods(root, monkeypatch):
    fake = FakeIrods()
    monkeypatch.setattr(zone.subprocess, "run", fake)
    for s in ("default-3", "core-2"):
        os.makedirs(os.path.join(paths.RULESET_ROOT, "schemas", s))
    for d in ("terms", "templates", "licenses", "file_formats"):
        os.makedirs(os.path.join(paths.RULESET_ROOT, d))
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
