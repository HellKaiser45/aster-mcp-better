"""Unit tests: get_server_info reports the real version and tool count."""
import asyncio

import aster_mcp
from aster_mcp.simple_server import SimpleAsterMCPServer


def _server_info():
    server = SimpleAsterMCPServer()
    tool = asyncio.run(server.mcp.get_tool("get_server_info"))
    return server, tool.fn()


def test_get_server_info_version_matches_package_version():
    _, info = _server_info()
    assert info["version"] == aster_mcp.__version__


def test_get_server_info_total_tools_matches_registered_tools():
    server, info = _server_info()
    registered = len(asyncio.run(server.mcp.list_tools()))
    assert info["total_tools"] == registered
    assert registered == 71
