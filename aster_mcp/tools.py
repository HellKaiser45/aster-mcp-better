"""
Aster MCP tool implementation (V3 / EIP-712 only)

Wraps Aster FAPI v3 (futures) and Spot v3 calls for registration as MCP tools.
Symbol handling: accepts BTCUSDT or BTC/USDT, normalizes to BTCUSDT internally.
"""

import json
import logging
import uuid
from typing import Any, Dict, List, Optional

import requests

from .config import ConfigManager
from .journal import OrderJournal
from .order_rules import (
    FUTURES_ORDER_TYPES,
    SECURITY_TYPE,
    OrderSpecError,
    normalize_strategy_legs,
    validate_chase_offset_type,
    validate_max_chase_offset_type,
    validate_strategy_order,
    validate_strategy_update_leg,
    wire_strategy_triggers,
)
from .preflight import (
    ExchangeInfoCache,
    check_order,
    format_violations,
)
from .v3_client import AsterClientV3, build_create_order_params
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


def _validate_tp_sl_prices(
    side_u: str,
    entry_u: str,
    price: Optional[float],
    stop_price: Optional[float],
    take_profit_price: Optional[float],
    stop_loss_price: Optional[float],
) -> None:
    """Reject TP/SL prices on the wrong side of an unambiguous entry price.

    Never clamps or adjusts: the caller must re-send a legal price.
    """
    ref: Optional[float] = None
    if price is not None:
        ref = price
    elif stop_price is not None and entry_u in (
        "STOP",
        "STOP_MARKET",
        "TAKE_PROFIT",
        "TAKE_PROFIT_MARKET",
    ):
        ref = stop_price
    if ref is None:
        return
    if side_u == "BUY":
        if take_profit_price is not None and take_profit_price <= ref:
            raise ValueError(
                f"take_profit_price {take_profit_price} must be above the "
                f"entry price {ref} for a BUY (long) entry; it is on or "
                f"below entry. Send a price strictly above {ref}."
            )
        if stop_loss_price is not None and stop_loss_price >= ref:
            raise ValueError(
                f"stop_loss_price {stop_loss_price} must be below the "
                f"entry price {ref} for a BUY (long) entry; it is on or "
                f"above entry. Send a price strictly below {ref}."
            )
    else:
        if take_profit_price is not None and take_profit_price >= ref:
            raise ValueError(
                f"take_profit_price {take_profit_price} must be below the "
                f"entry price {ref} for a SELL (short) entry; it is on or "
                f"above entry. Send a price strictly below {ref}."
            )
        if stop_loss_price is not None and stop_loss_price <= ref:
            raise ValueError(
                f"stop_loss_price {stop_loss_price} must be above the "
                f"entry price {ref} for a SELL (short) entry; it is on or "
                f"below entry. Send a price strictly above {ref}."
            )


def _build_bracket_legs(
    *,
    symbol: str,
    side: str,
    entry_type: str,
    quantity: Optional[float],
    price: Optional[float],
    stop_price: Optional[float],
    time_in_force: str,
    reduce_only: bool,
    position_side: Optional[str],
    working_type: Optional[str],
    price_protect: bool,
    activation_price: Optional[float],
    callback_rate: Optional[float],
    peg_price_type: Optional[str],
    new_client_order_id: Optional[str],
    take_profit_price: Optional[float],
    stop_loss_price: Optional[float],
    exit_quantity: Optional[float],
    security_type: str,
):
    """Assemble the OTO/OTOCO entry + exit legs for create_order.

    Trigger wiring is filled later by ``wire_strategy_triggers`` so every leg
    carries both driven ids the live API requires.
    """
    if price_protect:
        raise ValueError(
            "price_protect=true cannot be set on a bracket exit leg: the "
            "placeStrategyOrder endpoint rejects priceProtect on subOrderList "
            "legs (any value, including false/true/'true', returns -1102). "
            "To get price protection, place a standalone "
            "STOP_MARKET/TAKE_PROFIT_MARKET order with price_protect=true "
            "instead."
        )
    side_u = side.upper()
    entry_u = entry_type.upper()
    exit_side = "SELL" if side_u == "BUY" else "BUY"
    wt = (working_type or "MARK_PRICE").upper()

    entry_leg: Dict[str, Any] = {
        "strategySubId": "1",
        "securityType": security_type,
        "symbol": symbol,
        "side": side_u,
        "type": entry_u,
        "quantity": str(quantity),
    }
    if position_side:
        entry_leg["positionSide"] = position_side.upper()
    if entry_u != "MARKET":
        entry_leg["timeInForce"] = (time_in_force or "GTC").upper()
    if working_type and entry_u in (
        "STOP",
        "STOP_MARKET",
        "TAKE_PROFIT",
        "TAKE_PROFIT_MARKET",
    ):
        entry_leg["workingType"] = working_type.upper()
    if price is not None:
        entry_leg["price"] = str(price)
    if stop_price is not None:
        entry_leg["stopPrice"] = str(stop_price)
    if callback_rate is not None:
        entry_leg["callbackRate"] = str(callback_rate)
    if activation_price is not None:
        entry_leg["activationPrice"] = str(activation_price)
    if peg_price_type:
        entry_leg["pegPriceType"] = peg_price_type
    if reduce_only:
        entry_leg["reduceOnly"] = True
    if new_client_order_id:
        entry_leg["clientOrderId"] = new_client_order_id

    legs: List[Dict[str, Any]] = [entry_leg]
    next_id = 2

    def _exit_leg(leg_type: str, trigger_price: float) -> Dict[str, Any]:
        leg: Dict[str, Any] = {
            "strategySubId": str(next_id),
            "securityType": security_type,
            "symbol": symbol,
            "side": exit_side,
            "type": leg_type,
            "stopPrice": str(trigger_price),
            "workingType": wt,
        }
        if exit_quantity is None:
            leg["closePosition"] = True
        else:
            leg["quantity"] = str(exit_quantity)
            leg["reduceOnly"] = True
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
    strategy_type = "OTOCO" if both else "OTO"
    return strategy_type, legs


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


_TERMINAL_LEG_STATUSES = {
    "FILLED",
    "CANCELED",
    "CANCELLED",
    "EXPIRED",
    "REJECTED",
}
_EXIT_LIKE_TYPES = {"STOP", "STOP_MARKET", "TAKE_PROFIT", "TAKE_PROFIT_MARKET"}


def _first_dict(response: Any) -> Dict[str, Any]:
    if isinstance(response, dict):
        return response
    if isinstance(response, list):
        for item in response:
            if isinstance(item, dict):
                return item
    return {}


def _leg_active(leg: Optional[Dict[str, Any]]) -> bool:
    if not leg:
        return False
    status = str(leg.get("status") or "").upper()
    return status not in _TERMINAL_LEG_STATUSES


_STRATEGY_TERMINAL_STATUSES = {
    "EXPIRED",
    "CANCELED",
    "CANCELLED",
    "FILLED",
    "CLOSED",
    "COMPLETED",
    "FINISHED",
    "REJECTED",
}
_STRATEGY_ABSENT_TOKENS = (
    "does not exist",
    "not exist",
    "not found",
    "no such",
    "already closed",
    "is closed",
    "expired",
    "canceled",
    "cancelled",
)


