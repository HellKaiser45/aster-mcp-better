"""Unit tests: cancel_orders, replace_strategy_legs and modify_order guidance.

No network; the client is mocked. Journal files live under tmp_path via the
autouse conftest fixture (ASTER_MCP_JOURNAL_PATH).
"""

import copy

import pytest

from aster_mcp.journal import OrderJournal
from aster_mcp.tools import AsterMCPTools

ACCOUNT = {
    "auth_type": "eip712",
    "user": "0x" + "aa" * 20,
    "signer": "0x" + "bb" * 20,
    "private_key": "0x" + "11" * 32,
    "base_url": "https://fapi.asterdex.com",
}


class _ConfigManager:
    def __init__(self, account=ACCOUNT):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _FakeClient:
    def __init__(
        self,
        strategy_response=None,
        strategy_error=None,
        open_orders=None,
        cancel_errors=None,
        update_response=None,
        modify_error=None,
    ):
        self.calls = []
        self.strategy_response = strategy_response
        self.strategy_error = strategy_error
        self.open_orders = open_orders if open_orders is not None else []
        self.cancel_errors = cancel_errors or {}
        self.update_response = update_response or {
            "strategyId": 42,
            "failureCode": 0,
        }
        self.modify_error = modify_error

    def get_strategy_open_order(
        self, strategy_type, strategy_id=None, client_strategy_id=None
    ):
        self.calls.append(
            (
                "get_strategy_open_order",
                strategy_type,
                strategy_id,
                client_strategy_id,
            )
        )
        if self.strategy_error:
            raise RuntimeError(self.strategy_error)
        return self.strategy_response

    def cancel_order(self, symbol, order_id=None, orig_client_order_id=None):
        self.calls.append(("cancel_order", symbol, order_id, orig_client_order_id))
        key = order_id if order_id is not None else orig_client_order_id
        if key in self.cancel_errors:
            raise RuntimeError(self.cancel_errors[key])
        return {"orderId": order_id, "status": "CANCELED"}

    def cancel_all_orders(self, symbol):
        self.calls.append(("cancel_all_orders", symbol))
        return {"code": 200, "msg": "success"}

    def get_open_orders(self, symbol=None):
        self.calls.append(("get_open_orders", symbol))
        return self.open_orders

    def modify_order(
        self,
        symbol,
        quantity,
        price,
        order_id=None,
        orig_client_order_id=None,
        side=None,
    ):
        self.calls.append(("modify_order", symbol, order_id))
        if self.modify_error:
            raise RuntimeError(self.modify_error)
        return {"orderId": order_id, "status": "NEW"}

    def update_strategy_order(self, strategy_id, strategy_type, sub_orders):
        self.calls.append(
            ("update_strategy_order", strategy_id, strategy_type, sub_orders)
        )
        return self.update_response


def _tools(fake):
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: fake
    return tools


def _seed_bracket(account_id="main", symbol="BTCUSDT", **overrides):
    record = {
        "account_id": account_id,
        "symbol": symbol,
        "kind": "bracket",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 0.01,
        "price": 50000,
        "take_profit_price": 52000,
        "stop_loss_price": 48000,
        "strategy_type": "OTOCO",
        "strategy_id": 42,
        "client_strategy_id": "cs42",
        "client_order_id": "co-42",
        "status": "WORKING",
    }
    record.update(overrides)
    OrderJournal().record(record)


def _legs():
    return {
        "strategyId": 42,
        "strategyType": "OTOCO",
        "strategyStatus": "WORKING",
        "subOrders": [
            {
                "strategySubId": 1,
                "orderId": 1,
                "type": "LIMIT",
                "status": "NEW",
                "price": "50000",
                "stopPrice": "0",
                "symbol": "BTCUSDT",
                "side": "BUY",
                "securityType": "USDT_FUTURES",
                "quantity": "0.01",
                "timeInForce": "GTC",
            },
            {
                "strategySubId": 2,
                "orderId": 2,
                "type": "TAKE_PROFIT_MARKET",
                "status": "NEW",
                "stopPrice": "52000",
                "closePosition": True,
                "workingType": "MARK_PRICE",
                "priceProtect": True,
                "symbol": "BTCUSDT",
                "side": "SELL",
                "securityType": "USDT_FUTURES",
            },
            {
                "strategySubId": 3,
                "orderId": 3,
                "type": "STOP_MARKET",
                "status": "NEW",
                "stopPrice": "48000",
                "closePosition": True,
                "workingType": "MARK_PRICE",
                "priceProtect": True,
                "symbol": "BTCUSDT",
                "side": "SELL",
                "securityType": "USDT_FUTURES",
            },
        ],
    }


