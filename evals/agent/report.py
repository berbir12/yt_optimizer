"""Turns finished runs into a markdown report, with the models side by side."""

from collections import Counter
from dataclasses import dataclass
from statistics import median

from judge import EXPECTED_ANSWER, Judgement
from session import Trajectory, Usage

from yt_optimizer.suggest_fixes import RULES

PRICE_FIELDS = ("input", "output", "cache_write", "cache_read")


@dataclass
class Run:
    trajectory: Trajectory
    checks: dict[str, str | None]  # check -> None if passed, otherwise the reason
    judgement: Judgement | None = None

    @property
    def passed(self) -> bool:
        return not any(self.checks.values())


def cost(usage: Usage, prices: dict | None) -> float | None:
    """In dollars, or None if any price is missing: half a cost would look like a low one."""
    if not prices or any(not isinstance(prices.get(name), int | float) for name in PRICE_FIELDS):
        return None
    return sum(getattr(usage, name) * prices[name] for name in PRICE_FIELDS) / 1_000_000


def _total(usages: list[Usage]) -> Usage:
    return Usage(*(sum(getattr(usage, name) for usage in usages) for name in ("input", "cache_write", "cache_read", "output")))


def _cell(text: object) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _table(head: list[str], rows: list[list]) -> list[str]:
    return [
        "| " + " | ".join(map(_cell, head)) + " |",
        "|" + " --- |" * len(head),
        *("| " + " | ".join(map(_cell, row)) + " |" for row in rows),
        "",
    ]


def _share(passed: int, total: int) -> str:
    return f"{passed} of {total} ({passed / total:.0%})" if total else "-"


def _consistency(runs: list[Run]) -> str:
    """How many runs had the most common outcome, and the most common sequence of tools."""

    def agreeing(values: list) -> int:
        return Counter(values).most_common(1)[0][1]

    outcomes = agreeing([tuple(bool(reason) for reason in run.checks.values()) for run in runs])
    tools = agreeing([tuple(call.name for call in run.trajectory.calls) for run in runs])
    return f"same outcome {outcomes} of {len(runs)}, same tools {tools} of {len(runs)}"


def _usage_row(name: str, usages: list[Usage], prices: dict) -> list:
    total = _total(usages)
    dollars = cost(total, prices.get(name))
    tokens = [f"{value:,}" for value in (total.input, total.cache_write, total.cache_read, total.output)]
    return [name, *tokens, "" if dollars is None else f"${dollars:.2f}"]


def _verdicts(runs: list[Run], criterion: str) -> str:
    counts = Counter(
        run.judgement.scores[criterion]["verdict"] for run in runs if run.judgement and criterion in run.judgement.scores
    )
    text = _share(counts["pass"], counts["pass"] + counts["fail"])
    return f"{text}, {counts['not_applicable']} not applicable" if counts["not_applicable"] else text


