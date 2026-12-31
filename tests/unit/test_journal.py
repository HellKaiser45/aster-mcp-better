"""Unit tests: local order journal + get_order_status / list_known_orders.

No network; the client is mocked. All journal files live under tmp_path via the
autouse conftest fixture (ASTER_MCP_JOURNAL_PATH).
"""

import json

import pytest

from aster_mcp.journal import OrderJournal
from aster_mcp.tools import AsterMCPTools

ACCOUNT = {
    "auth_type": "eip712",
    "user": "0x" + "aa" * 20,
    "signer": "0x" + "bb" * 20,
    "private_key": "0x" + "11" * 32,
    "base_url": "https://fapi.asterdex.com",
}


class _ConfigManager:
    def __init__(self, account=ACCOUNT):
        self._account = account

    def get_account(self, account_id):
        return dict(self._account)

    def list_accounts(self):
        return {}


class _FakeClient:
    def __init__(
        self,
        create_response=None,
        strategy_place_response=None,
        strategy_response=None,
        open_orders=None,
        strategy_error=None,
    ):
        self.calls = []
        self.create_response = create_response or {
            "orderId": 101,
            "clientOrderId": "cid-1",
            "status": "NEW",
        }
        self.strategy_place_response = strategy_place_response or {
            "strategyId": 77,
            "clientStrategyId": "cs77",
            "strategyStatus": "WORKING",
            "failureCode": 0,
        }
        self.strategy_response = strategy_response
        self.open_orders = open_orders if open_orders is not None else []
        self.strategy_error = strategy_error

    def create_order(self, **kwargs):
        self.calls.append(("create_order", kwargs))
        return self.create_response

    def place_strategy_order(self, strategy_type, sub_orders, client_strategy_id=None):
        self.calls.append(
            ("place_strategy_order", strategy_type, sub_orders, client_strategy_id)
        )
        return self.strategy_place_response

    def get_open_orders(self, symbol=None):
        self.calls.append(("get_open_orders", symbol))
        return self.open_orders

    def get_strategy_open_order(
        self, strategy_type, strategy_id=None, client_strategy_id=None
    ):
        self.calls.append(
            ("get_strategy_open_order", strategy_type, strategy_id, client_strategy_id)
        )
        if self.strategy_error:
            raise RuntimeError(self.strategy_error)
        return self.strategy_response


def _tools(fake):
    tools = AsterMCPTools(_ConfigManager())
    tools._get_client = lambda account_id: fake
    return tools


def _seed_bracket(account_id="main", symbol="BTCUSDT", **overrides):
    record = {
        "account_id": account_id,
        "symbol": symbol,
        "kind": "bracket",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 0.01,
        "price": 50000,
        "take_profit_price": 52000,
        "stop_loss_price": 48000,
        "exit_quantity": None,
        "strategy_type": "OTOCO",
        "strategy_id": 42,
        "client_strategy_id": "cs42",
        "client_order_id": "co-42",
        "status": "WORKING",
    }
    record.update(overrides)
    OrderJournal().record(record)


def _legs(entry_status="NEW", tp_status="NEW", sl_status="NEW"):
    return {
        "strategyId": 42,
        "strategyType": "OTOCO",
        "strategyStatus": "WORKING",
        "subOrders": [
            {
                "strategySubId": 1,
                "orderId": 1,
                "clientOrderId": "co-42",
                "type": "LIMIT",
                "status": entry_status,
                "price": "50000",
                "stopPrice": "0",
            },
            {
                "strategySubId": 2,
                "orderId": 2,
                "type": "TAKE_PROFIT_MARKET",
                "status": tp_status,
                "stopPrice": "52000",
            },
            {
                "strategySubId": 3,
                "orderId": 3,
                "type": "STOP_MARKET",
                "status": sl_status,
                "stopPrice": "48000",
            },
        ],
    }


# --- journal module ---------------------------------------------------------


def test_append_and_read_round_trip(tmp_path):
    journal = OrderJournal(path=tmp_path / "orders.jsonl")
    journal.record(
        {
            "account_id": "main",
            "symbol": "BTCUSDT",
            "kind": "single",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "price": 100,
            "order_id": 9,
            "status": "NEW",
        }
    )
    rows = journal.read_all()
    assert len(rows) == 1
    row = rows[0]
    assert row["account_id"] == "main"
    assert row["order_id"] == 9
    assert row["status"] == "NEW"
    assert row["timestamp"]  # filled automatically


