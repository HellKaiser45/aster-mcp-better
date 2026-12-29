"""Cached exchangeInfo symbol-filter lookup and pure order preflight validation.

This module is self-contained and does not perform HTTP directly. Callers inject
a fetcher callable (e.g. ``client.get_exchange_info``) and the module parses the
symbol filters from the returned payload.

Violations are never silently corrected or rounded. Each violation carries a
concrete legal value the caller (agent) can retry with.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_CEILING,
    ROUND_FLOOR,
    ROUND_HALF_UP,
)
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "Violation",
    "PriceFilter",
    "LotSizeFilter",
    "SymbolFilters",
    "ExchangeInfoCache",
    "parse_symbol_filters",
    "check_order",
    "format_violations",
    "RULE_TICK_SIZE",
    "RULE_MIN_PRICE",
    "RULE_MAX_PRICE",
    "RULE_STEP_SIZE",
    "RULE_MIN_QTY",
    "RULE_MAX_QTY",
    "RULE_MIN_NOTIONAL",
    "RULE_MAX_ALGO_ORDERS",
    "RULE_NAMES",
]

# ---------------------------------------------------------------------------
# Rule-name constants (machine-readable)
# ---------------------------------------------------------------------------

RULE_TICK_SIZE = "TICK_SIZE"
RULE_MIN_PRICE = "MIN_PRICE"
RULE_MAX_PRICE = "MAX_PRICE"
RULE_STEP_SIZE = "STEP_SIZE"
RULE_MIN_QTY = "MIN_QTY"
RULE_MAX_QTY = "MAX_QTY"
RULE_MIN_NOTIONAL = "MIN_NOTIONAL"
RULE_MAX_ALGO_ORDERS = "MAX_ALGO_ORDERS"

RULE_NAMES = frozenset(
    {
        RULE_TICK_SIZE,
        RULE_MIN_PRICE,
        RULE_MAX_PRICE,
        RULE_STEP_SIZE,
        RULE_MIN_QTY,
        RULE_MAX_QTY,
        RULE_MIN_NOTIONAL,
        RULE_MAX_ALGO_ORDERS,
    }
)

# The five order types counted against MAX_NUM_ALGO_ORDERS.
_ALGO_ORDER_TYPES = frozenset(
    {
        "STOP",
        "TAKE_PROFIT",
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
        "TRAILING_STOP_MARKET",
    }
)

# Order types that consume the MARKET_LOT_SIZE bucket.
_MARKET_ORDER_TYPES = frozenset(
    {
        "MARKET",
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
        "TRAILING_STOP_MARKET",
    }
)


# ---------------------------------------------------------------------------
# Compact filter model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """A single preflight violation with a concrete legal suggestion."""

    param: str
    value: str
    rule: str
    limit: str
    suggestion: Optional[str]


@dataclass(frozen=True)
class PriceFilter:
    min_price: Optional[Decimal]
    max_price: Optional[Decimal]
    tick_size: Optional[Decimal]


@dataclass(frozen=True)
class LotSizeFilter:
    min_qty: Optional[Decimal]
    max_qty: Optional[Decimal]
    step_size: Optional[Decimal]


@dataclass(frozen=True)
class SymbolFilters:
    symbol: str
    price_filter: Optional[PriceFilter]
    lot_size: Optional[LotSizeFilter]
    market_lot_size: Optional[LotSizeFilter]
    min_notional: Optional[Decimal]
    trigger_protect: Optional[Decimal]
    quantity_precision: Optional[int]
    price_precision: Optional[int]
    max_num_orders: Optional[int]
    max_num_algo_orders: Optional[int]


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"not a valid decimal number: {value!r}") from exc


def _opt_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _opt_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: Any) -> str:
    """Format a value for a Violation, avoiding scientific notation."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def _parse_lot(filter_obj: Optional[Dict[str, Any]]) -> Optional[LotSizeFilter]:
    if not filter_obj:
        return None
    return LotSizeFilter(
        min_qty=_opt_decimal(filter_obj.get("minQty")),
        max_qty=_opt_decimal(filter_obj.get("maxQty")),
        step_size=_opt_decimal(filter_obj.get("stepSize")),
    )


