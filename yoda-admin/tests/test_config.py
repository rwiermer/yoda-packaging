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
    cfg = cfgmod.load(paths.ETC, use_env=False)
    assert cfg["zone"] == {"name": "mainZone", "port": 1247}
    assert cfg["portal"] == {"title": "C", "threads": 4}


def test_mappings_that_are_values_are_replaced_not_merged(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "portal: {theme_mapping: {uu: UU, vu: VU}}\n")
    write(os.path.join(paths.ETC, "yoda.d", "a.yml"), "portal: {theme_mapping: {other: O}}\n")
    assert cfgmod.load(paths.ETC, use_env=False)["portal"]["theme_mapping"] == {"other": "O"}


def test_env_overrides_win_and_parse_yaml(root, monkeypatch):
    write(os.path.join(paths.ETC, "yoda.yml"), "zone: {port: 1247}\n")
    monkeypatch.setenv("YODA__ZONE__PORT", "1248")
    monkeypatch.setenv("YODA__FEATURES__DEPOSIT", "true")
    monkeypatch.setenv("YODA__ZONE__REPLICATION_RESOURCES", "[a, b]")
    monkeypatch.setenv("YODA__URLS__EUS", "")
    cfg = cfgmod.load(paths.ETC)
    assert cfg["zone"]["port"] == 1248
    assert cfg["features"]["deposit"] is True
    assert cfg["zone"]["replication_resources"] == ["a", "b"]
    assert cfg["urls"]["eus"] == ""


def test_top_level_must_be_mapping(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "- a\n- b\n")
    with pytest.raises(cfgmod.ConfigError):
        cfgmod.load(paths.ETC, use_env=False)


def test_empty_file_is_valid(root):
    write(os.path.join(paths.ETC, "yoda.yml"), "")
    assert cfgmod.validate(cfgmod.load(paths.ETC, use_env=False)) == []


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
