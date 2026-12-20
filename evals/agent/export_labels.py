"""Write a sheet for judging a run's answers yourself, to find out whether the judge can be trusted.

The sheet shows neither the judge's scores nor the name of the model. Your labels are your own
opinion, so the sheet goes to a folder outside the repository.

    uv run python evals/agent/export_labels.py evals/agent/results/<time> path/to/private/folder
"""

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def card_id(run: dict) -> str:
    """Finds the run again later, without giving away the model to whoever is labelling."""
    trajectory = run["trajectory"]
    key = json.dumps([trajectory[name] for name in ("scenario", "model", "run", "replies")])
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def load_judged(folder: Path) -> list[dict]:
    """The runs of one evaluation that have judge scores. The others have nothing to compare with."""
    runs = json.loads((folder / "runs.json").read_text(encoding="utf-8"))
    return [run for run in runs if run["judgement"] and run["judgement"]["scores"]]


def label_cards(runs: list[dict], limit: int) -> list[dict]:
    """What the person labelling sees, in random order. Nothing from the judge except the criteria."""
    cards = []
    for run in runs:
        trajectory = run["trajectory"]
        turns = [
            {
                "user": question,
                "calls": [
                    {name: call[name] for name in ("name", "arguments", "result")}
                    for call in trajectory["calls"]
                    if call["turn"] == turn
                ],
                "reply": trajectory["replies"][turn],
            }
            for turn, question in enumerate(trajectory["asked"])
        ]
        criteria = run["judgement"]["criteria"]
        cards.append({"id": card_id(run), "scenario": trajectory["scenario"], "turns": turns, "criteria": criteria})
    random.Random(7).shuffle(cards)
    return cards[:limit]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path, help="results folder of an evaluation")
    parser.add_argument("folder", type=Path, help="private folder for the sheet")
    parser.add_argument("--limit", type=int, default=20, help="answers to label, chosen at random (default 20)")
    arguments = parser.parse_args()
    folder = arguments.folder.expanduser().resolve()
    if folder.is_relative_to(HERE.parents[1]):
        sys.exit("Choose a folder outside the repository: the labels are private.")
    runs = load_judged(arguments.run)
    if not runs:
        sys.exit("No answer in this run has judge scores, so there is nothing to compare your labels with.")
    cards = label_cards(runs, arguments.limit)
    folder.mkdir(parents=True, exist_ok=True)
    # "<" is escaped so that an answer cannot close the script tag.
    data = json.dumps(cards, ensure_ascii=False).replace("<", "\\u003c")
    page = (HERE / "label_sheet.html").read_text(encoding="utf-8").replace("__DATA__", data)
    (folder / "label_sheet.html").write_text(page, encoding="utf-8")
    print(f"{len(cards)} of {len(runs)} judged answers. Open {folder / 'label_sheet.html'} in your browser.")


if __name__ == "__main__":
    main()
