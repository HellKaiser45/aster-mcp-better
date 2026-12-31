"""Unit tests: create_order routing (plain / OTO / OTOCO), dry-run and validation."""

import json
import urllib.parse

import pytest

from aster_mcp.tools import AsterMCPTools
from aster_mcp.v3_client import AsterClientV3

TEST_KEY = "0x" + "22" * 32
TEST_SIGNER = "0x" + "bb" * 20
TEST_USER = "0x" + "aa" * 20

EIP712_ACCOUNT = {
    "auth_type": "eip712",
    "user": TEST_USER,
    "signer": TEST_SIGNER,
    "private_key": TEST_KEY,
    "base_url": "https://fapi.asterdex.com",
}


class _ConfigManager:
    def __init__(self, account):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _FakeResponse:
    def __init__(self, json_data=None):
        self.status_code = 200
        self.text = "{}"
        self._json = json_data or {
            "orderId": 1,
            "strategyId": 1,
            "failureCode": 0,
        }

    def json(self):
        return self._json


class _CapturingSession:
    def __init__(self, response=None):
        self.headers = {}
        self.captured = []
        self.response = response or _FakeResponse()

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.captured.append(("GET", url, params))
        return self.response

    def request(self, method, url, data=None, timeout=None, headers=None, **kwargs):
        self.captured.append((method, url, data))
        return self.response


class _NoCallSession(_CapturingSession):
    def get(self, url, *args, **kwargs):
        raise AssertionError("no HTTP call expected")

    def request(self, method, url, *args, **kwargs):
        raise AssertionError("no HTTP call expected")


def _tools_with_session(session=None):
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    client.session = session or _CapturingSession()
    tools._get_client = lambda account_id: client
    return tools, client


def _path(url):
    return urllib.parse.urlparse(url).path


def _signed_params(data):
    encoded = data.rsplit("&signature=", 1)[0]
    return dict(urllib.parse.parse_qsl(encoded))


def _strategy_call(client):
    method, url, data = client.session.captured[0]
    assert method == "POST"
    assert _path(url) == "/fapi/v3/placeStrategyOrder"
    params = _signed_params(data)
    return params["strategyType"], json.loads(params["subOrderList"]), params


# --- no TP/SL: plain single order ------------------------------------------


def test_no_tp_sl_hits_order_endpoint_not_strategy():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
    )
    assert len(client.session.captured) == 1
    method, url, data = client.session.captured[0]
    assert method == "POST"
    assert _path(url) == "/fapi/v3/order"
    assert all("/placeStrategyOrder" not in c[1] for c in client.session.captured)
    params = _signed_params(data)
    assert params["type"] == "LIMIT"


# --- TP only / SL only -> OTO 2 legs ---------------------------------------


def test_tp_only_builds_oto_two_legs_long():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
        take_profit_price=110,
        working_type="MARK_PRICE",
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTO"
    assert len(legs) == 2
    entry, tp = legs
    assert entry["strategySubId"] == "1"
    assert entry["type"] == "LIMIT"
    assert entry["side"] == "BUY"
    assert entry["quantity"] == "1"
    assert entry["price"] == "100"
    assert entry["timeInForce"] == "GTC"
    assert entry["firstDrivenId"] == "1"
    assert entry["firstDrivenOn"] == "FILLED"
    assert entry["firstTrigger"] == "PLACE_ORDER"

    assert tp["strategySubId"] == "2"
    assert tp["type"] == "TAKE_PROFIT_MARKET"
    assert tp["side"] == "SELL"
    assert tp["stopPrice"] == "110"
    assert tp["closePosition"] is True
    assert "quantity" not in tp
    assert "reduceOnly" not in tp
    assert tp["workingType"] == "MARK_PRICE"
    assert "priceProtect" not in tp
    for leg in legs:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"


def test_sl_only_builds_oto_two_legs_short():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="SELL",
        order_type="LIMIT",
        quantity=1,
        price=100,
        stop_loss_price=110,
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTO"
    assert len(legs) == 2
    assert legs[0]["side"] == "SELL"
    sl = legs[1]
    assert sl["type"] == "STOP_MARKET"
    assert sl["side"] == "BUY"
    assert sl["stopPrice"] == "110"
    assert sl["closePosition"] is True


# --- both -> OTOCO 3 legs ---------------------------------------------------


def test_both_tp_and_sl_builds_otoco_three_legs_long():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
        take_profit_price=110,
        stop_loss_price=90,
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTOCO"
    assert len(legs) == 3
    entry, tp, sl = legs
    assert entry["side"] == "BUY"
    assert tp["type"] == "TAKE_PROFIT_MARKET"
    assert tp["side"] == "SELL"
    assert tp["stopPrice"] == "110"
    assert sl["type"] == "STOP_MARKET"
    assert sl["side"] == "SELL"
    assert sl["stopPrice"] == "90"
    for leg in legs:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
        assert leg["firstDrivenOn"] == "FILLED"
        assert leg["firstTrigger"] == "PLACE_ORDER"
        assert leg["secondDrivenOn"] == "NEW"
        assert leg["secondTrigger"] == "PLACE_ORDER"


def test_both_tp_and_sl_builds_otoco_three_legs_short():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="SELL",
        order_type="LIMIT",
        quantity=1,
        price=100,
        take_profit_price=90,
        stop_loss_price=110,
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTOCO"
    assert len(legs) == 3
    assert legs[0]["side"] == "SELL"
    assert legs[1]["side"] == "BUY"
    assert legs[2]["side"] == "BUY"


# --- partial exit -----------------------------------------------------------