# --- cancel_orders: bracket path -------------------------------------------


def test_bracket_cancel_issues_one_delete_per_leg():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs(), open_orders=[])
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)

    cancel_calls = [c for c in fake.calls if c[0] == "cancel_order"]
    assert len(cancel_calls) == 3
    assert [c[2] for c in cancel_calls] == [1, 2, 3]
    assert res["overall_status"] == "cancelled"
    assert res["succeeded"] == 3
    assert res["failed"] == 0


def test_bracket_cancel_resolves_by_client_strategy_id():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", client_strategy_id="cs42")
    assert res["overall_status"] == "cancelled"
    query = [c for c in fake.calls if c[0] == "get_strategy_open_order"][0]
    assert query[3] == "cs42"


def test_bracket_cancel_partial_failure_still_cancels_rest():
    _seed_bracket()
    fake = _FakeClient(
        strategy_response=_legs(),
        cancel_errors={2: "leg 2 already filled"},
    )
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)

    cancel_calls = [c for c in fake.calls if c[0] == "cancel_order"]
    assert len(cancel_calls) == 3  # the failure on leg 2 did not abort leg 3
    assert res["overall_status"] == "partial_failure"
    assert res["succeeded"] == 2
    assert res["failed"] == 1
    failed = [r for r in res["results"] if r["status"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["leg"]["order_id"] == 2
    assert "already filled" in failed[0]["error"]


def test_bracket_cancel_dry_run_returns_leg_actions_without_cancelling():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42, dry_run=True)

    assert res["dry_run"] is True
    order_ids = [a["params"]["orderId"] for a in res["actions"]]
    assert order_ids == ["1", "2", "3"]
    assert all(a["method"] == "DELETE" for a in res["actions"])
    assert all(a["path"] == "/fapi/v3/order" for a in res["actions"])
    # No cancel was issued (the read query to resolve legs is allowed).
    assert not any(
        c[0] in ("cancel_order", "cancel_all_orders") for c in fake.calls
    )


# --- cancel_orders: single / all / dry_run ---------------------------------


def test_dry_run_order_id_issues_zero_http_calls():
    fake = _FakeClient()
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", order_id=99, dry_run=True)
    assert fake.calls == []
    assert res["dry_run"] is True
    action = res["actions"][0]
    assert action["method"] == "DELETE"
    assert action["path"] == "/fapi/v3/order"
    assert action["params"] == {"symbol": "BTCUSDT", "orderId": "99"}


def test_cancel_by_order_id():
    fake = _FakeClient()
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTC/USDT", order_id=7)
    assert any(c[0] == "cancel_order" and c[2] == 7 for c in fake.calls)
    assert res["overall_status"] == "cancelled"
    assert res["selector"] == "order_id"
    assert res["results"][0]["path"] == "/fapi/v3/order"


def test_cancel_by_client_order_id():
    fake = _FakeClient()
    tools = _tools(fake)
    tools.cancel_orders("main", "BTCUSDT", client_order_id="cid-1")
    call = [c for c in fake.calls if c[0] == "cancel_order"][0]
    assert call[3] == "cid-1"


def test_cancel_all_path():
    fake = _FakeClient()
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", cancel_all=True)
    assert any(c[0] == "cancel_all_orders" for c in fake.calls)
    assert res["selector"] == "cancel_all"
    assert res["results"][0]["path"] == "/fapi/v3/allOpenOrders"
    assert res["overall_status"] == "cancelled"


def test_requires_exactly_one_selector():
    fake = _FakeClient()
    tools = _tools(fake)
    with pytest.raises(ValueError):
        tools.cancel_orders("main", "BTCUSDT")
    with pytest.raises(ValueError):
        tools.cancel_orders("main", "BTCUSDT", order_id=1, cancel_all=True)


def test_final_state_requery_present():
    _seed_bracket()
    fake = _FakeClient(
        strategy_response=_legs(),
        open_orders=[{"orderId": 1, "symbol": "BTCUSDT", "status": "NEW"}],
    )
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)
    assert any(c[0] == "get_open_orders" for c in fake.calls)
    assert res["still_open_count"] == 1
    assert res["still_open"][0]["orderId"] == 1
    assert res["open_orders_error"] is None


