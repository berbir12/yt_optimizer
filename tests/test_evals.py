"""The labelling sheet must not give away the tool's answer, and scoring must count correctly."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))

from make_sheet import sheet_data
from score import diagnoses, report


def short(number: int, engaged: int = 600) -> dict:
    curve = [[point / 100, 1.3 - point / 100] for point in range(1, 101)]
    watch = {"views": 1000, "engaged_views": engaged, "average_view_seconds": 20, "average_view_percentage": 70.0}
    return {
        "id": f"v{number}",
        "title": f"Short {number}",
        "published": f"2026-12-{20 - number:02}",
        "duration": 30,
        "watch": {**watch, "content_type": "shorts"},
        "curve": curve,
    }


ROWS = [short(0, engaged=200), *(short(number) for number in range(1, 6))]


def test_sheet_does_not_contain_the_diagnosis():
    assert diagnoses(ROWS)["v0"]["label"] == "low_stay_rate"
    cards = sheet_data(ROWS)
    assert {card["id"] for card in cards} == {row["id"] for row in ROWS}
    assert "low_" not in json.dumps(cards)
    assert "healthy" not in json.dumps(cards)
    card = next(card for card in cards if card["id"] == "v0")
    assert (card["numbers"]["stay_rate"], card["typical"]["stay_rate"]) == (20, 60)


def test_report_counts_agreement_and_shows_disagreements():
    labels = {
        "v0": {"label": "low_views", "also": "low_stay_rate", "note": "Weak topic"},
        "v1": {"label": "healthy", "also": "", "note": ""},
        "v2": {"label": "", "also": "", "note": "skipped"},
    }
    text = report(ROWS, labels)
    assert "Same main diagnosis: 1 of 2." in text
    assert "At least one problem in common: 2 of 2." in text
    assert "Short 0 (v0): person low_views, tool low_stay_rate" in text
    assert "Weak topic" in text
    assert "Short 2" not in text
