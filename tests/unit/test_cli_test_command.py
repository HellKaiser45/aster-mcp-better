"""Unit tests: the `test` command must exercise a signed request.

Regression guard: the old implementation only called the public
`get_server_time()` endpoint and printed "Connection successful" even when
credentials or signatures were broken.
"""
import sys

import pytest

import aster_mcp.cli as cli_mod


class _FakeAccountManager:
    def get_account(self, account_id):
        return {
            "api_key": "key",
            "api_secret": "secret",
            "base_url": "https://example.invalid",
        }


class _FakeV3AccountManager:
    def get_account(self, account_id):
        return {
            "auth_type": "eip712",
            "user": "0x" + "aa" * 20,
            "signer": "0x" + "bb" * 20,
            "private_key": "0x" + "11" * 32,
            "base_url": "https://example.invalid",
        }


class _FakeClient:
    def __init__(self, *args, **kwargs):
        self.account_info_called = False
        self.server_time_called = False

    def get_server_time(self):
        self.server_time_called = True
        return {"serverTime": 1}

    def get_account_info(self):
        self.account_info_called = True
        return {"a": 1, "b": 2}


class _FailingClient(_FakeClient):
    def get_account_info(self):
        self.account_info_called = True
        raise RuntimeError('Aster API 400 {"code":-5050}')


def test_test_connection_hmac_calls_signed_endpoint(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeAccountManager)
    monkeypatch.setattr(cli_mod, "AsterClient", _FakeClient)

    cli_mod._test_connection("main")

    out = capsys.readouterr().out
    assert "Signed request accepted" in out


def test_test_connection_v3_calls_signed_endpoint(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeV3AccountManager)
    monkeypatch.setattr(cli_mod, "AsterClientV3", _FakeClient)

    cli_mod._test_connection("main")

    out = capsys.readouterr().out
    assert "Signed request accepted" in out


def test_test_connection_records_get_account_info_call(monkeypatch):
    calls = []
    original = _FakeClient.get_account_info

    def spy(self):
        calls.append(True)
        return original(self)

    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeAccountManager)
    monkeypatch.setattr(cli_mod, "AsterClient", _FakeClient)
    monkeypatch.setattr(_FakeClient, "get_account_info", spy)

    cli_mod._test_connection("main")

    assert calls == [True]


def test_test_connection_signed_failure_exits_nonzero(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeAccountManager)
    monkeypatch.setattr(cli_mod, "AsterClient", _FailingClient)

    with pytest.raises(SystemExit) as excinfo:
        cli_mod._test_connection("main")

    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "Signed request failed" in err
    assert "-5050" in err
