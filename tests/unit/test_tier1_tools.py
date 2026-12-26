"""Unit tests: tier-1 trading control + risk tools. No network; client mocked."""

import urllib.parse

import pytest

from aster_mcp.v3_client import AsterClientV3
from aster_mcp.signing import EIP712Signer
from aster_mcp.tools import AsterMCPTools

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


class _EmptyResponse:
    """Response with an empty body: json() must not be called."""

    def __init__(self):
        self.status_code = 200
        self.text = ""

    def json(self):
        raise ValueError("empty body should not be JSON-decoded")


class _FakeSession:
    def __init__(self, response=None):
        self.headers = {}
        self.captured = []
        self.response = response or _FakeResponse()

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.captured.append(("GET", url, params, headers))
        return self.response

    def request(self, method, url, data=None, timeout=None, headers=None, **kwargs):
        self.captured.append((method, url, data, headers))
        return self.response


def _make_client(response=None):
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    client.session = _FakeSession(response)
    return client


def _path(url):
    return urllib.parse.urlparse(url).path


def _signed_params(signed_string):
    encoded = signed_string.rsplit("&signature=", 1)[0]
    return dict(urllib.parse.parse_qsl(encoded))


def _assert_call(client, method, path, signed):
    captured = client.session.captured
    assert len(captured) == 1
    m, url, data, _headers = captured[0]
    assert m == method
    assert _path(url) == path
    if signed:
        if method == "GET":
            assert "signature=" in url
        else:
            assert isinstance(data, str) and "signature=" in data
    else:
        assert "signature=" not in url
        assert data is None


# --- each client method: right METHOD + PATH + signed flag ----------------

def test_noop_explicit_nonce_post_signed():
    c = _make_client()
    c.noop(nonce=123456)
    _assert_call(c, "POST", "/fapi/v3/noop", True)
    values = _signed_params(c.session.captured[0][2])
    assert values["nonce"] == "123456"


def test_get_multi_assets_mode_get_signed():
    c = _make_client()
    c.get_multi_assets_mode()
    _assert_call(c, "GET", "/fapi/v3/multiAssetsMargin", True)


def test_set_multi_assets_mode_post_signed():
    c = _make_client()
    c.set_multi_assets_mode(True)
    _assert_call(c, "POST", "/fapi/v3/multiAssetsMargin", True)


def test_set_multi_assets_mode_sends_literal_strings():
    c = _make_client()
    c.set_multi_assets_mode(True)
    values = _signed_params(c.session.captured[0][2])
    assert values["multiAssetsMargin"] == "true"

    c2 = _make_client()
    c2.set_multi_assets_mode(False)
    values2 = _signed_params(c2.session.captured[0][2])
    assert values2["multiAssetsMargin"] == "false"


def test_asset_exchange_post_signed():
    c = _make_client()
    c.asset_exchange()
    _assert_call(c, "POST", "/fapi/v3/assetExchange", True)


def test_modify_position_margin_post_signed():
    c = _make_client()
    c.modify_position_margin("BTCUSDT", 100, type=1)
    _assert_call(c, "POST", "/fapi/v3/positionMargin", True)
    values = _signed_params(c.session.captured[0][2])
    assert values["symbol"] == "BTCUSDT"
    assert values["amount"] == "100"
    assert values["type"] == "1"


def test_get_position_margin_history_get_signed():
    c = _make_client()
    c.get_position_margin_history("BTCUSDT", type=2, limit=100)
    _assert_call(c, "GET", "/fapi/v3/positionMargin/history", True)
    signed_string = c.session.captured[0][1].split("?", 1)[1]
    params = _signed_params(signed_string)
    assert params["type"] == "2"
    assert params["limit"] == "100"


def test_modify_order_put_signed():
    c = _make_client()
    c.modify_order("BTCUSDT", 1, 100, order_id=55)
    _assert_call(c, "PUT", "/fapi/v3/order", True)
    values = _signed_params(c.session.captured[0][2])
    assert values["orderId"] == "55"
    assert values["quantity"] == "1"
    assert values["price"] == "100"


def test_get_adl_quantile_get_signed():
    c = _make_client()
    c.get_adl_quantile("BTCUSDT")
    _assert_call(c, "GET", "/fapi/v3/adlQuantile", True)


def test_get_force_orders_get_signed():
    c = _make_client()
    c.get_force_orders(symbol="BTCUSDT")
    _assert_call(c, "GET", "/fapi/v3/forceOrders", True)


