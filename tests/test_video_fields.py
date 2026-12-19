import pytest

from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.video_fields import parse_chapters, parse_tags, parse_title, updated_snippet, with_chapters

CHAPTERS = "0:00 Intro\n1:00 Middle\n2:00 End"


@pytest.mark.parametrize("title", ["", "   ", "x" * 101, "a < b"])
def test_rejects_bad_titles(title):
    with pytest.raises(YtOptimizerError):
        parse_title(title)


def test_tags_count_quotes_and_separators():
    assert parse_tags(" a, b c ,a,") == ["a", "b c"]
    assert parse_tags("x" * 500)
    with pytest.raises(YtOptimizerError, match="501"):
        parse_tags("x" * 498 + ",y" + "z")
    with pytest.raises(YtOptimizerError, match="502"):
        parse_tags("x" * 250 + " " + "x" * 249)


@pytest.mark.parametrize(
    ("chapters", "problem"),
    [
        ("0:00 A\n1:00 B", "at least 3"),
        ("0:05 A\n1:00 B\n2:00 C", "start at 0:00"),
        ("0:00 A\n2:00 B\n1:00 C", "in order"),
        ("0:00 A\n0:05 B\n1:00 C", "10 seconds"),
        ("0:00 A\n1:00 B\n9:55 C", "10 seconds"),
        ("0:00 A\nhello\n2:00 C", "Not a chapter line"),
    ],
)
def test_rejects_bad_chapters(chapters, problem):
    with pytest.raises(YtOptimizerError, match=problem):
        parse_chapters(chapters, 600)


def test_chapters_replace_only_the_old_list():
    description = "Hello\n\n0:00 Old\n0:30 Older\n0:50 Oldest\n\nSee 1:23 for the joke"
    assert with_chapters(description, CHAPTERS) == f"Hello\n\n{CHAPTERS}\n\nSee 1:23 for the joke"
    assert with_chapters("Hello", CHAPTERS) == f"Hello\n\n{CHAPTERS}"
    assert with_chapters("", CHAPTERS) == CHAPTERS


def test_audio_language_follows_text_language_instead_of_becoming_english():
    video = {"snippet": {"title": "T", "categoryId": "22", "defaultLanguage": "de"}}
    assert updated_snippet(video)["defaultAudioLanguage"] == "de"
