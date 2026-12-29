"""Unit tests for aster_mcp.preflight using the live BTCUSDT exchangeInfo fixture."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from aster_mcp.preflight import (
    ExchangeInfoCache,
    RULE_MAX_ALGO_ORDERS,
    RULE_MAX_QTY,
    RULE_MIN_NOTIONAL,
    RULE_NAMES,
    RULE_STEP_SIZE,
    SymbolFilters,
    check_order,
    format_violations,
    parse_symbol_filters,
)


def _load_fixture() -> dict:
    here = Path(__file__).resolve()
    for ancestor in here.parents:
        candidate = ancestor / "research" / "docs" / "exchangeinfo-btcusdt.json"
        if candidate.exists():
            return json.loads(candidate.read_text())
    raise FileNotFoundError("exchangeinfo-btcusdt.json fixture not found")


@pytest.fixture(scope="module")
def exchange_info() -> dict:
    return _load_fixture()


@pytest.fixture(scope="module")
def btc_info(exchange_info) -> SymbolFilters:
    for entry in exchange_info["symbols"]:
        if entry["symbol"] == "BTCUSDT":
            return parse_symbol_filters(entry)
    raise AssertionError("BTCUSDT not in fixture")


# ---------------------------------------------------------------------------
# Filter extraction from the live fixture
# ---------------------------------------------------------------------------


def test_live_btcusdt_yields_min_notional_5_and_algo_cap_10(btc_info):
    assert btc_info.min_notional == Decimal("5")
    assert btc_info.max_num_algo_orders == 10


def test_live_btcusdt_filter_values(btc_info):
    assert btc_info.price_filter.tick_size == Decimal("0.1")
    assert btc_info.price_filter.min_price == Decimal("1")
    assert btc_info.price_filter.max_price == Decimal("1000000")
    assert btc_info.lot_size.step_size == Decimal("0.001")
    assert btc_info.lot_size.min_qty == Decimal("0.001")
    assert btc_info.lot_size.max_qty == Decimal("1000")
    assert btc_info.market_lot_size.max_qty == Decimal("120")
    assert btc_info.trigger_protect == Decimal("0.0200")
    assert btc_info.quantity_precision == 3
    assert btc_info.price_precision == 1
    assert btc_info.max_num_orders == 200


# ---------------------------------------------------------------------------
# check_order behaviour
# ---------------------------------------------------------------------------


def test_quantity_too_many_decimals_flagged_with_step_aligned_suggestion(btc_info):
    violations = check_order(
        btc_info, order_type="LIMIT", quantity=Decimal("0.0015"), price=Decimal("50000")
    )
    step_violations = [v for v in violations if v.rule == RULE_STEP_SIZE]
    assert len(step_violations) == 1
    v = step_violations[0]
    assert v.param == "quantity"
    assert v.suggestion is not None
    suggestion = Decimal(v.suggestion)
    # suggestion must be a legal step multiple
    assert suggestion % btc_info.lot_size.step_size == 0
    assert suggestion == Decimal("0.002")


def test_below_minimum_notional_flagged_with_min_quantity_suggestion(btc_info):
    # 0.001 * 1000 = 1 < MIN_NOTIONAL 5; notional is the only violation
    violations = check_order(
        btc_info, order_type="LIMIT", quantity=Decimal("0.001"), price=Decimal("1000")
    )
    notional_violations = [v for v in violations if v.rule == RULE_MIN_NOTIONAL]
    assert len(notional_violations) == 1
    v = notional_violations[0]
    assert v.limit == "5"
    assert v.suggestion == "0.005"  # ceil(5 / 1000) aligned to step 0.001


def test_market_order_uses_market_lot_size(btc_info):
    # MARKET_LOT_SIZE maxQty is 120; LOT_SIZE maxQty is 1000.
    market_violations = check_order(
        btc_info, order_type="MARKET", quantity=Decimal("200"), market=True
    )
    rules = {v.rule for v in market_violations}
    assert RULE_MAX_QTY in rules
    max_qty = [v for v in market_violations if v.rule == RULE_MAX_QTY][0]
    assert max_qty.limit == "120"

    # Same quantity as a LIMIT uses LOT_SIZE (max 1000): no MAX_QTY violation.
    limit_violations = check_order(
        btc_info, order_type="LIMIT", quantity=Decimal("200"), market=False
    )
    assert RULE_MAX_QTY not in {v.rule for v in limit_violations}


def test_algo_cap_triggers_only_for_five_algo_types(btc_info):
    algo_types = [
        "STOP",
        "TAKE_PROFIT",
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
        "TRAILING_STOP_MARKET",
    ]
    non_algo_types = ["LIMIT", "MARKET"]

    for ot in algo_types:
        violations = check_order(btc_info, order_type=ot, open_algo_orders=10)
        assert RULE_MAX_ALGO_ORDERS in {v.rule for v in violations}, ot

    for ot in non_algo_types:
        violations = check_order(btc_info, order_type=ot, open_algo_orders=10)
        assert RULE_MAX_ALGO_ORDERS not in {v.rule for v in violations}, ot

    # Below the cap: no violation.
    violations = check_order(btc_info, order_type="STOP", open_algo_orders=9)
    assert RULE_MAX_ALGO_ORDERS not in {v.rule for v in violations}


def test_trigger_protect_is_not_a_placement_gap_rule(btc_info):
    # futures-v3.md L2688-2691: triggerProtect is a mark-vs-last guard checked
    # WHEN PRICE REACHES stopPrice, not a minimum gap between price and
    # stopPrice at placement. Any distance must be accepted.
    assert "TRIGGER_PROTECT" not in RULE_NAMES

    for price, stop_price in (
        (Decimal("50000"), Decimal("50050")),
        (Decimal("99000"), Decimal("99300")),
        (Decimal("99000"), Decimal("98999.9")),
    ):
        violations = check_order(
            btc_info, order_type="STOP", price=price, stop_price=stop_price
        )
        assert all(v.rule != "TRIGGER_PROTECT" for v in violations), (
            price,
            stop_price,
            violations,
        )
        # tick-valid STOP prices produce no violations at all
        assert violations == [], (price, stop_price, violations)


def test_reduce_only_is_exempt_from_min_notional(btc_info):
    # 0.001 * 1000 = 1 < MIN_NOTIONAL 5, but reduceOnly orders are exempt
    # (futures-v3.md L7333).
    violations = check_order(
        btc_info,
        order_type="LIMIT",
        quantity=Decimal("0.001"),
        price=Decimal("1000"),
        reduce_only=True,
    )
    assert RULE_MIN_NOTIONAL not in {v.rule for v in violations}

    # Same order without reduce_only still reports MIN_NOTIONAL.
    violations = check_order(
        btc_info,
        order_type="LIMIT",
        quantity=Decimal("0.001"),
        price=Decimal("1000"),
    )
    assert RULE_MIN_NOTIONAL in {v.rule for v in violations}


def test_unparseable_number_raises_value_error(btc_info):
    with pytest.raises(ValueError):
        check_order(
            btc_info,
            order_type="LIMIT",
            quantity="not-a-number",
            price=Decimal("50000"),
        )

def test_check_order_never_mutates_or_rounds_inputs(btc_info):
    quantity = Decimal("0.0015")
    price = Decimal("50000")
    quantity_copy = quantity
    price_copy = price
    quantity_before = str(quantity)
    price_before = str(price)

    violations = check_order(
        btc_info, order_type="LIMIT", quantity=quantity, price=price
    )

    # Violations were produced, but inputs are untouched and unrounded.
    assert {v.rule for v in violations} >= {RULE_STEP_SIZE}
    assert quantity is quantity_copy
    assert price is price_copy
    assert str(quantity) == quantity_before == "0.0015"
    assert str(price) == price_before == "50000"


def test_missing_filter_block_is_tolerated():
    empty_info = parse_symbol_filters({"symbol": "NOPE", "filters": []})
    assert check_order(
        empty_info,
        order_type="LIMIT",
        quantity=Decimal("1"),
        price=Decimal("1"),
        stop_price=Decimal("0.5"),
        open_algo_orders=1000,
    ) == []


def test_format_violations_is_one_line_per_violation(btc_info):
    violations = check_order(
        btc_info, order_type="LIMIT", quantity=Decimal("0.0015"), price=Decimal("50000")
    )
    text = format_violations(violations)
    lines = text.splitlines()
    assert len(lines) == len(violations)
    line = lines[0]
    assert "quantity" in line
    assert "STEP_SIZE" in line
    assert "0.002" in line


# ---------------------------------------------------------------------------
# TTL cache with injectable fetcher
# ---------------------------------------------------------------------------


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_cache(exchange_info, ttl=10.0):
    calls = []
    clock = _FakeClock()

    def fetcher(symbol):
        calls.append(symbol)
        return exchange_info

    cache = ExchangeInfoCache(fetcher=fetcher, ttl=ttl, clock=clock)
    return cache, calls, clock


def test_cache_hit_returns_same_parsed_filters_without_refetch(exchange_info):
    cache, calls, clock = _make_cache(exchange_info, ttl=10.0)
    first = cache.get("BTCUSDT")
    second = cache.get("BTCUSDT")
    assert first is second
    assert calls == ["BTCUSDT"]
    assert first.min_notional == Decimal("5")


def test_cache_expires_after_ttl(exchange_info):
    cache, calls, clock = _make_cache(exchange_info, ttl=10.0)
    cache.get("BTCUSDT")
    assert len(calls) == 1

    clock.advance(9.0)
    cache.get("BTCUSDT")
    assert len(calls) == 1  # still fresh

    clock.advance(2.0)  # total 11 > ttl
    cache.get("BTCUSDT")
    assert len(calls) == 2


def test_cache_invalidation_forces_refetch(exchange_info):
    cache, calls, clock = _make_cache(exchange_info, ttl=100.0)
    cache.get("BTCUSDT")
    assert len(calls) == 1

    cache.invalidate("BTCUSDT")
    cache.get("BTCUSDT")
    assert len(calls) == 2

    cache.invalidate()  # clear all
    cache.get("BTCUSDT")
    assert len(calls) == 3


def test_cache_accepts_symbol_object_fetcher(exchange_info):
    btc_symbol = next(s for s in exchange_info["symbols"] if s["symbol"] == "BTCUSDT")
    calls = []

    def fetcher(symbol):
        calls.append(symbol)
        return btc_symbol

    cache = ExchangeInfoCache(fetcher=fetcher, ttl=60.0, clock=lambda: 0.0)
    info = cache.get("BTCUSDT")
    assert info.max_num_algo_orders == 10
    assert calls == ["BTCUSDT"]
