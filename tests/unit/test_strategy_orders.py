"""Unit tests: strategy (bracket) order tools. No network; client is mocked."""

import pytest

from aster_mcp.tools import AsterMCPTools


class _ConfigManager:
    def __init__(self, account):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


EIP712_ACCOUNT = {
    "auth_type": "eip712",
    "user": "0x" + "aa" * 20,
    "signer": "0x" + "bb" * 20,
    "private_key": "0x" + "11" * 32,
    "base_url": "https://fapi.asterdex.com",
}


class _FakeClient:
    def __init__(self, response=None):
        self.calls = []
        if response is None:
            response = {"strategyId": 123, "clientStrategyId": "cs1", "failureCode": 0}
        self.response = response

    def place_strategy_order(self, strategy_type, sub_orders, client_strategy_id=None):
        self.calls.append(
            {
                "method": "place_strategy_order",
                "strategy_type": strategy_type,
                "sub_orders": sub_orders,
                "client_strategy_id": client_strategy_id,
            }
        )
        return self.response

    def update_strategy_order(self, strategy_id, strategy_type, sub_orders):
        self.calls.append(
            {
                "method": "update_strategy_order",
                "strategy_id": strategy_id,
                "strategy_type": strategy_type,
                "sub_orders": sub_orders,
            }
        )
        return self.response

    def get_strategy_open_order(self, strategy_type, strategy_id=None, client_strategy_id=None):
        self.calls.append(
            {
                "method": "get_strategy_open_order",
                "strategy_type": strategy_type,
                "strategy_id": strategy_id,
                "client_strategy_id": client_strategy_id,
            }
        )
        return self.response

    def get_strategy_history_order(
        self,
        strategy_type,
        strategy_id=None,
        client_strategy_id=None,
        start_time=None,
        end_time=None,
        limit=500,
    ):
        self.calls.append(
            {
                "method": "get_strategy_history_order",
                "strategy_type": strategy_type,
                "strategy_id": strategy_id,
                "client_strategy_id": client_strategy_id,
                "start_time": start_time,
                "end_time": end_time,
                "limit": limit,
            }
        )
        return self.response


def _tools_with_client(fake):
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    tools._get_client = lambda account_id: fake
    return tools


# --- create_order bracket routing: OTOCO -----------------------------------


def test_bracket_both_tp_and_sl_builds_otoco_three_legs():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    tools.create_order(
        account_id="main",
        symbol="BTC/USDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.01,
        price=50000,
        take_profit_price=52000,
        stop_loss_price=48000,
        working_type="MARK_PRICE",
        client_strategy_id="my_bracket",
    )

    call = fake.calls[0]
    assert call["method"] == "place_strategy_order"
    assert call["strategy_type"] == "OTOCO"
    assert call["client_strategy_id"] == "my_bracket"

    legs = call["sub_orders"]
    assert len(legs) == 3

    # Sequential strategySubId + securityType on every leg.
    for idx, leg in enumerate(legs):
        assert leg["strategySubId"] == str(idx + 1)
        assert leg["securityType"] == "USDT_FUTURES"
        assert leg["symbol"] == "BTCUSDT"

    entry = legs[0]
    assert entry["type"] == "LIMIT"
    assert entry["side"] == "BUY"
    assert entry["quantity"] == "0.01"
    assert entry["price"] == "50000"
    assert entry["timeInForce"] == "GTC"

    tp = legs[1]
    assert tp["type"] == "TAKE_PROFIT_MARKET"
    assert tp["side"] == "SELL"
    assert tp["stopPrice"] == "52000"
    assert tp["closePosition"] is True
    assert "quantity" not in tp
    assert tp["workingType"] == "MARK_PRICE"
    assert "priceProtect" not in tp

    sl = legs[2]
    assert sl["type"] == "STOP_MARKET"
    assert sl["side"] == "SELL"
    assert sl["stopPrice"] == "48000"
    assert sl["closePosition"] is True
    assert "quantity" not in sl
    assert sl["workingType"] == "MARK_PRICE"
    assert "priceProtect" not in sl

    # Every leg carries both driven ids and the server-default On/Trigger half.
    for leg in legs:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
        assert leg["firstDrivenOn"] == "FILLED"
        assert leg["firstTrigger"] == "PLACE_ORDER"
        assert leg["secondDrivenOn"] == "NEW"
        assert leg["secondTrigger"] == "PLACE_ORDER"


