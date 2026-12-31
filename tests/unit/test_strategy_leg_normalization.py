"""Unit tests: strategy leg normalization (alias keys, ids, defaults)."""

import json

import pytest

from aster_mcp.order_rules import (
    OrderSpecError,
    normalize_strategy_legs,
    validate_strategy_order,
    wire_strategy_triggers,
)
from aster_mcp.tools import AsterMCPTools


def _otoco_snake_legs():
    return [
        {
            "symbol": "BTCUSDT",
            "side": "buy",
            "type": "limit",
            "quantity": "0.01",
            "price": "50000",
            "time_in_force": "gtc",
        },
        {
            "symbol": "BTCUSDT",
            "side": "sell",
            "type": "take_profit_market",
            "stop_price": "52000",
            "close_position": True,
            "working_type": "mark_price",
        },
        {
            "symbol": "BTCUSDT",
            "side": "sell",
            "type": "stop_market",
            "stop_price": "48000",
            "close_position": True,
            "working_type": "mark_price",
        },
    ]


def test_otoco_snake_case_legs_normalize_wire_validate():
    legs = _otoco_snake_legs()
    norm = normalize_strategy_legs("OTOCO", legs)
    wired = wire_strategy_triggers("OTOCO", norm)
    validate_strategy_order("OTOCO", wired)

    for idx, leg in enumerate(wired):
        assert leg["strategySubId"] == str(idx + 1)
        assert leg["securityType"] == "USDT_FUTURES"
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
        assert leg["side"] in ("BUY", "SELL")
        assert leg["type"] == leg["type"].upper()

    assert wired[0]["timeInForce"] == "GTC"
    assert wired[1]["stopPrice"] == "52000"
    assert wired[1]["closePosition"] is True
    assert wired[1]["workingType"] == "MARK_PRICE"

    dumped = json.dumps(wired)
    for snake_key in (
        "strategy_sub_id",
        "security_type",
        "stop_price",
        "time_in_force",
        "close_position",
        "working_type",
    ):
        assert snake_key not in dumped

    # idempotent
    assert normalize_strategy_legs("OTOCO", wired) == wired


def test_normalize_does_not_mutate_input():
    legs = _otoco_snake_legs()
    before = json.loads(json.dumps(legs))
    normalize_strategy_legs("OTOCO", legs)
    assert legs == before


def test_numeric_leg_fields_stringified_and_bools_preserved():
    legs = [
        {
            "symbol": "BTCUSDT",
            "side": "buy",
            "type": "limit",
            "quantity": 0.01,
            "price": 50000,
            "time_in_force": "gtc",
            "strategy_sub_id": 1,
        },
        {
            "symbol": "BTCUSDT",
            "side": "sell",
            "type": "take_profit_market",
            "stop_price": 52000,
            "close_position": True,
            "reduce_only": False,
            "strategy_sub_id": 2,
        },
        {
            "symbol": "BTCUSDT",
            "side": "sell",
            "type": "stop_market",
            "stop_price": 48000,
            "close_position": True,
            "strategy_sub_id": 3,
        },
    ]
    before = json.loads(json.dumps(legs))
    norm = normalize_strategy_legs("OTOCO", legs)
    assert legs == before
    wired = wire_strategy_triggers("OTOCO", norm)
    validate_strategy_order("OTOCO", wired)

    payload = json.dumps(wired)
    parsed = json.loads(payload)
    entry = parsed[0]
    assert entry["quantity"] == "0.01"
    assert entry["price"] == "50000"
    assert entry["strategySubId"] == "1"
    assert isinstance(entry["strategySubId"], str)
    for field in ("strategySubId", "securityType", "symbol", "side", "type",
                  "timeInForce", "quantity", "price", "firstDrivenId",
                  "secondDrivenId", "firstDrivenOn", "firstTrigger",
                  "secondDrivenOn", "secondTrigger"):
        assert isinstance(entry[field], str), field

    tp = parsed[1]
    assert tp["stopPrice"] == "52000"
    assert tp["closePosition"] is True
    assert tp["reduceOnly"] is False
    assert isinstance(tp["closePosition"], bool)
    assert isinstance(tp["reduceOnly"], bool)
    assert '"closePosition": true' in payload
    assert '"closePosition": "true"' not in payload

    # idempotent
    assert normalize_strategy_legs("OTOCO", wired) == wired


