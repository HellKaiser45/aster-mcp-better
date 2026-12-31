"""
Aster FAPI v3 client (EIP-712 key signature)

Used to talk to the Aster professional API (aster-finance-futures-api-v3_CN),
signing with EIP-712 structured data via the shared EIP712Signer.

Auth parameters: user (main account wallet address), signer (API wallet address),
nonce (microsecond timestamp), signature.

Reference: https://github.com/asterdex/api-docs/blob/master/aster-finance-futures-api-v3_CN.md
"""

import json
import random
import time
import urllib.parse
import requests
from typing import Any, Dict, List, Optional

from . import __version__
from .order_rules import (
    OrderSpecError,
    build_futures_order_params,
    normalize_strategy_legs,
    validate_strategy_order,
    validate_strategy_sub_order,
    validate_strategy_update_leg,
    wire_strategy_triggers,
)
from .signing import EIP712Signer, is_nonce_rejection

_MAX_ATTEMPTS = 3
_RETRY_BASE_DELAY = 0.5
_RETRY_MAX_DELAY = 2.0

# Sentinel so an omitted time_in_force defaults GTC for LIMIT/STOP/TAKE_PROFIT
# while an explicitly supplied value (including on MARKET) is forwarded to
# the validator instead of being silently dropped.
_TIF_UNSET = object()


def _retry_delay(attempt: int, resp: Any) -> float:
    headers = getattr(resp, "headers", None) or {}
    raw = None
    try:
        raw = headers.get("Retry-After")
        if raw is None:
            raw = headers.get("retry-after")
    except AttributeError:
        raw = None
    if raw is not None:
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            pass
    delay = min(_RETRY_MAX_DELAY, _RETRY_BASE_DELAY * (2 ** (attempt - 1)))
    return delay + random.uniform(0, 0.05)


def build_create_order_params(
    symbol: str,
    side: str,
    order_type: str,
    quantity: Optional[float] = None,
    price: Optional[float] = None,
    stop_price: Optional[float] = None,
    time_in_force: Any = _TIF_UNSET,
    reduce_only: bool = False,
    new_client_order_id: Optional[str] = None,
    recv_window: Optional[int] = None,
    close_position: bool = False,
    working_type: Optional[str] = None,
    price_protect: bool = False,
    position_side: Optional[str] = None,
    activation_price: Optional[float] = None,
    callback_rate: Optional[float] = None,
    new_order_resp_type: Optional[str] = None,
    nonce_window: Optional[int] = None,
    peg_price_type: Optional[str] = None,
    stp_mode: Optional[str] = None,
) -> Any:
    """Validate and return the cleaned /fapi/v3/order wire payload."""
    ot = order_type.upper()
    params: Dict[str, Any] = {
        "symbol": symbol,
        "side": side.upper(),
        "type": ot,
    }
    if position_side:
        params["positionSide"] = position_side.upper()

    if time_in_force is _TIF_UNSET:
        if ot in ("LIMIT", "STOP", "TAKE_PROFIT"):
            params["timeInForce"] = "GTC"
    elif time_in_force is not None:
        params["timeInForce"] = time_in_force

    if close_position:
        params["closePosition"] = "true"
    else:
        if reduce_only:
            params["reduceOnly"] = "true"
        if quantity is not None:
            params["quantity"] = str(quantity)

    if price is not None:
        params["price"] = str(price)
    if stop_price is not None:
        params["stopPrice"] = str(stop_price)
    if new_client_order_id:
        params["newClientOrderId"] = new_client_order_id
    if working_type:
        params["workingType"] = working_type
    if price_protect:
        params["priceProtect"] = "true"
    if activation_price is not None:
        params["activationPrice"] = str(activation_price)
    if callback_rate is not None:
        params["callbackRate"] = str(callback_rate)
    if new_order_resp_type:
        params["newOrderRespType"] = new_order_resp_type
    if peg_price_type:
        params["pegPriceType"] = peg_price_type
    if stp_mode:
        params["stpMode"] = stp_mode
    if recv_window is not None:
        params["recvWindow"] = str(recv_window)
    if nonce_window is not None:
        params["nonceWindow"] = str(nonce_window)

    try:
        params = build_futures_order_params(ot, params, endpoint="order")
    except OrderSpecError as exc:
        raise ValueError(str(exc)) from exc
    return params


