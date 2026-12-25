"""Aster Spot API V3 client (EIP-712 key signature).

Talks to the Aster spot API on https://sapi.asterdex.com using the same
EIP-712 key-signature scheme as the futures V3 client. All endpoints live
under ``/api/v3/``.

Auth parameters: signer (API wallet address), nonce (microsecond timestamp),
signature. Unlike futures, the spot signed request example signs and sends
only ``nonce`` + ``signer`` -- there is NO ``user`` parameter in the spot
signing example. This client therefore defaults to ``include_user=False``;
the ``include_user`` flag lets a caller opt back in.

Note on spot order placement: ``timeInForce=FOK`` is not supported by spot
(``POST /api/v3/order`` returns ``-1115 INVALID_TIF`` regardless of order
type). This client does not enforce that; it is documented here only.

Reference: artifacts/aster-docs/spot-v3.md
"""

import json
import urllib.parse
import requests
from typing import Any, Dict, List, Optional

from . import __version__
from .signing import EIP712Signer


def _spot_base_url(futures_base: str) -> str:
    """derive the spot base_url from the futures base_url"""
    if "fapi" in futures_base:
        return futures_base.replace("fapi", "sapi")
    return "https://sapi.asterdex.com"


class AsterSpotClientV3:
    """Aster Spot V3 client (EIP-712 key signature)."""

    def __init__(
        self,
        user: Optional[str],
        signer: str,
        private_key: str,
        base_url: str = "https://sapi.asterdex.com",
        include_user: bool = False,
    ) -> None:
        self._signer = EIP712Signer(signer=signer, private_key=private_key, user=user)
        self.user = self._signer.user
        self.signer = self._signer.signer
        self.include_user = include_user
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
    ) -> Any:
        url = f"{self.base_url}{endpoint}"
        params = dict(params or {})
        method = method.upper()

        if signed:
            payload: Any = self._signer.sign_params(
                params, include_user=self.include_user
            )
        else:
            payload = params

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
        elif method in ("POST", "PUT", "DELETE"):
            resp = self.session.request(
                method,
                url,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=30,
            )
        else:
            raise ValueError(f"Unsupported method: {method}")

        if resp.status_code >= 400:
            raise RuntimeError(
                f"Aster Spot API {resp.status_code} on {method} {endpoint}: "
                f"{resp.text[:500]}"
            )
        return resp.json()

    # ---------- public market data ----------
    def ping(self) -> Dict:
        return self._request("GET", "/api/v3/ping")

    def get_server_time(self) -> Dict:
        return self._request("GET", "/api/v3/time")

    def get_exchange_info(self, symbol: Optional[str] = None) -> Dict:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/api/v3/exchangeInfo", params=params)

    def get_order_book(self, symbol: str, limit: int = 100) -> Dict:
        return self._request(
            "GET", "/api/v3/depth", params={"symbol": symbol, "limit": limit}
        )

    def get_trades(self, symbol: str, limit: int = 500) -> List[Dict]:
        return self._request(
            "GET", "/api/v3/trades", params={"symbol": symbol, "limit": limit}
        )

    def get_historical_trades(
        self,
        symbol: str,
        limit: int = 500,
        from_id: Optional[int] = None,
    ) -> List[Dict]:
        params: Dict[str, Any] = {"symbol": symbol, "limit": limit}
        if from_id is not None:
            params["fromId"] = from_id
        return self._request("GET", "/api/v3/historicalTrades", params=params)

    def get_agg_trades(
        self,
        symbol: str,
        from_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> List[Dict]:
        params: Dict[str, Any] = {"symbol": symbol, "limit": limit}
        if from_id is not None:
            params["fromId"] = from_id
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._request("GET", "/api/v3/aggTrades", params=params)

    def get_klines(
        self,
        symbol: str,
        interval: str,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
    ) -> List[List]:
        params: Dict[str, Any] = {
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        }
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return self._request("GET", "/api/v3/klines", params=params)

    def get_24hr_ticker(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/api/v3/ticker/24hr", params=params)

    def get_symbol_price(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/api/v3/ticker/price", params=params)

    def get_book_ticker(self, symbol: Optional[str] = None) -> Any:
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/api/v3/ticker/bookTicker", params=params)

    def get_commission_rate(self, symbol: str) -> Any:
        return self._request(
            "GET", "/api/v3/commissionRate", params={"symbol": symbol}
        )

    # ---------- account ----------
    def get_account(self, recv_window: Optional[int] = None) -> Any:
        params: Dict[str, Any] = {}
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/api/v3/account", signed=True, params=params)

    # ---------- orders (signed) ----------
    def create_order(
        self,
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
        recv_window: Optional[int] = None,
    ) -> Any:
        """Place a spot order.

        Per-type mandatory parameters (per the doc):
          LIMIT: timeInForce, quantity, price
          MARKET: quantity or quoteOrderQty
          STOP / TAKE_PROFIT: quantity, price, stopPrice
          STOP_MARKET / TAKE_PROFIT_MARKET: quantity, stopPrice

        Only optional parameters that were actually provided are sent. Note
        that ``FOK`` is rejected on spot (``-1115 INVALID_TIF``); it is not
        enforced here.
        """
        params: Dict[str, Any] = {
            "symbol": symbol,
            "side": side.upper(),
            "type": order_type.upper(),
        }
        if quantity is not None:
            params["quantity"] = str(quantity)
        if quote_order_qty is not None:
            params["quoteOrderQty"] = str(quote_order_qty)
        if price is not None:
            params["price"] = str(price)
        if stop_price is not None:
            params["stopPrice"] = str(stop_price)
        if time_in_force is not None:
            params["timeInForce"] = time_in_force
        if new_client_order_id:
            params["newClientOrderId"] = new_client_order_id
        if self_trading_protection_mode is not None:
            params["selfTradingProtectionMode"] = str(
                self_trading_protection_mode
            )
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("POST", "/api/v3/order", signed=True, params=params)

    def cancel_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "DELETE", "/api/v3/order", signed=True, params=params
        )

    def cancel_all_orders(
        self,
        symbol: str,
        order_id_list: Optional[Any] = None,
        orig_client_order_id_list: Optional[Any] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol}
        if order_id_list:
            params["orderIdList"] = (
                json.dumps(order_id_list, separators=(",", ":"))
                if isinstance(order_id_list, (list, tuple))
                else order_id_list
            )
        if orig_client_order_id_list:
            params["origClientOrderIdList"] = (
                json.dumps(orig_client_order_id_list, separators=(",", ":"))
                if isinstance(orig_client_order_id_list, (list, tuple))
                else orig_client_order_id_list
            )
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "DELETE", "/api/v3/allOpenOrders", signed=True, params=params
        )

    def get_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request("GET", "/api/v3/order", signed=True, params=params)

    def get_open_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"symbol": symbol}
        if order_id is not None:
            params["orderId"] = str(order_id)
        if orig_client_order_id:
            params["origClientOrderId"] = orig_client_order_id
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "GET", "/api/v3/openOrder", signed=True, params=params
        )

    def get_open_orders(
        self,
        symbol: Optional[str] = None,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {}
        if symbol:
            params["symbol"] = symbol
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "GET", "/api/v3/openOrders", signed=True, params=params
        )

    def get_all_orders(
        self,
        symbol: Optional[str] = None,
        order_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 500,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"limit": str(limit)}
        if symbol:
            params["symbol"] = symbol
        if order_id is not None:
            params["orderId"] = str(order_id)
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "GET", "/api/v3/allOrders", signed=True, params=params
        )

    def get_user_trades(
        self,
        symbol: Optional[str] = None,
        order_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        from_id: Optional[int] = None,
        limit: int = 500,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"limit": str(limit)}
        if symbol:
            params["symbol"] = symbol
        if order_id is not None:
            params["orderId"] = str(order_id)
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        if from_id is not None:
            params["fromId"] = str(from_id)
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "GET", "/api/v3/userTrades", signed=True, params=params
        )

    def get_transaction_history(
        self,
        asset: Optional[str] = None,
        type: Optional[str] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 100,
        recv_window: Optional[int] = None,
    ) -> Any:
        params: Dict[str, Any] = {"limit": str(limit)}
        if asset:
            params["asset"] = asset
        if type:
            params["type"] = type
        if start_time is not None:
            params["startTime"] = str(start_time)
        if end_time is not None:
            params["endTime"] = str(end_time)
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "GET", "/api/v3/transactionHistory", signed=True, params=params
        )

    def asset_transfer(
        self,
        asset: str,
        amount: float,
        kind_type: str,
        client_tran_id: str,
        recv_window: Optional[int] = None,
    ) -> Any:
        """kindType: FUTURE_SPOT(futures to spot), SPOT_FUTURE(spot to futures)"""
        params: Dict[str, Any] = {
            "asset": asset,
            "amount": str(amount),
            "kindType": kind_type,
            "clientTranId": client_tran_id,
        }
        if recv_window is not None:
            params["recvWindow"] = str(recv_window)
        return self._request(
            "POST", "/api/v3/asset/wallet/transfer", signed=True, params=params
        )

    # ---------- user data stream listen key ----------
    def create_listen_key(self) -> Any:
        return self._request("POST", "/api/v3/listenKey", signed=True)

    def keepalive_listen_key(self) -> Any:
        return self._request("PUT", "/api/v3/listenKey", signed=True)

    def close_listen_key(self) -> Any:
        return self._request("DELETE", "/api/v3/listenKey", signed=True)
