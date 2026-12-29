"""Phase 2 consolidation tests: discriminators, parity, profiles.

- Every wrong discriminator raises ToolSpecError naming the param + allowed set.
- Every one of the 74 pre-consolidation tool capabilities is reachable through
  one of the 16 consolidated tools (routing level).
- Profiles: full (default), core and readonly tool counts.
"""

import asyncio

import pytest

from aster_mcp.simple_server import SimpleAsterMCPServer
from aster_mcp.surface import CORE_TOOLS
from aster_mcp.tool_rules import ToolSpecError

MARKETS = {"FUTURES", "SPOT"}
CANCEL_SCOPES_FUTURES = {"ID", "CLIENT_ID", "LIST", "SYMBOL_ALL", "ALL", "STRATEGY"}
CANCEL_SCOPES_SPOT = {"ID", "CLIENT_ID", "SYMBOL_ALL"}
LIST_FILTERS = {"OPEN", "ALL", "KNOWN", "MY_TRADES"}
MD_FUTURES = {
    "TICKER", "BOOK", "BOOK_TICKER", "KLINES", "FUNDING",
    "FUNDING_INFO", "PREMIUM", "EXCHANGE_INFO", "OPENABLE_NOTIONAL",
}
MD_SPOT = {"TICKER", "PRICE", "BOOK", "BOOK_TICKER", "KLINES", "EXCHANGE_INFO", "TRADES"}
VIEWS_FUTURES = {
    "POSITIONS", "BALANCE", "ACCOUNT", "ACCOUNT_V4", "INCOME", "FEES",
    "LEVERAGE_BRACKET", "ADL", "MARGIN_HISTORY", "MULTI_ASSETS_MODE", "FORCE_ORDERS",
    "STP_MODE", "POSITION_SIDE_DUAL",
}
VIEWS_SPOT = {"ACCOUNT", "FEES", "TRANSACTIONS"}
SETTINGS = {
    "SET_LEVERAGE", "SET_MARGIN_MODE", "SET_POSITION_SIDE_DUAL",
    "GET_POSITION_SIDE_DUAL", "SET_MULTI_ASSETS_MODE", "SET_STP_MODE",
    "GET_STP_MODE", "MODIFY_POSITION_MARGIN", "ASSET_EXCHANGE",
    "TRANSFER_FUTURES", "TRANSFER_SPOT",
}


def _tool(name, toolset=None):
    server = SimpleAsterMCPServer(toolset=toolset)
    return server, asyncio.run(server.mcp.get_tool(name)).fn


def _assert_bad(fn, kwargs, param, allowed):
    with pytest.raises(ToolSpecError) as exc:
        fn(**kwargs)
    payload = exc.value.payload
    assert payload["param"] == param, payload
    assert set(payload["allowed"]) == set(allowed), payload
    assert payload["hint"], payload
    assert payload["retryable"] is True, payload


# --- discriminator errors -------------------------------------------------

def test_invalid_market_errors_everywhere():
    for name, kwargs in (
        ("order_cancel", {"account_id": "main", "symbol": "BTCUSDT", "scope": "ID"}),
        ("order_get", {"account_id": "main", "symbol": "BTCUSDT"}),
        ("order_list", {"account_id": "main"}),
        ("market_data", {"kind": "TICKER"}),
        ("account_get", {"account_id": "main", "view": "POSITIONS"}),
    ):
        _, fn = _tool(name)
        _assert_bad(fn, {"market": "BOGUS", **kwargs}, "market", MARKETS)


def test_order_cancel_scope_allowed_per_market():
    _, fn = _tool("order_cancel")
    _assert_bad(fn, {"account_id": "main", "symbol": "BTCUSDT", "scope": "BOGUS"},
                "scope", CANCEL_SCOPES_FUTURES)
    _assert_bad(fn, {"account_id": "main", "symbol": "BTCUSDT", "scope": "LIST", "market": "SPOT"},
                "scope", CANCEL_SCOPES_SPOT)


def test_order_list_filter_and_known_market_restriction():
    _, fn = _tool("order_list")
    _assert_bad(fn, {"account_id": "main", "filter": "BOGUS"}, "filter", LIST_FILTERS)
    _assert_bad(fn, {"account_id": "main", "filter": "KNOWN", "market": "SPOT"},
                "market", {"FUTURES"})