class AsterClientV3:
    """Aster FAPI v3 client (EIP-712 key signature)"""

    def __init__(
        self,
        user: str,
        signer: str,
        private_key: str,
        base_url: str = "https://fapi.asterdex.com",
    ) -> None:
        self._signer = EIP712Signer(signer=signer, private_key=private_key, user=user)
        self.user = self._signer.user
        self.signer = self._signer.signer
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": f"aster-mcp/{__version__}",
        })

    def _request(
        self,
        method: str,
        endpoint: str,
        signed: bool = False,
        params: Optional[Dict[str, Any]] = None,
        nonce: Optional[int] = None,
    ) -> Any:
        method = method.upper()
        if method not in ("GET", "POST", "PUT", "DELETE"):
            raise ValueError(f"Unsupported method: {method}")
        params = dict(params or {})
        attempt = 0
        while True:
            attempt += 1
            if signed:
                payload: Any = self._signer.sign_params(params, force_nonce=nonce)
            else:
                payload = dict(params)

            url = f"{self.base_url}{endpoint}"
            if method == "GET":
                if isinstance(payload, dict):
                    qs = urllib.parse.urlencode(payload)
                else:
                    qs = payload
                if qs:
                    url = f"{url}?{qs}"
                resp = self.session.get(
                    url, headers={"Accept": "application/json"}, timeout=30
                )
            else:
                resp = self.session.request(
                    method,
                    url,
                    data=payload,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=30,
                )

            status = resp.status_code
            if status == 418:
                raise RuntimeError(
                    f"Aster API 418 on {method} {endpoint}: IP is banned by the "
                    f"exchange (ban duration scales from 2 minutes to 3 days for "
                    f"repeat offenders). Body: {resp.text[:500]}"
                )
            retryable = status == 429 or 500 <= status < 600
            if retryable and attempt < _MAX_ATTEMPTS:
                time.sleep(_retry_delay(attempt, resp))
                continue
            if status >= 400:
                body = None
                try:
                    body = resp.json()
                except Exception:
                    body = None
                if is_nonce_rejection(status, body) and attempt < _MAX_ATTEMPTS:
                    time.sleep(_retry_delay(attempt, resp))
                    continue
                raise RuntimeError(
                    f"Aster API {status} on {method} {endpoint}: "
                    f"{resp.text[:500]}"
                )
            text = getattr(resp, "text", None)
            if text is not None and not str(text).strip():
                return {}
            return resp.json()

    # ---------- public market data (v3 paths) ----------
    def ping(self) -> Dict:
        return self._request("GET", "/fapi/v3/ping")

    def get_server_time(self) -> Dict:
        return self._request("GET", "/fapi/v3/time")

    def get_exchange_info(self, symbol: Optional[str] = None) -> Dict:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/exchangeInfo", params=params)

    def get_order_book(self, symbol: str, limit: int = 100) -> Dict:
        return self._request("GET", "/fapi/v3/depth", params={"symbol": symbol, "limit": limit})

    def get_klines(
        self,
        symbol: str,
        interval: str,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> List[List]:
        params = {"symbol": symbol, "interval": interval, "limit": limit}
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._request("GET", "/fapi/v3/klines", params=params)

    def get_premium_index(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/premiumIndex", params=params)

    def get_funding_rate(
        self,
        symbol: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 100,
    ) -> Any:
        params = {"limit": limit}
        if symbol:
            params["symbol"] = symbol
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._request("GET", "/fapi/v3/fundingRate", params=params)

    def get_24hr_ticker(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/ticker/24hr", params=params)

    def get_symbol_price(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/ticker/price", params=params)

    def get_book_ticker(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/ticker/bookTicker", params=params)

    def get_funding_info(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/fapi/v3/fundingInfo", params=params)

    # ---------- account (requires signature) ----------
    def get_account_balance(self, recv_window: Optional[int] = None) -> Any:
        params = {}
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/balance", signed=True, params=params)

    def get_account_info(self, recv_window: Optional[int] = None) -> Any:
        params = {}
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/account", signed=True, params=params)

    def get_position_risk(self, symbol: Optional[str] = None, recv_window: Optional[int] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/positionRisk", signed=True, params=params)

    def get_account_v4(self, recv_window: Optional[int] = None) -> Any:
        """Alias to v3 /account (there is no /fapi/v4/account in the V3 API)."""
        return self.get_account_info(recv_window=recv_window)

    def get_income(
        self,
        symbol: Optional[str] = None,
        income_type: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 100,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"limit": limit}
        if symbol:
            params["symbol"] = symbol
        if income_type:
            params["incomeType"] = income_type
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/income", signed=True, params=params)

    def get_commission_rate(self, symbol: str, recv_window: Optional[int] = None) -> Any:
        params = {"symbol": symbol}
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/commissionRate", signed=True, params=params)

    def get_leverage_brackets(
        self,
        symbol: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        if recv_window is not None:
            params["recvWindow"] = recv_window
        return self._request("GET", "/fapi/v3/leverageBrackets", signed=True, params=params)

    def get_position_side_dual(self) -> Any:
        return self._request("GET", "/fapi/v3/positionSide/dual", signed=True, params={})

    def set_position_side_dual(self, dual_side_position: bool) -> Any:
        params = {"dualSidePosition": "true" if dual_side_position else "false"}
        return self._request("POST", "/fapi/v3/positionSide/dual", signed=True, params=params)

    def get_stp_mode(self) -> Any:
        return self._request("GET", "/fapi/v3/stpMode", signed=True, params={})

    def set_stp_mode(self, symbol: Optional[str] = None, stp_mode: Optional[str] = None) -> Any:
        """Set account-wide STP mode. Doc parameter is stpMode only (no symbol)."""
        params = {"stpMode": stp_mode}
        return self._request("POST", "/fapi/v3/stpMode", signed=True, params=params)

    # ---------- trading (requires signature) ----------
    def build_create_order_params(
        self,
        symbol: str,
        side: str,
        order_type: str,
        quantity: Optional[float] = None,
        price: Optional[float] = None,
        stop_price: Optional[float] = None,
        time_in_force: Any = _TIF_UNSET,
        reduce_only: bool = False,
        new_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
        close_position: bool = False,
        working_type: Optional[str] = None,
        price_protect: bool = False,
        position_side: Optional[str] = None,
        activation_price: Optional[float] = None,
        callback_rate: Optional[float] = None,
        new_order_resp_type: Optional[str] = None,
        nonce_window: Optional[int] = None,
        peg_price_type: Optional[str] = None,
        stp_mode: Optional[str] = None,
    ) -> Any:
        return build_create_order_params(
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only,
            new_client_order_id=new_client_order_id,
            recv_window=recv_window,
            close_position=close_position,
            working_type=working_type,
            price_protect=price_protect,
            position_side=position_side,
            activation_price=activation_price,
            callback_rate=callback_rate,
            new_order_resp_type=new_order_resp_type,
            nonce_window=nonce_window,
            peg_price_type=peg_price_type,
            stp_mode=stp_mode,
        )

    def create_order(
        self,
        symbol: str,
        side: str,
        order_type: str,
        quantity: Optional[float] = None,
        price: Optional[float] = None,
        stop_price: Optional[float] = None,
        time_in_force: Any = _TIF_UNSET,
        reduce_only: bool = False,
        new_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
        close_position: bool = False,
        working_type: Optional[str] = None,
        price_protect: bool = False,
        position_side: Optional[str] = None,
        activation_price: Optional[float] = None,
        callback_rate: Optional[float] = None,
        new_order_resp_type: Optional[str] = None,
        nonce_window: Optional[int] = None,
        peg_price_type: Optional[str] = None,
        stp_mode: Optional[str] = None,
    ) -> Any:
        params = self.build_create_order_params(
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only,
            new_client_order_id=new_client_order_id,
            recv_window=recv_window,
            close_position=close_position,
            working_type=working_type,
            price_protect=price_protect,
            position_side=position_side,
            activation_price=activation_price,
            callback_rate=callback_rate,
            new_order_resp_type=new_order_resp_type,
            nonce_window=nonce_window,
            peg_price_type=peg_price_type,
            stp_mode=stp_mode,
        )
        return self._request("POST", "/fapi/v3/order", signed=True, params=params)

    def cancel_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("DELETE", "/fapi/v3/order", signed=True, params=params)

    def cancel_all_orders(self, symbol: str, recv_window: Optional[int] = None) -> Any:
        params = {"symbol": symbol}
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("DELETE", "/fapi/v3/allOpenOrders", signed=True, params=params)

    def get_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/fapi/v3/order", signed=True, params=params)

    def get_open_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/fapi/v3/openOrder", signed=True, params=params)

    def get_open_orders(self, symbol: Optional[str] = None, recv_window: Optional[int] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/fapi/v3/openOrders", signed=True, params=params)

    def get_all_orders(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol, "limit": str(limit)}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/fapi/v3/allOrders", signed=True, params=params)

    def get_user_trades(
        self,
        symbol: str,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        from_id: Optional[int] = None,
        limit: int = 500,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol, "limit": str(limit)}
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        if from_id is not None:
            params["fromId"] = str(from_id)
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/fapi/v3/userTrades", signed=True, params=params)

    def change_leverage(self, symbol: str, leverage: int, recv_window: Optional[int] = None) -> Any:
        params = {"symbol": symbol, "leverage": str(leverage)}
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("POST", "/fapi/v3/leverage", signed=True, params=params)

    def change_margin_type(
        self,
        symbol: str,
        margin_type: str,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol, "marginType": margin_type.upper()}
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("POST", "/fapi/v3/marginType", signed=True, params=params)

    def countdown_cancel_all(
        self,
        symbol: str,
        countdown_time: int,
        recv_window: Optional[int] = None,
    ) -> Any:
        params = {"symbol": symbol, "countdownTime": str(countdown_time)}
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("POST", "/fapi/v3/countdownCancelAll", signed=True, params=params)

    # ---------- batch orders ----------
    def place_batch_orders(self, orders: List[Dict[str, Any]]) -> Any:
        if len(orders) > 5:
            raise ValueError(
                f"orders: batchOrders accepts at most 5 orders per request; "
                f"received {len(orders)}"
            )
        validated: List[Dict[str, Any]] = []
        for order in orders:
            ot = order.get("type") if isinstance(order, dict) else None
            try:
                validated.append(
                    build_futures_order_params(ot, order, endpoint="batch")
                )
            except OrderSpecError as exc:
                raise ValueError(str(exc)) from exc
        params = {"batchOrders": json.dumps(validated, separators=(",", ":"))}
        return self._request("POST", "/fapi/v3/batchOrders", signed=True, params=params)

    def modify_batch_orders(self, orders: List[Dict[str, Any]]) -> Any:
        params = {"batchOrders": json.dumps(orders, separators=(",", ":"))}
        return self._request("PUT", "/fapi/v3/batchOrders", signed=True, params=params)

    def cancel_batch_orders(
        self,
        symbol: str,
        order_id_list: Optional[List[int]] = None,
        orig_client_order_id_list: Optional[List[str]] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        if not order_id_list and not orig_client_order_id_list:
            raise ValueError(
                "Either order_id_list or orig_client_order_id_list must be provided"
            )
        params: Dict[str, Any] = {"symbol": symbol}
        if order_id_list:
            params["orderIdList"] = json.dumps(order_id_list, separators=(",", ":"))
        if orig_client_order_id_list:
            params["origClientOrderIdList"] = json.dumps(
                orig_client_order_id_list, separators=(",", ":")
            )
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("DELETE", "/fapi/v3/batchOrders", signed=True, params=params)

    # ---------- chase orders ----------
    def place_chase_order(
        self,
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
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": side.upper(),
            "quantityUnit": quantity_unit,
            "quantity": str(quantity),
        }
        if position_side:
            params["positionSide"] = position_side.upper()
        if reduce_only:
            params["reduceOnly"] = "true"
        if chase_offset is not None:
            params["chaseOffset"] = str(chase_offset)
        if chase_offset_type:
            params["chaseOffsetType"] = chase_offset_type
        if max_chase_offset is not None:
            params["maxChaseOffset"] = str(max_chase_offset)
        if max_chase_offset_type:
            params["maxChaseOffsetType"] = max_chase_offset_type
        if time_in_force:
            params["timeInForce"] = time_in_force
        if client_strategy_id:
            params["clientStrategyId"] = client_strategy_id
        return self._request("POST", "/fapi/v3/chase", signed=True, params=params)

    def update_chase_order(
        self,
        symbol: str,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
        quantity: Optional[float] = None,
        quantity_unit: Optional[str] = None,
        chase_offset: Optional[float] = None,
        max_chase_offset: Optional[float] = None,
        query: bool = False,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol}
        if strategy_id is not None:
            params["strategyId"] = str(strategy_id)
        if client_strategy_id:
            params["clientStrategyId"] = client_strategy_id
        if quantity is not None:
            params["quantity"] = str(quantity)
        if quantity_unit:
            params["quantityUnit"] = quantity_unit
        if chase_offset is not None:
            params["chaseOffset"] = str(chase_offset)
        if max_chase_offset is not None:
            params["maxChaseOffset"] = str(max_chase_offset)
        if query:
            params["query"] = "true"
        return self._request("POST", "/fapi/v3/updateChase", signed=True, params=params)

    # ---------- strategy (bracket) orders ----------
    def place_strategy_order(
        self,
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
        params: Dict[str, Any] = {
            "strategyType": st,
            "subOrderList": json.dumps(legs, separators=(",", ":")),
        }
        if client_strategy_id:
            params["clientStrategyId"] = client_strategy_id
        return self._request("POST", "/fapi/v3/placeStrategyOrder", signed=True, params=params)

    def update_strategy_order(
        self,
        strategy_id: int,
        strategy_type: str,
        sub_orders: List[Dict[str, Any]],
    ) -> Any:
        try:
            sub_orders = normalize_strategy_legs(
                strategy_type, sub_orders, assign_ids=False
            )
            for leg in sub_orders:
                validate_strategy_update_leg(leg, strategy_type)
        except OrderSpecError as exc:
            raise ValueError(str(exc)) from exc
        params: Dict[str, Any] = {
            "strategyId": str(strategy_id),
            "strategyType": strategy_type.upper(),
            "subOrderList": json.dumps(sub_orders, separators=(",", ":")),
        }
        return self._request("POST", "/fapi/v3/updateStrategyOrder", signed=True, params=params)

    def get_strategy_open_order(
        self,
        strategy_type: str,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
    ) -> Any:
        params: Dict[str, Any] = {"strategyType": strategy_type.upper()}
        if strategy_id is not None:
            params["strategyId"] = str(strategy_id)
        if client_strategy_id:
            params["clientStrategyId"] = client_strategy_id
        return self._request("GET", "/fapi/v3/strategyOpenOrder", signed=True, params=params)

    def get_strategy_history_order(
        self,
        strategy_type: str,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> Any:
        params: Dict[str, Any] = {
            "strategyType": strategy_type.upper(),
            "limit": str(limit),
        }
        if strategy_id is not None:
            params["strategyId"] = str(strategy_id)
        if client_strategy_id:
            params["clientStrategyId"] = client_strategy_id
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        return self._request(
            "GET", "/fapi/v3/strategyHistoryOrder", signed=True, params=params
        )

    # ---------- tier-1 trading control + risk tools ----------
    def noop(self, nonce: Optional[int] = None) -> Any:
        """Cancel queued on-chain transactions whose nonce equals this one.

        When ``nonce`` is None, reuses the nonce of the last signed request
        made by this client (``self._signer.last_nonce``). If that is also
        None the signer generates a fresh nonce.
        """
        use_nonce = nonce if nonce is not None else self._signer.last_nonce
        return self._request(
            "POST", "/fapi/v3/noop", signed=True, params={}, nonce=use_nonce
        )

    def get_multi_assets_mode(self) -> Any:
        return self._request(
            "GET", "/fapi/v3/multiAssetsMargin", signed=True, params={}
        )

    def set_multi_assets_mode(self, enabled: bool) -> Any:
        params = {"multiAssetsMargin": "true" if enabled else "false"}
        return self._request(
            "POST", "/fapi/v3/multiAssetsMargin", signed=True, params=params
        )

    def asset_exchange(self) -> Any:
        return self._request(
            "POST", "/fapi/v3/assetExchange", signed=True, params={}
        )

    def modify_position_margin(
        self,
        symbol: str,
        amount: float,
        type: int = 1,
        position_side: Optional[str] = None,
        client_tran_id: Optional[str] = None,
    ) -> Any:
        if type not in (1, 2):
            raise ValueError(f"type must be 1 (add) or 2 (reduce); got {type!r}")
        params: Dict[str, Any] = {
            "symbol": symbol,
            "amount": str(amount),
            "type": str(type),
        }
        if position_side:
            params["positionSide"] = position_side.upper()
        if client_tran_id:
            params["clientTranId"] = client_tran_id
        return self._request(
            "POST", "/fapi/v3/positionMargin", signed=True, params=params
        )

    def get_position_margin_history(
        self,
        symbol: str,
        type: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol, "limit": str(limit)}
        if type is not None:
            params["type"] = str(type)
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        return self._request(
            "GET", "/fapi/v3/positionMargin/history", signed=True, params=params
        )

    def modify_order(
        self,
        symbol: str,
        quantity: float,
        price: float,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        side: Optional[str] = None,
    ) -> Any:
        if order_id is None and not orig_client_order_id:
            raise ValueError(
                "modify_order requires either order_id or orig_client_order_id"
            )
        if quantity is None or price is None:
            raise ValueError(
                "modify_order requires both quantity and price"
            )
        if side is not None and side.upper() not in ("BUY", "SELL"):
            raise ValueError(f"side must be BUY or SELL; got {side!r}")
        params: Dict[str, Any] = {
            "symbol": symbol,
            "quantity": str(quantity),
            "price": str(price),
        }
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if side is not None:
            params["side"] = side.upper()
        return self._request("PUT", "/fapi/v3/order", signed=True, params=params)

    def get_adl_quantile(self, symbol: Optional[str] = None) -> Any:
        params: Dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        return self._request(
            "GET", "/fapi/v3/adlQuantile", signed=True, params=params
        )

    def get_force_orders(
        self,
        symbol: Optional[str] = None,
        auto_close_type: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 50,
    ) -> Any:
        if auto_close_type not in (None, "LIQUIDATION", "ADL"):
            raise ValueError(
                "auto_close_type must be LIQUIDATION or ADL; "
                f"got {auto_close_type!r}"
            )
        limit = max(1, min(100, int(limit)))
        params: Dict[str, Any] = {"limit": str(limit)}
        if symbol:
            params["symbol"] = symbol
        if auto_close_type:
            params["autoCloseType"] = auto_close_type
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        return self._request(
            "GET", "/fapi/v3/forceOrders", signed=True, params=params
        )

    def get_remaining_openable_notional(self, symbol: str, leverage: int) -> Any:
        if leverage <= 0:
            raise ValueError(f"leverage must be a positive integer; got {leverage!r}")
        params = {"symbol": symbol, "leverage": str(leverage)}
        return self._request(
            "GET",
            "/fapi/v3/remainingOpenableNotionalValue",
            signed=False,
            params=params,
        )

    def asset_transfer(
        self,
        asset: str,
        amount: float,
        kind_type: str,
        client_tran_id: str,
        recv_window: Optional[int] = None,
    ) -> Any:
        """kindType: FUTURE_SPOT (futures to spot), SPOT_FUTURE (spot to futures)"""
        params = {
            "asset": asset,
            "amount": str(amount),
            "kindType": kind_type,
            "clientTranId": client_tran_id,
        }
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("POST", "/fapi/v3/asset/wallet/transfer", signed=True, params=params)
