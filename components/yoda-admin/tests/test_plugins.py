"""iRODS plugins: catalog, irods.plugins in yoda.yml, and yoda-admin's part of server_config.json."""
import getpass
import glob
import json
import grp
import os
import pwd
import shutil

import pytest
import yaml

from conftest import write
from yoda_admin import cli, paths, plugins, render, secrets
from yoda_admin import config as cfgmod

REPO_CATALOG = os.path.join(os.path.dirname(__file__), "..", "..", "plugins")
AUDIT = "irods_rule_engine_plugin-audit_amqp"


@pytest.fixture
def cat(root):
    """The repository's catalog, installed where the yoda-admin package puts it."""
    d = paths.p("/usr/share/yoda/admin/plugins")
    os.makedirs(d)
    for f in glob.glob(os.path.join(REPO_CATALOG, "*.yml")):
        shutil.copy(f, d)
    return d


def full_with(plugins_):
    return cfgmod.with_defaults({"irods": {"plugins": plugins_}})


def names(engines):
    return [e["plugin_name"] for e in engines]


def test_repository_catalog_is_well_formed(cat):
    c = plugins.catalog()
    assert {"audit-amqp", "irods-uu-microservices", "irods-sudo-microservices"} <= set(c)
    assert plugins.catalog_errors(c) == []


def test_no_plugins_gives_yodas_own_engines(cat):
    parts = plugins.server_parts(cfgmod.with_defaults({}))
    assert names(parts["rule_engines"]) == [plugins.IRL, plugins.PY, plugins.CPP]
    assert parts["rule_engines"][0]["plugin_specific_configuration"]["re_rulebase_set"] == ["rules-uu", "core"]
    assert parts["rule_engine_namespaces"] == [""]
    assert parts["plugin_configuration"] == {"authentication": {}, "network": {}, "resource": {}}


def test_catalog_defaults_and_site_settings_merge(cat):
    full = full_with({"audit-amqp": {"rule_engine": {"plugin_specific_configuration": {
        "amqp_location": "ANONYMOUS@broker:5672"}}}})
    engines = plugins.server_parts(full)["rule_engines"]
    assert names(engines) == [AUDIT, plugins.IRL, plugins.PY, plugins.CPP]      # position: first
    psc = engines[0]["plugin_specific_configuration"]
    assert psc["amqp_location"] == "ANONYMOUS@broker:5672"
    assert psc["amqp_topic"] == "audit_messages"                                  # from the catalog
    assert "position" not in engines[0]


def test_positions_namespaces_and_plugin_configuration(cat):
    full = full_with({
        "a": {"rule_engine": {"instance_name": "a-i", "plugin_name": "a", "position": "before_python"},
              "rule_engine_namespaces": ["audit_"]},
        "b": {"rule_engine": {"instance_name": "b-i", "plugin_name": "b"}, "rule_engine_namespaces": ["audit_", "x_"]},
        "c": {"plugin_configuration": {"authentication": {"pam_interactive": {"timeout": 5}}}},
        "d": {"enabled": False, "rule_engine": {"instance_name": "d-i", "plugin_name": "d"}},
    })
    parts = plugins.server_parts(full)
    assert names(parts["rule_engines"]) == [plugins.IRL, "a", plugins.PY, "b", plugins.CPP]
    assert parts["rule_engines"][1]["plugin_specific_configuration"] == {}
    assert parts["rule_engine_namespaces"] == ["", "audit_", "x_"]
    assert parts["plugin_configuration"]["authentication"] == {"pam_interactive": {"timeout": 5}}


def test_dropins_add_plugins_and_override_settings(cat):
    write(os.path.join(paths.ETC, "yoda.yml"), "irods:\n  plugins:\n    audit-amqp: {}\n")
    write(os.path.join(paths.ETC, "yoda.d", "50-audit.yml"),
          "irods:\n  plugins:\n    audit-amqp:\n      rule_engine:\n        plugin_specific_configuration:\n"
          "          amqp_topic: yoda\n    mine:\n      rule_engine: {instance_name: m, plugin_name: mine}\n")
    raw = cfgmod.load(paths.ETC)
    assert cfgmod.validate(raw) == []
    engines = plugins.server_parts(cfgmod.with_defaults(raw))["rule_engines"]
    assert names(engines) == [AUDIT, plugins.IRL, plugins.PY, "mine", plugins.CPP]
    assert engines[0]["plugin_specific_configuration"]["amqp_topic"] == "yoda"