def parse_symbol_filters(symbol_object: Dict[str, Any]) -> SymbolFilters:
    """Parse an exchangeInfo symbol object into the compact filter model.

    Missing filter blocks are represented as ``None`` so checks are skipped
    rather than crashing.
    """
    symbol_object = symbol_object or {}
    by_type: Dict[str, Dict[str, Any]] = {}
    for entry in symbol_object.get("filters") or []:
        if isinstance(entry, dict) and entry.get("filterType"):
            by_type[entry["filterType"]] = entry

    price_obj = by_type.get("PRICE_FILTER")
    if price_obj:
        price_filter = PriceFilter(
            min_price=_opt_decimal(price_obj.get("minPrice")),
            max_price=_opt_decimal(price_obj.get("maxPrice")),
            tick_size=_opt_decimal(price_obj.get("tickSize")),
        )
    else:
        price_filter = None

    min_notional_obj = by_type.get("MIN_NOTIONAL")
    min_notional = (
        _opt_decimal(min_notional_obj.get("notional")) if min_notional_obj else None
    )

    max_orders_obj = by_type.get("MAX_NUM_ORDERS")
    max_algo_obj = by_type.get("MAX_NUM_ALGO_ORDERS")

    return SymbolFilters(
        symbol=str(symbol_object.get("symbol", "")),
        price_filter=price_filter,
        lot_size=_parse_lot(by_type.get("LOT_SIZE")),
        market_lot_size=_parse_lot(by_type.get("MARKET_LOT_SIZE")),
        min_notional=min_notional,
        trigger_protect=_opt_decimal(symbol_object.get("triggerProtect")),
        quantity_precision=_opt_int(symbol_object.get("quantityPrecision")),
        price_precision=_opt_int(symbol_object.get("pricePrecision")),
        max_num_orders=_opt_int(max_orders_obj.get("limit")) if max_orders_obj else None,
        max_num_algo_orders=_opt_int(max_algo_obj.get("limit")) if max_algo_obj else None,
    )


def _extract_symbol_object(payload: Any, symbol: str) -> Dict[str, Any]:
    """Return the symbol object from either an exchangeInfo payload or a symbol object."""
    if isinstance(payload, SymbolFilters):
        raise TypeError("expected a dict payload, got SymbolFilters")
    if not isinstance(payload, dict):
        raise TypeError(f"exchangeInfo payload must be a dict, got {type(payload)!r}")
    if "symbols" in payload:
        target = str(symbol).upper()
        for entry in payload.get("symbols") or []:
            if str(entry.get("symbol", "")).upper() == target:
                return entry
        raise KeyError(f"symbol {symbol!r} not found in exchangeInfo payload")
    return payload


# ---------------------------------------------------------------------------
# TTL cache with injectable fetcher
# ---------------------------------------------------------------------------


