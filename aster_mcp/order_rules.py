"""Declarative order rules matrix for the Aster futures and spot V3 APIs.

This module is the single source of truth for:
- futures order types and per-type allowed/mandatory parameters
- spot order types and per-type allowed/mandatory parameters
- enum sets (timeInForce, workingType, pegPriceType, stpMode, ...)
- endpoint-scoped numeric bounds (callbackRate differs between /order and batch)
- strategy sub-order cardinality and mandatory fields
- cross-field validation rules

All validators raise ``OrderSpecError`` whose message names the offending
parameter and the allowed set / rule so an agent can retry.

Sources:
- artifacts/research/docs/futures-v3.md (official futures v3 API doc snapshot)
- artifacts/research/docs/spot-v3.md (official spot v3 API doc snapshot)
- artifacts/research/aster-dex-api-v3-order-types.md (line-numbered report)
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# Error type
# ---------------------------------------------------------------------------


class OrderSpecError(ValueError):
    """Raised when an order payload violates the documented option matrix.

    The message always names the offending parameter and either the allowed
    set or the rule that was broken.
    """

    def __init__(
        self,
        message: str,
        *,
        param: Optional[str] = None,
        allowed: Optional[Iterable[str]] = None,
    ) -> None:
        self.param = param
        self.allowed = tuple(allowed) if allowed is not None else None
        super().__init__(message)


def _err(
    param: str,
    reason: str,
    allowed: Optional[Iterable[str]] = None,
) -> OrderSpecError:
    suffix = ""
    if allowed is not None:
        suffix = f"; allowed set: {sorted(str(a) for a in allowed)}"
    return OrderSpecError(
        f"{param}: {reason}{suffix}", param=param, allowed=allowed
    )


# ---------------------------------------------------------------------------
# Enum constants (read from the doc snapshots)
# ---------------------------------------------------------------------------

# ENUM definitions: "Order types (orderTypes, type)" (futures-v3.md, L484-L493
# in the source doc, mirrored by the research report)
FUTURES_ORDER_TYPES: Tuple[str, ...] = (
    "LIMIT",
    "MARKET",
    "STOP",
    "STOP_MARKET",
    "TAKE_PROFIT",
    "TAKE_PROFIT_MARKET",
    "TRAILING_STOP_MARKET",
)

# Spot enum: "Order types (orderTypes, type)" (spot-v3.md)
SPOT_ORDER_TYPES: Tuple[str, ...] = (
    "LIMIT",
    "MARKET",
    "STOP",
    "TAKE_PROFIT",
    "STOP_MARKET",
    "TAKE_PROFIT_MARKET",
)

SIDES: Tuple[str, ...] = ("BUY", "SELL")
POSITION_SIDE: Tuple[str, ...] = ("BOTH", "LONG", "SHORT")

# "Time in force (timeInForce)" (futures-v3.md, L505-L510 in the report);
# FOK and GTD are intentionally absent.
TIME_IN_FORCE: Tuple[str, ...] = ("GTC", "IOC", "GTX", "HIDDEN")

# Spot enum lists FOK, but the doc explicitly states sending timeInForce=FOK to
# POST /api/v3/order returns -1115 INVALID_TIF regardless of order type.
SPOT_TIME_IN_FORCE: Tuple[str, ...] = ("GTC", "IOC", "GTX", "HIDDEN")

# Strategy sub-order legs: "IOC and FOK are not supported" (futures-v3.md
# Place Strategy Order sub-order fields).
STRATEGY_TIME_IN_FORCE: Tuple[str, ...] = ("GTC", "GTX", "HIDDEN")

# "Working Type (workingType)"
WORKING_TYPE: Tuple[str, ...] = ("MARK_PRICE", "CONTRACT_PRICE")

# "Response Type (newOrderRespType)" (futures)
NEW_ORDER_RESP_TYPE: Tuple[str, ...] = ("ACK", "RESULT")
# Spot "Order response type (newOrderRespType)"
SPOT_NEW_ORDER_RESP_TYPE: Tuple[str, ...] = ("ACK", "RESULT", "FULL")

# "STP Mode (stpMode)"
STP_MODE: Tuple[str, ...] = ("EXPIRE_TAKER", "EXPIRE_MAKER", "EXPIRE_BOTH")

# New Order parameter table: pegPriceType = COUNTERPARTY_1 or QUEUE_1
PEG_PRICE_TYPE: Tuple[str, ...] = ("COUNTERPARTY_1", "QUEUE_1")

# Place Strategy Order sub-order table: COUNTERPARTY_1/_3/_5/_10/_20,
# QUEUE_1/_3/_5/_10/_20 (MID_PRICE not supported).
PEG_PRICE_TYPE_STRATEGY: Tuple[str, ...] = (
    "COUNTERPARTY_1",
    "COUNTERPARTY_3",
    "COUNTERPARTY_5",
    "COUNTERPARTY_10",
    "COUNTERPARTY_20",
    "QUEUE_1",
    "QUEUE_3",
    "QUEUE_5",
    "QUEUE_10",
    "QUEUE_20",
)

STRATEGY_TYPE: Tuple[str, ...] = ("OTO", "OCO", "OTOCO")

# chaseOffsetType: only ABSOLUTE is implemented by the exchange; PERCENTAGE is
# a valid value but is not yet implemented for chaseOffset and returns
# UNSUPPORTED_OPERATION.
CHASE_OFFSET_TYPES: Tuple[str, ...] = ("ABSOLUTE",)
# maxChaseOffsetType supports both ABSOLUTE and PERCENTAGE.
MAX_CHASE_OFFSET_TYPES: Tuple[str, ...] = ("ABSOLUTE", "PERCENTAGE")

# Strategy sub-order trigger fields.
DRIVEN_ON: Tuple[str, ...] = (
    "NEW",
    "PARTIALLY_FILLED_OR_FILLED",
    "FILLED",
    "CANCELED",
    "REPLACED",
    "STOPPED",
    "REJECTED",
    "EXPIRED",
)
TRIGGER: Tuple[str, ...] = ("PLACE_ORDER", "CANCEL_ORDER")

# Server-filled defaults for the On/Trigger half of the strategy trigger wiring.
STRATEGY_TRIGGER_DEFAULTS: Dict[str, str] = {
    "firstDrivenOn": "FILLED",
    "firstTrigger": "PLACE_ORDER",
    "secondDrivenOn": "NEW",
    "secondTrigger": "PLACE_ORDER",
}
STRATEGY_TRIGGER_DRIVEN_IDS: Tuple[str, ...] = (
    "firstDrivenId",
    "secondDrivenId",
)

# Place Strategy Order sub-order securityType.
SECURITY_TYPE: Tuple[str, ...] = ("USDT_FUTURES", "COIN_FUTURES", "OPTIONS")

# Strategy cardinality.
STRATEGY_LEG_COUNTS: Dict[str, int] = {"OTO": 2, "OCO": 2, "OTOCO": 3}

# Mandatory fields per strategy leg.
STRATEGY_LEG_MANDATORY_FIELDS: Tuple[str, ...] = (
    "strategySubId",
    "securityType",
    "symbol",
    "side",
    "type",
)

# callbackRate min/max is endpoint-scoped:
# min 0.1, max 5 in POST /fapi/v3/order; min 0.1, max 4 in batchOrders.
CALLBACK_RATE_BOUNDS: Dict[str, Tuple[float, float]] = {
    "order": (0.1, 5.0),
    "batch": (0.1, 4.0),
}

NEW_CLIENT_ORDER_ID_PATTERN = re.compile(r"^[\.A-Z\:/a-z0-9_-]{1,36}$")

# Spot selfTradingProtectionMode int values: 1 NONE, 2 CANCEL_TAKER,
# 4 CANCEL_MAKER, 8 CANCEL_BOTH.
SPOT_SELF_TRADING_PROTECTION_MODES: Tuple[int, ...] = (1, 2, 4, 8)

# ---------------------------------------------------------------------------
# Parameter matrices
# ---------------------------------------------------------------------------

# Common optional parameters not bound to a specific order type.
_FUTURES_COMMON_ALLOWED = frozenset(
    {
        "symbol",
        "side",
        "type",
        "positionSide",
        "newClientOrderId",
        "newOrderRespType",
        "stpMode",
        "reduceOnly",
        "recvWindow",
        "nonceWindow",
    }
)

# Parameters only documented for conditional / trailing orders.
_FUTURES_CONDITIONAL_ALLOWED = frozenset({"workingType", "priceProtect"})

_FUTURES_BASE_MANDATORY = frozenset({"symbol", "side"})

# Each spec's "mandatory" holds the additional mandatory set per the doc's
# "Additional mandatory parameters based on type" table; symbol/side and the
# type supplied via the function argument are handled separately.
FUTURES_TYPE_SPECS: Dict[str, Dict[str, frozenset]] = {
    "LIMIT": {
        "mandatory": frozenset({"timeInForce", "quantity", "price"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "price", "pegPriceType"}),
    },
    "MARKET": {
        "mandatory": frozenset({"quantity"}),
        "allowed": _FUTURES_COMMON_ALLOWED | frozenset({"quantity"}),
    },
    "STOP": {
        "mandatory": frozenset({"quantity", "price", "stopPrice"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | _FUTURES_CONDITIONAL_ALLOWED
        | frozenset(
            {"timeInForce", "quantity", "price", "stopPrice", "pegPriceType"}
        ),
    },
    "TAKE_PROFIT": {
        "mandatory": frozenset({"quantity", "price", "stopPrice"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | _FUTURES_CONDITIONAL_ALLOWED
        | frozenset(
            {"timeInForce", "quantity", "price", "stopPrice", "pegPriceType"}
        ),
    },
    "STOP_MARKET": {
        "mandatory": frozenset({"stopPrice"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | _FUTURES_CONDITIONAL_ALLOWED
        | frozenset({"stopPrice", "quantity", "closePosition", "timeInForce"}),
    },
    "TAKE_PROFIT_MARKET": {
        "mandatory": frozenset({"stopPrice"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | _FUTURES_CONDITIONAL_ALLOWED
        | frozenset({"stopPrice", "quantity", "closePosition", "timeInForce"}),
    },
    "TRAILING_STOP_MARKET": {
        "mandatory": frozenset({"callbackRate"}),
        "allowed": _FUTURES_COMMON_ALLOWED
        | _FUTURES_CONDITIONAL_ALLOWED
        | frozenset(
            {"callbackRate", "activationPrice", "quantity", "timeInForce"}
        ),
    },
}

# Spot: no reduceOnly / closePosition / workingType / priceProtect / peg /
# stpMode / positionSide / activationPrice / callbackRate.
_SPOT_COMMON_ALLOWED = frozenset(
    {
        "symbol",
        "side",
        "type",
        "newClientOrderId",
        "selfTradingProtectionMode",
        "recvWindow",
    }
)
_SPOT_BASE_MANDATORY = frozenset({"symbol", "side"})

SPOT_TYPE_SPECS: Dict[str, Dict[str, frozenset]] = {
    "LIMIT": {
        "mandatory": frozenset({"timeInForce", "quantity", "price"}),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "price"}),
    },
    "MARKET": {
        # quantity OR quoteOrderQty; enforced as a one-of cross-field rule.
        "mandatory": frozenset(),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"quantity", "quoteOrderQty"}),
    },
    "STOP": {
        "mandatory": frozenset({"quantity", "price", "stopPrice"}),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "price", "stopPrice"}),
    },
    "TAKE_PROFIT": {
        "mandatory": frozenset({"quantity", "price", "stopPrice"}),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "price", "stopPrice"}),
    },
    "STOP_MARKET": {
        "mandatory": frozenset({"quantity", "stopPrice"}),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "stopPrice"}),
    },
    "TAKE_PROFIT_MARKET": {
        "mandatory": frozenset({"quantity", "stopPrice"}),
        "allowed": _SPOT_COMMON_ALLOWED
        | frozenset({"timeInForce", "quantity", "stopPrice"}),
    },
}

_LEG_ALLOWED_FIELDS = frozenset(
    {
        "strategySubId",
        "securityType",
        "symbol",
        "side",
        "positionSide",
        "type",
        "quantity",
        "price",
        "pegPriceType",
        "stopPrice",
        "timeInForce",
        "workingType",
        "reduceOnly",
        "closePosition",
        "clientOrderId",
        "activationPrice",
        "callbackRate",
        "firstDrivenId",
        "firstDrivenOn",
        "firstTrigger",
        "secondDrivenId",
        "secondDrivenOn",
        "secondTrigger",
    }
)

# Additional mandatory fields per leg type (strategySubId/securityType/symbol/
# side/type are the base mandatory fields checked first).
_LEG_TYPE_MANDATORY: Dict[str, frozenset] = {
    "LIMIT": frozenset({"timeInForce", "quantity", "price"}),
    "MARKET": frozenset({"quantity"}),
    "STOP": frozenset({"quantity", "price", "stopPrice"}),
    "TAKE_PROFIT": frozenset({"quantity", "price", "stopPrice"}),
    "STOP_MARKET": frozenset({"stopPrice"}),
    "TAKE_PROFIT_MARKET": frozenset({"stopPrice"}),
    "TRAILING_STOP_MARKET": frozenset({"callbackRate"}),
}

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _prepare_active(params: Any) -> Dict[str, Any]:
    if not isinstance(params, Mapping):
        raise _err("params", "order parameters must be a mapping/dict")
    return {k: v for k, v in params.items() if v is not None}


def _normalize_order_type(
    order_type: Any, allowed: Iterable[str], *, param_name: str = "type"
) -> str:
    allowed_tuple = tuple(allowed)
    if not isinstance(order_type, str):
        raise _err(
            param_name,
            f"order type must be a string; got {order_type!r}",
            allowed_tuple,
        )
    ot = order_type.upper()
    if ot not in allowed_tuple:
        raise _err(
            param_name,
            f"unsupported order type {order_type!r}",
            allowed_tuple,
        )
    return ot


def _normalize_endpoint(endpoint: Any) -> str:
    if not isinstance(endpoint, str):
        raise _err("endpoint", f"endpoint must be a string; got {endpoint!r}")
    e = endpoint.strip().lower()
    if e in ("", "order", "post /fapi/v3/order", "/fapi/v3/order"):
        return "order"
    if e in (
        "batch",
        "batchorders",
        "post /fapi/v3/batchorders",
        "/fapi/v3/batchorders",
    ):
        return "batch"
    if "batch" in e:
        return "batch"
    if "order" in e:
        return "order"
    raise _err(
        "endpoint",
        f"unknown endpoint {endpoint!r}",
        ("order", "batch"),
    )


def _check_allowed(
    active: Mapping[str, Any],
    allowed: Iterable[str],
    label: str,
) -> None:
    allowed_set = frozenset(allowed)
    for key in active:
        if key not in allowed_set:
            raise _err(
                key,
                f"parameter is not allowed for {label}",
                allowed_set,
            )


def _check_mandatory(
    active: Mapping[str, Any],
    mandatory: Iterable[str],
    label: str,
) -> None:
    mandatory_set = frozenset(mandatory)
    missing = sorted(p for p in mandatory_set if p not in active)
    if missing:
        raise _err(
            missing[0],
            f"missing mandatory parameter for {label}; mandatory set: "
            f"{sorted(mandatory_set)}",
            mandatory_set,
        )


def _check_enum(param: str, value: Any, allowed: Iterable[str]) -> None:
    allowed_tuple = tuple(allowed)
    if value not in allowed_tuple:
        raise _err(
            param,
            f"invalid value {value!r}; allowed values: {list(allowed_tuple)}",
            allowed_tuple,
        )


def validate_chase_offset_type(
    param: str, value: Any, allowed: Iterable[str] = CHASE_OFFSET_TYPES
) -> None:
    """Validate a chase offset-type parameter (ABSOLUTE only for chaseOffsetType)."""
    if value is None:
        return
    _check_enum(param, value, allowed)


def validate_max_chase_offset_type(param: str, value: Any) -> None:
    """Validate maxChaseOffsetType (ABSOLUTE or PERCENTAGE)."""
    if value is None:
        return
    _check_enum(param, value, MAX_CHASE_OFFSET_TYPES)


def _parse_bool(param: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v == "true":
            return True
        if v == "false":
            return False
    raise _err(
        param,
        f"must be a boolean or 'true'/'false'; got {value!r}",
        ("true", "false"),
    )


def _parse_float(param: str, value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        raise _err(param, f"must be numeric; got {value!r}") from None


def _parse_flag_params(
    active: Mapping[str, Any], names: Iterable[str]
) -> Dict[str, bool]:
    parsed: Dict[str, bool] = {}
    for name in names:
        if name in active:
            parsed[name] = _parse_bool(name, active[name])
    return parsed


def _validate_callback_rate(value: Any, endpoint: str) -> None:
    ep = _normalize_endpoint(endpoint)
    low, high = CALLBACK_RATE_BOUNDS[ep]
    rate = _parse_float("callbackRate", value)
    if rate < low or rate > high:
        raise _err(
            "callbackRate",
            f"callbackRate {rate} is out of bounds for endpoint {ep!r}; "
            f"min {low}, max {high}",
            (f"{low}..{high}",),
        )


def _validate_common_enums(
    active: Mapping[str, Any],
    *,
    tif_set: Iterable[str],
) -> None:
    if "side" in active:
        _check_enum("side", active["side"], SIDES)
    if "positionSide" in active:
        _check_enum("positionSide", active["positionSide"], POSITION_SIDE)
    if "timeInForce" in active:
        _check_enum("timeInForce", active["timeInForce"], tif_set)
    if "workingType" in active:
        _check_enum("workingType", active["workingType"], WORKING_TYPE)


def _cross_rules(
    order_type: str,
    active: Mapping[str, Any],
    bools: Mapping[str, bool],
    *,
    endpoint: str,
    peg_allowed: Iterable[str],
    leg_peg: bool,
    partial: bool = False,
) -> None:
    close_pos = bools.get("closePosition", False)
    reduce_only = bools.get("reduceOnly", False)

    if close_pos:
        if order_type not in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
            raise _err(
                "closePosition",
                "closePosition=true is only valid for STOP_MARKET or "
                f"TAKE_PROFIT_MARKET; got {order_type}",
                ("STOP_MARKET", "TAKE_PROFIT_MARKET"),
            )
        if "quantity" in active:
            raise _err(
                "quantity",
                "quantity cannot be combined with closePosition=true",
            )
    if reduce_only:
        ps = active.get("positionSide")
        if isinstance(ps, str) and ps.upper() in ("LONG", "SHORT"):
            raise _err(
                "reduceOnly",
                "reduceOnly is forbidden in Hedge Mode "
                "(positionSide LONG or SHORT)",
            )

    if "pegPriceType" in active:
        peg_allowed_tuple = tuple(peg_allowed)
        if order_type not in ("LIMIT", "STOP", "TAKE_PROFIT"):
            raise _err(
                "pegPriceType",
                "pegPriceType is only valid for LIMIT, STOP or TAKE_PROFIT; "
                f"got {order_type}",
                ("LIMIT", "STOP", "TAKE_PROFIT"),
            )
        _check_enum("pegPriceType", active["pegPriceType"], peg_allowed_tuple)
        if "price" not in active:
            raise _err(
                "price",
                "price must be supplied as 0 when pegPriceType is set",
                ("0",),
            )
        if _parse_float("price", active["price"]) != 0.0:
            raise _err(
                "price",
                "price must be 0 when pegPriceType is set",
                ("0",),
            )

    if order_type == "MARKET" and "timeInForce" in active:
        raise _err(
            "timeInForce",
            "market orders take no timeInForce; omit timeInForce for MARKET",
        )

    if "timeInForce" in active and order_type in (
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
        "TRAILING_STOP_MARKET",
    ):
        if str(active["timeInForce"]).upper() != "GTC":
            raise _err(
                "timeInForce",
                f"only GTC is accepted for {order_type}",
                ("GTC",),
            )

    if (
        not partial
        and order_type in ("STOP_MARKET", "TAKE_PROFIT_MARKET")
        and not close_pos
    ):
        if "quantity" not in active:
            raise _err(
                "quantity",
                f"{order_type} requires quantity unless closePosition=true",
                ("quantity", "closePosition"),
            )

    if "callbackRate" in active:
        _validate_callback_rate(active["callbackRate"], endpoint)

    if not leg_peg and "newClientOrderId" in active:
        cid = active["newClientOrderId"]
        if not isinstance(cid, str) or not NEW_CLIENT_ORDER_ID_PATTERN.match(cid):
            raise _err(
                "newClientOrderId",
                "newClientOrderId must match "
                "^[\\.A-Z\\:/a-z0-9_-]{1,36}$; got "
                f"{cid!r}",
            )


# ---------------------------------------------------------------------------
# Futures validators
# ---------------------------------------------------------------------------


def validate_futures_order(
    order_type: str,
    params: Mapping[str, Any],
    *,
    endpoint: str = "order",
) -> None:
    """Validate a single futures order (`POST /fapi/v3/order` or batch)."""
    _normalize_endpoint(endpoint)
    ot = _normalize_order_type(order_type, FUTURES_ORDER_TYPES)
    active = _prepare_active(params)
    spec = FUTURES_TYPE_SPECS[ot]
    allowed = spec["allowed"]

    if ot == "MARKET" and "timeInForce" in active:
        raise _err(
            "timeInForce",
            "market orders take no timeInForce; omit timeInForce for MARKET",
        )

    _check_allowed(active, allowed, f"futures order type {ot}")

    if "type" in active:
        t = active["type"]
        if not isinstance(t, str) or t.upper() != ot:
            raise _err(
                "type",
                f"type {t!r} does not match order_type {ot!r}",
            )

    mandatory = _FUTURES_BASE_MANDATORY | spec["mandatory"]
    _check_mandatory(active, mandatory, f"futures order type {ot}")

    _validate_common_enums(active, tif_set=TIME_IN_FORCE)
    if "newOrderRespType" in active:
        _check_enum(
            "newOrderRespType", active["newOrderRespType"], NEW_ORDER_RESP_TYPE
        )
    if "stpMode" in active:
        _check_enum("stpMode", active["stpMode"], STP_MODE)

    bools = _parse_flag_params(
        active, ("closePosition", "reduceOnly", "priceProtect")
    )
    _cross_rules(
        ot,
        active,
        bools,
        endpoint=endpoint,
        peg_allowed=PEG_PRICE_TYPE,
        leg_peg=False,
    )


def is_valid_futures_order(
    order_type: str,
    params: Mapping[str, Any],
    *,
    endpoint: str = "order",
) -> bool:
    try:
        validate_futures_order(order_type, params, endpoint=endpoint)
    except OrderSpecError:
        return False
    return True


def build_futures_order_params(
    order_type: str,
    params: Mapping[str, Any],
    *,
    endpoint: str = "order",
) -> Dict[str, Any]:
    """Validate and return the cleaned wire payload (drops None values).

    Camel-case keys are preserved; the normalized ``type`` key is always
    included so the payload is ready to send.
    """
    validate_futures_order(order_type, params, endpoint=endpoint)
    ot = _normalize_order_type(order_type, FUTURES_ORDER_TYPES)
    cleaned = {k: v for k, v in params.items() if v is not None}
    cleaned["type"] = ot
    return cleaned


# ---------------------------------------------------------------------------
# Strategy sub-order validators
# ---------------------------------------------------------------------------


def _coerce_flag_bool(param: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "1"):
            return True
        if v in ("false", "0"):
            return False
    raise _err(
        param,
        f"must be a boolean or 'true'/'false'/'1'/'0'; got {value!r}",
        ("true", "false"),
    )


# snake_case (and any other spelling) aliases accepted on a strategy leg,
# mapped to the canonical camelCase wire names before validation.
_STRATEGY_LEG_KEY_ALIASES: Dict[str, str] = {
    "strategy_sub_id": "strategySubId",
    "security_type": "securityType",
    "position_side": "positionSide",
    "stop_price": "stopPrice",
    "time_in_force": "timeInForce",
    "working_type": "workingType",
    "reduce_only": "reduceOnly",
    "close_position": "closePosition",
    "client_order_id": "clientOrderId",
    "activation_price": "activationPrice",
    "callback_rate": "callbackRate",
    "peg_price_type": "pegPriceType",
    "first_driven_id": "firstDrivenId",
    "first_driven_on": "firstDrivenOn",
    "first_trigger": "firstTrigger",
    "second_driven_id": "secondDrivenId",
    "second_driven_on": "secondDrivenOn",
    "second_trigger": "secondTrigger",
    "price_protect": "priceProtect",
}

_STRATEGY_LEG_ENUM_FIELDS: Tuple[str, ...] = (
    "side",
    "type",
    "positionSide",
    "workingType",
    "timeInForce",
    "firstDrivenOn",
    "secondDrivenOn",
    "firstTrigger",
    "secondTrigger",
)

# STRING-typed scalar leg fields on the wire (an int strategySubId returns
# -1102), coerced to str before json.dumps.
_STRATEGY_LEG_STRING_FIELDS: Tuple[str, ...] = (
    "strategySubId",
    "securityType",
    "symbol",
    "side",
    "type",
    "positionSide",
    "timeInForce",
    "workingType",
    "quantity",
    "price",
    "stopPrice",
    "activationPrice",
    "callbackRate",
    "pegPriceType",
    "clientOrderId",
    "firstDrivenId",
    "firstDrivenOn",
    "firstTrigger",
    "secondDrivenId",
    "secondDrivenOn",
    "secondTrigger",
)

_CANONICAL_LEG_KEYS = frozenset(_LEG_ALLOWED_FIELDS) | frozenset(
    _STRATEGY_LEG_KEY_ALIASES.values()
)

_LEG_KEY_LOOKUP: Dict[str, str] = {
    **{key.lower(): key for key in _CANONICAL_LEG_KEYS},
    **{
        alias.lower(): canonical
        for alias, canonical in _STRATEGY_LEG_KEY_ALIASES.items()
    },
}


def _has_strategy_sub_id(leg: Mapping[str, Any]) -> bool:
    value = leg.get("strategySubId")
    return value is not None and str(value).strip() != ""


def normalize_strategy_legs(
    strategy_type: str,
    legs: Iterable[Mapping[str, Any]],
    *,
    assign_ids: bool = True,
) -> List[dict]:
    """Deep-copy strategy legs, alias snake_case keys and coerce fields.

    Accepts snake_case key aliases (and any casing of the canonical names),
    mapping them to the camelCase wire names. Coerces closePosition/reduceOnly
    to real bools, uppercases the string enum fields and stringifies the
    STRING-typed scalar wire fields (e.g. an int quantity/price/strategySubId).
    Keys whose value is None are dropped so a null field never serializes into
    the ``subOrderList`` wire payload. When ``assign_ids`` is True, legs without
    a non-empty ``strategySubId`` get their 1-based position as the id. Missing
    ``securityType`` defaults to USDT_FUTURES.
    """
    _normalize_order_type(strategy_type, STRATEGY_TYPE, param_name="strategyType")
    normalized: List[dict] = []
    for idx, leg in enumerate(legs):
        if not isinstance(leg, Mapping):
            raise _err("leg", "strategy sub-order must be a mapping/dict")
        src = copy.deepcopy(dict(leg))
        out: Dict[str, Any] = {}
        canonical_sources: Dict[str, Any] = {}
        for key, value in src.items():
            if isinstance(key, str) and key.lower() in _LEG_KEY_LOOKUP:
                canonical = _LEG_KEY_LOOKUP[key.lower()]
                if canonical in canonical_sources and canonical_sources[canonical] != key:
                    raise OrderSpecError(
                        f"leg[{idx}]: conflicting keys "
                        f"{canonical_sources[canonical]!r} and {key!r} both map "
                        f"to {canonical!r}",
                        param=canonical,
                    )
                canonical_sources[canonical] = key
                out[canonical] = value
            else:
                out[key] = value
        for field in ("closePosition", "reduceOnly"):
            if field in out and out[field] is not None:
                out[field] = _coerce_flag_bool(field, out[field])
        for field in _STRATEGY_LEG_ENUM_FIELDS:
            if field in out and isinstance(out[field], str):
                out[field] = out[field].upper()
        for field in _STRATEGY_LEG_STRING_FIELDS:
            if field in out and out[field] is not None:
                value = out[field]
                if not isinstance(value, (list, tuple, dict, set)):
                    out[field] = str(value)
        # Drop None-valued keys so a caller-sent null can never serialize into
        # the subOrderList wire payload (the local validators already ignore
        # None via _prepare_active, so they would never catch it).
        out = {k: v for k, v in out.items() if v is not None}
        normalized.append(out)

    if assign_ids:
        for i, leg in enumerate(normalized):
            if not _has_strategy_sub_id(leg):
                leg["strategySubId"] = str(i + 1)

    for leg in normalized:
        if leg.get("securityType") is None:
            leg["securityType"] = "USDT_FUTURES"
    return normalized


def wire_strategy_triggers(
    strategy_type: str, legs: Sequence[Mapping[str, Any]]
) -> List[dict]:
    """Fill the strategy trigger wiring without overwriting caller values."""
    _normalize_order_type(strategy_type, STRATEGY_TYPE, param_name="strategyType")
    leg_list: List[dict] = [copy.deepcopy(dict(leg)) for leg in legs]
    if not leg_list:
        return leg_list
    first_id = leg_list[0].get("strategySubId")
    second_id = (
        leg_list[1].get("strategySubId") if len(leg_list) > 1 else None
    )
    driven_values = {"firstDrivenId": first_id, "secondDrivenId": second_id}
    for leg in leg_list:
        for key, val in driven_values.items():
            if val is not None and leg.get(key) is None:
                leg[key] = val
        for key, default in STRATEGY_TRIGGER_DEFAULTS.items():
            if leg.get(key) is None:
                leg[key] = default
    return leg_list


def validate_strategy_sub_order(leg: Mapping[str, Any], strategy_type: str) -> None:
    """Validate one sub-order leg of a strategy order."""
    _normalize_order_type(strategy_type, STRATEGY_TYPE, param_name="strategyType")
    if not isinstance(leg, Mapping):
        raise _err("leg", "strategy sub-order must be a mapping/dict")
    active = _prepare_active(leg)

    _check_allowed(active, _LEG_ALLOWED_FIELDS, "strategy sub-order")
    _check_mandatory(
        active, STRATEGY_LEG_MANDATORY_FIELDS, "strategy sub-order"
    )

    if not str(active.get("strategySubId", "")).strip():
        raise _err(
            "strategySubId",
            "strategySubId must be a non-empty sequence number starting from 1",
        )
    if not str(active.get("symbol", "")).strip():
        raise _err("symbol", "symbol must be non-empty")

    _check_enum("securityType", active["securityType"], SECURITY_TYPE)
    _check_enum("side", active["side"], SIDES)
    _check_enum("type", active["type"], FUTURES_ORDER_TYPES)

    ot = str(active["type"]).upper()
    _validate_common_enums(active, tif_set=STRATEGY_TIME_IN_FORCE)

    if "firstDrivenOn" in active:
        _check_enum("firstDrivenOn", active["firstDrivenOn"], DRIVEN_ON)
    if "secondDrivenOn" in active:
        _check_enum("secondDrivenOn", active["secondDrivenOn"], DRIVEN_ON)
    if "firstTrigger" in active:
        _check_enum("firstTrigger", active["firstTrigger"], TRIGGER)
    if "secondTrigger" in active:
        _check_enum("secondTrigger", active["secondTrigger"], TRIGGER)

    mandatory = _LEG_TYPE_MANDATORY[ot]
    _check_mandatory(active, mandatory, f"{ot} strategy leg")

    bools = _parse_flag_params(active, ("closePosition", "reduceOnly"))
    _cross_rules(
        ot,
        active,
        bools,
        endpoint="order",
        peg_allowed=PEG_PRICE_TYPE_STRATEGY,
        leg_peg=True,
    )
    _check_strategy_leg_reduce_only(ot, active, bools)


def _check_strategy_leg_reduce_only(
    ot: str, active: Mapping[str, Any], bools: Mapping[str, bool]
) -> None:
    """Require reduceOnly on a quantity-bearing STOP_MARKET/TAKE_PROFIT_MARKET leg.

    Live evidence: POST /fapi/v3/placeStrategyOrder rejects such a leg with
    -1102 "Mandatory parameter 'reduceOnly' was not sent", burning weight 50.
    Scoped to these two types on the PLACE path only: a bracket ENTRY leg
    (LIMIT or MARKET) legitimately carries quantity without reduceOnly, and
    the updateStrategyOrder (partial) path stays lenient.
    """
    if (
        ot in ("STOP_MARKET", "TAKE_PROFIT_MARKET")
        and "quantity" in active
        and bools.get("closePosition", False) is not True
        and "reduceOnly" not in active
    ):
        raise _err(
            "reduceOnly",
            f"a {ot} strategy leg that carries quantity must send "
            "reduceOnly=true (exit leg), or drop quantity and set "
            "closePosition=true for a full-position exit; the exchange "
            "rejects this leg with -1102 otherwise",
        )


def validate_strategy_update_leg(
    leg: Mapping[str, Any], strategy_type: str
) -> None:
    """Validate one sub-order leg of an updateStrategyOrder call.

    The doc's update sub-order table marks only strategySubId/securityType/
    symbol/side/type as mandatory; quantity, price and timeInForce are optional
    (partial update). Per-type mandatory fields are therefore NOT enforced
    here, but the per-type allowed field set and cross-field rules still are.
    """
    _normalize_order_type(strategy_type, STRATEGY_TYPE, param_name="strategyType")
    if not isinstance(leg, Mapping):
        raise _err("leg", "strategy sub-order must be a mapping/dict")
    active = _prepare_active(leg)

    _check_allowed(active, _LEG_ALLOWED_FIELDS, "strategy sub-order")
    _check_mandatory(
        active, STRATEGY_LEG_MANDATORY_FIELDS, "strategy sub-order"
    )

    if not str(active.get("strategySubId", "")).strip():
        raise _err(
            "strategySubId",
            "strategySubId must be a non-empty sequence number starting from 1",
        )
    if not str(active.get("symbol", "")).strip():
        raise _err("symbol", "symbol must be non-empty")

    _check_enum("securityType", active["securityType"], SECURITY_TYPE)
    _check_enum("side", active["side"], SIDES)
    _check_enum("type", active["type"], FUTURES_ORDER_TYPES)

    ot = str(active["type"]).upper()
    _validate_common_enums(active, tif_set=STRATEGY_TIME_IN_FORCE)

    if "firstDrivenOn" in active:
        _check_enum("firstDrivenOn", active["firstDrivenOn"], DRIVEN_ON)
    if "secondDrivenOn" in active:
        _check_enum("secondDrivenOn", active["secondDrivenOn"], DRIVEN_ON)
    if "firstTrigger" in active:
        _check_enum("firstTrigger", active["firstTrigger"], TRIGGER)
    if "secondTrigger" in active:
        _check_enum("secondTrigger", active["secondTrigger"], TRIGGER)

    bools = _parse_flag_params(active, ("closePosition", "reduceOnly"))
    _cross_rules(
        ot,
        active,
        bools,
        endpoint="order",
        peg_allowed=PEG_PRICE_TYPE_STRATEGY,
        leg_peg=True,
        partial=True,
    )


def is_valid_strategy_sub_order(
    leg: Mapping[str, Any], strategy_type: str
) -> bool:
    try:
        validate_strategy_sub_order(leg, strategy_type)
    except OrderSpecError:
        return False
    return True


def validate_strategy_order(
    strategy_type: str, legs: Iterable[Mapping[str, Any]]
) -> None:
    """Validate strategyType, leg cardinality, sequential ids and each leg."""
    st = _normalize_order_type(
        strategy_type, STRATEGY_TYPE, param_name="strategyType"
    )
    if isinstance(legs, Mapping) or not isinstance(legs, (list, tuple)):
        raise _err(
            "subOrderList",
            "subOrderList must be a list/tuple of sub-order dicts",
        )
    expected = STRATEGY_LEG_COUNTS[st]
    if len(legs) != expected:
        raise _err(
            "subOrderList",
            f"strategyType {st} requires exactly {expected} sub-orders; "
            f"got {len(legs)}",
        )
    for idx, leg in enumerate(legs):
        validate_strategy_sub_order(leg, st)
        if str(leg.get("strategySubId")) != str(idx + 1):
            raise _err(
                "strategySubId",
                f"sub-orders[{idx}].strategySubId must be {str(idx + 1)!r} "
                "(sequential, matching array position); "
                f"got {leg.get('strategySubId')!r}",
            )
    sub_ids = sorted(
        {str(leg.get("strategySubId")) for leg in legs if isinstance(leg, Mapping)}
    )
    for leg in legs:
        if not isinstance(leg, Mapping):
            continue
        for driven in STRATEGY_TRIGGER_DRIVEN_IDS:
            value = leg.get(driven)
            if value is None or str(value).strip() == "":
                raise _err(
                    driven,
                    f"{driven} is required on every strategy leg and must be "
                    f"one of the strategy's sub ids {sub_ids}",
                    sub_ids,
                )
            if str(value) not in sub_ids:
                raise _err(
                    driven,
                    f"{driven} must be one of the strategy's sub ids "
                    f"{sub_ids}; got {value!r}",
                    sub_ids,
                )


def is_valid_strategy_order(
    strategy_type: str, legs: Iterable[Mapping[str, Any]]
) -> bool:
    try:
        validate_strategy_order(strategy_type, legs)
    except OrderSpecError:
        return False
    return True


# ---------------------------------------------------------------------------
# Spot validators
# ---------------------------------------------------------------------------


def validate_spot_order(order_type: str, params: Mapping[str, Any]) -> None:
    """Validate a spot order (`POST /api/v3/order`)."""
    ot = _normalize_order_type(order_type, SPOT_ORDER_TYPES)
    active = _prepare_active(params)
    spec = SPOT_TYPE_SPECS[ot]
    allowed = spec["allowed"]

    if ot == "MARKET" and "timeInForce" in active:
        raise _err(
            "timeInForce",
            "market orders take no timeInForce; omit timeInForce for MARKET",
        )

    _check_allowed(active, allowed, f"spot order type {ot}")

    if "type" in active:
        t = active["type"]
        if not isinstance(t, str) or t.upper() != ot:
            raise _err(
                "type",
                f"type {t!r} does not match order_type {ot!r}",
            )

    mandatory = _SPOT_BASE_MANDATORY | spec["mandatory"]
    _check_mandatory(active, mandatory, f"spot order type {ot}")

    if "side" in active:
        _check_enum("side", active["side"], SIDES)
    if "timeInForce" in active:
        _check_enum(
            "timeInForce", active["timeInForce"], SPOT_TIME_IN_FORCE
        )
    if "selfTradingProtectionMode" in active:
        value = active["selfTradingProtectionMode"]
        try:
            ivalue = int(value)
        except (TypeError, ValueError):
            raise _err(
                "selfTradingProtectionMode",
                f"must be an integer; got {value!r}",
                tuple(str(x) for x in SPOT_SELF_TRADING_PROTECTION_MODES),
            ) from None
        if ivalue not in SPOT_SELF_TRADING_PROTECTION_MODES:
            raise _err(
                "selfTradingProtectionMode",
                f"invalid value {value!r}",
                tuple(str(x) for x in SPOT_SELF_TRADING_PROTECTION_MODES),
            )

    if ot == "MARKET":
        if "quantity" not in active and "quoteOrderQty" not in active:
            raise _err(
                "quantity",
                "MARKET requires quantity or quoteOrderQty",
                ("quantity", "quoteOrderQty"),
            )

    if "newClientOrderId" in active:
        cid = active["newClientOrderId"]
        if not isinstance(cid, str) or not cid:
            raise _err("newClientOrderId", "must be a non-empty string")


def is_valid_spot_order(order_type: str, params: Mapping[str, Any]) -> bool:
    try:
        validate_spot_order(order_type, params)
    except OrderSpecError:
        return False
    return True


def build_spot_order_params(
    order_type: str, params: Mapping[str, Any]
) -> Dict[str, Any]:
    """Validate and return the cleaned spot wire payload (drops None values)."""
    validate_spot_order(order_type, params)
    ot = _normalize_order_type(order_type, SPOT_ORDER_TYPES)
    cleaned = {k: v for k, v in params.items() if v is not None}
    cleaned["type"] = ot
    return cleaned
