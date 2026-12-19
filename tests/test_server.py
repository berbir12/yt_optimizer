import asyncio
from pathlib import Path

from mcp.client import Client

import yt_optimizer
from yt_optimizer.errors import NotAuthenticatedError
from yt_optimizer.server import create_server


def call(server, name, arguments):
    async def run():
        async with Client(server) as session:
            return await session.call_tool(name, arguments)

    return asyncio.run(run())


def test_list_videos_over_mcp(services):
    result = call(create_server(lambda: services), "list_videos", {})
    assert not result.is_error
    assert "Test Channel" in result.content[0].text


def test_missing_login_reaches_the_model():
    def not_logged_in():
        raise NotAuthenticatedError("Run `yt-optimizer auth`")

    result = call(create_server(not_logged_in), "list_videos", {})
    assert result.is_error
    assert "yt-optimizer auth" in result.content[0].text


def test_rejects_bad_limit(services):
    assert call(create_server(lambda: services), "list_videos", {"limit": 0}).is_error


def test_writes_are_previews_unless_told_otherwise(services):
    async def schemas():
        async with Client(create_server(lambda: services)) as session:
            return {tool.name: tool for tool in (await session.list_tools()).tools}

    tools = asyncio.run(schemas())
    assert set(tools) == {"list_videos", "diagnose_video", "suggest_fixes", "apply_change", "rollback_change"} | {
        "plan_next_upload", "link_upload", "pending_measurements", "measure_change", "channel_playbook",
    }  # fmt: skip
    for name in ("apply_change", "rollback_change"):
        assert tools[name].input_schema["properties"]["dry_run"]["default"] is True
        assert tools[name].annotations.read_only_hint is False


def test_no_code_path_can_delete():
    for path in Path(yt_optimizer.__file__).parent.glob("*.py"):
        assert ".delete(" not in path.read_text(encoding="utf-8"), path.name