def test_strategy_modify_bad_mode():
    _, fn = _tool("strategy_modify")
    _assert_bad(fn, {"account_id": "main", "mode": "BOGUS"}, "mode", {"UPDATE", "REPLACE"})


def test_strategy_get_bad_filter():
    _, fn = _tool("strategy_get")
    _assert_bad(fn, {"account_id": "main", "strategy_type": "OTO", "filter": "BOGUS"},
                "filter", {"OPEN", "HISTORY"})


def test_chase_order_bad_mode():
    _, fn = _tool("chase_order")
    _assert_bad(fn, {"account_id": "main", "symbol": "BTCUSDT", "mode": "BOGUS"},
                "mode", {"PLACE", "UPDATE"})


def test_market_data_kind_allowed_per_market():
    _, fn = _tool("market_data")
    _assert_bad(fn, {"kind": "BOGUS"}, "kind", MD_FUTURES)
    _assert_bad(fn, {"kind": "FUNDING", "market": "SPOT"}, "kind", MD_SPOT)


def test_account_get_view_allowed_per_market():
    _, fn = _tool("account_get")
    _assert_bad(fn, {"account_id": "main", "view": "BOGUS"}, "view", VIEWS_FUTURES)
    _assert_bad(fn, {"account_id": "main", "view": "POSITIONS", "market": "SPOT"},
                "view", VIEWS_SPOT)


def test_account_set_bad_setting():
    _, fn = _tool("account_set")
    _assert_bad(fn, {"account_id": "main", "setting": "BOGUS"}, "setting", SETTINGS)


def test_server_info_bad_kind():
    _, fn = _tool("server_info")
    _assert_bad(fn, {"kind": "BOGUS"}, "kind", {"INFO", "PING"})


# --- capability parity: every old tool name -> new tool + discriminator ---

