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
        assert len(v) == 32 and v.isalnum()
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(paths.SECRETS).st_mode) == 0o700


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