def test_secrets_are_references_resolved_at_render(cat):
    full = full_with({"s3ish": {"plugin_configuration": {"resource": {"s3": {"secret_key": {"secret": "s3_key"},
                                                                              "region": "eu"}}}}})
    with pytest.raises(plugins.PluginError, match="missing secret s3_key"):
        plugins.server_parts(full, read_secret=lambda n: None)
    parts = plugins.server_parts(full, read_secret={"s3_key": "SEKRIT"}.get)
    assert parts["plugin_configuration"]["resource"]["s3"] == {"secret_key": "SEKRIT", "region": "eu"}
    assert plugins.secret_names(full) == ["s3_key"]


@pytest.mark.parametrize("given, error", [
    ({"nope": {}}, "not in the plugin catalog"),
    ({"audit-amqp": {"rule_engine": {"plugin_specific_configuration": {"amqp_password": "plain"}}}},
     "put secrets in the secrets directory"),
    ({"audit-amqp": {"rule_engine": {"position": "middle"}}}, "position: one of first"),
    ({"x": {"rule_engine": {"instance_name": "x", "plugin_name": plugins.PY}}}, "configured by Yoda itself"),
    ({"x": {"rule_engine": {"plugin_name": "x"}}}, "instance_name: required"),
    ({"x": {"rule_engine": {"instance_name": "i", "plugin_name": "x"}},
      "y": {"rule_engine": {"instance_name": "i", "plugin_name": "y"}}}, "is also used by"),
    ({"audit-amqp": {"colour": "red"}}, "unknown key"),
    ({"audit-amqp": {"enabled": "yes"}}, "enabled: expected boolean"),
    ({"x": {"plugin_configuration": {"database": {}}}}, "one of authentication"),
    ({"x": {"rule_engine": {"instance_name": "i", "plugin_name": "x",
                            "plugin_specific_configuration": {"k": {"secret": "Bad-Name"}}}}}, "secret names"),
])
def test_validation(cat, given, error):
    errs = cfgmod.validate({"irods": {"plugins": given}})
    assert any(error in e for e in errs), errs


def test_validation_rejects_a_non_mapping(cat):
    assert cfgmod.validate({"irods": {"plugins": ["audit-amqp"]}})


def _service_account_config():
    """What render writes next to server_config.json for the iRODS packages (converged)."""
    me = getpass.getuser()
    write(paths.p("/etc/irods/service_account.config"),
          f"IRODS_SERVICE_ACCOUNT_NAME={me}\nIRODS_SERVICE_GROUP_NAME={grp.getgrgid(pwd.getpwnam(me).pw_gid).gr_name}\n", 0o644)


def _server_config(path, engines):
    sc = {"plugin_configuration": {"database": {"technology": "postgres", "host": "localhost", "port": 5432,
                                                "name": "ICAT", "username": "irods", "password": "pw"},
                                   "rule_engines": engines, "authentication": {}, "network": {}, "resource": {}},
          "rule_engine_namespaces": [""], "zone_key": "keep-me"}
    write(path, json.dumps(sc), 0o600)


def test_render_owns_rule_engines_drift_and_repair(cat):
    me = getpass.getuser()
    cfg = paths.p("/etc/irods/server_config.json")
    raw = {"zone": {"service_account": me}}
    full = cfgmod.with_defaults(raw)
    _server_config(cfg, plugins.server_parts(full)["rule_engines"])
    _service_account_config()
    assert render.render_all(raw, ["irods"], "1", dry_run=True) == []          # converged

    # A hand-added engine is drift: reported, then put back.
    sc = json.load(open(cfg))
    sc["plugin_configuration"]["rule_engines"].insert(0, {"instance_name": "h", "plugin_name": "hand",
                                                          "plugin_specific_configuration": {}})
    write(cfg, json.dumps(sc), 0o600)
    assert render.render_all(raw, ["irods"], "1", dry_run=True) == [cfg]
    assert render.render_all(raw, ["irods"], "1") == [cfg]
    assert names(json.load(open(cfg))["plugin_configuration"]["rule_engines"]) == [plugins.IRL, plugins.PY, plugins.CPP]

    # Enabling a plugin in yoda.yml adds it; iRODS's own settings stay.
    raw["irods"] = {"plugins": {"audit-amqp": {}}}
    assert render.render_all(raw, ["irods"], "1") == [cfg]
    sc = json.load(open(cfg))
    assert names(sc["plugin_configuration"]["rule_engines"])[0] == AUDIT
    assert sc["zone_key"] == "keep-me" and sc["plugin_configuration"]["database"]["password"] == "pw"
    assert render.render_all(raw, ["irods"], "1") == []