PARITY = [
    ("create_order", "order_place",
     {"account_id": "main", "symbol": "BTCUSDT", "side": "BUY", "order_type": "LIMIT",
      "quantity": 1, "price": 10, "time_in_force": "GTC"}, "create_order"),
    ("place_batch_orders", "order_place",
     {"account_id": "main", "orders": [{"symbol": "BTCUSDT"}]}, "place_batch_orders"),
    ("modify_order", "order_modify",
     {"account_id": "main", "symbol": "BTCUSDT", "quantity": 1, "price": 10, "order_id": 1},
     "modify_order"),
    ("modify_batch_orders", "order_modify",
     {"account_id": "main", "orders": [{"symbol": "BTCUSDT"}]}, "modify_batch_orders"),
    ("cancel_order", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "ID", "order_id": 1}, "cancel_order"),
    ("cancel_orders", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "STRATEGY", "strategy_id": 1},
     "cancel_orders"),
    ("cancel_all_orders", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "SYMBOL_ALL"}, "cancel_all_orders"),
    ("cancel_batch_orders", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "LIST", "order_id_list": [1]},
     "cancel_batch_orders"),
    ("cancel_spot_order", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "ID", "market": "SPOT", "order_id": 1},
     "cancel_spot_order"),
    ("cancel_spot_all_orders", "order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "SYMBOL_ALL", "market": "SPOT"},
     "cancel_spot_all_orders"),
    ("get_order", "order_get",
     {"account_id": "main", "symbol": "BTCUSDT", "order_id": 1}, "get_order"),
    ("get_open_order", "order_get",
     {"account_id": "main", "symbol": "BTCUSDT", "order_id": 1, "open": True}, "get_open_order"),
    ("get_spot_order", "order_get",
     {"account_id": "main", "symbol": "BTCUSDT", "order_id": 1, "market": "SPOT"},
     "get_spot_order"),
    ("get_spot_open_order", "order_get",
     {"account_id": "main", "symbol": "BTCUSDT", "order_id": 1, "market": "SPOT", "open": True},
     "get_spot_open_order"),
    ("get_open_orders", "order_list",
     {"account_id": "main", "filter": "OPEN"}, "get_open_orders"),
    ("get_all_orders", "order_list",
     {"account_id": "main", "filter": "ALL", "symbol": "BTCUSDT"}, "get_all_orders"),
    ("get_spot_open_orders", "order_list",
     {"account_id": "main", "filter": "OPEN", "market": "SPOT"}, "get_spot_open_orders"),
    ("get_spot_all_orders", "order_list",
     {"account_id": "main", "filter": "ALL", "market": "SPOT", "symbol": "BTCUSDT"},
     "get_spot_all_orders"),
    ("list_known_orders", "order_list",
     {"account_id": "main", "filter": "KNOWN"}, "list_known_orders"),
    ("get_my_trades", "order_list",
     {"account_id": "main", "filter": "MY_TRADES", "symbol": "BTCUSDT"}, "get_my_trades"),
    ("get_spot_my_trades", "order_list",
     {"account_id": "main", "filter": "MY_TRADES", "market": "SPOT", "symbol": "BTCUSDT"},
     "get_spot_my_trades"),
    ("get_order_status", "order_status",
     {"account_id": "main", "symbol": "BTCUSDT"}, "get_order_status"),
    ("place_strategy_order", "strategy_place",
     {"account_id": "main", "strategy_type": "OTO", "sub_orders": [{"symbol": "BTCUSDT"}]},
     "place_strategy_order"),
    ("update_strategy_order", "strategy_modify",
     {"account_id": "main", "mode": "UPDATE", "strategy_id": 1, "strategy_type": "OTO",
      "sub_orders": [{"symbol": "BTCUSDT"}]}, "update_strategy_order"),
    ("replace_strategy_legs", "strategy_modify",
     {"account_id": "main", "mode": "REPLACE", "symbol": "BTCUSDT", "new_price": 10.0,
      "strategy_id": 1, "role": "take_profit"}, "replace_strategy_legs"),
    ("get_strategy_open_order", "strategy_get",
     {"account_id": "main", "strategy_type": "OTO", "filter": "OPEN", "strategy_id": 1},
     "get_strategy_open_order"),
    ("get_strategy_history_order", "strategy_get",
     {"account_id": "main", "strategy_type": "OTO", "filter": "HISTORY", "strategy_id": 1},
     "get_strategy_history_order"),
    ("place_chase_order", "chase_order",
     {"account_id": "main", "symbol": "BTCUSDT", "mode": "PLACE", "side": "BUY", "quantity": 1},
     "place_chase_order"),
    ("update_chase_order", "chase_order",
     {"account_id": "main", "symbol": "BTCUSDT", "mode": "UPDATE", "strategy_id": 1},
     "update_chase_order"),
    ("countdown_cancel_all", "countdown_cancel_all",
     {"account_id": "main", "symbol": "BTCUSDT", "countdown_time": 1000},
     "countdown_cancel_all"),
    ("create_spot_order", "spot_place",
     {"account_id": "main", "symbol": "BTCUSDT", "side": "BUY", "order_type": "MARKET",
      "quantity": 1}, "create_spot_order"),
    # market_data futures
    ("get_ticker", "market_data", {"kind": "TICKER", "symbol": "BTCUSDT"}, "get_ticker"),
    ("get_order_book", "market_data", {"kind": "BOOK", "symbol": "BTCUSDT"}, "get_order_book"),
    ("get_klines", "market_data", {"kind": "KLINES", "symbol": "BTCUSDT"}, "get_klines"),
    ("get_premium_index", "market_data", {"kind": "PREMIUM"}, "get_premium_index"),
    ("get_funding_rate_history", "market_data", {"kind": "FUNDING"}, "get_funding_rate_history"),
    ("get_funding_info", "market_data", {"kind": "FUNDING_INFO"}, "get_funding_info"),
    ("get_exchange_info", "market_data", {"kind": "EXCHANGE_INFO"}, "get_exchange_info"),
    ("get_book_ticker", "market_data", {"kind": "BOOK_TICKER"}, "get_book_ticker"),
    ("get_remaining_openable_notional", "market_data",
     {"kind": "OPENABLE_NOTIONAL", "symbol": "BTCUSDT", "leverage": 10},
     "get_remaining_openable_notional"),
    # market_data spot
    ("get_spot_ticker", "market_data",
     {"kind": "TICKER", "market": "SPOT", "symbol": "BTCUSDT"}, "get_spot_ticker"),
    ("get_spot_price", "market_data",
     {"kind": "PRICE", "market": "SPOT"}, "get_spot_price"),
    ("get_spot_order_book", "market_data",
     {"kind": "BOOK", "market": "SPOT", "symbol": "BTCUSDT"}, "get_spot_order_book"),
    ("get_spot_klines", "market_data",
     {"kind": "KLINES", "market": "SPOT", "symbol": "BTCUSDT"}, "get_spot_klines"),
    ("get_spot_exchange_info", "market_data",
     {"kind": "EXCHANGE_INFO", "market": "SPOT"}, "get_spot_exchange_info"),
    ("get_spot_trades", "market_data",
     {"kind": "TRADES", "market": "SPOT", "symbol": "BTCUSDT"}, "get_spot_trades"),
    ("get_spot_book_ticker", "market_data",
     {"kind": "BOOK_TICKER", "market": "SPOT"}, "get_spot_book_ticker"),
    # account_get futures
    ("get_positions", "account_get",
     {"account_id": "main", "view": "POSITIONS"}, "get_positions"),
    ("get_balance", "account_get",
     {"account_id": "main", "view": "BALANCE"}, "get_balance"),
    ("get_account_info", "account_get",
     {"account_id": "main", "view": "ACCOUNT"}, "get_account_info"),
    ("get_account_v4", "account_get",
     {"account_id": "main", "view": "ACCOUNT_V4"}, "get_account_v4"),
    ("get_income", "account_get",
     {"account_id": "main", "view": "INCOME"}, "get_income"),
    ("get_commission_rate", "account_get",
     {"account_id": "main", "view": "FEES", "symbol": "BTCUSDT"}, "get_commission_rate"),
    ("get_leverage_bracket", "account_get",
     {"account_id": "main", "view": "LEVERAGE_BRACKET"}, "get_leverage_bracket"),
    ("get_adl_quantile", "account_get",
     {"account_id": "main", "view": "ADL"}, "get_adl_quantile"),
    ("get_position_margin_history", "account_get",
     {"account_id": "main", "view": "MARGIN_HISTORY", "symbol": "BTCUSDT"},
     "get_position_margin_history"),
    ("get_multi_assets_mode", "account_get",
     {"account_id": "main", "view": "MULTI_ASSETS_MODE"}, "get_multi_assets_mode"),
    ("get_force_orders", "account_get",
     {"account_id": "main", "view": "FORCE_ORDERS"}, "get_force_orders"),
    # account_get spot
    ("get_spot_account", "account_get",
     {"account_id": "main", "view": "ACCOUNT", "market": "SPOT"}, "get_spot_account"),
    ("get_spot_commission_rate", "account_get",
     {"account_id": "main", "view": "FEES", "market": "SPOT", "symbol": "BTCUSDT"},
     "get_spot_commission_rate"),
    ("get_spot_transaction_history", "account_get",
     {"account_id": "main", "view": "TRANSACTIONS", "market": "SPOT"},
     "get_spot_transaction_history"),
    # account_set
    ("set_leverage", "account_set",
     {"account_id": "main", "setting": "SET_LEVERAGE", "symbol": "BTCUSDT", "leverage": 10},
     "set_leverage"),
    ("set_margin_mode", "account_set",
     {"account_id": "main", "setting": "SET_MARGIN_MODE", "symbol": "BTCUSDT",
      "margin_mode": "ISOLATED"}, "set_margin_mode"),
    ("set_position_side_dual", "account_set",
     {"account_id": "main", "setting": "SET_POSITION_SIDE_DUAL", "dual_side_position": True},
     "set_position_side_dual"),
    ("get_position_side_dual", "account_set",
     {"account_id": "main", "setting": "GET_POSITION_SIDE_DUAL"}, "get_position_side_dual"),
    ("set_multi_assets_mode", "account_set",
     {"account_id": "main", "setting": "SET_MULTI_ASSETS_MODE", "enabled": True},
     "set_multi_assets_mode"),
    ("set_stp_mode", "account_set",
     {"account_id": "main", "setting": "SET_STP_MODE", "stp_mode": "EXPIRE_TAKER"},
     "set_stp_mode"),
    ("get_stp_mode", "account_set",
     {"account_id": "main", "setting": "GET_STP_MODE"}, "get_stp_mode"),
    ("modify_position_margin", "account_set",
     {"account_id": "main", "setting": "MODIFY_POSITION_MARGIN", "symbol": "BTCUSDT",
      "amount": 10}, "modify_position_margin"),
    ("asset_exchange", "account_set",
     {"account_id": "main", "setting": "ASSET_EXCHANGE"}, "asset_exchange"),
    ("transfer_funds", "account_set",
     {"account_id": "main", "setting": "TRANSFER_FUTURES", "asset": "USDT",
      "amount": 10, "transfer_type": 1}, "transfer_funds"),
    ("transfer_spot_futures", "account_set",
     {"account_id": "main", "setting": "TRANSFER_SPOT", "asset": "USDT",
      "amount": 10, "kind_type": "SPOT_FUTURE"}, "transfer_spot_futures"),
    # server
    ("ping", "server_info", {"kind": "PING"}, "ping"),
    ("get_server_info", "server_info", {"kind": "INFO"}, None),
]

