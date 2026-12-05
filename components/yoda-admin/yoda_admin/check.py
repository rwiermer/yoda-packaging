"""`yoda-admin check`: is this installation in a supported state?

Each check returns (status, message) with status ok | warn | fail. The report is what
a customer attaches to a support request. This prototype covers config, secrets,
installed versions, the zone version and the public endpoints; the full design adds
database settings, proxy headers and resource checks (design section 8).
"""
from __future__ import annotations

import json
import os
import ssl
import subprocess
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Tuple

from . import __version__
from . import config as cfgmod
from . import paths, secrets

Result = Tuple[str, str, str]  # (check, status, message)


def _installed(component: str) -> str:
    f = os.path.join("/usr/share/yoda", component, "VERSION")
    if os.path.exists(paths.p(f)):
        with open(paths.p(f)) as fh:
            return fh.read().strip()
    return ""


def checks(raw: Dict[str, Any], with_zone: bool, with_http: bool,
           with_publication: bool = False) -> List[Result]:
    out: List[Result] = []
    errs = cfgmod.validate(raw, paths.RULESET_ROOT)
    out.append(("config", "fail" if errs else "ok", "; ".join(errs) or "valid"))
    full = cfgmod.with_defaults(raw)

    sp = secrets.problems()
    out.append(("secrets.permissions", "fail" if sp else "ok", "; ".join(sp) or "all secret files 0600/0640"))
    need = ["flask_secret_key"] if _installed("portal") else []
    if full["features"]["tokens"]:
        need.append("token_database_password")
    if full["publication"]["enabled"] and _installed("ruleset"):
        need.append("publication_ssh_key")
        if full["datacite"]["mode"] != "mock":
            need.append("datacite_password")
    # Presence only: the secret may not be readable by the user running the check (e.g. irods).
    missing = [n for n in need if secrets.path_of(n) is None]
    out.append(("secrets.present", "fail" if missing else "ok",
                ("missing: " + ", ".join(missing)) if missing else "required secrets present"))

    if full["publication"]["enabled"] and _installed("ruleset"):
        pub = full["publication"]
        out.append(("publication.host_key", "ok" if pub["public_host_key"] else "fail",
                    f"{pub['public_host']} pinned" if pub["public_host_key"] else
                    f"publication.public_host_key is not set: the provider refuses to connect to {pub['public_host']} "
                    "(`yoda-admin publication hostkey` on the public host prints it)"))

    versions = {c: _installed(c) for c in ("ruleset", "portal", "davrods", "pam", "public", "admin")}
    present = {c: v for c, v in versions.items() if v}
    distinct = {v.split("-")[0] for v in present.values()}
    out.append(("versions", "ok" if len(distinct) <= 1 else "fail",
                ", ".join(f"{c} {v}" for c, v in present.items()) or "no core component installed"))

    if with_zone:
        from . import zone
        try:
            st = zone.status(full)
            out.append(("zone.version", "ok" if not st["pending"] else "warn",
                        f"zone {st['zone']} at {st['version']}, release expects {st['latest']}"
                        + (f"; pending: {', '.join(st['pending'])}" if st["pending"] else "")))
        except Exception as e:  # noqa: BLE001 - report, never crash the report
            out.append(("zone.version", "fail", str(e)))

    if with_http:
        ctx = ssl.create_default_context()
        for name, host in (("portal", full["urls"]["portal"]),):
            url = f"https://{host}/user/gate"
            try:
                with urllib.request.urlopen(url, timeout=10, context=ctx) as r:
                    hsts = r.headers.get("Strict-Transport-Security")
                    out.append((f"http.{name}", "ok" if hsts else "warn",
                                f"{url} -> {r.status}" + ("" if hsts else ", no HSTS header")))
            except Exception as e:  # noqa: BLE001
                out.append((f"http.{name}", "fail", f"{url}: {e}"))

    if with_publication:
        out.extend(publication_checks(full))
    return out


# ---------------------------------------------------------------- publication (network)

def _http(url: str, headers: Dict[str, str] = None, verify: bool = True,
          timeout: int = 10) -> Tuple[int, str]:
    """(status, first 2 kB of the body); status 0 with the error text if there is no answer."""
    ctx = ssl.create_default_context() if verify else ssl._create_unverified_context()  # noqa: S323
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.status, r.read(2048).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def _as_service_account(argv: List[str], account: str) -> List[str]:
    if os.geteuid() == 0:
        return ["runuser", "-u", account, "--"] + argv
    return argv


