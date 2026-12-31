"""Unit tests for the declarative order-rules matrix."""

import pytest

from aster_mcp.order_rules import (
    CALLBACK_RATE_BOUNDS,
    DRIVEN_ON,
    FUTURES_ORDER_TYPES,
    PEG_PRICE_TYPE,
    PEG_PRICE_TYPE_STRATEGY,
    SECURITY_TYPE,
    SPOT_ORDER_TYPES,
    STP_MODE,
    STRATEGY_LEG_COUNTS,
    STRATEGY_TYPE,
    TRIGGER,
    WORKING_TYPE,
    OrderSpecError,
    build_futures_order_params,
    build_spot_order_params,
    is_valid_futures_order,
    is_valid_spot_order,
    is_valid_strategy_order,
    is_valid_strategy_sub_order,
    normalize_strategy_legs,
    validate_futures_order,
    validate_spot_order,
    validate_strategy_order,
    validate_strategy_sub_order,
    validate_strategy_update_leg,
    wire_strategy_triggers,
)


def _base():
    return {"symbol": "BTCUSDT", "side": "BUY"}


def _minimal_futures(order_type):
    p = _base()
    if order_type == "LIMIT":
        p.update({"timeInForce": "GTC", "quantity": "1", "price": "100"})
    elif order_type == "MARKET":
        p.update({"quantity": "1"})
    elif order_type in ("STOP", "TAKE_PROFIT"):
        p.update({"quantity": "1", "price": "100", "stopPrice": "90"})
    elif order_type in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
        p.update({"quantity": "1", "stopPrice": "90"})
    elif order_type == "TRAILING_STOP_MARKET":
        p.update({"callbackRate": "1"})
    return p


def _minimal_spot(order_type):
    p = _base()
    if order_type == "LIMIT":
        p.update({"timeInForce": "GTC", "quantity": "1", "price": "100"})
    elif order_type == "MARKET":
        p.update({"quantity": "1"})
    elif order_type in ("STOP", "TAKE_PROFIT"):
        p.update({"quantity": "1", "price": "100", "stopPrice": "90"})
    elif order_type in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
        p.update({"quantity": "1", "stopPrice": "90"})
    return p


def _leg(sub_id, order_type="LIMIT", **extra):
    leg = {
        "strategySubId": str(sub_id),
        "securityType": "USDT_FUTURES",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": order_type,
    }
    if order_type == "LIMIT":
        leg.update({"timeInForce": "GTC", "quantity": "1", "price": "100"})
    elif order_type == "MARKET":
        leg.update({"quantity": "1"})
    elif order_type in ("STOP", "TAKE_PROFIT"):
        leg.update({"quantity": "1", "price": "100", "stopPrice": "90"})
    elif order_type in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
        leg.update({"stopPrice": "90"})
    elif order_type == "TRAILING_STOP_MARKET":
        leg.update({"callbackRate": "1"})
    leg.update(extra)
    return leg


def _expect_error(order_type, params, param_name, **kwargs):
    with pytest.raises(OrderSpecError) as excinfo:
        validate_futures_order(order_type, params, **kwargs)
    assert param_name in str(excinfo.value)
    return excinfo.value


# ---------------------------------------------------------------------------
# 1. Every futures type accepts a valid minimal payload
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("order_type", FUTURES_ORDER_TYPES)
def test_futures_minimal_valid(order_type):
    params = _minimal_futures(order_type)
    validate_futures_order(order_type, params)
    assert is_valid_futures_order(order_type, params)
    built = build_futures_order_params(order_type, params)
    assert built["type"] == order_type
    assert built["symbol"] == "BTCUSDT"


# ---------------------------------------------------------------------------
# 2. Mandatory-missing cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "order_type,remove,missing",
    [
        ("LIMIT", "timeInForce", "timeInForce"),
        ("LIMIT", "quantity", "quantity"),
        ("LIMIT", "price", "price"),
        ("MARKET", "quantity", "quantity"),
        ("STOP", "quantity", "quantity"),
        ("STOP", "price", "price"),
        ("STOP", "stopPrice", "stopPrice"),
        ("TAKE_PROFIT", "stopPrice", "stopPrice"),
        ("STOP_MARKET", "stopPrice", "stopPrice"),
        ("TAKE_PROFIT_MARKET", "stopPrice", "stopPrice"),
        ("TRAILING_STOP_MARKET", "callbackRate", "callbackRate"),
        ("LIMIT", "symbol", "symbol"),
        ("MARKET", "side", "side"),
    ],
)
def test_futures_missing_mandatory(order_type, remove, missing):
    params = _minimal_futures(order_type)
    params.pop(remove)
    _expect_error(order_type, params, missing)