@pytest.mark.parametrize(
    "legs",
    [
        [
            {
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP",
                "quantity": "1",
                "price": "47000",
                "stopPrice": "48000",
            },
            {
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP",
                "quantity": "1",
                "price": "51000",
                "stopPrice": "52000",
            },
        ],
        [
            {
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP_MARKET",
                "stopPrice": "48000",
                "closePosition": True,
            },
            {
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "TAKE_PROFIT_MARKET",
                "stopPrice": "52000",
                "closePosition": True,
            },
        ],
    ],
)
def test_oco_stop_and_conditional_legs_valid(legs):
    norm = normalize_strategy_legs("OCO", legs)
    wired = wire_strategy_triggers("OCO", norm)
    validate_strategy_order("OCO", wired)


def test_otoco_single_leg_still_rejected():
    norm = normalize_strategy_legs("OTOCO", _otoco_snake_legs()[:1])
    wired = wire_strategy_triggers("OTOCO", norm)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_order("OTOCO", wired)
    assert "requires exactly 3 sub-orders" in str(excinfo.value)


def test_conflicting_alias_and_canonical_key_raises():
    legs = [
        {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "quantity": "1",
            "price": "100",
            "timeInForce": "GTC",
            "stop_price": "90",
            "stopPrice": "91",
        }
    ]
    with pytest.raises(OrderSpecError) as excinfo:
        normalize_strategy_legs("OTO", legs)
    msg = str(excinfo.value)
    assert "stop_price" in msg
    assert "stopPrice" in msg
    assert "0" in msg


