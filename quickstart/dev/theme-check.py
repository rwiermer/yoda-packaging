"""Render every portal page with the active theme, as each kind of user, through the TLS edge.
Run by `./yoda theme check` (in the portal image, or on the host with --screenshots).

Usage: theme-check.py <portal-url> <theme-dir|-> <rods-password-file> [<demo-password-file>]
                      [--screenshots DIR [--dark]] [--users rods,researcher,...]

For each user (anonymous, rods, and the ./yoda demo users when they exist) it requests the pages
below and checks that each answers with its expected status and a complete HTML page. It then
fetches every /assets/ file those pages refer to, so a template that points to a missing file
shows up, and compares each file in the theme's static folders with what the portal serves, which
proves the theme is the active one. With --screenshots it also opens each page in Chromium
(Playwright), saves a full-page PNG and reports JavaScript errors and failed requests.
Exit status 1 when anything failed.
"""
import argparse
import os
import re
import sys
from urllib.parse import urljoin, urlsplit

import requests
import urllib3

urllib3.disable_warnings()
ap = argparse.ArgumentParser()
ap.add_argument("base")
ap.add_argument("theme_dir")
ap.add_argument("rods_pw")
ap.add_argument("demo_pw", nargs="?")
ap.add_argument("--screenshots")
ap.add_argument("--users")
ap.add_argument("--dark", action="store_true", help="screenshots with the browser in dark mode")
a = ap.parse_args()
base = a.base.rstrip("/")
UA = "yoda-theme-check"   # not a browser: Anubis lets it through, as it does API clients
G = "/research-demo-project"

ANON = [("/", 200), ("/user/gate", 200), ("/no-such-page", 404)]
PAGES = [
    ("/", 200), ("/research/", 200), (f"/research/browse?dir={G}", 200),
    (f"/research/metadata/form?path={G}/experiment-02", 200),
    ("/vault/", 200), ("/group_manager/", 200), ("/stats/", 200), ("/search/?q=demo&t=filename", 200),
    (f"/fileviewer/?file={G}/README.md", 200),
    ("/user/settings", 200), ("/user/notifications", 200), ("/user/data_transfer", 200),
    ("/user/data_access", "linked"), ("/deposit/", "linked"), ("/no-such-page", 404),
]
# "linked": a page of an optional feature (data access tokens, deposit), checked only when the home
# page links to it, that is when the feature is on.
ADMIN = [("/admin/", 200)]

failures = []


def fail(msg):
    failures.append(msg)
    print("FAIL " + msg)


def session():
    s = requests.Session()
    s.verify = False
    s.trust_env = False
    s.headers["User-Agent"] = UA
    return s


def login(user, pw):
    s = session()
    post = lambda path, data: s.post(base + path, data=data, headers={"Referer": base + path})

    def tok(r):
        m = re.search(r'csrf_token[^>]*value="([^"]+)"', r.text)
        if not m:
            raise ValueError(f"no sign-in form on {urlsplit(r.url).path} (HTTP {r.status_code})")
        return m.group(1)
    try:
        r = s.get(base + "/user/gate")
        r = post("/user/gate", {"csrf_token": tok(r), "username": user})
        r = post("/user/login", {"csrf_token": tok(r), "username": user, "password": pw})
    except ValueError as e:
        fail(f"{user}: cannot sign in: {e}")
        return None
    r = s.get(base + "/user/settings", allow_redirects=False)
    if r.status_code != 200:
        fail(f"{user}: sign-in failed (/user/settings answered {r.status_code} {r.headers.get('Location', '')})")
        return None
    return s


users = [("anonymous", None)]
rods_pw = open(a.rods_pw).read().strip()
users.append(("rods", rods_pw))
if a.demo_pw and os.path.exists(a.demo_pw):
    demo_pw = open(a.demo_pw).read().strip()
    users += [(u, demo_pw) for u in ("researcher", "viewer", "groupmanager", "datamanager")]
if a.users:
    want = a.users.split(",")
    users = [u for u in users if u[0] in want]