def _cancel_matches(record: Dict[str, Any], cancel: Dict[str, Any]) -> bool:
    """True when a journal cancel record refers to the same strategy."""
    if cancel.get("kind") != "cancel":
        return False
    sid = record.get("strategy_id")
    csid = record.get("client_strategy_id")
    c_sid = cancel.get("strategy_id")
    c_csid = cancel.get("client_strategy_id")
    if sid is not None and c_sid is not None:
        return sid == c_sid
    if csid and c_csid:
        return csid == c_csid
    return False


def _is_absent_error(msg: str) -> bool:
    m = str(msg or "").lower()
    return any(tok in m for tok in _STRATEGY_ABSENT_TOKENS)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ("true", "1", "yes")


def _num_or_raw(value: Any) -> Any:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _strategy_record_from_legs(
    account_id: str,
    strategy_type: str,
    sub_orders: List[Dict[str, Any]],
    client_strategy_id: Optional[str],
    response: Any,
) -> Dict[str, Any]:
    resp = _first_dict(response)
    entry_leg: Dict[str, Any] = {}
    exit_legs: List[Dict[str, Any]] = []
    for leg in sub_orders:
        if not isinstance(leg, dict):
            continue
        if str(leg.get("strategySubId") or "") == "1" and not entry_leg:
            entry_leg = leg
        else:
            exit_legs.append(leg)
    tp_price = None
    sl_price = None
    exit_quantity = None
    for leg in exit_legs:
        leg_type = str(leg.get("type") or "").upper()
        if leg_type.startswith("TAKE_PROFIT") and tp_price is None:
            tp_price = _num_or_raw(leg.get("stopPrice"))
        elif leg_type.startswith("STOP") and sl_price is None:
            sl_price = _num_or_raw(leg.get("stopPrice"))
        if exit_quantity is None and leg.get("quantity") is not None:
            exit_quantity = _num_or_raw(leg.get("quantity"))
    return {
        "account_id": account_id,
        "symbol": _norm_symbol(str(entry_leg.get("symbol") or "")),
        "kind": "strategy_entry",
        "side": str(entry_leg.get("side") or "").upper() or None,
        "order_type": str(entry_leg.get("type") or "").upper() or None,
        "quantity": _num_or_raw(entry_leg.get("quantity")),
        "price": _num_or_raw(entry_leg.get("price")),
        "stop_price": _num_or_raw(entry_leg.get("stopPrice")),
        "take_profit_price": tp_price,
        "stop_loss_price": sl_price,
        "exit_quantity": exit_quantity,
        "reduce_only": _truthy(entry_leg.get("reduceOnly")),
        "close_position": _truthy(entry_leg.get("closePosition")),
        "time_in_force": entry_leg.get("timeInForce"),
        "working_type": entry_leg.get("workingType"),
        "position_side": entry_leg.get("positionSide"),
        "security_type": entry_leg.get("securityType"),
        "strategy_type": strategy_type.upper(),
        "strategy_id": resp.get("strategyId"),
        "client_strategy_id": resp.get("clientStrategyId") or client_strategy_id,
        "client_order_id": entry_leg.get("clientOrderId"),
        "order_id": resp.get("orderId"),
        "status": resp.get("strategyStatus") or resp.get("status"),
    }


def _classify_leg_role(leg: Dict[str, Any]) -> Optional[str]:
    """Map a strategy leg's order type to take_profit / stop_loss (or None)."""
    t = str(leg.get("type") or "").upper()
    if t.startswith("TAKE_PROFIT"):
        return "take_profit"
    if t.startswith("STOP"):
        return "stop_loss"
    return None


def _extract_sub_orders(response: Any) -> List[Dict[str, Any]]:
    """Return the list of sub-order leg dicts from a strategy order response."""
    if isinstance(response, dict):
        sub = response.get("subOrders")
        if isinstance(sub, list):
            return [leg for leg in sub if isinstance(leg, dict)]
        return []
    if isinstance(response, list):
        return [leg for leg in response if isinstance(leg, dict)]
    return []


# Leg fields the API accepts on updateStrategyOrder (doc update sub-order
# table); anything else returned by a live query (orderId, status, the
# firstDriven*/secondDriven* trigger wiring, ...) must be stripped before
# re-sending.
_STRATEGY_LEG_FIELDS = frozenset(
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
    }
)


