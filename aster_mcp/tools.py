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


_STRATEGY_TYPES = ("OTO", "OCO", "OTOCO")


def _validate_strategy_type(strategy_type: str) -> str:
    st = strategy_type.upper()
    if st not in _STRATEGY_TYPES:
        raise ValueError(
            f"strategy_type must be one of {', '.join(_STRATEGY_TYPES)}; "
            f"got {strategy_type!r}"
        )
    return st


def _require_single_strategy_selector(
    strategy_id: Optional[int], client_strategy_id: Optional[str]
) -> None:
    has_id = strategy_id is not None
    has_client = bool(client_strategy_id)
    if has_id and has_client:
        raise ValueError(
            "Provide exactly one of strategy_id or client_strategy_id, not both"
        )
    if not has_id and not has_client:
        raise ValueError(
            "Provide exactly one of strategy_id or client_strategy_id"
        )


def _check_strategy_failure(response: Any, action: str) -> None:
    """Raise when a strategy-order response carries a non-zero failureCode.

    placeStrategyOrder/updateStrategyOrder can return HTTP 200 with a non-zero
    failureCode in the body, so the parsed JSON must be inspected rather than
    relying on the HTTP status.
    """
    items = response if isinstance(response, list) else [response]
    for item in items:
        if not isinstance(item, dict):
            continue
        code = item.get("failureCode")
        if code is None or code == "":
            continue
        try:
            code_int: Optional[int] = int(code)
        except (TypeError, ValueError):
            code_int = None
        if code_int == 0:
            continue
        reason = item.get("failureReason") or item.get("msg") or ""
        suffix = f" failureReason={reason}" if reason else ""
        raise RuntimeError(
            f"Strategy order {action} failed: failureCode={code}{suffix}"
        )


