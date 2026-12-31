"""Unit tests for the four audit-driven fixes (chase, batch cap, bracket, tif)."""

import json

import pytest

from aster_mcp.journal import OrderJournal
from aster_mcp.order_rules import (
    OrderSpecError,
    validate_chase_offset_type,
    validate_futures_order,
    validate_spot_order,
)
from aster_mcp.spot_v3_client import AsterSpotClientV3
from aster_mcp.tools import AsterMCPTools
from aster_mcp.v3_client import AsterClientV3, build_create_order_params

EIP712_ACCOUNT = {
    "auth_type": "eip712",
    "user": "0x" + "aa" * 20,
    "signer": "0x" + "bb" * 20,
    "private_key": "0x" + "11" * 32,
    "base_url": "https://fapi.asterdex.com",
}


class _ConfigManager:
    def __init__(self, account=EIP712_ACCOUNT):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _ChaseFakeClient:
    def __init__(self, response=None):
        self.calls = []
        self.response = response or {
            "strategyId": 321,
            "clientStrategyId": "ch1",
            "strategyStatus": "NEW",
        }

    def place_chase_order(self, **kwargs):
        self.calls.append(kwargs)
        return self.response

    def get_open_orders(self, symbol=None):
        return []


class _StrategyFakeClient:
    def __init__(self):
        self.calls = []

    def place_strategy_order(self, strategy_type, sub_orders, client_strategy_id=None):
        self.calls.append(
            {
                "strategy_type": strategy_type,
                "sub_orders": sub_orders,
                "client_strategy_id": client_strategy_id,
            }
        )
        return {
            "strategyId": 55,
            "clientStrategyId": "cs55",
            "strategyStatus": "WORKING",
            "failureCode": 0,
        }


class _PlainFakeClient:
    def __init__(self):
        self.calls = []

    def create_order(self, **kwargs):
        self.calls.append(kwargs)
        return {"orderId": 1, "status": "NEW"}


def _tools_with(fake):
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: fake
    return tools


# --- FIX 1(a): chase journaling --------------------------------------------


def test_place_chase_order_journals_strategy_ids():
    fake = _ChaseFakeClient()
    tools = _tools_with(fake)
    tools.place_chase_order(
        account_id="main",
        symbol="BTC/USDT",
        side="buy",
        quantity=0.5,
        quantity_unit="BASE",
        chase_offset=1.0,
        client_strategy_id="ch1",
    )
    assert fake.calls[0]["symbol"] == "BTCUSDT"
    rows = OrderJournal().latest_for("main", "BTCUSDT")
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "chase"
    assert row["strategy_type"] == "CHASE"
    assert row["strategy_id"] == 321
    assert row["client_strategy_id"] == "ch1"
    assert row["side"] == "BUY"
    assert row["quantity"] == 0.5
    assert row["symbol"] == "BTCUSDT"


def test_known_order_list_and_status_show_chase():
    fake = _ChaseFakeClient()
    tools = _tools_with(fake)
    tools.place_chase_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        quantity=1,
        client_strategy_id="ch1",
    )
    known = tools.list_known_orders("main", "BTCUSDT")
    assert known and known[0]["kind"] == "chase"
    assert known[0]["strategy_id"] == 321
    status = tools.get_order_status("main", "BTCUSDT")
    assert status["chases"] and status["chases"][0]["strategy_id"] == 321


def test_chase_journal_never_writes_credentials():
    fake = _ChaseFakeClient()
    tools = _tools_with(fake)
    tools.place_chase_order(
        account_id="main", symbol="BTCUSDT", side="BUY", quantity=1
    )
    text = OrderJournal().path.read_text(encoding="utf-8")
    assert "private_key" not in text
    assert "0x" + "11" * 32 not in text


# --- FIX 1(c): PERCENTAGE offset type rejected ------------------------------


def test_chase_offset_type_percentage_rejected_locally():
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: (_ for _ in ()).throw(
        AssertionError("client must not be called")
    )
    with pytest.raises(ValueError) as exc:
        tools.place_chase_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            quantity=1,
            chase_offset_type="PERCENTAGE",
        )
    msg = str(exc.value)
    assert "PERCENTAGE" in msg
    assert "ABSOLUTE" in msg


