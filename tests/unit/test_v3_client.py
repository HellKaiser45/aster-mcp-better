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

    def get(self, url, params=None, timeout=None, **kwargs):
        self.captured.append(("GET", url, params))
        return self.response

    def request(self, method, url, data=None, timeout=None, **kwargs):
        self.captured.append((method, url, data))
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


def test_signed_get_transmits_exact_signed_string():
    client = _make_client()
    signed = _spy_signed(client)
    client.get_account_info()
    method, _url, transmitted = client.session.captured[0]
    assert method == "GET"
    assert isinstance(transmitted, str)
    assert transmitted == signed[0]


def test_signed_post_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.create_order("ASTERUSDT", "BUY", "MARKET", quantity=1)
    method, _url, transmitted = client.session.captured[0]
    assert method == "POST"
    assert isinstance(transmitted, str)
    assert transmitted == signed[0]


def test_signed_delete_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.cancel_order("ASTERUSDT", order_id=123)
    method, _url, transmitted = client.session.captured[0]
    assert method == "DELETE"
    assert transmitted == signed[0]


def test_signed_put_transmits_exact_signed_string_as_data():
    client = _make_client()
    signed = _spy_signed(client)
    client.modify_batch_orders([{"symbol": "ASTERUSDT", "orderId": "1"}])
    method, _url, transmitted = client.session.captured[0]
    assert method == "PUT"
    assert transmitted == signed[0]


def test_unsigned_call_passes_plain_dict():
    client = _make_client()
    client.get_book_ticker("ASTERUSDT")
    _method, _url, transmitted = client.session.captured[0]
    assert isinstance(transmitted, dict)
    assert transmitted == {"symbol": "ASTERUSDT"}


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
    _method, url, _payload = client.session.captured[0]
    assert url.endswith("/fapi/v3/leverageBrackets")


def test_get_leverage_bracket_alias_same_plural_path():
    client = _make_client()
    client.get_leverage_bracket()
    _method, url, _payload = client.session.captured[0]
    assert url.endswith("/fapi/v3/leverageBrackets")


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