def test_secret_fields_are_never_written(tmp_path):
    path = tmp_path / "orders.jsonl"
    journal = OrderJournal(path=path)
    secret = "FAKE_SECRET_VALUE_do_not_write"
    journal.record(
        {
            "account_id": "main",
            "symbol": "BTCUSDT",
            "kind": "single",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "price": 100,
            "order_id": 5,
            "status": "NEW",
            "api_key": secret,
            "private_key": secret,
            "signer": secret,
            "user": secret,
            "nonce": secret,
            "signature": secret,
            "credential": secret,
        }
    )
    text = path.read_text(encoding="utf-8")
    assert secret not in text
    for forbidden in (
        "api_key",
        "private_key",
        "signer",
        "nonce",
        "signature",
        "credential",
    ):
        assert forbidden not in text
    # file is valid JSONL with only the allowed keys
    row = json.loads(text.strip().splitlines()[0])
    assert "api_key" not in row
    assert "private_key" not in row
    assert row["order_id"] == 5


def test_rotation_keeps_newest_lines(tmp_path):
    path = tmp_path / "orders.jsonl"
    journal = OrderJournal(path=path, max_lines=3)
    for i in range(5):
        journal.record(
            {
                "account_id": "main",
                "symbol": "BTCUSDT",
                "kind": "single",
                "client_order_id": f"c{i}",
            }
        )
    rows = journal.read_all()
    assert [r["client_order_id"] for r in rows] == ["c2", "c3", "c4"]


def test_latest_for_filters_and_orders_newest_first(tmp_path):
    journal = OrderJournal(path=tmp_path / "orders.jsonl")
    journal.record({"account_id": "main", "symbol": "BTCUSDT", "client_order_id": "a"})
    journal.record({"account_id": "main", "symbol": "ETHUSDT", "client_order_id": "b"})
    journal.record({"account_id": "main", "symbol": "BTCUSDT", "client_order_id": "c"})
    journal.record({"account_id": "other", "symbol": "BTCUSDT", "client_order_id": "d"})

    latest = journal.latest_for("main", "BTCUSDT")
    assert [r["client_order_id"] for r in latest] == ["c", "a"]
    assert [r["client_order_id"] for r in journal.latest_for("main", "BTCUSDT", limit=1)] == ["c"]


def test_malformed_lines_are_tolerated(tmp_path):
    path = tmp_path / "orders.jsonl"
    path.write_text('{"account_id":"main","symbol":"BTCUSDT"}\nnot json\n\n', encoding="utf-8")
    rows = OrderJournal(path=path).read_all()
    assert len(rows) == 1


def test_disabled_journal_writes_nothing(tmp_path):
    path = tmp_path / "orders.jsonl"
    journal = OrderJournal(path=path, enabled=False)
    journal.record({"account_id": "main", "symbol": "BTCUSDT"})
    assert not path.exists()
    assert journal.read_all() == []


# --- journal hooks in the tool layer ---------------------------------------


def test_create_order_single_path_writes_record():
    fake = _FakeClient(
        create_response={"orderId": 555, "clientOrderId": "cid-555", "status": "NEW"}
    )
    tools = _tools(fake)
    resp = tools.create_order(
        account_id="main",
        symbol="BTC/USDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.5,
        price=100,
        new_client_order_id="cid-555",
    )
    assert resp["orderId"] == 555
    rows = OrderJournal().latest_for("main", "BTCUSDT")
    assert len(rows) == 1
    assert rows[0]["kind"] == "single"
    assert rows[0]["order_id"] == 555
    assert rows[0]["client_order_id"] == "cid-555"
    assert rows[0]["status"] == "NEW"
    assert rows[0]["symbol"] == "BTCUSDT"


def test_create_order_bracket_path_writes_record():
    fake = _FakeClient(
        strategy_place_response={
            "strategyId": 77,
            "clientStrategyId": "cs77",
            "strategyStatus": "WORKING",
            "failureCode": 0,
        }
    )
    tools = _tools(fake)
    tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=0.01,
        price=50000,
        take_profit_price=52000,
        stop_loss_price=48000,
        exit_quantity=0.01,
        client_strategy_id="cs77",
    )
    rows = OrderJournal().latest_for("main", "BTCUSDT")
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "bracket"
    assert row["strategy_type"] == "OTOCO"
    assert row["strategy_id"] == 77
    assert row["client_strategy_id"] == "cs77"
    assert row["take_profit_price"] == 52000
    assert row["stop_loss_price"] == 48000
    assert row["exit_quantity"] == 0.01
    assert row["status"] == "WORKING"


def test_place_strategy_order_writes_record():
    fake = _FakeClient(
        strategy_place_response={
            "strategyId": 88,
            "clientStrategyId": "cs88",
            "strategyStatus": "WORKING",
            "failureCode": 0,
        }
    )
    tools = _tools(fake)
    tools.place_strategy_order(
        account_id="main",
        strategy_type="OTO",
        sub_orders=[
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
                "stopPrice": "90",
                "quantity": "1",
                "reduceOnly": True,
            },
        ],
        client_strategy_id="cs88",
    )
    rows = OrderJournal().latest_for("main", "BTCUSDT")
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "strategy_entry"
    assert row["strategy_type"] == "OTO"
    assert row["strategy_id"] == 88
    assert row["client_strategy_id"] == "cs88"
    assert row["stop_loss_price"] == 90
    assert row["take_profit_price"] is None


