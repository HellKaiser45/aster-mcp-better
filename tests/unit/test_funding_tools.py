"""Unit tests: funding / premium-index tools. No network; client session mocked."""

import urllib.parse

from aster_mcp.tools import AsterMCPTools
from aster_mcp.v3_client import AsterClientV3


class _ConfigManager:
    def __init__(self, account):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


EIP712_ACCOUNT = {
    "auth_type": "eip712",
    "user": "0x" + "aa" * 20,
    "signer": "0x" + "bb" * 20,
    "private_key": "0x" + "11" * 32,
    "base_url": "https://fapi.asterdex.com",
}

TEST_USER = "0x" + "aa" * 20
TEST_SIGNER = "0x" + "bb" * 20
TEST_KEY = "0x" + "22" * 32


class _FakeResponse:
    def __init__(self, status_code=200, text="[]", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data if json_data is not None else []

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

    def request(self, method, url, data=None, timeout=None, headers=None, **kwargs):
        self.captured.append((method, url, data, headers))
        return self.response


def _capture_tool_call(method_name, *args, **kwargs):
    """Run a public tool with a real AsterClientV3 wired to a fake session."""
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    client = AsterClientV3(
        user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY
    )
    fake = _FakeSession()
    client.session = fake
    tools._public_futures = lambda base_url="https://fapi.asterdex.com": client
    result = getattr(tools, method_name)(*args, **kwargs)
    assert len(fake.captured) == 1
    _method, url, _body, _headers = fake.captured[0]
    parsed = urllib.parse.urlparse(url)
    query = dict(urllib.parse.parse_qsl(parsed.query))
    return result, parsed.path, query, url


def test_funding_rate_history_hits_funding_rate_path_and_passes_params():
    result, path, query, url = _capture_tool_call(
        "get_funding_rate_history",
        symbol="BTC/USDT",
        start_time=1000,
        end_time=2000,
        limit=50,
    )
    assert path == "/fapi/v3/fundingRate"
    assert query["symbol"] == "BTCUSDT"
    assert query["startTime"] == "1000"
    assert query["endTime"] == "2000"
    assert query["limit"] == "50"
    # Public endpoint: no signing/auth params.
    assert "signature" not in query
    assert "nonce" not in query
    assert "signer" not in query
    assert result == []


def test_funding_rate_history_clamps_limit_above_max():
    _result, path, query, _url = _capture_tool_call(
        "get_funding_rate_history", symbol="BTCUSDT", limit=5000
    )
    assert path == "/fapi/v3/fundingRate"
    assert query["limit"] == "1000"


def test_funding_rate_history_clamps_limit_below_min():
    _result, _path, query, _url = _capture_tool_call(
        "get_funding_rate_history", limit=0
    )
    assert query["limit"] == "1"


def test_premium_index_hits_premium_index_path_unsigned():
    _result, path, query, _url = _capture_tool_call(
        "get_premium_index", symbol="BTC/USDT"
    )
    assert path == "/fapi/v3/premiumIndex"
    assert query["symbol"] == "BTCUSDT"
    assert "signature" not in query
    assert "signer" not in query
