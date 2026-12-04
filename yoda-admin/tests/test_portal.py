from yoda_admin import config as cfgmod
from yoda_admin import portal


def test_development_reloads_on_changes_and_uses_the_debug_wsgi(root):
    cmd = portal.command(cfgmod.with_defaults({"environment": "development"}))
    assert "--reload-on-changes" in cmd
    assert cmd[2].endswith("/yoda_debug.wsgi")


def test_production_does_not_reload(root):
    cmd = portal.command(cfgmod.with_defaults({}))
    assert "--reload-on-changes" not in cmd
    assert cmd[2].endswith("/yoda.wsgi")
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
