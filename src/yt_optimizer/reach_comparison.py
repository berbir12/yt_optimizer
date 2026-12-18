"""Puts a video's impressions and CTR next to comparable numbers from its peers.

Impressions fall steeply with age, so they are only compared over the same days of life. The report
job has no history older than 30 days before its creation, so older videos often lack that. For those,
CTR alone is compared over recent calendar days, because it depends far less on age.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .storage import ReachRow

MIN_PEERS = 3
MIN_COMMON_DAYS = 3
MIN_IMPRESSIONS_FOR_CTR = 100
RECENT_DAYS = 28


@dataclass(frozen=True)
class Reach:
    impressions: int
    ctr: float | None  # 0 to 1


@dataclass(frozen=True)
class ReachComparison:
    basis: str  # same_age | recent_days | none
    description: str
    video: Reach | None = None
    peers: list[Reach] = field(default_factory=list)

    @property
    def peer_impressions(self) -> list[float]:
        return [peer.impressions for peer in self.peers] if self.basis == "same_age" else []

    @property
    def peer_ctrs(self) -> list[float]:
        return [p.ctr for p in self.peers if p.ctr is not None and p.impressions >= MIN_IMPRESSIONS_FOR_CTR]


class ReachHistory:
    def __init__(self, rows: list[ReachRow], covered_days: set[date]):
        self._covered = covered_days
        self._by_video: dict[str, dict[date, ReachRow]] = defaultdict(dict)
        for row in rows:
            self._by_video[row.video_id][row.day] = row
        # YouTube does not document whether CTR is 0-1 or 0-100. A fraction never exceeds 1, and
        # a channel whose every daily CTR is below 1 percent is not realistic.
        self._ctr_divisor = 100 if any(row.raw_ctr > 1 for row in rows) else 1

    def total(self, video_id: str, days: list[date]) -> Reach:
        rows = [self._by_video[video_id][day] for day in days if day in self._by_video[video_id]]
        impressions = sum(row.impressions for row in rows)
        clicks = sum(row.impressions * row.raw_ctr / self._ctr_divisor for row in rows)
        return Reach(impressions, clicks / impressions if impressions else None)

    def compare(self, video: tuple[str, date], peers: list[tuple[str, date]], window_days: int) -> ReachComparison:
        """video and peers are (video id, publish day)."""
        video_id, published = video
        ages = [age for age in range(window_days) if published + timedelta(days=age) in self._covered]
        same_age = None
        if len(ages) >= MIN_COMMON_DAYS:
            peer_days = [(peer, [day + timedelta(days=age) for age in ages]) for peer, day in peers]
            same_age = ReachComparison(
                "same_age",
                f"same {len(ages)} days of life, within the first {window_days} days after upload",
                self.total(video_id, [published + timedelta(days=age) for age in ages]),
                [self.total(peer, days) for peer, days in peer_days if self._covered.issuperset(days)],
            )
            if len(same_age.peers) >= MIN_PEERS:
                return same_age

        recent = sorted(self._covered)[-RECENT_DAYS:]
        comparison = ReachComparison(
            "recent_days",
            f"the latest {len(recent)} days with data (CTR only: impressions depend too much on age)",
            self.total(video_id, recent),
            [self.total(peer, recent) for peer, _ in peers],
        )
        if recent and len(comparison.peer_ctrs) >= MIN_PEERS:
            return comparison
        own = same_age or comparison
        return ReachComparison("none", "not enough past videos with impression data to compare", own.video)
