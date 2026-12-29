"""Unit tests: the surface registry and the registered tools stay in lockstep."""

import asyncio

from aster_mcp.simple_server import SimpleAsterMCPServer
from aster_mcp.surface import TOOL_META

EXPECTED_TOOLS = {
    "order_place",
    "order_modify",
    "order_cancel",
    "order_get",
    "order_list",
    "order_status",
    "strategy_place",
    "strategy_modify",
    "strategy_get",
    "chase_order",
    "countdown_cancel_all",
    "spot_place",
    "market_data",
    "account_get",
    "account_set",
    "server_info",
}


def _registered_names():
    server = SimpleAsterMCPServer()
    return {tool.name for tool in asyncio.run(server.mcp.list_tools())}


def test_every_registered_tool_has_a_tool_meta_entry():
    missing = sorted(_registered_names() - set(TOOL_META))
    assert not missing, f"registered tools without TOOL_META: {missing}"


def test_every_tool_meta_entry_has_a_registered_tool():
    extra = sorted(set(TOOL_META) - _registered_names())
    assert not extra, f"TOOL_META entries without a registered tool: {extra}"


def test_noop_tool_is_gone():
    names = _registered_names()
    assert "noop" not in names
    assert "noop" not in TOOL_META


def test_tool_count_at_most_17_and_matches_expected():
    names = _registered_names()
    assert len(names) <= 17
    assert names == EXPECTED_TOOLS
