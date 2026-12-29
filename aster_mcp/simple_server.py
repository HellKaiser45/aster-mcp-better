"""
Simplified Aster MCP server

Registers tools via FastMCP; all tool parameters are declared explicitly (no **kwargs) for compatibility.
"""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, Dict, List, Literal, Optional
from fastmcp import FastMCP
from pydantic import Field

from . import __version__
from .config import ConfigManager
from .order_rules import (
    DRIVEN_ON,
    FUTURES_ORDER_TYPES,
    NEW_ORDER_RESP_TYPE,
    PEG_PRICE_TYPE,
    PEG_PRICE_TYPE_STRATEGY,
    POSITION_SIDE,
    SECURITY_TYPE,
    SIDES,
    SPOT_ORDER_TYPES,
    SPOT_TIME_IN_FORCE,
    STP_MODE,
    STRATEGY_TIME_IN_FORCE,
    STRATEGY_TYPE,
    TIME_IN_FORCE,
    TRIGGER,
    WORKING_TYPE,
)
from .tools import AsterMCPTools

logger = logging.getLogger(__name__)

# Enum aliases built directly from the verified order_rules matrix.
Side = Literal[SIDES]
FuturesOrderType = Literal[FUTURES_ORDER_TYPES]
SpotOrderType = Literal[SPOT_ORDER_TYPES]
TimeInForce = Literal[TIME_IN_FORCE]
SpotTimeInForce = Literal[SPOT_TIME_IN_FORCE]
StrategyTimeInForce = Literal[STRATEGY_TIME_IN_FORCE]
WorkingType = Literal[WORKING_TYPE]
PositionSide = Literal[POSITION_SIDE]
StpMode = Literal[STP_MODE]
PegPriceType = Literal[PEG_PRICE_TYPE]
NewOrderRespType = Literal[NEW_ORDER_RESP_TYPE]
StrategyType = Literal[STRATEGY_TYPE]
StrategyPegPriceType = Literal[PEG_PRICE_TYPE_STRATEGY]
SecurityType = Literal[SECURITY_TYPE]

# Enums that have no constant in order_rules (chase / force-orders).
ChaseQuantityUnit = Literal["BASE", "QUOTE"]
ChaseOffsetType = Literal["ABSOLUTE", "PERCENTAGE"]
ForceOrderAutoCloseType = Literal["LIQUIDATION", "ADL"]

_STRATEGY_SUB_ORDERS_DESCRIPTION = (
    "List of sub-order dicts using the spec camelCase field names. Per-leg "
    "enums: type in " + ", ".join(FUTURES_ORDER_TYPES) + "; "
    "side in " + ", ".join(SIDES) + "; "
    "securityType in " + ", ".join(SECURITY_TYPE) + "; "
    "pegPriceType in " + ", ".join(PEG_PRICE_TYPE_STRATEGY) + "; "
    "timeInForce in " + ", ".join(STRATEGY_TIME_IN_FORCE) + "; "
    "workingType in " + ", ".join(WORKING_TYPE) + "; "
    "firstDrivenOn/secondDrivenOn in " + ", ".join(DRIVEN_ON) + "; "
    "firstTrigger/secondTrigger in " + ", ".join(TRIGGER) + ". "
    "Every leg requires strategySubId (sequential from \"1\"), securityType, "
    "symbol, side and type. stopPrice is required for STOP/STOP_MARKET/"
    "TAKE_PROFIT/TAKE_PROFIT_MARKET and forbidden for LIMIT/MARKET; "
    "closePosition only on STOP_MARKET/TAKE_PROFIT_MARKET (then quantity and "
    "reduceOnly are forbidden); pegPriceType requires price=\"0\" and only "
    "works on LIMIT/STOP/TAKE_PROFIT; timeInForce on STOP_MARKET/"
    "TAKE_PROFIT_MARKET must be GTC; callbackRate max is 5 on a single order "
    "and 4 in a batch; reduceOnly is forbidden in hedge mode (position_side "
    "LONG/SHORT). Cardinality: OTO and OCO require exactly 2 legs, OTOCO "
    "requires exactly 3."
)

_STRATEGY_UPDATE_SUB_ORDERS_DESCRIPTION = (
    "PARTIAL UPDATE: each sub-order dict uses the spec camelCase field names. "
    "Per-leg enums: type in " + ", ".join(FUTURES_ORDER_TYPES) + "; "
    "side in " + ", ".join(SIDES) + "; "
    "securityType in " + ", ".join(SECURITY_TYPE) + "; "
    "pegPriceType in " + ", ".join(PEG_PRICE_TYPE_STRATEGY) + "; "
    "timeInForce in " + ", ".join(STRATEGY_TIME_IN_FORCE) + "; "
    "workingType in " + ", ".join(WORKING_TYPE) + "; "
    "firstDrivenOn/secondDrivenOn in " + ", ".join(DRIVEN_ON) + "; "
    "firstTrigger/secondTrigger in " + ", ".join(TRIGGER) + ". "
    "On update only strategySubId, securityType, symbol, side and type are "
    "mandatory; quantity, price, stopPrice, timeInForce and the other fields "
    "are optional. Send only the fields you want to change (for example a "
    "STOP leg with only strategySubId/securityType/symbol/side/type/stopPrice "
    "is valid). The per-type placement mandatory set (e.g. price for STOP, "
    "timeInForce+quantity+price for LIMIT) does NOT apply to an update."
)


def _count_registered_tools(mcp: FastMCP) -> int:
    """Number of tools registered on the FastMCP instance (same set as tools/list)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return len(asyncio.run(mcp.list_tools()))
    # Called from within an event loop: FastMCP.list_tools is async, so run it
    # on its own loop in a worker thread.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(mcp.list_tools())).result()


class SimpleAsterMCPServer:
    """Simplified Aster MCP server"""

    def __init__(self, port: int = 9002, host: str = "127.0.0.1") -> None:
        self.port = port
        self.host = host
        self.config_manager = ConfigManager()
        self.tools = AsterMCPTools(self.config_manager)
        self.mcp = FastMCP(name="aster-mcp")
        self._register_tools()
        logger.info("Simple Aster MCP Server initialized on %s:%s", host, port)

    def _register_tools(self) -> None:
        t = self.tools

        @self.mcp.tool
        def ping() -> Dict[str, Any]:
            """Check connectivity to the Aster futures REST API. Returns {} on success, or {"ok": false, "error": ...} if the request fails. Hits GET /fapi/v3/ping (weight 1). Public endpoint: no account_id required and never signed; uses the first configured account base_url when available. Required args: none. Gotcha: verifies transport reachability only, not credentials."""
            return t.ping()

        @self.mcp.tool
        def get_ticker(symbol: str) -> Dict[str, Any]:
            """Return 24-hour rolling ticker statistics (lastPrice, priceChangePercent, volume, quoteVolume, high, low, openTime, closeTime, count) for one futures symbol. Hits GET /fapi/v3/ticker/24hr (weight 1 for a single symbol; 40 if symbol were omitted). Public endpoint: no account_id, never signed. Required arg: symbol, e.g. BTCUSDT; BTC/USDT is also accepted and normalized. Gotcha: symbol is required here, so the weight stays 1."""
            return t.get_ticker(symbol)

        @self.mcp.tool
        def get_order_book(symbol: str, limit: int = 100) -> Dict[str, Any]:
            """Return the futures order book snapshot with bids, asks, lastUpdateId and event timestamps. Hits GET /fapi/v3/depth (weight depends on limit: 2 for 5/10/20/50, 5 for 100, 10 for 500, 20 for 1000). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT, BTC/USDT accepted); optional limit, default 100. Gotcha: valid limits are 5, 10, 20, 50, 100, 500, 1000; the default limit 100 costs weight 5."""
            return t.get_order_book(symbol, limit)

        @self.mcp.tool
        def get_klines(
            symbol: str,
            interval: str = "1h",
            since: Optional[int] = None,
            limit: int = 100,
        ) -> List[List]:
            """Return futures candlestick bars as arrays [openTime, open, high, low, close, volume, closeTime, quoteVolume, trades, ...]. Hits GET /fapi/v3/klines (weight by limit: 1 under 100, 2 under 500, 5 up to 1000, 10 above 1000). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT; BTC/USDT accepted), interval (1m, 5m, 15m, 1h, 4h, 1d, etc.), optional since epoch ms, limit default 100. Gotcha: omit since for the most recent bars; limit max is 1500 per spec."""
            return t.get_klines(symbol, interval, since, limit)

        @self.mcp.tool
        def get_premium_index(symbol: Optional[str] = None) -> Any:
            """Return current mark price, index price, last funding rate and next funding time for a symbol (or an array for all symbols). Hits GET /fapi/v3/premiumIndex (weight 1). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: this is the latest funding snapshot, not the historical funding-rate series; use get_funding_rate_history for history. Omit symbol for all symbols."""
            return t.get_premium_index(symbol)

        @self.mcp.tool
        def get_funding_rate_history(
            symbol: Optional[str] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            limit: int = 100,
        ) -> Any:
            """Get historical funding rate records (fundingRate, fundingTime, symbol) from GET /fapi/v3/fundingRate. Public endpoint: no account_id, no signature. Weight 1 per call. Results are in ascending order (oldest first).

ARGUMENTS
Optional:
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT also accepted); omit for all symbols.
- start_time: epoch milliseconds, inclusive lower bound.
- end_time: epoch milliseconds, inclusive upper bound.
- limit: int, default 100, max 1000 (values are clamped to 1..1000).

