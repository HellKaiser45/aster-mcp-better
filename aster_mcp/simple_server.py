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