# ---------------------------------------------------------------------------
# 3. Parameters not in the type's allowed set are rejected
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "order_type,extra,offending",
    [
        ("LIMIT", {"stopPrice": "90"}, "stopPrice"),
        ("MARKET", {"price": "100"}, "price"),
        ("MARKET", {"timeInForce": "GTC"}, "timeInForce"),
        ("MARKET", {"closePosition": "true"}, "closePosition"),
        ("STOP_MARKET", {"price": "100"}, "price"),
        ("TAKE_PROFIT_MARKET", {"price": "100"}, "price"),
        ("TRAILING_STOP_MARKET", {"stopPrice": "90"}, "stopPrice"),
        ("TRAILING_STOP_MARKET", {"closePosition": "true"}, "closePosition"),
        ("LIMIT", {"activationPrice": "100"}, "activationPrice"),
        ("LIMIT", {"closePosition": "true"}, "closePosition"),
        ("LIMIT", {"workingType": "MARK_PRICE"}, "workingType"),
        ("MARKET", {"priceProtect": "TRUE"}, "priceProtect"),
        ("STOP", {"closePosition": "true"}, "closePosition"),
    ],
)
def test_futures_forbidden_param(order_type, extra, offending):
    params = _minimal_futures(order_type)
    params.update(extra)
    _expect_error(order_type, params, offending)


# ---------------------------------------------------------------------------
# 4. Enum acceptance and rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tif", ("GTC", "IOC", "GTX", "HIDDEN"))
def test_time_in_force_valid(tif):
    params = _minimal_futures("LIMIT")
    params["timeInForce"] = tif
    validate_futures_order("LIMIT", params)


@pytest.mark.parametrize("tif", ("FOK", "GTD", "JUNK"))
def test_time_in_force_invalid(tif):
    params = _minimal_futures("LIMIT")
    params["timeInForce"] = tif
    _expect_error("LIMIT", params, "timeInForce")


@pytest.mark.parametrize("wt", WORKING_TYPE)
def test_working_type_valid(wt):
    params = _minimal_futures("STOP")
    params["workingType"] = wt
    validate_futures_order("STOP", params)


def test_working_type_invalid():
    params = _minimal_futures("STOP")
    params["workingType"] = "LAST_PRICE"
    _expect_error("STOP", params, "workingType")


@pytest.mark.parametrize("peg", PEG_PRICE_TYPE)
def test_peg_price_order_level_valid(peg):
    params = _minimal_futures("LIMIT")
    params["price"] = "0"
    params["pegPriceType"] = peg
    validate_futures_order("LIMIT", params)


def test_peg_price_order_level_invalid():
    params = _minimal_futures("LIMIT")
    params["price"] = "0"
    params["pegPriceType"] = "MID_PRICE"
    _expect_error("LIMIT", params, "pegPriceType")


@pytest.mark.parametrize("mode", STP_MODE)
def test_stp_mode_valid(mode):
    params = _minimal_futures("LIMIT")
    params["stpMode"] = mode
    validate_futures_order("LIMIT", params)


def test_stp_mode_invalid():
    params = _minimal_futures("LIMIT")
    params["stpMode"] = "CANCEL_ALL"
    _expect_error("LIMIT", params, "stpMode")


@pytest.mark.parametrize("resp", ("ACK", "RESULT"))
def test_new_order_resp_type_valid(resp):
    params = _minimal_futures("LIMIT")
    params["newOrderRespType"] = resp
    validate_futures_order("LIMIT", params)


def test_new_order_resp_type_invalid():
    params = _minimal_futures("LIMIT")
    params["newOrderRespType"] = "FULL"
    _expect_error("LIMIT", params, "newOrderRespType")


