"""Compare diagnose_video with the labels a person gave.

Runs the current rules on the saved numbers, so it can be repeated after changing a rule.

    uv run python evals/score.py path/to/private/folder path/to/labels.json
"""

import json
import sys
from collections import Counter
from pathlib import Path

from make_sheet import peers_of

from yt_optimizer.analytics import WatchStats
from yt_optimizer.diagnosis import VideoData, diagnose
from yt_optimizer.reach_comparison import ReachComparison


def _data(row: dict) -> VideoData:
    return VideoData(row["duration"], WatchStats(**row["watch"]), [tuple(point) for point in row["curve"]])


def diagnoses(rows: list[dict]) -> dict[str, dict]:
    unused = ReachComparison("none", "not used for Shorts")
    return {
        row["id"]: diagnose(_data(row), [_data(peer) for peer in peers_of(row, rows)], unused, is_short=True)
        for row in rows
    }


def report(rows: list[dict], labels: dict[str, dict]) -> str:
    """labels: video id -> {"label", "also" (a second problem, or ""), "note"}"""
    results = diagnoses(rows)
    labelled = [row for row in rows if labels.get(row["id"], {}).get("label")]
    if not labelled:
        return "No video has a label yet."
    pairs = [(labels[row["id"]], results[row["id"]]) for row in labelled]
    total = len(pairs)
    exact = sum(person["label"] == tool["label"] for person, tool in pairs)
    near = sum(
        bool(
            {person["label"], person.get("also")}
            & {tool["label"], *(finding["label"] for finding in tool["findings"])}
        )
        for person, tool in pairs
    )
    common, count = Counter(person["label"] for person, _ in pairs).most_common(1)[0]
    lines = [
        f"{total} videos labelled.",
        f"Same main diagnosis: {exact} of {total}.",
        f"At least one problem in common: {near} of {total}.",
        f"For comparison, always answering '{common}' would match {count} of {total}.",
        "",
        "| Person \\ Tool | " + " | ".join(tools := sorted({tool["label"] for _, tool in pairs})) + " |",
        "| --- |" + " --- |" * len(tools),
    ]
    table = Counter((person["label"], tool["label"]) for person, tool in pairs)
    for person_label in sorted({person["label"] for person, _ in pairs}):
        lines.append(f"| {person_label} | " + " | ".join(str(table[person_label, t]) for t in tools) + " |")
    lines += ["", "Disagreements:"]
    for row, (person, tool) in zip(labelled, pairs, strict=True):
        if person["label"] != tool["label"]:
            lines.append(f"- {row['title']} ({row['id']}): person {person['label']}, tool {tool['label']}.")
            lines.append(f"  Tool: {tool['summary']}")
            if person.get("note"):
                lines.append(f"  Person: {person['note']}")
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = json.loads((Path(sys.argv[1]) / "frozen_data.json").read_text(encoding="utf-8"))
    print(report(rows, json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
