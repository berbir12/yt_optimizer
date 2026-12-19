"""Applying and rolling back changes against a fake that erases omitted fields, like YouTube."""

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from yt_optimizer.changes import apply_change, rollback_change
from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.quota import DAILY_UNITS

URL = "https://i.ytimg.com/vi/v1/maxresdefault.jpg"
OLD_IMAGE = b"\xff\xd8\xffold picture"
NEW_IMAGE = b"\x89PNG\r\n\x1a\nnew picture"


@pytest.fixture
def video(fake_youtube):
    published = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    item = {
        "id": "v1",
        "snippet": {
            "title": "Old title",
            "description": "Old description\n\nLinks",
            "tags": ["one", "two words"],
            "categoryId": "22",
            "channelId": "UC1",
            "publishedAt": published,
            "defaultLanguage": "de",
            "defaultAudioLanguage": "de",
            "thumbnails": {"default": {"url": "https://i.ytimg.com/small.jpg"}, "maxres": {"url": URL}},
        },
        "statistics": {"viewCount": "1000"},
        "contentDetails": {"duration": "PT10M", "hasCustomThumbnail": True},
        "status": {"privacyStatus": "public"},
    }
    fake_youtube.videos = [item]
    fake_youtube.images[URL] = OLD_IMAGE
    fake_youtube.uploaded["v1"] = OLD_IMAGE
    fake_youtube.watch["v1"] = [1000, 900, 300, 50.0]
    return item


@pytest.fixture
def new_image(tmp_path):
    path = tmp_path / "new.png"
    path.write_bytes(NEW_IMAGE)
    return str(path)


def apply(services, change_type, value, dry_run=False):
    return apply_change(services, "v1", change_type, value, "Questions get more clicks here.", dry_run)


CHAPTERS = "0:00 Intro\n1:00 Middle\n2:00 End"
TEXT_CHANGES = [("title", "New title"), ("description", "New"), ("tags", "three, four five"), ("chapters", CHAPTERS)]


@pytest.mark.parametrize(("change_type", "value"), TEXT_CHANGES)
def test_dry_run_changes_nothing(services, storage, fake_youtube, video, change_type, value):
    before = copy.deepcopy(video)
    result = apply(services, change_type, value, dry_run=True)
    assert result["applied"] is False
    assert result["change"]
    assert video == before
    assert storage.experiments("UC1") == []
    assert services.youtube.quota.summary()["estimated_units_used_today"] == 2


@pytest.mark.parametrize(("change_type", "value"), TEXT_CHANGES)
def test_apply_roll_back_and_reapply(services, storage, video, change_type, value):
    original = copy.deepcopy(video["snippet"])
    field = "description" if change_type == "chapters" else change_type

    first = apply(services, change_type, value)
    changed = copy.deepcopy(video["snippet"])
    assert changed[field] != original[field]
    assert {**changed, field: None} == {**original, field: None}  # nothing else was touched

    preview = rollback_change(services, first["experiment_id"], dry_run=True)
    assert preview["rolled_back"] is False
    assert preview["warnings"] == []
    assert video["snippet"] == changed

    assert rollback_change(services, first["experiment_id"], dry_run=False)["rolled_back"] is True
    assert video["snippet"] == original

    second = apply(services, change_type, value)
    assert video["snippet"] == changed
    rollback_change(services, second["experiment_id"], dry_run=False)
    assert video["snippet"] == original
    assert [e.status for e in storage.experiments("UC1")] == ["rolled_back", "rolled_back"]


def test_thumbnail_survives_stale_image_server_and_lost_source_file(services, fake_youtube, video, new_image):
    first = apply(services, "thumbnail", new_image)
    assert NEW_IMAGE in fake_youtube.uploaded["v1"]
    Path(new_image).unlink()
    rollback_change(services, first["experiment_id"], dry_run=False)
    assert OLD_IMAGE in fake_youtube.uploaded["v1"]

    # Now the image server catches up with the first change, long after it was undone.
    fake_youtube.images[URL] = NEW_IMAGE
    Path(new_image).write_bytes(NEW_IMAGE)
    second = apply(services, "thumbnail", new_image)
    rollback_change(services, second["experiment_id"], dry_run=False)
    assert OLD_IMAGE in fake_youtube.uploaded["v1"]