def test_max_chase_offset_type_percentage_accepted_reaches_client():
    fake = _ChaseFakeClient()
    tools = _tools_with(fake)
    tools.place_chase_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        quantity=1,
        max_chase_offset_type="PERCENTAGE",
    )
    assert len(fake.calls) == 1
    assert fake.calls[0]["max_chase_offset_type"] == "PERCENTAGE"


def test_validate_chase_offset_type_absolute_ok_percentage_rejected():
    validate_chase_offset_type("chase_offset_type", "ABSOLUTE")
    validate_chase_offset_type("chase_offset_type", None)
    with pytest.raises(OrderSpecError) as exc:
        validate_chase_offset_type("chase_offset_type", "PERCENTAGE")
    assert "ABSOLUTE" in str(exc.value)


# --- FIX 2: batch cap of 5 --------------------------------------------------


def test_tools_batch_more_than_five_rejected_before_http():
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: (_ for _ in ()).throw(
        AssertionError("client must not be called")
    )
    orders = [
        {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "1"}
        for _ in range(6)
    ]
    with pytest.raises(ValueError) as exc:
        tools.place_batch_orders("main", orders)
    msg = str(exc.value)
    assert "5" in msg
    assert "6" in msg


def test_client_batch_more_than_five_rejected_before_http():
    client = AsterClientV3(
        user=EIP712_ACCOUNT["user"],
        signer=EIP712_ACCOUNT["signer"],
        private_key=EIP712_ACCOUNT["private_key"],
    )
    orders = [
        {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "1"}
        for _ in range(6)
    ]
    with pytest.raises(ValueError) as exc:
        client.place_batch_orders(orders)
    assert "5" in str(exc.value)
    assert "6" in str(exc.value)


def test_tools_batch_of_five_is_accepted():
    class _BatchClient:
        def __init__(self):
            self.calls = []

        def place_batch_orders(self, orders):
            self.calls.append(orders)
            return {"ok": True}

    fake = _BatchClient()
    tools = _tools_with(fake)
    orders = [
        {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "1"}
        for _ in range(5)
    ]
    tools.place_batch_orders("main", orders)
    assert len(fake.calls) == 1


# --- FIX 3(a): conditional entry workingType forwarding ---------------------


def test_conditional_entry_forwards_working_type():
    fake = _StrategyFakeClient()
    tools = _tools_with(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="STOP",
        quantity=1,
        price=100,
        stop_price=95,
        take_profit_price=110,
        working_type="CONTRACT_PRICE",
        preflight=False,
    )
    entry = fake.calls[0]["sub_orders"][0]
    assert entry["type"] == "STOP"
    assert entry["workingType"] == "CONTRACT_PRICE"


def test_conditional_entry_without_working_type_leaves_it_unset():
    fake = _StrategyFakeClient()
    tools = _tools_with(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="STOP",
        quantity=1,
        price=100,
        stop_price=95,
        take_profit_price=110,
        preflight=False,
    )
    entry = fake.calls[0]["sub_orders"][0]
    assert "workingType" not in entry
    for exit_leg in fake.calls[0]["sub_orders"][1:]:
        assert exit_leg["workingType"] == "MARK_PRICE"


def test_limit_entry_does_not_get_working_type():
    fake = _StrategyFakeClient()
    tools = _tools_with(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
        take_profit_price=110,
        working_type="CONTRACT_PRICE",
        preflight=False,
    )
    entry = fake.calls[0]["sub_orders"][0]
    assert "workingType" not in entry
    for exit_leg in fake.calls[0]["sub_orders"][1:]:
        assert exit_leg["workingType"] == "CONTRACT_PRICE"


def test_cross_rules_allow_working_type_on_conditional_reject_on_limit_market():
    base = {"symbol": "BTCUSDT", "side": "BUY"}
    validate_futures_order(
        "STOP_MARKET",
        {**base, "stopPrice": "90", "quantity": "1", "workingType": "MARK_PRICE"},
    )
    for ot, extra in (
        ("LIMIT", {"price": "100", "quantity": "1", "timeInForce": "GTC"}),
        ("MARKET", {"quantity": "1"}),
    ):
        with pytest.raises(OrderSpecError) as exc:
            validate_futures_order(ot, {**base, **extra, "workingType": "MARK_PRICE"})
        assert "workingType" in str(exc.value)


