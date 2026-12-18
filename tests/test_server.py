import asyncio

from mcp.client import Client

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
