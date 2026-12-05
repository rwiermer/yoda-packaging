import json
import os
import subprocess

import pytest

from yoda_admin import paths, provider, secrets

from conftest import write


class FakeSys:
    """Records the commands provider runs and answers them like a host would."""

    def __init__(self, odbc=True, zone=False, setup_rc=0, setup_err=""):
        self.calls, self.odbc, self.zone, self.setup_rc, self.setup_err = [], odbc, zone, setup_rc, setup_err

    def __call__(self, args, **kw):
        self.calls.append(args)
        out, rc, err = "", 0, ""
        if args[:2] == ["odbcinst", "-q"]:
            rc = 0 if self.odbc else 1
        elif args[0] == "psql":
            assert kw["env"]["PGPASSWORD"] == secrets.read("icat_db_password")
            out = "1" if (args[-1] == "select 1" or self.zone) else ""
        elif "setup_irods.py" in args[1]:
            cfg = args[2].split("=", 1)[1]
            assert json.load(open(cfg))["admin_password"] == secrets.read("irods_admin_password")
            rc, err = self.setup_rc, self.setup_err
        return subprocess.CompletedProcess(args, rc, out, err)

    def ran(self, name):
        return [c for c in self.calls if any(name in str(a) for a in c)]


@pytest.fixture
def host(root, monkeypatch, full):
    secrets.init()
    monkeypatch.setattr(provider.time, "sleep", lambda s: None)
    os.makedirs(paths.p("/etc/irods"))
    write(paths.p("/var/lib/irods/packaging/core.dvm.template"), "dvm\n")
    write(paths.p("/var/lib/irods/packaging/core.fnm.template"), "fnm\n")

    def use(fake):
        monkeypatch.setattr(provider.subprocess, "run", fake)
        return fake
    return use


def test_setup_input_from_config_and_secrets(root, full):
    secrets.init()
    s = provider.setup_input(full)
    sc = s["server_config"]
    assert sc["zone_name"] == full["zone"]["name"] and sc["catalog_provider_hosts"] == [full["zone"]["host"]]
    assert sc["plugin_configuration"]["database"]["password"] == secrets.read("icat_db_password")
    assert len(sc["zone_key"]) == 32 and len(sc["negotiation_key"]) == 32
    assert s["service_account_environment"]["irods_zone_name"] == full["zone"]["name"]


def test_setup_input_needs_the_secrets(root, full):
    with pytest.raises(provider.ProviderError, match="missing secret"):
        provider.setup_input(full)


def test_empty_catalog_runs_setup_irods_and_removes_its_input(host, full):
    fake = host(FakeSys())
    changed = provider.setup(full)
    assert changed == ["iRODS set up (setup_irods.py, empty catalog)"]
    assert fake.ran("setup_irods.py") and fake.ran("pkill")
    assert os.listdir(paths.p("/etc/irods")) == []          # the input with the secrets is gone


def test_post_install_test_failure_is_tolerated_other_failures_not(host, full):
    host(FakeSys(setup_rc=1, setup_err="... Post-install test failed ..."))
    provider.setup(full)
    host(FakeSys(setup_rc=1, setup_err="database error"))
    with pytest.raises(provider.ProviderError, match="database error"):
        provider.setup(full)
    assert os.listdir(paths.p("/etc/irods")) == []


def test_existing_catalog_writes_what_setup_irods_would(host, full):
    fake = host(FakeSys(zone=True))
    provider.setup(full)
    assert not fake.ran("setup_irods.py")
    sc = json.load(open(paths.p("/etc/irods/server_config.json")))
    assert sc["zone_name"] == full["zone"]["name"]
    assert oct(os.stat(paths.p("/etc/irods/server_config.json")).st_mode & 0o777) == "0o600"
    env = json.load(open(paths.p("/var/lib/irods/.irods/irods_environment.json")))
    assert env["irods_user_name"] == "rods"
    assert "Database=" + full["database"]["name"] in open(paths.p("/var/lib/irods/.odbc.ini")).read()
    assert open(paths.p("/etc/irods/core.dvm")).read() == "dvm\n"


def test_configured_host_changes_nothing_unless_stateless(host, full):
    write(paths.p("/etc/irods/server_config.json"), "{}")
    fake = host(FakeSys(zone=True))
    assert provider.setup(full) == []
    assert not fake.ran("psql")
    provider.setup(full, stateless=True)                    # containers: the catalog decides
    assert json.load(open(paths.p("/etc/irods/server_config.json")))["zone_name"] == full["zone"]["name"]


def test_check_reports_and_changes_nothing(host, full):
    fake = host(FakeSys(odbc=False))
    assert provider.setup(full, check=True) == ["ODBC driver PostgreSQL", "iRODS setup"]
    assert [c[:2] for c in fake.calls] == [["odbcinst", "-q"]]
    write(paths.p("/etc/irods/server_config.json"), "{}")
    host(FakeSys())
    assert provider.setup(full, check=True) == []


def test_database_that_never_answers(host, full):
    class Down(FakeSys):
        def __call__(self, args, **kw):
            if args[0] == "psql":
                return subprocess.CompletedProcess(args, 2, "", "connection refused")
            return super().__call__(args, **kw)
    host(Down())
    with pytest.raises(provider.ProviderError, match="does not answer"):
        provider.setup(full, wait_db=0)


def test_service_account_comes_from_yoda_yml(root, full):
    import getpass
    import grp
    import pwd
    secrets.init()
    assert provider.setup_input(full)["host_system_information"] == {
        "service_account_user_name": "irods", "service_account_group_name": "irods"}   # not on this host yet
    me = getpass.getuser()
    full["zone"]["service_account"] = me
    assert provider.account(full) == (me, grp.getgrgid(pwd.getpwnam(me).pw_gid).gr_name)
    assert provider.setup_input(full)["host_system_information"]["service_account_user_name"] == me
