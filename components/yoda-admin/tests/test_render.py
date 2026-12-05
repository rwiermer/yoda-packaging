import grp
import os
import pwd
import stat

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import paths, render

from conftest import write


def parse_cfg(text):
    """Parse rules_uu.cfg the way the ruleset does (util/config.py): `key = 'value'` or `key =`."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        k, _, v = line.partition("=")
        v = v.strip()
        assert v == "" or (v.startswith("'") and v.endswith("'")), line
        out[k.strip()] = v[1:-1] if v else None
    return out


def test_rules_uu_cfg_maps_structured_sections(root):
    full = cfgmod.with_defaults({"zone": {"default_resource": "r1", "replication_resources": ["r2", "r3"]},
                                 "features": {"deposit": True, "tokens": True},
                                 "urls": {"eus": "eus.example.org"},
                                 "jobs": {"data_package_archive": True}})
    cfg = parse_cfg(render.rules_uu_cfg(full))
    assert cfg["resource_primary"] == "r1"
    assert cfg["resource_replica"] == "r2 r3"
    assert cfg["resource_research"] == "r1"
    assert cfg["enable_deposit"] == "true"
    assert cfg["enable_open_search"] == "false"
    assert cfg["eus_api_fqdn"] == "eus.example.org"
    assert cfg["eus_api_port"] == "8443"
    assert cfg["enable_data_package_archive"] == "true"
    assert cfg["token_database"].endswith("/var/lib/yoda/ruleset/accesstokens.db")
    assert "enable_inactivity_notification" not in cfg


def test_empty_list_is_quoted(root):
    full = cfgmod.with_defaults({"zone": {"replication_resources": []}})
    text = render.rules_uu_cfg(full)
    assert any(l.startswith("resource_replica") and l.endswith("= ''") for l in text.splitlines())


def test_ruleset_passthrough_overrides_derived_values(root):
    full = cfgmod.with_defaults({"ruleset": {"enable_deposit": False, "smtp_server": "smtp://m:25"}})
    cfg = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults({"features": {"deposit": True},
                                                              "ruleset": full["ruleset"]})))
    assert cfg["enable_deposit"] == "false"
    assert cfg["smtp_server"] == "smtp://m:25"


def test_secrets_come_from_files(root):
    write(os.path.join(paths.SECRETS, "smtp_password"), "s3cret\n", 0o600)
    cfg = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults({})))
    assert cfg["smtp_password"] == "s3cret"
    assert "datacite_password" not in cfg


def test_newline_in_value_is_refused(root):
    with pytest.raises(ValueError):
        render.rules_uu_cfg(cfgmod.with_defaults({"ruleset": {"smtp_server": "a\nb = 'x'"}}))


def flask_namespace(full):
    ns = {}
    exec(compile(render.flask_cfg(full, "2.1.4-1"), "flask.cfg", "exec"), ns)
    return ns


def test_flask_cfg_is_python_with_expected_values(root):
    full = cfgmod.with_defaults({"zone": {"host": "provider", "port": 1247, "auth_scheme": "native"},
                                 "portal": {"title": "My Yoda"}})
    ns = flask_namespace(full)
    assert ns["PORTAL_TITLE_TEXT"] == "My Yoda"
    assert ns["IRODS_ICAT_HOSTNAME"] == "provider"
    assert ns["IRODS_ICAT_PORT"] == "1247"
    assert ns["IRODS_AUTH_SCHEME"] == "native"
    assert ns["YODA_VERSION"] == "2.1.4-1"
    assert ns["SESSION_COOKIE_SECURE"] is True
    assert ns["OIDC_ENABLED"] is False
    assert ns["SECRET_KEY"] is None  # no secret file in this root


def test_flask_cfg_cannot_be_injected(root):
    evil = "x'\nimport os; os.system('false')\n'"
    ns = flask_namespace(cfgmod.with_defaults({"portal": {"title": evil}}))
    assert ns["PORTAL_TITLE_TEXT"] == evil
    assert "os" not in ns


def test_flask_cfg_reads_secret_at_runtime(root):
    write(os.path.join(paths.SECRETS, "flask_secret_key"), "k3y\n", 0o600)
    text = render.flask_cfg(cfgmod.with_defaults({}), "v")
    assert "k3y" not in text
    assert flask_namespace(cfgmod.with_defaults({}))["SECRET_KEY"] == "k3y"


def test_flask_cfg_oidc(root):
    full = cfgmod.with_defaults({"urls": {"portal": "portal.example.org"},
                                 "portal": {"oidc": {"client_id": "yoda", "auth_base_uri": "https://idp/auth",
                                                     "scopes": "openid email"}}})
    ns = flask_namespace(full)
    assert ns["OIDC_ENABLED"] is True
    assert ns["OIDC_CALLBACK_URI"] == "https://portal.example.org/user/callback"
    assert ns["OIDC_AUTH_URI"].startswith("https://idp/auth?response_type=code&client_id=yoda")
    assert ns["OIDC_CLIENT_SECRET"] is None


def test_render_all_writes_atomically_with_modes_and_is_idempotent(root):
    write(paths.p("/usr/share/yoda/ruleset-irods/core.re.in"), "acSetRescSchemeForCreate { msiSetDefaultResc(\"@DEFAULT_RESC@\",\"forced\"); }\n")
    raw = {"zone": {"default_resource": "vaultResc"}}
    changed = render.render_all(raw, ["ruleset", "portal"], "2.1.4-1")
    cfg = os.path.join(paths.GENERATED, "ruleset", "rules_uu.cfg")
    core = os.path.join(paths.GENERATED, "ruleset", "core.re")
    flask = os.path.join(paths.GENERATED, "portal", "flask.cfg")
    assert sorted(changed) == sorted([cfg, core, flask])
    assert stat.S_IMODE(os.stat(cfg).st_mode) == 0o640
    assert stat.S_IMODE(os.stat(flask).st_mode) == 0o644
    assert '"vaultResc"' in open(core).read()
    assert not [f for f in os.listdir(os.path.dirname(cfg)) if f.startswith(".tmp-")]
    assert render.render_all(raw, ["ruleset", "portal"], "2.1.4-1") == []


def test_render_check_reports_drift_and_writes_nothing(root):
    raw = {"zone": {"default_resource": "vaultResc"}}
    cfg = os.path.join(paths.GENERATED, "ruleset", "rules_uu.cfg")
    flask = os.path.join(paths.GENERATED, "portal", "flask.cfg")
    # Nothing rendered yet: everything is drift, and nothing appears.
    assert sorted(render.render_all(raw, ["ruleset", "portal"], "1", dry_run=True)) == sorted([cfg, flask])
    assert not os.path.exists(cfg)
    render.render_all(raw, ["ruleset", "portal"], "1")
    assert render.render_all(raw, ["ruleset", "portal"], "1", dry_run=True) == []
    # A hand edit and a loosened mode are drift; --check leaves them, a render repairs them.
    with open(flask, "a") as fh:
        fh.write("DEBUG = True\n")
    os.chmod(cfg, 0o644)
    assert sorted(render.render_all(raw, ["ruleset", "portal"], "1", dry_run=True)) == sorted([cfg, flask])
    assert "DEBUG = True" in open(flask).read() and stat.S_IMODE(os.stat(cfg).st_mode) == 0o644
    assert sorted(render.render_all(raw, ["ruleset", "portal"], "1")) == sorted([cfg, flask])
    assert "DEBUG = True" not in open(flask).read() and stat.S_IMODE(os.stat(cfg).st_mode) == 0o640
    assert render.render_all(raw, ["ruleset", "portal"], "1", dry_run=True) == []


def test_render_only_installed_components(root):
    changed = render.render_all({}, ["portal"], "v")
    assert all("/portal/" in c for c in changed)


def test_link_themes_later_sources_override(root):
    for d, names in ((paths.THEME_DIRS[0], ["uu", "vu"]), (paths.THEME_DIRS[2], ["uu", "site"])):
        for n in names:
            os.makedirs(os.path.join(d, n))
    dest = os.path.join(paths.PORTAL_VAR, "themes")
    os.makedirs(dest)
    os.symlink("/nonexistent", os.path.join(dest, "removed"))
    assert render.link_themes(dest) == ["site", "uu", "vu"]
    assert os.readlink(os.path.join(dest, "uu")) == os.path.join(paths.THEME_DIRS[2], "uu")
    assert not os.path.lexists(os.path.join(dest, "removed"))


def test_token_settings_reach_the_ruleset(root):
    cfg = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults({"features": {"tokens": True}})))
    assert (cfg["token_length"], cfg["token_lifetime"], cfg["token_expiration_notification"]) == ("32", "72", "24")
    assert "token_length" not in parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults({})))


def test_irods_component_owns_catalog_connection_and_tls(root):
    import getpass
    import json
    me = getpass.getuser()
    write(os.path.join(paths.SECRETS, "icat_db_password"), "new-pw\n", 0o600)
    write(paths.p("/etc/yoda/tls/provider.key"), "KEY\n", 0o600)
    cfg = paths.p("/etc/irods/server_config.json")
    sc = {"plugin_configuration": {"database": {"technology": "postgres", "host": "localhost", "port": 5432,
                                                "name": "ICAT", "username": "irods", "password": "old-pw",
                                                "odbc_driver": "PostgreSQL"}},
          "zone_key": "keep-me"}
    write(cfg, json.dumps(sc), 0o600)
    raw = {"zone": {"service_account": me}, "database": {"host": "db.example.org"}}
    key = paths.p("/etc/irods/tls/provider.key")
    # Check mode: both differ, nothing written.
    acct = paths.p("/etc/irods/service_account.config")
    assert sorted(render.render_all(raw, ["irods"], "1", dry_run=True)) == sorted(
        [paths.p("/etc/irods/tls"), key, acct, cfg])
    assert json.load(open(cfg))["plugin_configuration"]["database"]["password"] == "old-pw"
    assert sorted(render.render_all(raw, ["irods"], "1")) == sorted([paths.p("/etc/irods/tls"), key, acct, cfg])
    group = grp.getgrgid(pwd.getpwnam(me).pw_gid).gr_name
    assert open(acct).read() == f"IRODS_SERVICE_ACCOUNT_NAME={me}\nIRODS_SERVICE_GROUP_NAME={group}\n"
    db = json.load(open(cfg))["plugin_configuration"]["database"]
    assert (db["host"], db["password"], db["odbc_driver"]) == ("db.example.org", "new-pw", "PostgreSQL")
    assert json.load(open(cfg))["zone_key"] == "keep-me"             # iRODS's own settings stay
    assert open(key).read() == "KEY\n" and stat.S_IMODE(os.stat(key).st_mode) == 0o600
    assert render.render_all(raw, ["irods"], "1") == []
    assert render.render_all(raw, ["irods"], "1", dry_run=True) == []


def test_irods_component_needs_the_service_account(root):
    assert render.render_all({"zone": {"service_account": "no-such-user-xyz"}}, ["irods"], "1") == []


def test_flask_cfg_reloads_templates_only_in_development(root):
    assert flask_namespace(cfgmod.with_defaults({"environment": "development"}))["TEMPLATES_AUTO_RELOAD"] is True
    assert flask_namespace(cfgmod.with_defaults({}))["TEMPLATES_AUTO_RELOAD"] is False


PUB = {"publication": {"enabled": True, "public_host": "inbox.internal", "public_ssh_port": 2222,
                       "public_host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGl1YmxpY2F0aW9uLXRlc3Qta2V5LWZvci15b2Rh"},
       "datacite": {"mode": "test", "username": "UU.YODA", "publisher": "UU"},
       "instance": {"datacite_prefix": "10.80000"}}


def test_datacite_settings_only_with_publication(root):
    write(os.path.join(paths.SECRETS, "datacite_password"), "dc\n", 0o600)
    cfg = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults(PUB)))
    assert cfg["datacite_rest_api_url"] == "https://api.test.datacite.org"
    assert cfg["datacite_username"] == "UU.YODA"
    assert cfg["datacite_publisher"] == "UU"
    assert cfg["datacite_tls_verify"] == "true"
    assert cfg["datacite_password"] == "dc"
    off = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults({})))
    assert "datacite_rest_api_url" not in off and "datacite_username" not in off


def test_mock_mode_needs_no_datacite_secret(root):
    cfg = parse_cfg(render.rules_uu_cfg(cfgmod.with_defaults(
        {"publication": {"enabled": True}, "datacite": {"mode": "mock"}})))
    assert cfg["datacite_rest_api_url"] == "http://datacite-mock:8080"
    assert cfg["datacite_password"] == "mock"


@pytest.fixture
def service_account(root, monkeypatch, tmp_path):
    """The iRODS service account is the user running the tests, with its home under the root."""
    import pwd
    home = "/var/lib/irods"
    me = pwd.getpwuid(os.getuid())
    acct = pwd.struct_passwd((me.pw_name, "x", me.pw_uid, me.pw_gid, "", home, "/bin/sh"))
    monkeypatch.setattr(render.pwd, "getpwnam", lambda _n: acct)
    return str(root) + home


def test_publication_ssh_files(service_account):
    from yoda_admin import secrets
    secrets.init()
    full = cfgmod.with_defaults(PUB)
    changed = render.publication_files(full)
    key = os.path.join(service_account, ".ssh", "yoda_publication")
    dropin = paths.p(render.SSH_DROPIN)
    known = os.path.join(paths.GENERATED, "publication", "known_hosts")
    assert set(changed) == {os.path.dirname(key), key, dropin, known}
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(os.path.dirname(key)).st_mode) == 0o700
    assert open(key).read() == secrets.read("publication_ssh_key") + "\n"
    text = open(dropin).read()
    assert "Match host inbox.internal localuser irods" in text
    assert "Port 2222" in text and "StrictHostKeyChecking yes" in text
    assert "IdentityFile /var/lib/irods/.ssh/yoda_publication" in text
    assert open(known).read().startswith("[inbox.internal]:2222 ssh-ed25519 AAAA")
    assert render.publication_files(full) == []                         # converged
    assert render.publication_files(full, dry_run=True) == []
    off = render.publication_files(cfgmod.with_defaults({}))             # turned off: removed
    assert set(off) == {key, dropin, known} and not os.path.exists(key)


def test_known_hosts_on_port_22_has_no_brackets(root):
    full = cfgmod.with_defaults({"publication": dict(PUB["publication"], public_ssh_port=22)})
    assert render.known_hosts_line(full).startswith("inbox.internal ssh-ed25519 ")
    assert render.known_hosts_line(cfgmod.with_defaults({})) == ""


def test_ruleset_directories_and_jobs_dropin_follow_the_service_account(root, monkeypatch):
    import getpass
    me = getpass.getuser()
    pw = pwd.getpwnam(me)
    raw = {"zone": {"service_account": me}}
    dirs = [paths.p(d) for d in render.RULESET_DIRS]
    dropin = paths.p(render.JOBS_DROPIN)
    assert sorted(render.ruleset_account_files(cfgmod.with_defaults(raw), dry_run=True)) == sorted(dirs + [dropin])
    assert not os.path.exists(dirs[0])
    render.render_all(raw, ["ruleset"], "1")
    for d in dirs:
        st = os.stat(d)
        assert (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (pw.pw_uid, pw.pw_gid, 0o750)
    group = grp.getgrgid(pw.pw_gid).gr_name
    assert f"[Service]\nUser={me}\nGroup={group}\n" in open(dropin).read()
    assert render.ruleset_account_files(cfgmod.with_defaults(raw)) == []
    # The account the package's unit names already: no drop-in (and an old one goes).
    monkeypatch.setattr(render, "PACKAGED_ACCOUNT", (me, group))
    assert render.ruleset_account_files(cfgmod.with_defaults(raw)) == [dropin]
    assert not os.path.exists(dropin)
    # Not on this host (yet): nothing.
    assert render.ruleset_account_files(cfgmod.with_defaults({"zone": {"service_account": "no-such-user-xyz"}})) == []


def test_service_account_name_is_validated():
    assert cfgmod.validate({"zone": {"service_account": "yoda-svc"}}) == []
    assert any("zone.service_account" in e for e in cfgmod.validate({"zone": {"service_account": "Bad Name"}}))