# ---------------------------------------------------------------------------
# 5. callbackRate bounds are endpoint-scoped
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "endpoint,rate,should_pass",
    [
        ("order", 5, True),
        ("order", 0.1, True),
        ("batch", 4, True),
        ("batch", 0.1, True),
        ("order", 4, True),
        ("batch", 5, False),
        ("order", 6, False),
        ("batch", 4.5, False),
        ("order", 0.05, False),
    ],
)
def test_callback_rate_bounds(endpoint, rate, should_pass):
    params = _minimal_futures("TRAILING_STOP_MARKET")
    params["callbackRate"] = str(rate)
    if should_pass:
        validate_futures_order(
            "TRAILING_STOP_MARKET", params, endpoint=endpoint
        )
    else:
        _expect_error(
            "TRAILING_STOP_MARKET",
            params,
            "callbackRate",
            endpoint=endpoint,
        )


def test_callback_rate_bounds_constant():
    assert CALLBACK_RATE_BOUNDS["order"] == (0.1, 5.0)
    assert CALLBACK_RATE_BOUNDS["batch"] == (0.1, 4.0)


# ---------------------------------------------------------------------------
# 6. closePosition rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("order_type", ("STOP_MARKET", "TAKE_PROFIT_MARKET"))
def test_close_position_valid(order_type):
    params = _base()
    params.update({"stopPrice": "90", "closePosition": "true"})
    validate_futures_order(order_type, params)


@pytest.mark.parametrize("order_type", ("LIMIT", "MARKET", "STOP", "TRAILING_STOP_MARKET"))
def test_close_position_wrong_type(order_type):
    params = _minimal_futures(order_type)
    params["closePosition"] = "true"
    _expect_error(order_type, params, "closePosition")


def test_close_position_forbids_quantity():
    params = _base()
    params.update(
        {"stopPrice": "90", "closePosition": "true", "quantity": "1"}
    )
    _expect_error("STOP_MARKET", params, "quantity")


def test_close_position_allows_reduce_only():
    # Regression: the live API accepts (and sets) reduceOnly alongside
    # closePosition=true on strategy exit legs.
    params = _base()
    params.update(
        {"stopPrice": "90", "closePosition": True, "reduceOnly": True}
    )
    validate_futures_order("STOP_MARKET", params)


# ---------------------------------------------------------------------------
# 7. reduceOnly hedge-mode rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ps", ("LONG", "SHORT"))
def test_reduce_only_forbidden_hedge(ps):
    params = _minimal_futures("LIMIT")
    params.update({"reduceOnly": "true", "positionSide": ps})
    _expect_error("LIMIT", params, "reduceOnly")


def test_reduce_only_allowed_one_way():
    params = _minimal_futures("LIMIT")
    params.update({"reduceOnly": "true", "positionSide": "BOTH"})
    validate_futures_order("LIMIT", params)


# ---------------------------------------------------------------------------
# 8. pegPriceType rule: price must be 0
# ---------------------------------------------------------------------------


def test_peg_requires_zero_price():
    params = _minimal_futures("LIMIT")
    params["pegPriceType"] = "QUEUE_1"
    params["price"] = "100"
    _expect_error("LIMIT", params, "price")


@pytest.mark.parametrize("order_type", ("MARKET", "STOP_MARKET", "TAKE_PROFIT_MARKET", "TRAILING_STOP_MARKET"))
def test_peg_not_supported_on_type(order_type):
    params = _minimal_futures(order_type)
    params["pegPriceType"] = "QUEUE_1"
    _expect_error(order_type, params, "pegPriceType")


def test_peg_on_stop_valid_zero_price():
    params = _minimal_futures("STOP")
    params["price"] = "0"
    params["pegPriceType"] = "COUNTERPARTY_1"
    validate_futures_order("STOP", params)


# ---------------------------------------------------------------------------
# 9. timeInForce on STOP_MARKET / TAKE_PROFIT_MARKET must be GTC if supplied
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("order_type", ("STOP_MARKET", "TAKE_PROFIT_MARKET"))
def test_stop_market_tif_gtc_valid(order_type):
    params = _minimal_futures(order_type)
    params["timeInForce"] = "GTC"
    validate_futures_order(order_type, params)


