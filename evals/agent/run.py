"""Evaluate how models use the server: which tools they pick, what they suggest, whether they ask first.

This calls paid models, so it only runs when you start it. It uses the simulated channel, never yours.

    uv run --group evals python evals/agent/run.py --models A B --judge C --repeats 3
"""

import argparse
import asyncio
import json
import sys
import tomllib
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from checks import run_checks
from judge import Judgement, judge
from report import Run, build_report
from session import run_session

HERE = Path(__file__).resolve().parent
PARALLEL = 4  # conversations at the same time, to stay clear of rate limits


def load_scenarios(only: list[str] | None = None) -> list[dict]:
    """Every scenario file, or those whose file name starts with one of the given texts."""
    files = sorted((HERE / "scenarios").glob("*.json"))
    chosen = [path for path in files if not only or path.name.startswith(tuple(only))]
    return [json.loads(path.read_text(encoding="utf-8")) for path in chosen]


async def run_one(model: Any, name: str, judge_name: str, scenario: dict, number: int, api_error: type[Exception]) -> Run:
    trajectory = await run_session(model, name, scenario, number, api_error)
    run = Run(trajectory, run_checks(trajectory, scenario))
    try:
        run.judgement = await judge(model, judge_name, trajectory, scenario)
    except api_error as error:
        run.judgement = Judgement(problem=f"API error: {error}")
    return run


async def run_all(
    model: Any, models: list[str], judge_name: str, scenarios: list[dict], repeats: int, api_error: type[Exception]
) -> list[Run]:
    slots = asyncio.Semaphore(PARALLEL)
    jobs = [(name, scenario, n) for name in models for scenario in scenarios for n in range(1, repeats + 1)]
    done = 0

    async def job(name: str, scenario: dict, number: int) -> Run:
        nonlocal done
        async with slots:
            run = await run_one(model, name, judge_name, scenario, number, api_error)
        done += 1
        print(f"{done}/{len(jobs)} {'API ERROR' if run.trajectory.api_failed else 'passed' if run.passed else 'FAILED'}: {scenario['name']}, {name}, run {number}")
        return run

    return list(await asyncio.gather(*(job(*arguments) for arguments in jobs)))


def save(folder: Path, runs: list[Run], report: str) -> None:
    folder.mkdir(parents=True)
    details = [
        {"trajectory": asdict(run.trajectory), "checks": run.checks, "judgement": run.judgement and asdict(run.judgement)}
        for run in runs
    ]
    (folder / "runs.json").write_text(json.dumps(details, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "report.md").write_text(report, encoding="utf-8")


async def _main(arguments: argparse.Namespace, scenarios: list[dict], prices: dict) -> tuple[list[Run], str]:
    import anthropic  # only here, so that the tests run without it

    async with anthropic.AsyncAnthropic() as model:
        try:
            for name in {*arguments.models, arguments.judge}:  # free, and catches typos before anything is paid for
                await model.models.retrieve(name)
        except anthropic.NotFoundError:
            sys.exit(f"There is no model called '{name}'.")
        except (anthropic.AnthropicError, TypeError) as error:  # TypeError: no login was found
            sys.exit(f"Could not reach the Anthropic API. Are you logged in, or is ANTHROPIC_API_KEY set?\n{error}")
        runs = await run_all(
            model, arguments.models, arguments.judge, scenarios, arguments.repeats, anthropic.APIError
        )
    return runs, build_report(runs, arguments.models, arguments.judge, arguments.repeats, prices)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", nargs="+", required=True, help="models to evaluate")
    parser.add_argument("--judge", required=True, help="model that scores the answers")
    parser.add_argument("--repeats", type=int, default=3, help="runs per scenario and model (default 3)")
    parser.add_argument("--scenarios", nargs="+", metavar="START", help="only files starting with this, such as 1 or 4")
    parser.add_argument("--out", type=Path, help="new folder for the results (default: evals/agent/results/<time>)")
    arguments = parser.parse_args()
    arguments.models = list(dict.fromkeys(arguments.models))
    if arguments.repeats < 1:
        parser.error("--repeats must be at least 1")
    scenarios = load_scenarios(arguments.scenarios)
    if not scenarios:
        parser.error("no scenario file starts with that")
    folder = arguments.out or HERE / "results" / f"{datetime.now():%Y-%m-%d_%H%M%S}"
    if folder.exists():
        parser.error(f"{folder} already exists")
    prices = tomllib.loads((HERE / "prices.toml").read_text(encoding="utf-8"))

    sys.stdout.reconfigure(encoding="utf-8")
    count = len(arguments.models) * len(scenarios) * arguments.repeats
    print(f"{count} conversations. This uses your Anthropic account.")
    runs, report = asyncio.run(_main(arguments, scenarios, prices))
    save(folder, runs, report)
    print(f"\n{report}\nSaved in {folder}")


if __name__ == "__main__":
    main()
