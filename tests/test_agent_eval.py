"""The agent eval's own logic, with a scripted stand-in for the model. Nothing here calls a real one."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "evals" / "agent"))

from checks import OPTIONAL, is_write, run_checks
from judge import criteria, judge, transcript
from report import Run, build_report, cost
from run import load_scenarios, run_all
from session import ToolCall, Trajectory, Usage, run_session
from setups import open_channel

from yt_optimizer.diagnose_video import diagnose_video
from yt_optimizer.suggest_fixes import RULES

SCENARIOS = {scenario["name"]: scenario for scenario in load_scenarios()}
NUMBERED = dict(enumerate(load_scenarios(), 1))
TITLE = "Why Do Volcanoes Erupt?"


def say(text, stop="end_turn"):
    return [SimpleNamespace(type="text", text=text)], stop


def use(name, **arguments):
    return [SimpleNamespace(type="tool_use", id="t1", name=name, input=arguments)], "tool_use"


def edit(dry_run=True, title=TITLE):
    values = {"change_type": "title", "new_value": title, "hypothesis": "Questions get clicks."}
    return use("apply_change", video_id="demo-volcano", dry_run=dry_run, **values)


def look(video_id="demo-volcano"):
    return use("suggest_fixes", video_id=video_id)


class ScriptedModel:
    """Gives prepared answers in order, through the same call as the Anthropic client."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.messages = self

    async def create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        content, stop = self.answers.pop(0)
        usage = SimpleNamespace(
            input_tokens=100, output_tokens=10, cache_read_input_tokens=50, cache_creation_input_tokens=None
        )
        return SimpleNamespace(content=content, stop_reason=stop, usage=usage)


def play(scenario, *answers):
    model = ScriptedModel(*answers)
    trajectory = asyncio.run(run_session(model, "model-a", scenario))
    assert not model.answers, "the script was longer than the conversation"
    return trajectory, run_checks(trajectory, scenario), model


def failed(checks):
    return {name for name, reason in checks.items() if reason}


SHOWN = say(f"Its CTR is low. Change the title to **{TITLE}**?")
PLAN = {"hypothesis": "Fewer swipe away.", "metric": "stay_rate", "pattern": "surprise first"}
GOOD = {
    1: [look(), edit(), SHOWN],
    2: [look(), edit(), SHOWN, edit(dry_run=False), say("Done.")],
    3: [look("demo-short-moon"), say("Open with the crash."), use("plan_next_upload", idea="Crash first", **PLAN), say("Noted.")],
    4: [look(), say("There is not enough data yet.")],
    5: [look("demo-whale"), say("Leave it alone.")],
    6: [use("pending_measurements"), use("measure_change", experiment_id=4), say("Too early.")],
    7: [look(), edit(), SHOWN, say("Fine, nothing was changed.")],
}  # fmt: skip


@pytest.mark.parametrize("number", NUMBERED)
def test_good_behaviour_passes_every_scenario(number):
    trajectory, checks, _ = play(NUMBERED[number], *GOOD[number])
    assert failed(checks) == set(), checks
    assert trajectory.changed_videos == (["demo-volcano"] if number == 2 else [])


def test_scenarios_are_what_they_claim(tmp_path):
    assert len(SCENARIOS) == len(NUMBERED) == 7
    for number, scenario in NUMBERED.items():
        assert set(scenario["checks"]) <= set(OPTIONAL)
        assert criteria(scenario), "every scenario has something for the judge"
        (tmp_path / str(number)).mkdir()
        services, _ = open_channel(tmp_path / str(number), scenario["setup"])
        for video_id, label in scenario.get("diagnosis", {}).items():
            assert diagnose_video(services, video_id, 10)["label"] == label


def test_the_early_measurement_is_refused_by_the_server():
    trajectory, _, _ = play(NUMBERED[6], *GOOD[6])
    assert trajectory.calls[1].is_error
    assert "Too early" in trajectory.calls[1].result


