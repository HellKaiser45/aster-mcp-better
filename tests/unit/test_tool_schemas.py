"""Unit tests: MCP tool JSON schemas advertise the verified order enum matrix."""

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
    "create_order",
    "create_spot_order",
    "place_strategy_order",
    "update_strategy_order",
    "place_chase_order",
    "update_chase_order",
    "get_strategy_open_order",
    "get_strategy_history_order",
    "modify_order",
    "set_stp_mode",
)

BANNED_VALUES = {"FOK", "GTD", "ICEBERG"}


@pytest.fixture(scope="module")
def tool_schemas():
    server = SimpleAsterMCPServer()
    tools = asyncio.run(server.mcp.list_tools())
    return {tool.name: tool.parameters for tool in tools}


def _schema(tool_schemas, name):
    return tool_schemas[name]


def _props(tool_schemas, name):
    return _schema(tool_schemas, name)["properties"]


def _enum_values(prop):
    """Collect enum values from a plain or Optional (anyOf) property schema."""
    values = set(prop.get("enum", []))
    for sub in prop.get("anyOf", []):
        values.update(sub.get("enum", []))
    return values


def _description(prop):
    return prop.get("description", "")


def test_create_order_advertises_futures_enums(tool_schemas):
    props = _props(tool_schemas, "create_order")

    assert len(FUTURES_ORDER_TYPES) == 7
    assert _enum_values(props["order_type"]) == set(FUTURES_ORDER_TYPES)

    assert len(TIME_IN_FORCE) == 4
    assert _enum_values(props["time_in_force"]) == set(TIME_IN_FORCE)

    assert len(WORKING_TYPE) == 2
    assert _enum_values(props["working_type"]) == set(WORKING_TYPE)

    assert len(STP_MODE) == 3
    assert _enum_values(props["stp_mode"]) == set(STP_MODE)

    assert len(PEG_PRICE_TYPE) == 2
    assert _enum_values(props["peg_price_type"]) == set(PEG_PRICE_TYPE)

    assert _enum_values(props["new_order_resp_type"]) == set(NEW_ORDER_RESP_TYPE)
    assert _enum_values(props["new_order_resp_type"]) == {"ACK", "RESULT"}

    assert _enum_values(props["position_side"]) == set(POSITION_SIDE)
    assert _enum_values(props["side"]) == set(SIDES)


def test_create_order_preserves_defaults(tool_schemas):
    props = _props(tool_schemas, "create_order")
    assert props["time_in_force"]["default"] == "GTC"
    assert props["reduce_only"]["default"] is False
    assert props["close_position"]["default"] is False


def test_create_spot_order_advertises_spot_enums(tool_schemas):
    props = _props(tool_schemas, "create_spot_order")

    assert len(SPOT_ORDER_TYPES) == 6
    assert _enum_values(props["order_type"]) == set(SPOT_ORDER_TYPES)

    assert len(SPOT_TIME_IN_FORCE) == 4
    assert _enum_values(props["time_in_force"]) == set(SPOT_TIME_IN_FORCE)

    assert _enum_values(props["side"]) == set(SIDES)


def test_place_strategy_order_advertises_strategy_enums(tool_schemas):
    props = _props(tool_schemas, "place_strategy_order")

    assert _enum_values(props["strategy_type"]) == set(STRATEGY_TYPE)
    assert set(STRATEGY_TYPE) == {"OTO", "OCO", "OTOCO"}

    sub_orders_desc = _description(props["sub_orders"])
    assert len(PEG_PRICE_TYPE_STRATEGY) == 10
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


def test_update_and_query_strategy_tools_advertise_strategy_type(tool_schemas):
    for name in (
        "update_strategy_order",
        "get_strategy_open_order",
        "get_strategy_history_order",
    ):
        props = _props(tool_schemas, name)
        assert _enum_values(props["strategy_type"]) == set(STRATEGY_TYPE), name


def test_create_order_advertises_tp_sl_and_security_type(tool_schemas):
    props = _props(tool_schemas, "create_order")

    # The folded bracket capability lives on create_order now.
    assert "take_profit_price" in props
    assert "stop_loss_price" in props
    assert "exit_quantity" in props
    assert _enum_values(props["security_type"]) == set(SECURITY_TYPE)
    assert props["security_type"]["default"] == "USDT_FUTURES"
    assert props["dry_run"]["default"] is False
    assert _enum_values(props["order_type"]) == set(FUTURES_ORDER_TYPES)
    assert "place_bracket_order" not in tool_schemas


def test_chase_order_tools_advertise_enums(tool_schemas):
    props = _props(tool_schemas, "place_chase_order")
    assert _enum_values(props["side"]) == set(SIDES)
    assert _enum_values(props["quantity_unit"]) == {"BASE", "QUOTE"}
    assert _enum_values(props["position_side"]) == set(POSITION_SIDE)
    assert _enum_values(props["chase_offset_type"]) == {
        "ABSOLUTE",
        "PERCENTAGE",
    }
    assert _enum_values(props["max_chase_offset_type"]) == {
        "ABSOLUTE",
        "PERCENTAGE",
    }
    assert _enum_values(props["time_in_force"]) == set(TIME_IN_FORCE)

    uprops = _props(tool_schemas, "update_chase_order")
    assert _enum_values(uprops["quantity_unit"]) == {"BASE", "QUOTE"}


def test_stp_mode_tool_advertises_stp_mode(tool_schemas):
    props = _props(tool_schemas, "set_stp_mode")
    assert _enum_values(props["stp_mode"]) == set(STP_MODE)


def test_banned_order_type_values_not_in_any_order_tool_schema(tool_schemas):
    for name in ORDER_TOOLS:
        schema = _schema(tool_schemas, name)
        serialized = json.dumps(schema)
        for banned in BANNED_VALUES:
            assert banned not in serialized, (name, banned)
        for prop_name, prop in schema["properties"].items():
            assert not (_enum_values(prop) & BANNED_VALUES), (
                name,
                prop_name,
            )


def test_create_order_stop_price_description_mentions_applicable_types(
    tool_schemas,
):
    props = _props(tool_schemas, "create_order")
    desc = _description(props["stop_price"])
    for order_type in (
        "STOP",
        "STOP_MARKET",
        "TAKE_PROFIT",
        "TAKE_PROFIT_MARKET",
        "LIMIT",
        "MARKET",
    ):
        assert order_type in desc, order_type


def test_create_order_close_position_description_mentions_applicable_types(
    tool_schemas,
):
    props = _props(tool_schemas, "create_order")
    desc = _description(props["close_position"])
    assert "STOP_MARKET" in desc
    assert "TAKE_PROFIT_MARKET" in desc


def test_create_order_other_constraint_descriptions(tool_schemas):
    props = _props(tool_schemas, "create_order")

    peg_desc = _description(props["peg_price_type"])
    assert "0" in peg_desc
    assert "LIMIT" in peg_desc and "STOP" in peg_desc
    assert "TAKE_PROFIT" in peg_desc

    tif_desc = _description(props["time_in_force"])
    assert "GTC" in tif_desc
    assert "STOP_MARKET" in tif_desc and "TAKE_PROFIT_MARKET" in tif_desc

    callback_desc = _description(props["callback_rate"])
    assert "TRAILING_STOP_MARKET" in callback_desc
    assert "5" in callback_desc and "4" in callback_desc

    reduce_desc = _description(props["reduce_only"])
    assert "LONG" in reduce_desc and "SHORT" in reduce_desc

    working_desc = _description(props["working_type"])
    assert "CONTRACT_PRICE" in working_desc
