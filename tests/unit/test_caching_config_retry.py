"""Unit tests: public session caching, config hot reload, retry/backoff, descriptions."""
import asyncio
import json
import os

import pytest

import aster_mcp.config as config_mod
import aster_mcp.spot_v3_client as spot_v3
import aster_mcp.v3_client as v3_mod
from aster_mcp.config import ConfigManager
from aster_mcp.simple_server import SimpleAsterMCPServer
from aster_mcp.spot_v3_client import AsterSpotClientV3
from aster_mcp.tools import AsterMCPTools
from aster_mcp.v3_client import AsterClientV3

TEST_KEY = "0x" + "22" * 32
TEST_SIGNER = "0x" + "bb" * 20
TEST_USER = "0x" + "aa" * 20


class _ConfigManager:
    def __init__(self, account=None):
        self._account = account or {}

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _Resp:
    def __init__(self, status_code=200, text='{"ok": true}', json_data=None, headers=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data if json_data is not None else {"ok": True}
        self.headers = headers or {}

    def json(self):
        return self._json


class _SeqSession:
    def __init__(self, responses):
        self.headers = {}
        self.responses = list(responses)
        self.captured = []
        self.calls = 0

    def _next(self):
        resp = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return resp

    def get(self, url, params=None, timeout=None, headers=None, **kwargs):
        self.captured.append(("GET", url, params, headers))
        assert timeout == 30
        return self._next()

    def request(self, method, url, data=None, timeout=None, headers=None, **kwargs):
        self.captured.append((method, url, data, headers))
        assert timeout == 30
        return self._next()


def _v3_client(session):
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    client.session = session
    return client


def _spot_client(session):
    client = AsterSpotClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    client.session = session
    return client


# ---------- public session caching ----------

def test_public_futures_client_and_session_reused():
    tools = AsterMCPTools(_ConfigManager())
    a = tools._public_futures()
    b = tools._public_futures()
    assert a is b
    assert a.session is b.session


def test_public_spot_client_and_session_reused():
    tools = AsterMCPTools(_ConfigManager())
    a = tools._public_spot()
    b = tools._public_spot()
    assert a is b
    assert a.session is b.session


def test_public_clients_differ_per_base_url():
    tools = AsterMCPTools(_ConfigManager())
    first = tools._public_futures("https://fapi.asterdex.com")
    other = tools._public_futures("https://other.example")
    assert first is not other
    assert first.base_url != other.base_url
    spot_first = tools._public_spot("https://sapi.asterdex.com")
    spot_other = tools._public_spot("https://sapi.other.example")
    assert spot_first is not spot_other


# ---------- config hot reload ----------

def _make_manager(tmp_path, monkeypatch):
    monkeypatch.setattr(config_mod.Path, "home", lambda: tmp_path)
    return ConfigManager()


def test_reload_if_changed_reloads_on_mtime_change(tmp_path, monkeypatch):
    manager = _make_manager(tmp_path, monkeypatch)
    assert manager.reload_if_changed() is False
    data = json.loads(manager.config_file.read_text())
    data["server"]["port"] = 1234
    manager.config_file.write_text(json.dumps(data))
    st = os.stat(manager.config_file)
    os.utime(manager.config_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert manager.reload_if_changed() is True
    assert manager._config["server"]["port"] == 1234
    assert manager.reload_if_changed() is False


def test_reload_clears_client_caches(tmp_path, monkeypatch):
    manager = _make_manager(tmp_path, monkeypatch)
    manager.add_account(
        "main",
        user=TEST_USER,
        signer=TEST_SIGNER,
        private_key=TEST_KEY,
    )
    tools = AsterMCPTools(manager)
    tools._get_client("main")
    tools._get_spot_client("main")
    assert "main" in tools._client_cache
    assert "main" in tools._spot_client_cache

    data = json.loads(manager.config_file.read_text())
    data["server"]["port"] = 4321
    manager.config_file.write_text(json.dumps(data))
    st = os.stat(manager.config_file)
    os.utime(manager.config_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    tools._get_client("main")
    assert manager._config["server"]["port"] == 4321
    assert "main" in tools._client_cache


# ---------- retry/backoff ----------

def test_429_then_200_retries_and_succeeds(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(v3_mod.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([_Resp(429, "rate limited"), _Resp(200, '{"ok": true}')])
    client = _v3_client(session)
    assert client.ping() == {"ok": True}
    assert session.calls == 2
    assert len(sleep_calls) == 1


def test_500_three_times_raises_after_three_attempts(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(v3_mod.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([_Resp(500, "boom")] * 3)
    client = _v3_client(session)
    with pytest.raises(RuntimeError) as exc:
        client.ping()
    assert "Aster API 500 on GET /fapi/v3/ping: boom" in str(exc.value)
    assert session.calls == 3
    assert len(sleep_calls) == 2


def test_418_raises_immediately_without_retry(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(v3_mod.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([_Resp(418, "banned", headers={"Retry-After": "120"})])
    client = _v3_client(session)
    with pytest.raises(RuntimeError) as exc:
        client.ping()
    msg = str(exc.value).lower()
    assert "banned" in msg
    assert "2 minutes" in msg
    assert session.calls == 1
    assert sleep_calls == []


def test_retry_after_header_is_honoured(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(v3_mod.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([
        _Resp(429, "rate limited", headers={"Retry-After": "3"}),
        _Resp(200, '{"ok": true}'),
    ])
    client = _v3_client(session)
    assert client.ping() == {"ok": True}
    assert sleep_calls == [3.0]


def test_spot_client_retries_429_then_200(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(spot_v3.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([_Resp(429, "rate limited"), _Resp(200, '{"ok": true}')])
    client = _spot_client(session)
    assert client.ping() == {"ok": True}
    assert session.calls == 2
    assert len(sleep_calls) == 1


def test_signed_post_resigns_fresh_nonce_on_retry(monkeypatch):
    sleep_calls = []
    monkeypatch.setattr(v3_mod.time, "sleep", lambda s: sleep_calls.append(s))
    session = _SeqSession([_Resp(500, "boom"), _Resp(200, '{"ok": true}')])
    client = _v3_client(session)
    client.create_order("BTCUSDT", "BUY", "MARKET", quantity=1)
    first = session.captured[0][2]
    second = session.captured[1][2]
    assert first != second


# ---------- tool descriptions ----------

def test_every_tool_has_a_short_description():
    server = SimpleAsterMCPServer()
    tools = asyncio.run(server.mcp.list_tools())
    assert len(tools) <= 17
    for tool in tools:
        desc = (getattr(tool, "description", None) or "").strip()
        assert desc, f"{tool.name} has no description"
        assert len(desc) <= 160, f"{tool.name} description is {len(desc)} chars"
