"""Reading, validating and replacing a video's editable text. Limits checked on 2026-12-19."""

import re

from .errors import YtOptimizerError

MAX_TITLE = 100
MAX_DESCRIPTION = 5000
MAX_TAGS = 500
MIN_CHAPTERS = 3
MIN_CHAPTER_SECONDS = 10
CHAPTER = re.compile(r"\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s+\S")


def text_fields(video: dict) -> dict:
    snippet = video["snippet"]
    return {
        "title": snippet["title"],
        "description": snippet.get("description", ""),
        "tags": snippet.get("tags", []),
    }


def updated_snippet(video: dict, **changes: object) -> dict:
    """The full snippet to send. videos.update erases or resets whatever is left out."""
    current = video["snippet"]
    snippet = {**text_fields(video), "categoryId": current["categoryId"], **changes}
    for key in ("defaultLanguage", "defaultAudioLanguage"):
        if current.get(key):
            snippet[key] = current[key]
    if "defaultAudioLanguage" not in snippet and "defaultLanguage" in snippet:
        snippet["defaultAudioLanguage"] = snippet["defaultLanguage"]  # otherwise YouTube sets en-US
    return snippet


def language_warning(video: dict) -> str | None:
    snippet = video["snippet"]
    if snippet.get("defaultAudioLanguage"):
        return None
    if language := snippet.get("defaultLanguage"):
        return f"This video has no audio language set. The edit will set it to its text language, {language}."
    return (
        "This video has no language set, and YouTube will mark its audio as en-US on any edit. If that is "
        "wrong, set the language in YouTube Studio first. Rollback cannot undo it."
    )


def _reject_angle_brackets(text: str, name: str) -> None:
    if "<" in text or ">" in text:
        raise YtOptimizerError(f"YouTube does not allow < or > in a {name}.")


def parse_title(value: str) -> str:
    title = value.strip()
    if not title:
        raise YtOptimizerError("The title is empty.")
    if len(title) > MAX_TITLE:
        raise YtOptimizerError(f"The title has {len(title)} characters. YouTube allows {MAX_TITLE}.")
    _reject_angle_brackets(title, "title")
    return title


def parse_description(value: str) -> str:
    description = value.replace("\r\n", "\n").strip()
    if len(description) > MAX_DESCRIPTION:
        raise YtOptimizerError(f"The description has {len(description)} characters. YouTube allows {MAX_DESCRIPTION}.")
    _reject_angle_brackets(description, "description")
    return description


def parse_tags(value: str) -> list[str]:
    tags = list(dict.fromkeys(tag.strip() for tag in value.split(",") if tag.strip()))
    # YouTube counts the separators, and two quotation marks around each tag with a space.
    length = sum(len(tag) + (2 if " " in tag else 0) for tag in tags) + max(len(tags) - 1, 0)
    if length > MAX_TAGS:
        raise YtOptimizerError(f"The tags count as {length} characters. YouTube allows {MAX_TAGS}.")
    _reject_angle_brackets(value, "tag")
    return tags


def _chapter_start(line: str) -> int | None:
    match = CHAPTER.match(line)
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (hours * 60 + minutes) * 60 + seconds


def parse_chapters(value: str, duration: int) -> str:
    """One chapter per line, such as "0:00 Intro"."""
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    starts = [_chapter_start(line) for line in lines]
    if None in starts:
        raise YtOptimizerError(f"Not a chapter line: {lines[starts.index(None)]!r}. Use the form '0:00 Intro'.")
    if len(lines) < MIN_CHAPTERS:
        raise YtOptimizerError(f"YouTube needs at least {MIN_CHAPTERS} chapters.")
    if starts[0] != 0:
        raise YtOptimizerError("The first chapter must start at 0:00.")
    ends = [*starts[1:], duration]
    if any(end - start < MIN_CHAPTER_SECONDS for start, end in zip(starts, ends, strict=True)):
        raise YtOptimizerError(
            f"Chapters must be in order, within the video, and at least {MIN_CHAPTER_SECONDS} seconds long."
        )
    return "\n".join(lines)


def with_chapters(description: str, chapters: str) -> str:
    """Replace the existing chapter list, or add one at the end."""
    lines = description.split("\n")
    first = next((n for n, line in enumerate(lines) if _chapter_start(line) == 0), None)
    if first is None:
        return f"{description.rstrip()}\n\n{chapters}".strip()
    last = first
    while last < len(lines) and _chapter_start(lines[last]) is not None:
        last += 1
    return "\n".join([*lines[:first], chapters, *lines[last:]])