METHODS = {row[3] for row in PARITY if row[3] is not None}


def test_parity_table_covers_all_74_old_tool_names():
    assert len(PARITY) == 74
    assert len({row[0] for row in PARITY}) == 74


def test_every_old_capability_routes_to_its_new_tool(monkeypatch):
    server = SimpleAsterMCPServer()
    calls = []

    def _make(name):
        def _rec(*args, **kwargs):
            calls.append((name, args, kwargs))
            return {"_called": name}
        return _rec

    for method in METHODS:
        monkeypatch.setattr(server.tools, method, _make(method))

    for old_name, new_name, kwargs, expected in PARITY:
        calls.clear()
        fn = asyncio.run(server.mcp.get_tool(new_name)).fn
        result = fn(**kwargs)
        if expected is None:
            assert isinstance(result, dict) and result.get("server_name") == "aster-mcp", old_name
        else:
            assert calls, f"{old_name} -> {new_name} did not call tools.{expected}"
            assert calls[-1][0] == expected, (old_name, calls[-1][0], expected)


# --- profiles -------------------------------------------------------------

def test_default_profile_is_full(monkeypatch):
    monkeypatch.delenv("ASTER_TOOLSET", raising=False)
    server = SimpleAsterMCPServer()
    assert server.toolset == "full"
    assert len(asyncio.run(server.mcp.list_tools())) == 16