def test_exit_quantity_uses_quantity_and_reduce_only_no_close_position():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=1,
        take_profit_price=110,
        exit_quantity=0.4,
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTO"
    tp = legs[1]
    assert tp["quantity"] == "0.4"
    assert tp["reduceOnly"] is True
    assert "closePosition" not in tp


# --- working_type / price_protect / position_side ---------------------------


def test_exit_legs_forward_working_type_position_side():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=1,
        take_profit_price=110,
        stop_loss_price=90,
        working_type="CONTRACT_PRICE",
        position_side="LONG",
    )
    _, legs, _ = _strategy_call(client)
    for leg in legs:
        assert leg["positionSide"] == "LONG"
    for exit_leg in legs[1:]:
        assert exit_leg["workingType"] == "CONTRACT_PRICE"
        assert "priceProtect" not in exit_leg


# --- all 7 entry types accepted ---------------------------------------------


@pytest.mark.parametrize(
    "order_type,extra",
    [
        ("LIMIT", {"price": 100, "time_in_force": "GTC"}),
        ("MARKET", {}),
        ("STOP", {"price": 100, "stop_price": 95, "time_in_force": "GTC"}),
        ("STOP_MARKET", {"stop_price": 95}),
        ("TAKE_PROFIT", {"price": 100, "stop_price": 105, "time_in_force": "GTC"}),
        ("TAKE_PROFIT_MARKET", {"stop_price": 105}),
        (
            "TRAILING_STOP_MARKET",
            {"callback_rate": 1, "activation_price": 99},
        ),
    ],
)
def test_all_seven_entry_types_accepted_with_tp(order_type, extra):
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type=order_type,
        quantity=1,
        take_profit_price=110,
        reduce_only=True,
        **extra,
    )
    strategy_type, legs, _ = _strategy_call(client)
    assert strategy_type == "OTO"
    assert legs[0]["type"] == order_type
    assert legs[1]["type"] == "TAKE_PROFIT_MARKET"


# --- security_type ----------------------------------------------------------


def test_security_type_forwarded_to_strategy_legs():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=1,
        take_profit_price=110,
        security_type="COIN_FUTURES",
    )
    _, legs, _ = _strategy_call(client)
    assert all(leg["securityType"] == "COIN_FUTURES" for leg in legs)


def test_plain_order_non_default_security_type_rejected():
    # W5: security_type only applies when a TP/SL bracket is attached.
    tools, client = _tools_with_session(_NoCallSession())
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            security_type="COIN_FUTURES",
        )
    msg = str(exc.value)
    assert "security_type" in msg
    assert "take_profit_price" in msg or "stop_loss_price" in msg
    assert client.session.captured == []


def test_plain_order_default_security_type_not_sent():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
    )
    method, url, data = client.session.captured[0]
    assert _path(url) == "/fapi/v3/order"
    params = _signed_params(data)
    assert "securityType" not in params


def test_invalid_security_type_rejected():
    tools, _client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            take_profit_price=110,
            security_type="BOGUS",
        )
    assert "security_type" in str(exc.value)


# --- dry_run ----------------------------------------------------------------


def test_dry_run_single_order_issues_zero_http_calls():
    session = _NoCallSession()
    tools, client = _tools_with_session(session)
    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
        dry_run=True,
    )
    assert plan["dry_run"] is True
    assert plan["method"] == "POST"
    assert plan["path"] == "/fapi/v3/order"
    assert plan["payload"]["symbol"] == "BTCUSDT"
    assert plan["payload"]["type"] == "LIMIT"
    assert plan["preflight"] == "skipped_no_cache"
    assert client.session.captured == []


def test_dry_run_bracket_issues_zero_http_calls():
    session = _NoCallSession()
    tools, client = _tools_with_session(session)
    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
        take_profit_price=110,
        stop_loss_price=90,
        dry_run=True,
    )
    assert plan["dry_run"] is True
    assert plan["method"] == "POST"
    assert plan["path"] == "/fapi/v3/placeStrategyOrder"
    assert plan["strategy_type"] == "OTOCO"
    assert len(plan["sub_orders"]) == 3
    assert plan["payload"]["strategyType"] == "OTOCO"
    assert "subOrderList" in plan["payload"]
    assert plan["preflight"] == "skipped_no_cache"
    assert client.session.captured == []


# --- validation errors ------------------------------------------------------


def test_exit_quantity_with_close_position_rejected():
    tools, _client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="STOP_MARKET",
            stop_price=100,
            close_position=True,
            exit_quantity=0.5,
            take_profit_price=110,
        )
    msg = str(exc.value)
    assert "exit_quantity" in msg
    assert "close_position" in msg


def test_exit_quantity_without_tp_sl_rejected():
    tools, _client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            exit_quantity=0.5,
        )
    msg = str(exc.value)
    assert "exit_quantity" in msg
    assert "take_profit_price" in msg or "stop_loss_price" in msg


def test_tp_wrong_side_long_rejected_without_clamping():
    tools, client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            take_profit_price=90,
        )
    msg = str(exc.value)
    assert "take_profit_price" in msg
    assert "above" in msg
    assert client.session.captured == []


def test_tp_equal_to_entry_rejected():
    tools, _client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            take_profit_price=100,
        )
    assert "take_profit_price" in str(exc.value)


def test_sl_wrong_side_short_rejected():
    tools, _client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="SELL",
            order_type="LIMIT",
            quantity=1,
            price=100,
            stop_loss_price=90,
        )
    msg = str(exc.value)
    assert "stop_loss_price" in msg
    assert "above" in msg
