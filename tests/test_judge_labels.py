"""Labelling must not be influenced by the judge, and the comparison must be fair to both."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "evals" / "agent"))

from compare_labels import advice, compare, kappa
from export_labels import card_id, label_cards, load_judged
from judge import Judgement
from report import Run
from run import save
from session import ToolCall, Trajectory

RULE = "Name the numbers behind each suggestion."


def judged(number: int, verdict: str = "pass") -> Run:
    call = ToolCall(0, "suggest_fixes", {"video_id": "v"}, '{"ctr": 2.4}', False)
    trajectory = Trajectory("A scenario", "secret-model", number, [call], ["Help me"], [f"Answer {number}"])
    scores = {"rule_1": {"verdict": verdict, "reason": "JUDGE-REASON"}}
    return Run(trajectory, {"finished": None}, Judgement(scores, {"rule_1": RULE}))


@pytest.fixture
def runs(tmp_path):
    """Twelve judged answers, of which the judge failed the first two, and two without a score."""
    unjudged = judged(13)
    unjudged.judgement = Judgement(problem="The judge stopped.")
    no_judge = judged(14)
    no_judge.judgement = None
    everything = [judged(n, "fail" if n <= 2 else "pass") for n in range(1, 13)]
    save(tmp_path / "results", [*everything, unjudged, no_judge], "report")
    return load_judged(tmp_path / "results")


def label(runs, verdicts):
    return {card_id(run): {"verdicts": {"rule_1": v}, "note": "my note"} for run, v in zip(runs, verdicts, strict=False)}


def test_sheet_hides_the_judge_and_the_model(runs):
    cards = label_cards(runs, 20)
    assert len(cards) == 12
    text = json.dumps(cards)
    for hidden in ("JUDGE-REASON", "secret-model", "verdict", "fail", "pass"):
        assert hidden not in text
    assert cards[0]["criteria"] == {"rule_1": RULE}
    assert cards[0]["turns"][0]["user"] == "Help me"
    assert cards[0]["turns"][0]["calls"][0]["result"] == '{"ctr": 2.4}'
    assert len(label_cards(runs, 5)) == 5


def test_kappa():
    assert kappa([("pass", "pass")] * 5 + [("fail", "fail")] * 5) == pytest.approx(1)
    assert kappa([("pass", "pass"), ("pass", "fail"), ("fail", "pass"), ("fail", "fail")]) == pytest.approx(0)
    # 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no: the usual textbook example
    example = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    assert kappa(example) == pytest.approx(0.4)
    assert kappa([("pass", "pass")] * 10) is None


def test_a_judge_that_agrees_is_usable(runs):
    report = compare(runs, label(runs, ["fail"] * 2 + ["pass"] * 10))
    assert "| 12 of 12 (100%) | 1.00 | 2 of 2 | The judge's scores are usable. |" in report
    assert report.endswith("None.")


def test_a_judge_that_misses_failures_is_not_trusted_although_it_mostly_agrees(runs):
    report = compare(runs, label(runs, ["pass"] * 2 + ["pass"] * 9 + ["fail"]))
    assert "9 of 12 (75%)" in report
    assert "0 of 1" in report
    assert "Do not trust the judge's scores on this rule yet" in report
    assert report.count("you said pass, the judge said fail") == 2
    assert "JUDGE-REASON" in report
    assert "my note" in report
    assert "secret-model, run 12: you said fail, the judge said pass" in report


def test_advice_admits_what_is_not_known():
    assert "Too few labels" in advice([("pass", "pass")] * 9)
    assert "Unknown" in advice([("pass", "pass")] * 10)


def test_unlabelled_answers_are_left_out(runs):
    labels = label(runs, ["fail", "", "pass"])
    assert "2 answers labelled" in compare(runs, labels)
    assert compare(runs, {}) == "No answer has a label yet."


def test_labels_of_another_run_are_refused(runs):
    with pytest.raises(ValueError, match="do not belong to this run"):
        compare(runs, {"abc": {"verdicts": {"rule_1": "pass"}, "note": ""}})
