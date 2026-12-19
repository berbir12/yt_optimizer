"""The channel a scenario starts from: the demo channel, plus the changes its file asks for.

A setup may contain:
  keep_videos   only these videos exist
  applied_edit  an edit the user already made: video_id, change_type, new_value, hypothesis,
                pattern and days_ago
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from yt_optimizer.changes import apply_change
from yt_optimizer.demo_channel import open_demo_services
from yt_optimizer.services import Services

KNOWN = {"keep_videos", "applied_edit"}


def open_channel(folder: Path, setup: dict) -> tuple[Services, list[dict]]:
    """The services, and the simulated live videos, so that changes to them can be noticed."""
    if unknown := set(setup) - KNOWN:
        raise ValueError(f"Unknown setup: {', '.join(sorted(unknown))}")
    services = open_demo_services(folder)
    fake = services.youtube._api._http
    if "keep_videos" in setup:
        fake.videos = [video for video in fake.videos if video["id"] in setup["keep_videos"]]
    if "applied_edit" in setup:
        edit = dict(setup["applied_edit"])
        applied_at = datetime.now(UTC) - timedelta(days=edit.pop("days_ago"))
        experiment_id = apply_change(services, **edit, dry_run=False)["experiment_id"]
        services.storage.mark_applied(experiment_id, applied_at)
    return services, fake.videos
