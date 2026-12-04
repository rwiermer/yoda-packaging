#!/usr/bin/env python3
"""The pins in versions.env are repeated where a tool needs them literally (Dockerfile ARGs,
the Ansible collection). Fail when one drifts, so updating versions.env alone is noticed."""
import os
import re
import sys

import yaml

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env = dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", open(os.path.join(here, "versions.env")).read(), re.M))
errors = []


def expect(where, got, want):
    if str(got) != str(want):
        errors.append(f"{where}: {got} (versions.env: {want})")


prov = yaml.safe_load(open(os.path.join(here, "ansible/roles/provider/defaults/main.yml")))
expect("ansible provider yoda_irods_version", prov["yoda_irods_version"], env["IRODS_VERSION"])
expect("ansible provider yoda_irods_plugin_version", prov["yoda_irods_plugin_version"], env["IRODS_PLUGIN_VERSION"])
msvc = {m["name"]: m["deb"] for m in prov["yoda_microservices"]}
if f"-{env['IRODS_UU_MSVC_VERSION']}-" not in msvc["irods-uu-microservices"]:
    errors.append("ansible provider: irods-uu-microservices URL does not match IRODS_UU_MSVC_VERSION")
if f"_{env['IRODS_SUDO_MSVC_VERSION']}/" not in msvc["irods-sudo-microservices"]:
    errors.append("ansible provider: irods-sudo-microservices URL does not match IRODS_SUDO_MSVC_VERSION")
dav = yaml.safe_load(open(os.path.join(here, "ansible/roles/davrods/defaults/main.yml")))
expect("ansible davrods yoda_irods_version", dav["yoda_irods_version"], env["IRODS_VERSION"])
expect("ansible galaxy.yml version", yaml.safe_load(open(os.path.join(here, "ansible/galaxy.yml")))["version"],
       env["YODA_VERSION"])
for img in ("provider", "davrods"):
    m = re.search(r"^ARG IRODS_VERSION=(\S+)", open(os.path.join(here, f"images/{img}/Dockerfile")).read(), re.M)
    expect(f"images/{img} IRODS_VERSION", m.group(1), env["IRODS_VERSION"])
for f in ("quickstart/compose.yml", "quickstart/yoda"):
    for v in set(re.findall(r"YODA_VERSION:-([0-9.]+)", open(os.path.join(here, f)).read())):
        expect(f"{f} default image tag", v, env["YODA_VERSION"])
if errors:
    sys.exit("version pins drifted:\n  " + "\n  ".join(errors))
print("version pins consistent")
