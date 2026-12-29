"""Unit tests for AsterClientV3 using a fake session (no network, no real keys)."""

import json
import urllib.parse

import pytest

from aster_mcp.v3_client import AsterClientV3

TEST_KEY = "0x" + "22" * 32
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


def _make_client(fake=None):
    client = AsterClientV3(
        user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY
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


def _param_keys(signed_string):
    encoded = signed_string.rsplit("&signature=", 1)[0]
    return [k for k, _ in urllib.parse.parse_qsl(encoded)]


def _param_values(signed_string):
    encoded = signed_string.rsplit("&signature=", 1)[0]
    return dict(urllib.parse.parse_qsl(encoded))


def test_session_has_no_content_type_header():
    client = AsterClientV3(
        user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY
    )
    assert "Content-Type" not in client.session.headers
    assert "User-Agent" in client.session.headers


def test_signed_get_transmits_exact_signed_string_in_url():
    client = _make_client()
    signed = _spy_signed(client)
    client.get_account_info()
    method, url, body, headers = client.session.captured[0]
    assert method == "GET"
    assert body is None
    assert headers is not None
    assert "Content-Type" not in headers
    assert signed[0] in url
    assert "&signature=" in url
    _base, query = url.split("?", 1)
    assert query == signed[0]


def test_unsigned_get_carries_no_content_type_and_no_body():
    client = _make_client()
    client.ping()
    method, url, body, headers = client.session.captured[0]
    assert method == "GET"
    assert body is None
    assert url.endswith("/fapi/v3/ping")
    assert "?" not in url
    assert headers is not None
    assert "Content-Type" not in headers


def test_unsigned_get_appends_query_string():
    client = _make_client()
    client.get_book_ticker("ASTERUSDT")
    method, url, body, headers = client.session.captured[0]
    assert method == "GET"
    assert body is None
    assert "symbol=ASTERUSDT" in url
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
    client.modify_batch_orders([{"symbol": "ASTERUSDT", "orderId": "1"}])
    method, _url, transmitted, headers = client.session.captured[0]
    assert method == "PUT"
    assert transmitted == signed[0]
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"


def test_http_400_raises_runtime_error_with_body():
    body = '{"code": -1000, "msg": "exchange rejected"}'
    fake = _FakeSession(_FakeResponse(status_code=400, text=body))
    client = _make_client(fake)
    with pytest.raises(RuntimeError) as exc:
        client.get_account_info()
    msg = str(exc.value)
    assert "400" in msg
    assert body in msg


def test_create_order_market_omits_time_in_force():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1)
    keys = _param_keys(signed[0])
    assert "timeInForce" not in keys


def test_create_order_limit_includes_time_in_force_gtc():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "LIMIT", quantity=1, price=10)
    values = _param_values(signed[0])
    assert values["timeInForce"] == "GTC"


def test_create_order_close_position_omits_quantity_and_reduce_only():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "STOP_MARKET",
        close_position=True, stop_price=100, reduce_only=True,
    )
    keys = _param_keys(signed[0])
    assert "quantity" not in keys
    assert "reduceOnly" not in keys
    values = _param_values(signed[0])
    assert values["closePosition"] == "true"


def test_create_order_close_position_rejects_limit():
    client = _make_client()
    with pytest.raises(ValueError):
        client.create_order(
            "ASTERUSDT", "BUY", "LIMIT", price=10, close_position=True
        )


def test_create_order_reduce_only_false_omits_param():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1, reduce_only=False)
    keys = _param_keys(signed[0])
    assert "reduceOnly" not in keys


def test_get_leverage_brackets_plural_path():
    client = _make_client()
    client.get_leverage_brackets()
    _method, url, _payload, _headers = client.session.captured[0]
    assert urllib.parse.urlparse(url).path.endswith("/fapi/v3/leverageBrackets")


def test_place_batch_orders_sends_json_array_string():
    client = _make_client()
    signed = _spy_signed(client)
    orders = [
        {"symbol": "ASTERUSDT", "type": "LIMIT", "side": "BUY",
         "timeInForce": "GTC", "quantity": "20", "price": "0.5"},
    ]
    client.place_batch_orders(orders)
    values = _param_values(signed[0])
    expected = json.dumps(orders, separators=(",", ":"))
    assert values["batchOrders"] == expected
    assert json.loads(values["batchOrders"]) == orders


