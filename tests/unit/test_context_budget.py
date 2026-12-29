"""Unit tests: keep the agent-facing tool surface compressed."""

import asyncio
import json

from aster_mcp.simple_server import SimpleAsterMCPServer
from aster_mcp.surface import (
    RESOURCE_SPECS,
    TOOL_META,
    build_order_reference,
    build_tools_reference,
)

BANNED_SUBSTRINGS = ("Gotcha:", "Required args:", "Hits GET")

# Phase 2: 16 consolidated tools. Measured serialized surface is ~15.9k chars
# under the measure_surface2.py method (names + descriptions + serialized
# parameter schemas). The plan's 6,500-char target was never achievable after
# consolidation: every merged tool carries the union of its old parameter
# schemas (order_place alone ~2.8k, chase_order ~1.4k, account_set ~1.3k), and
# that structural floor alone exceeds 6,500 before a single description or
# tool name. Budget tightened to 17,000 chars to catch growth while leaving
# room for discriminator enum values in parameter descriptions.
MAX_TOTAL_SURFACE = 17_000


def _server():
    return SimpleAsterMCPServer()


def _measure(tools):
    names = sum(len(t.name) for t in tools)
    descs = sum(len(t.description or "") for t in tools)
    params = sum(
        len(json.dumps(t.parameters or {}, default=str)) for t in tools
    )
    return names + descs + params


def test_every_tool_description_is_at_most_160_chars():
    server = _server()
    tools = asyncio.run(server.mcp.list_tools())
    too_long = {
        t.name: len(t.description or "") for t in tools
        if len(t.description or "") > 160
    }
    assert not too_long, too_long


def test_no_tool_description_contains_boilerplate():
    server = _server()
    tools = asyncio.run(server.mcp.list_tools())
    for tool in tools:
        desc = tool.description or ""
        for banned in BANNED_SUBSTRINGS:
            assert banned not in desc, (tool.name, banned)
        assert "account_id" not in desc, tool.name


def test_total_serialized_surface_budget():
    server = _server()
    tools = asyncio.run(server.mcp.list_tools())
    total = _measure(tools)
    assert total <= MAX_TOTAL_SURFACE, (
        f"serialized tool surface is {total} chars "
        f"(budget {MAX_TOTAL_SURFACE})"
    )


def test_order_reference_resource_matches_generator():
    server = _server()
    result = asyncio.run(server.mcp.read_resource("aster://ref/orders"))
    body = result.contents[0].content
    assert body == build_order_reference()


def test_tools_reference_resource_matches_generator():
    server = _server()
    result = asyncio.run(server.mcp.read_resource("aster://ref/tools"))
    body = result.contents[0].content
    assert body == build_tools_reference()
    for name in TOOL_META:
        assert f"- {name} " in body


def test_all_reference_resources_registered_and_readable():
    server = _server()
    resources = asyncio.run(server.mcp.list_resources())
    uris = {str(r.uri) for r in resources}
    expected = {uri for uri, *_ in RESOURCE_SPECS}
    assert expected <= uris
    for resource in resources:
        if str(resource.uri) in expected:
            assert len(resource.description or "") <= 80, resource.uri

    for uri in expected:
        result = asyncio.run(server.mcp.read_resource(uri))
        body = result.contents[0].content
        assert body and isinstance(body, str), uri


def test_gotchas_resource_lists_verbatim_sentences():
    server = _server()
    result = asyncio.run(server.mcp.read_resource("aster://ref/gotchas"))
    body = result.contents[0].content
    for label, sentence in (
        ("server_info [PING]", "Gotcha: verifies transport reachability only, not credentials."),
    ):
        assert f"{label}: {sentence}" in body


def test_gotchas_are_keyed_by_live_tool_names():
    from aster_mcp.surface import GOTCHAS

    dead = sorted({tool for tool, _ in GOTCHAS} - set(TOOL_META))
    assert not dead, f"GOTCHAS keyed by tools that do not exist: {dead}"
    body = asyncio.run(SimpleAsterMCPServer().mcp.read_resource("aster://ref/gotchas"))
    text = body.contents[0].content
    for tool in {tool for tool, _ in GOTCHAS}:
        assert tool in text


def test_account_get_exposes_view_discriminator():
    server = _server()
    tool = asyncio.run(server.mcp.get_tool("account_get"))
    props = tool.parameters["properties"]
    assert "view" in props
    assert "market" in props
