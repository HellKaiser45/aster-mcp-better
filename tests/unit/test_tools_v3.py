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
