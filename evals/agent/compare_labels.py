"""Compare the judge's scores with your own labels, and say for which rules the judge can be trusted.

    uv run python evals/agent/compare_labels.py evals/agent/results/<time> path/to/judge-labels.json
"""

import json
import sys
from collections import Counter
from pathlib import Path

from export_labels import card_id, load_judged

MIN_LABELS = 10  # with fewer, one label more or less changes the picture
MIN_KAPPA = 0.6  # often called "substantial" agreement (Landis and Koch, 1977)

Pairs = list[tuple[str, str]]  # (person, judge) for one rule, one entry per answer


def kappa(pairs: Pairs) -> float | None:
    """Cohen's kappa: agreement beyond chance. 1 is perfect, 0 is what guessing would reach.

    None if both gave one and the same verdict every time: then chance alone explains everything.
    """
    total = len(pairs)
    person, judge = Counter(p for p, _ in pairs), Counter(j for _, j in pairs)
    by_chance = sum(person[verdict] * judge[verdict] for verdict in person) / total**2
    if by_chance == 1:
        return None
    agreed = sum(p == j for p, j in pairs) / total
    return (agreed - by_chance) / (1 - by_chance)


def advice(pairs: Pairs) -> str:
    if len(pairs) < MIN_LABELS:
        return f"Too few labels to say: {len(pairs)} of the {MIN_LABELS} needed."
    value = kappa(pairs)
    if value is None:
        return f"Unknown: you both always said '{pairs[0][0]}', so this does not show the judge can tell the difference."
    if value < MIN_KAPPA:
        return "**Do not trust the judge's scores on this rule yet.**"
    return "The judge's scores are usable."


def _cell(text: object) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def compare(runs: list[dict], labels: dict[str, dict]) -> str:
    """labels: card id -> {"verdicts": {criterion: verdict}, "note"}"""
    by_id = {card_id(run): run for run in runs}
    if unknown := set(labels) - set(by_id):
        raise ValueError(f"{len(unknown)} labels do not belong to this run. Did you choose the right results folder?")
    texts: dict[str, str] = {}
    pairs: dict[str, Pairs] = {}
    disagreements = []
    labelled = 0
    for identifier, run in by_id.items():
        person = labels.get(identifier, {})
        scores = run["judgement"]["scores"]
        given = {name: verdict for name, verdict in person.get("verdicts", {}).items() if verdict and name in scores}
        labelled += bool(given)
        for name, verdict in given.items():
            single = name.startswith("rule_")
            texts[name] = run["judgement"]["criteria"][name] if single else "Gave the expected answer"
            judged = scores[name]
            pairs.setdefault(name, []).append((verdict, judged["verdict"]))
            if verdict != judged["verdict"]:
                trajectory = run["trajectory"]
                disagreements.append(
                    f"- **{texts[name]}** {trajectory['scenario']}, {trajectory['model']}, run {trajectory['run']}: "
                    f"you said {verdict}, the judge said {judged['verdict']}.\n"
                    f"  - Judge: {_cell(judged['reason'])}"
                    + (f"\n  - Your note: {_cell(person['note'])}" if person.get("note") else "")
                )
    if not labelled:
        return "No answer has a label yet."

    lines = [
        "# Can the judge be trusted?",
        "",
        f"{labelled} answers labelled by a person.",
        "",
        "Kappa is the agreement beyond what chance would give: 1 is perfect, 0 is no better than guessing. It can be",
        "low although you mostly agree, if nearly every answer passes. Then look at the failures the judge found.",
        f"A rule counts as usable from {MIN_LABELS} labels and a kappa of {MIN_KAPPA}.",
        "",
        "| Rule | Agreement | Kappa | Your failures the judge also failed | Conclusion |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name in sorted(pairs):
        mine = pairs[name]
        agreed = sum(p == j for p, j in mine)
        value = kappa(mine)
        failures = [j for p, j in mine if p == "fail"]
        caught = f"{failures.count('fail')} of {len(failures)}" if failures else "you failed none"
        shown = "-" if value is None else f"{value:.2f}"
        share = f"{agreed} of {len(mine)} ({agreed / len(mine):.0%})"
        lines.append(f"| {_cell(texts[name])} | {share} | {shown} | {caught} | {advice(mine)} |")
    return "\n".join([*lines, "", "## Disagreements", "", *(disagreements or ["None."])])


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    labels = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    try:
        print(compare(load_judged(Path(sys.argv[1])), labels))
    except ValueError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