def test_get_remaining_openable_notional_public_unsigned():
    c = _make_client()
    c.get_remaining_openable_notional("BTCUSDT", 20)
    _assert_call(c, "GET", "/fapi/v3/remainingOpenableNotionalValue", False)
    url = c.session.captured[0][1]
    assert "signature" not in url
    assert "nonce" not in url
    qs = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
    assert qs["symbol"] == "BTCUSDT"
    assert qs["leverage"] == "20"


# --- validation -----------------------------------------------------------

def test_modify_order_requires_order_id_or_client_id():
    c = _make_client()
    with pytest.raises(ValueError):
        c.modify_order("BTCUSDT", 1, 100)


def test_modify_order_requires_quantity_and_price():
    c = _make_client()
    with pytest.raises(ValueError):
        c.modify_order("BTCUSDT", None, 100, order_id=1)
    with pytest.raises(ValueError):
        c.modify_order("BTCUSDT", 1, None, order_id=1)


def test_modify_order_rejects_bad_side():
    c = _make_client()
    with pytest.raises(ValueError):
        c.modify_order("BTCUSDT", 1, 100, order_id=1, side="HOLD")


def test_modify_position_margin_rejects_type_3():
    c = _make_client()
    with pytest.raises(ValueError):
        c.modify_position_margin("BTCUSDT", 10, type=3)


def test_force_orders_rejects_bad_auto_close_type():
    c = _make_client()
    with pytest.raises(ValueError):
        c.get_force_orders(symbol="BTCUSDT", auto_close_type="MARGIN")


def test_force_orders_clamps_limit():
    c = _make_client()
    c.get_force_orders(symbol="BTCUSDT", limit=500)
    signed_string = c.session.captured[0][1].split("?", 1)[1]
    assert _signed_params(signed_string)["limit"] == "100"

    c2 = _make_client()
    c2.get_force_orders(symbol="BTCUSDT", limit=0)
    signed_string2 = c2.session.captured[0][1].split("?", 1)[1]
    assert _signed_params(signed_string2)["limit"] == "1"


def test_remaining_openable_notional_rejects_nonpositive_leverage():
    c = _make_client()
    with pytest.raises(ValueError):
        c.get_remaining_openable_notional("BTCUSDT", 0)
    with pytest.raises(ValueError):
        c.get_remaining_openable_notional("BTCUSDT", -5)


# --- empty-body tolerance ------------------------------------------------

def test_asset_exchange_empty_body_returns_empty_dict():
    c = _make_client(_EmptyResponse())
    assert c.asset_exchange() == {}


# --- nonce handling ------------------------------------------------------

def test_noop_without_argument_reuses_last_nonce():
    c = _make_client()
    c.get_account_info()
    prior_nonce = c._signer.last_nonce
    assert prior_nonce is not None
    c.noop()
    values = _signed_params(c.session.captured[1][2])
    assert values["nonce"] == str(prior_nonce)
    assert c._signer.last_nonce == prior_nonce


def test_last_nonce_none_on_fresh_signer():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    assert signer.last_nonce is None


# --- tools layer delegation ----------------------------------------------

class _ConfigManager:
    def get_account(self, account_id):
        return {}

    def list_accounts(self):
        return {}


class _RecordingClient:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def _rec(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return {"method": name}

        return _rec


def _tools_with_client(fake):
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: fake
    return tools


def test_tools_modify_order_delegates_with_normalized_symbol():
    fake = _RecordingClient()
    tools = _tools_with_client(fake)
    tools.modify_order("main", "BTC/USDT", 2, 100, order_id=9, side="buy")
    name, args, kwargs = fake.calls[0]
    assert name == "modify_order"
    assert args[0] == "BTCUSDT"
    assert args[1] == 2
    assert args[2] == 100
    assert kwargs["order_id"] == 9
    assert kwargs["side"] == "buy"


def test_tools_set_multi_assets_mode_delegates():
    fake = _RecordingClient()
    tools = _tools_with_client(fake)
    tools.set_multi_assets_mode("main", True)
    name, args, _kwargs = fake.calls[0]
    assert name == "set_multi_assets_mode"
    assert args == (True,)


def test_tools_get_remaining_openable_notional_uses_public_client():
    tools = AsterMCPTools(_ConfigManager())
    captured = {}

    class _Pub:
        def get_remaining_openable_notional(self, symbol, leverage):
            captured["symbol"] = symbol
            captured["leverage"] = leverage
            return {}

    tools._public_futures = lambda: _Pub()
    tools.get_remaining_openable_notional("BTC/USDT", 10)
    assert captured == {"symbol": "BTCUSDT", "leverage": 10}
