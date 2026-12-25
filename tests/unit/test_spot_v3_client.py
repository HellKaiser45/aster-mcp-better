"""Unit tests for AsterSpotClientV3 using a fake session (no network, no real keys)."""

import inspect
import urllib.parse

import pytest

import aster_mcp.spot_v3_client as spot_v3
from aster_mcp.spot_v3_client import AsterSpotClientV3, _spot_base_url

TEST_KEY = "0x" + "11" * 32
TEST_SIGNER = "0x" + "bb" * 20
TEST_USER = "0x" + "aa" * 20


class _FakeResponse:
    def __init__(self, status_code=200, text="{}", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data if json_data is not None else {"ok": True}

    def json(self):
        return self._json


class _FakeSession:
    def __init__(self, response=None):
        self.headers = {}
        self.captured = []
        self.response = response or _FakeResponse()

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.captured.append(("GET", url, params, headers))
        return self.response

    def request(
        self, method, url, data=None, timeout=None, headers=None, **kwargs
    ):
        self.captured.append((method, url, data, headers))
        return self.response


def _make_client(fake=None, include_user=False):
    client = AsterSpotClientV3(
        user=TEST_USER,
        signer=TEST_SIGNER,
        private_key=TEST_KEY,
        include_user=include_user,
    )
    client.session = fake or _FakeSession()
    return client


def _spy_signed(client):
    signed = []
    real = client._signer.sign_params

    def spy(params, **kwargs):
        s = real(params, **kwargs)
        signed.append(s)
        return s

    client._signer.sign_params = spy
    return signed


def _split_signed(signed_string):
    encoded, sig = signed_string.rsplit("&signature=", 1)
    return encoded, sig


def _param_keys(signed_string):
    encoded, _ = _split_signed(signed_string)
    return [k for k, _ in urllib.parse.parse_qsl(encoded)]


def _param_values(signed_string):
    encoded, _ = _split_signed(signed_string)
    return dict(urllib.parse.parse_qsl(encoded))


# ---------- path / module-level checks ----------
def test_no_api_v1_in_module_source():
    src = inspect.getsource(spot_v3)
    assert "/api/v1" not in src


def test_all_requests_use_api_v3_paths():
    client = _make_client()
    # exercise every endpoint group that the tool layer calls
    client.ping()
    client.get_server_time()
    client.get_exchange_info("ASTERUSDT")
    client.get_order_book("ASTERUSDT")
    client.get_trades("ASTERUSDT")
    client.get_historical_trades("ASTERUSDT")
    client.get_agg_trades("ASTERUSDT")
    client.get_klines("ASTERUSDT", "1m")
    client.get_24hr_ticker("ASTERUSDT")
    client.get_symbol_price("ASTERUSDT")
    client.get_book_ticker("ASTERUSDT")
    client.get_commission_rate("ASTERUSDT")
    client.get_account()
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1)
    client.cancel_order("ASTERUSDT", order_id=1)
    client.cancel_all_orders("ASTERUSDT")
    client.get_order("ASTERUSDT", order_id=1)
    client.get_open_order("ASTERUSDT", order_id=1)
    client.get_open_orders("ASTERUSDT")
    client.get_all_orders("ASTERUSDT")
    client.get_user_trades("ASTERUSDT")
    client.get_transaction_history()
    client.asset_transfer("USDT", 1, "FUTURE_SPOT", "cid")
    client.create_listen_key()
    client.keepalive_listen_key()
    client.close_listen_key()

    assert client.session.captured
    for _method, url, _payload, _headers in client.session.captured:
        assert "/api/v3/" in url
        assert "/api/v1" not in url


def test_spot_base_url_helper_maps_fapi_to_sapi():
    assert _spot_base_url("https://fapi.asterdex.com") == "https://sapi.asterdex.com"


def test_spot_base_url_helper_defaults_when_no_fapi():
    assert _spot_base_url("https://example.com") == "https://sapi.asterdex.com"


# ---------- session-level headers ----------
def test_session_has_no_content_type_header():
    client = AsterSpotClientV3(
        user=TEST_USER,
        signer=TEST_SIGNER,
        private_key=TEST_KEY,
    )
    assert "Content-Type" not in client.session.headers
    assert "User-Agent" in client.session.headers


