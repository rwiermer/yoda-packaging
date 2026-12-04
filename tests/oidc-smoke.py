#!/usr/bin/env python3
"""OIDC end to end: portal sign-in through the test IdP (Keycloak), a data access token from
the portal API, and WebDAV with that token. Every step goes through the TLS edge.
Usage: oidc-smoke.py <port> <user> <password-file>"""
import html, json, re, socket, sys
import requests, urllib3
urllib3.disable_warnings()

port, user, pw = sys.argv[1], sys.argv[2], open(sys.argv[3]).read().strip()
_gai = socket.getaddrinfo
def gai(host, *a, **k):  # *.localhost is the loopback (RFC 6761); glibc does not know that
    return _gai("127.0.0.1" if host.endswith(".localhost") else host, *a, **k)
socket.getaddrinfo = gai

base = f"https://localhost:{port}"
s = requests.Session(); s.verify = False; s.trust_env = False
def tok(r): return re.search(r'csrf_token[^>]*value="([^"]+)"', r.text).group(1)

r = s.get(base + "/user/gate")
r = s.post(base + "/user/gate", data={"csrf_token": tok(r), "username": user}, headers={"Referer": base + "/user/gate"})
assert "/realms/yoda/" in r.url, f"gate did not send {user} to the IdP: {r.url}"
print("gate -> IdP", r.url.split("?")[0])
form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', r.text)
assert form, "no Keycloak login form"
r = s.post(html.unescape(form.group(1)), data={"username": user, "password": pw, "credentialId": ""})
r = s.get(base + "/research/")
assert r.status_code == 200 and "/user/gate" not in r.url, f"not signed in after the IdP: {r.url}"
print("signed in through OIDC ->", r.url)
csrf = (re.search(r"tokenValue: '([^']+)'", r.text) or re.search(r'csrf_token[^>]*value="([^"]+)"', r.text)).group(1)
r = s.post(base + "/api/token_generate", data={"data": json.dumps({"label": "quickstart-test"}), "csrf_token": csrf},
           headers={"Referer": base + "/research/"})
assert r.status_code == 200 and r.json()["status"] == "ok", r.text[:300]
token = r.json()["data"]
print("data access token generated")
d = requests.request("PROPFIND", f"https://data.localhost:{port}/", headers={"Depth": "0"}, auth=(user, token),
                     verify=False, proxies={"https": None, "http": None})
assert d.status_code == 207, f"WebDAV with the data access token: HTTP {d.status_code}"
d = requests.request("PROPFIND", f"https://data.localhost:{port}/", headers={"Depth": "0"}, auth=(user, "wrong"),
                     verify=False, proxies={"https": None, "http": None})
assert d.status_code == 401, f"WebDAV with a wrong token: HTTP {d.status_code}"
print("OIDC OK: WebDAV accepts the data access token (207) and refuses a wrong one (401)")
