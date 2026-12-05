import os
import stat

from yoda_admin import paths, secrets

from conftest import write


def test_init_generates_irods_safe_values_with_0600(root):
    created = secrets.init()
    assert set(created) == {n for n, (_d, gen) in secrets.KNOWN.items() if gen}
    for n in created:
        f = os.path.join(paths.SECRETS, n)
        v = open(f).read().strip()
        if secrets.KNOWN[n][1] == "ssh":
            assert v.startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
        else:
            assert len(v) == 32 and v.isalnum()
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(paths.SECRETS).st_mode) == 0o711


def test_init_keeps_existing_values_unless_forced(root):
    write(os.path.join(paths.SECRETS, "flask_secret_key"), "mine\n", 0o600)
    assert "flask_secret_key" not in secrets.init()
    assert secrets.read("flask_secret_key") == "mine"
    assert "flask_secret_key" in secrets.init(force=True)
    assert secrets.read("flask_secret_key") != "mine"


def test_lookup_order_credentials_directory_first(root, monkeypatch, tmp_path):
    creds = tmp_path / "creds"
    write(os.path.join(paths.SECRETS, "smtp_password"), "from-etc\n", 0o600)
    write(str(creds / "smtp_password"), "from-systemd\n", 0o600)
    assert secrets.read("smtp_password") == "from-etc"
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(creds))
    assert secrets.read("smtp_password") == "from-systemd"
    assert secrets.read("nonexistent") is None


def test_problems_flags_open_modes(root):
    write(os.path.join(paths.SECRETS, "smtp_password"), "x", 0o644)
    write(os.path.join(paths.SECRETS, "datacite_password"), "x", 0o640)
    probs = secrets.problems()
    assert len(probs) == 1 and "smtp_password" in probs[0] and "0o644" in probs[0]


def test_group_write_is_too_open(root):
    write(os.path.join(paths.SECRETS, "smtp_password"), "x", 0o660)
    assert len(secrets.problems()) == 1


def test_set_writes_once_and_reports_changes(root):
    assert secrets.set_value("oidc_client_secret", "abc\n", check=True) is True
    assert secrets.read("oidc_client_secret") is None          # check changes nothing
    assert secrets.set_value("oidc_client_secret", "abc\n") is True
    assert secrets.read("oidc_client_secret") == "abc"
    assert secrets.set_value("oidc_client_secret", "abc") is False
    assert stat.S_IMODE(os.stat(os.path.join(paths.SECRETS, "oidc_client_secret")).st_mode) in (0o600, 0o640)


def test_set_refuses_unknown_names(root):
    import pytest
    with pytest.raises(ValueError):
        secrets.set_value("no_such_secret", "x")


def test_every_reader_is_a_known_secret():
    assert set(secrets.READERS) <= set(secrets.KNOWN)


def test_ssh_keys_are_generated_and_their_public_half_derived(root):
    secrets.init()
    pub = secrets.ssh_public_key("publication_ssh_key")
    assert pub.startswith("ssh-ed25519 AAAA") and pub.endswith(" publication_ssh_key")
    assert secrets.ssh_public_key("public_inbox_host_key") != pub
    assert secrets.ssh_public_key("sram_api_key") is None      # not set


def test_ssh_keys_are_skipped_without_ssh_keygen(root, monkeypatch):
    monkeypatch.setattr(secrets.shutil, "which", lambda _n: None)
    created = secrets.init()
    assert "publication_ssh_key" not in created and "flask_secret_key" in created


def test_service_account_group_reads_the_token_database_password(root):
    import getpass
    import pwd
    import yaml
    me = getpass.getuser()
    with open(os.path.join(paths.ETC, "yoda.yml"), "w") as fh:
        yaml.safe_dump({"zone": {"service_account": me}}, fh)
    assert secrets.wanted("token_database_password") == (0o640, pwd.getpwnam(me).pw_gid)
    with open(os.path.join(paths.ETC, "yoda.yml"), "w") as fh:
        yaml.safe_dump({"zone": {"service_account": "no-such-user-xyz"}}, fh)
    assert secrets.wanted("token_database_password") == (0o600, 0)         # not on this host
