#!/usr/bin/env python3
"""Which builds of the catalog's plugins (components/plugins/*.yml) the iRODS repository has for an iRODS
release, on every target (noble, el9).

  build/plugin-builds.py                 for IRODS_VERSION in versions.env
  build/plugin-builds.py 5.1.0           for another iRODS release (before an upgrade)
  build/plugin-builds.py 5.1.0 --pin     and write the newest build into each catalog entry

Exits 1 when a catalog plugin has no build for that release on some target: an iRODS upgrade
waits for it, or marks the entry `available: false` (with `unavailable_reason`). Entries that
are release assets (files:) are listed for a manual check.
"""
import gzip
import os
import re
import sys
import urllib.request

import yaml

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APT = "https://packages.irods.org/apt/dists/{dist}/main/binary-amd64/Packages.gz"
YUM = "https://packages.irods.org/yum/pool/{dist}/x86_64/"
TARGETS = ("noble", "el9")


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    return gzip.decompress(data).decode() if url.endswith(".gz") else data.decode()


def vkey(v):
    return [int(x) if x.isdigit() else x for x in re.split(r"[.-]", v)]


def builds(dist, irods):
    """package -> [plugin versions] built for this iRODS release."""
    out = {}
    if dist.startswith("el"):
        for name, ver, irv in re.findall(r'href="([a-z0-9-]+?)-([0-9][0-9.]*)-0\.' + dist + r'\+([0-9.]+)\.x86_64\.rpm"',
                                         fetch(YUM.format(dist=dist))):
            if irv == irods:
                out.setdefault(name, []).append(ver)
    else:
        for block in fetch(APT.format(dist=dist)).split("\n\n"):
            m = dict(re.findall(r"^(Package|Version): (.*)$", block, re.M))
            v = re.match(r"^([0-9][0-9.]*)-0\+([0-9.]+)~" + dist + "$", m.get("Version", ""))
            if v and v.group(2) == irods:
                out.setdefault(m["Package"], []).append(v.group(1))
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    env = dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", open(os.path.join(HERE, "versions.env")).read(), re.M))
    irods = args[0] if args else env["IRODS_VERSION"]
    avail = {d: builds(d, irods) for d in TARGETS}
    missing = 0
    for f in sorted(os.listdir(os.path.join(HERE, "components", "plugins"))):
        path = os.path.join(HERE, "components", "plugins", f)
        e = yaml.safe_load(open(path))
        if "package" not in e:
            print(f"{e['name']:28} release asset: check its builds for iRODS {irods} by hand")
            continue
        per = {d: sorted(avail[d].get(e["package"], []), key=vkey) for d in TARGETS}
        common = sorted(set.intersection(*(set(v) for v in per.values())), key=vkey)
        if not common:
            missing += 1
            print(f"{e['name']:28} NO BUILD for iRODS {irods}: " + ", ".join(f"{d}: {per[d] or '-'}" for d in TARGETS))
            continue
        newest = common[-1]
        mark = "" if (newest, irods) == (str(e.get("version")), str(e.get("irods_version"))) else f"  (pinned {e.get('version')} for {e.get('irods_version')})"
        print(f"{e['name']:28} {newest} for iRODS {irods}{mark}")
        if "--pin" in sys.argv and mark:
            text = open(path).read()
            text = re.sub(r"^version: .*$", f"version: {newest}", text, count=1, flags=re.M)
            text = re.sub(r"^irods_version: .*$", f"irods_version: {irods}", text, count=1, flags=re.M)
            open(path, "w").write(text)
            print(f"  pinned in components/plugins/{f}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