@pytest.mark.parametrize("order_type", ("STOP_MARKET", "TAKE_PROFIT_MARKET"))
@pytest.mark.parametrize("tif", ("IOC", "GTX", "HIDDEN"))
def test_stop_market_tif_non_gtc_rejected(order_type, tif):
    params = _minimal_futures(order_type)
    params["timeInForce"] = tif
    _expect_error(order_type, params, "timeInForce")


# ---------------------------------------------------------------------------
# 10. newClientOrderId regex
# ---------------------------------------------------------------------------


def test_new_client_order_id_valid():
    params = _minimal_futures("LIMIT")
    params["newClientOrderId"] = "abc-123_Z:1"
    validate_futures_order("LIMIT", params)


@pytest.mark.parametrize("bad_id", ("has space", "x" * 37, "bad!char"))
def test_new_client_order_id_invalid(bad_id):
    params = _minimal_futures("LIMIT")
    params["newClientOrderId"] = bad_id
    _expect_error("LIMIT", params, "newClientOrderId")


# ---------------------------------------------------------------------------
# 11. build cleanup
# ---------------------------------------------------------------------------


def test_build_futures_drops_none_and_keeps_camel_case():
    params = _minimal_futures("STOP")
    params["newClientOrderId"] = None
    params["workingType"] = None
    built = build_futures_order_params("STOP", params)
    assert "newClientOrderId" not in built
    assert "workingType" not in built
    assert built["type"] == "STOP"
    assert built["symbol"] == "BTCUSDT"
    assert built["stopPrice"] == "90"


def test_is_valid_futures_false_on_bad_type():
    assert is_valid_futures_order("BOGUS", _base()) is False


# ---------------------------------------------------------------------------
# 12. Spot validators
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("order_type", SPOT_ORDER_TYPES)
def test_spot_minimal_valid(order_type):
    params = _minimal_spot(order_type)
    validate_spot_order(order_type, params)
    assert is_valid_spot_order(order_type, params)
    built = build_spot_order_params(order_type, params)
    assert built["type"] == order_type


@pytest.mark.parametrize(
    "order_type,remove,missing",
    [
        ("LIMIT", "timeInForce", "timeInForce"),
        ("LIMIT", "price", "price"),
        ("LIMIT", "quantity", "quantity"),
        ("STOP", "stopPrice", "stopPrice"),
        ("TAKE_PROFIT", "price", "price"),
        ("STOP_MARKET", "stopPrice", "stopPrice"),
        ("TAKE_PROFIT_MARKET", "quantity", "quantity"),
    ],
)
def test_spot_missing_mandatory(order_type, remove, missing):
    params = _minimal_spot(order_type)
    params.pop(remove)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_spot_order(order_type, params)
    assert missing in str(excinfo.value)


def test_spot_market_requires_quantity_or_quote_order_qty():
    with pytest.raises(OrderSpecError) as excinfo:
        validate_spot_order("MARKET", _base())
    assert "quantity" in str(excinfo.value)


@pytest.mark.parametrize("extra", ({"quantity": "1"}, {"quoteOrderQty": "10"}))
def test_spot_market_quantity_or_quote_qty_valid(extra):
    params = _base()
    params.update(extra)
    validate_spot_order("MARKET", params)


@pytest.mark.parametrize(
    "extra,offending",
    [
        ({"reduceOnly": "true"}, "reduceOnly"),
        ({"closePosition": "true"}, "closePosition"),
        ({"workingType": "MARK_PRICE"}, "workingType"),
        ({"priceProtect": "TRUE"}, "priceProtect"),
        ({"pegPriceType": "QUEUE_1"}, "pegPriceType"),
        ({"stpMode": "EXPIRE_TAKER"}, "stpMode"),
        ({"positionSide": "BOTH"}, "positionSide"),
        ({"activationPrice": "100"}, "activationPrice"),
        ({"callbackRate": "1"}, "callbackRate"),
        ({"newOrderRespType": "ACK"}, "newOrderRespType"),
    ],
)
def test_spot_forbids_futures_only_params(extra, offending):
    params = _minimal_spot("LIMIT")
    params.update(extra)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_spot_order("LIMIT", params)
    assert offending in str(excinfo.value)


@pytest.mark.parametrize("tif", ("GTC", "IOC", "GTX", "HIDDEN"))
def test_spot_time_in_force_valid(tif):
    params = _minimal_spot("LIMIT")
    params["timeInForce"] = tif
    validate_spot_order("LIMIT", params)