# ---------- transmit semantics ----------
def test_signed_get_transmits_exact_signed_string_in_url():
    client = _make_client()
    signed = _spy_signed(client)
    client.get_account()
    method, url, body, headers = client.session.captured[0]
    assert method == "GET"
    assert body is None
    assert headers is not None
    assert "Content-Type" not in headers
    assert signed[0] in url
    _base, query = url.split("?", 1)
    assert query == signed[0]
    assert "&signature=" in url


def test_signed_get_query_is_verbatim_signed_string():
    client = _make_client()
    signed = _spy_signed(client)
    client.get_account()
    _method, url, _body, _headers = client.session.captured[0]
    _base, query = url.split("?", 1)
    assert query == signed[0]


def test_unsigned_get_carries_no_content_type_and_no_body():
    client = _make_client()
    client.ping()
    method, url, body, headers = client.session.captured[0]
    assert method == "GET"
    assert body is None
    assert url.endswith("/api/v3/ping")
    assert "?" not in url
    assert headers is not None
    assert "Content-Type" not in headers


def test_signed_post_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1)
    method, _url, transmitted, headers = client.session.captured[0]
    assert method == "POST"
    assert isinstance(transmitted, str)
    assert transmitted == signed[0]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"


def test_signed_delete_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.cancel_order("ASTERUSDT", order_id=123)
    method, _url, transmitted, headers = client.session.captured[0]
    assert method == "DELETE"
    assert transmitted == signed[0]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"


def test_signed_put_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.keepalive_listen_key()
    method, _url, transmitted, headers = client.session.captured[0]
    assert method == "PUT"
    assert transmitted == signed[0]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"


def test_unsigned_calls_pass_plain_dict_without_auth():
    client = _make_client()
    calls = [
        client.ping,
        lambda: client.get_klines("ASTERUSDT", "1m"),
        lambda: client.get_order_book("ASTERUSDT"),
        lambda: client.get_24hr_ticker("ASTERUSDT"),
    ]
    for call in calls:
        call()
    assert len(client.session.captured) == 4
    for _method, url, body, headers in client.session.captured:
        assert body is None
        assert "Content-Type" not in headers
        query = url.split("?", 1)[1] if "?" in url else ""
        assert "signature=" not in query
        assert "nonce=" not in query


def test_unsigned_ping_sends_no_query_string():
    client = _make_client()
    client.ping()
    _method, url, body, _headers = client.session.captured[0]
    assert body is None
    assert url.endswith("/api/v3/ping")


# ---------- include_user nuance ----------
def test_default_include_user_false_omits_user():
    client = _make_client()
    signed = _spy_signed(client)
    client.get_account()
    keys = _param_keys(signed[0])
    assert "signer" in keys
    assert "nonce" in keys
    assert "signature" in signed[0]
    assert "user" not in keys
    assert "user=" not in _split_signed(signed[0])[0]


def test_include_user_true_adds_user():
    client = _make_client(include_user=True)
    signed = _spy_signed(client)
    client.get_account()
    keys = _param_keys(signed[0])
    assert "user" in keys


# ---------- create_order rules ----------
def test_create_order_market_omits_time_in_force():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1)
    keys = _param_keys(signed[0])
    assert "timeInForce" not in keys


def test_create_order_limit_includes_time_in_force_gtc():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "LIMIT", quantity=1, price=10, time_in_force="GTC"
    )
    values = _param_values(signed[0])
    assert values["timeInForce"] == "GTC"


def test_create_order_quantity_and_quote_qty_only_when_provided():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quote_order_qty=100)
    keys = _param_keys(signed[0])
    assert "quoteOrderQty" in keys
    assert "quantity" not in keys


def test_create_order_omits_unprovided_optional_params():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "LIMIT", quantity=1, price=10)
    keys = _param_keys(signed[0])
    assert "quoteOrderQty" not in keys
    assert "stopPrice" not in keys
    assert "newClientOrderId" not in keys
    assert "selfTradingProtectionMode" not in keys


# ---------- error handling ----------
def test_http_400_raises_runtime_error_with_body():
    body = '{"code": -1121, "msg": "Invalid symbol."}'
    fake = _FakeSession(_FakeResponse(status_code=400, text=body))
    client = _make_client(fake)
    with pytest.raises(RuntimeError) as exc:
        client.get_account()
    msg = str(exc.value)
    assert "400" in msg
    assert body in msg