def test_bracket_sell_entry_exits_are_buy():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="SELL",
        order_type="MARKET",
        quantity=1,
        take_profit_price=90,
        stop_loss_price=110,
    )
    legs = fake.calls[0]["sub_orders"]
    assert legs[0]["side"] == "SELL"
    assert legs[0]["type"] == "MARKET"
    assert "price" not in legs[0]
    assert "timeInForce" not in legs[0]
    assert legs[1]["side"] == "BUY"
    assert legs[2]["side"] == "BUY"


# --- create_order bracket routing: OTO -------------------------------------


def test_bracket_only_sl_builds_oto_two_legs():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=0.5,
        stop_loss_price=40000,
    )
    call = fake.calls[0]
    assert call["strategy_type"] == "OTO"
    legs = call["sub_orders"]
    assert len(legs) == 2
    assert legs[1]["type"] == "STOP_MARKET"
    assert legs[1]["stopPrice"] == "40000"
    assert legs[1]["side"] == "SELL"
    assert "quantity" not in legs[1]
    for leg in legs:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"


def test_exit_quantity_requires_tp_or_sl():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            exit_quantity=0.5,
        )
    assert "exit_quantity" in str(exc.value)
    assert fake.calls == []


def test_bracket_limit_requires_price():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError):
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            stop_loss_price=90,
        )


@pytest.mark.parametrize("tif", ["IOC", "FOK"])
def test_bracket_rejects_ioc_and_fok(tif):
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            stop_loss_price=90,
            time_in_force=tif,
        )
    assert tif in str(exc.value)


# --- failureCode on HTTP 200 -----------------------------------------------


def test_place_failure_code_on_200_raises_with_code():
    fake = _FakeClient(
        response={
            "strategyId": 0,
            "failureCode": -4142,
            "failureReason": "exit leg would trigger immediately",
        }
    )
    tools = _tools_with_client(fake)
    with pytest.raises(RuntimeError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            take_profit_price=90,
        )
    assert "-4142" in str(exc.value)
    assert "trigger immediately" in str(exc.value)


def test_update_failure_code_in_list_on_200_raises_with_code():
    fake = _FakeClient(
        response=[
            {"strategyId": 7, "updatedSubOrder": 1, "failureCode": 0},
            {
                "strategyId": 7,
                "updatedSubOrder": 2,
                "failureCode": -4142,
                "failureReason": "bad trigger",
            },
        ]
    )
    tools = _tools_with_client(fake)
    with pytest.raises(RuntimeError) as exc:
        tools.update_strategy_order(
            account_id="main",
            strategy_id=7,
            strategy_type="OTO",
            sub_orders=[
                {
                    "strategySubId": "1",
                    "securityType": "USDT_FUTURES",
                    "symbol": "BTCUSDT",
                    "side": "SELL",
                    "type": "STOP_MARKET",
                    "stopPrice": "40000",
                    "quantity": "1",
                }
            ],
        )
    assert "-4142" in str(exc.value)


def test_update_strategy_order_allows_partial_stop_price_only_update():
    fake = _FakeClient(response=[{"strategyId": 7, "failureCode": 0}])
    tools = _tools_with_client(fake)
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
                "type": "STOP",
                "stopPrice": "40000",
            }
        ],
    )
    call = fake.calls[0]
    assert call["method"] == "update_strategy_order"
    assert call["sub_orders"][0]["stopPrice"] == "40000"


