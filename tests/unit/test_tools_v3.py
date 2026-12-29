"""Unit tests: V3 routing rules in AsterMCPTools."""
import pytest

from aster_mcp.tools import AsterMCPTools
from aster_mcp.v3_client import AsterClientV3
from aster_mcp.spot_v3_client import AsterSpotClientV3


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

HMAC_ACCOUNT = {
    "auth_type": "hmac",
    "api_key": "key",
    "api_secret": "secret",
    "base_url": "https://fapi.asterdex.com",
}


def test_legacy_hmac_account_raises_migration_error_for_futures():
    tools = AsterMCPTools(_ConfigManager(HMAC_ACCOUNT))
    with pytest.raises(ValueError) as exc:
        tools._get_client("main")
    msg = str(exc.value)
    assert "aster-mcp config --account-id main --auth-type v3" in msg


def test_legacy_hmac_account_raises_migration_error_for_spot():
    tools = AsterMCPTools(_ConfigManager(HMAC_ACCOUNT))
    with pytest.raises(ValueError) as exc:
        tools._get_spot_client("main")
    msg = str(exc.value)
    assert "aster-mcp config --account-id main --auth-type v3" in msg


def test_eip712_account_builds_futures_and_spot_clients_sharing_credentials():
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))

    futures = tools._get_client("main")
    spot = tools._get_spot_client("main")

    assert isinstance(futures, AsterClientV3)
    assert isinstance(spot, AsterSpotClientV3)

    assert futures.user == EIP712_ACCOUNT["user"]
    assert spot.user == EIP712_ACCOUNT["user"]
    assert futures.signer == EIP712_ACCOUNT["signer"]
    assert spot.signer == EIP712_ACCOUNT["signer"]
    assert (
        futures._signer._private_key == spot._signer._private_key
        == EIP712_ACCOUNT["private_key"]
    )

    assert futures.base_url == "https://fapi.asterdex.com"
    assert spot.base_url == "https://sapi.asterdex.com"


def test_public_tools_need_no_credentials_and_never_sign(monkeypatch):
    tools = AsterMCPTools(_ConfigManager(HMAC_ACCOUNT))

    class _Stop(Exception):
        pass

    def _no_sign(*args, **kwargs):
        raise AssertionError("public endpoint must not sign")

    monkeypatch.setattr(AsterClientV3, "ping", lambda self: {"ok": True})
    monkeypatch.setattr(
        AsterClientV3, "get_24hr_ticker", lambda self, symbol: {"symbol": symbol}
    )

    assert tools.ping() == {"ok": True}
    assert tools.get_ticker("BTC/USDT") == {"symbol": "BTCUSDT"}


class _RecordingClient:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def _rec(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return {"ok": True}

        return _rec


def test_tools_create_order_forwards_new_order_params():
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    fake = _RecordingClient()
    tools._get_client = lambda account_id: fake
    tools.create_order(
        "main", "BTC/USDT", "buy", "limit",
        quantity=1, price=0, peg_price_type="QUEUE_1",
        stp_mode="EXPIRE_TAKER", new_order_resp_type="RESULT",
    )
    name, _args, kwargs = fake.calls[0]
    assert name == "create_order"
    assert kwargs["symbol"] == "BTCUSDT"
    assert kwargs["peg_price_type"] == "QUEUE_1"
    assert kwargs["stp_mode"] == "EXPIRE_TAKER"
    assert kwargs["new_order_resp_type"] == "RESULT"


def test_tools_create_order_surfaces_precise_validation_message():
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    client = AsterClientV3(
        user=EIP712_ACCOUNT["user"],
        signer=EIP712_ACCOUNT["signer"],
        private_key=EIP712_ACCOUNT["private_key"],
    )

    class _NoCallSession:
        headers = {}

        def request(self, *args, **kwargs):
            raise AssertionError("no HTTP call expected")

        def get(self, *args, **kwargs):
            raise AssertionError("no HTTP call expected")

    client.session = _NoCallSession()
    tools._get_client = lambda account_id: client
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            "main", "BTCUSDT", "BUY", "LIMIT",
            quantity=1, price=10, peg_price_type="QUEUE_1",
        )
    assert "price" in str(exc.value)


def test_tools_place_strategy_order_error_names_offending_param():
    tools = AsterMCPTools(_ConfigManager(EIP712_ACCOUNT))
    fake = _RecordingClient()
    tools._get_client = lambda account_id: fake
    legs = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "quantity": "1",
        },
        {
            "strategySubId": "2",
            "securityType": "USDT_FUTURES",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "quantity": "1",
        },
    ]
    with pytest.raises(ValueError) as exc:
        tools.place_strategy_order("main", "OTO", legs)
    assert "stopPrice" in str(exc.value)
    assert fake.calls == []