def test_profile_tool_counts():
    full = SimpleAsterMCPServer(toolset="full")
    core = SimpleAsterMCPServer(toolset="core")
    readonly = SimpleAsterMCPServer(toolset="readonly")
    assert len(asyncio.run(full.mcp.list_tools())) == 16
    assert len(asyncio.run(core.mcp.list_tools())) == len(CORE_TOOLS) == 13
    assert len(asyncio.run(readonly.mcp.list_tools())) == 7


def test_readonly_disables_all_write_tools():
    from aster_mcp.surface import TOOL_META

    readonly = SimpleAsterMCPServer(toolset="readonly")
    names = {t.name for t in asyncio.run(readonly.mcp.list_tools())}
    write_tools = {n for n, m in TOOL_META.items() if "write" in m.tags}
    assert not (names & write_tools)
    assert names == set(TOOL_META) - write_tools


def test_toolset_env_var_selects_profile(monkeypatch):
    monkeypatch.setenv("ASTER_TOOLSET", "readonly")
    server = SimpleAsterMCPServer()
    assert server.toolset == "readonly"
    assert len(asyncio.run(server.mcp.list_tools())) == 7


def test_invalid_toolset_rejected():
    with pytest.raises(ValueError):
        SimpleAsterMCPServer(toolset="bogus")


def test_core_profile_includes_server_info():
    assert "server_info" in CORE_TOOLS


# --- B2: dry_run must never fall through to a destructive call -------------


def _recording(monkeypatch, server, names):
    calls = []

    def make(method):
        def _rec(*args, **kwargs):
            calls.append((method, args, kwargs))
            return {"_called": method}
        return _rec

    for method in names:
        monkeypatch.setattr(server.tools, method, make(method))
    return calls


