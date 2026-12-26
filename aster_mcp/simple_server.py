"""
Simplified Aster MCP server

Registers tools via FastMCP; all tool parameters are declared explicitly (no **kwargs) for compatibility.
"""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional
from fastmcp import FastMCP

from . import __version__
from .config import ConfigManager
from .tools import AsterMCPTools

logger = logging.getLogger(__name__)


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
            """Check connectivity to the Aster service"""
            return t.ping()

        @self.mcp.tool
        def get_ticker(symbol: str) -> Dict[str, Any]:
            """Get 24h ticker / latest price. symbol e.g. BTCUSDT or BTC/USDT"""
            return t.get_ticker(symbol)

        @self.mcp.tool
        def get_order_book(symbol: str, limit: int = 100) -> Dict[str, Any]:
            """Get order book depth"""
            return t.get_order_book(symbol, limit)

        @self.mcp.tool
        def get_klines(
            symbol: str,
            interval: str = "1h",
            since: Optional[int] = None,
            limit: int = 100,
        ) -> List[List]:
            """Get klines. interval e.g. 1m, 5m, 1h, 4h, 1d"""
            return t.get_klines(symbol, interval, since, limit)

        @self.mcp.tool
        def get_funding_rate(symbol: Optional[str] = None) -> Any:
            """Get funding rate / mark price. symbol is optional"""
            return t.get_funding_rate(symbol)

        @self.mcp.tool
        def get_exchange_info(symbol: Optional[str] = None) -> Dict[str, Any]:
            """Get exchange / contract information"""
            return t.get_exchange_info(symbol)

        @self.mcp.tool
        def get_balance(account_id: str) -> Dict[str, Any]:
            """Query account balance"""
            return t.get_balance(account_id)

        @self.mcp.tool
        def get_positions(account_id: str, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
            """Query positions. symbol optionally filters the result"""
            return t.get_positions(account_id, symbol)

        @self.mcp.tool
        def get_account_info(account_id: str) -> Dict[str, Any]:
            """Query account information (including position summary)"""
            return t.get_account_info(account_id)

        @self.mcp.tool
        def get_account_v4(account_id: str) -> Dict[str, Any]:
            """Futures account information V4 (more complete, includes assets and positions)"""
            return t.get_account_v4(account_id)

        @self.mcp.tool
        def get_funding_info(symbol: Optional[str] = None) -> Any:
            """Query funding rate configuration. symbol is optional"""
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
            """Futures account income / PnL flow. incomeType: TRANSFER, REALIZED_PNL, FUNDING_FEE, COMMISSION, etc."""
            return t.get_income(account_id, symbol, income_type, limit, start_time, end_time)

        @self.mcp.tool
        def get_commission_rate(account_id: str, symbol: str) -> Dict[str, Any]:
            """Futures user commission rate"""
            return t.get_commission_rate(account_id, symbol)

        @self.mcp.tool
        def get_leverage_bracket(account_id: str, symbol: Optional[str] = None) -> Any:
            """Futures leverage bracket"""
            return t.get_leverage_bracket(account_id, symbol)

        @self.mcp.tool
        def create_order(
            account_id: str,
            symbol: str,
            side: str,
            order_type: str,
            quantity: Optional[float] = None,
            price: Optional[float] = None,
            stop_price: Optional[float] = None,
            time_in_force: str = "GTC",
            reduce_only: bool = False,
            close_position: bool = False,
            working_type: Optional[str] = None,
            price_protect: bool = False,
            position_side: Optional[str] = None,
            activation_price: Optional[float] = None,
            callback_rate: Optional[float] = None,
            new_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Place an order. order_type: LIMIT, MARKET, STOP, STOP_MARKET, TAKE_PROFIT, TAKE_PROFIT_MARKET. close_position=true (STOP_MARKET/TAKE_PROFIT_MARKET only) forbids quantity. position_side: LONG/SHORT/BOTH. new_client_order_id: max ~36 chars, must be unique."""
            return t.create_order(
                account_id, symbol, side, order_type, quantity,
                price, stop_price, time_in_force, reduce_only,
                close_position, working_type, price_protect, position_side,
                activation_price, callback_rate, new_client_order_id,
            )

        @self.mcp.tool
        def cancel_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Cancel an order. Provide either order_id or orig_client_order_id, not both"""
            return t.cancel_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def cancel_all_orders(account_id: str, symbol: str) -> Dict[str, Any]:
            """Cancel all open orders for a symbol"""
            return t.cancel_all_orders(account_id, symbol)

        @self.mcp.tool
        def get_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query a single order"""
            return t.get_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def get_open_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query a single open order"""
            return t.get_open_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def get_open_orders(account_id: str, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
            """Current open orders"""
            return t.get_open_orders(account_id, symbol)

        @self.mcp.tool
        def get_all_orders(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Order history"""
            return t.get_all_orders(account_id, symbol, limit, start_time, end_time)

        @self.mcp.tool
        def get_my_trades(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Trade history"""
            return t.get_my_trades(account_id, symbol, limit, start_time, end_time)

        @self.mcp.tool
        def set_leverage(account_id: str, symbol: str, leverage: int) -> Dict[str, Any]:
            """Set the leverage multiplier"""
            return t.set_leverage(account_id, symbol, leverage)

        @self.mcp.tool
        def set_margin_mode(account_id: str, symbol: str, margin_mode: str) -> Dict[str, Any]:
            """Set the margin mode: ISOLATED or CROSSED"""
            return t.set_margin_mode(account_id, symbol, margin_mode)

        @self.mcp.tool
        def transfer_funds(
            account_id: str,
            asset: str,
            amount: float,
            transfer_type: int,
        ) -> Dict[str, Any]:
            """Futures account transfer. transfer_type: 1=spot->futures, 2=futures->spot"""
            return t.transfer_funds(account_id, asset, amount, transfer_type)

        # ---------- Spot ----------
        @self.mcp.tool
        def get_spot_account(account_id: str) -> Dict[str, Any]:
            """Spot account information (including balances: free/locked)"""
            return t.get_spot_account(account_id)

        @self.mcp.tool
        def get_spot_ticker(symbol: str) -> Dict[str, Any]:
            """Spot 24h ticker"""
            return t.get_spot_ticker(symbol)

        @self.mcp.tool
        def get_spot_price(symbol: Optional[str] = None) -> Any:
            """Spot latest price"""
            return t.get_spot_price(symbol)

        @self.mcp.tool
        def get_spot_order_book(symbol: str, limit: int = 100) -> Dict[str, Any]:
            """Spot order book"""
            return t.get_spot_order_book(symbol, limit)

        @self.mcp.tool
        def get_spot_klines(
            symbol: str,
            interval: str = "1h",
            since: Optional[int] = None,
            limit: int = 100,
        ) -> List[List]:
            """Spot klines"""
            return t.get_spot_klines(symbol, interval, since, limit)

        @self.mcp.tool
        def get_spot_exchange_info(symbol: Optional[str] = None) -> Dict[str, Any]:
            """Spot trading rules"""
            return t.get_spot_exchange_info(symbol)

        @self.mcp.tool
        def create_spot_order(
            account_id: str,
            symbol: str,
            side: str,
            order_type: str,
            quantity: Optional[float] = None,
            quote_order_qty: Optional[float] = None,
            price: Optional[float] = None,
            stop_price: Optional[float] = None,
            time_in_force: Optional[str] = None,
            new_client_order_id: Optional[str] = None,
            self_trading_protection_mode: Optional[int] = None,
        ) -> Dict[str, Any]:
            """Place a spot order. MARKET buys may use quote_order_qty, otherwise use quantity. time_in_force is only sent when provided (LIMIT requires it; MARKET must omit it)"""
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
            """Cancel a spot order"""
            return t.cancel_spot_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def cancel_spot_all_orders(account_id: str, symbol: str) -> Dict[str, Any]:
            """Cancel all open spot orders for a symbol"""
            return t.cancel_spot_all_orders(account_id, symbol)

        @self.mcp.tool
        def get_spot_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query a single spot order"""
            return t.get_spot_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def get_spot_open_orders(
            account_id: str,
            symbol: Optional[str] = None,
        ) -> List[Dict[str, Any]]:
            """Current spot open orders"""
            return t.get_spot_open_orders(account_id, symbol)

        @self.mcp.tool
        def get_spot_all_orders(
            account_id: str,
            symbol: str,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Spot order history"""
            return t.get_spot_all_orders(account_id, symbol, limit, start_time, end_time)

        @self.mcp.tool
        def get_spot_my_trades(
            account_id: str,
            symbol: Optional[str] = None,
            limit: int = 100,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            """Spot trade history"""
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
            """Spot transaction history. type: TRADE_TARGET, TRANSFER_SPOT_TO_FUTURE, etc."""
            return t.get_spot_transaction_history(
                account_id, asset, type, limit, start_time, end_time
            )

        @self.mcp.tool
        def get_spot_commission_rate(account_id: str, symbol: str) -> Dict[str, Any]:
            """Spot commission rate for a symbol"""
            return t.get_spot_commission_rate(account_id, symbol)

        @self.mcp.tool
        def transfer_spot_futures(
            account_id: str,
            asset: str,
            amount: float,
            kind_type: str,
            client_tran_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Transfer between spot and futures. kindType: SPOT_FUTURE (spot to futures), FUTURE_SPOT (futures to spot)"""
            return t.transfer_spot_futures(account_id, asset, amount, kind_type, client_tran_id)

        @self.mcp.tool
        def get_book_ticker(symbol: Optional[str] = None) -> Any:
            """Futures best bid/ask price and quantity"""
            return t.get_book_ticker(symbol)

        @self.mcp.tool
        def get_position_side_dual(account_id: str) -> Any:
            """Query whether hedge mode (dual side position) is enabled"""
            return t.get_position_side_dual(account_id)

        @self.mcp.tool
        def set_position_side_dual(account_id: str, dual_side_position: bool) -> Any:
            """Enable (true) or disable (false) hedge mode (dual side position)"""
            return t.set_position_side_dual(account_id, dual_side_position)

        @self.mcp.tool
        def set_stp_mode(
            account_id: str,
            stp_mode: str,
            symbol: Optional[str] = None,
        ) -> Any:
            """Set the account self-trade prevention mode"""
            return t.set_stp_mode(account_id, stp_mode, symbol)

        @self.mcp.tool
        def get_stp_mode(account_id: str) -> Any:
            """Query the account self-trade prevention mode"""
            return t.get_stp_mode(account_id)

        @self.mcp.tool
        def countdown_cancel_all(
            account_id: str,
            symbol: str,
            countdown_time: int,
        ) -> Any:
            """Auto-cancel all open orders for a symbol after countdown_time milliseconds"""
            return t.countdown_cancel_all(account_id, symbol, countdown_time)

        @self.mcp.tool
        def place_batch_orders(
            account_id: str,
            orders: List[Dict[str, Any]],
        ) -> Any:
            """Place multiple futures orders in one request. Each order dict uses the create_order field names (symbol, side, type, quantity, price, ...)"""
            return t.place_batch_orders(account_id, orders)

        @self.mcp.tool
        def modify_batch_orders(
            account_id: str,
            orders: List[Dict[str, Any]],
        ) -> Any:
            """Modify multiple futures orders in one request"""
            return t.modify_batch_orders(account_id, orders)

        @self.mcp.tool
        def cancel_batch_orders(
            account_id: str,
            symbol: str,
            order_id_list: Optional[List[int]] = None,
            orig_client_order_id_list: Optional[List[str]] = None,
        ) -> Any:
            """Cancel multiple futures orders in one request"""
            return t.cancel_batch_orders(
                account_id, symbol, order_id_list, orig_client_order_id_list
            )

        @self.mcp.tool
        def place_chase_order(
            account_id: str,
            symbol: str,
            side: str,
            quantity: float,
            quantity_unit: str = "BASE",
            position_side: Optional[str] = None,
            reduce_only: bool = False,
            chase_offset: Optional[float] = None,
            chase_offset_type: Optional[str] = None,
            max_chase_offset: Optional[float] = None,
            max_chase_offset_type: Optional[str] = None,
            time_in_force: Optional[str] = None,
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Place a chase order"""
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
            quantity_unit: Optional[str] = None,
            chase_offset: Optional[float] = None,
            max_chase_offset: Optional[float] = None,
            query: bool = False,
        ) -> Any:
            """Update (or query) an active chase order"""
            return t.update_chase_order(
                account_id, symbol, strategy_id, client_strategy_id,
                quantity, quantity_unit, chase_offset, max_chase_offset, query,
            )

        @self.mcp.tool
        def get_spot_trades(symbol: str, limit: int = 500) -> List[Dict]:
            """Spot recent market trades"""
            return t.get_spot_trades(symbol, limit)

        @self.mcp.tool
        def get_spot_book_ticker(symbol: Optional[str] = None) -> Any:
            """Spot best bid/ask price and quantity"""
            return t.get_spot_book_ticker(symbol)

        @self.mcp.tool
        def get_spot_open_order(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
        ) -> Dict[str, Any]:
            """Query a single open spot order"""
            return t.get_spot_open_order(account_id, symbol, order_id, orig_client_order_id)

        @self.mcp.tool
        def place_bracket_order(
            account_id: str,
            symbol: str,
            side: str,
            quantity: float,
            entry_type: str,
            price: Optional[float] = None,
            take_profit_price: Optional[float] = None,
            stop_loss_price: Optional[float] = None,
            position_side: Optional[str] = None,
            working_type: str = "MARK_PRICE",
            price_protect: bool = True,
            time_in_force: str = "GTC",
            reduce_only: bool = False,
            client_strategy_id: Optional[str] = None,
            entry_client_order_id: Optional[str] = None,
        ) -> Any:
            """Place a bracket strategy order: one entry order plus an optional take-profit and an optional stop-loss that are spawned automatically when the entry fills. This is the tool an AI agent should normally use to open a position with attached TP/SL. If you need OCO-only, a trailing-stop leg, a BBO-pegged leg, or custom trigger wiring, use place_strategy_order instead.

HOW IT WORKS
- The entry is sub-order 1 (firstDrivenId "1", firstDrivenOn "FILLED", firstTrigger "PLACE_ORDER"). The exit legs are placed only after the entry fills. TP and SL are NOT live until the entry fills, so do not poll for them before the entry has filled.
- If both take_profit_price and stop_loss_price are given, the strategy is OTOCO with 3 legs (entry, TP, SL). Legs 2 and 3 are one-cancels-the-other: when one exit fills or is cancelled, the other is cancelled automatically. The custom trigger fields secondDrivenId / secondDrivenOn / secondTrigger are intentionally left unset, relying on OTOCO's built-in one-cancels-the-other semantics; if you need different wiring use place_strategy_order.
- If only one of take_profit_price / stop_loss_price is given, the strategy is OTO with 2 legs.
- Exit legs are always the opposite side of the entry (SELL exits for a BUY entry, BUY exits for a SELL entry), use TAKE_PROFIT_MARKET / STOP_MARKET with stopPrice equal to the price you pass, and set closePosition "true". Because closePosition is true there is NO quantity on the exit legs: closePosition=true closes the WHOLE position when triggered (not just the entry quantity). Do not send quantity with closePosition.

ARGUMENTS
Mandatory:
- account_id: configured account id.
- symbol: trading pair, e.g. BTCUSDT (BTC/USDT is also accepted).
- side: "BUY" or "SELL".
- quantity: entry order quantity in the base asset.
- entry_type: "LIMIT" or "MARKET".
- At least one of take_profit_price / stop_loss_price.
Optional:
- price: limit price; required when entry_type is "LIMIT" (must be omitted for MARKET).
- take_profit_price / stop_loss_price: trigger price for the exit legs.
- position_side: "BOTH", "LONG" or "SHORT"; omit in one-way mode.
- working_type: "MARK_PRICE" (default) or "CONTRACT_PRICE" for the exit legs. working_type="MARK_PRICE" together with price_protect=True is the recommended default because it survives wick-through-last-price stops.
- price_protect: bool, default True. When true, a stop/TP leg only triggers if the difference between mark price and last (contract) price is within the symbol's triggerProtect band from exchangeInfo; outside that band the trigger is deferred. price_protect only acts within that band.
- time_in_force: "GTC" (default), "GTX" or "HIDDEN" for LIMIT entries. IOC and FOK are NOT supported and are rejected.
- reduce_only: bool, default False; applied to the entry leg.
- client_strategy_id: optional client-assigned strategy id returned on the order.
- entry_client_order_id: optional clientOrderId for the entry leg.

RATE LIMIT AND RESPONSE
- Weight 50 per call (same for update_strategy_order). Queries (get_strategy_open_order / get_strategy_history_order) cost weight 5. Do not poll in a tight loop given the weight-50 cost.
- An HTTP 200 response is NOT automatically success: read failureCode in the returned JSON. A non-zero failureCode (for example -4142, an exit leg that would trigger immediately) means the strategy was rejected; this tool raises an error with the code and failureReason instead of returning a silent success.

HOW TO VERIFY
- After placing, call get_strategy_open_order with the strategyType returned here plus the strategyId or clientStrategyId returned by the place call."""
            return t.place_bracket_order(
                account_id, symbol, side, quantity, entry_type, price,
                take_profit_price, stop_loss_price, position_side, working_type,
                price_protect, time_in_force, reduce_only, client_strategy_id,
                entry_client_order_id,
            )

        @self.mcp.tool
        def place_strategy_order(
            account_id: str,
            strategy_type: str,
            sub_orders: List[Dict[str, Any]],
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Place a raw strategy order (OTO, OCO or OTOCO) from caller-supplied sub-orders. This is the low-level escape hatch; normally use place_bracket_order for an entry + TP + SL bracket. Use this tool when you need OCO-only, a TRAILING_STOP_MARKET leg (activationPrice / callbackRate), a BBO-pegged leg (pegPriceType with price "0"), or custom first*/second* trigger wiring.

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
            strategy_type: str,
            sub_orders: List[Dict[str, Any]],
        ) -> Any:
            """Update one or more sub-orders of an existing strategy order in place. Returns a list with one result per updated sub-order. This is the ONLY way to change workingType, priceProtect or stopPrice on an existing bracket leg in place: the plain PUT /fapi/v3/order endpoint supports LIMIT orders only and cannot modify those fields.

ARGUMENTS
- account_id: configured account id.
- strategy_id: int, mandatory (the strategy order id to update).
- strategy_type: "OTO", "OCO" or "OTOCO".
- sub_orders: list of dicts to update (max 2 for OTO/OCO, max 3 for OTOCO). Each sub-order MUST include strategySubId, securityType, symbol, side and type. Optional fields: positionSide, quantity, price, stopPrice, timeInForce, workingType, reduceOnly, closePosition, priceProtect, activationPrice, callbackRate. Only include the fields you want to change.

NOTES
- Weight 50 per call. Do not poll in a loop.
- An HTTP 200 response is NOT automatically success: read failureCode per result item. A non-zero failureCode rejects that sub-order update and this tool raises with the code and failureReason.
- Verify with get_strategy_open_order afterwards."""
            return t.update_strategy_order(
                account_id, strategy_id, strategy_type, sub_orders
            )

        @self.mcp.tool
        def get_strategy_open_order(
            account_id: str,
            strategy_type: str,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
        ) -> Any:
            """Query a current open strategy order (a working OTO/OCO/OTOCO bracket). Provide strategy_type plus exactly one of strategy_id or client_strategy_id (mutually exclusive: sending both or neither is rejected). Returns the strategy and its subOrders (status, prices, trigger state). Use this to verify a place or update call using the strategyId / clientStrategyId it returned.

ARGUMENTS
- account_id: configured account id.
- strategy_type: "OTO", "OCO" or "OTOCO", mandatory.
- strategy_id: int or omit; mutually exclusive with client_strategy_id.
- client_strategy_id: string or omit; mutually exclusive with strategy_id.

Weight 5 per call. An HTTP 200 is not the same as a filled order: check each sub-order's status."""
            return t.get_strategy_open_order(
                account_id, strategy_type, strategy_id, client_strategy_id
            )

        @self.mcp.tool
        def get_strategy_history_order(
            account_id: str,
            strategy_type: str,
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

Maximum lookback is 90 days: data older than 90 days cannot be queried. Weight 5 per call."""
            return t.get_strategy_history_order(
                account_id, strategy_type, strategy_id, client_strategy_id,
                start_time, end_time, limit,
            )

        @self.mcp.tool
        def get_server_info() -> Dict[str, Any]:
            """MCP service info, configured account count, tool list"""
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
