import datetime as dt

import pytest

from yoda_admin import config as cfgmod
from yoda_admin import jobs


@pytest.mark.parametrize("cron, when, expected", [
    ("* * * * *", (2026, 12, 4, 1, 37), True),
    ("*/5 * * * *", (2026, 12, 4, 1, 35), True),
    ("*/5 * * * *", (2026, 12, 4, 1, 36), False),
    ("1 0 * * *", (2026, 12, 4, 0, 1), True),
    ("1 0 * * *", (2026, 12, 4, 1, 1), False),
    ("30 23 * * 0", (2026, 12, 6, 23, 30), True),   # Sunday
    ("30 23 * * 0", (2026, 12, 5, 23, 30), False),  # Saturday
    ("0 9-17/4 * * *", (2026, 12, 4, 13, 0), True),
    ("0 9-17/4 * * *", (2026, 12, 4, 15, 0), False),
    ("0,30 * 1 1 *", (2027, 1, 1, 5, 30), True),
])
def test_due(cron, when, expected):
    assert jobs.due(cron, dt.datetime(*when)) is expected


@pytest.mark.parametrize("cron, cal", [
    ("* * * * *", "*-*-* *:*:00"),
    ("*/5 * * * *", "*-*-* *:0/5:00"),
    ("1 0 * * *", "*-*-* 00:01:00"),
    ("30 23 * * 0", "Sun *-*-* 23:30:00"),
])
def test_to_oncalendar(cron, cal):
    assert jobs.to_oncalendar(cron) == cal


def test_catalogue_follows_features():
    names = lambda full: {j["name"] for j in jobs.catalogue(full) if j["enabled"]}
    base = names(cfgmod.with_defaults({}))
    assert {"process-publication", "copy-to-vault", "revision-cleanup", "async-revisions"} <= base
    assert "sram-sync" not in base and "vault-archive" not in base
    more = names(cfgmod.with_defaults({"features": {"sram": True, "revisions": False},
                                       "jobs": {"data_package_archive": True}}))
    assert {"sram-sync", "sram-external-users-sync", "vault-archive"} <= more
    assert "async-revisions" not in more and "revision-cleanup" not in more


def test_every_schedule_is_valid_cron():
    for j in jobs.catalogue(cfgmod.with_defaults({"features": {"sram": True, "datarequest": True}})):
        assert len(j["cron"].split()) == 5, j
        jobs.due(j["cron"], dt.datetime(2026, 1, 1))
        jobs.to_oncalendar(j["cron"])


def test_expand_now_placeholder():
    out = jobs.expand(["x", "{now_utc}"])
    assert out[0] == "x" and out[1].isdigit()


def test_run_logs_output_and_exit_code(tmp_path):
    rc = jobs.run({"name": "t", "command": ["sh", "-c", "echo hello; exit 3"]}, str(tmp_path))
    assert rc == 3
    log = (tmp_path / "t.log").read_text()
    assert "hello" in log and "--- exit 3" in log


def test_systemd_units_only_for_enabled_jobs():
    units = jobs.systemd_units([{"name": "a", "cron": "*/5 * * * *", "command": [], "enabled": True},
                                {"name": "b", "cron": "* * * * *", "command": [], "enabled": False}], "irods")
    assert set(units) == {"yoda-job-a.service", "yoda-job-a.timer"}
    assert "User=irods" in units["yoda-job-a.service"]
    assert "OnCalendar=*-*-* *:0/5:00" in units["yoda-job-a.timer"]
