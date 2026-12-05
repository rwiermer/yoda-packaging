import os

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import paths

from conftest import write


def test_defaults_fill_every_section():
    full = cfgmod.with_defaults({})
    assert set(cfgmod.SCHEMA) <= set(full)
    assert full["zone"]["name"] == "tempZone"
    # research and vault resources default to the default resource
    assert full["zone"]["research_resource"] == full["zone"]["default_resource"]
    assert full["zone"]["vault_resource"] == full["zone"]["default_resource"]
    assert full["zone"]["ca_certificate_file"] in cfgmod.DISTRO_CA_BUNDLES


def test_defaults_do_not_alias_schema_defaults():
    a = cfgmod.with_defaults({})
    a["zone"]["replication_resources"].append("x")
    assert cfgmod.with_defaults({})["zone"]["replication_resources"] == ["irodsRescRepl"]


def test_dropins_merge_in_name_order(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "zone: {name: mainZone, port: 1247}\nportal: {title: A}\n")
    write(os.path.join(paths.ETC, "yoda.d", "20-b.yml"), "portal: {title: C}\n")
    write(os.path.join(paths.ETC, "yoda.d", "10-a.yml"), "portal: {title: B, threads: 4}\n")
    write(os.path.join(paths.ETC, "yoda.d", "ignored.yaml"), "portal: {title: X}\n")
    cfg = cfgmod.load(paths.ETC)
    assert cfg["zone"] == {"name": "mainZone", "port": 1247}
    assert cfg["portal"] == {"title": "C", "threads": 4}


def test_mappings_that_are_values_are_replaced_not_merged(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "portal: {theme_mapping: {uu: UU, vu: VU}}\n")
    write(os.path.join(paths.ETC, "yoda.d", "a.yml"), "portal: {theme_mapping: {other: O}}\n")
    assert cfgmod.load(paths.ETC)["portal"]["theme_mapping"] == {"other": "O"}


def test_environment_variables_are_not_a_second_source(root, monkeypatch):
    # yoda.yml and its drop-ins are the only way to set a key.
    write(os.path.join(paths.ETC, "yoda.yml"), "zone: {port: 1247}\n")
    monkeypatch.setenv("YODA__ZONE__PORT", "1248")
    assert cfgmod.load(paths.ETC)["zone"]["port"] == 1247


def test_database_section_defaults(root):
    assert cfgmod.with_defaults({})["database"] == {"host": "localhost", "port": 5432, "name": "ICAT", "user": "irods",
                                                        "yoda_indexes": True}
    assert cfgmod.with_defaults({"database": {"host": "db"}})["database"]["host"] == "db"


def test_top_level_must_be_mapping(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "- a\n- b\n")
    with pytest.raises(cfgmod.ConfigError):
        cfgmod.load(paths.ETC)


def test_empty_file_is_valid(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "")
    assert cfgmod.validate(cfgmod.load(paths.ETC)) == []


@pytest.mark.parametrize("cfg, fragment", [
    ({"bogus": 1}, "bogus: unknown top-level key"),
    ({"zone": {"nmae": "x"}}, "zone.nmae: unknown key"),
    ({"zone": {"port": "1247"}}, "zone.port: expected int"),
    ({"zone": {"port": True}}, "zone.port: expected integer, got boolean"),
    ({"features": {"deposit": "yes"}}, "features.deposit: expected bool"),
    ({"zone": "tempZone"}, "zone: must be a mapping"),
    ({"version": 2}, "version: this yoda-admin reads config version 1"),
    ({"environment": "prod"}, "environment: must be one of"),
    ({"zone": {"auth_scheme": "krb"}}, "zone.auth_scheme: must be one of"),
    ({"portal": {"session_cookie_samesite": "None"}}, "session_cookie_samesite"),
    ({"portal": {"oidc": {"client_id": "a", "client_secret": "s"}}}, "portal.oidc: put the client secret"),
    ({"ruleset": {"smtp_password": "s"}}, "ruleset.smtp_password: secrets belong"),
])
def test_validation_errors(cfg, fragment):
    errors = cfgmod.validate(cfg)
    assert any(fragment in e for e in errors), errors


def test_valid_config_has_no_errors():
    cfg = {"version": 1, "environment": "testing", "zone": {"name": "z", "port": 1247},
           "features": {"deposit": True}, "portal": {"oidc": {"client_id": "a"}}}
    assert cfgmod.validate(cfg) == []


def test_ruleset_options_read_from_installed_ruleset(root):
    opts = cfgmod.ruleset_options(paths.RULESET_ROOT)
    assert opts["token_lifetime"] == 72
    assert opts["resource_primary"] == []
    assert opts["token_database"] is None


