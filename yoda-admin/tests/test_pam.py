import json
import os

from yoda_admin import config as cfgmod
from yoda_admin import pam, paths, render

OIDC = {"client_id": "yoda", "userinfo_uri": "https://idp.example.org/userinfo", "email_field": "mail"}


def test_plain_pam_stack_is_unix_only():
    text = pam.pam_irods(cfgmod.with_defaults({}))
    auth = [line for line in text.splitlines() if line.startswith("auth")]
    assert auth[0].split()[2] == "pam_faildelay.so" and "delay=1000000" in auth[0]
    assert auth[-1].split() == ["auth", "required", "pam_unix.so"]
    assert "pam_python3" not in text and "pam_exec" not in text


def test_full_pam_stack_order_matches_yoda():
    full = cfgmod.with_defaults({"features": {"tokens": True}, "portal": {"oidc": OIDC},
                                 "urls": {"eus": "eus.example.org"}, "zone": {"pam_fail_delay": 5}})
    names = []
    for line in pam.pam_irods(full).splitlines():
        if line.startswith("auth"):
            words = [w for w in line.split() if w.endswith((".so", ".py"))]
            names.append(words[-1].split("/")[-1] if "pam_python3" in words[0] else words[0])
    assert names == ["pam_faildelay.so", "pam_unix.so", "token-auth.py", "oidc.py",
                     "pam_exec.so", "pam_exec.so", "pam_unix.so"]
    assert "delay=5" in pam.pam_irods(full)
    assert f"{pam.LIB}/pam_python3.so" in pam.pam_irods(full)


def test_settings_carry_no_secrets_and_follow_config():
    full = cfgmod.with_defaults({"features": {"tokens": True}, "portal": {"oidc": OIDC}, "environment": "production"})
    s = pam.settings(full)
    assert s["oidc_userinfo_uri"] == OIDC["userinfo_uri"] and s["oidc_email_field"] == "mail"
    assert s["token_database"].endswith("/accesstokens.db")
    assert s["eus_api_tls_verify"] is True
    assert not any("secret" in k and k != "secrets_dir" for k in s)


def test_render_writes_pam_files(root):
    changed = render.render_all({"portal": {"oidc": OIDC}}, ["pam"], "1")
    pj = os.path.join(paths.GENERATED, "pam", "pam.json")
    assert pj in changed and json.load(open(pj))["oidc_userinfo_uri"] == OIDC["userinfo_uri"]
    pf = paths.p(pam.PAM_FILE)
    assert pf in changed and "oidc.py" in open(pf).read()
    assert oct(os.stat(pf).st_mode & 0o777) == "0o644"
    assert render.render_all({"portal": {"oidc": OIDC}}, ["pam"], "1") == []


def test_oidc_callback_uri_default_and_override():
    cfg = render.flask_cfg(cfgmod.with_defaults({"urls": {"portal": "p.example.org"}, "portal": {"oidc": OIDC}}), "1")
    assert "OIDC_CALLBACK_URI = 'https://p.example.org/user/callback'" in cfg
    o = dict(OIDC, callback_uri="https://localhost:8443/user/callback")
    cfg = render.flask_cfg(cfgmod.with_defaults({"portal": {"oidc": o}}), "1")
    assert "OIDC_CALLBACK_URI = 'https://localhost:8443/user/callback'" in cfg
    assert "redirect_uri=https://localhost:8443/user/callback" in cfg
