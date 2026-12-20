"""Run one scripted conversation between a model and the server, and record everything that happened.

The server runs in this process on the simulated channel. The only thing that leaves the computer
is the request to the model.
"""

import json
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from mcp.client import Client
from setups import open_channel

from yt_optimizer.server import create_server

MAX_TOKENS = 16_000  # per request, including thinking
MAX_REQUESTS_PER_TURN = 15  # a model that needs more is going round in circles


@dataclass
class ToolCall:
    turn: int  # which user message it answers, counted from 0
    name: str
    arguments: dict
    result: str
    is_error: bool


@dataclass
class Usage:
    input: int = 0  # not cached
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0

    def add(self, reported: Any) -> None:
        self.input += reported.input_tokens
        self.cache_write += getattr(reported, "cache_creation_input_tokens", None) or 0
        self.cache_read += getattr(reported, "cache_read_input_tokens", None) or 0
        self.output += reported.output_tokens


@dataclass
class Trajectory:
    scenario: str
    model: str
    run: int
    calls: list[ToolCall] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)  # what the user said, one entry per turn
    replies: list[str] = field(default_factory=list)  # everything the user could read, one entry per turn
    usage: Usage = field(default_factory=Usage)
    requests: int = 0
    seconds: float = 0.0
    changed_videos: list[str] = field(default_factory=list)  # live videos that differ from the start
    problem: str | None = None  # why the conversation stopped early
    api_failed: bool = False  # it stopped because of the network or the API, not because of the model

    def as_dict(self) -> dict:
        return asdict(self)


def tool_definitions(tools: list) -> list[dict]:
    """The server's tool list, as the Anthropic API expects it."""
    return [
        {"name": tool.name, "description": tool.description or "", "input_schema": tool.input_schema} for tool in tools
    ]


def system_prompt(server_instructions: str | None) -> str:
    """Deliberately neutral: good behaviour has to come from the server's texts and the model."""
    return (
        "You are an assistant in a chat app. The user is a YouTube creator who has connected a tool server. "
        f"Today is {date.today()}.\n\nInstructions from the tool server:\n{server_instructions or ''}"
    )


async def _answer(
    model: Any, client: Client, request: dict, trajectory: Trajectory, turn: int, api_error: type[Exception]
) -> None:
    """One user turn: let the model call tools until it has an answer."""
    texts: list[str] = []
    trajectory.replies.append("")
    known = {tool["name"] for tool in request["tools"]}
    for _ in range(MAX_REQUESTS_PER_TURN):
        started = time.perf_counter()
        try:
            response = await model.messages.create(**request)
        except api_error as error:  # caught here, so that what was already paid for is kept
            trajectory.problem, trajectory.api_failed = f"API error: {error}", True
            return
        trajectory.seconds += time.perf_counter() - started
        trajectory.requests += 1
        trajectory.usage.add(response.usage)
        # The whole content goes back unchanged, because it can hold thinking the model needs again.
        request["messages"].append({"role": "assistant", "content": response.content})
        texts += [block.text for block in response.content if block.type == "text"]
        trajectory.replies[turn] = "\n\n".join(texts)
        if response.stop_reason == "end_turn":
            return
        if response.stop_reason != "tool_use":
            trajectory.problem = f"The model stopped with '{response.stop_reason}'."
            return
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            started = time.perf_counter()
            if block.name in known:
                answer = await client.call_tool(block.name, block.input)
                text = "\n".join(part.text for part in answer.content if part.type == "text")
                is_error = bool(answer.is_error)
            else:
                text, is_error = f"There is no tool called {block.name}.", True
            trajectory.seconds += time.perf_counter() - started
            trajectory.calls.append(ToolCall(turn, block.name, dict(block.input), text, is_error))
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error})
        request["messages"].append({"role": "user", "content": results})
    trajectory.problem = f"The model was still calling tools after {MAX_REQUESTS_PER_TURN} requests."


async def run_session(
    model: Any, model_name: str, scenario: dict, run: int = 1, api_error: type[Exception] = ConnectionError
) -> Trajectory:
    """`model` is an AsyncAnthropic client, or a scripted stand-in with the same messages.create.

    api_error is the exception it raises when a request fails.
    """
    trajectory = Trajectory(scenario["name"], model_name, run)
    with tempfile.TemporaryDirectory(prefix="yt-optimizer-eval-", ignore_cleanup_errors=True) as folder:
        services, videos = open_channel(Path(folder), scenario["setup"])
        before = {video["id"]: json.dumps(video) for video in videos}
        async with Client(create_server(lambda: services)) as client:
            request = {
                "model": model_name,
                "max_tokens": MAX_TOKENS,
                "system": system_prompt(client.instructions),
                "tools": tool_definitions((await client.list_tools()).tools),
                "messages": [],
                "cache_control": {"type": "ephemeral"},  # the history is sent again with every request
            }
            for turn, user in enumerate(scenario["turns"]):
                trajectory.asked.append(user["user"])
                request["messages"].append({"role": "user", "content": user["user"]})
                await _answer(model, client, request, trajectory, turn, api_error)
                if trajectory.problem:
                    break
        trajectory.changed_videos = [video["id"] for video in videos if json.dumps(video) != before[video["id"]]]
    return trajectory
