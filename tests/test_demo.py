from yt_optimizer import oauth, paths
from yt_optimizer.cli import main
from yt_optimizer.demo_channel import EDITED, LOW_CTR, SLOW_START, SWIPED, open_demo_services
from yt_optimizer.diagnose_video import diagnose_video


def test_tour_needs_no_login_and_leaves_user_data_alone(monkeypatch, capsys):
    def forbidden(*args):
        raise AssertionError("demo mode must not open the user's login or data folder")

    monkeypatch.setattr(oauth, "load_credentials", forbidden)
    monkeypatch.setattr(paths, "data_dir", forbidden)
    assert main(["demo"]) == 0
    output = capsys.readouterr().out
    assert "SIMULATED" in output
    assert "Experiment 3: improved" in output
    assert "**question title:** This works here" in output


def test_problems_built_into_the_channel_are_found(tmp_path):
    services = open_demo_services(tmp_path)
    expected = {LOW_CTR: "low_ctr", SLOW_START: "early_dropoff", SWIPED: "low_stay_rate", "demo-whale": "healthy"}
    assert {video: diagnose_video(services, video, 10)["label"] for video in expected} == expected
    assert EDITED not in expected  # its CTR changes halfway, so no label is the right one