class ExchangeInfoCache:
    """Per-symbol TTL cache for parsed exchangeInfo filters.

    ``fetcher`` is a callable ``fetcher(symbol) -> payload`` where ``payload``
    is either a full exchangeInfo dict (containing ``symbols``) or a single
    symbol object (containing ``filters``). It is only invoked on a cache miss
    or after expiry/invalidation.
    """

    def __init__(
        self,
        fetcher: Callable[[str], Any],
        ttl: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetcher = fetcher
        self._ttl = ttl
        self._clock = clock
        self._cache: Dict[str, Tuple[SymbolFilters, float]] = {}

    def get(self, symbol: str) -> SymbolFilters:
        key = str(symbol).upper()
        now = self._clock()
        entry = self._cache.get(key)
        if entry is not None and entry[1] > now:
            return entry[0]
        payload = self._fetcher(key)
        if isinstance(payload, SymbolFilters):
            filters = payload
        else:
            filters = parse_symbol_filters(_extract_symbol_object(payload, key))
        self._cache[key] = (filters, now + self._ttl)
        return filters

    def peek(self, symbol: str) -> Optional[SymbolFilters]:
        """Return cached filters if warm, without ever calling the fetcher."""
        key = str(symbol).upper()
        entry = self._cache.get(key)
        if entry is not None and entry[1] > self._clock():
            return entry[0]
        return None

    def invalidate(self, symbol: Optional[str] = None) -> None:
        if symbol is None:
            self._cache.clear()
        else:
            self._cache.pop(str(symbol).upper(), None)


# ---------------------------------------------------------------------------
# Decimal alignment helpers
# ---------------------------------------------------------------------------


def _align_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step is None or step == 0:
        return value
    turns = (value / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return turns * step


def _floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step is None or step == 0:
        return value
    turns = (value / step).to_integral_value(rounding=ROUND_FLOOR)
    return turns * step


def _ceil_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step is None or step == 0:
        return value
    turns = (value / step).to_integral_value(rounding=ROUND_CEILING)
    return turns * step


def _align_clamp(
    value: Decimal,
    step: Optional[Decimal],
    min_val: Optional[Decimal],
    max_val: Optional[Decimal],
) -> Decimal:
    """Return the value aligned to ``step`` and clamped into ``[min_val, max_val]``."""
    v = _align_to_step(value, step) if step else value
    if min_val is not None and v < min_val:
        v = _ceil_to_step(min_val, step) if step else min_val
        if step and v < min_val:
            v = _ceil_to_step(v + step, step)
    if max_val is not None and v > max_val:
        v = _floor_to_step(max_val, step) if step else max_val
    return v


# ---------------------------------------------------------------------------
# Pure validator
# ---------------------------------------------------------------------------


def _coerce_info(symbol_info: Any) -> SymbolFilters:
    if isinstance(symbol_info, SymbolFilters):
        return symbol_info
    return parse_symbol_filters(symbol_info)


def _check_price_value(
    info: SymbolFilters, param: str, raw: Any, violations: List[Violation]
) -> None:
    pf = info.price_filter
    if pf is None:
        return
    val = _to_decimal(raw)
    if pf.tick_size and val % pf.tick_size != 0:
        suggestion = _align_clamp(val, pf.tick_size, pf.min_price, pf.max_price)
        violations.append(
            Violation(
                param=param,
                value=_fmt(val),
                rule=RULE_TICK_SIZE,
                limit=_fmt(pf.tick_size),
                suggestion=_fmt(suggestion),
            )
        )
    if pf.min_price is not None and val < pf.min_price:
        suggestion = (
            _align_clamp(pf.min_price, pf.tick_size, pf.min_price, pf.max_price)
            if pf.tick_size
            else pf.min_price
        )
        violations.append(
            Violation(
                param=param,
                value=_fmt(val),
                rule=RULE_MIN_PRICE,
                limit=_fmt(pf.min_price),
                suggestion=_fmt(suggestion),
            )
        )
    if pf.max_price is not None and val > pf.max_price:
        suggestion = (
            _align_clamp(pf.max_price, pf.tick_size, pf.min_price, pf.max_price)
            if pf.tick_size
            else pf.max_price
        )
        violations.append(
            Violation(
                param=param,
                value=_fmt(val),
                rule=RULE_MAX_PRICE,
                limit=_fmt(pf.max_price),
                suggestion=_fmt(suggestion),
            )
        )


def check_order(
    symbol_info: Any,
    *,
    order_type: str,
    quantity: Any = None,
    price: Any = None,
    stop_price: Any = None,
    market: bool = False,
    reduce_only: bool = False,
    open_algo_orders: Optional[int] = None,
) -> List[Violation]:
    """Validate an order against parsed symbol filters, returning violations.

    Never mutates or rounds any caller-supplied value. All suggestions are
    computed with ``Decimal``. Missing filter blocks are skipped.
    """
    info = _coerce_info(symbol_info)
    violations: List[Violation] = []
    ot = str(order_type or "").upper()

    # ---- price and stop_price against the price filter ----
    if price is not None:
        _check_price_value(info, "price", price, violations)
    if stop_price is not None:
        _check_price_value(info, "stop_price", stop_price, violations)

    # ---- quantity against LOT_SIZE or MARKET_LOT_SIZE ----
    use_market_lot = market or ot in _MARKET_ORDER_TYPES
    lot = info.market_lot_size if use_market_lot else info.lot_size

    if quantity is not None and lot is not None:
        qty = _to_decimal(quantity)
        if lot.step_size and qty % lot.step_size != 0:
            suggestion = _align_clamp(qty, lot.step_size, lot.min_qty, lot.max_qty)
            violations.append(
                Violation(
                    param="quantity",
                    value=_fmt(qty),
                    rule=RULE_STEP_SIZE,
                    limit=_fmt(lot.step_size),
                    suggestion=_fmt(suggestion),
                )
            )
        if lot.min_qty is not None and qty < lot.min_qty:
            suggestion = (
                _align_clamp(lot.min_qty, lot.step_size, lot.min_qty, lot.max_qty)
                if lot.step_size
                else lot.min_qty
            )
            violations.append(
                Violation(
                    param="quantity",
                    value=_fmt(qty),
                    rule=RULE_MIN_QTY,
                    limit=_fmt(lot.min_qty),
                    suggestion=_fmt(suggestion),
                )
            )
        if lot.max_qty is not None and qty > lot.max_qty:
            suggestion = (
                _align_clamp(lot.max_qty, lot.step_size, lot.min_qty, lot.max_qty)
                if lot.step_size
                else lot.max_qty
            )
            violations.append(
                Violation(
                    param="quantity",
                    value=_fmt(qty),
                    rule=RULE_MAX_QTY,
                    limit=_fmt(lot.max_qty),
                    suggestion=_fmt(suggestion),
                )
            )

    # ---- notional against MIN_NOTIONAL ----
    # reduceOnly orders are exempt from the notional minimum (futures-v3.md
    # L7333: "Order's notional must be no smaller than 5.0 (unless you choose
    # reduce only)").
    price_ref = price if price is not None else stop_price
    if (
        not reduce_only
        and info.min_notional is not None
        and quantity is not None
        and price_ref is not None
    ):
        qty = _to_decimal(quantity)
        pref = _to_decimal(price_ref)
        if pref > 0:
            notional = qty * pref
            if notional < info.min_notional:
                step = lot.step_size if (lot is not None and lot.step_size) else None
                if step is None and info.lot_size is not None:
                    step = info.lot_size.step_size
                required_qty = info.min_notional / pref
                if step:
                    required_qty = _ceil_to_step(required_qty, step)
                if lot is not None and lot.min_qty is not None:
                    if required_qty < lot.min_qty:
                        required_qty = (
                            _ceil_to_step(lot.min_qty, step) if step else lot.min_qty
                        )
                violations.append(
                    Violation(
                        param="quantity",
                        value=_fmt(qty),
                        rule=RULE_MIN_NOTIONAL,
                        limit=_fmt(info.min_notional),
                        suggestion=_fmt(required_qty),
                    )
                )

    # ---- algo-order cap ----
    if (
        open_algo_orders is not None
        and info.max_num_algo_orders is not None
        and ot in _ALGO_ORDER_TYPES
        and open_algo_orders >= info.max_num_algo_orders
    ):
        violations.append(
            Violation(
                param="open_algo_orders",
                value=str(open_algo_orders),
                rule=RULE_MAX_ALGO_ORDERS,
                limit=str(info.max_num_algo_orders),
                suggestion=(
                    "cancel an open algo order first "
                    f"(cap {info.max_num_algo_orders})"
                ),
            )
        )

    # triggerProtect is NOT a placement-time gap rule. futures-v3.md
    # L2688-2691: with priceProtect=true, WHEN PRICE REACHES stopPrice the
    # difference rate between MARK_PRICE and CONTRACT_PRICE cannot exceed the
    # symbol's triggerProtect. It is a mark-vs-last guard evaluated at trigger
    # time and cannot be evaluated from placement-time data.

    return violations


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def format_violations(violations: List[Violation]) -> str:
    """Render violations as a short agent-readable message, one line each."""
    lines: List[str] = []
    for v in violations:
        line = (
            f"{v.param}={v.value} violates {v.rule} "
            f"(limit {v.limit})"
        )
        if v.suggestion is not None:
            line += f"; suggested legal value: {v.suggestion}"
        lines.append(line)
    return "\n".join(lines)
