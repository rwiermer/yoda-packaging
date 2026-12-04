# Publication demo for the quickstart, run by `./yoda demo` inside the provider container as the
# irods service account, after seed.sh. It takes experiment-01 of research-demo-project the way
# the portal does: submit (researcher), accept (datamanager), secured into the vault by the
# copy-to-vault job, submit for publication (researcher), approve (datamanager), published by
# the process-publication job. Idempotent: it continues from wherever the package is.
# Input: DEMO_PW (the demo users' password).
set -euo pipefail
ZONE="$(python3 -c 'import json,os; print(json.load(open(os.path.expanduser("~/.irods/irods_environment.json")))["irods_zone_name"])')"
RL=irods_rule_engine_plugin-irods_rule_language-instance
say() { printf '  %s\n' "$*"; }
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
research="/$ZONE/home/research-demo-project/experiment-01"
vault_group="/$ZONE/home/vault-demo-project"

as() {  # user: an iRODS environment of that demo user in $work/<user>
  python3 - "$work/$1" "$1" <<'PY'
import json, os, sys
os.makedirs(sys.argv[1], exist_ok=True)
env = json.load(open(os.path.expanduser("~/.irods/irods_environment.json")))
env["irods_user_name"] = sys.argv[2]
json.dump(env, open(os.path.join(sys.argv[1], "env.json"), "w"))
PY
  export IRODS_ENVIRONMENT_FILE="$work/$1/env.json" IRODS_AUTHENTICATION_FILE="$work/$1/.irodsA"
  printf '%s\n' "$DEMO_PW" | iinit >/dev/null
}
api() {  # name json-args: call a ruleset API function the way the portal does, print its result
  local arg
  arg="$(python3 -c 'import base64,sys,zlib; print(base64.b64encode(zlib.compress(sys.argv[1].encode())).decode())' "$2")"
  irule -r "$RL" "*x=\"$arg\"; $1(*x)" null ruleExecOut
}
call() {  # name json-args what: the call must answer status ok
  local out; out="$(api "$1" "$2")"
  grep -q '"status": *"ok"' <<<"$out" || { echo "  $3 failed: $out"; exit 1; }
}
avu() {  # collection attribute: its value, or nothing
  imeta ls -C "$1" "$2" 2>/dev/null | sed -n 's/^value: //p' | head -1
}
vault_pkg() { ils "$vault_group" 2>/dev/null | sed -n "s#^  C- \(.*/experiment-01\[[0-9]*\]\)\$#\1#p" | head -1; }
wait_for() {  # seconds description command...: until the command prints something
  local secs="$1" what="$2" out; shift 2
  for _ in $(seq 1 $((secs / 5))); do out="$("$@")"; if [ -n "$out" ]; then printf '%s' "$out"; return 0; fi; sleep 5; done
  echo "  timed out after ${secs}s waiting for $what" >&2; return 1
}

echo "Publication of experiment-01 (datacite.mode in config/: the mock registers nothing)"
pkg="$(vault_pkg)"
if [ -z "$pkg" ]; then
  as researcher
  status="$(avu "$research" org_status)"
  if [ -z "$status" ] || [ "$status" = FOLDER ]; then
    call api_folder_submit "{\"coll\": \"$research\"}" "submit"
    say "experiment-01 submitted to the vault (researcher)"
  fi
  as datamanager
  if [ "$(avu "$research" org_status)" = SUBMITTED ]; then
    call api_folder_accept "{\"coll\": \"$research\"}" "accept"
    say "experiment-01 accepted (datamanager); the copy-to-vault job secures it within a minute or two"
  fi
  pkg="$(wait_for 300 "the vault package" vault_pkg)"
  say "secured in the vault: $pkg"
fi
state() { avu "$pkg" org_vault_status; }
as researcher
if [ "$(wait_for 300 "the vault package to settle" state)" = UNPUBLISHED ]; then
  call api_vault_submit "{\"coll\": \"$pkg\"}" "submit for publication"
  say "submitted for publication (researcher)"
fi
as datamanager
if [ "$(state)" = SUBMITTED_FOR_PUBLICATION ]; then
  call api_vault_approve "{\"coll\": \"$pkg\"}" "approve"
  say "approved (datamanager); the process-publication job publishes it within a minute or two"
fi
published() { [ "$(state)" = PUBLISHED ] && echo yes || true; }
wait_for 600 "the publication" published >/dev/null
say "published: DOI $(avu "$pkg" org_publication_versionDOI)"
say "landing page: $(avu "$pkg" org_publication_landingPageUrl)"
iexit full >/dev/null 2>&1 || true
