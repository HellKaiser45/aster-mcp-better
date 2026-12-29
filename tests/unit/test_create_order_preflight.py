"""Unit tests: create_order preflight filter wiring (offline, fixture-backed)."""

import json
import logging
import urllib.parse
from pathlib import Path

import pytest

from aster_mcp.tools import FUTURES_BASE_URL, AsterMCPTools
from aster_mcp.v3_client import AsterClientV3

TEST_KEY = "0x" + "22" * 32
TEST_SIGNER = "0x" + "bb" * 20
TEST_USER = "0x" + "aa" * 20

EIP712_ACCOUNT = {
    "auth_type": "eip712",
    "user": TEST_USER,
    "signer": TEST_SIGNER,
    "private_key": TEST_KEY,
    "base_url": "https://fapi.asterdex.com",
}


class _ConfigManager:
    def __init__(self, account=EIP712_ACCOUNT):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _FakeResponse:
    def __init__(self, json_data=None):
        self.status_code = 200
        self.text = "{}"
        self._json = json_data or {"orderId": 1, "strategyId": 1, "failureCode": 0}

    def json(self):
        return self._json


class _CapturingSession:
    def __init__(self):
        self.headers = {}
        self.captured = []

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.captured.append(("GET", url, params))
        return _FakeResponse()

    def request(self, method, url, data=None, timeout=None, headers=None, **kwargs):
        self.captured.append((method, url, data))
        return _FakeResponse()


def _tools_with_session():
    tools = AsterMCPTools(_ConfigManager())
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    client.session = _CapturingSession()
    tools._get_client = lambda account_id: client
    return tools, client


def _fixture():
    here = Path(__file__).resolve()
    for ancestor in here.parents:
        candidate = ancestor / "research" / "docs" / "exchangeinfo-btcusdt.json"
        if candidate.exists():
            return json.loads(candidate.read_text())
    raise FileNotFoundError("exchangeinfo-btcusdt.json fixture not found")


def test_preflight_violation_raises_before_signing_with_details():
    tools, client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=0.0005,
            price=50000,
        )
    msg = str(exc.value)
    assert "quantity" in msg
    assert "0.0005" in msg
    assert "STEP_SIZE" in msg
    assert "suggested legal value" in msg
    assert "0.001" in msg
    assert client.session.captured == []


def test_preflight_false_skips_check_and_sends_order():
    tools, client = _tools_with_session()
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.0005,
        price=50000,
        preflight=False,
    )
    assert len(client.session.captured) == 1
    method, url, _data = client.session.captured[0]
    assert method == "POST"
    assert urllib.parse.urlparse(url).path == "/fapi/v3/order"


def test_preflight_fetch_failure_proceeds_without_blocking(monkeypatch, caplog):
    tools, client = _tools_with_session()

    def boom(self, base_url):
        def fetcher(symbol):
            raise RuntimeError("network down")

        return fetcher

    monkeypatch.setattr(type(tools), "_exchange_info_fetcher", boom)
    with caplog.at_level(logging.WARNING):
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=0.0005,
            price=50000,
        )
    assert len(client.session.captured) == 1
    assert any("Preflight skipped" in r.getMessage() for r in caplog.records)


def test_bracket_exit_leg_stop_price_checked_against_tick_size():
    tools, client = _tools_with_session()
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
            take_profit_price=110.05,
        )
    msg = str(exc.value)
    assert "stop_price" in msg
    assert "110.05" in msg
    assert "TICK_SIZE" in msg
    assert client.session.captured == []


def test_exchange_info_is_cached_across_orders(monkeypatch):
    tools, _client = _tools_with_session()
    payload = _fixture()
    calls = []

    def counting_factory(self, base_url):
        def fetcher(symbol):
            calls.append(symbol)
            return payload

        return fetcher

    monkeypatch.setattr(type(tools), "_exchange_info_fetcher", counting_factory)
    for _ in range(2):
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="LIMIT",
            quantity=1,
            price=100,
        )
    assert calls == ["BTCUSDT"]


def _counting_fetcher(monkeypatch, tools):
    counter = {"n": 0}

    def factory(base_url):
        def fetcher(symbol):
            counter["n"] += 1
            return _fixture()

        return fetcher

    monkeypatch.setattr(tools, "_exchange_info_fetcher", factory)
    return counter


def test_dry_run_cold_cache_skips_preflight_without_fetch(monkeypatch):
    tools, client = _tools_with_session()
    counter = _counting_fetcher(monkeypatch, tools)
    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=50000,
        dry_run=True,
    )
    assert plan["dry_run"] is True
    assert plan["preflight"] == "skipped_no_cache"
    assert counter["n"] == 0
    assert client.session.captured == []


def test_dry_run_warm_cache_runs_preflight_without_extra_fetch(monkeypatch):
    tools, client = _tools_with_session()
    counter = _counting_fetcher(monkeypatch, tools)
    cache = tools._preflight_cache(FUTURES_BASE_URL)
    cache.get("BTCUSDT")  # warm the cache
    assert counter["n"] == 1

    plan = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=50000,
        dry_run=True,
    )
    assert plan["preflight"] == "ran"
    assert counter["n"] == 1
    assert client.session.captured == []


def test_plain_path_validates_option_matrix_before_preflight_read(monkeypatch):
    tools, client = _tools_with_session()

    def boom(self, base_url):
        raise AssertionError("preflight must not read before matrix validation")

    monkeypatch.setattr(type(tools), "_exchange_info_fetcher", boom)
    with pytest.raises(ValueError) as exc:
        tools.create_order(
            account_id="main",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=1,
            price=100,
        )
    assert "price" in str(exc.value)
    assert client.session.captured == []


def test_bracket_exit_leg_with_exit_quantity_is_reduce_only_exempt_from_notional():
    tools, client = _tools_with_session()
    # Exit notional 0.001 * 4000 = 4 < MIN_NOTIONAL 5, but the exit leg is
    # reduceOnly because exit_quantity is set, so preflight must allow it.
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="SELL",
        order_type="LIMIT",
        quantity=1,
        price=50000,
        take_profit_price=4000,
        exit_quantity=0.001,
    )
    assert len(client.session.captured) == 1
    method, url, _data = client.session.captured[0]
    assert method == "POST"
    assert urllib.parse.urlparse(url).path == "/fapi/v3/placeStrategyOrder"
