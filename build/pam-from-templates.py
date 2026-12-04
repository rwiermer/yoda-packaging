#!/usr/bin/env python3
"""Convert Yoda's PAM module templates (roles/irods_icat/templates) into static scripts that
read their settings from /etc/yoda/generated/pam/pam.json and secrets from the secrets
directory at run time. Fails on any template expression it does not know, so an upstream
change is noticed at build time instead of producing a broken module.

Usage: pam-from-templates.py <roles/irods_icat/templates> <output dir>
"""
import os
import re
import sys

LOADER = '''
# Settings rendered by `yoda-admin config render` (component pam); secrets are read from
# the secrets directory. Converted at build time from Yoda's {name}.j2 by yoda-packaging.
import json as _json
_CFG = _json.load(open("/etc/yoda/generated/pam/pam.json"))


def _secret(name):
    with open(_CFG["secrets_dir"] + "/" + name) as _fh:
        return _fh.read().strip()
'''

SUBST = {
    "oidc.py": [
        ("\"{{ oidc_userinfo_uri | default('') }}\"", '_CFG["oidc_userinfo_uri"]'),
        ("\"{{ oidc_email_field | default('email') }}\"", '_CFG["oidc_email_field"]'),
        ("\"{{ sram_oidc_userinfo_uri | default('') }}\"", '_CFG["sram_oidc_userinfo_uri"]'),
        ("\"{{ sram_oidc_email_field | default('email') }}\"", '_CFG["sram_oidc_email_field"]'),
    ],
    "token-auth.py": [
        ('sys.path.append("{{ sqlcipher3_venv_path }}")', 'sys.path.append("/usr/lib/yoda/ruleset/site-packages")'),
        ("'{{ token_database }}'", '_CFG["token_database"]'),
        ("conn.execute(\"PRAGMA key='{{ token_database_password }}'\")",
         "conn.execute(\"PRAGMA key='\" + _secret(\"token_database_password\").replace(\"'\", \"''\") + \"'\")"),
    ],
    "external-auth.py": [
        ("'https://{{ eus_api_fqdn }}:{{ eus_api_port }}/api/user/auth-check'",
         "'https://%s:%s/api/user/auth-check' % (_CFG[\"eus_api_fqdn\"], _CFG[\"eus_api_port\"])"),
        ("'{{ eus_api_secret }}'", '_secret("eus_api_secret")'),
        ('{{ ["False", "True"][eus_api_tls_verify|int] }}', '_CFG["eus_api_tls_verify"]'),
    ],
}

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
for name, subst in SUBST.items():
    text = open(os.path.join(src, name + ".j2")).read()
    lines = text.split("\n")
    if lines[1].strip() == "# {{ ansible_managed }}":
        del lines[1]
    text = "\n".join(lines)
    for old, new in subst:
        if old not in text:
            sys.exit(f"{name}.j2: expected template text not found: {old}")
        text = text.replace(old, new)
    left = re.findall(r"{{.*?}}|{%.*?%}", text)
    if left:
        sys.exit(f"{name}.j2: unhandled template expressions: {left}")
    # The loader goes after the module docstring/imports header: right after the shebang.
    first, rest = text.split("\n", 1)
    text = first + "\n" + LOADER.format(name=name) + "\n" + rest
    with open(os.path.join(out, name), "w") as fh:
        fh.write(text)
    print(f"converted {name}")