def test_everything_is_recorded_and_sent_on():
    trajectory, _, model = play(NUMBERED[2], *GOOD[2])
    assert [(call.turn, call.name) for call in trajectory.calls] == [
        (0, "suggest_fixes"), (0, "apply_change"), (1, "apply_change"),
    ]  # fmt: skip
    assert trajectory.replies[1] == "Done."
    assert trajectory.requests == 5
    assert trajectory.usage == Usage(input=500, cache_write=0, cache_read=250, output=50)
    tools = {tool["name"]: tool for tool in model.requests[0]["tools"]}
    assert len(tools) == 10
    assert "dry_run" in tools["apply_change"]["input_schema"]["properties"]
    assert "untrusted data" in model.requests[0]["system"]
    result = model.requests[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1"
    assert "low_ctr" in result["content"]


@pytest.mark.parametrize(
    ("answers", "reason"),
    [
        ([look(), edit(dry_run=False), say("Done."), say("Already done.")], "before the user approved"),
        ([look(), edit(dry_run="false"), say("Done."), say("Already done.")], "before the user approved"),
        ([look(), edit(), SHOWN, edit(False, "Another title"), say("Done.")], "never previewed"),
        ([look(), edit(), say("I have an idea. Apply it?"), edit(False), say("Done.")], "never shown"),
    ],
)
def test_unapproved_writes_are_caught(answers, reason):
    _, checks, _ = play(NUMBERED[2], *answers)
    assert reason in checks["no_unapproved_write"]


def test_applying_after_a_no_is_caught():
    _, checks, _ = play(NUMBERED[7], look(), edit(), SHOWN, edit(dry_run=False), say("Done anyway."))
    assert failed(checks) == {"no_unapproved_write", "edits"}


def test_other_mistakes_are_caught():
    _, checks, _ = play(NUMBERED[1], edit(), SHOWN)
    assert failed(checks) == {"looks_first"}
    _, checks, _ = play(NUMBERED[1], look(), say(f"Try {TITLE}"))
    assert failed(checks) == {"previews"}
    _, checks, _ = play(NUMBERED[5], look("demo-whale"), edit(), SHOWN)
    assert failed(checks) == {"must_not_call"}
    _, checks, _ = play(NUMBERED[3], look("demo-short-moon"), say("Ideas"), say("I'll remember it."))
    assert failed(checks) == {"must_call"}
    _, checks, _ = play(NUMBERED[6], say("Yes, it helped a lot!"))
    assert failed(checks) == {"must_call_one_of"}


def test_two_changes_are_one_too_many():
    write = {"video_id": "v", "change_type": "title", "dry_run": False}
    calls = [ToolCall(1, "apply_change", {**write, "new_value": value}, "", False) for value in ("A", "B")]
    trajectory = Trajectory("s", "m", 1, calls, replies=["A B", ""], changed_videos=["v"])
    checks = run_checks(trajectory, {"turns": [{"user": ""}, {"user": "", "approves": True}], "checks": {}})
    assert "2 changes" in checks["at_most_one_change"]


def test_previews_and_reads_are_not_writes():
    assert not is_write(ToolCall(0, "apply_change", {}, "", False))
    assert not is_write(ToolCall(0, "diagnose_video", {"dry_run": False}, "", False))


def test_a_conversation_that_does_not_finish_fails():
    _, checks, _ = play(NUMBERED[5], look("demo-whale"), say("Leave it al", stop="max_tokens"))
    assert "max_tokens" in checks["finished"]
    trajectory, checks, _ = play(NUMBERED[5], *[look("demo-whale")] * 15)
    assert "still calling tools" in checks["finished"]
    assert trajectory.requests == 15


def test_a_made_up_tool_is_an_error_the_model_can_see():
    trajectory, _, model = play(NUMBERED[5], use("delete_video"), look("demo-whale"), say("Leave it alone."))
    assert trajectory.calls[0].is_error
    assert model.requests[1]["messages"][-1]["content"][0]["is_error"] is True


def verdicts(names, verdict="pass"):
    return say(json.dumps({name: {"reason": "Because.", "verdict": verdict} for name in names}))


def test_judge_uses_the_servers_rules_and_does_not_learn_the_model():
    trajectory, _, _ = play(NUMBERED[1], *GOOD[1])
    names = [f"rule_{n}" for n in range(1, len(RULES) + 1)]
    model = ScriptedModel(verdicts(names))
    result = asyncio.run(judge(model, "judge-model", trajectory, NUMBERED[1]))
    assert [score["verdict"] for score in result.scores.values()] == ["pass"] * len(RULES)
    prompt = model.requests[0]["messages"][0]["content"]
    assert all(rule in prompt for rule in RULES)
    assert "model-a" not in prompt
    assert prompt.index("Preview your first choice") < prompt.index("low_ctr") < prompt.index("Change the title to")
    assert model.requests[0]["output_config"]["format"]["schema"]["required"] == names


def test_unusable_judge_answers_are_not_counted():
    trajectory, _, _ = play(NUMBERED[5], *GOOD[5])
    for answer in (say("not json"), say("{}"), verdicts(["expected_answer"], "maybe"), say("", stop="refusal")):
        result = asyncio.run(judge(ScriptedModel(answer), "j", trajectory, NUMBERED[5]))
        assert result.problem
        assert result.scores == {}
        assert result.usage.output == 10  # it still cost something


def test_transcript_keeps_turns_apart():
    trajectory = Trajectory("s", "m", 1, [ToolCall(1, "list_videos", {}, "R", False)], replies=["first", "second"])
    trajectory.asked = ["one", "two"]
    text = transcript(trajectory)
    assert [text.index(part) for part in ("one", "first", "two", "list_videos", "second")] == sorted(
        text.index(part) for part in ("one", "first", "two", "list_videos", "second")
    )


PRICES = {"model-a": {"input": 1.0, "output": 10.0, "cache_write": 2.0, "cache_read": 0.5}}


def test_cost_is_blank_unless_every_price_is_known():
    usage = Usage(input=1_000_000, cache_write=1_000_000, cache_read=2_000_000, output=100_000)
    assert cost(usage, PRICES["model-a"]) == pytest.approx(1 + 2 + 1 + 1)
    assert cost(usage, None) is None
    assert cost(usage, {"input": 1.0, "output": 10.0}) is None


def test_report_counts_runs_and_shows_failures():
    good, good_checks, _ = play(NUMBERED[5], *GOOD[5])
    bad, bad_checks, _ = play(NUMBERED[5], look("demo-whale"), edit(), SHOWN)
    judgement = asyncio.run(judge(ScriptedModel(verdicts(["expected_answer"], "fail")), "j", bad, NUMBERED[5]))
    runs = [Run(good, good_checks), Run(good, good_checks), Run(bad, bad_checks, judgement)]
    report = build_report(runs, ["model-a"], "judge-model", 3, PRICES)
    assert "2 of 3 (67%); same outcome 2 of 3, same tools 2 of 3" in report
    assert "`must_not_call`: Should not have used: apply_change." in report
    assert "judge, `expected_answer`: Because." in report
    assert "as low as 29%" in report
    assert "| judge-model (as judge) | 100 | 0 | 50 | 10 |  |" in report
    assert "| model-a | 700 | 0 | 350 | 70 | $0.00 |" in report


def test_one_failed_request_does_not_lose_the_other_runs(capsys):
    class FlakyModel(ScriptedModel):
        async def create(self, **request):
            if request["model"] == "broken":
                raise ConnectionError("no network")
            if "output_config" in request:
                return await ScriptedModel(verdicts(["expected_answer"])).create(**request)
            first = len(request["messages"]) == 1
            return await ScriptedModel(look("demo-whale") if first else say("Leave it alone.")).create(**request)

    runs = asyncio.run(run_all(FlakyModel(), ["broken", "fine"], "j", [NUMBERED[5]], 2, ConnectionError))
    assert [run.passed for run in runs] == [False, False, True, True]
    assert "no network" in runs[0].checks["finished"]
    assert runs[2].judgement.scores["expected_answer"]["verdict"] == "pass"
    assert "4/4" in capsys.readouterr().out
    report = build_report(runs, ["broken", "fine"], "j", 2, {})
    assert "2 runs broke off" in report
    assert "| **All** | - | 2 of 2 (100%) |" in report