@pytest.mark.parametrize("tif", ("FOK", "GTD", "JUNK"))
def test_spot_time_in_force_invalid(tif):
    params = _minimal_spot("LIMIT")
    params["timeInForce"] = tif
    with pytest.raises(OrderSpecError) as excinfo:
        validate_spot_order("LIMIT", params)
    assert "timeInForce" in str(excinfo.value)


def test_spot_invalid_order_type():
    with pytest.raises(OrderSpecError) as excinfo:
        validate_spot_order("TRAILING_STOP_MARKET", _base())
    assert "type" in str(excinfo.value)


def test_is_valid_spot_false():
    assert is_valid_spot_order("MARKET", _base()) is False


# ---------------------------------------------------------------------------
# 13. Strategy sub-order legs and cardinality
# ---------------------------------------------------------------------------


def test_strategy_constants():
    assert STRATEGY_LEG_COUNTS == {"OTO": 2, "OCO": 2, "OTOCO": 3}
    assert STRATEGY_TYPE == ("OTO", "OCO", "OTOCO")
    assert len(DRIVEN_ON) == 8
    assert TRIGGER == ("PLACE_ORDER", "CANCEL_ORDER")
    assert SECURITY_TYPE == ("USDT_FUTURES", "COIN_FUTURES", "OPTIONS")


