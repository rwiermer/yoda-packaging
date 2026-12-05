import os
import subprocess
import sys

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import paths, public, render

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGl1YmxpY2F0aW9uLXRlc3Qta2V5LWZvci15b2Rh provider"
SHELL = os.path.join(os.path.dirname(__file__), "..", "..", "packages", "public", "yoda-inbox-shell")


def test_settings_ini(root):
    full = cfgmod.with_defaults({"urls": {"public": "public.example.org:8443"},
                                 "public": {"oai_admin_email": "dm@example.org", "oai_repository_name": "Acme"}})
    text = public.settings_ini(full)
    assert "url = https://public.example.org:8443/oai/oai" in text
    assert "admin_email = dm@example.org" in text and "name = Acme" in text
    assert "/oai = yoda_moai" in text and "content = moai_yoda" in text
    assert "provider = file:///var/www/moai/metadata" in text
    assert "database = sqlite+pysqlite3:///" in text and text.rstrip().endswith("forcedflush = 10000")


def test_settings_ini_postgresql_uses_the_secret(root):
    from conftest import write
    write(os.path.join(paths.SECRETS, "moai_db_password"), "p@ss word\n", 0o600)
    full = cfgmod.with_defaults({"public": {"oai_database": "postgresql", "oai_database_host": "db"}})
    assert "database = postgresql://moai:p%40ss%20word@db:5432/moai" in public.settings_ini(full)


def test_newline_in_repository_name_is_refused(root):
    with pytest.raises(ValueError):
        public.settings_ini(cfgmod.with_defaults({"public": {"oai_repository_name": "a\n[x]"}}))


def test_authorized_keys_force_the_inbox_shell(root):
    text = public.authorized_keys(cfgmod.with_defaults({"public": {"inbox_authorized_keys": [KEY]}}))
    assert f'restrict,command="{public.INBOX_SHELL}" {KEY}' in text.splitlines()


def test_sshd_configs(root):
    full = cfgmod.with_defaults({})
    d = public.sshd_dropin(full)
    assert "Match User inbox" in d and f"ForceCommand {public.INBOX_SHELL}" in d and "DisableForwarding yes" in d
    c = public.sshd_config_container(full, "/run/k", 2222)
    assert "Port 2222" in c and "HostKey /run/k" in c and "AllowUsers inbox" in c and "Subsystem sftp" in c


def test_web_command(root):
    cmd = public.web_command(cfgmod.with_defaults({"public": {"listen": "0.0.0.0:8080", "trusted_proxies": ["10.0.0.0/8"]}}))
    assert cmd[cmd.index("--mount-point") + 1] == "/oai"
    assert cmd[cmd.index("--document-root") + 1] == public.LANDING_ROOT
    assert cmd[cmd.index("--port") + 1] == "8080" and "10.0.0.0/8" in cmd


def test_render_public_component(root, monkeypatch):
    full_raw = {"public": {"inbox_authorized_keys": [KEY]}}
    share = os.path.join(paths.ROOT, "usr/share/yoda/public/landingpages")
    for rel in ("index.html", "css/bootstrap.min.css", "css/leaflet-1.5.1.css", "js/leaflet-1.5.1.js",
                "js/download.js", "lib/client-zip-2.5.0/index.js", "uu/css/uu.css", "uu/img/logo.svg",
                "uu/img/logo_footer.svg"):
        os.makedirs(os.path.dirname(os.path.join(share, rel)), exist_ok=True)
        open(os.path.join(share, rel), "w").write(rel)
    os.makedirs(paths.p("/var/www/landingpages"))
    # Paths in public.py are resolved at import time: point them at the test root.
    monkeypatch.setattr(public, "SHARE", paths.p("/usr/share/yoda/public"))
    monkeypatch.setattr(public, "LANDING_ROOT", paths.p("/var/www/landingpages"))
    changed = render.render_all(full_raw, ["public"], "2.1.4-1")
    g = os.path.join(paths.GENERATED, "public")
    assert os.path.join(g, "settings.ini") in changed and os.path.join(g, "inbox_authorized_keys") in changed
    lp = paths.p("/var/www/landingpages")
    assert open(os.path.join(lp, "static/css/landingpage.css")).read() == "uu/css/uu.css"
    assert os.path.isdir(os.path.join(lp, "oai"))
    assert render.render_all(full_raw, ["public"], "2.1.4-1") == []        # converged


@pytest.fixture
def inbox(tmp_path):
    roots = [tmp_path / "landingpages", tmp_path / "metadata"]
    for r in roots:
        r.mkdir()
    env = dict(os.environ, YODA_INBOX_ROOTS=":".join(str(r) for r in roots))

    def run(command):
        e = dict(env, SSH_ORIGINAL_COMMAND=command) if command is not None else env
        return subprocess.run([sys.executable, "-I", SHELL], env=e, capture_output=True, text=True)
    run.roots = roots
    return run


def test_inbox_allows_what_securecopy_sends(inbox):
    lp = inbox.roots[0]
    assert inbox(f"mkdir -p {lp}/yoda/UU01").returncode == 0 and (lp / "yoda" / "UU01").is_dir()
    (lp / "yoda" / "UU01" / "x.html").write_text("x")
    os.chmod(lp / "yoda" / "UU01" / "x.html", 0o600)
    assert inbox(f"chmod go+r {lp}/yoda/UU01/x.html").returncode == 0
    assert oct(os.stat(lp / "yoda" / "UU01" / "x.html").st_mode & 0o777) == "0o644"
    assert inbox("true").returncode == 0


@pytest.mark.parametrize("command", [
    None, "", "cat /etc/passwd", "mkdir -p /tmp/elsewhere", "mkdir /x", "chmod 777 {lp}",
    "mkdir -p {lp}/../escape", "mkdir -p relative/path", "scp -f {lp}/x", "scp -t /etc/x",
    "mkdir -p {lp}/a; rm -rf /", "bash -c 'id'",
])
def test_inbox_refuses(inbox, command):
    if command is not None:
        command = command.format(lp=inbox.roots[0])
    r = inbox(command)
    assert r.returncode != 0 and "yoda-inbox: refused" in r.stderr


def test_inbox_refuses_symlinks_out(inbox, tmp_path):
    out = tmp_path / "outside"
    out.mkdir()
    os.symlink(out, inbox.roots[0] / "link")
    r = inbox(f"mkdir -p {inbox.roots[0]}/link/x")
    assert r.returncode != 0 and not (out / "x").exists()
