"""Shared fixtures: every path yoda-admin touches is moved under a temporary root."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from yoda_admin import config as cfgmod  # noqa: E402
from yoda_admin import paths  # noqa: E402

RULESET_CONFIG_PY = '''
def _get_default_values():
    return {
        'environment': 'development',
        'resource_primary': [],
        'resource_replica': [],
        'resource_research': 'irodsResc',
        'resource_vault': 'irodsResc',
        'notifications_enabled': False,
        'enable_tokens': False,
        'token_database': None,
        'token_lifetime': 72,
        'smtp_server': '',
        'smtp_password': '',
        'text_file_extensions': [],
        'async_checksum_delay_time': 60,
    }
'''


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A fake filesystem root with an installed ruleset stub, and no inherited env or secrets."""
    r = str(tmp_path)
    monkeypatch.setattr(paths, "ROOT", r)
    for name in ("ETC", "SECRETS", "GENERATED", "RULESET_ROOT", "PORTAL_ROOT", "VAR",
                 "PORTAL_VAR", "RULESET_VAR"):
        monkeypatch.setattr(paths, name, r + _orig[name])
    monkeypatch.setattr(paths, "THEME_DIRS", [r + d for d in _orig["THEME_DIRS"]])
    monkeypatch.setattr(paths, "CONTENT_DIRS", [r + d for d in _orig["CONTENT_DIRS"]])
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    for k in list(os.environ):
        if k.startswith("YODA__"):
            monkeypatch.delenv(k)
    os.makedirs(os.path.join(paths.RULESET_ROOT, "util"))
    with open(os.path.join(paths.RULESET_ROOT, "util", "config.py"), "w") as fh:
        fh.write(RULESET_CONFIG_PY)
    os.makedirs(paths.ETC, exist_ok=True)
    return tmp_path


_orig = {
    "ETC": "/etc/yoda",
    "SECRETS": "/etc/yoda/secrets",
    "GENERATED": "/etc/yoda/generated",
    "RULESET_ROOT": "/usr/share/yoda/ruleset",
    "PORTAL_ROOT": "/usr/share/yoda/portal",
    "VAR": "/var/lib/yoda",
    "PORTAL_VAR": "/var/lib/yoda/portal",
    "RULESET_VAR": "/var/lib/yoda/ruleset",
    "THEME_DIRS": ["/usr/share/yoda/portal/themes", "/usr/share/yoda/themes", "/etc/yoda/themes"],
    "CONTENT_DIRS": ["/usr/share/yoda/content", "/etc/yoda/content"],
}


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w") as fh:
        fh.write(text)
    os.chmod(str(path), mode)


@pytest.fixture
def full():
    return cfgmod.with_defaults({})