assets = {}       # url -> first page that refers to it
visited = []      # (user, session, path) for screenshots
for user, pw in users:
    s = session() if pw is None else login(user, pw)
    if s is None:
        continue
    pages = ANON if pw is None else PAGES + (ADMIN if user == "rods" else [])
    bad = n = 0
    home = ""
    for path, want in pages:
        if want == "linked":
            if f'href="{path.rstrip("/")}' not in home:
                continue
            want = 200
        n += 1
        want = want if isinstance(want, tuple) else (want,)
        r = s.get(base + path, allow_redirects=False)
        if r.status_code not in want:
            where = f" -> {r.headers['Location']}" if r.is_redirect else ""
            fail(f"{user} {path}: HTTP {r.status_code}{where} (expected {'/'.join(map(str, want))})")
            bad += 1
            continue
        if "</html>" not in r.text:
            fail(f"{user} {path}: the page is cut off (no </html>): a template error halfway?")
            bad += 1
        for m in re.finditer(r'(?:href|src)="([^"]+)"', r.text):
            u = urljoin(base + path, m.group(1).replace("&amp;", "&"))
            if urlsplit(u).netloc == urlsplit(base).netloc and "/assets/" in urlsplit(u).path:
                assets.setdefault(urlsplit(u).path, f"{user} {path}")
        if path == "/":
            home = r.text
        visited.append((user, s, path, r.status_code))
    print(f"{'PASS' if not bad else 'FAIL'} {user}: {n - bad}/{n} pages")

s = session()
missing = 0
for path, page in sorted(assets.items()):
    r = s.get(base + path)
    if r.status_code != 200:
        fail(f"{path}: HTTP {r.status_code} (referred to by {page})")
        missing += 1
print(f"{'PASS' if not missing else 'FAIL'} {len(assets) - missing}/{len(assets)} assets the pages refer to")

if a.theme_dir != "-":
    t = a.theme_dir
    n = ok = 0
    for root, dirs, files in os.walk(t):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            r = os.path.relpath(os.path.join(root, f), t).split(os.sep)
            if r[0] == "static" and len(r) > 1:
                url = "/assets/" + "/".join(r[1:])
            elif len(r) > 3 and r[1] == "static" and r[2] == r[0]:
                url = f"/{r[0]}/assets/" + "/".join(r[3:])
            else:
                continue
            n += 1
            got = s.get(base + url)
            if got.status_code == 200 and got.content == open(os.path.join(root, f), "rb").read():
                ok += 1
            else:
                fail(f"{url}: the portal does not serve the theme's {'/'.join(r)} (HTTP {got.status_code}); "
                     "is the theme active (./yoda theme use)?")
    if n:
        print(f"{'PASS' if ok == n else 'FAIL'} {ok}/{n} theme assets served from the theme")

if a.screenshots:
    from playwright.sync_api import sync_playwright
    os.makedirs(a.screenshots, exist_ok=True)
    host = urlsplit(base).hostname
    with sync_playwright() as p:
        # YODA_CHROMIUM: a Chromium of your own instead of the one `playwright install chromium` fetches.
        browser = p.chromium.launch(executable_path=os.environ.get("YODA_CHROMIUM") or None)
        shots = 0
        for user in dict.fromkeys(u for u, *_ in visited):
            sess = next(x[1] for x in visited if x[0] == user)
            # Users on the default colour mode (auto) get the browser's: --dark shows the dark theme.
            ctx = browser.new_context(ignore_https_errors=True, user_agent=UA, viewport={"width": 1280, "height": 800},
                                      color_scheme="dark" if a.dark else "light")
            ctx.add_cookies([{"name": c.name, "value": c.value, "domain": host, "path": c.path or "/",
                              "secure": True} for c in sess.cookies])
            page = ctx.new_page()
            problems = []
            page.on("pageerror", lambda e: problems.append(f"JavaScript error: {e}"))
            page.on("response", lambda r: problems.append(f"HTTP {r.status} {urlsplit(r.url).path}")
                    if r.status >= 400 and "no-such-page" not in r.url else None)
            for u, _, path, code in visited:
                if u != user or code != 200:
                    continue
                problems.clear()
                page.goto(base + path, wait_until="networkidle")
                slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "home"
                page.screenshot(path=os.path.join(a.screenshots, f"{user}--{slug}.png"), full_page=True)
                shots += 1
                for pr in dict.fromkeys(problems):
                    fail(f"{user} {path} in the browser: {pr}")
            ctx.close()
        browser.close()
    print(f"screenshots: {shots} in {a.screenshots}")

print(f"check: {len(failures)} failures")
sys.exit(1 if failures else 0)