NOTES
- If start_time and end_time are omitted, the most recent `limit` records are returned.
- If the number of records between start_time and end_time is larger than `limit`, records starting at start_time up to `limit` are returned."""
            return t.get_funding_rate_history(symbol, start_time, end_time, limit)

        @self.mcp.tool
        def get_exchange_info(symbol: Optional[str] = None) -> Dict[str, Any]:
            """Return futures exchange trading rules: rate limits, assets, and per-symbol metadata such as filters (tickSize, stepSize), status, orderTypes, timeInForce, pricePrecision, quantityPrecision and triggerProtect. Hits GET /fapi/v3/exchangeInfo (weight 1). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted) to narrow to one symbol. Gotcha: filters here define valid price/quantity grids before placing orders."""
            return t.get_exchange_info(symbol)

        @self.mcp.tool
        def get_balance(account_id: str) -> Dict[str, Any]:
            """Return futures account balances as a list of per-asset entries (asset, balance, crossWalletBalance, crossUnPnl, availableBalance, maxWithdrawAmount, marginAvailable, updateTime). Hits GET /fapi/v3/balance (weight 5). Signed endpoint: account_id is required (EIP-712 signature, nonce generated per request). Required args: account_id. Gotcha: weight 5, so avoid tight polling; use the user data stream for live balance updates."""
            return t.get_balance(account_id)

        @self.mcp.tool
        def get_positions(account_id: str, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
            """Return futures position risk records: entryPrice, markPrice, liquidationPrice, leverage, positionAmt, notional, unRealizedProfit, marginType, isolatedMargin, positionSide and updateTime. Hits GET /fapi/v3/positionRisk (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted) filters to one market. Gotcha: in one-way mode only BOTH positions appear; weight 5, do not poll in a tight loop."""
            return t.get_positions(account_id, symbol)

        @self.mcp.tool
        def get_account_info(account_id: str) -> Dict[str, Any]:
            """Return futures account information: feeTier, canTrade/canDeposit/canWithdraw, total margin and balance summary, per-asset balances, and all positions. Hits GET /fapi/v3/account (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id. Gotcha: response is large and includes zero-size positions for all symbols; weight 5, prefer get_positions or get_balance when you only need one part."""
            return t.get_account_info(account_id)

        @self.mcp.tool
        def get_account_v4(account_id: str) -> Dict[str, Any]:
            """Return futures account information (the V4-style complete view with assets and positions). It is an alias that calls GET /fapi/v3/account, the same endpoint as get_account_info (weight 5), because the V3 API has no separate /fapi/v4/account path. Signed endpoint: account_id required (EIP-712). Required args: account_id. Gotcha: identical payload and weight to get_account_info; do not call both in a loop."""
            return t.get_account_v4(account_id)

        @self.mcp.tool
        def get_funding_info(symbol: Optional[str] = None) -> Any:
            """Return funding rate configuration per symbol: interestRate, time, fundingIntervalHours, fundingFeeCap and fundingFeeFloor. Hits GET /fapi/v3/fundingInfo (weight 1). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted) to get one entry instead of an array. Gotcha: this is configuration (cap/floor/interval), not the live or historical funding rate."""
            return t.get_funding_info(symbol)

        @self.mcp.tool
        def get_income(
            account_id: str,
            symbol: Optional[str] = None,
            income_type: Optional[str] = None,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> Any:
            """Return futures account income/PNL flow records (symbol, incomeType, income, asset, info, time, tranId, tradeId). Hits GET /fapi/v3/income (weight 30). Signed endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted), income_type (TRANSFER, REALIZED_PNL, FUNDING_FEE, COMMISSION, etc.), limit, start_time, end_time epoch ms. Gotcha: weight 30; default window is the recent 7 days."""
            return t.get_income(account_id, symbol, income_type, limit, start_time, end_time)

        @self.mcp.tool
        def get_commission_rate(account_id: str, symbol: str) -> Dict[str, Any]:
            """Return the futures user commission rate for a symbol: makerCommissionRate and takerCommissionRate. Hits GET /fapi/v3/commissionRate (weight 20). Signed endpoint: account_id required (EIP-712). Required args: account_id and symbol (BTCUSDT; BTC/USDT accepted). Gotcha: weight 20, so do not poll it repeatedly; rates reflect the account fee tier plus any per-symbol adjustment."""
            return t.get_commission_rate(account_id, symbol)

        @self.mcp.tool
        def get_leverage_bracket(account_id: str, symbol: Optional[str] = None) -> Any:
            """Return notional and leverage brackets for a symbol, or for all symbols when symbol is omitted: bracket, initialLeverage, notionalCap, notionalFloor, maintMarginRatio and cum. Hits GET /fapi/v3/leverageBrackets (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: the plural leverageBrackets path is the maintained one; the singular alias is deprecated."""
            return t.get_leverage_bracket(account_id, symbol)

        @self.mcp.tool
        def create_order(
            account_id: str,
            symbol: str,
            side: Annotated[
                Side,
                Field(description="Order direction: BUY or SELL."),
            ],
            order_type: Annotated[
                FuturesOrderType,
                Field(
                    description=(
                        "Futures order type: LIMIT, MARKET, STOP, "
                        "STOP_MARKET, TAKE_PROFIT, TAKE_PROFIT_MARKET or "
                        "TRAILING_STOP_MARKET. Determines which other "
                        "parameters are required or forbidden."
                    )
                ),
            ],
            quantity: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Order quantity in the base asset. Required for "
                        "LIMIT, MARKET, STOP, TAKE_PROFIT and "
                        "TRAILING_STOP_MARKET; for STOP_MARKET/"
                        "TAKE_PROFIT_MARKET it is required unless "
                        "close_position=true; forbidden when "
                        "close_position=true."
                    )
                ),
            ] = None,
            price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Order price. Required for LIMIT, STOP and "
                        "TAKE_PROFIT; forbidden for MARKET, STOP_MARKET, "
                        "TAKE_PROFIT_MARKET and TRAILING_STOP_MARKET; must be "
                        "0 when peg_price_type is set."
                    )
                ),
            ] = None,
            stop_price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Trigger price. Required for STOP, STOP_MARKET, "
                        "TAKE_PROFIT and TAKE_PROFIT_MARKET; forbidden for "
                        "LIMIT and MARKET."
                    )
                ),
            ] = None,
            time_in_force: Annotated[
                TimeInForce,
                Field(
                    description=(
                        "GTC, IOC, GTX or HIDDEN for LIMIT/STOP/TAKE_PROFIT; "
                        "on STOP_MARKET, TAKE_PROFIT_MARKET and "
                        "TRAILING_STOP_MARKET it must be GTC."
                    )
                ),
            ] = "GTC",
            reduce_only: Annotated[
                bool,
                Field(
                    description=(
                        "Reduce-only flag. Forbidden with close_position=true "
                        "and forbidden in hedge mode (position_side LONG or "
                        "SHORT)."
                    )
                ),
            ] = False,
            close_position: Annotated[
                bool,
                Field(
                    description=(
                        "Close the whole position when triggered. Only valid "
                        "on STOP_MARKET and TAKE_PROFIT_MARKET; when true, "
                        "quantity and reduce_only are forbidden."
                    )
                ),
            ] = False,
            working_type: Annotated[
                Optional[WorkingType],
                Field(
                    description=(
                        "MARK_PRICE or CONTRACT_PRICE for conditional/trailing "
                        "orders; defaults to CONTRACT_PRICE when omitted. "
                        "Rejected on LIMIT and MARKET orders (stricter than the "
                        "doc; prevents an upstream -1106 PARAM_NOT_REQUIRED)."
                    )
                ),
            ] = None,
            price_protect: Annotated[
                bool,
                Field(
                    description=(
                        "Price-protect flag for conditional/trailing orders "
                        "(STOP, STOP_MARKET, TAKE_PROFIT, TAKE_PROFIT_MARKET, "
                        "TRAILING_STOP_MARKET); rejected on LIMIT/MARKET "
                        "(stricter than the doc; prevents an upstream -1106 "
                        "PARAM_NOT_REQUIRED)."
                    )
                ),
            ] = False,
            position_side: Annotated[
                Optional[PositionSide],
                Field(
                    description=(
                        "BOTH (one-way mode) or LONG/SHORT (hedge mode); omit "
                        "in one-way mode. reduce_only is forbidden with LONG "
                        "or SHORT."
                    )
                ),
            ] = None,
            activation_price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Activation price. TRAILING_STOP_MARKET only."
                    )
                ),
            ] = None,
            callback_rate: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Trailing callback rate percent. TRAILING_STOP_MARKET "
                        "only; min 0.1, max 5 on a single order and max 4 in a "
                        "batch."
                    )
                ),
            ] = None,
            new_client_order_id: Annotated[
                Optional[str],
                Field(
                    description=(
                        "Client order id, 1-36 chars matching "
                        "^[\\.A-Z\\:/a-z0-9_-]{1,36}$; must be unique."
                    )
                ),
            ] = None,
            peg_price_type: Annotated[
                Optional[PegPriceType],
                Field(
                    description=(
                        "BBO pegging: COUNTERPARTY_1 or QUEUE_1. Requires "
                        "price=\"0\" and only works on LIMIT, STOP or "
                        "TAKE_PROFIT."
                    )
                ),
            ] = None,
            stp_mode: Annotated[
                Optional[StpMode],
                Field(
                    description=(
                        "Per-order self-trade prevention override: "
                        "EXPIRE_TAKER, EXPIRE_MAKER or EXPIRE_BOTH; replaces "
                        "the account-wide default for this order only."
                    )
                ),
            ] = None,
            new_order_resp_type: Annotated[
                Optional[NewOrderRespType],
                Field(
                    description=(
                        "Response type: ACK or RESULT."
                    )
                ),
            ] = None,
            take_profit_price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Trigger price for a take-profit exit leg. "
                        "Supplying it (or stop_loss_price) routes the order "
                        "through POST /fapi/v3/placeStrategyOrder as OTO "
                        "(one exit) or OTOCO (both exits) instead of a single "
                        "/fapi/v3/order. Must be on the profit side of the "
                        "entry price (above for BUY/long, below for "
                        "SELL/short)."
                    )
                ),
            ] = None,
            stop_loss_price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Trigger price for a stop-loss exit leg. Must be on "
                        "the loss side of the entry price (below for BUY/long, "
                        "above for SELL/short)."
                    )
                ),
            ] = None,
            exit_quantity: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Quantity for the TP/SL exit legs. When omitted the "
                        "exit legs use closePosition=true (close the whole "
                        "position). When provided the exit legs use "
                        "quantity=exit_quantity with reduceOnly=true. "
                        "Requires take_profit_price or stop_loss_price and is "
                        "forbidden with close_position=true."
                    )
                ),
            ] = None,
            security_type: Annotated[
                SecurityType,
                Field(
                    description=(
                        "securityType for strategy (TP/SL) legs: "
                        "USDT_FUTURES (default), COIN_FUTURES or OPTIONS. Only "
                        "applies to the OTO/OTOCO path; POST /fapi/v3/order has "
                        "no securityType parameter and it is not sent there. "
                        "Passing a non-default security_type with no TP/SL "
                        "bracket is rejected with a ValueError."
                    )
                ),
            ] = "USDT_FUTURES",
            dry_run: Annotated[
                bool,
                Field(
                    description=(
                        "When true, return the exact request plan (method, "
                        "path, payload) that would be sent and send nothing."
                    )
                ),
            ] = False,
            client_strategy_id: Annotated[
                Optional[str],
                Field(
                    description=(
                        "Client-assigned strategy id, forwarded on the "
                        "OTO/OTOCO path only."
                    )
                ),
            ] = None,
            recv_window: Annotated[
                Optional[int],
                Field(
                    description=(
                        "recvWindow in milliseconds; forwarded on the plain "
                        "/fapi/v3/order path only (the strategy path has no "
                        "recvWindow parameter)."
                    )
                ),
            ] = None,
            nonce_window: Annotated[
                Optional[int],
                Field(
                    description=(
                        "nonceWindow; forwarded on the plain /fapi/v3/order "
                        "path only."
                    )
                ),
            ] = None,
            preflight: Annotated[
                bool,
                Field(
                    description=(
                        "When true (default) validate the order against the "
                        "symbol's cached exchangeInfo filters before signing; "
                        "set false to skip the check."
                    )
                ),
            ] = True,
        ) -> Dict[str, Any]:
            """Place a futures order, optionally with attached take-profit/stop-loss legs, and return the order acknowledgment. This is the single place-order tool.

ROUTING
- No take_profit_price and no stop_loss_price: a single POST /fapi/v3/order (weight 0), exactly like a plain order.
- Exactly one of them: POST /fapi/v3/placeStrategyOrder (weight 50), strategyType OTO with 2 legs (entry + exit).
- Both: POST /fapi/v3/placeStrategyOrder (weight 50), strategyType OTOCO with 3 legs (entry, TP exit, SL exit); the two exits cancel each other.
- Exit side is the opposite of the entry (SELL to close a long, BUY to close a short). Exit leg types are TAKE_PROFIT_MARKET (TP) and STOP_MARKET (SL).
- By default exit legs use closePosition=true (whole-position exit). Pass exit_quantity to instead send quantity + reduceOnly=true for a partial exit.
- working_type / price_protect are forwarded to the exit legs; position_side is forwarded to every leg.
- All 7 order types (LIMIT, MARKET, STOP, STOP_MARKET, TAKE_PROFIT, TAKE_PROFIT_MARKET, TRAILING_STOP_MARKET) are accepted as the entry when TP/SL are attached.
- security_type (USDT_FUTURES default, COIN_FUTURES, OPTIONS) applies to the strategy legs only; the plain /fapi/v3/order endpoint has no securityType parameter, so it is not sent there.
- dry_run=true returns {method, path, payload, ...} that would be sent and issues no HTTP call; preflight never fetches exchangeInfo on dry_run (it uses the cache only when warm, otherwise the plan reports preflight=skipped_no_cache).

REQUIRED ARGS
account_id, symbol (BTCUSDT; BTC/USDT accepted), side BUY/SELL, order_type.

ORDER CONSTRAINTS
stop_price is required for STOP/STOP_MARKET/TAKE_PROFIT/TAKE_PROFIT_MARKET and forbidden for LIMIT/MARKET; close_position=true (STOP_MARKET/TAKE_PROFIT_MARKET only) forbids quantity and reduce_only; reduce_only is forbidden in hedge mode (position_side LONG/SHORT); LIMIT needs time_in_force and price; MARKET needs quantity. time_in_force on STOP_MARKET/TAKE_PROFIT_MARKET must be GTC. working_type defaults to CONTRACT_PRICE when omitted. callback_rate max is 5 on a single order and 4 in a batch. peg_price_type (LIMIT/STOP/TAKE_PROFIT only) REQUIRES price="0". stp_mode overrides the account-wide default for this one order only. new_order_resp_type is ACK or RESULT.

BRACKET CONSTRAINTS
A take_profit_price/stop_loss_price on the wrong side of (or equal to) an unambiguous entry price is rejected, naming the parameter and the side it must be on; nothing is clamped. exit_quantity together with close_position=true is rejected. exit_quantity without TP/SL is rejected. When TP/SL are supplied quantity is mandatory and close_position must be false. Invalid combinations are rejected client-side before any HTTP call.

PREFLIGHT (exchangeInfo filters)
Before signing, the order is checked against the symbol's exchangeInfo filters (tickSize, stepSize, MIN_NOTIONAL, MAX_NUM_ALGO_ORDERS); on the bracket path the entry leg AND the exit legs' TP/SL stopPrice are checked, and reduce_only orders (including exit legs with exit_quantity) are exempt from MIN_NOTIONAL. Violations raise a ValueError naming the parameter, the offending value, the rule and a suggested legal value; values are NEVER auto-rounded, clamped or dropped (re-send a legal value). The exchangeInfo lookup is cached per symbol (~10 min TTL) and is a read. Failure policy: if exchangeInfo cannot be fetched (network down, unknown symbol, parse error) the check is logged as a warning and SKIPPED, and the order proceeds without filter validation. Pass preflight=false to skip the check explicitly."""
            return t.create_order(
                account_id, symbol, side, order_type, quantity,
                price, stop_price, time_in_force, reduce_only,
                close_position, working_type, price_protect, position_side,
                activation_price, callback_rate, new_client_order_id,
                peg_price_type, stp_mode, new_order_resp_type,
                take_profit_price, stop_loss_price, exit_quantity,
                security_type, dry_run, client_strategy_id,
                recv_window, nonce_window, preflight,
            )

        @self.mcp.tool
        def cancel_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Cancel one active futures order and return the canceled order object (orderId, clientOrderId, status CANCELED, etc.). Hits DELETE /fapi/v3/order (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id. Gotcha: provide exactly one identifier; unknown or already-filled orders return an error body."""
            return t.cancel_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def cancel_all_orders(account_id: str, symbol: str) -> Dict[str, Any]:
            """Cancel all open futures orders for a single symbol and return {code, msg}. Hits DELETE /fapi/v3/allOpenOrders (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted). Gotcha: affects every open order on that symbol and does not touch other symbols; confirm before calling."""
            return t.cancel_all_orders(account_id, symbol)

        @self.mcp.tool
        def get_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            recv_window: Optional[int] = None,
        ) -> Dict[str, Any]:
            """Query one futures order by id and return its status and details (orderId, clientOrderId, status, price, avgPrice, origQty, executedQty, type, side, time, updateTime). Hits GET /fapi/v3/order (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id; optional recv_window (ms) is forwarded as recvWindow. Gotcha: canceled/expired orders with no fills older than 7 days are not found."""
            return t.get_order(account_id, symbol, order_id, orig_client_order_id, recv_window)

        @self.mcp.tool
        def get_open_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            recv_window: Optional[int] = None,
        ) -> Dict[str, Any]:
            """Query one currently open futures order and return its details (orderId, clientOrderId, status NEW, price, origQty, executedQty, type, side). Hits GET /fapi/v3/openOrder (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id; optional recv_window (ms) is forwarded as recvWindow. Gotcha: if the order is already filled or canceled the API returns an Order does not exist error."""
            return t.get_open_order(account_id, symbol, order_id, orig_client_order_id, recv_window)

        @self.mcp.tool
        def get_open_orders(
            account_id: str,
            symbol: Optional[str] = None,
            recv_window: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Return all current open futures orders, optionally filtered to one symbol (orderId, clientOrderId, status, price, origQty, executedQty, type, side, time). Hits GET /fapi/v3/openOrders (weight 1 with a symbol, weight 40 without). Signed endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted), optional recv_window (ms, forwarded as recvWindow). Gotcha: always pass symbol when possible because omitting it costs weight 40."""
            return t.get_open_orders(account_id, symbol, recv_window)

        @self.mcp.tool
        def get_order_status(account_id: str, symbol: str) -> Dict[str, Any]:
            """Composite read-only view of what this server placed on a symbol: exchange open orders, the local order journal, and for each bracketed strategy record the live strategy order. Returns one merged structure with per-bracket entry, exit legs (with current status) and a coverage field: complete, missing_tp, missing_sl, orphan_legs, flat or unknown (with reason). Every piece of data is labeled with its source (exchange vs local_journal). Makes no write/cancel/modify call. Hits GET /fapi/v3/openOrders (weight 1) and up to 10 GET /fapi/v3/strategyOpenOrder calls (weight 5 each). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted). Gotcha: the API cannot enumerate strategy orders, so brackets are resolved only from journal records; unjournaled brackets appear as orphan_legs only when exit-like open orders are visible."""
            return t.get_order_status(account_id, symbol)

        @self.mcp.tool
        def list_known_orders(
            account_id: str,
            symbol: Optional[str] = None,
            limit: int = 50,
        ) -> List[Dict[str, Any]]:
            """List the local order journal entries for an account, newest first, in compact form (timestamp, symbol, kind, side, order_type, quantity, prices, strategy ids, client ids, order_id, status). Read-only local view: makes no exchange call and changes nothing. Use it to answer 'what did I place' and to recover strategyId/clientStrategyId of brackets. Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted), limit default 50. Gotcha: only orders placed by this server on this machine are recorded; entries never contain credentials or signatures."""
            return t.list_known_orders(account_id, symbol, limit)

        @self.mcp.tool
        def get_all_orders(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            recv_window: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Return futures order history (active, canceled or filled) as a list of order objects (orderId, clientOrderId, status, price, avgPrice, origQty, executedQty, type, side, time, updateTime). Hits GET /fapi/v3/allOrders (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted); optional limit default 100, start_time, end_time epoch ms, recv_window (ms, forwarded as recvWindow). Gotcha: query window is limited (7 days by default), and weight is 5."""
            return t.get_all_orders(account_id, symbol, limit, start_time, end_time, recv_window)

        @self.mcp.tool
        def get_my_trades(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            recv_window: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Return the futures account trade list for a symbol (id, orderId, price, qty, quoteQty, commission, commissionAsset, realizedPnl, side, positionSide, time). Hits GET /fapi/v3/userTrades (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted); optional limit default 100, start_time, end_time epoch ms, recv_window (ms, forwarded as recvWindow). Gotcha: if no time range is sent the last 7 days are returned; max span is 7 days."""
            return t.get_my_trades(account_id, symbol, limit, start_time, end_time, recv_window)

        @self.mcp.tool
        def set_leverage(account_id: str, symbol: str, leverage: int) -> Dict[str, Any]:
            """Set the initial leverage for one futures symbol and return {leverage, maxNotionalValue, symbol}. Hits POST /fapi/v3/leverage (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), leverage integer 1..125. Gotcha: the change affects the symbol's margin requirement and may fail if the resulting leverage is incompatible with an open position."""
            return t.set_leverage(account_id, symbol, leverage)

        @self.mcp.tool
        def set_margin_mode(account_id: str, symbol: str, margin_mode: str) -> Dict[str, Any]:
            """Set the margin mode for one futures symbol to ISOLATED or CROSSED and return {code, msg}. Hits POST /fapi/v3/marginType (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), margin_mode ISOLATED or CROSSED. Gotcha: the exchange rejects changes while open orders or positions exist; changing to the current mode may return NO_NEED_TO_CHANGE_MARGIN_TYPE."""
            return t.set_margin_mode(account_id, symbol, margin_mode)

        @self.mcp.tool
        def transfer_funds(
            account_id: str,
            asset: str,
            amount: float,
            transfer_type: int,
        ) -> Dict[str, Any]:
            """Transfer funds between the spot and futures wallets and return {tranId, status}. Hits POST /fapi/v3/asset/wallet/transfer (weight 50). Signed endpoint: account_id required (EIP-712). Required args: account_id, asset (e.g. USDT), amount, transfer_type (1 = spot to futures, 2 = futures to spot; mapped to kindType SPOT_FUTURE/FUTURE_SPOT with a fresh idempotency id). Gotcha: weight 50, so do not poll; confirm the amount and direction before calling."""
            return t.transfer_funds(account_id, asset, amount, transfer_type)

        # ---------- Spot ----------
        @self.mcp.tool
        def get_spot_account(account_id: str) -> Dict[str, Any]:
            """Return the spot account: accountType, canTrade, canWithdraw, canDeposit, maker/taker commission, balances (asset, free, locked) and updateTime. Hits GET /api/v3/account on the spot base URL (weight 5). Signed spot endpoint: account_id required (EIP-712 spot signature). Required args: account_id. Gotcha: returns every spot asset including zero balances; weight 5, avoid tight polling."""
            return t.get_spot_account(account_id)

        @self.mcp.tool
        def get_spot_ticker(symbol: str) -> Dict[str, Any]:
            """Return 24-hour spot ticker statistics for one symbol (lastPrice, priceChangePercent, weightedAvgPrice, openPrice, highPrice, lowPrice, volume, quoteVolume, openTime, closeTime, count). Hits GET /api/v3/ticker/24hr on the spot base URL (weight 1 for one symbol, 40 for all symbols). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT; BTC/USDT accepted and normalized). Gotcha: symbol is required here so weight is 1."""
            return t.get_spot_ticker(symbol)

        @self.mcp.tool
        def get_spot_price(symbol: Optional[str] = None) -> Any:
            """Return the latest spot price for one symbol, or an array for all symbols when symbol is omitted (fields symbol, price, time). Hits GET /api/v3/ticker/price on the spot base URL (weight 1 for a single symbol, 2 when symbol is omitted). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: omitting symbol returns a large array and costs weight 2."""
            return t.get_spot_price(symbol)

        @self.mcp.tool
        def get_spot_order_book(symbol: str, limit: int = 100) -> Dict[str, Any]:
            """Return the spot order book snapshot (lastUpdateId, bids, asks). Hits GET /api/v3/depth on the spot base URL (weight depends on limit: 2 for 5/10/20/50, 5 for 100, 10 for 500, 20 for 1000). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT; BTC/USDT accepted); optional limit default 100. Gotcha: valid limits are 5, 10, 20, 50, 100, 500, 1000; the default limit 100 costs weight 5."""
            return t.get_spot_order_book(symbol, limit)

        @self.mcp.tool
        def get_spot_klines(
            symbol: str,
            interval: str = "1h",
            since: Optional[int] = None,
            limit: int = 100,
        ) -> List[List]:
            """Return spot candlestick bars as arrays [openTime, open, high, low, close, volume, closeTime, quoteVolume, trades, ...]. Hits GET /api/v3/klines on the spot base URL (weight 1 under limit 100, 2 under 500, 5 up to 1000 or omitted, 10 above 1000). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT; BTC/USDT accepted), interval (1m, 5m, 1h, 4h, 1d, etc.); optional since epoch ms, limit default 100. Gotcha: omit since for the most recent bars."""
            return t.get_spot_klines(symbol, interval, since, limit)

        @self.mcp.tool
        def get_spot_exchange_info(symbol: Optional[str] = None) -> Dict[str, Any]:
            """Return spot exchange trading rules: timezone, serverTime, rateLimits and per-symbol metadata (status, baseAsset, quoteAsset, filters such as tickSize and stepSize, orderTypes, permissions). Hits GET /api/v3/exchangeInfo on the spot base URL (weight 1). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted) to narrow to one symbol. Gotcha: use the filters here to validate spot price and quantity grids."""
            return t.get_spot_exchange_info(symbol)

        @self.mcp.tool
        def create_spot_order(
            account_id: str,
            symbol: str,
            side: Annotated[
                Side,
                Field(description="Order direction: BUY or SELL."),
            ],
            order_type: Annotated[
                SpotOrderType,
                Field(
                    description=(
                        "Spot order type: LIMIT, MARKET, STOP, TAKE_PROFIT, "
                        "STOP_MARKET or TAKE_PROFIT_MARKET. Determines which "
                        "other parameters are required or forbidden."
                    )
                ),
            ],
            quantity: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Order quantity in the base asset. Required for LIMIT, "
                        "STOP, TAKE_PROFIT, STOP_MARKET and TAKE_PROFIT_MARKET; "
                        "for MARKET use quantity or quote_order_qty."
                    )
                ),
            ] = None,
            quote_order_qty: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Quote-asset amount; MARKET orders only "
                        "(alternative to quantity)."
                    )
                ),
            ] = None,
            price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Order price. Required for LIMIT, STOP and TAKE_PROFIT; "
                        "forbidden for MARKET, STOP_MARKET and "
                        "TAKE_PROFIT_MARKET."
                    )
                ),
            ] = None,
            stop_price: Annotated[
                Optional[float],
                Field(
                    description=(
                        "Trigger price. Required for STOP, STOP_MARKET, "
                        "TAKE_PROFIT and TAKE_PROFIT_MARKET; forbidden for "
                        "LIMIT and MARKET."
                    )
                ),
            ] = None,
            time_in_force: Annotated[
                Optional[SpotTimeInForce],
                Field(
                    description=(
                        "GTC, IOC, GTX or HIDDEN. Required for LIMIT and must "
                        "be omitted for MARKET; other values are rejected on "
                        "spot."
                    )
                ),
            ] = None,
            new_client_order_id: Annotated[
                Optional[str],
                Field(description="Client order id; must be unique."),
            ] = None,
            self_trading_protection_mode: Annotated[
                Optional[int],
                Field(
                    description=(
                        "Self-trade prevention mode: 1 NONE, 2 CANCEL_TAKER, "
                        "4 CANCEL_MAKER, 8 CANCEL_BOTH."
                    )
                ),
            ] = None,
        ) -> Dict[str, Any]:
            """Place a spot order and return the order acknowledgment. Hits POST /api/v3/order on the spot base URL (weight 1). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), side BUY/SELL, order_type (LIMIT, MARKET, STOP, TAKE_PROFIT, STOP_MARKET, TAKE_PROFIT_MARKET); optional quantity, quote_order_qty, price, stop_price, time_in_force, new_client_order_id, self_trading_protection_mode. Gotcha: MARKET buys may use quote_order_qty instead of quantity; LIMIT requires time_in_force; MARKET must omit it; FOK is rejected on spot with -1115 INVALID_TIF."""
            return t.create_spot_order(
                account_id, symbol, side, order_type,
                quantity, quote_order_qty, price, stop_price, time_in_force,
                new_client_order_id, self_trading_protection_mode,
            )

        @self.mcp.tool
        def cancel_spot_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Cancel one open spot order and return the canceled order object (orderId, clientOrderId, status CANCELED, etc.). Hits DELETE /api/v3/order on the spot base URL (weight 1). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id. Gotcha: provide exactly one identifier; the order must still be open."""
            return t.cancel_spot_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def cancel_spot_all_orders(account_id: str, symbol: str) -> Dict[str, Any]:
            """Cancel all open spot orders for a single symbol and return {code, msg}. Hits DELETE /api/v3/allOpenOrders on the spot base URL (weight 1). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted). Gotcha: affects every open spot order on that symbol only; confirm before calling."""
            return t.cancel_spot_all_orders(account_id, symbol)

        @self.mcp.tool
        def get_spot_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query one spot order by id and return its details (orderId, clientOrderId, status, price, avgPrice, origQty, executedQty, type, side, time, updateTime). Hits GET /api/v3/order on the spot base URL (weight 1). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id. Gotcha: old canceled orders may no longer be returned."""
            return t.get_spot_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def get_spot_open_orders(
            account_id: str,
            symbol: Optional[str] = None,
        ) -> List[Dict[str, Any]]:
            """Return current open spot orders, optionally filtered to one symbol (orderId, clientOrderId, status, price, origQty, executedQty, type, side, time). Hits GET /api/v3/openOrders on the spot base URL (weight 1 with a symbol, weight 40 without). Signed spot endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: always pass symbol when possible because omitting it costs weight 40."""
            return t.get_spot_open_orders(account_id, symbol)

        @self.mcp.tool
        def get_spot_all_orders(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Return spot order history (active, canceled or filled) as a list of order objects (orderId, clientOrderId, status, price, avgPrice, origQty, executedQty, type, side, time, updateTime). Hits GET /api/v3/allOrders on the spot base URL (weight 5). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted); optional limit default 100, start_time, end_time epoch ms. Gotcha: defaults to the last 7 days and costs weight 5."""
            return t.get_spot_all_orders(account_id, symbol, limit, start_time, end_time)

        @self.mcp.tool
        def get_spot_my_trades(
            account_id: str,
            symbol: Optional[str] = None,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Return the spot account trade list, optionally filtered to one symbol (id, orderId, price, qty, quoteQty, commission, commissionAsset, time, isBuyer, isMaker, isBestMatch). Hits GET /api/v3/userTrades on the spot base URL (weight 5). Signed spot endpoint: account_id required (EIP-712). Required args: account_id; optional symbol (BTCUSDT; BTC/USDT accepted), limit default 100, start_time, end_time epoch ms. Gotcha: weight 5; default window is the last 7 days."""
            return t.get_spot_my_trades(account_id, symbol, limit, start_time, end_time)

        @self.mcp.tool
        def get_spot_transaction_history(
            account_id: str,
            asset: Optional[str] = None,
            type: Optional[str] = None,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> Any:
            """Return spot transaction history records (tranId, tradeId, asset, symbol, balanceDelta, balanceInfo, time, type). Hits GET /api/v3/transactionHistory on the spot base URL (weight 30). Signed spot endpoint: account_id required (EIP-712). Required args: account_id; optional asset, type (TRADE_TARGET, TRADE_SOURCE, DEPOSIT, WITHDRAW, TRANSFER, etc.), limit default 100, start_time, end_time epoch ms. Gotcha: weight 30, avoid tight polling."""
            return t.get_spot_transaction_history(
                account_id, asset, type, limit, start_time, end_time
            )

        @self.mcp.tool
        def get_spot_commission_rate(account_id: str, symbol: str) -> Dict[str, Any]:
            """Return the spot user commission rate for a symbol: makerCommissionRate and takerCommissionRate. Hits GET /api/v3/commissionRate on the spot base URL (weight 20). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted). Gotcha: weight 20, so do not poll it repeatedly; rates reflect the account fee tier."""
            return t.get_spot_commission_rate(account_id, symbol)

        @self.mcp.tool
        def transfer_spot_futures(
            account_id: str,
            asset: str,
            amount: float,
            kind_type: str,
            client_tran_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Transfer funds between spot and futures wallets through the spot API and return the transfer result. Hits POST /api/v3/asset/wallet/transfer on the spot base URL (weight 5). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, asset (e.g. USDT), amount, kind_type (SPOT_FUTURE for spot to futures, FUTURE_SPOT for futures to spot); optional client_tran_id idempotency key. Gotcha: confirm amount and direction; the futures endpoint transfer_funds uses weight 50 instead."""
            return t.transfer_spot_futures(account_id, asset, amount, kind_type, client_tran_id)

        @self.mcp.tool
        def get_book_ticker(symbol: Optional[str] = None) -> Any:
            """Return the futures best bid/ask price and quantity for one symbol, or an array for all symbols when symbol is omitted (symbol, bidPrice, bidQty, askPrice, askQty, time). Hits GET /fapi/v3/ticker/bookTicker (weight 1 for one symbol, 2 when symbol omitted). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: omitting symbol costs weight 2."""
            return t.get_book_ticker(symbol)

        @self.mcp.tool
        def get_position_side_dual(account_id: str) -> Any:
            """Query whether hedge mode (dual-side position) is enabled and return {dualSidePosition: bool}. Hits GET /fapi/v3/positionSide/dual (weight 30). Signed endpoint: account_id required (EIP-712). Required args: account_id. Gotcha: the setting is account-wide across every symbol; weight 30, so do not poll in a tight loop."""
            return t.get_position_side_dual(account_id)

        @self.mcp.tool
        def set_position_side_dual(account_id: str, dual_side_position: bool) -> Any:
            """Enable (true) or disable (false) hedge mode (dual-side position) on every symbol and return {code, msg}. Hits POST /fapi/v3/positionSide/dual (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, dual_side_position boolean. Gotcha: account-wide change affecting all symbols; the exchange rejects it while open orders or positions exist, so confirm first."""
            return t.set_position_side_dual(account_id, dual_side_position)

        @self.mcp.tool
        def set_stp_mode(
            account_id: str,
            stp_mode: Annotated[
                StpMode,
                Field(
                    description=(
                        "Account-wide STP mode: EXPIRE_TAKER, EXPIRE_MAKER or "
                        "EXPIRE_BOTH."
                    )
                ),
            ],
        ) -> Any:
            """Set the account-wide self-trade prevention (STP) mode and return {code, msg}. Hits POST /fapi/v3/stpMode (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, stp_mode (EXPIRE_TAKER, EXPIRE_MAKER or EXPIRE_BOTH). Gotcha: applies to every symbol and replaces the current STP setting; confirm with the user before calling."""
            return t.set_stp_mode(account_id, stp_mode)

        @self.mcp.tool
        def get_stp_mode(account_id: str) -> Any:
            """Query the account-wide self-trade prevention (STP) mode and return {stpMode}. Hits GET /fapi/v3/stpMode (weight 30). Signed endpoint: account_id required (EIP-712). Required args: account_id. Gotcha: applies to every symbol; weight 30, so query it once instead of polling."""
            return t.get_stp_mode(account_id)

        @self.mcp.tool
        def countdown_cancel_all(
            account_id: str,
            symbol: str,
            countdown_time: int,
        ) -> Any:
            """Start or reset the auto-cancel countdown that cancels all open futures orders for a symbol after countdown_time milliseconds. Hits POST /fapi/v3/countdownCancelAll (weight 10); returns {symbol, countdownTime}. Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), countdown_time ms (0 cancels the timer). Gotcha: heartbeat the endpoint to keep the timer alive; weight 10."""
            return t.countdown_cancel_all(account_id, symbol, countdown_time)

        @self.mcp.tool
        def place_batch_orders(
            account_id: str,
            orders: List[Dict[str, Any]],
        ) -> Any:
            """Place up to 5 futures orders in one request and return a list with one result per order (orderId or error per item). Hits POST /fapi/v3/batchOrders (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id, orders list of dicts using create_order field names (symbol, side, type, quantity, price, timeInForce, ...). Gotcha: orders are processed concurrently and not atomically; results follow request order and failures are per item."""
            return t.place_batch_orders(account_id, orders)

        @self.mcp.tool
        def modify_batch_orders(
            account_id: str,
            orders: List[Dict[str, Any]],
        ) -> Any:
            """Amend up to 5 open LIMIT futures orders in one request and return a list with one result per order. Hits PUT /fapi/v3/batchOrders (weight 5). Signed endpoint: account_id required (EIP-712). Required args: account_id, orders list of dicts each with symbol, orderId or origClientOrderId, quantity and price. Gotcha: each order succeeds or fails independently; only LIMIT orders can be amended and modification resets time priority."""
            return t.modify_batch_orders(account_id, orders)

        @self.mcp.tool
        def cancel_batch_orders(
            account_id: str,
            symbol: str,
            order_id_list: Optional[List[int]] = None,
            orig_client_order_id_list: Optional[List[str]] = None,
        ) -> Any:
            """Cancel up to 10 futures orders in one request and return a list with one result per order. Hits DELETE /fapi/v3/batchOrders (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus order_id_list or orig_client_order_id_list. Gotcha: at least one list is required and each list holds at most 10 ids; results report per-order success or error."""
            return t.cancel_batch_orders(
                account_id, symbol, order_id_list, orig_client_order_id_list
            )

        @self.mcp.tool
        def cancel_orders(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            client_order_id: Optional[str] = None,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            strategy_type: Optional[StrategyType] = None,
            cancel_all: bool = False,
            dry_run: bool = False,
        ) -> Dict[str, Any]:
            """Cancel futures orders on a symbol in one call, including every leg of an OTO/OCO/OTOCO strategy bracket. There is NO cancelStrategyOrder endpoint in the Aster v3 API, so a bracket is resolved client-side to its sub-order orderIds (journal first, then confirmed with get_strategy_open_order) and each leg is cancelled with DELETE /fapi/v3/order (weight 1 each). A failure on one leg does not abort the remaining legs: the result reports each leg as cancelled or failed with the API message plus an overall_status (cancelled, partial_failure or failed). After the cancels it re-queries open orders for the symbol once and returns still_open / still_open_count so you can verify. Selector: provide EXACTLY ONE of order_id, client_order_id, strategy_id, client_strategy_id or cancel_all=true. dry_run=true returns the resolved list of {method, path, params} it WOULD send and issues NO cancel request (for a bracket the read query to resolve legs still runs). If a strategy order cannot be resolved (no journal record, no id, or the query fails) the result has resolved=false and status=unresolved with a hint to cancel by order_id or call list_known_orders. Signed endpoint: account_id required (EIP-712)."""
            return t.cancel_orders(
                account_id=account_id,
                symbol=symbol,
                order_id=order_id,
                client_order_id=client_order_id,
                strategy_id=strategy_id,
                client_strategy_id=client_strategy_id,
                strategy_type=strategy_type,
                cancel_all=cancel_all,
                dry_run=dry_run,
            )

        @self.mcp.tool
        def place_chase_order(
            account_id: str,
            symbol: str,
            side: Annotated[
                Side,
                Field(description="Order direction: BUY or SELL."),
            ],
            quantity: float,
            quantity_unit: Annotated[
                ChaseQuantityUnit,
                Field(
                    description=(
                        "Unit of quantity: BASE (base asset) or QUOTE (quote "
                        "asset)."
                    )
                ),
            ] = "BASE",
            position_side: Annotated[
                Optional[PositionSide],
                Field(
                    description=(
                        "BOTH (one-way mode) or LONG/SHORT (hedge mode); omit "
                        "in one-way mode."
                    )
                ),
            ] = None,
            reduce_only: Annotated[
                bool,
                Field(
                    description=(
                        "Reduce-only flag; forbidden in hedge mode "
                        "(position_side LONG or SHORT)."
                    )
                ),
            ] = False,
            chase_offset: Optional[float] = None,
            chase_offset_type: Annotated[
                Optional[ChaseOffsetType],
                Field(
                    description=(
                        "ABSOLUTE (default) or PERCENTAGE; only ABSOLUTE is "
                        "currently supported for chase_offset."
                    )
                ),
            ] = None,
            max_chase_offset: Optional[float] = None,
            max_chase_offset_type: Annotated[
                Optional[ChaseOffsetType],
                Field(
                    description=(
                        "ABSOLUTE or PERCENTAGE (default ABSOLUTE when "
                        "max_chase_offset is sent)."
                    )
                ),
            ] = None,
            time_in_force: Annotated[
                Optional[TimeInForce],
                Field(
                    description=(
                        "GTC, IOC, GTX or HIDDEN; the API default is GTX "
                        "(post-only)."
                    )
                ),
            ] = None,
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Place a chase strategy order: a BBO-pegged GTX limit order that re-pegs to the best bid/ask until filled or cancelled. Hits POST /fapi/v3/chase (weight 1). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), side, quantity (quantity_unit BASE by default); optional position_side, reduce_only, chase_offset, chase_offset_type, max_chase_offset, max_chase_offset_type, time_in_force, client_strategy_id. Gotcha: inspect it through get_strategy_open_order or update_chase_order; client_strategy_id max 28 chars."""
            return t.place_chase_order(
                account_id, symbol, side, quantity, quantity_unit,
                position_side, reduce_only, chase_offset, chase_offset_type,
                max_chase_offset, max_chase_offset_type, time_in_force,
                client_strategy_id,
            )

        @self.mcp.tool
        def update_chase_order(
            account_id: str,
            symbol: str,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            quantity: Optional[float] = None,
            quantity_unit: Annotated[
                Optional[ChaseQuantityUnit],
                Field(
                    description=(
                        "BASE or QUOTE; mandatory when quantity is sent to "
                        "update_chase_order."
                    )
                ),
            ] = None,
            chase_offset: Optional[float] = None,
            max_chase_offset: Optional[float] = None,
            query: bool = False,
        ) -> Any:
            """Modify or query an active chase order in place (quantity, chase_offset, max_chase_offset) and return strategyStatus plus updateStatus SUCCESS or FAIL. Hits POST /fapi/v3/updateChase (weight 1, also counts toward the order rate limit). Signed endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus strategy_id or client_strategy_id; optional quantity, quantity_unit, chase_offset, max_chase_offset, query=true. Gotcha: check failureCode/updateStatus because HTTP 200 may carry FAIL."""
            return t.update_chase_order(
                account_id, symbol, strategy_id, client_strategy_id,
                quantity, quantity_unit, chase_offset, max_chase_offset, query,
            )

        @self.mcp.tool
        def get_spot_trades(symbol: str, limit: int = 500) -> List[Dict]:
            """Return recent spot market trades for a symbol as a list of {id, price, qty, quoteQty, time, isBuyerMaker, isBestMatch}. Hits GET /api/v3/trades on the spot base URL (weight 1). Public endpoint: no account_id, never signed. Required args: symbol (BTCUSDT; BTC/USDT accepted); optional limit default 500 (max 1000). Gotcha: only market trades filled on the spot order book are returned."""
            return t.get_spot_trades(symbol, limit)

        @self.mcp.tool
        def get_spot_book_ticker(symbol: Optional[str] = None) -> Any:
            """Return the spot best bid/ask price and quantity for one symbol, or an array for all symbols when symbol is omitted (symbol, bidPrice, bidQty, askPrice, askQty). Hits GET /api/v3/ticker/bookTicker on the spot base URL (weight 1 for one symbol, 2 when symbol omitted). Public endpoint: no account_id, never signed. Required args: none; optional symbol (BTCUSDT; BTC/USDT accepted). Gotcha: omitting symbol costs weight 2."""
            return t.get_spot_book_ticker(symbol)

        @self.mcp.tool
        def get_spot_open_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query one currently open spot order and return its details (orderId, clientOrderId, status NEW, price, origQty, executedQty, type, side, time). Hits GET /api/v3/openOrder on the spot base URL (weight 1). Signed spot endpoint: account_id required (EIP-712). Required args: account_id, symbol (BTCUSDT; BTC/USDT accepted), plus one of order_id or orig_client_order_id. Gotcha: filled or canceled orders return an Order does not exist error."""
            return t.get_spot_open_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def place_strategy_order(
            account_id: str,
            strategy_type: Annotated[
                StrategyType,
                Field(
                    description=(
                        "Strategy type: OTO, OCO or OTOCO. OTO and OCO require "
                        "exactly 2 sub-orders; OTOCO requires exactly 3."
                    )
                ),
            ],
            sub_orders: Annotated[
                List[Dict[str, Any]],
                Field(description=_STRATEGY_SUB_ORDERS_DESCRIPTION),
            ],
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Place a raw strategy order (OTO, OCO or OTOCO) from caller-supplied sub-orders. This is the low-level escape hatch; normally use create_order with take_profit_price/stop_loss_price for an entry + TP + SL bracket. Use this tool when you need OCO-only, a TRAILING_STOP_MARKET leg (activationPrice / callbackRate), a BBO-pegged leg (pegPriceType with price "0"), or custom first*/second* trigger wiring.

ENDPOINT AND AUTH
- Hits POST /fapi/v3/placeStrategyOrder (weight 50). Required args: account_id, strategy_type, sub_orders. Signed endpoint: account_id is required (EIP-712).

ARGUMENTS
- account_id: configured account id.
- strategy_type: "OTO", "OCO" or "OTOCO". Cardinality: OTO and OCO require exactly 2 sub-orders; OTOCO requires exactly 3.
- sub_orders: list of dicts, each using the spec camelCase field names. Every sub-order MUST contain securityType, symbol, side, type and strategySubId, and strategySubId must be sequential starting at "1" and matching its array position. Other allowed fields: positionSide, quantity, price, stopPrice, pegPriceType, timeInForce, workingType, reduceOnly, closePosition, priceProtect, clientOrderId, activationPrice, callbackRate, and the trigger wiring fields firstDrivenId / firstDrivenOn / firstTrigger / secondDrivenId / secondDrivenOn / secondTrigger.
  - securityType: e.g. "USDT_FUTURES".
  - type: LIMIT, MARKET, STOP, STOP_MARKET, TAKE_PROFIT, TAKE_PROFIT_MARKET or TRAILING_STOP_MARKET.
  - When closePosition is "true", do not send quantity.
  - When pegPriceType is set, send price as "0".
- client_strategy_id: optional client-assigned strategy id.

NOTES
- Weight 50 per call. Do not poll in a loop.
- An HTTP 200 response is NOT automatically success: read failureCode in the returned JSON; a non-zero failureCode (e.g. -4142) rejects the strategy and this tool raises with the code and failureReason.
- To verify afterwards, call get_strategy_open_order with the returned strategyId / clientStrategyId."""
            return t.place_strategy_order(
                account_id, strategy_type, sub_orders, client_strategy_id
            )

        @self.mcp.tool
        def update_strategy_order(
            account_id: str,
            strategy_id: int,
            strategy_type: Annotated[
                StrategyType,
                Field(
                    description=(
                        "Strategy type: OTO, OCO or OTOCO."
                    )
                ),
            ],
            sub_orders: Annotated[
                List[Dict[str, Any]],
                Field(description=_STRATEGY_UPDATE_SUB_ORDERS_DESCRIPTION),
            ],
        ) -> Any:
            """Update one or more sub-orders of an existing strategy order in place. Returns a list with one result per updated sub-order. This is the ONLY way to change workingType, priceProtect or stopPrice on an existing bracket leg in place: the plain PUT /fapi/v3/order endpoint supports LIMIT orders only and cannot modify those fields.

ARGUMENTS
- account_id: configured account id.
- strategy_id: int, mandatory (the strategy order id to update).
- strategy_type: "OTO", "OCO" or "OTOCO".
- sub_orders: list of dicts to update (max 2 for OTO/OCO, max 3 for OTOCO). Each sub-order MUST include strategySubId, securityType, symbol, side and type. Optional fields: positionSide, quantity, price, stopPrice, timeInForce, workingType, reduceOnly, closePosition, priceProtect, activationPrice, callbackRate. Only include the fields you want to change.

ENDPOINT AND AUTH
- Hits POST /fapi/v3/updateStrategyOrder (weight 50). Signed endpoint: account_id is required (EIP-712).

NOTES
- Weight 50 per call. Do not poll in a loop.
- An HTTP 200 response is NOT automatically success: read failureCode per result item. A non-zero failureCode rejects that sub-order update and this tool raises with the code and failureReason.
- Verify with get_strategy_open_order afterwards."""
            return t.update_strategy_order(
                account_id, strategy_id, strategy_type, sub_orders
            )

        @self.mcp.tool
        def replace_strategy_legs(
            account_id: str,
            symbol: str,
            new_price: float,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            strategy_type: Optional[StrategyType] = None,
            strategy_sub_id: Optional[int] = None,
            role: Optional[Literal["take_profit", "stop_loss"]] = None,
            dry_run: bool = False,
        ) -> Dict[str, Any]:
            """Change the trigger price of an existing take-profit or stop-loss exit leg of an active strategy order. PUT /fapi/v3/order (modify_order) is LIMIT-only and cannot amend a conditional exit leg, so this re-fetches the current strategy order via get_strategy_open_order (weight 5), rebuilds the selected leg reusing its existing fields (closePosition/quantity/reduceOnly/workingType/priceProtect/... etc.) with the new stopPrice, validates the leg through order_rules.validate_strategy_update_leg, and calls POST /fapi/v3/updateStrategyOrder (weight 50). Select the leg by EXACTLY ONE of strategy_sub_id (the leg's strategySubId) or role (take_profit | stop_loss, resolved from the live strategy order's order types). Select the strategy by EXACTLY ONE of strategy_id or client_strategy_id; strategy_type is taken from the journal when omitted, otherwise pass OTO/OCO/OTOCO. dry_run=true returns the exact leg payload it would send and sends no update request. If the requested role is not present, the error lists the roles that are. Signed endpoint: account_id required (EIP-712)."""
            return t.replace_strategy_legs(
                account_id=account_id,
                symbol=symbol,
                new_price=new_price,
                strategy_id=strategy_id,
                client_strategy_id=client_strategy_id,
                strategy_type=strategy_type,
                strategy_sub_id=strategy_sub_id,
                role=role,
                dry_run=dry_run,
            )

        @self.mcp.tool
        def get_strategy_open_order(
            account_id: str,
            strategy_type: Annotated[
                StrategyType,
                Field(
                    description=(
                        "Strategy type filter: OTO, OCO or OTOCO."
                    )
                ),
            ],
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Query a current open strategy order (a working OTO/OCO/OTOCO bracket). Provide strategy_type plus exactly one of strategy_id or client_strategy_id (mutually exclusive: sending both or neither is rejected). Returns the strategy and its subOrders (status, prices, trigger state). Use this to verify a place or update call using the strategyId / clientStrategyId it returned.

ARGUMENTS
- account_id: configured account id.
- strategy_type: "OTO", "OCO" or "OTOCO", mandatory.
- strategy_id: int or omit; mutually exclusive with client_strategy_id.
- client_strategy_id: string or omit; mutually exclusive with strategy_id.

ENDPOINT AND AUTH
- Hits GET /fapi/v3/strategyOpenOrder (weight 5). Signed endpoint: account_id is required (EIP-712).

Weight 5 per call. An HTTP 200 is not the same as a filled order: check each sub-order's status."""
            return t.get_strategy_open_order(
                account_id, strategy_type, strategy_id, client_strategy_id
            )

        @self.mcp.tool
        def get_strategy_history_order(
            account_id: str,
            strategy_type: Annotated[
                StrategyType,
                Field(
                    description=(
                        "Strategy type filter: OTO, OCO or OTOCO."
                    )
                ),
            ],
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            limit: int = 500,
        ) -> Any:
            """Query historical (completed, expired or cancelled) strategy orders. Provide strategy_type plus exactly one of strategy_id or client_strategy_id (mutually exclusive: sending both or neither is rejected).

ARGUMENTS
- account_id: configured account id.
- strategy_type: "OTO", "OCO" or "OTOCO", mandatory.
- strategy_id: int or omit; mutually exclusive with client_strategy_id.
- client_strategy_id: string or omit; mutually exclusive with strategy_id.
- start_time / end_time: optional epoch milliseconds.
- limit: int, default 500, max 1000.

ENDPOINT AND AUTH
- Hits GET /fapi/v3/strategyHistoryOrder (weight 5). Signed endpoint: account_id is required (EIP-712).

Maximum lookback is 90 days: data older than 90 days cannot be queried. Weight 5 per call."""
            return t.get_strategy_history_order(
                account_id, strategy_type, strategy_id, client_strategy_id,
                start_time, end_time, limit,
            )

        @self.mcp.tool
        def noop(
            account_id: str,
            nonce: Optional[int] = None,
        ) -> Any:
            """Cancel transactions that are still sitting in the on-chain queue whose nonce EQUALS the nonce of this request. This endpoint is a lightweight no-op (it does no trading work of its own); its only effect is to invalidate any pending queued request carrying the same nonce. The spec makes NO guarantee of success: if the target request has already been picked up or confirmed on-chain, the noop will not cancel it. It is most useful for the exact-duplicate race where a sloppy order and a noop are sent with the SAME nonce concurrently.

HOW TO USE IT IN THIS MCP
- Because this MCP is request/response (there is no long-lived stream to coordinate a concurrent sloppy order), the intended usage is: first make the trading call you might want to cancel (for example create_order), then IMMEDIATELY call noop WITHOUT the nonce argument. With no argument the client reuses the nonce of the previous signed request made by this server (the last_nonce), so the noop targets exactly that request if it is still queued on-chain.
- You may also pass an explicit nonce if you know the exact nonce you want to cancel.
- If there is no prior signed request and you omit nonce, the signer simply generates a fresh nonce, which will not match anything and the call is effectively a no-op.

ARGUMENTS
Mandatory:
- account_id: configured account id.
Optional:
- nonce: explicit integer nonce to cancel; omit to reuse the nonce of the last signed request from this server.

IMPORTANT
- This changes state: confirm with the user before calling.
- Hits POST /fapi/v3/noop (weight 1). Signed endpoint: account_id is required (EIP-712).
- Response is {"code":200,"msg":"success"} on acceptance, but acceptance does not mean a queued transaction was actually cancelled.

EXAMPLE
- create_order(...) then noop(account_id="main") to try to cancel that order request if still queued."""
            return t.noop(account_id, nonce)

        @self.mcp.tool
        def get_multi_assets_mode(account_id: str) -> Any:
            """Query the account-wide Multi-Assets Mode setting. Multi-Assets Mode lets the account use multiple margin assets together across positions; Single-Asset Mode uses only the settlement asset. This is a read-only query and is the safe way to check the current mode before you consider changing it with set_multi_assets_mode.

ARGUMENTS
Mandatory:
- account_id: configured account id.
No other arguments.

IMPORTANT
- Read-only, does not change state.
- Hits GET /fapi/v3/multiAssetsMargin (weight 30). Signed endpoint: account_id is required (EIP-712). Weight 30 per call: it is relatively expensive, so do NOT poll it in a tight loop. Query it once when you need to know the current mode.
- Response shape: {"multiAssetsMargin": true} (true means Multi-Assets Mode, false means Single-Asset Mode).

EXAMPLE
- get_multi_assets_mode(account_id="main") before deciding whether asset_exchange is usable."""
            return t.get_multi_assets_mode(account_id)

        @self.mcp.tool
        def set_multi_assets_mode(account_id: str, enabled: bool) -> Any:
            """Enable or disable Multi-Assets Mode (joint margin) for the ACCOUNT. This is an ACCOUNT-WIDE setting: changing it affects EVERY symbol and every position on the account, not just one market. When enabled the account can use multiple assets as margin together; when disabled it uses Single-Asset Mode. Confirm with the user before calling because this changes account-wide risk behaviour for all open and future positions.

ARGUMENTS
Mandatory:
- account_id: configured account id.
- enabled: boolean. true enables Multi-Assets Mode, false selects Single-Asset Mode. The client sends the literal strings "true"/"false" as the multiAssetsMargin parameter.
No other arguments.

IMPORTANT
- STATE-CHANGING and ACCOUNT-WIDE: affects EVERY symbol on the account. Confirm with the user BEFORE calling.
- Hits POST /fapi/v3/multiAssetsMargin (weight 1). Signed endpoint: account_id is required (EIP-712).
- Response is {"code":200,"msg":"success"} on acceptance.
- You can read the current mode first with get_multi_assets_mode (note that call costs weight 30).
- Multi-Assets Mode is a prerequisite for asset_exchange; in Single-Asset Mode asset_exchange fails with error -4212.

EXAMPLE
- set_multi_assets_mode(account_id="main", enabled=True) to switch the whole account to Multi-Assets Mode."""
            return t.set_multi_assets_mode(account_id, enabled)

        @self.mcp.tool
        def asset_exchange(account_id: str) -> Any:
            """Trigger an auto asset exchange for the account (equivalent to an auto asset exchange with a threshold of 0). This is only available in Multi-Assets Mode; if the account is NOT in Multi-Assets (joint margin) mode the API rejects the call with error -4212 ("User can not asset exchange while not in joint margin mode"). Confirm with the user before calling because it changes the account's asset balances.

ARGUMENTS
Mandatory:
- account_id: configured account id.
No business parameters are sent.

IMPORTANT
- STATE-CHANGING: confirm with the user before calling.
- Only valid in Multi-Assets Mode. Check with get_multi_assets_mode first if unsure (that call costs weight 30). Otherwise expect -4212.
- Hits POST /fapi/v3/assetExchange (weight 1). Signed endpoint: account_id is required (EIP-712).
- If NO exchange takes place, the API returns an EMPTY response body. This client tolerates an empty body and returns {} in that case: an empty/{} response means no exchange happened, NOT an error. A completed exchange returns a body like {"accountId":..,"asset":"USDT","balance":"100.50","updateTime":..}.

EXAMPLE
- asset_exchange(account_id="main") returns {} when nothing needed exchanging, or the exchanged asset balance when an exchange occurred."""
            return t.asset_exchange(account_id)

        @self.mcp.tool
        def modify_position_margin(
            account_id: str,
            symbol: str,
            amount: float,
            type: int = 1,
            position_side: Annotated[
                Optional[PositionSide],
                Field(
                    description=(
                        "BOTH (one-way mode) or LONG/SHORT (hedge mode); omit "
                        "in one-way mode."
                    )
                ),
            ] = None,
            client_tran_id: Optional[str] = None,
        ) -> Any:
            """Add to or reduce the margin of an ISOLATED position. Use this to manually top up (add margin) or withdraw (reduce margin) isolated margin on an open position. It does not work on cross-margined positions: only isolated symbols are supported. Confirm with the user before calling because it moves account funds.

ARGUMENTS
Mandatory:
- account_id: configured account id.
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT also accepted); must be an isolated-margin symbol.
- amount: positive decimal margin amount to add or remove.
- type: integer, MUST be 1 or 2. 1 = add position margin, 2 = reduce position margin. Any other value is rejected with a ValueError.
Optional:
- position_side: "BOTH" (default in One-way mode), "LONG" or "SHORT". Must be sent in Hedge mode; omit in One-way mode.
- client_tran_id: idempotency key, max 64 chars. Reusing the SAME client_tran_id for the same account and symbol within 7 days is rejected by the API as a duplicate.

IMPORTANT
- STATE-CHANGING: confirm with the user before calling.
- Isolated positions only.
- Hits POST /fapi/v3/positionMargin (weight 1). Signed endpoint: account_id is required (EIP-712).
- Response shape: {"amount":100.0,"code":200,"msg":"Successfully modify position margin.","type":1}.
- To review past margin changes use get_position_margin_history.

EXAMPLE
- modify_position_margin(account_id="main", symbol="BTCUSDT", amount=100, type=1, client_tran_id="topup-001")."""
            return t.modify_position_margin(
                account_id, symbol, amount, type, position_side, client_tran_id
            )

        @self.mcp.tool
        def get_position_margin_history(
            account_id: str,
            symbol: str,
            type: Optional[int] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            limit: int = 500,
        ) -> Any:
            """Query the history of isolated position margin modifications for a symbol. Returns a list of records shaped like {amount, asset, symbol, time, type, positionSide, deltaType, clientTranId}. Use this to audit manual margin top-ups and reductions made with modify_position_margin.

ARGUMENTS
Mandatory:
- account_id: configured account id.
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT also accepted).
Optional:
- type: integer filter, 1 = add margin, 2 = reduce margin; omit to get both.
- start_time / end_time: optional epoch milliseconds range.
- limit: int, default 500, maximum page size.

IMPORTANT
- Read-only, does not change state.
- Hits GET /fapi/v3/positionMargin/history (weight 1). Signed endpoint: account_id is required (EIP-712).

EXAMPLE
- get_position_margin_history(account_id="main", symbol="BTCUSDT", type=1, limit=100)."""
            return t.get_position_margin_history(
                account_id, symbol, type, start_time, end_time, limit
            )

        @self.mcp.tool
        def modify_order(
            account_id: str,
            symbol: str,
            quantity: float,
            price: float,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            side: Annotated[
                Optional[Side],
                Field(
                    description=(
                        "BUY or SELL; optional and only validated against the "
                        "order's actual side (it does not change the side)."
                    )
                ),
            ] = None,
        ) -> Any:
            """Amend an existing open LIMIT order in place (single-order amend). This changes the order's quantity and/or price WITHOUT cancelling and re-placing it. Use it when you want to adjust a resting LIMIT order. It CANNOT be used to change the trigger price, workingType or priceProtect of a conditional order (see IMPORTANT).

ARGUMENTS
Mandatory:
- account_id: configured account id.
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT also accepted).
- quantity: new quantity (decimal). MUST be provided even if only the price changes.
- price: new limit price (decimal). MUST be provided even if only the quantity changes.
- At least ONE of order_id or orig_client_order_id must be provided; sending neither raises a ValueError.
Optional:
- order_id: integer id of the order to amend.
- orig_client_order_id: client order id of the order to amend.
- side: "BUY" or "SELL"; optional, and only validated against the order's actual side (it does not change the side).

IMPORTANT
- STATE-CHANGING: confirm with the user before calling.
- ONLY LIMIT orders can be amended. Stop / take-profit / market orders cannot be amended here.
- BOTH quantity and price are mandatory in every call.
- A successful modification RESETS the order's time priority: it moves to the back of the queue at the same price level, even if you changed only the quantity.
- This endpoint CANNOT change workingType, priceProtect or stopPrice. To change those on a conditional (STOP / TAKE_PROFIT) order, cancel it with cancel_order and create it again with create_order, or, for bracket strategy legs, use update_strategy_order.
- Maximum 10000 modifications per order; beyond that the API rejects further amends.
- Hits PUT /fapi/v3/order (weight 1). Signed endpoint: account_id is required (EIP-712).

EXAMPLE
- modify_order(account_id="main", symbol="BTCUSDT", order_id=12345, quantity=0.02, price=48000)."""
            return t.modify_order(
                account_id, symbol, quantity, price,
                order_id, orig_client_order_id, side,
            )

        @self.mcp.tool
        def get_adl_quantile(
            account_id: str,
            symbol: Optional[str] = None,
        ) -> Any:
            """Query the auto-deleveraging (ADL) quantile for open positions. Returns per position a value 0..4 where 0 means lowest and 4 means highest queue position / possibility of ADL. Higher values mean the position is CLOSER to being auto-deleveraged. Use this as a risk check before adding to or holding a leveraged position. Values are updated by the exchange every 30 seconds, so there is no point polling faster than that.

ARGUMENTS
Mandatory:
- account_id: configured account id.
Optional:
- symbol: filter to a single trading pair, e.g. BTCUSDT; omit to get all positions.

IMPORTANT
- Read-only, does not change state.
- Hits GET /fapi/v3/adlQuantile (weight 5). Signed endpoint: account_id is required (EIP-712).
- Response is a list of {symbol, adlQuantile:{LONG:n, SHORT:n, BOTH:n}} (or LONG/SHORT/HEDGE keys for cross-margined hedge mode), with each value 0..4.

EXAMPLE
- get_adl_quantile(account_id="main", symbol="BTCUSDT")."""
            return t.get_adl_quantile(account_id, symbol)

        @self.mcp.tool
        def get_force_orders(
            account_id: str,
            symbol: Optional[str] = None,
            auto_close_type: Annotated[
                Optional[ForceOrderAutoCloseType],
                Field(
                    description=(
                        "Auto-close type filter: LIQUIDATION or ADL; omit for "
                        "both."
                    )
                ),
            ] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            limit: int = 50,
        ) -> Any:
            """Query liquidation and ADL (force) orders for the account. These are orders the exchange created to close positions involuntarily: liquidations and auto-deleveraging events. Use this to review forced closes and losses. Returns order-shaped objects (orderId, symbol, status, clientOrderId, price, avgPrice, origQty, executedQty, cumQuote, timeInForce, type, reduceOnly, closePosition, side, positionSide, stopPrice, workingType, origType, time, updateTime).

ARGUMENTS
Mandatory:
- account_id: configured account id.
Optional:
- symbol: trading pair, e.g. BTCUSDT. ALWAYS pass a symbol unless you truly need every market: the weight is 20 with a symbol and 50 WITHOUT one.
- auto_close_type: "LIQUIDATION" or "ADL". If omitted, BOTH types are returned.
- start_time / end_time: optional epoch milliseconds range. If start_time is omitted, data within the 7 days before end_time is queried (7-day default window).
- limit: int, default 50, MAX 100 (values are clamped to 1..100).

IMPORTANT
- Read-only, does not change state.
- Hits GET /fapi/v3/forceOrders (weight 20 with symbol, 50 without symbol). Pass a symbol to stay cheap, and do not poll in a tight loop.
- Signed endpoint: account_id is required (EIP-712).

EXAMPLE
- get_force_orders(account_id="main", symbol="BTCUSDT", auto_close_type="LIQUIDATION", limit=50)."""
            return t.get_force_orders(
                account_id, symbol, auto_close_type, start_time, end_time, limit
            )

        @self.mcp.tool
        def get_remaining_openable_notional(symbol: str, leverage: int) -> Any:
            """Query how much additional open notional value can still be opened for a symbol at a given leverage, based on the exchange's symbol-level open-interest cap. This is PUBLIC: no account_id is required and the request carries NO signature, because the cap is symbol-level open interest, NOT account-specific. Use it to check whether there is still room to open more size on a crowded market.

ARGUMENTS
Mandatory:
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT also accepted).
- leverage: positive integer leverage value. It must be a positive integer; leverage <= 0 is rejected with a ValueError.
No account_id.

IMPORTANT
- Hits GET /fapi/v3/remainingOpenableNotionalValue (weight 50). Public endpoint: no signature, no account_id. Weight 50 per call: expensive, do NOT poll it in a loop.
- The result is the remaining cap of the leverage tier the given leverage falls into. Response shape: {"remainingOpenableNotionalValue":"200000"}; a value of "-1" means there is NO limit.
- The API returns error -4028 INVALID_LEVERAGE when leverage <= 0 or above the highest configured tier.

EXAMPLE
- get_remaining_openable_notional(symbol="BTCUSDT", leverage=20)."""
            return t.get_remaining_openable_notional(symbol, leverage)

        @self.mcp.tool
        def get_server_info() -> Dict[str, Any]:
            """Return local MCP server metadata: server_name, version, configured account count and ids, supported markets (futures and spot) and total_tools registered. This is a local introspection tool and calls no exchange endpoint, so it is public (no account_id required, never signed) and has no API weight. Required args: none. Gotcha: it does not make network calls or validate exchange connectivity."""
            accounts = self.config_manager.list_accounts()
            return {
                "server_name": "aster-mcp",
                "version": __version__,
                "configured_accounts": len(accounts),
                "accounts": list(accounts.keys()) if accounts else [],
                "supported_markets": ["futures", "spot"],
                "total_tools": _count_registered_tools(self.mcp),
            }

    def run(self, transport: str = "stdio") -> None:
        """Run the MCP server. transport: sse (HTTP+SSE, standalone) or stdio (for a Cursor subprocess)"""
        if transport in ("sse", "http", "streamable-http"):
            logger.info("Starting Aster MCP Server on %s:%s (transport=%s)", self.host, self.port, transport)
            self.mcp.run(transport=transport, host=self.host, port=self.port)
        else:
            logger.info("Starting Aster MCP Server (transport=stdio)")
            self.mcp.run(transport="stdio")


def create_simple_server(config_manager: Optional[ConfigManager] = None) -> SimpleAsterMCPServer:
    server = SimpleAsterMCPServer()
    if config_manager:
        server.config_manager = config_manager
        server.tools = AsterMCPTools(config_manager)
    return server


if __name__ == "__main__":
    server = SimpleAsterMCPServer()
    server.run()