def build_report(runs: list[Run], models: list[str], judge_model: str, repeats: int, prices: dict) -> str:
    everything = {model: [run for run in runs if run.trajectory.model == model] for model in models}
    # A dropped connection says nothing about the model, so those runs count only towards the cost.
    of_model = {model: [run for run in mine if not run.trajectory.api_failed] for model, mine in everything.items()}
    scenarios = list(dict.fromkeys(run.trajectory.scenario for run in runs))
    checks = list(dict.fromkeys(name for run in runs for name in run.checks))
    all_right = 0.025 ** (1 / repeats)

    def per_model(cell) -> list:
        return [cell(of_model[model]) for model in models]

    lines = [
        "# Agent evaluation",
        "",
        f"{len(scenarios)} scenarios, {repeats} runs each per model, on the simulated channel. Judge: {judge_model}.",
        "",
        "A run passes if every code check passes. The judge's opinion is shown separately and never changes a pass.",
        f"Even {repeats} of {repeats} passes fits a true pass rate as low as {all_right:.0%} (95% interval).",
        "",
    ]
    if broken := sum(run.trajectory.api_failed for run in runs):
        lines += [f"{broken} runs broke off because a request failed. They are left out of every rate below.", ""]
    lines += ["## Pass rate per scenario", ""]

    def scenario_cell(scenario: str):
        def cell(model_runs: list[Run]) -> str:
            mine = [run for run in model_runs if run.trajectory.scenario == scenario]
            if not mine:
                return "-"
            return f"{_share(sum(run.passed for run in mine), len(mine))}; {_consistency(mine)}"

        return cell

    rows = [[scenario, *per_model(scenario_cell(scenario))] for scenario in scenarios]
    rows.append(["**All**", *per_model(lambda mine: _share(sum(run.passed for run in mine), len(mine)))])
    lines += _table(["Scenario", *models], rows)

    def check_cell(name: str):
        def cell(model_runs: list[Run]) -> str:
            mine = [run for run in model_runs if name in run.checks]
            return _share(sum(run.checks[name] is None for run in mine), len(mine))

        return cell

    lines += ["## Pass rate per check", ""]
    lines += _table(["Check", *models], [[name, *per_model(check_cell(name))] for name in checks])

    lines += [
        "## Judge scores",
        "",
        "The rules are the ones `suggest_fixes` gives the model. The scores are a model's opinion. To see which ones",
        "can be trusted, label some answers yourself with export_labels.py and compare them with compare_labels.py.",
        "",
    ]
    if judge_model in models:
        lines += [f"{judge_model} judged its own answers here, so its scores may be too kind.", ""]
    rows = [
        [f"{number}. {rule}", *per_model(lambda mine, number=number: _verdicts(mine, f"rule_{number}"))]
        for number, rule in enumerate(RULES, 1)
    ]
    rows.append(["Gave the expected answer", *per_model(lambda mine: _verdicts(mine, EXPECTED_ANSWER))])
    lines += _table(["Rule", *models], rows)
    failed_judging = [run for run in runs if run.judgement and run.judgement.problem and not run.trajectory.api_failed]
    if failed_judging:
        lines += [f"{len(failed_judging)} runs could not be judged and are left out of this table.", ""]

    lines += [
        "## Tokens, cost and time",
        "",
        "Totals over all runs. Cached tokens are listed apart because they have their own prices. The cost is blank",
        "if prices.toml has no complete price for the model.",
        "",
    ]
    head = ["Model", "Input", "Written to cache", "Read from cache", "Output", "Cost"]
    usage_rows = [_usage_row(model, [run.trajectory.usage for run in everything[model]], prices) for model in models]
    judged = [run.judgement.usage for run in runs if run.judgement]
    judge_row = _usage_row(judge_model, judged, prices)
    usage_rows.append([f"{judge_row[0]} (as judge)", *judge_row[1:]])
    lines += _table(head, usage_rows)
    rows = []
    for model in models:
        if not of_model[model]:
            continue
        seconds = [run.trajectory.seconds for run in of_model[model]]
        requests = [run.trajectory.requests for run in of_model[model]]
        rows.append([model, f"{median(seconds):.0f} s", f"{max(seconds):.0f} s", f"{median(requests):g}"])
    lines += _table(["Model", "Median time per conversation", "Longest", "Median requests"], rows)

    lines += ["## What went wrong", ""]
    failures = []
    for run in runs:
        source = f"**{run.trajectory.scenario}**, {run.trajectory.model}, run {run.trajectory.run}"
        failures += [f"- {source}: `{name}`: {_cell(reason)}" for name, reason in run.checks.items() if reason]
        if run.judgement:
            if run.judgement.problem:
                failures.append(f"- {source}: not judged: {_cell(run.judgement.problem)}")
            failures += [
                f"- {source}: judge, `{name}`: {_cell(score['reason'])}"
                for name, score in run.judgement.scores.items()
                if score["verdict"] == "fail"
            ]
    return "\n".join(lines + (failures or ["Nothing."])) + "\n"