def publication_checks(full: Dict[str, Any], http: Callable[..., Tuple[int, str]] = None,
                       run: Callable[..., Any] = None) -> List[Result]:
    """The publication path end to end, from this host: DataCite, the SSH inbox, the public
    web server. Read-only: it registers nothing and copies nothing."""
    http = http or _http
    run = run or subprocess.run
    out: List[Result] = []
    pub, dc = full["publication"], full["datacite"]
    if not pub["enabled"]:
        return [("publication", "ok", "publication.enabled is false: nothing to check")]

    if _installed("ruleset"):
        # DataCite: the repository with its credentials (the mock only needs to answer).
        if dc["mode"] == "mock":
            code, body = http(dc["url"].rstrip("/") + "/", verify=dc["tls_verify"])
            out.append(("publication.datacite", "ok" if 0 < code < 500 else "fail",
                        f"mock at {dc['url']} answers (HTTP {code})" if code else f"{dc['url']}: {body}"))
        else:
            try:
                pw = secrets.read("datacite_password")
            except PermissionError:
                pw = None
            if pw is None:
                out.append(("publication.datacite", "warn",
                            "datacite_password not readable by this user: run the check as root or the service account"))
            else:
                import base64
                auth = base64.b64encode(f"{dc['username']}:{pw}".encode()).decode()
                url = f"{dc['url'].rstrip('/')}/clients/{dc['username'].lower()}"
                code, body = http(url, headers={"Authorization": "Basic " + auth,
                                                "Accept": "application/vnd.api+json"}, verify=dc["tls_verify"])
                msg = {200: f"repository {dc['username']} at {dc['url']}, credentials accepted",
                       401: "DataCite refused the credentials (datacite.username, secret datacite_password)",
                       403: "DataCite refused the credentials (datacite.username, secret datacite_password)",
                       404: f"no repository {dc['username']} at {dc['url']} (test and production accounts differ)"}
                out.append(("publication.datacite", "ok" if code == 200 else "fail",
                            msg.get(code, f"{url}: HTTP {code} {body}".strip())))
        # The SSH inbox, as the ruleset reaches it: the service account, the pinned host key.
        svc = full["zone"]["service_account"]
        argv = _as_service_account(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                                    f"inbox@{pub['public_host']}", "true"], svc)
        try:
            p = run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20, cwd="/")
            ok, err = p.returncode == 0, (p.stderr or "").strip().splitlines()[-1:] or [f"exit {p.returncode}"]
        except Exception as e:  # noqa: BLE001
            ok, err = False, [str(e)]
        out.append(("publication.inbox", "ok" if ok else "fail",
                    f"{svc} reaches inbox@{pub['public_host']}:{pub['public_ssh_port']} with the pinned host key"
                    if ok else f"ssh inbox@{pub['public_host']} as {svc}: {err[0]}"))

    if _installed("public"):
        # The public web server itself, on its listen address (what the TLS proxy forwards to).
        listen = full["public"]["listen"].replace("0.0.0.0", "127.0.0.1")
        host = full["urls"].get("public") or "localhost"     # moai builds its base URL from it
        hdr = {"Host": host, "X-Forwarded-Proto": "https"}
        code, _ = http(f"http://{listen}/", headers=hdr)
        out.append(("public.landing", "ok" if code == 200 else "fail", f"landing pages on {listen}: HTTP {code}"))
        if full["public"]["oai"]:
            code, body = http(f"http://{listen}/oai/oai?verb=Identify", headers=hdr)
            ok = code == 200 and "<Identify>" in body
            out.append(("public.oai", "ok" if ok else "fail", f"OAI-PMH Identify on {listen}: HTTP {code}"))
        landing = paths.p("/var/www/landingpages")
        out.append(("public.inbox_root", "ok" if os.path.isdir(landing) else "fail",
                    f"{landing} " + ("present" if os.path.isdir(landing) else "missing (reinstall yoda-public)")))

    if full["urls"].get("public") and (_installed("ruleset") or _installed("public")):
        # From outside: what researchers and harvesters see (through DNS, TLS proxy and Anubis).
        base = f"https://{full['urls']['public']}"
        code, body = http(base + "/oai/oai?verb=Identify", headers={"User-Agent": "yoda-admin-check"})
        out.append(("publication.public_url", "ok" if code == 200 else "warn",
                    f"{base}/oai/oai?verb=Identify: HTTP {code}" + ("" if code else f" ({body})")))
        if full["urls"].get("davrods_anonymous"):
            url = f"https://{full['urls']['davrods_anonymous']}/"
            code, body = http(url, headers={"User-Agent": "yoda-admin-check"})
            out.append(("publication.anonymous_webdav", "ok" if code in (200, 207, 301, 302) else "warn",
                        f"{url}: HTTP {code}" + ("" if code else f" ({body})")))
    return out


def report(results: List[Result], as_json: bool) -> int:
    if as_json:
        print(json.dumps({"yoda_admin": __version__,
                          "results": [{"check": c, "status": s, "message": m} for c, s, m in results]},
                         indent=2))
    else:
        for c, s, m in results:
            print(f"[{s.upper():4}] {c}: {m}")
    return 1 if any(s == "fail" for _c, s, _m in results) else 0