def test_place_zero_failure_code_string_is_success():
    fake = _FakeClient(response={"strategyId": 5, "failureCode": "0"})
    tools = _tools_with_client(fake)
    resp = tools.place_strategy_order(
        account_id="main",
        strategy_type="OTO",
        sub_orders=[
            {
                "strategySubId": "1",
                "securityType": "USDT_FUTURES",
                "symbol": "BTCUSDT",
                "side": "BUY",
                "type": "MARKET",
                "quantity": "1",
            },
            {
                "strategySubId": "2",
                "securityType": "USDT_FUTURES",
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP_MARKET",
                "stopPrice": "90",
                "quantity": "1",
                "reduceOnly": True,
            },
        ],
    )
    assert resp["strategyId"] == 5


# --- place_strategy_order validation ---------------------------------------


def test_place_strategy_order_cardinality_validation():
    fake = _FakeClient()
    tools = _tools_with_client(fake)

    two_legs = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "quantity": "1",
        },
        {
            "strategySubId": "2",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "90",
            "quantity": "1",
            "reduceOnly": True,
        },
    ]
    # OTO with 2 is fine.
    tools.place_strategy_order("main", "OTO", two_legs)
    # OTOCO with 2 is rejected.
    with pytest.raises(ValueError):
        tools.place_strategy_order("main", "OTOCO", two_legs)
    # OTO with 3 is rejected.
    three_legs = two_legs + [
        {
            "strategySubId": "3",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": "95",
            "quantity": "1",
            "reduceOnly": True,
        }
    ]
    with pytest.raises(ValueError):
        tools.place_strategy_order("main", "OTO", three_legs)


def test_place_strategy_order_requires_mandatory_fields():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    legs = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "quantity": "1",
        },
        {
            "strategySubId": "2",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "SELL",
            # missing "type"
        },
    ]
    with pytest.raises(ValueError):
        tools.place_strategy_order("main", "OTO", legs)


def test_place_strategy_order_rejects_non_sequential_sub_ids():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    legs = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "quantity": "1",
        },
        {
            "strategySubId": "3",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "90",
            "quantity": "1",
        },
    ]
    with pytest.raises(ValueError):
        tools.place_strategy_order("main", "OTO", legs)


# --- regression: dry-run sub_orders wiring and JSON encoding ---------------


def test_dry_run_two_exit_bracket_emits_bools_and_both_driven_ids():
    import json

    fake = _FakeClient()
    tools = _tools_with_client(fake)
    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.01,
        price=50000,
        take_profit_price=52000,
        stop_loss_price=48000,
        dry_run=True,
    )
    sub_orders = plan["sub_orders"]
    assert fake.calls == []
    for leg in sub_orders:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
    for exit_leg in sub_orders[1:]:
        assert exit_leg["closePosition"] is True
        assert "priceProtect" not in exit_leg
    dumps = json.dumps(sub_orders, separators=(",", ":"))
    assert '"closePosition":true' in dumps
    assert '"closePosition":"true"' not in dumps
    assert '\\"closePosition\\"' not in plan["payload"]["subOrderList"]


def test_dry_run_single_exit_bracket_emits_bools_and_both_driven_ids():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=0.5,
        take_profit_price=52000,
        price_protect=False,
        dry_run=True,
    )
    sub_orders = plan["sub_orders"]
    assert plan["strategy_type"] == "OTO"
    assert len(sub_orders) == 2
    for leg in sub_orders:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
    tp = sub_orders[1]
    assert tp["closePosition"] is True
    assert "priceProtect" not in tp
    assert '"closePosition":true' in plan["payload"]["subOrderList"]
    assert '"closePosition":"true"' not in plan["payload"]["subOrderList"]