class AsterMCPTools:
    """Aster MCP tool collection"""

    def __init__(self, config_manager: ConfigManager) -> None:
        self.config_manager = config_manager
        self._client_cache: Dict[str, AsterClientV3] = {}
        self._spot_client_cache: Dict[str, AsterSpotClientV3] = {}
        self._public_futures_cache: Dict[str, AsterClientV3] = {}
        self._public_spot_cache: Dict[str, AsterSpotClientV3] = {}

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

    def _maybe_reload_config(self) -> None:
        reload = getattr(self.config_manager, "reload_if_changed", None)
        if reload is not None and reload():
            self.clear_cache()

    def _get_client(self, account_id: str) -> AsterClientV3:
        """Return the futures V3 client for an account."""
        self._maybe_reload_config()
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
        self._maybe_reload_config()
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
        self._public_futures_cache.clear()
        self._public_spot_cache.clear()

    # ---------- Public market data (no credentials, never signs) ----------
    def _public_futures(self, base_url: str = FUTURES_BASE_URL) -> AsterClientV3:
        client = self._public_futures_cache.get(base_url)
        if client is None:
            client = AsterClientV3("", "", "", base_url)
            self._public_futures_cache[base_url] = client
        return client

    def _public_spot(self, base_url: str = SPOT_BASE_URL) -> AsterSpotClientV3:
        client = self._public_spot_cache.get(base_url)
        if client is None:
            client = AsterSpotClientV3("", "", "", base_url)
            self._public_spot_cache[base_url] = client
        return client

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

    def get_premium_index(self, symbol: Optional[str] = None) -> Any:
        s = _norm_symbol(symbol) if symbol else None
        return self._public_futures().get_premium_index(s)

    def get_funding_rate_history(
        self,
        symbol: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 100,
    ) -> Any:
        s = _norm_symbol(symbol) if symbol else None
        lim = max(1, min(1000, int(limit)))
        return self._public_futures().get_funding_rate(
            symbol=s,
            start_time=start_time,
            end_time=end_time,
            limit=lim,
        )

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
        return self._get_client(account_id).get_leverage_brackets(s)

    # ---------- Order settings ----------
    def get_position_side_dual(self, account_id: str) -> Any:
        """Query whether hedge mode (dual side position) is enabled"""
        return self._get_client(account_id).get_position_side_dual()

    def set_position_side_dual(self, account_id: str, dual_side_position: bool) -> Any:
        """Enable (True) or disable (False) hedge mode"""
        return self._get_client(account_id).set_position_side_dual(dual_side_position)

    def set_stp_mode(self, account_id: str, stp_mode: str) -> Any:
        """Set the account-wide self-trade prevention mode"""
        return self._get_client(account_id).set_stp_mode(stp_mode=stp_mode)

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

    # ---------- Strategy (bracket) orders ----------
    def place_bracket_order(
        self,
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
        """Place a bracket strategy order (entry + optional TP + optional SL)."""
        s = _norm_symbol(symbol)
        side_u = side.upper()
        if side_u not in ("BUY", "SELL"):
            raise ValueError(f"side must be BUY or SELL; got {side!r}")
        entry_u = entry_type.upper()
        if entry_u not in ("LIMIT", "MARKET"):
            raise ValueError(
                f"entry_type must be LIMIT or MARKET; got {entry_type!r}"
            )
        if take_profit_price is None and stop_loss_price is None:
            raise ValueError(
                "At least one of take_profit_price or stop_loss_price is "
                "required for a bracket order"
            )
        if entry_u == "LIMIT":
            if price is None:
                raise ValueError("price is required when entry_type is LIMIT")
            tif = time_in_force.upper()
            if tif in ("IOC", "FOK"):
                raise ValueError(
                    "time_in_force IOC and FOK are not supported for strategy "
                    "orders; use GTC, GTX or HIDDEN"
                )
            if tif not in ("GTC", "GTX", "HIDDEN"):
                raise ValueError(
                    f"time_in_force must be GTC, GTX or HIDDEN; got {time_in_force!r}"
                )
        wt = working_type.upper()
        if wt not in ("MARK_PRICE", "CONTRACT_PRICE"):
            raise ValueError(
                f"working_type must be MARK_PRICE or CONTRACT_PRICE; got {working_type!r}"
            )

        security_type = "USDT_FUTURES"
        exit_side = "SELL" if side_u == "BUY" else "BUY"

        entry_leg: Dict[str, Any] = {
            "strategySubId": "1",
            "securityType": security_type,
            "symbol": s,
            "side": side_u,
            "type": entry_u,
            "quantity": str(quantity),
            "firstDrivenId": "1",
            "firstDrivenOn": "FILLED",
            "firstTrigger": "PLACE_ORDER",
        }
        if position_side:
            entry_leg["positionSide"] = position_side.upper()
        if entry_u == "LIMIT":
            entry_leg["price"] = str(price)
            entry_leg["timeInForce"] = time_in_force.upper()
        if reduce_only:
            entry_leg["reduceOnly"] = "true"
        if entry_client_order_id:
            entry_leg["clientOrderId"] = entry_client_order_id

        legs: List[Dict[str, Any]] = [entry_leg]
        next_id = 2

        def _exit_leg(leg_type: str, trigger_price: float) -> Dict[str, Any]:
            leg: Dict[str, Any] = {
                "strategySubId": str(next_id),
                "securityType": security_type,
                "symbol": s,
                "side": exit_side,
                "type": leg_type,
                "stopPrice": str(trigger_price),
                "closePosition": "true",
                "workingType": wt,
                "priceProtect": "true" if price_protect else "false",
            }
            if position_side:
                leg["positionSide"] = position_side.upper()
            return leg

        if take_profit_price is not None:
            legs.append(_exit_leg("TAKE_PROFIT_MARKET", take_profit_price))
            next_id += 1
        if stop_loss_price is not None:
            legs.append(_exit_leg("STOP_MARKET", stop_loss_price))
            next_id += 1

        both = take_profit_price is not None and stop_loss_price is not None
        if both:
            legs[1]["secondDrivenId"] = legs[2]["strategySubId"]
            legs[1]["secondDrivenOn"] = "FILLED"
            legs[1]["secondTrigger"] = "CANCEL_ORDER"
            legs[2]["secondDrivenId"] = legs[1]["strategySubId"]
            legs[2]["secondDrivenOn"] = "FILLED"
            legs[2]["secondTrigger"] = "CANCEL_ORDER"
        strategy_type = "OTOCO" if both else "OTO"
        response = self._get_client(account_id).place_strategy_order(
            strategy_type=strategy_type,
            sub_orders=legs,
            client_strategy_id=client_strategy_id,
        )
        _check_strategy_failure(response, "place")
        return response

    def place_strategy_order(
        self,
        account_id: str,
        strategy_type: str,
        sub_orders: List[Dict[str, Any]],
        client_strategy_id: Optional[str] = None,
    ) -> Any:
        """Place a raw strategy order (OTO/OCO/OTOCO) from caller-supplied legs."""
        st = _validate_strategy_type(strategy_type)
        if not isinstance(sub_orders, list) or not sub_orders:
            raise ValueError("sub_orders must be a non-empty list of order dicts")
        expected = {"OTO": 2, "OCO": 2, "OTOCO": 3}[st]
        if len(sub_orders) != expected:
            raise ValueError(
                f"strategy_type {st} requires exactly {expected} sub_orders; "
                f"got {len(sub_orders)}"
            )
        required = ("securityType", "symbol", "side", "type", "strategySubId")
        for idx, order in enumerate(sub_orders):
            if not isinstance(order, dict):
                raise ValueError(f"sub_orders[{idx}] must be a dict")
            missing = [f for f in required if not order.get(f)]
            if missing:
                raise ValueError(
                    f"sub_orders[{idx}] is missing mandatory field(s): "
                    f"{', '.join(missing)}"
                )
            expected_sub_id = str(idx + 1)
            if str(order.get("strategySubId")) != expected_sub_id:
                raise ValueError(
                    f"sub_orders[{idx}].strategySubId must be {expected_sub_id!r} "
                    f"(sequential, matching array position); "
                    f"got {order.get('strategySubId')!r}"
                )
        response = self._get_client(account_id).place_strategy_order(
            strategy_type=st,
            sub_orders=sub_orders,
            client_strategy_id=client_strategy_id,
        )
        _check_strategy_failure(response, "place")
        return response

    def update_strategy_order(
        self,
        account_id: str,
        strategy_id: int,
        strategy_type: str,
        sub_orders: List[Dict[str, Any]],
    ) -> Any:
        """Update one or more sub-orders of an existing strategy order."""
        st = _validate_strategy_type(strategy_type)
        if strategy_id is None:
            raise ValueError("strategy_id is mandatory for update_strategy_order")
        if not isinstance(sub_orders, list) or not sub_orders:
            raise ValueError("sub_orders must be a non-empty list of order dicts")
        max_items = 3 if st == "OTOCO" else 2
        if len(sub_orders) > max_items:
            raise ValueError(
                f"strategy_type {st} accepts at most {max_items} sub_orders; "
                f"got {len(sub_orders)}"
            )
        required = ("strategySubId", "securityType", "symbol", "side", "type")
        for idx, order in enumerate(sub_orders):
            if not isinstance(order, dict):
                raise ValueError(f"sub_orders[{idx}] must be a dict")
            missing = [f for f in required if not order.get(f)]
            if missing:
                raise ValueError(
                    f"sub_orders[{idx}] is missing mandatory field(s): "
                    f"{', '.join(missing)}"
                )
        response = self._get_client(account_id).update_strategy_order(
            strategy_id=strategy_id,
            strategy_type=st,
            sub_orders=sub_orders,
        )
        _check_strategy_failure(response, "update")
        return response

    def get_strategy_open_order(
        self,
        account_id: str,
        strategy_type: str,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
    ) -> Any:
        """Query a current open strategy order by strategyId or clientStrategyId."""
        st = _validate_strategy_type(strategy_type)
        _require_single_strategy_selector(strategy_id, client_strategy_id)
        return self._get_client(account_id).get_strategy_open_order(
            strategy_type=st,
            strategy_id=strategy_id,
            client_strategy_id=client_strategy_id,
        )

    def get_strategy_history_order(
        self,
        account_id: str,
        strategy_type: str,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> Any:
        """Query historical strategy orders (90-day maximum lookback)."""
        st = _validate_strategy_type(strategy_type)
        _require_single_strategy_selector(strategy_id, client_strategy_id)
        if limit > 1000:
            raise ValueError("limit must be <= 1000 for get_strategy_history_order")
        return self._get_client(account_id).get_strategy_history_order(
            strategy_type=st,
            strategy_id=strategy_id,
            client_strategy_id=client_strategy_id,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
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

    # ---------- Tier-1 trading control + risk tools ----------
    def noop(self, account_id: str, nonce: Optional[int] = None) -> Any:
        """Cancel queued on-chain transactions with a matching nonce."""
        return self._get_client(account_id).noop(nonce=nonce)

    def get_multi_assets_mode(self, account_id: str) -> Any:
        """Query the account-wide Multi-Assets Mode setting."""
        return self._get_client(account_id).get_multi_assets_mode()

    def set_multi_assets_mode(self, account_id: str, enabled: bool) -> Any:
        """Enable (True) or disable (False) Multi-Assets Mode account-wide."""
        return self._get_client(account_id).set_multi_assets_mode(enabled)

    def asset_exchange(self, account_id: str) -> Any:
        """Run an auto asset exchange (threshold 0); Multi-Assets Mode only."""
        return self._get_client(account_id).asset_exchange()

    def modify_position_margin(
        self,
        account_id: str,
        symbol: str,
        amount: float,
        type: int = 1,
        position_side: Optional[str] = None,
        client_tran_id: Optional[str] = None,
    ) -> Any:
        """Add (type 1) or reduce (type 2) isolated position margin."""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).modify_position_margin(
            s,
            amount,
            type=type,
            position_side=position_side,
            client_tran_id=client_tran_id,
        )

    def get_position_margin_history(
        self,
        account_id: str,
        symbol: str,
        type: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> Any:
        """Query the isolated position margin modification history."""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).get_position_margin_history(
            s,
            type=type,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
        )

    def modify_order(
        self,
        account_id: str,
        symbol: str,
        quantity: float,
        price: float,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        side: Optional[str] = None,
    ) -> Any:
        """Amend an open LIMIT order's quantity and price in place."""
        s = _norm_symbol(symbol)
        return self._get_client(account_id).modify_order(
            s,
            quantity,
            price,
            order_id=order_id,
            orig_client_order_id=orig_client_order_id,
            side=side,
        )

    def get_adl_quantile(self, account_id: str, symbol: Optional[str] = None) -> Any:
        """Query the auto-deleveraging quantile (0..4) per position."""
        s = _norm_symbol(symbol) if symbol else None
        return self._get_client(account_id).get_adl_quantile(s)

    def get_force_orders(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        auto_close_type: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 50,
    ) -> Any:
        """Query liquidation / ADL (force) orders."""
        s = _norm_symbol(symbol) if symbol else None
        return self._get_client(account_id).get_force_orders(
            symbol=s,
            auto_close_type=auto_close_type,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
        )

    def get_remaining_openable_notional(self, symbol: str, leverage: int) -> Any:
        """Public endpoint: symbol-level remaining openable notional for a leverage."""
        s = _norm_symbol(symbol)
        return self._public_futures().get_remaining_openable_notional(s, leverage)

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
