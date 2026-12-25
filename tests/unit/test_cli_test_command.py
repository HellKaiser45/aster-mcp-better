"""Unit tests: the `test` command probes both futures and spot V3 endpoints."""
import sys

import pytest

import aster_mcp.cli as cli_mod


class _FakeV3AccountManager:
    def get_account(self, account_id):
        return {
            "auth_type": "eip712",
            "user": "0x" + "aa" * 20,
            "signer": "0x" + "bb" * 20,
            "private_key": "0x" + "11" * 32,
            "base_url": "https://example.invalid",
        }


class _FakeFuturesClient:
    def __init__(self, *args, **kwargs):
        self.account_info_called = False
        self.server_time_called = False

    def get_server_time(self):
        self.server_time_called = True
        return {"serverTime": 1}

    def get_account_info(self):
        self.account_info_called = True
        return {"a": 1, "b": 2}


class _FakeSpotClient:
    def __init__(self, *args, **kwargs):
        self.account_called = False
        self.ping_called = False

    def ping(self):
        self.ping_called = True
        return {}

    def get_account(self):
        self.account_called = True
        return {"balances": []}


class _FailingFuturesClient(_FakeFuturesClient):
    def get_account_info(self):
        self.account_info_called = True
        raise RuntimeError('Aster API 400 {"code":-5050}')


class _FailingSpotClient(_FakeSpotClient):
    def get_account(self):
        self.account_called = True
        raise RuntimeError('Aster Spot API 400 {"code":-5050}')


def test_test_connection_v3_probes_both_markets(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeV3AccountManager)
    monkeypatch.setattr(cli_mod, "AsterClientV3", _FakeFuturesClient)
    monkeypatch.setattr(cli_mod, "AsterSpotClientV3", _FakeSpotClient)

    cli_mod._test_connection("main")

    out = capsys.readouterr().out
    assert "Futures signed request accepted" in out
    assert "Spot signed request accepted" in out


def test_test_connection_futures_failure_warns_and_continues(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeV3AccountManager)
    monkeypatch.setattr(cli_mod, "AsterClientV3", _FailingFuturesClient)
    monkeypatch.setattr(cli_mod, "AsterSpotClientV3", _FakeSpotClient)

    cli_mod._test_connection("main")

    captured = capsys.readouterr()
    assert "Spot signed request accepted" in captured.out
    assert "Futures market unavailable" in captured.err
    assert "-5050" in captured.err


def test_test_connection_spot_failure_warns_and_continues(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeV3AccountManager)
    monkeypatch.setattr(cli_mod, "AsterClientV3", _FakeFuturesClient)
    monkeypatch.setattr(cli_mod, "AsterSpotClientV3", _FailingSpotClient)

    cli_mod._test_connection("main")

    captured = capsys.readouterr()
    assert "Futures signed request accepted" in captured.out
    assert "Spot market unavailable" in captured.err
    assert "-5050" in captured.err


def test_test_connection_both_fail_exits_nonzero(monkeypatch, capsys):
    monkeypatch.setattr(cli_mod, "ConfigManager", _FakeV3AccountManager)
    monkeypatch.setattr(cli_mod, "AsterClientV3", _FailingFuturesClient)
    monkeypatch.setattr(cli_mod, "AsterSpotClientV3", _FailingSpotClient)

    with pytest.raises(SystemExit) as excinfo:
        cli_mod._test_connection("main")

    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "-5050" in err