def test_assign_ids_false_leaves_strategy_sub_id_untouched():
    legs = [{"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "1"}]
    norm = normalize_strategy_legs("OTO", legs, assign_ids=False)
    assert "strategySubId" not in norm[0]

    legs_with_id = [
        {"strategy_sub_id": "5", "symbol": "BTCUSDT", "side": "BUY",
         "type": "MARKET", "quantity": "1"}
    ]
    norm2 = normalize_strategy_legs("OTO", legs_with_id, assign_ids=False)
    assert norm2[0]["strategySubId"] == "5"


class _ConfigManager:
    def __init__(self, account):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _FakeClient:
    def __init__(self):
        self.calls = []

    def update_strategy_order(self, strategy_id, strategy_type, sub_orders):
        self.calls.append((strategy_id, strategy_type, sub_orders))
        return [{"strategyId": strategy_id, "failureCode": 0}]

    def place_strategy_order(self, strategy_type, sub_orders, client_strategy_id=None):
        self.calls.append((strategy_type, sub_orders, client_strategy_id))
        return {"strategyId": 123, "clientStrategyId": client_strategy_id, "failureCode": 0}


def test_update_strategy_order_single_leg_without_sub_id_not_auto_numbered():
    tools = AsterMCPTools(
        _ConfigManager(
            {
                "auth_type": "eip712",
                "user": "0x" + "aa" * 20,
                "signer": "0x" + "bb" * 20,
                "private_key": "0x" + "11" * 32,
                "base_url": "https://fapi.asterdex.com",
            }
        )
    )
    fake = _FakeClient()
    tools._get_client = lambda account_id: fake

    with pytest.raises(ValueError) as excinfo:
        tools.update_strategy_order(
            account_id="main",
            strategy_id=7,
            strategy_type="OTO",
            sub_orders=[
                {
                    "securityType": "USDT_FUTURES",
                    "symbol": "BTCUSDT",
                    "side": "SELL",
                    "type": "STOP_MARKET",
                    "stopPrice": "40000",
                    "quantity": "1",
                }
            ],
        )
    assert "strategySubId" in str(excinfo.value)
    assert fake.calls == []


def _make_tools_with_fake_client():
    tools = AsterMCPTools(
        _ConfigManager(
            {
                "auth_type": "eip712",
                "user": "0x" + "aa" * 20,
                "signer": "0x" + "bb" * 20,
                "private_key": "0x" + "11" * 32,
                "base_url": "https://fapi.asterdex.com",
            }
        )
    )
    fake = _FakeClient()
    tools._get_client = lambda account_id: fake
    return tools, fake


def test_update_strategy_order_snake_case_legs_normalized_for_client():
    tools, fake = _make_tools_with_fake_client()
    tools.update_strategy_order(
        account_id="main",
        strategy_id=7,
        strategy_type="OTO",
        sub_orders=[
            {
                "strategy_sub_id": "2",
                "symbol": "BTCUSDT",
                "side": "sell",
                "type": "stop_market",
                "stop_price": "40000",
            }
        ],
    )
    assert len(fake.calls) == 1
    strategy_id, strategy_type, sent = fake.calls[0]
    assert strategy_id == 7
    assert strategy_type == "OTO"
    leg = sent[0]
    assert leg["strategySubId"] == "2"
    assert leg["stopPrice"] == "40000"
    assert leg["side"] == "SELL"
    assert leg["type"] == "STOP_MARKET"
    assert leg["securityType"] == "USDT_FUTURES"
    assert "strategy_sub_id" not in leg
    assert "stop_price" not in leg


def test_update_strategy_order_valid_leg_with_sub_id_passes_through():
    tools, fake = _make_tools_with_fake_client()
    leg_in = {
        "strategySubId": "2",
        "securityType": "USDT_FUTURES",
        "symbol": "BTCUSDT",
        "side": "SELL",
        "type": "STOP_MARKET",
        "stopPrice": "40000",
    }
    tools.update_strategy_order(
        account_id="main",
        strategy_id=7,
        strategy_type="OTO",
        sub_orders=[leg_in],
    )
    assert len(fake.calls) == 1
    _, _, sent = fake.calls[0]
    assert sent[0] == leg_in


def test_normalize_drops_none_values():
    legs = [
        {
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "48000",
            "quantity": "1",
            "reduceOnly": None,
            "price": None,
        }
    ]
    norm = normalize_strategy_legs("OTO", legs)
    assert "reduceOnly" not in norm[0]
    assert "price" not in norm[0]
    assert "null" not in json.dumps(norm)
    assert norm[0]["securityType"] == "USDT_FUTURES"
    assert norm[0]["strategySubId"] == "1"
    assert normalize_strategy_legs("OTO", norm) == norm


def _oto_legs_with_exit_reduce_only(reduce_only):
    entry = {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "quantity": "0.01",
        "price": "50000",
        "timeInForce": "GTC",
    }
    exit_leg = {
        "symbol": "BTCUSDT",
        "side": "SELL",
        "type": "STOP_MARKET",
        "stopPrice": "48000",
        "quantity": "0.01",
        "reduceOnly": reduce_only,
    }
    return [entry, exit_leg]


def test_place_strategy_order_exit_without_reduce_only_raises_no_client_call():
    tools, fake = _make_tools_with_fake_client()
    with pytest.raises(ValueError) as excinfo:
        tools.place_strategy_order(
            account_id="main",
            strategy_type="OTO",
            sub_orders=_oto_legs_with_exit_reduce_only(None),
        )
    assert "reduceOnly" in str(excinfo.value)
    assert fake.calls == []


def test_place_strategy_order_exit_with_reduce_only_true_sends_real_bool():
    tools, fake = _make_tools_with_fake_client()
    tools.place_strategy_order(
        account_id="main",
        strategy_type="OTO",
        sub_orders=_oto_legs_with_exit_reduce_only(True),
    )
    assert len(fake.calls) == 1
    _, sent, _ = fake.calls[0]
    exit_leg = sent[1]
    assert exit_leg["reduceOnly"] is True
    assert "null" not in json.dumps(sent)


def test_update_strategy_order_partial_stop_market_without_reduce_only_accepted():
    tools, fake = _make_tools_with_fake_client()
    tools.update_strategy_order(
        account_id="main",
        strategy_id=7,
        strategy_type="OTO",
        sub_orders=[
            {
                "strategySubId": "2",
                "securityType": "USDT_FUTURES",
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP_MARKET",
                "stopPrice": "40000",
                "quantity": "1",
            }
        ],
    )
    assert len(fake.calls) == 1
    _, _, sent = fake.calls[0]
    assert sent[0]["type"] == "STOP_MARKET"
