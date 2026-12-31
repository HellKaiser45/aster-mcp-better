"""Agent-facing surface registry for aster-mcp-better.

Single source of truth for the text sent to the MCP client: short tool
descriptions, tags, read-only hints, weights, server instructions, and the
generated reference resources. Human documentation stays in the tool
docstrings in ``simple_server.py``.

Resources:
- ``aster://ref/orders``  generated from ``order_rules.py``
- ``aster://ref/tools``   generated from ``TOOL_META``
- ``aster://ref/errors``  error code -> remedy, from order_rules + API docs
- ``aster://ref/gotchas`` the "Gotcha:" sentences moved verbatim out of the
  old tool descriptions
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Set, Tuple

from . import order_rules


@dataclass(frozen=True)
class ToolMeta:
    short: str
    tags: Set[str]
    read_only: bool
    weight: Optional[int]


# Phase 2: 74 tools consolidated to 16 via discriminators.
TOOL_META: Dict[str, ToolMeta] = {
    "order_place": ToolMeta(
        short="Place futures order; take_profit_price/stop_loss_price fixed-exit bracket (trailing exits: use strategy_place raw legs), or orders=[...] batch max 5. w=0/5.",
        tags={"orders", "write"},
        read_only=False,
        weight=0,
    ),
    "order_modify": ToolMeta(
        short="Amend open LIMIT futures order(s): one or orders=[...] batch. w=1/5.",
        tags={"orders", "write"},
        read_only=False,
        weight=1,
    ),
    "order_cancel": ToolMeta(
        short="Cancel futures/spot: scope ID|CLIENT_ID|LIST|SYMBOL_ALL|ALL|STRATEGY. w=1+.",
        tags={"orders", "write"},
        read_only=False,
        weight=1,
    ),
    "order_get": ToolMeta(
        short="Get futures/spot order (open/any) by id or client id. w=1.",
        tags={"orders", "read"},
        read_only=True,
        weight=1,
    ),
    "order_list": ToolMeta(
        short="List orders: filter OPEN|ALL|KNOWN|MY_TRADES, futures/spot. w=0-40/local.",
        tags={"orders", "read"},
        read_only=True,
        weight=1,
    ),
    "order_status": ToolMeta(
        short="Composite: open orders, journal, bracket coverage for a symbol. w<=51.",
        tags={"orders", "read"},
        read_only=True,
        weight=1,
    ),
    "strategy_place": ToolMeta(
        short="Raw OTO/OCO/OTOCO from sub_orders. w=50. Matrix: aster://ref/orders.",
        tags={"strategy", "orders", "write"},
        read_only=False,
        weight=50,
    ),
    "strategy_modify": ToolMeta(
        short="Modify strategy: mode UPDATE sub-orders or REPLACE leg price. w=50/55.",
        tags={"strategy", "orders", "write"},
        read_only=False,
        weight=50,
    ),
    "strategy_get": ToolMeta(
        short="Query strategy orders: filter OPEN or HISTORY (90d). w=5.",
        tags={"strategy", "read"},
        read_only=True,
        weight=5,
    ),
    "chase_order": ToolMeta(
        short="Chase order: mode PLACE BBO-pegged GTX or UPDATE. w=1.",
        tags={"chase", "write"},
        read_only=False,
        weight=1,
    ),
    "countdown_cancel_all": ToolMeta(
        short="Auto-cancel open futures orders on symbol after ms. w=10.",
        tags={"orders", "write"},
        read_only=False,
        weight=10,
    ),
    "spot_place": ToolMeta(
        short="Place spot order; MARKET may use quote_order_qty. w=1. Matrix: aster://ref/orders.",
        tags={"orders", "write", "spot"},
        read_only=False,
        weight=1,
    ),
    "market_data": ToolMeta(
        short="Public market data: kind TICKER|BOOK|..., market FUTURES|SPOT. w=1-50.",
        tags={"market", "read"},
        read_only=True,
        weight=1,
    ),
    "account_get": ToolMeta(
        short="Read account: view POSITIONS|BALANCE|..., futures/spot. w=1-30.",
        tags={"account", "read"},
        read_only=True,
        weight=5,
    ),
    "account_set": ToolMeta(
        short="Change settings: setting SET_LEVERAGE|..., transfers. w=1-50.",
        tags={"account", "write"},
        read_only=False,
        weight=1,
    ),
    "server_info": ToolMeta(
        short="Server metadata (INFO) or futures REST ping (PING). w=0-1/local.",
        tags={"meta", "read"},
        read_only=True,
        weight=0,
    ),
}

# Profiles (Phase 2/3). Default is full.
PROFILES = ("full", "core", "readonly")
DEFAULT_PROFILE = "full"

# core: order lifecycle + strategy + market_data + account_get + spot_place
# + server_info = 13. Excluded: chase_order, countdown_cancel_all, account_set.
CORE_TOOLS = (
    "order_place",
    "order_modify",
    "order_cancel",
    "order_get",
    "order_list",
    "order_status",
    "strategy_place",
    "strategy_modify",
    "strategy_get",
    "market_data",
    "account_get",
    "spot_place",
    "server_info",
)


SERVER_INSTRUCTIONS = (
    "Operating playbook for the Aster DEX MCP server:\n"
    "1. Read aster://ref/orders before the first order placement in a session; "
    "aster://ref/tools lists every tool, aster://ref/errors maps error codes to "
    "fixes, aster://ref/gotchas collects per-tool caveats.\n"
    "2. Signed tools require account_id (EIP-712); public market data tools need "
    "no account_id and are never signed.\n"
    "3. For order state call order_status first: it merges open orders, the "
    "local journal and bracket coverage in one response.\n"
    "4. Place a futures order with order_place; add take_profit_price and/or "
    "stop_loss_price to get an OTOCO/OTO bracket instead of placing exits "
    "separately.\n"
    "5. Validation errors name the parameter, the allowed set and a hint; fix "
    "and retry instead of re-reading docs.\n"
    "6. Respect weight: avoid tight polling on weight >= 5 endpoints.\n"
)


# ---------------------------------------------------------------------------
# Gotchas (moved verbatim out of the old per-tool descriptions)
# ---------------------------------------------------------------------------

# Keyed by (new_tool_name, discriminator_label); None = no discriminator.
GOTCHAS: Dict[Tuple[str, Optional[str]], str] = {
    ("server_info", "PING"): "Gotcha: verifies transport reachability only, not credentials.",
    ("server_info", "INFO"): "Gotcha: kind=INFO is local server metadata only; kind=PING makes an HTTP call to the futures ping endpoint to check REST reachability.",
    # market_data
    ("market_data", "FUTURES/TICKER"): "Gotcha: symbol is required here, so the weight stays 1.",
    ("market_data", "FUTURES/BOOK"): "Gotcha: valid limits are 5, 10, 20, 50, 100, 500, 1000; the default limit 100 costs weight 5.",
    ("market_data", "FUTURES/KLINES"): "Gotcha: omit since for the most recent bars; limit max is 1500 per spec.",
    ("market_data", "FUTURES/PREMIUM"): "Gotcha: this is the latest funding snapshot, not the historical funding-rate series; use kind=FUNDING for history. Omit symbol for all symbols.",
    ("market_data", "FUTURES/EXCHANGE_INFO"): "Gotcha: filters here define valid price/quantity grids before placing orders.",
    ("market_data", "FUTURES/FUNDING_INFO"): "Gotcha: this is configuration (cap/floor/interval), not the live or historical funding rate.",
    ("market_data", "FUTURES/BOOK_TICKER"): "Gotcha: omitting symbol costs weight 2.",
    ("market_data", "SPOT/TICKER"): "Gotcha: symbol is required here so weight is 1.",
    ("market_data", "SPOT/PRICE"): "Gotcha: omitting symbol returns a large array and costs weight 2.",
    ("market_data", "SPOT/BOOK"): "Gotcha: valid limits are 5, 10, 20, 50, 100, 500, 1000; the default limit 100 costs weight 5.",
    ("market_data", "SPOT/KLINES"): "Gotcha: omit since for the most recent bars.",
    ("market_data", "SPOT/EXCHANGE_INFO"): "Gotcha: use the filters here to validate spot price and quantity grids.",
    ("market_data", "SPOT/TRADES"): "Gotcha: only market trades filled on the spot order book are returned.",
    ("market_data", "SPOT/BOOK_TICKER"): "Gotcha: omitting symbol costs weight 2.",
    # order_place / order_modify / order_cancel
    ("order_place", "orders"): "Gotcha: orders are processed concurrently and not atomically; results follow request order and failures are per item.",
    ("order_modify", "orders"): "Gotcha: each order succeeds or fails independently; only LIMIT orders can be amended and modification resets time priority.",
    ("order_cancel", "FUTURES/ID"): "Gotcha: provide exactly one identifier; unknown or already-filled orders return an error body.",
    ("order_cancel", "FUTURES/SYMBOL_ALL"): "Gotcha: affects every open order on that symbol and does not touch other symbols; confirm before calling.",
    ("order_cancel", "FUTURES/LIST"): "Gotcha: at least one list is required and each list holds at most 10 ids; results report per-order success or error.",
    ("order_cancel", "SPOT/ID"): "Gotcha: provide exactly one identifier; the order must still be open.",
    ("order_cancel", "SPOT/SYMBOL_ALL"): "Gotcha: affects every open spot order on that symbol only; confirm before calling.",
    # order_get / order_list / order_status
    ("order_get", "FUTURES/open=False"): "Gotcha: canceled/expired orders with no fills older than 7 days are not found.",
    ("order_get", "FUTURES/open=True"): "Gotcha: if the order is already filled or canceled the API returns an Order does not exist error.",
    ("order_get", "SPOT/open=False"): "Gotcha: old canceled orders may no longer be returned.",
    ("order_get", "SPOT/open=True"): "Gotcha: filled or canceled orders return an Order does not exist error.",
    ("order_list", "FUTURES/OPEN"): "Gotcha: always pass symbol when possible because omitting it costs weight 40.",
    ("order_list", "FUTURES/KNOWN"): "Gotcha: only orders placed by this server on this machine are recorded; entries never contain credentials or signatures.",
    ("order_list", "FUTURES/ALL"): "Gotcha: query window is limited (7 days by default), and weight is 5.",
    ("order_list", "FUTURES/MY_TRADES"): "Gotcha: if no time range is sent the last 7 days are returned; max span is 7 days.",
    ("order_list", "SPOT/OPEN"): "Gotcha: always pass symbol when possible because omitting it costs weight 40.",
    ("order_list", "SPOT/ALL"): "Gotcha: defaults to the last 7 days and costs weight 5.",
    ("order_list", "SPOT/MY_TRADES"): "Gotcha: weight 5; default window is the last 7 days.",
    ("order_status", None): "Gotcha: the API cannot enumerate strategy orders, so brackets are resolved only from journal records; unjournaled brackets appear as orphan_legs only when exit-like open orders are visible.",
    # chase / spot / countdown
    ("chase_order", "PLACE"): "Gotcha: strategy_get/order_cancel reject the CHASE strategy type; the chase strategyId/clientStrategyId is recorded in the journal (order_list filter=KNOWN) and cancelled via order_cancel(order_id=<leg order id>); client_strategy_id max 28 chars.",
    ("chase_order", "UPDATE"): "Gotcha: check failureCode/updateStatus because HTTP 200 may carry FAIL.",
    ("spot_place", None): "Gotcha: MARKET buys may use quote_order_qty instead of quantity; LIMIT requires time_in_force; MARKET must omit it; FOK is rejected on spot with -1115 INVALID_TIF.",
    ("countdown_cancel_all", None): "Gotcha: heartbeat the endpoint to keep the timer alive; weight 10.",
    # account_get
    ("account_get", "FUTURES/BALANCE"): "Gotcha: weight 5, so avoid tight polling; use the user data stream for live balance updates.",
    ("account_get", "FUTURES/POSITIONS"): "Gotcha: in one-way mode only BOTH positions appear; weight 5, do not poll in a tight loop.",
    ("account_get", "FUTURES/ACCOUNT"): "Gotcha: response is large and includes zero-size positions for all symbols; weight 5, prefer view=POSITIONS or view=BALANCE when you only need one part.",
    ("account_get", "FUTURES/ACCOUNT_V4"): "Gotcha: identical payload and weight to view=ACCOUNT; do not call both in a loop.",
    ("account_get", "FUTURES/INCOME"): "Gotcha: weight 30; default window is the recent 7 days.",
    ("account_get", "FUTURES/FEES"): "Gotcha: weight 20, so do not poll it repeatedly; rates reflect the account fee tier plus any per-symbol adjustment.",
    ("account_get", "FUTURES/LEVERAGE_BRACKET"): "Gotcha: the plural leverageBrackets path is the maintained one; the singular alias is deprecated.",
    ("account_get", "FUTURES/POSITION_SIDE_DUAL"): "Gotcha: the setting is account-wide across every symbol; weight 30, so do not poll in a tight loop.",
    ("account_get", "FUTURES/STP_MODE"): "Gotcha: applies to every symbol; weight 30, so query it once instead of polling.",
    ("account_get", "SPOT/ACCOUNT"): "Gotcha: returns every spot asset including zero balances; weight 5, avoid tight polling.",
    ("account_get", "SPOT/FEES"): "Gotcha: weight 20, so do not poll it repeatedly; rates reflect the account fee tier.",
    ("account_get", "SPOT/TRANSACTIONS"): "Gotcha: weight 30, avoid tight polling.",
    # account_set
    ("account_set", "SET_LEVERAGE"): "Gotcha: the change affects the symbol's margin requirement and may fail if the resulting leverage is incompatible with an open position.",
    ("account_set", "SET_MARGIN_MODE"): "Gotcha: the exchange rejects changes while open orders or positions exist; changing to the current mode may return NO_NEED_TO_CHANGE_MARGIN_TYPE.",
    ("account_set", "SET_POSITION_SIDE_DUAL"): "Gotcha: account-wide change affecting all symbols; the exchange rejects it while open orders or positions exist, so confirm first.",
    ("account_set", "SET_STP_MODE"): "Gotcha: applies to every symbol and replaces the current STP setting; confirm with the user before calling.",
    ("account_set", "TRANSFER_FUTURES"): "Gotcha: weight 50, so do not poll; confirm the amount and direction before calling.",
    ("account_set", "TRANSFER_SPOT"): "Gotcha: confirm amount and direction; setting=TRANSFER_FUTURES uses weight 50 instead.",
}


# ---------------------------------------------------------------------------
# Generated resource builders
# ---------------------------------------------------------------------------


def _vals(values) -> str:
    return ", ".join(sorted(str(v) for v in values))


def build_order_reference() -> str:
    """Render the order-type x parameter matrix from order_rules.py."""
    lines = ["# Aster v3 order reference (generated from order_rules.py)", ""]

    lines.append("## Futures order types (POST /fapi/v3/order)")
    lines.append("")
    lines.append(f"Order types: {_vals(order_rules.FUTURES_ORDER_TYPES)}")
    lines.append("Mandatory base: symbol, side (plus the order type argument).")
    lines.append("")
    for ot in order_rules.FUTURES_ORDER_TYPES:
        spec = order_rules.FUTURES_TYPE_SPECS[ot]
        mandatory = sorted(spec["mandatory"])
        allowed = sorted(spec["allowed"])
        lines.append(f"### {ot}")
        lines.append(f"- extra mandatory: {', '.join(mandatory) if mandatory else '(none)'}")
        lines.append(f"- allowed: {', '.join(allowed)}")
        lines.append("")

    lines.append("## Spot order types (POST /api/v3/order)")
    lines.append("")
    lines.append(f"Order types: {_vals(order_rules.SPOT_ORDER_TYPES)}")
    lines.append("Mandatory base: symbol, side (plus the order type argument).")
    lines.append(
        "Spot self-trading prevention modes: "
        + _vals(order_rules.SPOT_SELF_TRADING_PROTECTION_MODES)
    )
    lines.append("")
    for ot in order_rules.SPOT_ORDER_TYPES:
        spec = order_rules.SPOT_TYPE_SPECS[ot]
        mandatory = sorted(spec["mandatory"])
        allowed = sorted(spec["allowed"])
        lines.append(f"### {ot}")
        lines.append(f"- extra mandatory: {', '.join(mandatory) if mandatory else '(none)'}")
        if ot == "MARKET":
            lines.append("- one-of: quantity or quoteOrderQty")
        lines.append(f"- allowed: {', '.join(allowed)}")
        lines.append("")

    lines.append("## Strategy orders (POST /fapi/v3/placeStrategyOrder)")
    lines.append("")
    lines.append(f"Strategy types: {_vals(order_rules.STRATEGY_TYPE)}")
    lines.append(
        "Leg cardinality: "
        + ", ".join(
            f"{st}={order_rules.STRATEGY_LEG_COUNTS[st]}"
            for st in order_rules.STRATEGY_TYPE
        )
    )
    lines.append(
        "Mandatory leg fields: " + _vals(order_rules.STRATEGY_LEG_MANDATORY_FIELDS)
    )
    lines.append("Leg allowed fields: " + _vals(order_rules._LEG_ALLOWED_FIELDS))
    lines.append("strategySubId must be sequential from \"1\" matching array position.")
    lines.append("")
    for ot in order_rules.FUTURES_ORDER_TYPES:
        mandatory = sorted(order_rules._LEG_TYPE_MANDATORY[ot])
        lines.append(f"### leg type {ot}")
        lines.append(f"- mandatory: {', '.join(mandatory)}")
        lines.append("")

    lines.append("## Enums")
    lines.append("")
    enum_sets = [
        ("side", order_rules.SIDES),
        ("positionSide", order_rules.POSITION_SIDE),
        ("timeInForce (futures)", order_rules.TIME_IN_FORCE),
        ("timeInForce (spot)", order_rules.SPOT_TIME_IN_FORCE),
        ("timeInForce (strategy leg)", order_rules.STRATEGY_TIME_IN_FORCE),
        ("workingType", order_rules.WORKING_TYPE),
        ("newOrderRespType (futures)", order_rules.NEW_ORDER_RESP_TYPE),
        ("newOrderRespType (spot)", order_rules.SPOT_NEW_ORDER_RESP_TYPE),
        ("stpMode", order_rules.STP_MODE),
        ("pegPriceType", order_rules.PEG_PRICE_TYPE),
        ("pegPriceType (strategy leg)", order_rules.PEG_PRICE_TYPE_STRATEGY),
        ("securityType (strategy leg)", order_rules.SECURITY_TYPE),
        ("strategyType", order_rules.STRATEGY_TYPE),
        ("firstDrivenOn/secondDrivenOn", order_rules.DRIVEN_ON),
        ("firstTrigger/secondTrigger", order_rules.TRIGGER),
    ]
    for name, values in enum_sets:
        lines.append(f"- {name}: {_vals(values)}")
    lines.append("")

    lines.append("## Bounds and patterns")
    lines.append("")
    for endpoint, (low, high) in sorted(order_rules.CALLBACK_RATE_BOUNDS.items()):
        lines.append(f"- callbackRate ({endpoint}): min {low}, max {high}")
    lines.append(
        f"- newClientOrderId pattern: {order_rules.NEW_CLIENT_ORDER_ID_PATTERN.pattern}"
    )
    lines.append("")

    lines.append("## Cross-field rules (enforced by validate_* in order_rules.py)")
    lines.append("")
    lines.append("- closePosition=true only on STOP_MARKET/TAKE_PROFIT_MARKET; forbids quantity but may be combined with reduceOnly.")
    lines.append("- reduceOnly forbidden in hedge mode (positionSide LONG or SHORT).")
    lines.append("- pegPriceType only on LIMIT/STOP/TAKE_PROFIT and requires price=0.")
    lines.append("- timeInForce on STOP_MARKET/TAKE_PROFIT_MARKET/TRAILING_STOP_MARKET must be GTC.")
    lines.append("- STOP_MARKET/TAKE_PROFIT_MARKET require quantity unless closePosition=true.")
    lines.append("- Spot MARKET requires quantity or quoteOrderQty.")
    lines.append("- every strategy leg requires both firstDrivenId and secondDrivenId, each equal to one of the strategy's strategySubId values (the MCP bracket builder fills these in automatically).")
    lines.append("- strategy-leg flags (closePosition, reduceOnly) must be JSON booleans, not strings.")
    lines.append("- a STOP_MARKET/TAKE_PROFIT_MARKET strategy leg that carries quantity must send reduceOnly=true; otherwise omit quantity and set closePosition=true (the exchange rejects it with -1102).")
    lines.append("- strategy legs accept only the leg-field set (no stpMode/newOrderRespType/recvWindow/priceProtect); leg-level client ids use clientOrderId, not newClientOrderId.")
    lines.append("- priceProtect is rejected on strategy legs in any form; omit it.")
    lines.append("")
    return "\n".join(lines)


def build_tools_reference() -> str:
    """One line per tool: name, short description, weight."""
    lines = ["# Aster MCP tools (generated from surface.py)", ""]
    for name, meta in TOOL_META.items():
        weight = "local" if meta.weight is None else f"w={meta.weight}"
        kind = "read-only" if meta.read_only else "write"
        lines.append(f"- {name} [{weight}, {kind}]: {meta.short}")
    lines.append("")
    return "\n".join(lines)


# code -> (what it means / what to change, retryable)
_ERROR_REMEDIES: Dict[str, tuple[str, bool]] = {
    "-1000": ("unknown server error; retry later", True),
    "-1001": ("disconnected internal error; retry", True),
    "-1002": ("not authorized for this request; check credentials/permissions", False),
    "-1003": ("rate limit hit; back off and use lighter polling", True),
    "-1006": ("unexpected response, execution status unknown; verify order state before retrying", False),
    "-1007": ("timeout, execution status unknown; verify order state before retrying", False),
    "-1015": ("too many new orders; slow down", True),
    "-1022": ("invalid signature; check EIP-712 user/signer/key and recvWindow", False),
    "-1023": ("start_time greater than end_time; swap the bounds", False),
    "-1100": ("illegal characters in a parameter; fix the value", False),
    "-1101": ("too many or duplicate parameters; remove extras", False),
    "-1102": ("mandatory parameter missing/empty/malformed; supply it", False),
    "-1103": ("unknown parameter sent; remove it", False),
    "-1104": ("not all parameters were read; remove unsupported fields", False),
    "-1105": ("parameter was empty; supply a value", False),
    "-1106": ("parameter not required for this order type; remove it", False),
    "-1108": ("bad asset; use a supported asset", False),
    "-1111": ("precision over asset maximum; check tickSize/stepSize filters", False),
    "-1115": ("invalid timeInForce (e.g. FOK/GTD); use GTC/IOC/GTX/HIDDEN", False),
    "-1116": ("invalid orderType; use a type from aster://ref/orders", False),
    "-1117": ("invalid side; use BUY or SELL", False),
    "-1121": ("invalid symbol; check the trading pair", False),
    "-1127": ("lookup interval too big; narrow start_time/end_time", False),
    "-1128": ("invalid combination of optional parameters; see aster://ref/orders", False),
    "-1130": ("invalid value for a parameter; fix it", False),
    "-1136": ("invalid newOrderRespType; use ACK or RESULT", False),
    "-2010": ("new order rejected; check the order against aster://ref/orders", False),
    "-2011": ("cancel rejected: unknown order; verify order_id/client id", False),
    "-2013": ("order does not exist", False),
    "-2015": ("invalid API key/IP/permissions", False),
    "-2018": ("insufficient balance", False),
    "-2019": ("insufficient margin", False),
    "-2021": ("order would immediately trigger; adjust trigger price", False),
    "-2022": ("reduce-only order rejected", False),
    "-2024": ("position not sufficient", False),
    "-2025": ("max open order limit reached", False),
    "-2027": ("max leverage ratio exceeded; reduce size or leverage", False),
    "-2028": ("leverage below permitted minimum", False),
    "-4001": ("price less than zero", False),
    "-4003": ("quantity less than zero", False),
    "-4004": ("quantity below min quantity", False),
    "-4005": ("quantity above max quantity", False),
    "-4013": ("price below min price", False),
    "-4014": ("price not aligned to tickSize", False),
    "-4015": ("client order id invalid or longer than 36 chars", False),
    "-4021": ("invalid depth limit; use 5/10/20/50/100/500/1000", False),
    "-4023": ("quantity not aligned to stepSize", False),
    "-4028": ("invalid leverage (<=0 or above highest tier)", False),
    "-4031": ("invalid workingType; use MARK_PRICE or CONTRACT_PRICE", False),
    "-4046": ("no need to change margin type (already that mode)", False),
    "-4047": ("margin type cannot change while open orders exist", False),
    "-4048": ("margin type cannot change while a position exists", False),
    "-4049": ("add margin only supported for isolated positions", False),
    "-4054": ("cannot add margin: position size is 0", False),
    "-4055": ("amount must be positive", False),
    "-4082": ("invalid batch size; max 5 place orders / 10 cancel ids", False),
    "-4114": ("clientTranId longer than 64 chars", False),
    "-4115": ("duplicated clientTranId within 7 days", False),
    "-4135": ("invalid activation price", False),
    "-4137": ("quantity must be omitted with closePosition=true", False),
    "-4138": ("closePosition=true requires reduceOnly semantics", False),
    "-4142": ("strategy trigger price would trigger immediately; adjust price", False),
    "-4161": ("leverage reduction not allowed in isolated mode with open positions", False),
    "-4164": ("notional below MIN_NOTIONAL (reduce-only exempt)", False),
    "-4165": ("invalid time interval; reduce the date range", False),
    "-4212": ("asset exchange requires Multi-Assets Mode; enable it first", False),
}


def build_errors_reference() -> str:
    lines = [
        "# Aster v3 error reference",
        "",
        "Source: order_rules.py validators and the futures-v3.md doc snapshot.",
        "Local validation raises OrderSpecError naming the parameter, the allowed",
        "set and the rule before any HTTP call; fix the named param and retry.",
        "",
        "code | what it means / what to change | retryable",
        "-----|--------------------------------|----------",
    ]
    for code in sorted(_ERROR_REMEDIES, key=lambda c: int(c)):
        meaning, retryable = _ERROR_REMEDIES[code]
        lines.append(f"{code} | {meaning} | {'yes' if retryable else 'no'}")
    lines.append("")
    return "\n".join(lines)


def build_gotchas_reference() -> str:
    lines = ["# Per-tool gotchas (moved verbatim from tool descriptions)", ""]
    for (tool, disc), sentence in GOTCHAS.items():
        label = f"{tool} [{disc}]" if disc else tool
        lines.append(f"{label}: {sentence}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Resource descriptions (each must stay <= 80 chars)
# ---------------------------------------------------------------------------

RESOURCE_SPECS = (
    (
        "aster://ref/orders",
        "order_reference",
        "Order-type x parameter matrix, enums and bounds (generated).",
        build_order_reference,
        "text/markdown",
    ),
    (
        "aster://ref/tools",
        "tool_reference",
        "One line per tool: name, short description and weight (generated).",
        build_tools_reference,
        "text/markdown",
    ),
    (
        "aster://ref/errors",
        "error_reference",
        "Error code -> what to change and whether it is retryable.",
        build_errors_reference,
        "text/markdown",
    ),
    (
        "aster://ref/gotchas",
        "gotcha_reference",
        "Per-tool Gotcha sentences moved verbatim out of descriptions.",
        build_gotchas_reference,
        "text/plain",
    ),
)
