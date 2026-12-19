"""The simulated channel behind demo mode. Every number here is invented."""

import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .analytics import AnalyticsClient
from .diagnose_video import last_complete_day
from .fake_youtube import FakeYouTube
from .quota import QuotaTracker
from .reach import REPORT_TYPE, ReportingClient
from .services import Services
from .storage import Result, SqliteStorage
from .thumbnails import ThumbnailStore
from .youtube import YouTubeClient

REACH_DAYS = 62
EDITED_DAYS_AGO = 9  # before the last complete day, so a 7-day window has just filled up
JPEG = b"\xff\xd8\xffsimulated picture"

LOW_CTR, SLOW_START, EDITED, SWIPED = "demo-volcano", "demo-octopus", "demo-desert", "demo-short-moon"
# (id, title, age in days, CTR, share of viewers lost in the opening)
LONG = [
    ("demo-bridge", "Why Don't Bridges Fall Down?", 58, 0.061, 0.30),
    ("demo-sleep", "What Happens If You Never Sleep?", 55, 0.064, 0.28),
    ("demo-paper", "How Is Paper Made?", 52, 0.055, 0.32),
    ("demo-whale", "How Do Whales Hold Their Breath?", 49, 0.058, 0.31),
    ("demo-train", "Why Are Trains So Loud?", 46, 0.053, 0.30),
    (SLOW_START, "How Smart Is an Octopus?", 43, 0.060, 0.62),
    (EDITED, "Could You Survive a Night in the Desert?", 40, 0.032, 0.30),
    (LOW_CTR, "Volcano Facts and Information", 34, 0.024, 0.29),
    ("demo-clock", "Who Decided a Day Has 24 Hours?", 30, 0.057, 0.30),
]
SHORTS = [
    ("demo-short-cat", "Why cats fear cucumbers", 26, 0.52),
    ("demo-short-ice", "Ice that sinks", 23, 0.49),
    ("demo-short-bee", "A bee's whole life in 30 seconds", 20, 0.54),
    ("demo-short-ant", "Ants don't have traffic jams", 17, 0.50),
    (SWIPED, "Some information about the moon", 14, 0.27),
    ("demo-short-egg", "Can you unboil an egg?", 11, 0.51),
    ("demo-short-sky", "Why is the sky not violet?", 8, 0.53),
]


class SimulatedYouTube(FakeYouTube):
    """Adds up daily numbers for whatever period is asked for."""

    def _analytics(self, query: dict) -> dict:
        video_id = query.get("filters", "").removeprefix("video==")
        if query.get("dimensions") != "creatorContentType":
            return super()._analytics(query)
        days = [row for day, row in self.daily.get(video_id, {}).items() if query["startDate"] <= str(day) <= query["endDate"]]
        engaged = sum(views for views, _ in days)
        if not engaged:
            return {"rows": []}
        _, _, seconds, share = self.watch[video_id]
        views = round(engaged / self.stay_rates[video_id])
        return {"rows": [[self.content_types.get(video_id, "videoOnDemand"), views, engaged, seconds, share]]}


def _curve(opening_loss: float) -> list[list[float]]:
    return [[n / 100, 1 - opening_loss * min(n / 6, 1) - 0.0028 * max(n - 6, 0)] for n in range(1, 101)]