def test_place_strategy_order_tool_dry_run_returns_wired_plan():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    plan = tools.place_strategy_order(
        account_id="main",
        strategy_type="OTO",
        sub_orders=[
            {
                "strategySubId": "1",
                "securityType": "USDT_FUTURES",
                "symbol": "BTCUSDT",
                "side": "BUY",
                "type": "MARKET",
                "quantity": "1",
            },
            {
                "strategySubId": "2",
                "securityType": "USDT_FUTURES",
                "symbol": "BTCUSDT",
                "side": "SELL",
                "type": "STOP_MARKET",
                "stopPrice": "90",
                "closePosition": "true",
            },
        ],
        dry_run=True,
    )
    assert plan["dry_run"] is True
    assert fake.calls == []
    for leg in plan["sub_orders"]:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
    assert plan["sub_orders"][1]["closePosition"] is True
    assert '"closePosition":true' in plan["payload"]["subOrderList"]


def test_place_strategy_order_dry_run_stringifies_numeric_fields():
    import json

    fake = _FakeClient()
    tools = _tools_with_client(fake)
    plan = tools.place_strategy_order(
        account_id="main",
        strategy_type="OTOCO",
        sub_orders=[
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
        ],
        dry_run=True,
    )
    assert fake.calls == []
    sub_list = plan["payload"]["subOrderList"]
    parsed = json.loads(sub_list)
    entry = parsed[0]
    assert entry["quantity"] == "0.01"
    assert entry["price"] == "50000"
    assert entry["strategySubId"] == "1"
    assert isinstance(entry["quantity"], str)
    assert isinstance(entry["price"], str)
    assert isinstance(entry["strategySubId"], str)
    for exit_leg in parsed[1:]:
        assert isinstance(exit_leg["stopPrice"], str)
        assert exit_leg["closePosition"] is True
    assert '"closePosition":true' in sub_list
    assert '"closePosition":"true"' not in sub_list


def test_built_bracket_exit_legs_have_no_price_protect_key():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.01,
        price=50000,
        take_profit_price=52000,
        stop_loss_price=48000,
    )
    legs = fake.calls[0]["sub_orders"]
    for leg in legs:
        assert "priceProtect" not in leg


def test_bracket_price_protect_true_raises_value_error():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            take_profit_price=110,
            price_protect=True,
        )
    msg = str(exc.value)
    assert "priceProtect" in msg
    assert "-1102" in msg
    assert "STOP_MARKET" in msg or "TAKE_PROFIT_MARKET" in msg
    assert fake.calls == []


def test_place_strategy_order_rejects_unknown_strategy_type():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError):
        tools.place_strategy_order("main", "BOGUS", [])


# --- exactly-one selector validation ---------------------------------------


@pytest.mark.parametrize(
    "strategy_id,client_strategy_id",
    [(None, None), (123, "cs1")],
)
def test_get_strategy_open_order_requires_exactly_one_selector(
    strategy_id, client_strategy_id
):
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError):
        tools.get_strategy_open_order(
            "main", "OTO", strategy_id=strategy_id,
            client_strategy_id=client_strategy_id,
        )


@pytest.mark.parametrize(
    "strategy_id,client_strategy_id",
    [(None, None), (123, "cs1")],
)
def test_get_strategy_history_order_requires_exactly_one_selector(
    strategy_id, client_strategy_id
):
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError):
        tools.get_strategy_history_order(
            "main", "OTO", strategy_id=strategy_id,
            client_strategy_id=client_strategy_id,
        )


def test_get_strategy_open_order_forwards_selector():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    tools.get_strategy_open_order("main", "OTOCO", client_strategy_id="cs1")
    call = fake.calls[0]
    assert call["method"] == "get_strategy_open_order"
    assert call["strategy_type"] == "OTOCO"
    assert call["client_strategy_id"] == "cs1"
    assert call["strategy_id"] is None


def test_get_strategy_history_order_rejects_limit_over_1000():
    fake = _FakeClient()
    tools = _tools_with_client(fake)
    with pytest.raises(ValueError):
        tools.get_strategy_history_order("main", "OTO", strategy_id=1, limit=1001)
