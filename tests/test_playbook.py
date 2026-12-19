import sqlite3

from yt_optimizer.playbook import build_playbook, channel_playbook
from yt_optimizer.storage import MIGRATIONS, Result, SqliteStorage


def add(storage, change_type, ratio, verdict, pattern=None, metric="ctr", value="New title"):
    storage.save_channel("UC1", "Test Channel")
    number = storage.add_experiment(
        channel_id="UC1", video_id="v", change_type=change_type, hypothesis="h", new_value=value, pattern=pattern
    )
    storage.mark_applied(number)
    if verdict:
        storage.save_result(Result(number, "2026-12-19", 168, {}, {}, verdict, "why", metric, ratio, ratio, ratio))
    return number


def test_patterns_need_three_experiments(storage):
    add(storage, "title", 1.4, "improved", "question title")
    add(storage, "title", 1.35, "improved", "question title")
    assert build_playbook(storage, "UC1")["title"]["patterns"] == []
    add(storage, "title", 1.45, "improved", "question title")
    add(storage, "title", 0.8, "worse", "shorter title")
    patterns = {p["pattern"]: p for p in build_playbook(storage, "UC1")["title"]["patterns"]}
    assert set(patterns) == {"(all)", "question title"}
    assert patterns["question title"]["average_effect"] == "+40%"
    assert patterns["question title"]["conclusion"].startswith("This works here")
    assert patterns["(all)"]["conclusion"].startswith("No clear pattern yet")


def test_different_metrics_are_never_averaged(storage):
    for metric in ("stay_rate", "stay_rate", "engaged_views"):
        add(storage, "next_upload", 1.5, "improved", "punchline first", metric)
    assert build_playbook(storage, "UC1")["next_upload"]["patterns"] == []


def test_unusable_results_are_counted_but_not_averaged(storage):
    for _ in range(3):
        add(storage, "title", None, "inconclusive", "question title")
    pattern = build_playbook(storage, "UC1")["title"]["patterns"][0]
    assert (pattern["inconclusive"], pattern["average_effect"]) == (3, None)
    assert "0 of the 3 needed" in pattern["conclusion"]


def test_markdown(services, storage):
    assert "No experiments yet" in channel_playbook(services, "markdown")
    add(storage, "title", 1.4, "improved", value="A | B\n# not a heading")
    storage.mark_rolled_back(add(storage, "tags", None, None))
    text = channel_playbook(services, "markdown")
    assert "**2 experiments, 1 measured:** ✅ 1 improved" in text
    assert "A \\| B # not a heading" in text
    assert "↩️ rolled back" in text
    assert "\n# not" not in text


def test_failed_edits_and_other_channels_are_left_out(storage):
    storage.save_channel("UC1", "Test Channel")
    storage.add_experiment(channel_id="UC1", video_id="v", change_type="title", hypothesis="h", new_value="x")
    assert build_playbook(storage, "UC1") == {}
    add(storage, "title", 1.4, "improved")
    assert build_playbook(storage, "UC2") == {}


def test_upgrade_keeps_existing_experiments(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(
        "".join(MIGRATIONS[:3])
        + "PRAGMA user_version = 3; INSERT INTO channels VALUES ('UC1', 'T', 'now');"
        + "INSERT INTO snapshots VALUES (1, 'UC1', 'v', 'now', 'Old', '', '[]', '', '');"
        + "INSERT INTO experiments VALUES (7, 'UC1', 'v', 'title', 'h', 1, 'New', 'then', '{}', 'applied', NULL);"
    )
    db.close()
    experiment = SqliteStorage(path).experiment("UC1", 7)
    assert (experiment.new_value, experiment.status, experiment.old_snapshot_id) == ("New", "applied", 1)
