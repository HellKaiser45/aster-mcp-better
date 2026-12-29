"""Unit tests: server_info reports the real version and tool count."""
import asyncio

import aster_mcp
from aster_mcp.simple_server import SimpleAsterMCPServer


def _server_info(kind="INFO"):
    server = SimpleAsterMCPServer()
    tool = asyncio.run(server.mcp.get_tool("server_info"))
    return server, tool.fn(kind=kind)


def test_server_info_version_matches_package_version():
    _, info = _server_info()
    assert info["version"] == aster_mcp.__version__


def test_server_info_total_tools_matches_registered_tools():
    server, info = _server_info()
    registered = len(asyncio.run(server.mcp.list_tools()))
    assert info["total_tools"] == registered
    assert registered <= 17
    assert registered == 16


def test_server_info_ping_kind_returns_a_dict():
    server, result = _server_info(kind="PING")
    assert isinstance(result, dict)


def test_server_info_inside_running_event_loop_returns_tool_count():
    server = SimpleAsterMCPServer()

    async def _call():
        tool = await server.mcp.get_tool("server_info")
        return tool.fn(kind="INFO")

    info = asyncio.run(_call())
    assert isinstance(info["total_tools"], int)
    assert info["total_tools"] == 16