def test_rollback_keeps_later_edits_to_other_fields(services, video):
    experiment = apply(services, "title", "New title")["experiment_id"]
    video["snippet"]["description"] = "Edited later in Studio"
    rollback_change(services, experiment, dry_run=False)
    assert video["snippet"]["title"] == "Old title"
    assert video["snippet"]["description"] == "Edited later in Studio"


def test_rollback_warns_before_discarding_a_newer_value(services, video):
    experiment = apply(services, "title", "New title")["experiment_id"]
    video["snippet"]["title"] = "Even newer"
    result = rollback_change(services, experiment, dry_run=True)
    assert any("newer version" in warning for warning in result["warnings"])
    assert result["change"]["before"] == "Even newer"


def test_rollback_when_already_restored_by_hand(services, storage, video):
    experiment = apply(services, "title", "New title")["experiment_id"]
    video["snippet"]["title"] = "Old title"
    used = services.youtube.quota.summary()["estimated_units_used_today"]
    assert rollback_change(services, experiment, dry_run=False)["rolled_back"] is True
    assert services.youtube.quota.summary()["estimated_units_used_today"] == used + 2  # no write
    assert storage.experiments("UC1")[0].status == "rolled_back"


def test_no_snapshot_no_write(services, storage, fake_youtube, video):
    fake_youtube.images.clear()
    with pytest.raises(YtOptimizerError, match="nothing was changed"):
        apply(services, "title", "New title")
    assert video["snippet"]["title"] == "Old title"
    assert storage.experiments("UC1") == []


def test_refuses_to_exceed_the_daily_quota(services, fake_youtube, video):
    services.youtube.quota.charge(DAILY_UNITS - 40)
    with pytest.raises(YtOptimizerError, match="midnight Pacific"):
        apply(services, "title", "New title")
    assert video["snippet"]["title"] == "Old title"


def test_failed_write_is_not_recorded_as_applied_but_can_be_rolled_back(services, storage, fake_youtube, video):
    fake_youtube.write_error = (403, "forbidden")
    with pytest.raises(YtOptimizerError, match="rollback_change"):
        apply(services, "title", "New title")
    experiment = storage.experiments("UC1")[0]
    assert experiment.status == "planned"
    fake_youtube.write_error = None
    video["snippet"]["title"] = "New title"  # the write went through after all
    rollback_change(services, experiment.id, dry_run=False)
    assert video["snippet"]["title"] == "Old title"


def test_warns_about_shorts_overlap_and_missing_language(services, fake_youtube, video):
    video["contentDetails"]["duration"] = "PT30S"
    fake_youtube.content_types["v1"] = "shorts"
    apply(services, "title", "New title")
    del video["snippet"]["defaultLanguage"], video["snippet"]["defaultAudioLanguage"]
    warnings = " ".join(apply(services, "title", "Another", dry_run=True)["warnings"])
    assert "next upload" in warnings
    assert "unmeasured experiments: [1]" in warnings
    assert "en-US" in warnings


def test_rejects_useless_or_unsafe_input(services, video, tmp_path):
    text = tmp_path / "secret.png"
    text.write_text("not an image")
    for change_type, value, message in [
        ("title", "Old title", "already has"),
        ("thumbnail", str(text), "JPEG or PNG"),
        ("thumbnail", "relative.png", "full path"),
    ]:
        with pytest.raises(YtOptimizerError, match=message):
            apply(services, change_type, value)
    with pytest.raises(YtOptimizerError, match="hypothesis"):
        apply_change(services, "v1", "title", "New", "  ", False)
    with pytest.raises(YtOptimizerError, match="no experiment 99"):
        rollback_change(services, 99, dry_run=True)


def test_baseline_is_recorded(services, storage, video):
    apply(services, "title", "New title")
    baseline = storage.experiments("UC1")[0].baseline_metrics
    assert baseline["watch"]["views"] == 1000
    start, end = (datetime.fromisoformat(baseline[key]) for key in ("start", "end"))
    assert (end - start).days == 6