def test_strategy_oto_valid():
    legs = [
        _leg(1, "LIMIT", firstDrivenId="1", secondDrivenId="2"),
        _leg(
            2, "STOP_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
    ]
    validate_strategy_order("OTO", legs)
    assert is_valid_strategy_order("OTO", legs)


def test_strategy_oco_valid():
    legs = [
        _leg(
            1, "STOP_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
        _leg(
            2, "TAKE_PROFIT_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
    ]
    validate_strategy_order("OCO", legs)


def test_strategy_otoco_valid():
    legs = [
        _leg(1, "MARKET", firstDrivenId="1", secondDrivenId="2"),
        _leg(
            2, "TAKE_PROFIT_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
        _leg(
            3, "STOP_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
    ]
    validate_strategy_order("OTOCO", legs)


@pytest.mark.parametrize(
    "strategy_type,legs",
    [
        ("OTO", [_leg(1, "LIMIT")]),
        ("OCO", [_leg(1, "LIMIT", side="SELL"), _leg(2, "LIMIT", side="SELL"), _leg(3, "LIMIT", side="SELL")]),
        ("OTOCO", [_leg(1, "LIMIT"), _leg(2, "STOP_MARKET", closePosition="true")]),
    ],
)
def test_strategy_wrong_cardinality(strategy_type, legs):
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_order(strategy_type, legs)
    assert "subOrderList" in str(excinfo.value)


@pytest.mark.parametrize(
    "field",
    (
        "strategySubId",
        "securityType",
        "symbol",
        "side",
        "type",
    ),
)
def test_strategy_leg_missing_mandatory_field(field):
    leg = _leg(1, "LIMIT")
    leg.pop(field)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert field in str(excinfo.value)
    assert is_valid_strategy_sub_order(leg, "OTO") is False


def test_strategy_leg_sequential_id():
    legs = [
        _leg(1, "LIMIT"),
        _leg(3, "STOP_MARKET", closePosition="true"),
    ]
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_order("OTO", legs)
    assert "strategySubId" in str(excinfo.value)


@pytest.mark.parametrize("peg", PEG_PRICE_TYPE_STRATEGY)
def test_strategy_leg_wider_peg_values_valid(peg):
    leg = _leg(1, "LIMIT", pegPriceType=peg, price="0")
    validate_strategy_sub_order(leg, "OTO")


def test_strategy_leg_peg_mid_price_invalid():
    leg = _leg(1, "LIMIT", pegPriceType="MID_PRICE", price="0")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "pegPriceType" in str(excinfo.value)


@pytest.mark.parametrize("tif", ("IOC", "FOK"))
def test_strategy_leg_tif_ioc_fok_rejected(tif):
    leg = _leg(1, "LIMIT")
    leg["timeInForce"] = tif
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "timeInForce" in str(excinfo.value)


@pytest.mark.parametrize("driven_on", DRIVEN_ON)
def test_strategy_leg_driven_on_valid(driven_on):
    leg = _leg(1, "LIMIT", firstDrivenOn=driven_on)
    validate_strategy_sub_order(leg, "OTO")


@pytest.mark.parametrize("trigger", TRIGGER)
def test_strategy_leg_trigger_valid(trigger):
    leg = _leg(1, "LIMIT", firstTrigger=trigger, secondTrigger=trigger)
    validate_strategy_sub_order(leg, "OTO")


def test_strategy_leg_driven_on_invalid():
    leg = _leg(1, "LIMIT", firstDrivenOn="BOGUS")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "firstDrivenOn" in str(excinfo.value)


def test_strategy_leg_trigger_invalid():
    leg = _leg(1, "LIMIT", secondTrigger="BOGUS")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "secondTrigger" in str(excinfo.value)


@pytest.mark.parametrize("sec", SECURITY_TYPE)
def test_strategy_leg_security_type_valid(sec):
    leg = _leg(1, "LIMIT", securityType=sec)
    validate_strategy_sub_order(leg, "OTO")


def test_strategy_leg_security_type_invalid():
    leg = _leg(1, "LIMIT", securityType="FUTURE")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "securityType" in str(excinfo.value)


def test_strategy_leg_type_invalid():
    leg = _leg(1, "LIMIT")
    leg["type"] = "OCO"
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "type" in str(excinfo.value)


def test_strategy_type_invalid():
    leg = _leg(1, "LIMIT")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "BOGUS")
    assert "strategyType" in str(excinfo.value)


def test_strategy_leg_close_position_forbids_quantity():
    leg = _leg(
        2,
        "STOP_MARKET",
        closePosition="true",
        quantity="1",
    )
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "quantity" in str(excinfo.value)


def test_strategy_leg_trailing_requires_callback_rate():
    leg = _leg(1, "TRAILING_STOP_MARKET")
    leg.pop("callbackRate")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "callbackRate" in str(excinfo.value)


# ---------------------------------------------------------------------------
# 14. Strategy update leg (partial update, B3)
# ---------------------------------------------------------------------------


def test_update_leg_allows_stop_price_only_on_stop_leg():
    # The doc's update table marks quantity/price/timeInForce optional and
    # only strategySubId/securityType/symbol/side/type mandatory.
    leg = {
        "strategySubId": "2",
        "securityType": "USDT_FUTURES",
        "symbol": "BTCUSDT",
        "side": "SELL",
        "type": "STOP",
        "stopPrice": "48000",
    }
    validate_strategy_update_leg(leg, "OTO")
    # The placement validator still requires quantity + price for STOP.
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "price" in str(excinfo.value) or "quantity" in str(excinfo.value)


def test_update_leg_allows_limit_with_only_base_fields():
    leg = {
        "strategySubId": "1",
        "securityType": "USDT_FUTURES",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "price": "50000",
    }
    validate_strategy_update_leg(leg, "OTO")


@pytest.mark.parametrize(
    "field", ("strategySubId", "securityType", "symbol", "side", "type")
)
def test_update_leg_still_requires_base_mandatory(field):
    leg = _leg(1, "LIMIT")
    leg.pop(field)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_update_leg(leg, "OTO")
    assert field in str(excinfo.value)


# ---------------------------------------------------------------------------
# 15. Strategy trigger wiring / normalization / driven-id validation
# ---------------------------------------------------------------------------


def test_wire_strategy_triggers_fills_all_legs_and_is_idempotent():
    legs = [
        _leg(1, "LIMIT"),
        _leg(2, "STOP_MARKET", closePosition="true"),
    ]
    wired = wire_strategy_triggers("OTO", legs)
    for leg in wired:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"
        assert leg["firstDrivenOn"] == "FILLED"
        assert leg["firstTrigger"] == "PLACE_ORDER"
        assert leg["secondDrivenOn"] == "NEW"
        assert leg["secondTrigger"] == "PLACE_ORDER"
    # pure: input untouched
    assert "firstDrivenId" not in legs[0]
    again = wire_strategy_triggers("OTO", wired)
    assert again == wired


def test_wire_strategy_triggers_does_not_overwrite_caller_values():
    legs = [
        _leg(
            1, "LIMIT", firstDrivenId="2", secondDrivenId="1",
            firstDrivenOn="NEW", firstTrigger="CANCEL_ORDER",
        ),
        _leg(2, "STOP_MARKET", closePosition="true"),
    ]
    wired = wire_strategy_triggers("OTO", legs)
    assert wired[0]["firstDrivenId"] == "2"
    assert wired[0]["secondDrivenId"] == "1"
    assert wired[0]["firstDrivenOn"] == "NEW"
    assert wired[0]["firstTrigger"] == "CANCEL_ORDER"


def test_normalize_strategy_legs_coerces_bools_and_rejects_junk():
    legs = [
        _leg(
            2, "STOP_MARKET",
            closePosition="true", reduceOnly="1",
        ),
    ]
    norm = normalize_strategy_legs("OTO", legs)
    assert norm[0]["closePosition"] is True
    assert norm[0]["reduceOnly"] is True
    assert legs[0]["closePosition"] == "true"  # input untouched
    bad = [_leg(2, "STOP_MARKET", closePosition="maybe")]
    with pytest.raises(OrderSpecError) as excinfo:
        normalize_strategy_legs("OTO", bad)
    assert "closePosition" in str(excinfo.value)


def test_strategy_sub_order_rejects_price_protect():
    # Live API: placeStrategyOrder rejects priceProtect on any subOrderList
    # leg with -1102, so the field is not allowed on strategy legs.
    leg = _leg(2, "STOP_MARKET", closePosition="true", priceProtect=False)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    assert "priceProtect" in str(excinfo.value)
    assert "not allowed" in str(excinfo.value)


def test_strategy_update_leg_rejects_price_protect():
    leg = _leg(2, "STOP_MARKET", closePosition="true", priceProtect=False)
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_update_leg(leg, "OTO")
    assert "priceProtect" in str(excinfo.value)


def test_validate_strategy_order_rejects_nonexistent_driven_id():
    legs = [
        _leg(1, "LIMIT", firstDrivenId="1", secondDrivenId="9"),
        _leg(
            2, "STOP_MARKET", closePosition="true",
            firstDrivenId="1", secondDrivenId="2",
        ),
    ]
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_order("OTO", legs)
    msg = str(excinfo.value)
    assert "secondDrivenId" in msg
    assert "sub ids" in msg


def test_update_leg_rejects_unknown_field_and_cross_rule_violation():
    leg = _leg(1, "LIMIT")
    leg["bogusField"] = "x"
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_update_leg(leg, "OTO")
    assert "bogusField" in str(excinfo.value)

    leg = _leg(1, "LIMIT")
    leg["closePosition"] = "true"
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_update_leg(leg, "OTO")
    assert "closePosition" in str(excinfo.value)


# ---------------------------------------------------------------------------
# 16. Quantity-bearing conditional strategy legs require reduceOnly (live -1102)
# ---------------------------------------------------------------------------


def test_stop_market_leg_with_quantity_and_no_reduce_only_rejected():
    leg = _leg(2, "STOP_MARKET", quantity="1")
    with pytest.raises(OrderSpecError) as excinfo:
        validate_strategy_sub_order(leg, "OTO")
    msg = str(excinfo.value)
    assert "reduceOnly" in msg
    assert "closePosition" in msg
    assert "quantity" in msg


def test_take_profit_market_leg_with_quantity_and_reduce_only_valid():
    leg = _leg(2, "TAKE_PROFIT_MARKET", quantity="1", reduceOnly=True)
    validate_strategy_sub_order(leg, "OTO")


def test_stop_market_leg_close_position_without_quantity_valid():
    leg = _leg(2, "STOP_MARKET", closePosition=True)
    validate_strategy_sub_order(leg, "OTO")


@pytest.mark.parametrize("order_type", ("LIMIT", "MARKET"))
def test_entry_leg_quantity_without_reduce_only_still_valid(order_type):
    leg = _leg(1, order_type)
    validate_strategy_sub_order(leg, "OTO")


def test_update_leg_stop_market_quantity_without_reduce_only_accepted():
    leg = _leg(2, "STOP_MARKET", quantity="1")
    validate_strategy_update_leg(leg, "OTO")