# --- cancel_orders: unresolved strategy ------------------------------------


def test_unresolved_strategy_returns_clear_error():
    fake = _FakeClient()
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=999)
    assert res["resolved"] is False
    assert res["status"] == "unresolved"
    assert "order_id" in res["hint"]
    assert "list_known_orders" in res["hint"]
    assert not any(c[0] == "cancel_order" for c in fake.calls)


def test_strategy_query_failure_returns_unresolved():
    _seed_bracket()
    fake = _FakeClient(strategy_error="weight limit exceeded")
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)
    assert res["status"] == "unresolved"
    assert "weight limit exceeded" in res["error"]
    assert not any(c[0] == "cancel_order" for c in fake.calls)


def test_unresolved_strategy_without_journal_or_type():
    fake = _FakeClient()
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=1234)
    assert res["status"] == "unresolved"
    assert "strategy_type" in res["error"]


# --- replace_strategy_legs -------------------------------------------------


def test_replace_strategy_legs_rebuilds_and_sends_new_price():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.replace_strategy_legs(
        "main", "BTCUSDT", new_price=51500, strategy_id=42, role="take_profit"
    )

    updates = [c for c in fake.calls if c[0] == "update_strategy_order"]
    assert len(updates) == 1
    _, sid, stype, sub_orders = updates[0]
    assert sid == 42
    assert stype == "OTOCO"
    leg = sub_orders[0]
    assert leg["strategySubId"] == "2"
    assert leg["type"] == "TAKE_PROFIT_MARKET"
    assert leg["stopPrice"] == "51500"
    # existing fields preserved as real booleans
    assert leg["closePosition"] is True
    assert leg["workingType"] == "MARK_PRICE"
    assert "priceProtect" not in leg
    assert leg["side"] == "SELL"
    assert leg["securityType"] == "USDT_FUTURES"
    # non-leg fields from the live response are stripped
    assert "orderId" not in leg
    assert "status" not in leg
    assert res["new_price"] == 51500
    assert res["old_price"] == 52000.0
    assert res["role"] == "take_profit"


def test_rebuilt_update_leg_from_live_leg_with_price_protect_false_drops_it():
    _seed_bracket()
    response = _legs()
    # Live read-back carries priceProtect: false on every leg.
    for leg in response["subOrders"]:
        leg["priceProtect"] = False
    fake = _FakeClient(strategy_response=response)
    tools = _tools(fake)
    tools.replace_strategy_legs(
        "main", "BTCUSDT", new_price=51500, strategy_id=42, role="take_profit"
    )
    updates = [c for c in fake.calls if c[0] == "update_strategy_order"]
    assert len(updates) == 1
    rebuilt = updates[0][3][0]
    assert rebuilt["stopPrice"] == "51500"
    assert "priceProtect" not in rebuilt


def test_replace_strategy_legs_by_sub_id():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.replace_strategy_legs(
        "main", "BTCUSDT", new_price=47000, strategy_id=42, strategy_sub_id=3
    )
    updates = [c for c in fake.calls if c[0] == "update_strategy_order"]
    assert updates[0][3][0]["strategySubId"] == "3"
    assert updates[0][3][0]["stopPrice"] == "47000"
    assert res["role"] == "stop_loss"