class AsterMCPTools:
    """Aster MCP tool collection"""

    def __init__(self, config_manager: ConfigManager) -> None:
        self.config_manager = config_manager
        self._client_cache: Dict[str, AsterClientV3] = {}
        self._spot_client_cache: Dict[str, AsterSpotClientV3] = {}
        self._public_futures_cache: Dict[str, AsterClientV3] = {}
        self._public_spot_cache: Dict[str, AsterSpotClientV3] = {}
        self._exchange_info_caches: Dict[str, ExchangeInfoCache] = {}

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
        self._exchange_info_caches.clear()

    def _exchange_info_fetcher(self, base_url: str):
        """Build a fetcher backed by the public futures client's exchangeInfo."""
        public = self._public_futures(base_url)

        def fetcher(symbol: str):
            return public.get_exchange_info(symbol)

        return fetcher

    def _preflight_cache(self, base_url: str) -> ExchangeInfoCache:
        cache = self._exchange_info_caches.get(base_url)
        if cache is None:
            cache = ExchangeInfoCache(
                fetcher=self._exchange_info_fetcher(base_url), ttl=600.0
            )
            self._exchange_info_caches[base_url] = cache
        return cache

    def _run_preflight_checks(
        self,
        base_url: str,
        symbol: str,
        checks: List[Dict[str, Any]],
        *,
        allow_fetch: bool = True,
    ) -> str:
        """Validate each order/leg against cached exchangeInfo filters.

        Never rounds or clamps. If exchangeInfo cannot be fetched (network
        down, unknown symbol, parse error) the check is skipped with a warning
        so a read failure never blocks the order.

        With ``allow_fetch=False`` (dry_run) the cache is used only when warm;
        a cache miss skips preflight and returns "skipped_no_cache" so the call
        stays zero-HTTP. Returns "ran", "skipped_no_cache" or
        "skipped_fetch_failure".
        """
        try:
            cache = self._preflight_cache(base_url)
            if allow_fetch:
                symbol_filters = cache.get(symbol)
            else:
                symbol_filters = cache.peek(symbol)
                if symbol_filters is None:
                    return "skipped_no_cache"
        except (
            KeyError,
            ValueError,
            OSError,
            RuntimeError,
            requests.RequestException,
        ) as exc:
            logger.warning(
                "Preflight skipped for %s: could not load exchangeInfo (%s); "
                "proceeding without filter validation",
                symbol,
                exc,
            )
            return "skipped_fetch_failure"
        violations = []
        for check in checks:
            violations.extend(check_order(symbol_filters, **check))
        if violations:
            raise ValueError(format_violations(violations))
        return "ran"

    def _journal(self) -> OrderJournal:
        return OrderJournal()

    def _journal_safe(self, entry: Dict[str, Any]) -> None:
        """Append to the local journal without ever affecting the order result."""
        try:
            self._journal().record(entry)
        except Exception as exc:  # noqa: BLE001 - journal must never break an order
            logger.warning("Order journal write failed (ignored): %s", exc)

    def _journal_strategy_record(
        self,
        account_id: str,
        strategy_id: Optional[int],
        client_strategy_id: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        """Newest journal record matching a strategy id / client strategy id."""
        journal = self._journal()
        if strategy_id is not None:
            records = journal.find_by(account_id=account_id, strategy_id=strategy_id)
        elif client_strategy_id:
            records = journal.find_by(
                account_id=account_id, client_strategy_id=client_strategy_id
            )
        else:
            return None
        for record in records:
            if record.get("kind") not in ("bracket", "strategy_entry"):
                continue
            if record.get("strategy_type") is None:
                continue
            return record
        return None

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
    def get_balance(self, account_id: str) -> List[Dict[str, Any]]:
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
        time_in_force: Optional[str] = None,
        reduce_only: bool = False,
        close_position: bool = False,
        working_type: Optional[str] = None,
        price_protect: bool = False,
        position_side: Optional[str] = None,
        activation_price: Optional[float] = None,
        callback_rate: Optional[float] = None,
        new_client_order_id: Optional[str] = None,
        peg_price_type: Optional[str] = None,
        stp_mode: Optional[str] = None,
        new_order_resp_type: Optional[str] = None,
        take_profit_price: Optional[float] = None,
        stop_loss_price: Optional[float] = None,
        exit_quantity: Optional[float] = None,
        security_type: str = "USDT_FUTURES",
        dry_run: bool = False,
        client_strategy_id: Optional[str] = None,
        recv_window: Optional[int] = None,
        nonce_window: Optional[int] = None,
        preflight: bool = True,
    ) -> Dict[str, Any]:
        """Place a futures order, optionally as an entry + TP/SL bracket.

        new_client_order_id: max ~36 chars, must be unique.
        peg_price_type: BBO-pegged price type (LIMIT/STOP/TAKE_PROFIT only);
            requires price="0".
        stp_mode: per-order self-trade prevention override (EXPIRE_TAKER,
            EXPIRE_MAKER, EXPIRE_BOTH); overrides the account default for
            this one order only.
        new_order_resp_type: ACK or RESULT.

        Routing: without take_profit_price/stop_loss_price this is a single
        POST /fapi/v3/order. With one it is an OTO strategy order (2 legs);
        with both it is an OTOCO strategy order (3 legs). Exit legs close the
        whole position (closePosition=true) unless exit_quantity is given, in
        which case they carry quantity + reduceOnly=true. security_type is
        only accepted by the strategy-order endpoint; the plain
        /fapi/v3/order endpoint has no securityType parameter and it is not
        sent there; a non-default security_type with no TP/SL is rejected.
        dry_run returns the request plan and sends nothing (and never fetches
        exchangeInfo: preflight is skipped as "skipped_no_cache" on a cold
        cache).

        preflight (default True): before signing, the order (and, on the
        bracket path, the entry leg AND the exit legs' TP/SL stopPrice) is
        checked against the symbol's cached exchangeInfo filters (tickSize,
        stepSize, MIN_NOTIONAL, MAX_NUM_ALGO_ORDERS). reduce_only orders are
        exempt from MIN_NOTIONAL.
        Violations raise a ValueError naming the parameter, value, rule and a
        suggested legal value; values are never auto-rounded or clamped. The
        exchangeInfo lookup is cached per symbol (~10 min TTL) and is a read.
        If exchangeInfo cannot be fetched (network down, unknown symbol, parse
        error) the check is skipped with a warning and the order proceeds.
        Set preflight=False to skip the check. recv_window/nonce_window are
        forwarded to the plain /fapi/v3/order path only.
        """
        s = _norm_symbol(symbol)
        side_u = side.upper()
        entry_u = order_type.upper()
        security_u = security_type.upper()
        if entry_u in ("LIMIT", "STOP", "TAKE_PROFIT") and time_in_force is None:
            time_in_force = "GTC"
        if entry_u == "MARKET" and time_in_force is not None:
            raise ValueError(
                "timeInForce: market orders take no timeInForce; "
                "omit timeInForce for MARKET"
            )
        if security_u not in SECURITY_TYPE:
            raise ValueError(
                f"security_type must be one of {', '.join(SECURITY_TYPE)}; "
                f"got {security_type!r}"
            )

        has_tp = take_profit_price is not None
        has_sl = stop_loss_price is not None

        if exit_quantity is not None:
            if close_position:
                raise ValueError(
                    "exit_quantity and close_position=true cannot be combined: "
                    "the API forbids quantity with closePosition=true. Set "
                    "close_position=false or omit exit_quantity."
                )
            if not has_tp and not has_sl:
                raise ValueError(
                    "exit_quantity requires take_profit_price or "
                    "stop_loss_price; there is no exit leg to apply it to on "
                    "a plain order."
                )

        if not has_tp and not has_sl:
            if security_u != "USDT_FUTURES":
                raise ValueError(
                    "security_type only applies when a TP/SL bracket is "
                    "attached (take_profit_price or stop_loss_price); the "
                    "plain /fapi/v3/order endpoint has no securityType "
                    f"parameter. Got security_type={security_type!r} with no "
                    "TP/SL."
                )
            client = self._get_client(account_id)
            # Validate before any preflight read: the option matrix is the
            # more fundamental check than exchangeInfo filters.
            payload = build_create_order_params(
                symbol=s,
                side=side_u,
                order_type=entry_u,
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
                peg_price_type=peg_price_type,
                stp_mode=stp_mode,
                new_order_resp_type=new_order_resp_type,
                recv_window=recv_window,
                nonce_window=nonce_window,
            )
            preflight_status: Optional[str] = None
            if preflight:
                preflight_status = self._run_preflight_checks(
                    getattr(client, "base_url", FUTURES_BASE_URL),
                    s,
                    [
                        {
                            "order_type": entry_u,
                            "quantity": quantity,
                            "price": None if peg_price_type else price,
                            "stop_price": stop_price,
                            "market": entry_u == "MARKET",
                            "reduce_only": reduce_only,
                        }
                    ],
                    allow_fetch=not dry_run,
                )
            if dry_run:
                plan: Dict[str, Any] = {
                    "dry_run": True,
                    "method": "POST",
                    "path": "/fapi/v3/order",
                    "payload": payload,
                    "weight": 0,
                }
                if preflight_status is not None:
                    plan["preflight"] = preflight_status
                return plan
            response = client.create_order(
                symbol=s,
                side=side_u,
                order_type=entry_u,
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
                peg_price_type=peg_price_type,
                stp_mode=stp_mode,
                new_order_resp_type=new_order_resp_type,
                recv_window=recv_window,
                nonce_window=nonce_window,
            )
            resp = _first_dict(response)
            self._journal_safe(
                {
                    "account_id": account_id,
                    "symbol": s,
                    "kind": "single",
                    "side": side_u,
                    "order_type": entry_u,
                    "quantity": quantity,
                    "price": price,
                    "stop_price": stop_price,
                    "reduce_only": reduce_only,
                    "close_position": close_position,
                    "time_in_force": time_in_force,
                    "working_type": working_type,
                    "position_side": position_side,
                    "security_type": None,
                    "strategy_type": None,
                    "strategy_id": None,
                    "client_strategy_id": None,
                    "client_order_id": resp.get("clientOrderId") or new_client_order_id,
                    "order_id": resp.get("orderId"),
                    "status": resp.get("status"),
                }
            )
            return response

        # --- Bracket path: route to placeStrategyOrder (OTO / OTOCO) -------
        if close_position:
            raise ValueError(
                "close_position=true cannot be combined with "
                "take_profit_price/stop_loss_price: the bracket entry is a "
                "normal order and the exits control closing themselves. Use "
                "exit_quantity for a partial exit."
            )
        if side_u not in ("BUY", "SELL"):
            raise ValueError(f"side must be BUY or SELL; got {side!r}")
        if entry_u not in FUTURES_ORDER_TYPES:
            raise ValueError(
                f"order_type must be one of {', '.join(FUTURES_ORDER_TYPES)}; "
                f"got {order_type!r}"
            )
        if quantity is None:
            raise ValueError(
                "quantity is required when take_profit_price or "
                "stop_loss_price is supplied (the bracket entry leg needs a "
                "size)"
            )

        _validate_tp_sl_prices(
            side_u, entry_u, price, stop_price, take_profit_price, stop_loss_price
        )

        strategy_type, legs = _build_bracket_legs(
            symbol=s,
            side=side_u,
            entry_type=entry_u,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only,
            position_side=position_side,
            working_type=working_type,
            price_protect=price_protect,
            activation_price=activation_price,
            callback_rate=callback_rate,
            peg_price_type=peg_price_type,
            new_client_order_id=new_client_order_id,
            take_profit_price=take_profit_price,
            stop_loss_price=stop_loss_price,
            exit_quantity=exit_quantity,
            security_type=security_u,
        )
        try:
            legs = normalize_strategy_legs(strategy_type, legs)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc
        legs = wire_strategy_triggers(strategy_type, legs)
        try:
            validate_strategy_order(strategy_type, legs)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc

        bracket_preflight_status: Optional[str] = None
        if preflight:
            exit_checks: List[Dict[str, Any]] = []
            if take_profit_price is not None:
                exit_checks.append(
                    {
                        "order_type": "TAKE_PROFIT_MARKET",
                        "quantity": exit_quantity,
                        "stop_price": take_profit_price,
                        "reduce_only": exit_quantity is not None,
                    }
                )
            if stop_loss_price is not None:
                exit_checks.append(
                    {
                        "order_type": "STOP_MARKET",
                        "quantity": exit_quantity,
                        "stop_price": stop_loss_price,
                        "reduce_only": exit_quantity is not None,
                    }
                )
            bracket_preflight_status = self._run_preflight_checks(
                getattr(self._get_client(account_id), "base_url", FUTURES_BASE_URL),
                s,
                [
                    {
                        "order_type": entry_u,
                        "quantity": quantity,
                        "price": None if peg_price_type else price,
                        "stop_price": stop_price,
                        "market": entry_u == "MARKET",
                        "reduce_only": reduce_only,
                    },
                    *exit_checks,
                ],
                allow_fetch=not dry_run,
            )

        if dry_run:
            payload: Dict[str, Any] = {
                "strategyType": strategy_type,
                "subOrderList": json.dumps(legs, separators=(",", ":")),
            }
            if client_strategy_id:
                payload["clientStrategyId"] = client_strategy_id
            bracket_plan: Dict[str, Any] = {
                "dry_run": True,
                "method": "POST",
                "path": "/fapi/v3/placeStrategyOrder",
                "payload": payload,
                "strategy_type": strategy_type,
                "sub_orders": legs,
                "weight": 50,
            }
            if bracket_preflight_status is not None:
                bracket_plan["preflight"] = bracket_preflight_status
            return bracket_plan

        response = self._place_strategy_order_unlogged(
            account_id=account_id,
            strategy_type=strategy_type,
            sub_orders=legs,
            client_strategy_id=client_strategy_id,
        )
        resp = _first_dict(response)
        self._journal_safe(
            {
                "account_id": account_id,
                "symbol": s,
                "kind": "bracket",
                "side": side_u,
                "order_type": entry_u,
                "quantity": quantity,
                "price": price,
                "stop_price": stop_price,
                "take_profit_price": take_profit_price,
                "stop_loss_price": stop_loss_price,
                "exit_quantity": exit_quantity,
                "reduce_only": reduce_only,
                "close_position": False,
                "time_in_force": time_in_force,
                "working_type": working_type,
                "position_side": position_side,
                "security_type": security_u,
                "strategy_type": strategy_type,
                "strategy_id": resp.get("strategyId"),
                "client_strategy_id": resp.get("clientStrategyId") or client_strategy_id,
                "client_order_id": new_client_order_id,
                "order_id": resp.get("orderId"),
                "status": resp.get("strategyStatus") or resp.get("status"),
            }
        )
        return response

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
        recv_window: Optional[int] = None,
    ) -> Dict[str, Any]:
        s = _norm_symbol(symbol)
        kwargs: Dict[str, Any] = {}
        if recv_window is not None:
            kwargs["recv_window"] = recv_window
        return self._get_client(account_id).get_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id, **kwargs
        )

    def get_open_order(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Query a single open order"""
        s = _norm_symbol(symbol)
        kwargs: Dict[str, Any] = {}
        if recv_window is not None:
            kwargs["recv_window"] = recv_window
        return self._get_client(account_id).get_open_order(
            s, order_id=order_id, orig_client_order_id=orig_client_order_id, **kwargs
        )

    def get_open_orders(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        kwargs: Dict[str, Any] = {}
        if recv_window is not None:
            kwargs["recv_window"] = recv_window
        data = self._get_client(account_id).get_open_orders(
            _norm_symbol(symbol) if symbol else None, **kwargs
        )
        return data if isinstance(data, list) else [data]

    # ---------- Local order journal views ----------
    def list_known_orders(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Return journal entries for an account (newest first), compact form.

        Read-only: reads the local JSONL journal and makes no exchange call.
        """
        s = _norm_symbol(symbol) if symbol else None
        entries = self._journal().latest_for(account_id, s, limit=limit)
        keys = (
            "timestamp",
            "symbol",
            "kind",
            "side",
            "order_type",
            "quantity",
            "price",
            "stop_price",
            "take_profit_price",
            "stop_loss_price",
            "exit_quantity",
            "strategy_type",
            "strategy_id",
            "client_strategy_id",
            "client_order_id",
            "order_id",
            "status",
        )
        return [{k: e.get(k) for k in keys} for e in entries]

    def get_order_status(self, account_id: str, symbol: str) -> Dict[str, Any]:
        """Composite read-only view: open orders + journal + bracket status.

        Never places, modifies or cancels anything.
        """
        s = _norm_symbol(symbol)
        journal = self._journal()
        entries = journal.latest_for(account_id, s)

        open_orders: List[Dict[str, Any]] = []
        open_error: Optional[str] = None
        try:
            raw_open = self._get_client(account_id).get_open_orders(s)
            if isinstance(raw_open, list):
                open_orders = [o for o in raw_open if isinstance(o, dict)]
            elif isinstance(raw_open, dict):
                open_orders = [raw_open]
        except Exception as exc:  # noqa: BLE001
            open_error = f"open orders query failed: {exc}"

        # Bracket / strategy records, newest first, deduped by strategy key.
        bracket_records: List[Dict[str, Any]] = []
        seen_keys = set()
        for entry in entries:
            if entry.get("kind") not in ("bracket", "strategy_entry"):
                continue
            sid = entry.get("strategy_id")
            csid = entry.get("client_strategy_id")
            key = (
                ("sid", sid)
                if sid is not None
                else ("csid", csid)
                if csid
                else ("coid", entry.get("client_order_id"), entry.get("timestamp"))
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)
            bracket_records.append(entry)

        cancel_records = [e for e in entries if e.get("kind") == "cancel"]
        chase_records = [e for e in entries if e.get("kind") == "chase"]

        max_resolve = 10
        truncated = len(bracket_records) > max_resolve
        to_resolve = bracket_records[:max_resolve]

        brackets: List[Dict[str, Any]] = []
        for record in to_resolve:
            sid = record.get("strategy_id")
            csid = record.get("client_strategy_id")
            stype = str(record.get("strategy_type") or "OTO").upper()
            strategy_error: Optional[str] = None
            response: Any = None
            if sid is None and not csid:
                strategy_error = "journal record has no strategy_id or client_strategy_id"
            else:
                try:
                    response = self._get_client(account_id).get_strategy_open_order(
                        strategy_type=stype,
                        strategy_id=sid if sid is not None else None,
                        client_strategy_id=None if sid is not None else csid,
                    )
                except Exception as exc:  # noqa: BLE001
                    strategy_error = f"strategy query failed: {exc}"

            raw_legs: List[Dict[str, Any]] = []
            if strategy_error is None:
                if isinstance(response, dict):
                    sub = response.get("subOrders")
                    if isinstance(sub, list):
                        raw_legs = [leg for leg in sub if isinstance(leg, dict)]
                elif isinstance(response, list):
                    raw_legs = [leg for leg in response if isinstance(leg, dict)]

            def _leg_view(raw: Dict[str, Any]) -> Dict[str, Any]:
                return {
                    "strategy_sub_id": raw.get("strategySubId"),
                    "order_id": raw.get("orderId"),
                    "client_order_id": raw.get("clientOrderId"),
                    "type": raw.get("type"),
                    "status": raw.get("status"),
                    "stop_price": _num_or_raw(raw.get("stopPrice")),
                    "price": _num_or_raw(raw.get("price")),
                    "source": "exchange",
                }

            legs = [_leg_view(leg) for leg in raw_legs]
            entry_leg: Optional[Dict[str, Any]] = None
            exit_legs: List[Dict[str, Any]] = []
            for leg in legs:
                sub_id = str(leg.get("strategy_sub_id") or "")
                if sub_id == "1" and entry_leg is None:
                    entry_leg = leg
                else:
                    exit_legs.append(leg)
            if entry_leg is None and legs:
                entry_leg = legs[0]
                exit_legs = legs[1:]

            intended_tp = record.get("take_profit_price") is not None
            intended_sl = record.get("stop_loss_price") is not None
            if not intended_tp and not intended_sl:
                if stype == "OTOCO":
                    intended_tp = intended_sl = True
                elif stype == "OTO":
                    if any(
                        str(l.get("type") or "").upper().startswith("TAKE_PROFIT")
                        for l in exit_legs
                    ):
                        intended_tp = True
                    else:
                        intended_sl = True

            tp_active = any(
                str(l.get("type") or "").upper().startswith("TAKE_PROFIT")
                and _leg_active(l)
                for l in exit_legs
            )
            sl_active = any(
                str(l.get("type") or "").upper().startswith("STOP")
                and _leg_active(l)
                for l in exit_legs
            )
            entry_accounted = bool(entry_leg) and str(
                entry_leg.get("status") or ""
            ).upper() not in {"CANCELED", "CANCELLED", "EXPIRED", "REJECTED"}
            any_active = any(_leg_active(l) for l in legs)

            strategy_status = (
                str(response.get("strategyStatus") or "").upper()
                if isinstance(response, dict)
                else ""
            )
            journal_cancelled = any(
                _cancel_matches(record, c) for c in cancel_records
            )
            treated_flat_reason: Optional[str] = None
            if strategy_error is not None and (
                journal_cancelled or _is_absent_error(strategy_error)
            ):
                treated_flat_reason = (
                    "strategy cancelled in journal"
                    if journal_cancelled
                    else "strategy query reported it closed/absent"
                )
                strategy_error = None

            reason: Optional[str] = None
            if strategy_error is not None:
                coverage = "unknown"
                reason = strategy_error
            elif treated_flat_reason is not None:
                coverage = "flat"
                reason = treated_flat_reason
            elif strategy_status in _STRATEGY_TERMINAL_STATUSES:
                coverage = "flat"
                reason = f"strategy status {strategy_status}"
            elif not any_active and not entry_accounted:
                coverage = "flat"
            elif intended_tp and not tp_active:
                coverage = "missing_tp"
            elif intended_sl and not sl_active:
                coverage = "missing_sl"
            elif not entry_accounted:
                coverage = "unknown"
                reason = "entry leg missing or inactive while exit legs are open"
            elif not any_active:
                coverage = "flat"
            else:
                coverage = "complete"

            brackets.append(
                {
                    "strategy_type": record.get("strategy_type"),
                    "strategy_id": sid,
                    "client_strategy_id": csid,
                    "journal_record": record,
                    "entry": (
                        {**entry_leg, "source": "exchange"}
                        if entry_leg
                        else {
                            "side": record.get("side"),
                            "type": record.get("order_type"),
                            "quantity": record.get("quantity"),
                            "price": record.get("price"),
                            "stop_price": record.get("stop_price"),
                            "status": record.get("status"),
                            "source": "journal",
                        }
                    ),
                    "exit_legs": exit_legs,
                    "intended_tp": intended_tp,
                    "intended_sl": intended_sl,
                    "coverage": coverage,
                    "reason": reason,
                }
            )

        exit_like_open = [
            o
            for o in open_orders
            if _truthy(o.get("reduceOnly"))
            or _truthy(o.get("closePosition"))
            or str(o.get("type") or o.get("origType") or "").upper()
            in _EXIT_LIKE_TYPES
        ]

        reason: Optional[str] = None
        if not brackets:
            if open_error:
                coverage = "unknown"
                reason = open_error
            elif exit_like_open:
                coverage = "orphan_legs"
                reason = (
                    "exit-like orders are open on the exchange but no bracket "
                    "record exists in the journal"
                )
            elif open_orders:
                coverage = "unknown"
                reason = "open orders exist but no matching journal record"
            else:
                coverage = "flat"
        else:
            coverages = [b["coverage"] for b in brackets]
            if open_error and all(c == "flat" for c in coverages):
                coverage = "unknown"
                reason = open_error
            elif all(c == "flat" for c in coverages):
                coverage = "flat"
            elif "unknown" in coverages:
                coverage = "unknown"
                reason = next(
                    (b.get("reason") for b in brackets if b.get("reason")),
                    "strategy status could not be determined",
                )
            elif "orphan_legs" in coverages:
                coverage = "orphan_legs"
            elif "missing_tp" in coverages:
                coverage = "missing_tp"
            elif "missing_sl" in coverages:
                coverage = "missing_sl"
            elif "complete" in coverages:
                coverage = "complete"
            else:
                coverage = "unknown"
                reason = "could not determine coverage"
        return {
            "account_id": account_id,
            "symbol": s,
            "sources": {
                "open_orders": "exchange",
                "journal": "local_journal",
                "strategy_orders": "exchange",
            },
            "open_orders": open_orders,
            "open_orders_source": "exchange",
            "open_orders_error": open_error,
            "brackets": brackets,
            "chases": chase_records,
            "journal_entry_count": len(entries),
            "resolution_cap": max_resolve,
            "truncated": truncated,
            "coverage": coverage,
            "coverage_reason": reason,
        }

    def get_all_orders(
        self,
        account_id: str,
        symbol: str,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        recv_window: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        s = _norm_symbol(symbol)
        kwargs: Dict[str, Any] = {}
        if recv_window is not None:
            kwargs["recv_window"] = recv_window
        data = self._get_client(account_id).get_all_orders(
            s, limit=limit, start_time=start_time, end_time=end_time, **kwargs
        )
        return data if isinstance(data, list) else [data]

    def get_my_trades(
        self,
        account_id: str,
        symbol: str,
        limit: int = 100,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        recv_window: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        s = _norm_symbol(symbol)
        kwargs: Dict[str, Any] = {}
        if recv_window is not None:
            kwargs["recv_window"] = recv_window
        data = self._get_client(account_id).get_user_trades(
            s, limit=limit, start_time=start_time, end_time=end_time, **kwargs
        )
        return data if isinstance(data, list) else [data]

    # ---------- Batch orders ----------
    def place_batch_orders(self, account_id: str, orders: List[Dict[str, Any]]) -> Any:
        """Place multiple futures orders in one request"""
        if len(orders) > 5:
            raise ValueError(
                f"orders: batchOrders accepts at most 5 orders per request; "
                f"received {len(orders)}"
            )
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

    def cancel_orders(
        self,
        account_id: str,
        symbol: str,
        order_id: Optional[int] = None,
        client_order_id: Optional[str] = None,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
        strategy_type: Optional[str] = None,
        cancel_all: bool = False,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Cancel orders on a symbol, including every leg of a strategy bracket.

        There is no cancelStrategyOrder endpoint, so a bracket is resolved to
        its sub-order orderIds (journal first, then confirmed against
        get_strategy_open_order) and each leg is cancelled with
        DELETE /fapi/v3/order. A failure on one leg does not abort the rest.
        """
        s = _norm_symbol(symbol)
        selectors: List[str] = []
        if order_id is not None:
            selectors.append("order_id")
        if client_order_id:
            selectors.append("client_order_id")
        if strategy_id is not None:
            selectors.append("strategy_id")
        if client_strategy_id:
            selectors.append("client_strategy_id")
        if cancel_all:
            selectors.append("cancel_all")
        if len(selectors) != 1:
            raise ValueError(
                "cancel_orders requires exactly one selector: order_id, "
                "client_order_id, strategy_id, client_strategy_id or "
                "cancel_all=true; got " + (", ".join(selectors) or "none")
            )
        selector = selectors[0]

        strategy_meta: Optional[Dict[str, Any]] = None
        actions: List[Dict[str, Any]] = []
        skipped_terminal: List[Dict[str, Any]] = []

        if selector == "order_id":
            actions.append(
                {
                    "kind": "order",
                    "method": "DELETE",
                    "path": "/fapi/v3/order",
                    "params": {"symbol": s, "orderId": str(order_id)},
                }
            )
        elif selector == "client_order_id":
            actions.append(
                {
                    "kind": "order",
                    "method": "DELETE",
                    "path": "/fapi/v3/order",
                    "params": {"symbol": s, "origClientOrderId": client_order_id},
                }
            )
        elif selector == "cancel_all":
            actions.append(
                {
                    "kind": "all",
                    "method": "DELETE",
                    "path": "/fapi/v3/allOpenOrders",
                    "params": {"symbol": s},
                }
            )
        else:
            record = self._journal_strategy_record(
                account_id, strategy_id, client_strategy_id
            )
            stype = strategy_type.upper() if strategy_type else None
            if stype is None and record is not None:
                raw_st = record.get("strategy_type")
                if raw_st:
                    stype = str(raw_st).upper()
            if stype is None:
                return {
                    "account_id": account_id,
                    "symbol": s,
                    "selector": selector,
                    "resolved": False,
                    "status": "unresolved",
                    "error": (
                        "cannot resolve strategy_type: no journal record for "
                        "this strategy id and no strategy_type was supplied"
                    ),
                    "hint": (
                        "Supply strategy_type (OTO/OCO/OTOCO), or call "
                        "list_known_orders to find the bracket, or cancel each "
                        "leg by order_id / client_order_id."
                    ),
                }
            if stype not in _STRATEGY_TYPES:
                return {
                    "account_id": account_id,
                    "symbol": s,
                    "selector": selector,
                    "resolved": False,
                    "status": "unresolved",
                    "error": (
                        f"strategy_type must be one of {', '.join(_STRATEGY_TYPES)}; "
                        f"got {stype!r}"
                    ),
                    "hint": "Fix strategy_type or cancel by order_id.",
                }
            use_sid = strategy_id
            use_csid = None if strategy_id is not None else client_strategy_id
            try:
                response = self._get_client(account_id).get_strategy_open_order(
                    strategy_type=stype,
                    strategy_id=use_sid,
                    client_strategy_id=use_csid,
                )
            except Exception as exc:  # noqa: BLE001
                return {
                    "account_id": account_id,
                    "symbol": s,
                    "selector": selector,
                    "strategy_type": stype,
                    "resolved": False,
                    "status": "unresolved",
                    "error": f"strategy query failed: {exc}",
                    "hint": (
                        "The strategy order could not be queried (it may already "
                        "be filled/cancelled, or the id is wrong). Call "
                        "list_known_orders, or cancel each leg by order_id / "
                        "client_order_id."
                    ),
                }
            legs = _extract_sub_orders(response)
            leg_entries: List[Dict[str, Any]] = []
            for leg in legs:
                oid = leg.get("orderId")
                if oid is None:
                    continue
                entry_info = {
                    "strategy_sub_id": leg.get("strategySubId"),
                    "order_id": oid,
                    "type": leg.get("type"),
                    "status": leg.get("status"),
                    "role": _classify_leg_role(leg),
                }
                leg_entries.append(entry_info)
                status = str(leg.get("status") or "").upper()
                if status in _TERMINAL_LEG_STATUSES:
                    # Already filled/cancelled/expired/rejected: a DELETE would
                    # fail. Report it as skipped, not as a failure.
                    skipped_terminal.append(entry_info)
                    continue
                actions.append(
                    {
                        "kind": "strategy_leg",
                        "leg": entry_info,
                        "method": "DELETE",
                        "path": "/fapi/v3/order",
                        "params": {
                            "symbol": s,
                            "orderId": str(entry_info["order_id"]),
                        },
                    }
                )
            if not leg_entries:
                return {
                    "account_id": account_id,
                    "symbol": s,
                    "selector": selector,
                    "strategy_type": stype,
                    "resolved": False,
                    "status": "unresolved",
                    "error": (
                        "strategy order has no sub-order legs with an orderId "
                        "to cancel (it may already be closed)"
                    ),
                    "hint": (
                        "Call get_order_status or list_known_orders to inspect "
                        "the bracket, or cancel legs by order_id."
                    ),
                }
            resp_dict = _first_dict(response)
            strategy_meta = {
                "strategy_type": stype,
                "strategy_id": resp_dict.get("strategyId") or strategy_id,
                "client_strategy_id": resp_dict.get("clientStrategyId")
                or client_strategy_id,
                "legs": leg_entries,
            }

        if dry_run:
            result: Dict[str, Any] = {
                "dry_run": True,
                "account_id": account_id,
                "symbol": s,
                "selector": selector,
                "actions": actions,
                "skipped_already_terminal": skipped_terminal,
                "note": "dry_run: no cancel requests were sent.",
            }
            if strategy_meta is not None:
                result["strategy"] = strategy_meta
            return result

        client = self._get_client(account_id)
        results: List[Dict[str, Any]] = []
        for action in actions:
            entry = {
                "kind": action["kind"],
                "method": action["method"],
                "path": action["path"],
                "params": action["params"],
            }
            if "leg" in action:
                entry["leg"] = action["leg"]
            try:
                if action["kind"] == "all":
                    resp = client.cancel_all_orders(s)
                else:
                    params = action["params"]
                    oid = params.get("orderId")
                    ocid = params.get("origClientOrderId")
                    resp = client.cancel_order(
                        s,
                        order_id=int(oid) if oid is not None else None,
                        orig_client_order_id=ocid,
                    )
                entry["status"] = "cancelled"
                entry["response"] = resp
            except Exception as exc:  # noqa: BLE001 - one leg must not abort the rest
                entry["status"] = "failed"
                entry["error"] = str(exc)
            results.append(entry)

        succeeded = sum(1 for r in results if r["status"] == "cancelled")
        failed = sum(1 for r in results if r["status"] == "failed")
        if failed == 0:
            overall = "cancelled"
        elif succeeded == 0:
            overall = "failed"
        else:
            overall = "partial_failure"

        still_open: List[Dict[str, Any]] = []
        open_error: Optional[str] = None
        try:
            raw = client.get_open_orders(s)
            if isinstance(raw, list):
                still_open = [o for o in raw if isinstance(o, dict)]
            elif isinstance(raw, dict):
                still_open = [raw]
        except Exception as exc:  # noqa: BLE001
            open_error = f"open orders re-query failed: {exc}"

        self._journal_safe(
            {
                "account_id": account_id,
                "symbol": s,
                "kind": "cancel",
                "strategy_id": (
                    strategy_meta.get("strategy_id")
                    if strategy_meta
                    else strategy_id
                ),
                "client_strategy_id": (
                    strategy_meta.get("client_strategy_id")
                    if strategy_meta
                    else client_strategy_id
                ),
                "order_id": order_id,
                "client_order_id": client_order_id,
                "status": overall,
            }
        )

        result = {
            "dry_run": False,
            "account_id": account_id,
            "symbol": s,
            "selector": selector,
            "overall_status": overall,
            "succeeded": succeeded,
            "failed": failed,
            "skipped_already_terminal": skipped_terminal,
            "results": results,
            "still_open": still_open,
            "still_open_count": len(still_open),
            "open_orders_error": open_error,
        }
        if strategy_meta is not None:
            result["strategy"] = strategy_meta
        return result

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
        """Place a chase order and journal its strategyId/clientStrategyId."""
        s = _norm_symbol(symbol)
        try:
            validate_chase_offset_type("chase_offset_type", chase_offset_type)
            validate_max_chase_offset_type(
                "max_chase_offset_type", max_chase_offset_type
            )
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc
        response = self._get_client(account_id).place_chase_order(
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
        resp = _first_dict(response)
        self._journal_safe(
            {
                "account_id": account_id,
                "symbol": s,
                "kind": "chase",
                "side": side.upper(),
                "order_type": "CHASE",
                "quantity": quantity,
                "reduce_only": reduce_only,
                "time_in_force": time_in_force,
                "position_side": position_side,
                "strategy_type": "CHASE",
                "strategy_id": resp.get("strategyId"),
                "client_strategy_id": resp.get("clientStrategyId")
                or client_strategy_id,
                "status": resp.get("strategyStatus") or resp.get("status"),
            }
        )
        return response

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
    def _place_strategy_order_unlogged(
        self,
        account_id: str,
        strategy_type: str,
        sub_orders: List[Dict[str, Any]],
        client_strategy_id: Optional[str] = None,
    ) -> Any:
        st = strategy_type.upper()
        try:
            legs = normalize_strategy_legs(st, sub_orders)
            legs = wire_strategy_triggers(st, legs)
            validate_strategy_order(st, legs)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc
        response = self._get_client(account_id).place_strategy_order(
            strategy_type=st,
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
        dry_run: bool = False,
    ) -> Any:
        """Place a raw strategy order (OTO/OCO/OTOCO) from caller-supplied legs."""
        st = strategy_type.upper()
        if dry_run:
            try:
                legs = normalize_strategy_legs(st, sub_orders)
            except OrderSpecError as exc:
                raise ValueError(str(exc)) from exc
            legs = wire_strategy_triggers(st, legs)
            try:
                validate_strategy_order(st, legs)
            except OrderSpecError as exc:
                raise ValueError(str(exc)) from exc
            payload: Dict[str, Any] = {
                "strategyType": st,
                "subOrderList": json.dumps(legs, separators=(",", ":")),
            }
            if client_strategy_id:
                payload["clientStrategyId"] = client_strategy_id
            return {
                "dry_run": True,
                "method": "POST",
                "path": "/fapi/v3/placeStrategyOrder",
                "payload": payload,
                "strategy_type": st,
                "sub_orders": legs,
                "weight": 50,
            }
        response = self._place_strategy_order_unlogged(
            account_id=account_id,
            strategy_type=st,
            sub_orders=sub_orders,
            client_strategy_id=client_strategy_id,
        )
        self._journal_safe(
            _strategy_record_from_legs(
                account_id, st, sub_orders, client_strategy_id, response
            )
        )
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
        try:
            legs = normalize_strategy_legs(st, sub_orders, assign_ids=False)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc
        for order in legs:
            try:
                validate_strategy_update_leg(order, st)
            except OrderSpecError as exc:
                raise ValueError(str(exc)) from exc
        response = self._get_client(account_id).update_strategy_order(
            strategy_id=strategy_id,
            strategy_type=st,
            sub_orders=legs,
        )
        _check_strategy_failure(response, "update")
        return response

    def _rebuild_strategy_leg_for_price(
        self,
        leg: Dict[str, Any],
        symbol: str,
        new_price: str,
        record: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Rebuild one live strategy leg with a new trigger price.

        Keeps only fields the API accepts on updateStrategyOrder and reuses
        whatever the leg already had (closePosition/quantity/reduceOnly/
        workingType/...), so the caller never re-sends the leg.
        """
        rebuilt: Dict[str, Any] = {}
        for key in _STRATEGY_LEG_FIELDS:
            if key in leg and leg[key] is not None:
                value = leg[key]
                # Skip empty-string / zero trigger fields returned by the
                # query endpoint (firstDrivenId=0, firstDrivenOn="", ...) and
                # never re-send them on update.
                if key in (
                    "firstDrivenId",
                    "firstDrivenOn",
                    "firstTrigger",
                    "secondDrivenId",
                    "secondDrivenOn",
                    "secondTrigger",
                ):
                    continue
                rebuilt[key] = value
        if not rebuilt.get("strategySubId"):
            rebuilt["strategySubId"] = leg.get("strategySubId")
        if not rebuilt.get("symbol"):
            rebuilt["symbol"] = symbol
        # The query endpoint returns securityType "FUTURE" while the request
        # vocabulary is USDT_FUTURES/COIN_FUTURES/OPTIONS. Normalise using the
        # journal record's security_type when present, else USDT_FUTURES.
        sec = rebuilt.get("securityType")
        if sec not in SECURITY_TYPE:
            journal_sec = record.get("security_type") if record else None
            sec = journal_sec if journal_sec in SECURITY_TYPE else "USDT_FUTURES"
            rebuilt["securityType"] = sec
        rebuilt["stopPrice"] = new_price
        return rebuilt

    def replace_strategy_legs(
        self,
        account_id: str,
        symbol: str,
        new_price: float,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
        strategy_type: Optional[str] = None,
        strategy_sub_id: Optional[int] = None,
        role: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Change the trigger price of an existing bracket exit leg.

        modify_order (PUT /fapi/v3/order) is LIMIT-only and cannot amend a
        conditional exit leg, so this re-fetches the current strategy order,
        rebuilds the selected leg with the new stopPrice and calls
        updateStrategyOrder.
        """
        s = _norm_symbol(symbol)
        if (strategy_id is None) == (not client_strategy_id):
            raise ValueError(
                "Provide exactly one of strategy_id or client_strategy_id"
            )
        if (strategy_sub_id is None) == (not role):
            raise ValueError(
                "Provide exactly one of strategy_sub_id or role "
                "(take_profit | stop_loss)"
            )
        if new_price is None:
            raise ValueError("new_price is required")

        record = self._journal_strategy_record(
            account_id, strategy_id, client_strategy_id
        )
        stype = strategy_type.upper() if strategy_type else None
        if stype is None and record is not None:
            raw_st = record.get("strategy_type")
            if raw_st:
                stype = str(raw_st).upper()
        if stype is None:
            raise ValueError(
                "cannot determine strategy_type for this strategy order: no "
                "journal record and no strategy_type supplied. Pass "
                "strategy_type (OTO/OCO/OTOCO) or call list_known_orders."
            )
        if stype not in _STRATEGY_TYPES:
            raise ValueError(
                f"strategy_type must be one of {', '.join(_STRATEGY_TYPES)}; "
                f"got {stype!r}"
            )

        use_sid = strategy_id
        use_csid = None if strategy_id is not None else client_strategy_id
        response = self._get_client(account_id).get_strategy_open_order(
            strategy_type=stype,
            strategy_id=use_sid,
            client_strategy_id=use_csid,
        )
        legs = _extract_sub_orders(response)
        if not legs:
            raise ValueError(
                "strategy order was not found or has no sub-order legs returned "
                "by get_strategy_open_order; it may already be closed."
            )

        available = [
            {
                "strategy_sub_id": leg.get("strategySubId"),
                "type": leg.get("type"),
                "role": _classify_leg_role(leg) or "entry",
                "stop_price": _num_or_raw(leg.get("stopPrice")),
            }
            for leg in legs
        ]

        target: Optional[Dict[str, Any]] = None
        resolved_role: Optional[str] = None
        if strategy_sub_id is not None:
            for leg in legs:
                if str(leg.get("strategySubId")) == str(strategy_sub_id):
                    target = leg
                    break
            if target is None:
                sel = use_sid if use_sid is not None else use_csid
                raise ValueError(
                    f"strategy_sub_id {strategy_sub_id!r} is not present on "
                    f"strategy {sel!r}; available legs: {available}"
                )
            resolved_role = _classify_leg_role(target)
        else:
            wanted = str(role).strip().lower()
            if wanted in ("tp", "take_profit"):
                wanted = "take_profit"
            elif wanted in ("sl", "stop_loss"):
                wanted = "stop_loss"
            for leg in legs:
                if _classify_leg_role(leg) == wanted:
                    target = leg
                    break
            if target is None:
                roles_present = sorted(
                    {_classify_leg_role(leg) or "entry" for leg in legs}
                )
                raise ValueError(
                    f"role {role!r} is not present on this strategy order; "
                    f"roles available: {roles_present}. Legs: {available}"
                )
            resolved_role = wanted

        if _classify_leg_role(target) is None:
            raise ValueError(
                "the selected leg is not a take-profit or stop-loss exit leg "
                f"(type={target.get('type')!r}); cannot replace its price. "
                f"Available legs: {available}"
            )

        rebuilt = self._rebuild_strategy_leg_for_price(
            target, s, str(new_price), record
        )
        try:
            validate_strategy_update_leg(rebuilt, stype)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc

        resp_dict = _first_dict(response)
        resolved_sid = resp_dict.get("strategyId")
        if resolved_sid is None:
            resolved_sid = strategy_id or (
                record.get("strategy_id") if record else None
            )
        resolved_csid = resp_dict.get("clientStrategyId") or client_strategy_id

        base: Dict[str, Any] = {
            "account_id": account_id,
            "symbol": s,
            "strategy_id": resolved_sid,
            "client_strategy_id": resolved_csid,
            "strategy_type": stype,
            "strategy_sub_id": rebuilt.get("strategySubId"),
            "role": resolved_role,
            "old_price": _num_or_raw(target.get("stopPrice")),
            "new_price": new_price,
            "leg": rebuilt,
        }
        if dry_run:
            base["dry_run"] = True
            base["method"] = "POST"
            base["path"] = "/fapi/v3/updateStrategyOrder"
            base["payload"] = {
                "strategyId": resolved_sid,
                "strategyType": stype,
                "subOrderList": [rebuilt],
            }
            return base
        if resolved_sid is None:
            raise ValueError(
                "could not determine the numeric strategyId required by "
                "updateStrategyOrder; the strategy order response had no "
                "strategyId and the journal had none either."
            )
        response_update = self.update_strategy_order(
            account_id, int(resolved_sid), stype, [rebuilt]
        )
        base["dry_run"] = False
        base["response"] = response_update
        return base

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
        try:
            return self._get_client(account_id).modify_order(
                s,
                quantity,
                price,
                order_id=order_id,
                orig_client_order_id=orig_client_order_id,
                side=side,
            )
        except RuntimeError as exc:
            raise RuntimeError(
                f"{exc} — PUT /fapi/v3/order is LIMIT-only and cannot amend "
                "conditional (STOP / TAKE_PROFIT / STOP_MARKET / "
                "TAKE_PROFIT_MARKET) orders. To change the price of an "
                "existing strategy-bracket exit leg, use replace_strategy_legs; "
                "for any other order cancel it with cancel_orders and re-place "
                "it with create_order."
            ) from exc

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
