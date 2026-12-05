#!/usr/bin/env python3
"""The pins in versions.env are repeated where a tool needs them literally (Dockerfile ARGs,
the Ansible collection). Fail when one drifts, so updating versions.env alone is noticed."""
import glob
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


repo = yaml.safe_load(open(os.path.join(here, "deploy/ansible/roles/repository/defaults/main.yml")))
expect("ansible yoda_irods_version", repo["yoda_irods_version"], env["IRODS_VERSION"])
expect("ansible yoda_irods_plugin_version", repo["yoda_irods_plugin_version"], env["IRODS_PLUGIN_VERSION"])
# The plugin catalog (components/plugins/): well-formed, and every entry built for the pinned iRODS release.
# An iRODS upgrade therefore moves every plugin pin in the same change.
sys.path.insert(0, os.path.join(here, "components", "yoda-admin"))
from yoda_admin import plugins  # noqa: E402

cat = {}
for f in sorted(glob.glob(os.path.join(here, "components", "plugins", "*.yml"))):
    e = yaml.safe_load(open(f))
    e["_source"] = os.path.relpath(f, here)
    cat[e["name"]] = e
    if os.path.basename(f) != f"{e['name']}.yml":
        errors.append(f"{e['_source']}: file name must be <name>.yml")
errors += plugins.catalog_errors(cat)
for name, e in cat.items():
    if "irods_version" in e and e.get("available", True):
        expect(f"components/plugins/{name}.yml irods_version", e["irods_version"], env["IRODS_VERSION"])
    for kind, fl in (e.get("files") or {}).items():
        if env["IRODS_VERSION"] not in fl["url"]:
            errors.append(f"components/plugins/{name}.yml: the {kind} URL is not a build for iRODS {env['IRODS_VERSION']}")
for name, var in (("irods-uu-microservices", "IRODS_UU_MSVC_VERSION"), ("irods-sudo-microservices", "IRODS_SUDO_MSVC_VERSION")):
    expect(f"components/plugins/{name}.yml version", cat[name].get("version"), env[var])
    for kind, fl in cat[name]["files"].items():
        if env[var] not in fl["url"]:
            errors.append(f"components/plugins/{name}.yml: the {kind} URL does not match {var}")
expect("ansible galaxy.yml version", yaml.safe_load(open(os.path.join(here, "deploy/ansible/galaxy.yml")))["version"],
       env["YODA_VERSION"])
for img in ("provider", "davrods"):
    m = re.search(r"^ARG IRODS_VERSION=(\S+)", open(os.path.join(here, f"components/images/{img}/Dockerfile")).read(), re.M)
    expect(f"images/{img} IRODS_VERSION", m.group(1), env["IRODS_VERSION"])
for f in ("deploy/quickstart/compose.yml", "deploy/quickstart/yoda"):
    for v in set(re.findall(r"YODA_VERSION:-([0-9.]+)", open(os.path.join(here, f)).read())):
        expect(f"{f} default image tag", v, env["YODA_VERSION"])
if errors:
    sys.exit("version pins drifted:\n  " + "\n  ".join(errors))
print("version pins consistent")