def test_create_order_peg_limit_price_zero_accepted():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "LIMIT",
        quantity=1, price=0, peg_price_type="QUEUE_1",
    )
    values = _param_values(signed[0])
    assert values["pegPriceType"] == "QUEUE_1"
    assert values["price"] == "0"


def test_create_order_peg_nonzero_price_rejected_without_http():
    client = _make_client()
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "ASTERUSDT", "BUY", "LIMIT",
            quantity=1, price=10, peg_price_type="QUEUE_1",
        )
    msg = str(exc.value)
    assert "price" in msg
    assert "0" in msg
    assert client.session.captured == []


def test_create_order_peg_on_market_rejected_without_http():
    client = _make_client()
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "ASTERUSDT", "BUY", "MARKET",
            quantity=1, peg_price_type="QUEUE_1",
        )
    msg = str(exc.value)
    assert "pegPriceType" in msg
    assert client.session.captured == []


def test_create_order_stp_mode_forwarded():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "LIMIT",
        quantity=1, price=10, stp_mode="EXPIRE_TAKER",
    )
    assert _param_values(signed[0])["stpMode"] == "EXPIRE_TAKER"


def test_create_order_stp_mode_invalid_rejected_without_http():
    client = _make_client()
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "ASTERUSDT", "BUY", "LIMIT",
            quantity=1, price=10, stp_mode="CANCEL_ALL",
        )
    assert "stpMode" in str(exc.value)
    assert client.session.captured == []


def test_create_order_new_order_resp_type_forwarded():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "LIMIT",
        quantity=1, price=10, new_order_resp_type="RESULT",
    )
    assert _param_values(signed[0])["newOrderRespType"] == "RESULT"


def test_create_order_new_order_resp_type_invalid_rejected_without_http():
    client = _make_client()
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "ASTERUSDT", "BUY", "LIMIT",
            quantity=1, price=10, new_order_resp_type="FULL",
        )
    assert "newOrderRespType" in str(exc.value)
    assert client.session.captured == []


def test_create_order_invalid_combination_issues_no_http_call():
    client = _make_client()
    with pytest.raises(ValueError) as exc:
        client.create_order(
            "ASTERUSDT", "BUY", "LIMIT",
            quantity=1, price=10, time_in_force=None,
        )
    assert "timeInForce" in str(exc.value)
    assert client.session.captured == []


def test_create_order_callback_rate_5_accepted_on_order_endpoint():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order(
        "ASTERUSDT", "BUY", "TRAILING_STOP_MARKET", callback_rate=5,
    )
    assert _param_values(signed[0])["callbackRate"] == "5"


def test_batch_orders_callback_rate_5_rejected_without_http():
    client = _make_client()
    orders = [
        {
            "symbol": "ASTERUSDT", "side": "BUY",
            "type": "TRAILING_STOP_MARKET", "callbackRate": "5",
        }
    ]
    with pytest.raises(ValueError) as exc:
        client.place_batch_orders(orders)
    assert "callbackRate" in str(exc.value)
    assert client.session.captured == []


def test_batch_orders_callback_rate_4_accepted():
    client = _make_client()
    signed = _spy_signed(client)
    orders = [
        {
            "symbol": "ASTERUSDT", "side": "BUY",
            "type": "TRAILING_STOP_MARKET", "callbackRate": "4",
        }
    ]
    client.place_batch_orders(orders)
    values = _param_values(signed[0])
    assert json.loads(values["batchOrders"])[0]["callbackRate"] == "4"


def test_place_strategy_order_invalid_leg_issues_no_http_call():
    client = _make_client()
    legs = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": "ASTERUSDT",
            "side": "BUY",
            "type": "MARKET",
            "quantity": "1",
        }
    ]
    with pytest.raises(ValueError) as exc:
        client.place_strategy_order("OTO", legs)
    assert "subOrderList" in str(exc.value)
    assert client.session.captured == []
