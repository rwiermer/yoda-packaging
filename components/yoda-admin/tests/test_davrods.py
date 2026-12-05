import json
import os

from yoda_admin import config as cfgmod
from yoda_admin import davrods, paths, render

from conftest import write


def test_auth_scheme_follows_zone_unless_set():
    assert cfgmod.with_defaults({})["davrods"]["auth_scheme"] == "PAM"
    assert cfgmod.with_defaults({"zone": {"auth_scheme": "native"}})["davrods"]["auth_scheme"] == "Native"
    assert cfgmod.with_defaults({"zone": {"auth_scheme": "native"},
                                 "davrods": {"auth_scheme": "PAM"}})["davrods"]["auth_scheme"] == "PAM"


def test_validation():
    assert any("davrods.auth_scheme" in e for e in cfgmod.validate({"davrods": {"auth_scheme": "Kerberos"}}))
    assert any("davrods.listen: expected host:port" in e for e in cfgmod.validate({"davrods": {"listen": "8081"}}))
    assert cfgmod.validate({"davrods": {"anonymous_listen": ""}}) == []


def test_httpd_conf(root):
    full = cfgmod.with_defaults({"zone": {"host": "provider", "name": "z", "auth_scheme": "native"},
                                 "urls": {"davrods": "data.example.org", "public": "public.example.org"},
                                 "davrods": {"listen": "0.0.0.0:8080", "anonymous_listen": "0.0.0.0:8090",
                                             "trusted_proxies": ["10.0.0.0/8"]}})
    conf = davrods.httpd_conf(full)
    assert "Listen 0.0.0.0:8080" in conf and "Listen 0.0.0.0:8090" in conf
    assert "DavRodsServer provider 1247" in conf and "DavRodsZone z" in conf
    assert "DavRodsAuthScheme Native" in conf
    assert "DavRodsAnonymousMode On" in conf
    assert 'Access-Control-Allow-Origin "https://public.example.org"' in conf
    assert "RemoteIPTrustedProxy 10.0.0.0/8" in conf
    assert "SSLEngine" not in conf  # TLS is the edge proxy's job
    assert conf.count("Require valid-user") == 1


def test_anonymous_vhost_can_be_disabled(root):
    conf = davrods.httpd_conf(cfgmod.with_defaults({"davrods": {"anonymous_listen": ""}}))
    assert "DavRodsAnonymousMode" not in conf and conf.count("Listen ") == 1


def test_irods_environment_uses_tls_and_zone(root):
    env = json.loads(davrods.irods_environment(cfgmod.with_defaults({"zone": {"name": "z"}})))
    assert env["irods_client_server_policy"] == "CS_NEG_REQUIRE"
    assert env["irods_zone_name"] == "z" and env["irods_home"] == "/z/home"


def test_render_writes_html_with_portal_url(root):
    write(os.path.join(davrods._share(), "head.html.in"), '<link href="https://{{ yoda_portal_fqdn }}/a.css">')
    write(os.path.join(davrods._share(), "header.html.in"), '<a href="{{ yoda_davrods_logo_link }}">')
    full_raw = {"urls": {"portal": "portal.example.org"}, "davrods": {"logo_link": "https://example.org"}}
    changed = render.render_all(full_raw, ["davrods"], "v")
    g = davrods.gen_dir()
    assert {os.path.basename(c) for c in changed} == {"httpd.conf", "irods_environment.json", "head.html",
                                                      "header.html", "footer.html"}
    assert "https://portal.example.org/a.css" in open(os.path.join(g, "head.html")).read()
    assert 'href="https://example.org"' in open(os.path.join(g, "header.html")).read()


def test_lock_db_copied_once(root):
    write(os.path.join(davrods._share(), "lockdb_empty"), "EMPTY")
    davrods.ensure_lock_db()
    db = os.path.join(davrods.lock_dir(), "lockdb_locallock")
    assert open(db).read() == "EMPTY"
    write(db, "IN USE", 0o660)
    davrods.ensure_lock_db()
    assert open(db).read() == "IN USE"


def test_command_uses_generated_config(root):
    cmd = davrods.command()
    assert cmd[-3:] == ["-f", os.path.join(paths.GENERATED, "davrods", "httpd.conf"), "-DFOREGROUND"]


def test_anonymous_client_addresses_reach_the_ruleset():
    full = cfgmod.with_defaults({"davrods": {"anonymous_client_addresses": ["10.0.0.5", "10.0.0.6"]}})
    assert "remote_anonymous_access        = '10.0.0.5 10.0.0.6'" in render.rules_uu_cfg(full)
    assert "remote_anonymous_access        = ''" in render.rules_uu_cfg(cfgmod.with_defaults({}))
