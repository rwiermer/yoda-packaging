#!/usr/bin/env python3
"""Demo smoke test (./yoda demo): sign in as the demo users and walk the research-to-vault flow.
Usage: demo-smoke.py <portal-url> <password-file>"""
import json, re, sys, requests, urllib3
urllib3.disable_warnings()
base, pw = sys.argv[1], open(sys.argv[2]).read().strip()
home = "/tempZone/home"

def login(user):
    s = requests.Session(); s.verify = False; s.trust_env = False
    tok = lambda r: re.search(r'csrf_token[^>]*value="([^"]+)"', r.text).group(1)
    post = lambda path, data: s.post(base + path, data=data, headers={"Referer": base + path})
    r = s.get(base + "/user/gate")
    r = post("/user/gate", {"csrf_token": tok(r), "username": user})
    r = post("/user/login", {"csrf_token": tok(r), "username": user, "password": pw})
    r = s.get(base + "/research/")
    assert r.url.rstrip("/").endswith("/research"), f"{user}: login failed ({r.url})"
    t = (re.search(r"tokenValue: '([^']+)'", r.text) or re.search(r"csrf_token\s*[=:]\s*['\"]([^'\"]+)", r.text)
         or re.search(r'csrf_token[^>]*value="([^"]+)"', r.text) or re.search(r'name="csrf-token" content="([^"]+)"', r.text))
    s.csrf = t.group(1)
    return s

def api(s, fn, **data):
    r = s.post(f"{base}/api/{fn}", data={"data": json.dumps(data), "csrf_token": s.csrf}, headers={"Referer": base + "/research/"})
    return r.json()

def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond: sys.exit(1)

r = login("researcher")
items = api(r, "browse_folder", coll=f"{home}/research-demo-project")["data"]["items"]
check({"README.md", "experiment-01", "experiment-02"} <= {i["name"] for i in items}, "researcher sees the sample data")
meta = api(r, "meta_form_load", coll=f"{home}/research-demo-project/experiment-01")
check(meta["status"] == "ok" and meta["data"]["metadata"]["Title"].startswith("Demo experiment"), "experiment-01 has metadata")
v = login("viewer")
check(api(v, "research_folder_add", coll=f"{home}/research-demo-project", new_folder_name="x")["status"] != "ok", "viewer is read-only")
res = api(r, "folder_submit", coll=f"{home}/research-demo-project/experiment-01")
check(res["status"] == "ok", f"researcher submits experiment-01 to the vault: {res.get('data') or res.get('status_info')}")
d = login("datamanager")
res = api(d, "folder_accept", coll=f"{home}/research-demo-project/experiment-01")
check(res["status"] == "ok", f"datamanager accepts it: {res.get('data') or res.get('status_info')}")
login("groupmanager")
print("PASS groupmanager signs in")
