"""Test-wide isolation: never touch the real user config dir for the journal,
and never hit the network for create_order preflight exchangeInfo lookups."""

import json
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_order_journal(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTER_MCP_JOURNAL_PATH", str(tmp_path / "orders.jsonl"))
    monkeypatch.setenv("ASTER_MCP_JOURNAL_ENABLED", "1")


def _load_exchange_info_fixture():
    here = Path(__file__).resolve()
    for ancestor in here.parents:
        candidate = ancestor / "research" / "docs" / "exchangeinfo-btcusdt.json"
        if candidate.exists():
            return json.loads(candidate.read_text())
    return None


@pytest.fixture(autouse=True)
def _offline_exchange_info(monkeypatch):
    """Serve the BTCUSDT exchangeInfo fixture instead of any HTTP call.

    create_order preflight fetches exchangeInfo through ``_exchange_info_fetcher``;
    replacing it keeps every test offline. Tests that need a violation or a
    fetch failure override the method on the instance/class themselves.
    """
    payload = _load_exchange_info_fixture()
    if payload is None:
        return

    from aster_mcp.tools import AsterMCPTools

    def _fixture_fetcher(self, base_url):
        def fetcher(symbol):
            return payload

        return fetcher

    monkeypatch.setattr(AsterMCPTools, "_exchange_info_fetcher", _fixture_fetcher)
