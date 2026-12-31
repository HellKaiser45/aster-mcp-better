"""Unit tests: consolidated tool JSON schemas advertise verified enums."""

import asyncio
import json

import pytest

from aster_mcp.order_rules import (
    DRIVEN_ON,
    FUTURES_ORDER_TYPES,
    NEW_ORDER_RESP_TYPE,
    PEG_PRICE_TYPE,
    PEG_PRICE_TYPE_STRATEGY,
    POSITION_SIDE,
    SECURITY_TYPE,
    SIDES,
    SPOT_ORDER_TYPES,
    SPOT_TIME_IN_FORCE,
    STP_MODE,
    STRATEGY_TIME_IN_FORCE,
    STRATEGY_TYPE,
    TIME_IN_FORCE,
    TRIGGER,
    WORKING_TYPE,
)
from aster_mcp.simple_server import SimpleAsterMCPServer

ORDER_TOOLS = (
    "order_place",
    "spot_place",
    "strategy_place",
    "strategy_modify",
    "chase_order",
    "account_set",
)

BANNED_VALUES = {"FOK", "GTD", "ICEBERG"}


@pytest.fixture(scope="module")
def tool_schemas():
    server = SimpleAsterMCPServer()
    tools = asyncio.run(server.mcp.list_tools())
    return {tool.name: tool.parameters for tool in tools}


def _props(tool_schemas, name):
    return tool_schemas[name]["properties"]


def _enum_values(prop):
    values = set(prop.get("enum", []))
    if "const" in prop:
        values.add(prop["const"])
    for sub in prop.get("anyOf", []):
        values.update(sub.get("enum", []))
        if "const" in sub:
            values.add(sub["const"])
    return values


def test_order_place_advertises_futures_enums(tool_schemas):
    props = _props(tool_schemas, "order_place")
    assert _enum_values(props["order_type"]) == set(FUTURES_ORDER_TYPES)
    assert _enum_values(props["time_in_force"]) == set(TIME_IN_FORCE)
    assert _enum_values(props["working_type"]) == set(WORKING_TYPE)
    assert _enum_values(props["stp_mode"]) == set(STP_MODE)
    assert _enum_values(props["peg_price_type"]) == set(PEG_PRICE_TYPE)
    assert _enum_values(props["new_order_resp_type"]) == set(NEW_ORDER_RESP_TYPE)
    assert _enum_values(props["position_side"]) == set(POSITION_SIDE)
    assert _enum_values(props["side"]) == set(SIDES)
    assert _enum_values(props["security_type"]) == set(SECURITY_TYPE)
    for name in (
        "take_profit_price",
        "stop_loss_price",
        "exit_quantity",
        "dry_run",
        "orders",
        "preflight",
    ):
        assert name in props, name


def test_order_place_preserves_defaults(tool_schemas):
    props = _props(tool_schemas, "order_place")
    assert props["time_in_force"]["default"] is None
    assert props["reduce_only"]["default"] is False
    assert props["close_position"]["default"] is False
    assert props["security_type"]["default"] == "USDT_FUTURES"


def test_spot_place_advertises_spot_enums(tool_schemas):
    props = _props(tool_schemas, "spot_place")
    assert _enum_values(props["order_type"]) == set(SPOT_ORDER_TYPES)
    assert _enum_values(props["time_in_force"]) == set(SPOT_TIME_IN_FORCE)
    assert _enum_values(props["side"]) == set(SIDES)


def test_strategy_place_advertises_strategy_enums(tool_schemas):
    props = _props(tool_schemas, "strategy_place")
    assert _enum_values(props["strategy_type"]) == set(STRATEGY_TYPE)
    sub_orders_desc = props["sub_orders"].get("description", "")
    for value in PEG_PRICE_TYPE_STRATEGY:
        assert value in sub_orders_desc, value
    for value in FUTURES_ORDER_TYPES:
        assert value in sub_orders_desc, value
    for value in SECURITY_TYPE:
        assert value in sub_orders_desc, value
    for value in STRATEGY_TIME_IN_FORCE:
        assert value in sub_orders_desc, value
    for value in DRIVEN_ON:
        assert value in sub_orders_desc, value
    for value in TRIGGER:
        assert value in sub_orders_desc, value


def test_strategy_place_sub_orders_description_keeps_guidance(tool_schemas):
    props = _props(tool_schemas, "strategy_place")
    desc = props["sub_orders"]["description"]
    for token in (
        "aster://ref/orders",
        "reduceOnly",
        "closePosition",
        "clientOrderId",
        "securityType",
        "firstDrivenId",
        "secondDrivenId",
        "snake/camel",
        "USDT_FUTURES",
        "OTO",
        "OCO",
        "OTOCO",
    ):
        assert token in desc, token


def test_strategy_modify_and_get_advertise_strategy_type(tool_schemas):
    for name in ("strategy_modify", "strategy_get"):
        props = _props(tool_schemas, name)
        assert _enum_values(props["strategy_type"]) == set(STRATEGY_TYPE), name


def test_chase_order_advertises_enums(tool_schemas):
    props = _props(tool_schemas, "chase_order")
    assert _enum_values(props["side"]) == set(SIDES)
    assert _enum_values(props["quantity_unit"]) == {"BASE", "QUOTE"}
    assert _enum_values(props["position_side"]) == set(POSITION_SIDE)
    assert _enum_values(props["chase_offset_type"]) == {"ABSOLUTE"}
    assert _enum_values(props["max_chase_offset_type"]) == {"ABSOLUTE", "PERCENTAGE"}
    assert _enum_values(props["time_in_force"]) == set(TIME_IN_FORCE)


def test_chase_offset_type_enums_are_field_specific(tool_schemas):
    props = _props(tool_schemas, "chase_order")
    assert _enum_values(props["chase_offset_type"]) == {"ABSOLUTE"}
    max_prop = props["max_chase_offset_type"]
    assert _enum_values(max_prop) == {"ABSOLUTE", "PERCENTAGE"}
    enum_vals = set()
    for sub in max_prop.get("anyOf", [max_prop]):
        enum_vals.update(sub.get("enum", []))
    assert enum_vals == {"ABSOLUTE", "PERCENTAGE"}


def test_account_set_advertises_stp_mode(tool_schemas):
    props = _props(tool_schemas, "account_set")
    assert _enum_values(props["stp_mode"]) == set(STP_MODE)


def test_consolidated_discriminators_exposed(tool_schemas):
    expected = {
        "order_cancel": ("scope", "market"),
        "order_get": ("market",),
        "order_list": ("filter", "market"),
        "strategy_modify": ("mode",),
        "strategy_get": ("filter",),
        "chase_order": ("mode",),
        "market_data": ("kind", "market"),
        "account_get": ("view", "market"),
        "account_set": ("setting",),
        "server_info": ("kind",),
    }
    for tool, params in expected.items():
        props = _props(tool_schemas, tool)
        for param in params:
            assert param in props, (tool, param)


def test_banned_order_type_values_not_in_any_order_tool_schema(tool_schemas):
    for name in ORDER_TOOLS:
        schema = tool_schemas[name]
        serialized = json.dumps(schema)
        for banned in BANNED_VALUES:
            assert banned not in serialized, (name, banned)
        for prop_name, prop in schema["properties"].items():
            assert not (_enum_values(prop) & BANNED_VALUES), (name, prop_name)
