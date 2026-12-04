"""`yoda-admin check --publication`: the network checks, with HTTP and ssh replaced."""
import os
import subprocess

from yoda_admin import check, paths, secrets
from yoda_admin import config as cfgmod
from conftest import write


def _full(**dc):
    return cfgmod.with_defaults({
        "urls": {"portal": "yoda.test", "public": "public.yoda.test:8446",
                 "davrods_anonymous": "public.data.yoda.test"},
        "instance": {"datacite_prefix": "10.1234"},
        "publication": {"enabled": True, "public_host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKEY"},
        "datacite": dict({"username": "ABC.YODA"}, **dc)})


def _installed(root, *components):
    for c in components:
        write(os.path.join(str(root), "usr/share/yoda", c, "VERSION"), "2.1.4-1\n")


class Http:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers=None, verify=True):
        self.calls.append((url, headers or {}))
        for prefix, ans in self.answers.items():
            if url.startswith(prefix):
                return ans
        return 0, "no route"


def _ssh(rc, err=""):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, rc, "", err)
    run.calls = calls
    return run


def _by_name(results):
    return {c: (s, m) for c, s, m in results}


def test_off():
    assert check.publication_checks(cfgmod.with_defaults({}), Http({}), _ssh(0)) == [
        ("publication", "ok", "publication.enabled is false: nothing to check")]


def test_provider_all_good(root):
    _installed(root, "ruleset")
    secrets.set_value("datacite_password", "pw")
    http = Http({"https://api.datacite.org/clients/abc.yoda": (200, "{}"),
                 "https://public.yoda.test:8446/": (200, "<Identify>"),
                 "https://public.data.yoda.test/": (200, "")})
    run = _ssh(0)
    r = _by_name(check.publication_checks(_full(), http, run))
    assert r["publication.datacite"][0] == "ok"
    assert http.calls[0][1]["Authorization"] == "Basic QUJDLllPREE6cHc="      # ABC.YODA:pw
    assert r["publication.inbox"][0] == "ok"
    assert run.calls[0][-2:] == ["inbox@public.yoda.test", "true"]
    assert r["publication.public_url"][0] == "ok"
    assert r["publication.anonymous_webdav"][0] == "ok"
    assert "public.landing" not in r                 # not a public host


def test_provider_failures_say_what_to_fix(root):
    _installed(root, "ruleset")
    write(os.path.join(paths.SECRETS, "datacite_password"), "wrong\n", 0o600)
    http = Http({"https://api.datacite.org/": (401, "")})
    r = _by_name(check.publication_checks(_full(), http, _ssh(255, "Host key verification failed.")))
    assert r["publication.datacite"] == ("fail", "DataCite refused the credentials (datacite.username, secret datacite_password)")
    assert r["publication.inbox"][0] == "fail" and "Host key verification failed." in r["publication.inbox"][1]
    assert r["publication.public_url"][0] == "warn"


def test_mock_needs_no_password(root):
    _installed(root, "ruleset")
    http = Http({"http://datacite-mock:8080/": (200, "")})
    r = _by_name(check.publication_checks(_full(mode="mock"), http, _ssh(0)))
    assert r["publication.datacite"][0] == "ok"


def test_public_host(root):
    _installed(root, "public")
    os.makedirs(os.path.join(str(root), "var/www/landingpages"))
    http = Http({"http://127.0.0.1:8083/oai/": (200, "<OAI-PMH><Identify>"), "http://127.0.0.1:8083/": (200, "")})
    run = _ssh(0)
    r = _by_name(check.publication_checks(_full(), http, run))
    assert r["public.landing"][0] == "ok" and r["public.oai"][0] == "ok" and r["public.inbox_root"][0] == "ok"
    assert http.calls[0][1]["Host"] == "public.yoda.test:8446"
    assert "publication.inbox" not in r and run.calls == []        # no ruleset: no SSH, no DataCite
