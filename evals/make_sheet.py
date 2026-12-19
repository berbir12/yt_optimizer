"""Write a labelling sheet for judging diagnose_video: your Shorts and their numbers, without its answers.

Reads from YouTube and changes nothing. The output contains private analytics, so it goes to a
folder outside the repository.

    uv run python evals/make_sheet.py path/to/private/folder
"""

import json
import random
import sys
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from statistics import median

from yt_optimizer.diagnose_video import (
    SHORT_MAX_SECONDS,
    SHORTS_WINDOW_DAYS,
    duration_of,
    last_complete_day,
    load,
    publish_day,
)
from yt_optimizer.services import Services, open_local_services

PEERS = 10  # the default of diagnose_video
MAX_VIDEOS = 40
TEMPLATE = Path(__file__).with_name("sheet.html")


def collect(services: Services) -> list[dict]:
    """Every public Short with a complete window, newest first."""
    uploads = services.youtube.my_channel()["contentDetails"]["relatedPlaylists"]["uploads"]
    newest = last_complete_day() - timedelta(days=SHORTS_WINDOW_DAYS - 1)
    videos = [
        video
        for page in services.youtube.upload_pages(uploads)
        for video in page
        if video["status"]["privacyStatus"] == "public"
        and 0 < duration_of(video) <= SHORT_MAX_SECONDS
        and publish_day(video) <= newest
    ]
    rows = []
    for video in sorted(videos, key=publish_day, reverse=True)[:MAX_VIDEOS]:
        data = load(services, video, SHORTS_WINDOW_DAYS)
        if data.watch and data.watch.content_type == "shorts":
            rows.append(
                {
                    "id": video["id"],
                    "title": video["snippet"]["title"],
                    "published": publish_day(video).isoformat(),
                    "duration": data.duration,
                    "watch": asdict(data.watch),
                    "curve": data.curve,
                }
            )
    return rows


def peers_of(row: dict, rows: list[dict]) -> list[dict]:
    """The videos diagnose_video would compare this one with."""
    return [other for other in rows if other["id"] != row["id"]][:PEERS]


def _numbers(row: dict) -> dict:
    watch = row["watch"]
    return {
        "stay_rate": 100 * watch["engaged_views"] / watch["views"] if watch["views"] else 0,
        "watched": watch["average_view_percentage"],
        "engaged_views": watch["engaged_views"],
        "views": watch["views"],
    }


def sheet_data(rows: list[dict]) -> list[dict]:
    """What the person labelling sees. The tool's own diagnosis must never be in here."""
    cards = []
    for row in rows:
        peers = peers_of(row, rows)
        numbers = _numbers(row)
        typical = {name: median(_numbers(peer)[name] for peer in peers) for name in numbers}
        curves = [[share for _, share in peer["curve"]] for peer in peers if peer["curve"]]
        cards.append(
            {
                **{key: row[key] for key in ("id", "title", "published", "duration")},
                "numbers": numbers,
                "typical": typical,
                "curve": [share for _, share in row["curve"]],
                "typical_curve": [median(points) for points in zip(*curves, strict=False)],
            }
        )
    random.Random(7).shuffle(cards)  # so that neighbours in time are not judged together
    return cards


def main() -> None:
    folder = Path(sys.argv[1]).expanduser().resolve()
    if folder.is_relative_to(Path(__file__).resolve().parents[1]):
        sys.exit("Choose a folder outside the repository: these are private numbers.")
    folder.mkdir(parents=True, exist_ok=True)
    rows = collect(open_local_services())
    if len(rows) < 4:
        sys.exit("At least 4 Shorts older than a week are needed, to have something to compare with.")
    (folder / "frozen_data.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    # "<" is escaped so that a title cannot close the script tag.
    data = json.dumps(sheet_data(rows), ensure_ascii=False).replace("<", "\\u003c")
    page = TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
    (folder / "sheet.html").write_text(page, encoding="utf-8")
    print(f"{len(rows)} videos. Open {folder / 'sheet.html'} in your browser.")


if __name__ == "__main__":
    main()