def build_demo_channel(last_day: date) -> SimulatedYouTube:
    rng = random.Random(7)
    fake = SimulatedYouTube()
    fake.channel_title = "Demo channel (simulated)"
    fake.stay_rates = {}
    reach: dict[date, list] = {last_day - timedelta(days=n): [] for n in range(REACH_DAYS)}

    def add(video_id: str, title: str, age: int, duration: int, stay: float, loss: float) -> date:
        published = last_day - timedelta(days=age)
        url = f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"
        fake.images[url] = JPEG
        fake.stay_rates[video_id] = stay
        fake.curves[video_id] = _curve(loss)
        watched = 100 * sum(share for _, share in fake.curves[video_id]) / 100
        fake.watch[video_id] = [0, 0, round(duration * watched / 100), round(watched, 1)]
        fake.daily[video_id] = {}
        fake.videos.append(
            {
                "id": video_id,
                "snippet": {
                    "title": title,
                    "description": "A short animated explainer.",
                    "tags": ["science", "animation"],
                    "categoryId": "27",
                    "channelId": "UC1",
                    "publishedAt": f"{published}T20:00:00Z",
                    "defaultLanguage": "en",
                    "defaultAudioLanguage": "en",
                    "thumbnails": {"maxres": {"url": url}},
                },
                "contentDetails": {"duration": f"PT{duration}S", "hasCustomThumbnail": True},
                "status": {"privacyStatus": "public"},
            }
        )
        return published

    for video_id, title, age, ctr, loss in LONG:
        published = add(video_id, title, age, 480, 0.93, loss)
        for n in range(age + 1):
            day = published + timedelta(days=n)
            edited = video_id == EDITED and n >= age - EDITED_DAYS_AGO
            rate = (0.058 if edited else ctr) * rng.gauss(1, 0.04)
            shown = round(24_000 / (n + 1) ** 0.85 * rng.gauss(1, 0.08))
            clicks = round(shown * rate)
            reach[day].append((video_id, shown, clicks / shown))
            fake.daily[video_id][day] = [round(clicks * 1.3), fake.watch[video_id][3]]
    for video_id, title, age, stay in SHORTS:
        published = add(video_id, title, age, 30, stay, 0.2)
        fake.content_types[video_id] = "shorts"
        for n, share in enumerate([0.45, 0.35, 0.12, 0.05, 0.03]):
            views = 1600 * share * rng.gauss(1, 0.1)
            fake.daily[video_id][published + timedelta(days=n)] = [round(views * stay), fake.watch[video_id][3]]

    for video in fake.videos:
        engaged = sum(views for views, _ in fake.daily[video["id"]].values())
        views = round(engaged / fake.stay_rates[video["id"]])
        video["statistics"] = {"viewCount": str(views), "likeCount": str(views // 30), "commentCount": str(views // 200)}
    fake.videos.sort(key=lambda video: video["snippet"]["publishedAt"], reverse=True)
    fake.jobs = [{"id": "job1", "reportTypeId": REPORT_TYPE, "createTime": f"{last_day}T00:00:00Z"}]
    for day, rows in reach.items():
        fake.add_reach_report(day, rows)
    return fake


def _add_history(storage: SqliteStorage, last_day: date) -> None:
    """Two finished title tests, and one that is ready to be measured."""
    storage.save_channel("UC1", "Demo channel (simulated)")

    def edit(video_id: str, old: str, new: str, day: date) -> int:
        snapshot = storage.add_snapshot(
            channel_id="UC1",
            video_id=video_id,
            title=old,
            description="",
            tags=[],
            thumbnail_url="",
            thumbnail_local_path="",
        )
        experiment_id = storage.add_experiment(
            channel_id="UC1",
            video_id=video_id,
            change_type="title",
            hypothesis="A question makes people want the answer.",
            old_snapshot_id=snapshot,
            new_value=new,
            pattern="question title",
        )
        storage.mark_applied(experiment_id, datetime(day.year, day.month, day.day, 20, tzinfo=UTC))
        return experiment_id

    for days_ago, old, new, ratio in [
        (95, "Bridge Engineering", "Why Don't Bridges Fall Down?", 1.52),
        (80, "Sleep Deprivation", "What Happens If You Never Sleep?", 1.71),
    ]:
        experiment_id = edit("demo-earlier", old, new, last_day - timedelta(days=days_ago))
        change = f"{(ratio - 1) * 100:+.0f}%"
        explanation = f"The CTR changed {change} compared with what was expected."
        measured_at = f"{last_day - timedelta(days=days_ago - 11)}T20:00:00+00:00"
        storage.save_result(
            Result(
                experiment_id, measured_at, 168, {}, {}, "improved", explanation, "ctr", ratio, ratio / 1.3, ratio * 1.3
            )
        )
    edit(EDITED, "Desert Survival", LONG[6][1], last_day - timedelta(days=EDITED_DAYS_AGO))


def open_demo_services(folder: Path) -> Services:
    """Everything lives in the given folder. The user's login and database are never opened."""
    last_day = last_complete_day()
    fake = build_demo_channel(last_day)
    storage = SqliteStorage(folder / "demo.db")
    _add_history(storage, last_day)
    return Services(
        storage=storage,
        youtube=YouTubeClient(QuotaTracker(storage), fake),
        analytics=AnalyticsClient(fake),
        reporting=ReportingClient(fake),
        thumbnails=ThumbnailStore(fake, folder / "thumbnails"),
    )