DRY_RUN_CASES = [
    ("order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "SYMBOL_ALL", "dry_run": True},
     ["cancel_all_orders"]),
    ("order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "LIST",
      "order_id_list": [1], "dry_run": True},
     ["cancel_batch_orders"]),
    ("order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "ID", "market": "SPOT",
      "order_id": 1, "dry_run": True},
     ["cancel_spot_order"]),
    ("order_cancel",
     {"account_id": "main", "symbol": "BTCUSDT", "scope": "SYMBOL_ALL",
      "market": "SPOT", "dry_run": True},
     ["cancel_spot_all_orders"]),
    ("strategy_modify",
     {"account_id": "main", "mode": "UPDATE", "strategy_id": 1,
      "strategy_type": "OTO", "sub_orders": [{"symbol": "BTCUSDT"}], "dry_run": True},
     ["update_strategy_order"]),
    ("order_place",
     {"account_id": "main", "orders": [{"symbol": "BTCUSDT"}], "dry_run": True},
     ["place_batch_orders"]),
]


@pytest.mark.parametrize("tool,kwargs,methods", DRY_RUN_CASES)
def test_dry_run_unsupported_raises_and_calls_nothing(monkeypatch, tool, kwargs, methods):
    server = SimpleAsterMCPServer()
    calls = _recording(
        monkeypatch, server,
        methods + ["cancel_order", "cancel_orders", "create_order"],
    )
    fn = asyncio.run(server.mcp.get_tool(tool)).fn
    with pytest.raises(ToolSpecError) as exc:
        fn(**kwargs)
    payload = exc.value.payload
    assert payload["error"] == "DRY_RUN_UNSUPPORTED"
    assert payload["param"] == "dry_run"
    assert payload["allowed"] == []
    assert payload["hint"]
    assert "retryable: true" in str(exc.value)
    assert calls == []


# --- S1: order_place forwards every create_order kwarg ---------------------


def test_order_place_forwards_all_27_optional_params(monkeypatch):
    server = SimpleAsterMCPServer()
    captured = {}

    def fake_create_order(**kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(server.tools, "create_order", fake_create_order)
    fn = asyncio.run(server.mcp.get_tool("order_place")).fn
    params = {
        "account_id": "main",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 1.0,
        "price": 100.0,
        "stop_price": 99.0,
        "time_in_force": "GTC",
        "reduce_only": True,
        "close_position": False,
        "working_type": "MARK_PRICE",
        "price_protect": True,
        "position_side": "BOTH",
        "activation_price": 98.0,
        "callback_rate": 1.0,
        "new_client_order_id": "cid-1",
        "peg_price_type": "QUEUE_1",
        "stp_mode": "EXPIRE_TAKER",
        "new_order_resp_type": "ACK",
        "take_profit_price": 110.0,
        "stop_loss_price": 90.0,
        "exit_quantity": 0.5,
        "security_type": "USDT_FUTURES",
        "dry_run": True,
        "client_strategy_id": "cs-1",
        "recv_window": 5000,
        "nonce_window": 10000,
        "preflight": False,
    }
    assert len(params) - 1 == 27
    fn(**params)
    assert captured == params


# --- S2: chase_order UPDATE forbids PLACE-only fields ----------------------


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_chase_offset_type", "PERCENTAGE"),
        ("chase_offset_type", "PERCENTAGE"),
        ("time_in_force", "GTC"),
        ("reduce_only", True),
        ("position_side", "LONG"),
    ],
)
def test_chase_update_forbids_place_only_fields(monkeypatch, field, value):
    server = SimpleAsterMCPServer()
    calls = _recording(monkeypatch, server, ["update_chase_order"])
    fn = asyncio.run(server.mcp.get_tool("chase_order")).fn
    with pytest.raises(ToolSpecError) as exc:
        fn(account_id="main", symbol="BTCUSDT", mode="UPDATE",
           strategy_id=1, **{field: value})
    assert exc.value.param == field
    assert exc.value.code == "PARAM_FORBIDDEN"
    assert calls == []


# --- S3: strategy_modify REPLACE selector errors use ToolSpecError ---------


