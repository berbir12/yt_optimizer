from datetime import date

import pytest

from yt_optimizer.connection_check import run_checks
from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.reach import sync_reach

JOB = {"id": "job1", "reportTypeId": "channel_reach_basic_a1", "createTime": "2026-12-18T00:00:00Z"}


def test_creates_job_once(services, fake_youtube):
    assert services.reporting.ensure_reach_job()[1] is True
    assert services.reporting.ensure_reach_job()[1] is False
    assert [job["reportTypeId"] for job in fake_youtube.jobs] == ["channel_reach_basic_a1"]


def test_does_not_create_job_when_channel_lacks_report_type(services, fake_youtube):
    fake_youtube.report_types = ["channel_basic_a3"]
    with pytest.raises(YtOptimizerError, match="does not offer"):
        services.reporting.ensure_reach_job()
    assert fake_youtube.jobs == []


def test_check_never_creates_a_job(services, fake_youtube, monkeypatch, capsys):
    monkeypatch.setattr(services.analytics, "check", lambda start, end: None)
    assert run_checks(services, create_reach_job=False) is False
    assert fake_youtube.jobs == []
    assert "Run `yt-optimizer auth`" in capsys.readouterr().out
    assert run_checks(services, create_reach_job=True) is True
    assert len(fake_youtube.jobs) == 1


def test_sync_stores_rows_and_downloads_each_report_once(services, fake_youtube, storage):
    fake_youtube.jobs = [JOB]
    fake_youtube.add_reach_report(date(2026, 12, 1), [("a", 100, 0.05), ("b", 10, 0)])
    fake_youtube.add_reach_report(date(2026, 12, 2), [])  # YouTube publishes header-only files
    assert sync_reach(services.reporting, storage, "UC1") is None
    assert set(storage.reach_reports("UC1")) == {date(2026, 12, 1), date(2026, 12, 2)}
    assert {(r.video_id, r.day, r.impressions, r.raw_ctr) for r in storage.reach_rows("UC1")} == {
        ("a", date(2026, 12, 1), 100, 0.05),
        ("b", date(2026, 12, 1), 10, 0.0),
    }
    assert storage.reach_rows("UC2") == []
    fake_youtube.files.clear()  # a second download would now fail
    sync_reach(services.reporting, storage, "UC1")


def test_correction_replaces_the_whole_day_whatever_the_list_order(services, fake_youtube, storage):
    fake_youtube.jobs = [JOB]
    day = date(2026, 12, 1)
    fake_youtube.add_reach_report(day, [("a", 100, 0.05), ("gone", 5, 0)])
    sync_reach(services.reporting, storage, "UC1")
    fake_youtube.add_reach_report(day, [("a", 120, 0.06)], "fixed", created="2026-12-19T00:00:00Z")
    fake_youtube.reports.reverse()
    sync_reach(services.reporting, storage, "UC1")
    assert [(r.video_id, r.impressions) for r in storage.reach_rows("UC1")] == [("a", 120)]


def test_sync_explains_missing_data(services, fake_youtube, storage):
    assert "Run `yt-optimizer auth`" in sync_reach(services.reporting, storage, "UC1")
    fake_youtube.jobs = [JOB]
    assert "first impressions report" in sync_reach(services.reporting, storage, "UC1")


def test_token_is_never_sent_to_another_host(services):
    with pytest.raises(YtOptimizerError, match="unexpected host"):
        services.reporting.download("https://evil.example/googleapis.com")