def test_render_reports_a_missing_secret(cat, capsys):
    me = getpass.getuser()
    _server_config(paths.p("/etc/irods/server_config.json"), [])
    write(os.path.join(paths.ETC, "yoda.yml"), yaml.safe_dump({"zone": {"service_account": me}, "irods": {"plugins": {
        "x": {"rule_engine": {"instance_name": "x", "plugin_name": "x",
                              "plugin_specific_configuration": {"pw": {"secret": "x_password"}}}}}}}))
    assert cli.main(["config", "render", "--component", "irods"]) == 2
    assert "missing secret x_password" in capsys.readouterr().err


def test_import_server_config_keeps_only_what_differs(cat, capsys):
    full = full_with({"audit-amqp": {}})
    engines = plugins.server_parts(full)["rule_engines"]
    engines[0]["plugin_specific_configuration"]["amqp_location"] = "ANONYMOUS@mq.example.org:5672"
    engines.insert(3, {"instance_name": "z", "plugin_name": "zeta", "plugin_specific_configuration": {"a": 1}})
    p = paths.p("/etc/irods/server_config.json")
    _server_config(p, engines)
    assert cli.main(["config", "import-server-config", p]) == 0
    got = yaml.safe_load(capsys.readouterr().out)["irods"]["plugins"]
    assert got["audit-amqp"] == {"rule_engine": {"plugin_specific_configuration": {
        "amqp_location": "ANONYMOUS@mq.example.org:5672"}}}
    assert got["zeta"]["rule_engine"]["position"] == "last"
    # Read back, the import gives the same engines.
    assert plugins.server_parts(full_with(got))["rule_engines"] == engines


def test_packages_follow_the_irods_repository_naming(cat):
    c = plugins.catalog()
    deb = plugins.packages(["audit-amqp"], "noble", cat=c)
    assert deb["repo"] == ["irods-rule-engine-plugin-audit-amqp=5.0.1-0+5.0.2~noble"]
    rpm = plugins.packages(["audit-amqp", "irods-uu-microservices"], "el9", cat=c)
    assert rpm["repo"] == ["irods-rule-engine-plugin-audit-amqp-5.0.1-0.el9+5.0.2"]
    assert rpm["files"][0]["url"].endswith(".rpm") and len(rpm["files"][0]["sha256"]) == 64
    with pytest.raises(plugins.PluginError, match="pins a build for iRODS 5.0.2"):
        plugins.packages(["audit-amqp"], "noble", irods_version="5.1.0", cat=c)
    assert plugins.packages(["audit-amqp"], "noble", irods_version="5.1.0", versions={"audit-amqp": "5.0.2"},
                            cat=c)["repo"] == ["irods-rule-engine-plugin-audit-amqp=5.0.2-0+5.1.0~noble"]