def test_strategy_modify_replace_requires_exactly_one_selector(monkeypatch):
    server = SimpleAsterMCPServer()
    calls = _recording(monkeypatch, server, ["replace_strategy_legs"])
    fn = asyncio.run(server.mcp.get_tool("strategy_modify")).fn
    with pytest.raises(ToolSpecError) as exc:
        fn(account_id="main", mode="REPLACE", symbol="BTCUSDT",
           new_price=1.0, role="take_profit")
    assert exc.value.param == "strategy_id|client_strategy_id"
    assert exc.value.payload["retryable"] is True
    with pytest.raises(ToolSpecError) as exc:
        fn(account_id="main", mode="REPLACE", symbol="BTCUSDT",
           new_price=1.0, strategy_id=1)
    assert exc.value.param == "strategy_sub_id|role"
    assert calls == []


# --- S6: restored per-branch limit defaults -------------------------------


def _call_and_last(monkeypatch, server, method, tool_name, kwargs):
    calls = _recording(monkeypatch, server, [method])
    fn = asyncio.run(server.mcp.get_tool(tool_name)).fn
    fn(**kwargs)
    assert calls and calls[-1][0] == method
    return calls[-1][1], calls[-1][2]


def test_restored_per_branch_limit_defaults(monkeypatch):
    server = SimpleAsterMCPServer()
    args, _ = _call_and_last(
        monkeypatch, server, "get_spot_trades", "market_data",
        {"market": "SPOT", "kind": "TRADES", "symbol": "BTCUSDT"},
    )
    assert args == ("BTCUSDT", 500)

    args, _ = _call_and_last(
        monkeypatch, server, "list_known_orders", "order_list",
        {"account_id": "main", "filter": "KNOWN"},
    )
    assert args == ("main", None, 50)

    args, _ = _call_and_last(
        monkeypatch, server, "get_position_margin_history", "account_get",
        {"account_id": "main", "view": "MARGIN_HISTORY", "symbol": "BTCUSDT"},
    )
    assert args[-1] == 500

    args, _ = _call_and_last(
        monkeypatch, server, "get_force_orders", "account_get",
        {"account_id": "main", "view": "FORCE_ORDERS"},
    )
    assert args[-1] == 50

    args, _ = _call_and_last(
        monkeypatch, server, "list_known_orders", "order_list",
        {"account_id": "main", "filter": "KNOWN", "limit": 7},
    )
    assert args[-1] == 7


# --- S7: read views moved out of account_set -------------------------------


def test_account_get_exposes_stp_mode_and_position_side_dual_views(monkeypatch):
    server = SimpleAsterMCPServer()
    calls = _recording(monkeypatch, server, ["get_stp_mode", "get_position_side_dual"])
    fn = asyncio.run(server.mcp.get_tool("account_get")).fn
    fn(account_id="main", view="STP_MODE")
    assert calls[-1][0] == "get_stp_mode"
    fn(account_id="main", view="POSITION_SIDE_DUAL")
    assert calls[-1][0] == "get_position_side_dual"


# --- S9: order_cancel CLIENT_ID and ALL branches ---------------------------


def test_order_cancel_client_id_and_all_routes(monkeypatch):
    server = SimpleAsterMCPServer()
    calls = _recording(monkeypatch, server, ["cancel_order", "cancel_orders"])
    fn = asyncio.run(server.mcp.get_tool("order_cancel")).fn

    fn(account_id="main", symbol="BTCUSDT", scope="CLIENT_ID",
       orig_client_order_id="cid")
    assert calls[-1][0] == "cancel_order"
    assert calls[-1][2]["orig_client_order_id"] == "cid"

    calls.clear()
    fn(account_id="main", symbol="BTCUSDT", scope="CLIENT_ID",
       orig_client_order_id="cid", dry_run=True)
    assert calls[-1][0] == "cancel_orders"
    assert calls[-1][2]["dry_run"] is True
    assert calls[-1][2]["client_order_id"] == "cid"

    calls.clear()
    fn(account_id="main", symbol="BTCUSDT", scope="ALL")
    assert calls[-1][0] == "cancel_orders"
    assert calls[-1][2]["cancel_all"] is True
