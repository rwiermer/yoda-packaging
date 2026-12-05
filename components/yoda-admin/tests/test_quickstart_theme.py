import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def quickstart(tmp_path):
    source = Path(__file__).resolve().parents[3] / "deploy" / "quickstart" / "yoda"
    shutil.copy(source, tmp_path / "yoda")
    (tmp_path / "config" / "themes").mkdir(parents=True)
    (tmp_path / "config" / "yoda.yml").write_text(
        "urls:\n  portal: localhost\n  davrods: data.localhost\n"
        "  davrods_anonymous: public.localhost\n"
    )
    (tmp_path / "bundled" / "vu").mkdir(parents=True)
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / "vu").symlink_to(tmp_path / "bundled" / "vu")
    (tmp_path / "settings.json").write_text(json.dumps({"YODA_THEME": "uu", "banner": {"enabled": True}}))
    docker = tmp_path / "docker"
    docker.write_text("""#!/usr/bin/env python3
import json, os, pathlib, sys
r = pathlib.Path(os.environ["QS_TEST_ROOT"])
args = sys.argv[1:]
if args[:3] == ["compose", "ps", "-q"]:
    print("portal")
elif args[:3] == ["compose", "restart", "portal"]:
    settings = json.loads((r / "settings.json").read_text())
    (r / "restart-theme").write_text(settings["YODA_THEME"])
    link = r / "linked" / "vu"
    link.unlink(missing_ok=True)
    site = r / "config" / "themes" / "vu"
    link.symlink_to(site if site.is_dir() else r / "bundled" / "vu")
elif args[:4] == ["compose", "exec", "-T", "portal"]:
    cmd = args[4:]
    if cmd[0] == "test":
        sys.exit(0 if cmd[2] == "/usr/share/yoda/portal/themes/vu" else 1)
    if cmd[0] == "cat":
        print((r / "settings.json").read_text())
    elif "json.dump" in cmd[2]:
        p = r / "settings.json"
        data = json.loads(p.read_text())
        data["YODA_THEME"] = cmd[3]
        p.write_text(json.dumps(data))
else:
    sys.exit("unexpected docker command: " + repr(args))
""")
    docker.chmod(0o755)
    env = dict(os.environ, QS_TEST_ROOT=str(tmp_path), PATH=str(tmp_path) + os.pathsep + os.environ["PATH"])

    def run(*args):
        return subprocess.run([str(tmp_path / "yoda"), "theme", *args], cwd=tmp_path,
                              env=env, text=True, capture_output=True)

    return tmp_path, run


def test_use_refreshes_bundled_name_overrides_and_restores_bundled_theme(quickstart):
    root, run = quickstart
    (root / "config" / "themes" / "vu").mkdir()
    result = run("use", "vu")
    assert result.returncode == 0, result.stderr + result.stdout
    assert (root / "linked" / "vu").resolve() == root / "config" / "themes" / "vu"
    assert (root / "restart-theme").read_text() == "vu"
    assert json.loads((root / "settings.json").read_text())["banner"] == {"enabled": True}

    (root / "config" / "themes" / "vu").rmdir()
    result = run("use", "vu")
    assert result.returncode == 0, result.stderr + result.stdout
    assert (root / "linked" / "vu").resolve() == root / "bundled" / "vu"


def test_check_refuses_inactive_template_only_theme(quickstart):
    root, run = quickstart
    (root / "config" / "themes" / "site").mkdir()
    result = run("check", "site", "--users", "anonymous")
    assert result.returncode != 0
    assert "theme site is not active (active: uu)" in result.stdout
