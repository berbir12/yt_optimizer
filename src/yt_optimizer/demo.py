"""`yt-optimizer demo`: a guided tour of the real tools on a simulated channel."""

import sys
import tempfile
from pathlib import Path

from .changes import apply_change, rollback_change
from .demo_channel import LOW_CTR, SWIPED, open_demo_services
from .diagnose_video import diagnose_video
from .measure_change import measure_change
from .playbook import channel_playbook, pending_measurements
from .server import create_server
from .services import Services
from .videos import list_videos

NEW_TITLE = "What If a Volcano Erupted Under Your House?"


def _heading(number: int, text: str) -> None:
    print(f"\n{number}. {text}\n{'-' * (len(text) + 3)}")


def _title(services: Services) -> str:
    return services.youtube.video(LOW_CTR, "UC1")["snippet"]["title"]


def _tour(services: Services) -> None:
    print("This channel and all its numbers are SIMULATED. The code that analyses them is the real thing.")

    _heading(1, "list_videos: what is on the channel?")
    for video in list_videos(services.youtube, 6, 3)["videos"]:
        print(f"   {video['views']:>7,} views  {video['age_days']:>4.0f} days old  {video['title']}")

    _heading(2, "diagnose_video: what is wrong with a video?")
    for video_id in (LOW_CTR, SWIPED):
        result = diagnose_video(services, video_id, 10)
        print(f"   {result['video']['title']} ({result['video']['format']})")
        print(f"   -> {result['label']}, {result['confidence']['level']} confidence")
        print(f"      {result['summary']}")

    _heading(3, "apply_change: preview a fix (normally Claude writes it and you approve it)")
    arguments = (services, LOW_CTR, "title", NEW_TITLE, "A question makes people want the answer.")
    change = apply_change(*arguments, dry_run=True)["change"]
    print(f"   before: {change['before']}\n   after:  {change['after']}\n   live title is still: {_title(services)}")

    _heading(4, "apply it, then undo it with rollback_change")
    applied = apply_change(*arguments, dry_run=False, pattern="question title")
    print(f"   applied as experiment {applied['experiment_id']}. Live title: {_title(services)}")
    rollback_change(services, applied["experiment_id"], dry_run=False)
    print(f"   rolled back. Live title: {_title(services)}")

    _heading(5, "measure_change: did an earlier title change help?")
    for experiment in pending_measurements(services)["ready"]:
        result = measure_change(services, experiment["experiment_id"], 7)
        impressions = result["metrics"]["impressions"]
        print(f"   Experiment {experiment['experiment_id']}: {result['verdict']}. {result['explanation']}")
        print(f"   Impressions fell from {impressions['before']:,} to {impressions['after']:,}, but videos fade with age:")
        print(f"   compared with other videos at the same age, that is {impressions['change_beyond_expected']}.")

    _heading(6, "channel_playbook: what works on this channel?")
    print(channel_playbook(services, "markdown"))
    print("\nTo try it with Claude Code, see 'Try it without a channel' in the README.")


def run_demo(serve: bool) -> int:
    with tempfile.TemporaryDirectory(prefix="yt-optimizer-demo-", ignore_cleanup_errors=True) as folder:
        services = open_demo_services(Path(folder))
        if serve:
            create_server(lambda: services).run()
        else:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            _tour(services)
    return 0
