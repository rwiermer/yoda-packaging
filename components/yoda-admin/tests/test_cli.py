import json
import os

import yaml

from yoda_admin import check, cli, paths

from conftest import write


def test_import_ansible_converts_and_reports(tmp_path, capsys):
    gv = tmp_path / "group_vars.yml"
    gv.write_text(yaml.safe_dump({
        "irods_zone": "nlmumc", "irods_repl_resc": "replResc", "enable_deposit": "1",
        "send_notifications": 0, "yoda_portal_fqdn": "portal.example.org",
        "smtp_password": "x", "postgresql_version": 16, "irods_icat_fqdn": "{{ inventory_hostname }}",
    }))
    assert cli.import_ansible(str(gv)) == 0
    out = capsys.readouterr().out
    doc = yaml.safe_load(out)
    assert doc["zone"] == {"name": "nlmumc", "replication_resources": ["replResc"]}
    assert doc["features"] == {"deposit": True, "notifications": False}
    assert doc["urls"]["portal"] == "portal.example.org"
    assert "smtp_password" not in out.split("# secrets")[0]
    assert "postgresql_version" in out and "irods_icat_fqdn (Jinja expression)" in out


def test_import_ansible_oidc_and_secret_names(tmp_path, capsys):
    gv = tmp_path / "group_vars.yml"
    gv.write_text(yaml.safe_dump({
        "oidc_active": True, "oidc_client_id": "yoda", "oidc_domains": ["*.uu.nl"],
        "oidc_userinfo_uri": "https://idp/userinfo", "oidc_req_exp": True, "oidc_client_secret": "s",
        "irods_password": "p", "irods_database_password": "d",
    }))
    assert cli.import_ansible(str(gv)) == 0
    out = capsys.readouterr().out
    doc = yaml.safe_load(out)
    assert doc["portal"]["oidc"] == {"client_id": "yoda", "domains": ["*.uu.nl"], "userinfo_uri": "https://idp/userinfo"}
    assert "irods_password -> irods_admin_password" in out and "irods_database_password -> icat_db_password" in out
    assert "oidc_req_exp" in out.split("not converted")[1]     # fixed in the packaged flask.cfg
    import tempfile
    from yoda_admin import config as cfgmod
    assert cfgmod.validate(doc, None) == []


def test_every_ansible_mapping_targets_a_schema_key():
    from yoda_admin import config as cfgmod
    for var, (sec, key) in cli.ANSIBLE_MAP.items():
        if sec is None:
            assert key in cfgmod.TOP_LEVEL, var
        elif sec != "ruleset":
            assert key in cfgmod.SCHEMA[sec], var


def test_config_validate_command(root, capsys):
    write(os.path.join(paths.ETC, "yoda.yml"), "zone: {name: z}\n")
    assert cli.main(["config", "validate"]) == 0
    write(os.path.join(paths.ETC, "yoda.yml"), "zone: {nmae: z}\n")
    try:
        cli.main(["config", "validate"])
        raise AssertionError("expected exit")
    except SystemExit as e:
        assert e.code == 2
    assert "zone.nmae: unknown key" in capsys.readouterr().err


def test_check_reports_version_skew_and_missing_secret(root, capsys):
    write(paths.p("/usr/share/yoda/portal/VERSION"), "2.1.4-1\n")
    write(paths.p("/usr/share/yoda/ruleset/VERSION"), "2.1.3-1\n")
    results = {c: (s, m) for c, s, m in check.checks({}, with_zone=False, with_http=False)}
    assert results["config"][0] == "ok"
    assert results["versions"][0] == "fail"
    assert results["secrets.present"] == ("fail", "missing: flask_secret_key")
    assert check.report(list(check.checks({}, False, False)), as_json=True) != 0
    doc = json.loads(capsys.readouterr().out)
    assert {r["check"] for r in doc["results"]} >= {"config", "versions", "secrets.permissions"}


def test_import_ansible_publication(tmp_path, capsys):
    import base64
    pub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGl1YmxpY2F0aW9uLXRlc3Qta2V5LWZvci15b2Rh provider"
    gv = tmp_path / "group_vars.yml"
    gv.write_text(yaml.safe_dump({
        "datacite_rest_api_url": "api.test.datacite.org", "datacite_username": "UU.YODA",
        "datacite_publisher": "UU", "datacite_tls_verify": 1, "datacite_prefix": "10.80000",
        "yoda_public_host": "combined.yoda.test", "landingpage_theme": "vu",
        "upload_priv_key": base64.b64encode(b"private").decode(),
        "upload_pub_key": base64.b64encode(pub.encode()).decode(),
    }))
    assert cli.import_ansible(str(gv)) == 0
    out = capsys.readouterr().out
    doc = yaml.safe_load(out)
    assert doc["datacite"] == {"url": "https://api.test.datacite.org", "username": "UU.YODA",
                               "publisher": "UU", "tls_verify": True}
    assert doc["publication"] == {"public_host": "combined.yoda.test", "enabled": True}
    assert doc["public"] == {"landingpage_theme": "vu", "inbox_authorized_keys": [pub]}
    assert "upload_priv_key -> publication_ssh_key" in out
    from yoda_admin import config as cfgmod
    assert cfgmod.validate(doc, None) == []


def test_publication_pubkey_command(root, capsys):
    from yoda_admin import secrets
    assert cli.main(["publication", "pubkey"]) == 1
    secrets.init()
    capsys.readouterr()
    assert cli.main(["publication", "pubkey"]) == 0
    assert capsys.readouterr().out.startswith("ssh-ed25519 ")
    assert cli.main(["publication", "hostkey"]) == 0


def test_publication_hostkey_prefers_system_sshd_on_packages(root, capsys):
    """With the inbox drop-in of the packages, the system sshd's key is the one to pin."""
    import os
    from yoda_admin import public, secrets, paths
    secrets.init()
    os.makedirs(paths.p("/etc/ssh/sshd_config.d"), exist_ok=True)
    with open(paths.p("/etc/ssh/ssh_host_ed25519_key.pub"), "w") as fh:
        fh.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISYSTEM root@host\n")
    capsys.readouterr()
    assert cli.main(["publication", "hostkey"]) == 0
    assert "SYSTEM" not in capsys.readouterr().out          # container: the secret
    with open(paths.p(public.SSHD_DROPIN), "w") as fh:
        fh.write("Match User inbox\n")
    assert cli.main(["publication", "hostkey"]) == 0
    assert capsys.readouterr().out.strip() == "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISYSTEM"
