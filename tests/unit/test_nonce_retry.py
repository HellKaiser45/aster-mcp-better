"""Tests for nonce-rejection retry in the V3 futures and spot clients."""

import json
import urllib.parse

import pytest
from eth_account import Account

import aster_mcp.spot_v3_client as spot_mod
import aster_mcp.v3_client as futures_mod
from aster_mcp.spot_v3_client import AsterSpotClientV3
from aster_mcp.v3_client import AsterClientV3

TEST_KEY = "0x" + "11" * 32
TEST_SIGNER = Account.from_key(TEST_KEY).address
TEST_USER = "0x" + "aa" * 20


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.headers = {}
        if isinstance(body, (dict, list)):
            self.text = json.dumps(body)
        else:
            self.text = str(body)

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError("not json")


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(("GET", url, None))
        return self.responses.pop(0)

    def request(self, method, url, data=None, headers=None, timeout=None):
        self.calls.append((method, url, data))
        return self.responses.pop(0)


def _nonce_from_url(url):
    qs = urllib.parse.urlparse(url).query
    return dict(urllib.parse.parse_qsl(qs))["nonce"]


def test_futures_client_retries_nonce_rejection(monkeypatch):
    monkeypatch.setattr(futures_mod.time, "sleep", lambda *_: None)
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    session = FakeSession(
        [
            FakeResponse(400, {"code": -1000, "msg": "Nonce used"}),
            FakeResponse(200, {"ok": True}),
        ]
    )
    client.session = session

    result = client.get_account_info()

    assert result == {"ok": True}
    assert len(session.calls) == 2
    nonce_1 = _nonce_from_url(session.calls[0][1])
    nonce_2 = _nonce_from_url(session.calls[1][1])
    assert nonce_1 != nonce_2


def test_spot_client_retries_nonce_rejection(monkeypatch):
    monkeypatch.setattr(spot_mod.time, "sleep", lambda *_: None)
    client = AsterSpotClientV3(
        user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY
    )
    session = FakeSession(
        [
            FakeResponse(400, {"code": -1000, "msg": "Nonce used"}),
            FakeResponse(200, {"ok": True}),
        ]
    )
    client.session = session

    result = client.get_account()

    assert result == {"ok": True}
    assert len(session.calls) == 2
    nonce_1 = _nonce_from_url(session.calls[0][1])
    nonce_2 = _nonce_from_url(session.calls[1][1])
    assert nonce_1 != nonce_2


def test_futures_client_non_nonce_400_raises_once(monkeypatch):
    monkeypatch.setattr(futures_mod.time, "sleep", lambda *_: None)
    client = AsterClientV3(user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY)
    session = FakeSession(
        [FakeResponse(400, {"code": -1102, "msg": "Mandatory parameter broken"})]
    )
    client.session = session

    with pytest.raises(RuntimeError):
        client.get_account_info()
    assert len(session.calls) == 1


def test_spot_client_non_nonce_400_raises_once(monkeypatch):
    monkeypatch.setattr(spot_mod.time, "sleep", lambda *_: None)
    client = AsterSpotClientV3(
        user=TEST_USER, signer=TEST_SIGNER, private_key=TEST_KEY
    )
    session = FakeSession(
        [FakeResponse(400, {"code": -1102, "msg": "Mandatory parameter broken"})]
    )
    client.session = session

    with pytest.raises(RuntimeError):
        client.get_account()
    assert len(session.calls) == 1