def test_replace_strategy_legs_dry_run_sends_nothing():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.replace_strategy_legs(
        "main",
        "BTCUSDT",
        new_price=51500,
        strategy_id=42,
        strategy_sub_id=2,
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert res["leg"]["stopPrice"] == "51500"
    assert res["payload"]["subOrderList"][0]["strategySubId"] == 2
    assert res["path"] == "/fapi/v3/updateStrategyOrder"
    assert not any(c[0] == "update_strategy_order" for c in fake.calls)


def test_replace_unknown_role_lists_roles_present():
    _seed_bracket()
    response = {
        "strategyId": 42,
        "strategyType": "OTO",
        "subOrders": [
            {
                "strategySubId": 1,
                "orderId": 1,
                "type": "LIMIT",
                "side": "BUY",
                "symbol": "BTCUSDT",
                "securityType": "USDT_FUTURES",
                "quantity": "0.01",
                "price": "50000",
                "timeInForce": "GTC",
                "status": "NEW",
            },
            {
                "strategySubId": 2,
                "orderId": 2,
                "type": "TAKE_PROFIT_MARKET",
                "side": "SELL",
                "symbol": "BTCUSDT",
                "securityType": "USDT_FUTURES",
                "stopPrice": "52000",
                "closePosition": "true",
                "status": "NEW",
            },
        ],
    }
    fake = _FakeClient(strategy_response=response)
    tools = _tools(fake)
    with pytest.raises(ValueError) as exc:
        tools.replace_strategy_legs(
            "main", "BTCUSDT", new_price=100, strategy_id=42, role="stop_loss"
        )
    msg = str(exc.value)
    assert "stop_loss" in msg
    assert "take_profit" in msg


def test_replace_validates_via_order_rules_before_update():
    _seed_bracket()
    response = _legs()
    # Invalid live leg: closePosition=true together with quantity.
    response["subOrders"][1]["quantity"] = "0.01"
    fake = _FakeClient(strategy_response=response)
    tools = _tools(fake)
    with pytest.raises(ValueError) as exc:
        tools.replace_strategy_legs(
            "main", "BTCUSDT", new_price=51500, strategy_id=42, role="take_profit"
        )
    msg = str(exc.value)
    assert "closePosition" in msg or "quantity" in msg
    assert not any(c[0] == "update_strategy_order" for c in fake.calls)


# --- modify_order error guidance -------------------------------------------


def test_modify_order_error_names_replace_strategy_legs_and_keeps_api_message():
    api_msg = (
        "Aster API 400 on PUT /fapi/v3/order: "
        '{"code": -2011, "msg": "Only LIMIT orders can be modified"}'
    )
    fake = _FakeClient(modify_error=api_msg)
    tools = _tools(fake)
    with pytest.raises(RuntimeError) as exc:
        tools.modify_order("main", "BTCUSDT", 1, 100, order_id=5)
    msg = str(exc.value)
    assert api_msg in msg
    assert "LIMIT-only" in msg
    assert "replace_strategy_legs" in msg
    assert "cancel_orders" in msg
    assert "create_order" in msg


# --- B2: literal doc strategyOpenOrder example -----------------------------

DOC_STRATEGY_OPEN_ORDER = {
    "strategyId": 123456789,
    "clientStrategyId": "myStrategy1",
    "strategyType": "OTO",
    "strategyStatus": "WORKING",
    "bookTime": 1699900000000,
    "updateTime": 1699900001000,
    "subOrders": [
        {
            "strategyId": 123456789,
            "orderId": 987654321,
            "clientOrderId": "myOrder1",
            "status": "NEW",
            "strategySubId": 1,
            "firstDrivenId": 0,
            "firstDrivenOn": "",
            "firstTrigger": "",
            "secondDrivenId": 0,
            "secondDrivenOn": "",
            "secondTrigger": "",
            "securityType": "FUTURE",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "positionSide": "LONG",
            "type": "LIMIT",
            "timeInForce": "GTC",
            "quantity": "0.001",
            "reduceOnly": False,
            "closePosition": False,
            "price": "50000",
            "avgPrice": "0",
            "priceProtect": False,
            "stopPrice": "0",
            "activatePrice": None,
            "callbackRate": None,
            "workingType": "CONTRACT_PRICE",
            "triggerTime": 0,
        }
    ],
}


def _doc_derived_otoco_response():
    """Doc example leg plus OTOCO exit legs cloned from the same shape."""
    base = copy.deepcopy(DOC_STRATEGY_OPEN_ORDER["subOrders"][0])
    entry = base
    tp = copy.deepcopy(base)
    tp.update(
        {
            "strategySubId": 2,
            "orderId": 987654322,
            "clientOrderId": "myOrder2",
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "stopPrice": "52000",
        }
    )
    tp.pop("price", None)
    sl = copy.deepcopy(base)
    sl.update(
        {
            "strategySubId": 3,
            "orderId": 987654323,
            "clientOrderId": "myOrder3",
            "type": "STOP_MARKET",
            "side": "SELL",
            "stopPrice": "48000",
        }
    )
    sl.pop("price", None)
    return {
        "strategyId": 123456789,
        "clientStrategyId": "myStrategy1",
        "strategyType": "OTOCO",
        "strategyStatus": "WORKING",
        "bookTime": 1699900000000,
        "updateTime": 1699900001000,
        "subOrders": [entry, tp, sl],
    }


def test_replace_strategy_legs_from_literal_doc_fixture():
    _seed_bracket(
        strategy_id=123456789,
        client_strategy_id="myStrategy1",
        strategy_type="OTOCO",
        security_type="COIN_FUTURES",
    )
    fake = _FakeClient(strategy_response=_doc_derived_otoco_response())
    tools = _tools(fake)
    res = tools.replace_strategy_legs(
        "main", "BTCUSDT", new_price=51500, strategy_id=123456789,
        role="take_profit",
    )
    updates = [c for c in fake.calls if c[0] == "update_strategy_order"]
    assert len(updates) == 1
    leg = updates[0][3][0]
    assert leg["strategySubId"] == "2"
    assert leg["type"] == "TAKE_PROFIT_MARKET"
    assert leg["stopPrice"] == "51500"
    # response vocabulary FUTURE normalised via journal security_type
    assert leg["securityType"] == "COIN_FUTURES"
    # empty/zero trigger wiring from the response is skipped
    for key in (
        "firstDrivenId",
        "firstDrivenOn",
        "firstTrigger",
        "secondDrivenId",
        "secondDrivenOn",
        "secondTrigger",
    ):
        assert key not in leg
    assert res["role"] == "take_profit"


def test_replace_strategy_legs_normalises_future_to_usdt_futures():
    _seed_bracket(
        strategy_id=123456789,
        client_strategy_id="myStrategy1",
        strategy_type="OTOCO",
        security_type=None,
    )
    fake = _FakeClient(strategy_response=_doc_derived_otoco_response())
    tools = _tools(fake)
    tools.replace_strategy_legs(
        "main", "BTCUSDT", new_price=47000, strategy_id=123456789,
        role="stop_loss",
    )
    updates = [c for c in fake.calls if c[0] == "update_strategy_order"]
    assert updates[0][3][0]["securityType"] == "USDT_FUTURES"


# --- B4: cancel journal record must not break strategy_type resolution -----


def test_bracket_resolves_again_after_cancel_record():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs(), open_orders=[])
    tools = _tools(fake)
    first = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)
    assert first["overall_status"] == "cancelled"

    rows = OrderJournal().latest_for("main", "BTCUSDT")
    assert any(r.get("kind") == "cancel" for r in rows)

    second = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)
    assert second.get("resolved") is not False
    assert second.get("status") != "unresolved"
    assert second["overall_status"] == "cancelled"


# --- B5: terminal legs are skipped, not cancelled --------------------------


def test_cancel_skips_terminal_leg_and_counts_remaining_as_success():
    _seed_bracket()
    legs = _legs()
    legs["subOrders"][0]["status"] = "FILLED"  # entry already filled
    fake = _FakeClient(strategy_response=legs, open_orders=[])
    tools = _tools(fake)
    res = tools.cancel_orders("main", "BTCUSDT", strategy_id=42)

    cancel_calls = [c for c in fake.calls if c[0] == "cancel_order"]
    assert len(cancel_calls) == 2
    assert [c[2] for c in cancel_calls] == [2, 3]
    assert res["overall_status"] == "cancelled"
    assert res["succeeded"] == 2
    assert res["failed"] == 0
    skipped = res["skipped_already_terminal"]
    assert len(skipped) == 1
    assert skipped[0]["order_id"] == 1
    assert skipped[0]["status"] == "FILLED"
