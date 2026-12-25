"""
Aster MCP tool implementation (V3 / EIP-712 only)

Wraps Aster FAPI v3 (futures) and Spot v3 calls for registration as MCP tools.
Symbol handling: accepts BTCUSDT or BTC/USDT, normalizes to BTCUSDT internally.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional

from .config import ConfigManager
from .v3_client import AsterClientV3
from .spot_v3_client import AsterSpotClientV3, _spot_base_url

logger = logging.getLogger(__name__)

FUTURES_BASE_URL = "https://fapi.asterdex.com"
SPOT_BASE_URL = "https://sapi.asterdex.com"


def _norm_symbol(symbol: str) -> str:
    return symbol.replace("/", "").upper()


def _migration_error(account_id: str) -> ValueError:
    return ValueError(
        f"Account {account_id} uses the obsolete HMAC format and has no V3 "
        f"credentials. Re-add it with: aster-mcp config --account-id "
        f"{account_id} --auth-type v3"
    )


class AsterMCPTools:
    """Aster MCP tool collection"""

    def __init__(self, config_manager: ConfigManager) -> None:
        self.config_manager = config_manager
        self._client_cache: Dict[str, AsterClientV3] = {}
        self._spot_client_cache: Dict[str, AsterSpotClientV3] = {}

    def _v3_credentials(self, account_id: str) -> Dict[str, Any]:
        acc = self.config_manager.get_account(account_id)
        if (
            acc.get("auth_type", "hmac") != "eip712"
            or not acc.get("user")
            or not acc.get("signer")
            or not acc.get("private_key")
        ):
            raise _migration_error(account_id)
        return acc

    def _get_client(self, account_id: str) -> AsterClientV3:
        """Return the futures V3 client for an account."""
        if account_id not in self._client_cache:
            acc = self._v3_credentials(account_id)
            base_url = acc.get("base_url", FUTURES_BASE_URL)
            self._client_cache[account_id] = AsterClientV3(
                user=acc["user"],
                signer=acc["signer"],
                private_key=acc["private_key"],
                base_url=base_url,
            )
        return self._client_cache[account_id]

    def _get_spot_client(self, account_id: str) -> AsterSpotClientV3:
        """Return the spot V3 client for an account (same credentials as futures)."""
        if account_id not in self._spot_client_cache:
            acc = self._v3_credentials(account_id)
            base = acc.get("base_url", FUTURES_BASE_URL)
            self._spot_client_cache[account_id] = AsterSpotClientV3(
                user=acc["user"],
                signer=acc["signer"],
                private_key=acc["private_key"],
                base_url=_spot_base_url(base),
            )
        return self._spot_client_cache[account_id]

    def clear_cache(self) -> None:
        self._client_cache.clear()
        self._spot_client_cache.clear()

    # ---------- Public market data (no credentials, never signs) ----------
    def _public_futures(self, base_url: str = FUTURES_BASE_URL) -> AsterClientV3:
        return AsterClientV3("", "", "", base_url)

    def _public_spot(self) -> AsterSpotClientV3:
        return AsterSpotClientV3("", "", "", SPOT_BASE_URL)

    def ping(self) -> Dict[str, Any]:
        """No account required; tests connectivity using a configured base_url if present"""
        base = FUTURES_BASE_URL
        accounts = self.config_manager.list_accounts()
        if accounts:
            base = next(iter(accounts.values())).get("base_url", base)
        try:
            return self._public_futures(base).ping()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def get_ticker(self, symbol: str) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._public_futures().get_24hr_ticker(s)

    def get_order_book(self, symbol: str, limit: int = 100) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._public_futures().get_order_book(s, limit=limit)

    def get_klines(
        self,
        symbol: str,
        interval: str = "1h",
        since: Optional[int] = None,
        limit: int = 100,
    ) -> List[List]:
        s = _norm_symbol(symbol)
        return self._public_futures().get_klines(s, interval, start_time=since, limit=limit)

    def get_funding_rate(self, symbol: Optional[str] = None) -> Any:
        s = _norm_symbol(symbol) if symbol else None
        return self._public_futures().get_premium_index(s)

    def get_exchange_info(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        s = _norm_symbol(symbol) if symbol else None
        return self._public_futures().get_exchange_info(s)

    def get_funding_info(self, symbol: Optional[str] = None) -> Any:
        """Query funding rate configuration (no account_id required)"""
        s = _norm_symbol(symbol) if symbol else None
        return self._public_futures().get_funding_info(s)

    def get_book_ticker(self, symbol: Optional[str] = None) -> Any:
        """Futures best bid/ask (no account_id required)"""
        s = _norm_symbol(symbol) if symbol else None
        return self._public_futures().get_book_ticker(s)

    # ---------- Account and positions ----------
    def get_balance(self, account_id: str) -> Dict[str, Any]:
        return self._get_client(account_id).get_account_balance()

    def get_positions(self, account_id: str, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        data = self._get_client(account_id).get_position_risk(_norm_symbol(symbol) if symbol else None)
        if isinstance(data, list):
            return data
        return [data] if data else []

    def get_account_info(self, account_id: str) -> Dict[str, Any]:
        return self._get_client(account_id).get_account_info()

    def get_account_v4(self, account_id: str) -> Dict[str, Any]:
        """Account information V4 (more complete, includes assets and positions)"""
        return self._get_client(account_id).get_account_v4()

    def get_income(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        income_type: Optional[str] = None,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> Any:
        """Get the account income / PnL flow"""
        s = _norm_symbol(symbol) if symbol else None
        return self._get_client(account_id).get_income(
            symbol=s,
            income_type=income_type,
            limit=limit,
            start_time=start_time,
            end_time=end_time,
        )

    def get_commission_rate(self, account_id: str, symbol: str) -> Dict[str, Any]:
        """Futures user commission rate"""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).get_commission_rate(s)

    def get_leverage_bracket(
        self,
        account_id: str,
        symbol: Optional[str] = None,
    ) -> Any:
        """Leverage bracket"""
        s = _norm_symbol(symbol) if symbol else None
        return self._get_client(account_id).get_leverage_bracket(s)

    # ---------- Order settings ----------
    def get_position_side_dual(self, account_id: str) -> Any:
        """Query whether hedge mode (dual side position) is enabled"""
        return self._get_client(account_id).get_position_side_dual()

    def set_position_side_dual(self, account_id: str, dual_side_position: bool) -> Any:
        """Enable (True) or disable (False) hedge mode"""
        return self._get_client(account_id).set_position_side_dual(dual_side_position)

    def set_stp_mode(
        self,
        account_id: str,
        stp_mode: str,
        symbol: Optional[str] = None,
    ) -> Any:
        """Set the self-trade prevention mode"""
        s = _norm_symbol(symbol) if symbol else None
        return self._get_client(account_id).set_stp_mode(symbol=s, stp_mode=stp_mode)

    def get_stp_mode(self, account_id: str) -> Any:
        """Query the self-trade prevention mode"""
        return self._get_client(account_id).get_stp_mode()

    # ---------- Orders ----------
    def create_order(
        self,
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
        """Place a futures order. new_client_order_id: max ~36 chars, must be unique."""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).create_order(
            symbol=s,
            side=side.upper(),
            order_type=order_type.upper(),
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only,
            close_position=close_position,
            working_type=working_type,
            price_protect=price_protect,
            position_side=position_side,
            activation_price=activation_price,
            callback_rate=callback_rate,
            new_client_order_id=new_client_order_id,
        )

    def cancel_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._get_client(account_id).cancel_order(s, order_id=order_id, orig_client_order_id=orig_client_order_id)

    def cancel_all_orders(self, account_id: str, symbol: str) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._get_client(account_id).cancel_all_orders(s)

    def get_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._get_client(account_id).get_order(s, order_id=order_id, orig_client_order_id=orig_client_order_id)

    def get_open_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Query a single open order"""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).get_open_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id
        )

    def get_open_orders(self, account_id: str, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        data = self._get_client(account_id).get_open_orders(_norm_symbol(symbol) if symbol else None)
        return data if isinstance(data, list) else [data]

    def get_all_orders(
        self,
        account_id: str,
        symbol: str,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        s = _norm_symbol(symbol)
        data = self._get_client(account_id).get_all_orders(s, limit=limit, start_time=start_time, end_time=end_time)
        return data if isinstance(data, list) else [data]

    def get_my_trades(
        self,
        account_id: str,
        symbol: str,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        s = _norm_symbol(symbol)
        data = self._get_client(account_id).get_user_trades(s, limit=limit, start_time=start_time, end_time=end_time)
        return data if isinstance(data, list) else [data]

    # ---------- Batch orders ----------
    def place_batch_orders(self, account_id: str, orders: List[Dict[str, Any]]) -> Any:
        """Place multiple futures orders in one request"""
        norm = [
            {**o, "symbol": _norm_symbol(o["symbol"])} if "symbol" in o else o
            for o in orders
        ]
        return self._get_client(account_id).place_batch_orders(norm)

    def modify_batch_orders(self, account_id: str, orders: List[Dict[str, Any]]) -> Any:
        """Modify multiple futures orders in one request"""
        norm = [
            {**o, "symbol": _norm_symbol(o["symbol"])} if "symbol" in o else o
            for o in orders
        ]
        return self._get_client(account_id).modify_batch_orders(norm)

    def cancel_batch_orders(
        self,
        account_id: str,
        symbol: str,
        order_id_list: Optional[List[int]] = None,
        orig_client_order_id_list: Optional[List[str]] = None,
    ) -> Any:
        """Cancel multiple futures orders in one request"""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).cancel_batch_orders(
            s,
            order_id_list=order_id_list,
            orig_client_order_id_list=orig_client_order_id_list,
        )

    def countdown_cancel_all(
        self,
        account_id: str,
        symbol: str,
        countdown_time: int,
    ) -> Any:
        """Schedule cancellation of all open orders for a symbol after countdown_time ms"""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).countdown_cancel_all(s, countdown_time)

    # ---------- Chase orders ----------
    def place_chase_order(
        self,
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
        s = _norm_symbol(symbol)
        return self._get_client(account_id).place_chase_order(
            symbol=s,
            side=side.upper(),
            quantity=quantity,
            quantity_unit=quantity_unit,
            position_side=position_side,
            reduce_only=reduce_only,
            chase_offset=chase_offset,
            chase_offset_type=chase_offset_type,
            max_chase_offset=max_chase_offset,
            max_chase_offset_type=max_chase_offset_type,
            time_in_force=time_in_force,
            client_strategy_id=client_strategy_id,
        )

    def update_chase_order(
        self,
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
        s = _norm_symbol(symbol)
        return self._get_client(account_id).update_chase_order(
            symbol=s,
            strategy_id=strategy_id,
            client_strategy_id=client_strategy_id,
            quantity=quantity,
            quantity_unit=quantity_unit,
            chase_offset=chase_offset,
            max_chase_offset=max_chase_offset,
            query=query,
        )

    # ---------- Leverage and transfer ----------
    def set_leverage(self, account_id: str, symbol: str, leverage: int) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._get_client(account_id).change_leverage(s, leverage)

    def set_margin_mode(self, account_id: str, symbol: str, margin_mode: str) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        return self._get_client(account_id).change_margin_type(s, margin_mode)

    def transfer_funds(
        self,
        account_id: str,
        asset: str,
        amount: float,
        transfer_type: int,
    ) -> Dict[str, Any]:
        """transfer_type: 1=spot->futures, 2=futures->spot. V3 accounts map this automatically via kindType"""
        client = self._get_client(account_id)
        kind = "SPOT_FUTURE" if transfer_type == 1 else "FUTURE_SPOT"
        return client.asset_transfer(asset, amount, kind, str(uuid.uuid4()))

    # ---------- Spot ----------
    def get_spot_account(self, account_id: str) -> Dict[str, Any]:
        """Spot account information (includes balances: free/locked)"""
        return self._get_spot_client(account_id).get_account()

    def get_spot_ticker(self, symbol: str) -> Dict[str, Any]:
        """Spot 24h ticker (no account_id required)"""
        s = _norm_symbol(symbol)
        return self._public_spot().get_24hr_ticker(s)

    def get_spot_price(self, symbol: Optional[str] = None) -> Any:
        """Spot latest price (no account_id required)"""
        s = _norm_symbol(symbol) if symbol else None
        return self._public_spot().get_symbol_price(s)

    def get_spot_order_book(self, symbol: str, limit: int = 100) -> Dict[str, Any]:
        """Spot order book (no account_id required)"""
        s = _norm_symbol(symbol)
        return self._public_spot().get_order_book(s, limit=limit)

    def get_spot_klines(
        self,
        symbol: str,
        interval: str = "1h",
        since: Optional[int] = None,
        limit: int = 100,
    ) -> List[List]:
        """Spot klines (no account_id required)"""
        s = _norm_symbol(symbol)
        return self._public_spot().get_klines(s, interval, start_time=since, limit=limit)

    def get_spot_exchange_info(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Spot trading rules (no account_id required)"""
        s = _norm_symbol(symbol) if symbol else None
        return self._public_spot().get_exchange_info(s)

    def get_spot_trades(self, symbol: str, limit: int = 500) -> List[Dict]:
        """Spot recent market trades (no account_id required)"""
        s = _norm_symbol(symbol)
        return self._public_spot().get_trades(s, limit=limit)

    def get_spot_book_ticker(self, symbol: Optional[str] = None) -> Any:
        """Spot best bid/ask (no account_id required)"""
        s = _norm_symbol(symbol) if symbol else None
        return self._public_spot().get_book_ticker(s)

    def create_spot_order(
        self,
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
        """Place a spot order. MARKET buys may use quoteOrderQty; otherwise use quantity"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).create_order(
            symbol=s,
            side=side.upper(),
            order_type=order_type.upper(),
            quantity=quantity,
            quote_order_qty=quote_order_qty,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            new_client_order_id=new_client_order_id,
            self_trading_protection_mode=self_trading_protection_mode,
        )

    def cancel_spot_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cancel a spot order"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).cancel_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id
        )

    def cancel_spot_all_orders(self, account_id: str, symbol: str) -> Dict[str, Any]:
        """Cancel all open spot orders for a symbol"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).cancel_all_orders(s)

    def get_spot_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Query a single spot order"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).get_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id
        )

    def get_spot_open_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Query a single open spot order"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).get_open_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id
        )

    def get_spot_open_orders(
        self,
        account_id: str,
        symbol: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Spot open orders"""
        s = _norm_symbol(symbol) if symbol else None
        data = self._get_spot_client(account_id).get_open_orders(s)
        return data if isinstance(data, list) else [data]

    def get_spot_all_orders(
        self,
        account_id: str,
        symbol: str,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Spot order history"""
        s = _norm_symbol(symbol)
        data = self._get_spot_client(account_id).get_all_orders(
            s, limit=limit, start_time=start_time, end_time=end_time
        )
        return data if isinstance(data, list) else [data]

    def get_spot_my_trades(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Spot trade history"""
        s = _norm_symbol(symbol) if symbol else None
        data = self._get_spot_client(account_id).get_user_trades(
            s, limit=limit, start_time=start_time, end_time=end_time
        )
        return data if isinstance(data, list) else [data]

    def get_spot_transaction_history(
        self,
        account_id: str,
        asset: Optional[str] = None,
        type: Optional[str] = None,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> Any:
        """Spot transaction history. type: TRADE_TARGET, TRANSFER_SPOT_TO_FUTURE, etc."""
        return self._get_spot_client(account_id).get_transaction_history(
            asset=asset,
            type=type,
            limit=limit,
            start_time=start_time,
            end_time=end_time,
        )

    def get_spot_commission_rate(self, account_id: str, symbol: str) -> Dict[str, Any]:
        """Spot commission rate for a symbol"""
        s = _norm_symbol(symbol)
        return self._get_spot_client(account_id).get_commission_rate(s)

    def transfer_spot_futures(
        self,
        account_id: str,
        asset: str,
        amount: float,
        kind_type: str,
        client_tran_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Transfer between spot and futures accounts. kindType: SPOT_FUTURE (spot->futures), FUTURE_SPOT (futures->spot)"""
        tid = client_tran_id or str(uuid.uuid4())
        return self._get_spot_client(account_id).asset_transfer(
            asset, amount, kind_type, tid
        )