def test_cli_packages_always_includes_yodas_microservices(cat, capsys):
    write(os.path.join(paths.ETC, "yoda.yml"), "irods:\n  plugins:\n    audit-amqp: {version: 5.0.9}\n")
    assert cli.main(["plugins", "packages", "--dist", "noble", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["repo"] == [] and {f["name"] for f in out["files"]} == {"irods-uu-microservices", "irods-sudo-microservices"}
    assert cli.main(["plugins", "packages", "--dist", "noble", "--json", "--enabled"]) == 0
    assert json.loads(capsys.readouterr().out)["repo"] == ["irods-rule-engine-plugin-audit-amqp=5.0.9-0+5.0.2~noble"]


def test_site_catalog_entries_and_list(cat, capsys):
    write(os.path.join(paths.ETC, "plugins", "mine.yml"), yaml.safe_dump({
        "name": "mine", "kind": "rule_engine", "local": True, "description": "built here",
        "defaults": {"rule_engine": {"instance_name": "mine-i", "plugin_name": "irods_rule_engine_plugin-mine"}}}))
    write(os.path.join(paths.ETC, "yoda.yml"), "irods:\n  plugins:\n    mine: {}\n")
    assert cli.main(["plugins", "list"]) == 0
    lines = {ln.split()[0]: ln for ln in capsys.readouterr().out.splitlines()}
    assert " on " in lines["mine"] and " always " in lines["irods-uu-microservices"] and " - " in lines["audit-amqp"]
    assert plugins.packages(["mine"], "noble")["repo"] == []                   # local: installed from a file


def test_verify_finds_missing_shared_objects(cat, capsys):
    full = full_with({"audit-amqp": {}})
    assert plugins.missing_objects(full) == []                                 # no iRODS server here
    so = paths.p("/usr/lib/irods/plugins/rule_engines")
    os.makedirs(so)
    assert plugins.missing_objects(full) == [
        "audit-amqp: /usr/lib/irods/plugins/rule_engines/libirods_rule_engine_plugin-audit_amqp.so is not installed"]
    write(os.path.join(so, f"lib{AUDIT}.so"), "")
    assert plugins.missing_objects(full) == []
    shutil.rmtree(paths.p("/usr/lib/irods"))                                  # EL: lib64
    os.makedirs(paths.p("/usr/lib64/irods/plugins/rule_engines"))
    assert plugins.missing_objects(full) == [
        "audit-amqp: /usr/lib64/irods/plugins/rule_engines/libirods_rule_engine_plugin-audit_amqp.so is not installed"]


def test_plugin_secrets_are_known_and_generated_when_enabled(cat):
    write(os.path.join(paths.ETC, "plugins", "x.yml"), yaml.safe_dump({
        "name": "x", "kind": "rule_engine", "local": True,
        "secrets": {"x_password": {"description": "x", "generated": True}}}))
    assert "x_password" in secrets.known()
    d = paths.SECRETS
    assert "x_password" not in secrets.init(d)
    write(os.path.join(paths.ETC, "yoda.yml"), yaml.safe_dump({"irods": {"plugins": {"x": {
        "rule_engine": {"instance_name": "x", "plugin_name": "x"}}}}}))
    assert "x_password" in secrets.init(d)
    assert secrets.set_value("x_password", "other", d) is True


def test_a_plugin_without_a_build_for_this_irods_is_refused(cat):
    write(os.path.join(paths.ETC, "plugins", "late.yml"), yaml.safe_dump({
        "name": "late", "kind": "rule_engine", "package": "irods-late", "version": "1", "irods_version": "5.0.1",
        "available": False, "unavailable_reason": "upstream has not released it for iRODS 5.0.2"}))
    assert any("no build for the iRODS release" in e for e in cfgmod.validate({"irods": {"plugins": {"late": {}}}}))
    with pytest.raises(plugins.PluginError, match="upstream has not released"):
        plugins.packages(["late"], "noble")


def test_enable_writes_dropin_with_profile_and_makes_secrets(root):
    from yoda_admin import secrets as sec
    write(os.path.join(paths.ETC, "plugins", "demo.yml"), yaml.safe_dump({
        "name": "demo", "kind": "rule_engine", "package": "irods-demo", "version": "1",
        "shared_objects": ["rule_engines/libdemo.so"],
        "defaults": {"rule_engine": {"instance_name": "demo-instance", "plugin_name": "demo",
                                     "plugin_specific_configuration": {}}},
        "secrets": {"demo_token": {"generated": True}},
        "quickstart": {"config": {"rule_engine": {"plugin_specific_configuration": {"host": "broker"}}}}}))
    r = plugins.enable("demo", "quickstart")
    d = yaml.safe_load(open(r["dropin"]))
    assert d == {"irods": {"plugins": {"demo": {"rule_engine": {"plugin_specific_configuration": {"host": "broker"}}}}}}
    assert r["secrets"] == ["demo_token"] and sec.read("demo_token")
    assert plugins.enable("demo")["secrets"] == []                 # kept; no profile: empty settings
    assert yaml.safe_load(open(r["dropin"]))["irods"]["plugins"]["demo"] == {}
    assert plugins.disable("demo") and not os.path.exists(r["dropin"]) and not plugins.disable("demo")


def test_enable_unknown_or_invalid_leaves_no_dropin(root):
    with pytest.raises(plugins.PluginError, match="not in the plugin catalog"):
        plugins.enable("nope")
    assert not os.path.exists(plugins.dropin_path("nope"))
