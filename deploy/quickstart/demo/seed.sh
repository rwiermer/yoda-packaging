# Demo content for the quickstart, run by `./yoda demo` inside the provider container as the
# irods service account (iRODS user rods). Idempotent: existing users, groups and files are kept.
# Input: DEMO_PW (the demo users' password), OIDC_USER (the OIDC test user, if any).
set -euo pipefail
ZONE="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.irods/irods_environment.json")))["irods_zone_name"])')"
CATEGORY=demo
RL=irods_rule_engine_plugin-irods_rule_language-instance
rl() { irule -r "$RL" "$1" null ruleExecOut; }
say() { printf '  %s\n' "$*"; }

echo "Users (password in config/demo_user_password)"
for u in researcher viewer groupmanager datamanager; do
  if iadmin lu "$u" | grep -q '^user_name:'; then say "$u exists"; else iadmin mkuser "$u" rodsuser; say "$u created"; fi
  iadmin moduser "$u" password "$DEMO_PW"
done
if [ -n "${OIDC_USER:-}" ] && ! iadmin lu "$OIDC_USER" | grep -q '^user_name:'; then
  iadmin mkuser "$OIDC_USER" rodsuser; say "$OIDC_USER created (signs in with OIDC)"
fi

# Groups go through the ruleset (uuGroupAdd), as in the portal's group manager: that sets the
# category, the metadata schema and the data classification, and creates the vault group.
group() {  # name subcategory schema description
  if iadmin lg | grep -qx "$1"; then say "$1 exists"; return; fi
  rl "uuGroupAdd(\"$1\", \"$CATEGORY\", \"$2\", \"$3\", \"\", \"$4\", \"unspecified\", \"\", \"False\", *status, *message);
      if (*status != '0') { writeLine(\"stdout\", \"  $1: *message\"); } else { writeLine(\"stdout\", \"  $1 created\"); }"
}
member() {  # group user role(normal|reader|manager); readers are kept in the read-* group
  local g="$1"; [ "$3" = reader ] && g="read-${1#research-}"
  if iadmin lg "$g" | grep -qx "$2#$ZONE"; then return; fi
  rl "uuGroupUserAdd(\"$1\", \"$2\", *s, *m); uuGroupUserChangeRole(\"$1\", \"$2\", \"$3\", *s2, *m2);
      if (*s2 != '0') { writeLine(\"stdout\", \"  $1 $2: *m2\"); }" | grep -v 'already has this role' || true
}
echo "Groups (category $CATEGORY)"
group research-demo-project project default-3 "Demo project: a small study with two experiments"
group research-demo-lab     lab     default-3 "Demo lab: shared instrument data"
group datamanager-$CATEGORY datamanagers "" "Data managers of the $CATEGORY category"
member research-demo-project researcher   normal
member research-demo-project viewer       reader
member research-demo-project groupmanager manager
member research-demo-lab     researcher   normal
member research-demo-lab     groupmanager manager
member datamanager-$CATEGORY datamanager  normal
if [ -n "${OIDC_USER:-}" ]; then member research-demo-project "$OIDC_USER" normal; fi
say "researcher: member of both research groups; viewer: read-only in research-demo-project"
say "groupmanager: manages both; datamanager: data manager of the $CATEGORY category"

# Files are uploaded as researcher, so they are owned and shown as a group member's.
echo "Sample data (uploaded as researcher)"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
python3 - "$work" "$ZONE" <<'PY'
import json, math, os, random, struct, sys, zlib
w, zone = sys.argv[1], sys.argv[2]
env = json.load(open(os.path.expanduser("~/.irods/irods_environment.json")))
env.update(irods_user_name="researcher", irods_home=f"/{zone}/home/research-demo-project",
           irods_cwd=f"/{zone}/home/research-demo-project")
json.dump(env, open(f"{w}/env.json", "w"))
d = f"{w}/data"; random.seed(42)
for exp in ("experiment-01", "experiment-02"):
    os.makedirs(f"{d}/{exp}/raw", exist_ok=True)
    with open(f"{d}/{exp}/raw/measurements.csv", "w") as f:
        f.write("sample,time_s,temperature_c,ph\n")
        for i in range(500):
            f.write(f"S{i // 50:02d},{i * 6},{20 + 5 * math.sin(i / 40) + random.gauss(0, .3):.2f},{7 + random.gauss(0, .1):.2f}\n")
    with open(f"{d}/{exp}/protocol.txt", "w") as f:
        f.write(f"{exp}: protocol\n\n1. Calibrate the probe.\n2. Measure every 6 seconds for 50 minutes.\n3. Store raw/measurements.csv unchanged.\n")
# A small PNG (gradient), so the portal has an image to preview.
def png(path, wd=256, ht=160):
    rows = b"".join(b"\0" + bytes(v for x in range(wd) for v in (x, y * 255 // ht, 160)) for y in range(ht))
    chunk = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wd, ht, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
png(f"{d}/experiment-01/overview.png")
with open(f"{d}/README.md", "w") as f:
    f.write("# Demo project\n\nSample data for a Yoda demonstration: two experiments with raw "
            "measurements and a protocol each. Open experiment-01, add metadata and submit it to the vault.\n")
# Metadata for experiment-01 (schema default-3), so it can be submitted to the vault right away.
meta = {
    "links": [{"rel": "describedby", "href": "https://yoda.uu.nl/schemas/default-3/metadata.json"}],
    "Title": "Demo experiment 01: temperature and pH over time",
    "Description": "Temperature and pH of ten samples, measured every 6 seconds for 50 minutes. Sample data for a Yoda demonstration.",
    "Discipline": ["Natural Sciences - Chemical sciences (1.4)"],
    "Language": "en - English",
    "Keyword": ["demo", "temperature", "pH"],
    "Data_Classification": "Public",
    "Retention_Period": 10,
    "Creator": [{"Name": {"Given_Name": "Demo", "Family_Name": "Researcher"},
                 "Affiliation": [{"Affiliation_Name": "Yoda demo", "Affiliation_Identifier": ""}]}],
    "License": "Creative Commons Attribution 4.0 International Public License",
    "Data_Access_Restriction": "Open - freely retrievable",
}
coll = f"/{zone}/home/research-demo-project/experiment-01"
arg = __import__("base64").b64encode(zlib.compress(json.dumps({"coll": coll, "metadata": meta}).encode())).decode()
open(f"{w}/meta.arg", "w").write(arg)
PY
export IRODS_ENVIRONMENT_FILE="$work/env.json" IRODS_AUTHENTICATION_FILE="$work/.irodsA"
printf '%s\n' "$DEMO_PW" | iinit >/dev/null
home="/$ZONE/home/research-demo-project"
for f in README.md experiment-01 experiment-02; do
  if ils "$home/$f" >/dev/null 2>&1; then say "$f exists"; else r=(); [ -d "$work/data/$f" ] && r=(-r); iput "${r[@]}" "$work/data/$f" "$home/$f"; say "$f uploaded"; fi
done
if ils "$home/experiment-01/yoda-metadata.json" >/dev/null 2>&1; then say "experiment-01 metadata exists"
else
  out="$(irule -r "$RL" "*x=\"$(cat "$work/meta.arg")\"; api_meta_form_save(*x)" null ruleExecOut)"
  if grep -q '"status": *"ok"' <<<"$out"; then say "experiment-01 metadata saved (ready to submit to the vault)"
  else say "experiment-01 metadata not saved: $out"; fi
fi
iexit full >/dev/null 2>&1 || true