# --- FIX 4: timeInForce on MARKET / *_MARKET -------------------------------


def test_futures_market_rejects_any_time_in_force():
    for tif in ("HIDDEN", "GTC", "IOC", "GTX"):
        with pytest.raises(OrderSpecError) as exc:
            validate_futures_order(
                "MARKET",
                {
                    "symbol": "BTCUSDT",
                    "side": "BUY",
                    "quantity": "1",
                    "timeInForce": tif,
                },
            )
        assert "market orders take no timeInForce" in str(exc.value)


def test_tools_market_with_time_in_force_rejected():
    fake = _PlainFakeClient()
    tools = _tools_with(fake)
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            time_in_force="HIDDEN",
            preflight=False,
        )
    assert "market orders take no timeInForce" in str(exc.value)
    assert fake.calls == []


def test_tools_market_default_time_in_force_allowed():
    fake = _PlainFakeClient()
    tools = _tools_with(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=1,
        preflight=False,
    )
    assert len(fake.calls) == 1


def test_build_create_order_params_market_rejects_time_in_force():
    with pytest.raises(ValueError) as exc:
        build_create_order_params(
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            time_in_force="HIDDEN",
        )
    assert "market orders take no timeInForce" in str(exc.value)


def test_market_types_accept_only_gtc():
    for ot, extra in (
        ("STOP_MARKET", {"stopPrice": "90"}),
        ("TAKE_PROFIT_MARKET", {"stopPrice": "110"}),
        ("TRAILING_STOP_MARKET", {"callbackRate": "1"}),
    ):
        ok = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "1", **extra}
        validate_futures_order(ot, {**ok, "timeInForce": "GTC"})
        with pytest.raises(OrderSpecError) as exc:
            validate_futures_order(ot, {**ok, "timeInForce": "IOC"})
        assert "timeInForce" in str(exc.value)


def test_hidden_remains_valid_only_for_limit_and_conditional_price_types():
    validate_futures_order(
        "LIMIT",
        {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "quantity": "1",
            "price": "100",
            "timeInForce": "HIDDEN",
        },
    )


def test_spot_market_rejects_time_in_force():
    for tif in ("HIDDEN", "GTC"):
        with pytest.raises(OrderSpecError) as exc:
            validate_spot_order(
                "MARKET",
                {
                    "symbol": "BTCUSDT",
                    "side": "BUY",
                    "quantity": "1",
                    "timeInForce": tif,
                },
            )
        assert "market orders take no timeInForce" in str(exc.value)


def test_spot_limit_hidden_valid():
    validate_spot_order(
        "LIMIT",
        {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "quantity": "1",
            "price": "100",
            "timeInForce": "HIDDEN",
        },
    )


def test_spot_client_market_rejects_time_in_force():
    client = AsterSpotClientV3(
        user=EIP712_ACCOUNT["user"],
        signer=EIP712_ACCOUNT["signer"],
        private_key=EIP712_ACCOUNT["private_key"],
    )
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "BTCUSDT", "BUY", "MARKET", quantity=1, time_in_force="HIDDEN"
        )
    assert "market orders take no timeInForce" in str(exc.value)


# --- Surface/schema consistency ---------------------------------------------


def test_chase_gotcha_describes_journal_and_no_chase_strategy_query():
    from aster_mcp.surface import GOTCHAS

    text = GOTCHAS[("chase_order", "PLACE")]
    assert "journal" in text.lower()
    assert "order_id" in text
    assert "CHASE" in text
    assert "strategy_get" in text and "order_cancel" in text


def test_order_place_description_mentions_trailing_exit_route():
    from aster_mcp.surface import TOOL_META

    short = TOOL_META["order_place"].short
    assert len(short) <= 160
    assert "trailing" in short.lower()
    assert "strategy_place" in short