def test_failing_journal_write_does_not_break_create_order(monkeypatch):
    def _boom(self, entry):
        raise RuntimeError("disk full")

    monkeypatch.setattr(OrderJournal, "record", _boom)
    fake = _FakeClient(
        create_response={"orderId": 999, "clientOrderId": "cid", "status": "NEW"}
    )
    tools = _tools(fake)
    resp = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        quantity=1,
        price=100,
    )
    assert resp == {"orderId": 999, "clientOrderId": "cid", "status": "NEW"}


def test_failing_journal_write_does_not_break_bracket_order(monkeypatch):
    def _boom(self, entry):
        raise RuntimeError("disk full")

    monkeypatch.setattr(OrderJournal, "record", _boom)
    fake = _FakeClient()
    tools = _tools(fake)
    resp = tools.create_order(
        account_id="main",
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        quantity=1,
        take_profit_price=110,
    )
    assert resp["strategyId"] == 77


# --- get_order_status coverage ---------------------------------------------


def test_get_order_status_complete_bracket():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "complete"
    bracket = res["brackets"][0]
    assert bracket["coverage"] == "complete"
    assert len(bracket["exit_legs"]) == 2
    assert bracket["entry"]["source"] == "exchange"
    assert bracket["exit_legs"][0]["source"] == "exchange"
    assert res["sources"]["open_orders"] == "exchange"
    assert res["sources"]["journal"] == "local_journal"


def test_get_order_status_missing_tp():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs(tp_status="CANCELED"))
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "missing_tp"
    assert res["brackets"][0]["coverage"] == "missing_tp"


def test_get_order_status_missing_sl():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs(sl_status="CANCELED"))
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "missing_sl"
    assert res["brackets"][0]["coverage"] == "missing_sl"


def test_get_order_status_orphan_legs():
    fake = _FakeClient(
        open_orders=[
            {
                "orderId": 9001,
                "symbol": "BTCUSDT",
                "type": "STOP_MARKET",
                "reduceOnly": True,
                "closePosition": "true",
                "status": "NEW",
            }
        ]
    )
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "orphan_legs"
    assert res["brackets"] == []


def test_get_order_status_flat():
    fake = _FakeClient(open_orders=[])
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "flat"


def test_get_order_status_unknown_when_strategy_query_raises():
    _seed_bracket()
    fake = _FakeClient(strategy_error="strategy query failed: weight limit")
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "unknown"
    assert "weight limit" in res["coverage_reason"]
    bracket = res["brackets"][0]
    assert bracket["coverage"] == "unknown"
    assert "weight limit" in bracket["reason"]


def test_get_order_status_flat_after_journal_cancel():
    _seed_bracket()
    OrderJournal().record(
        {
            "account_id": "main",
            "symbol": "BTCUSDT",
            "kind": "cancel",
            "strategy_id": 42,
            "client_strategy_id": "cs42",
            "status": "cancelled",
        }
    )
    # A closed strategy makes strategyOpenOrder fail; the later cancel record
    # resolves the bracket to flat instead of unknown.
    fake = _FakeClient(strategy_error="strategy query failed: weight limit")
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "flat"
    assert res["brackets"][0]["coverage"] == "flat"


def test_get_order_status_flat_when_query_reports_strategy_absent():
    _seed_bracket()
    fake = _FakeClient(strategy_error="strategy query failed: Order does not exist")
    tools = _tools(fake)
    res = tools.get_order_status("main", "BTCUSDT")
    assert res["coverage"] == "flat"
    assert res["brackets"][0]["coverage"] == "flat"


# --- read-only guarantees ---------------------------------------------------


def test_get_order_status_and_list_known_orders_are_read_only():
    _seed_bracket()
    fake = _FakeClient(strategy_response=_legs())
    tools = _tools(fake)
    tools.get_order_status("main", "BTCUSDT")
    assert fake.calls
    for call in fake.calls:
        assert call[0] in ("get_open_orders", "get_strategy_open_order")

    fake2 = _FakeClient()
    tools2 = _tools(fake2)
    entries = tools2.list_known_orders("main", "BTCUSDT")
    assert fake2.calls == []  # no exchange call at all
    assert entries and entries[0]["symbol"] == "BTCUSDT"


def test_list_known_orders_newest_first_and_limit():
    OrderJournal().record({"account_id": "main", "symbol": "BTCUSDT", "client_order_id": "old"})
    OrderJournal().record({"account_id": "main", "symbol": "BTCUSDT", "client_order_id": "new"})
    tools = _tools(_FakeClient())
    entries = tools.list_known_orders("main", limit=1)
    assert len(entries) == 1
    assert entries[0]["client_order_id"] == "new"
    all_entries = tools.list_known_orders("main")
    assert [e["client_order_id"] for e in all_entries] == ["new", "old"]