@pytest.mark.parametrize("rs, fragment", [
    ({"no_such_option": 1}, "ruleset.no_such_option: not an option of the installed ruleset"),
    ({"notifications_enabled": "yes"}, "ruleset.notifications_enabled: expected boolean"),
    ({"token_lifetime": "72"}, "ruleset.token_lifetime: expected integer"),
    ({"token_lifetime": True}, "ruleset.token_lifetime: expected integer"),
    ({"resource_replica": 3}, "ruleset.resource_replica: expected list"),
])
def test_ruleset_passthrough_is_checked_against_installed_ruleset(root, rs, fragment):
    errors = cfgmod.validate({"ruleset": rs}, paths.RULESET_ROOT)
    assert any(fragment in e for e in errors), errors


def test_ruleset_passthrough_accepts_valid_values(root):
    rs = {"smtp_server": "smtp://mail:25", "token_lifetime": 24, "resource_replica": "a b",
          "async_checksum_delay_time": 30}
    assert cfgmod.validate({"ruleset": rs}, paths.RULESET_ROOT) == []


def test_ruleset_options_missing_function(tmp_path):
    os.makedirs(tmp_path / "util")
    (tmp_path / "util" / "config.py").write_text("x = 1\n")
    with pytest.raises(RuntimeError):
        cfgmod.ruleset_options(str(tmp_path))


def test_structural_error_does_not_crash_validation():
    assert cfgmod.validate({"zone": ["a"], "portal": {"threads": "x"}}) == [
        "zone: must be a mapping", "portal.threads: expected int, got str"]


def test_top_level_defaults_are_copies():
    a = cfgmod.with_defaults({})
    a["text_file_extensions"].append("exe")
    assert "exe" not in cfgmod.with_defaults({})["text_file_extensions"]


PUBKEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGl1YmxpY2F0aW9uLXRlc3Qta2V5LWZvci15b2Rh"


def test_publication_defaults_follow_urls_and_mode():
    full = cfgmod.with_defaults({"urls": {"public": "public.example.org:8443"}})
    assert full["publication"]["enabled"] is False
    assert full["publication"]["public_host"] == "public.example.org"
    assert full["datacite"]["url"] == "https://api.datacite.org"
    assert cfgmod.with_defaults({"datacite": {"mode": "test"}})["datacite"]["url"] == "https://api.test.datacite.org"
    assert cfgmod.with_defaults({"datacite": {"mode": "mock"}})["datacite"]["url"] == "http://datacite-mock:8080"
    own = cfgmod.with_defaults({"datacite": {"mode": "test", "url": "https://proxy.example.org"}})
    assert own["datacite"]["url"] == "https://proxy.example.org"


@pytest.mark.parametrize("cfg,fragment", [
    ({"datacite": {"mode": "fake"}}, "datacite.mode"),
    ({"datacite": {"url": "api.datacite.org"}}, "datacite.url"),
    ({"publication": {"public_host_key": "not a key"}}, "publication.public_host_key"),
    ({"publication": {"public_ssh_port": 0}}, "publication.public_ssh_port"),
    ({"publication": {"enabled": True}, "instance": {"datacite_prefix": "10.1"}}, "datacite.username"),
    ({"publication": {"enabled": True}, "datacite": {"mode": "mock"}}, "instance.datacite_prefix"),
    ({"public": {"landingpage_theme": "acme"}}, "public.landingpage_theme"),
    ({"public": {"oai_database": "mysql"}}, "public.oai_database"),
    ({"public": {"listen": "8083"}}, "public.listen"),
    ({"public": {"inbox_authorized_keys": ["ssh-ed25519 !!"]}}, "public.inbox_authorized_keys[0]"),
    ({"ruleset": {"datacite_username": "X"}}, "set datacite.username instead"),
    ({"ruleset": {"datacite_rest_api_url": "https://x"}}, "set datacite.url"),
])
def test_publication_validation(cfg, fragment):
    errs = cfgmod.validate(cfg)
    assert any(fragment in e for e in errs), errs


def test_valid_publication_config():
    cfg = {"publication": {"enabled": True, "public_host": "inbox.internal", "public_host_key": PUBKEY},
           "datacite": {"mode": "test", "username": "UU.YODA", "publisher": "Utrecht University"},
           "instance": {"datacite_prefix": "10.80000"},
           "public": {"inbox_authorized_keys": [PUBKEY + " provider"]}}
    assert cfgmod.validate(cfg) == []
    mock = {"publication": {"enabled": True}, "datacite": {"mode": "mock"}, "instance": {"datacite_prefix": "10.0000"}}
    assert cfgmod.validate(mock) == []
