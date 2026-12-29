"""Offline unit tests for scripts/probe_order_matrix.py (T9).

No network, no credentials. The probe's pure builders/evaluators and its
execution layer are exercised with fakes.
"""

import importlib.util
import io
import json
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "probe_order_matrix.py"
DOC_SNAPSHOT = REPO_ROOT.parent / "research" / "docs" / "futures-v3.md"


def _load_probe(name="probe_order_matrix"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe = _load_probe()


@pytest.fixture
def ctx():
    return {
        "symbol": "BTCUSDT",
        "position_mode": "one-way",
        "quantity": "0.01",
        "price": "5000",
        "stop_price": "1000",
        "tp_price": "1000000",
        "activation_price": "1000000",
        "run_id": "test123",
    }


def _ok(data):
    return {"ok": True, "data": data, "error": None}


def _err(message):
    return {"ok": False, "data": None, "error": message}


# ---------------------------------------------------------------------------
# Builders: documented wire param names
# ---------------------------------------------------------------------------

def test_item1_builder_uses_peg_params_and_price_zero(ctx):
    reqs = {r.label: r for r in probe.build_item1(ctx)}
    zero = reqs["peg_price_zero"]
    assert zero.method == "POST"
    assert zero.path == "/fapi/v3/order"
    assert zero.params["type"] == "LIMIT"
    assert zero.params["timeInForce"] == "GTC"
    assert zero.params["pegPriceType"] == "COUNTERPARTY_1"
    assert zero.params["price"] == "0"
    assert zero.params["symbol"] == "BTCUSDT"
    assert zero.params["side"] == "BUY"
    assert zero.params["quantity"] == "0.01"
    nonzero = reqs["peg_price_nonzero"]
    assert nonzero.params["price"] == "5000"
    assert nonzero.params["pegPriceType"] == "COUNTERPARTY_1"


def test_item2_builder_uses_order_level_stpmode(ctx):
    reqs = probe.build_item2(ctx)
    assert len(reqs) == 1
    req = reqs[0]
    assert req.method == "POST"
    assert req.path == "/fapi/v3/order"
    assert req.params["stpMode"] == "EXPIRE_BOTH"
    assert req.params["type"] == "LIMIT"


def test_item3_builder_oto_trigger_wiring(ctx):
    reqs = probe.build_item3(ctx)
    assert len(reqs) == 1
    req = reqs[0]
    assert req.method == "POST"
    assert req.path == "/fapi/v3/placeStrategyOrder"
    assert req.params["strategyType"] == "OTO"
    assert "subOrderList" in req.params
    legs = json.loads(req.params["subOrderList"])
    assert len(legs) == 2
    for leg in legs:
        assert leg["securityType"] == "USDT_FUTURES"
        assert leg["symbol"] == "BTCUSDT"
        assert "strategySubId" in leg
    assert legs[0]["strategySubId"] == "1"
    assert legs[1]["strategySubId"] == "2"
    assert legs[0]["firstDrivenId"] == "1"
    assert legs[0]["firstDrivenOn"] == "FILLED"
    assert legs[0]["firstTrigger"] == "PLACE_ORDER"
    assert legs[1]["type"] == "STOP_MARKET"
    assert legs[1]["stopPrice"] == "1000"
    assert legs[1]["closePosition"] is True
    for leg in legs:
        assert leg["firstDrivenId"] == "1"
        assert leg["secondDrivenId"] == "2"


def test_item3_followup_queries_strategy_open_order(ctx):
    reqs = probe.followup_item3(ctx, {"place_oto": _ok({"strategyId": 777})}, 1)
    assert len(reqs) == 1
    req = reqs[0]
    assert req.method == "GET"
    assert req.path == "/fapi/v3/strategyOpenOrder"
    assert req.params["strategyType"] == "OTO"
    assert req.params["strategyId"] == "777"


def test_item4_builder_tests_close_position_with_and_without_reduce_only(ctx):
    reqs = {r.label: r for r in probe.build_item4(ctx)}
    with_ro = reqs["close_pos_with_reduce_only"]
    without_ro = reqs["close_pos_only"]
    assert with_ro.path == "/fapi/v3/order"
    assert with_ro.params["type"] == "STOP_MARKET"
    assert with_ro.params["closePosition"] == "true"
    assert with_ro.params["reduceOnly"] == "true"
    assert "quantity" not in with_ro.params
    assert without_ro.params["closePosition"] == "true"
    assert "reduceOnly" not in without_ro.params


def test_item5_and_item6_build_oco_two_legs(ctx):
    for build in (probe.build_item5, probe.build_item6):
        reqs = build(ctx)
        assert len(reqs) == 1
        req = reqs[0]
        assert req.method == "POST"
        assert req.path == "/fapi/v3/placeStrategyOrder"
        assert req.params["strategyType"] == "OCO"
        legs = json.loads(req.params["subOrderList"])
        assert len(legs) == 2
        assert {leg["type"] for leg in legs} == {
            "STOP_MARKET",
            "TAKE_PROFIT_MARKET",
        }
        assert all(leg["strategySubId"] in ("1", "2") for leg in legs)
        assert all(leg["closePosition"] is True for leg in legs)
        for leg in legs:
            assert "firstDrivenId" in leg
            assert "secondDrivenId" in leg


def test_item5_followup_queries_then_cancels_leg(ctx):
    query = probe.followup_item5(
        ctx,
        {"place_oco": _ok({"strategyId": 55, "failureCode": 0})},
        1,
    )
    assert len(query) == 1
    assert query[0].method == "GET"
    assert query[0].path == "/fapi/v3/strategyOpenOrder"
    assert query[0].params["strategyType"] == "OCO"
    assert query[0].params["strategyId"] == "55"

    before = _ok(
        {
            "subOrders": [
                {"orderId": 101, "strategySubId": 1, "status": "NEW"},
                {"orderId": 102, "strategySubId": 2, "status": "NEW"},
            ]
        }
    )
    cancel = probe.followup_item5(
        ctx, {"place_oco": _ok({"strategyId": 55}), "query_before": before}, 2
    )
    assert len(cancel) == 1
    assert cancel[0].method == "DELETE"
    assert cancel[0].path == "/fapi/v3/order"
    assert cancel[0].params["orderId"] == "101"
    assert cancel[0].params["symbol"] == "BTCUSDT"


def test_item7_builder_callback_rate_boundaries(ctx):
    reqs = {r.label: r for r in probe.build_item7(ctx)}
    order5 = reqs["order_cb5"]
    assert order5.method == "POST"
    assert order5.path == "/fapi/v3/order"
    assert order5.params["type"] == "TRAILING_STOP_MARKET"
    assert order5.params["callbackRate"] == "5"
    assert order5.params["activationPrice"] == "1000000"

    for label, rate in (("batch_cb4", "4"), ("batch_cb5", "5")):
        req = reqs[label]
        assert req.method == "POST"
        assert req.path == "/fapi/v3/batchOrders"
        batch = json.loads(req.params["batchOrders"])
        assert isinstance(batch, list) and len(batch) == 1
        assert batch[0]["callbackRate"] == rate
        assert batch[0]["type"] == "TRAILING_STOP_MARKET"
        assert batch[0]["activationPrice"] == "1000000"


def test_hedge_mode_adds_position_side(ctx):
    hedge_ctx = dict(ctx, position_mode="hedge")
    req = probe.build_item2(hedge_ctx)[0]
    assert req.params["positionSide"] == "LONG"


# ---------------------------------------------------------------------------
# Param names asserted literally against the doc snapshot
# ---------------------------------------------------------------------------

def test_probe_param_names_exist_in_doc_snapshot():
    if not DOC_SNAPSHOT.exists():
        pytest.skip("doc snapshot not present in this checkout")
    text = DOC_SNAPSHOT.read_text(encoding="utf-8")
    names = [
        "symbol", "side", "type", "timeInForce", "quantity", "price",
        "stopPrice", "closePosition", "reduceOnly", "pegPriceType", "stpMode",
        "workingType", "priceProtect", "activationPrice", "callbackRate",
        "positionSide", "strategyType", "subOrderList", "strategySubId",
        "securityType", "firstDrivenId", "firstDrivenOn", "firstTrigger",
        "secondDrivenId", "secondDrivenOn", "secondTrigger", "batchOrders",
        "orderId", "strategyId", "clientStrategyId",
    ]
    for name in names:
        assert name in text, f"{name} not found in doc snapshot"
    for path in (
        "/fapi/v3/order",
        "/fapi/v3/batchOrders",
        "/fapi/v3/placeStrategyOrder",
        "/fapi/v3/strategyOpenOrder",
    ):
        assert path in text, f"{path} not found in doc snapshot"


# ---------------------------------------------------------------------------
# Evaluators: representative fake responses -> PASS / FAIL
# ---------------------------------------------------------------------------

def test_eval_item1_pass_and_fail(ctx):
    verdict, _ = probe.eval_item1(
        ctx,
        {
            "peg_price_zero": _ok({"orderId": 1, "status": "NEW"}),
            "peg_price_nonzero": _err("Aster API 400: -5035 INVALID_PEG_PRICE"),
        },
    )
    assert verdict == "PASS"
    verdict, _ = probe.eval_item1(
        ctx,
        {
            "peg_price_zero": _err("Aster API 400: -5036 PEG_PRICE_NOT_SUPPORTED"),
            "peg_price_nonzero": _err("Aster API 400: -5036"),
        },
    )
    assert verdict == "FAIL"


def test_eval_item2_pass_and_fail(ctx):
    assert probe.eval_item2(ctx, {"order_stpmode": _ok({"status": "NEW"})})[0] == "PASS"
    assert probe.eval_item2(ctx, {"order_stpmode": _err("-1106")})[0] == "FAIL"


def test_eval_item3_pass_and_fail(ctx):
    legs = {
        "strategyId": 123,
        "subOrders": [
            {"orderId": 1, "strategySubId": 1, "status": "NEW",
             "firstDrivenId": 1, "firstDrivenOn": "FILLED",
             "firstTrigger": "PLACE_ORDER"},
            {"orderId": 2, "strategySubId": 2, "status": "NEW"},
        ],
    }
    verdict, evidence = probe.eval_item3(
        ctx,
        {"place_oto": _ok({"strategyId": 123, "failureCode": 0}),
         "query_open": _ok(legs)},
    )
    assert verdict == "PASS"
    assert "trigger wiring" in evidence
    verdict, _ = probe.eval_item3(
        ctx,
        {"place_oto": _ok({"strategyId": 0, "failureCode": -4142})},
    )
    assert verdict == "FAIL"


def test_eval_item4_pass_and_fail(ctx):
    verdict, _ = probe.eval_item4(
        ctx,
        {
            "close_pos_with_reduce_only": _ok({"orderId": 1}),
            "close_pos_only": _err("-4138 REDUCE_ONLY_MUST_BE_TRUE"),
        },
    )
    assert verdict == "PASS"
    verdict, _ = probe.eval_item4(
        ctx,
        {
            "close_pos_with_reduce_only": _err("-4138"),
            "close_pos_only": _err("-4138"),
        },
    )
    assert verdict == "FAIL"


def test_eval_item5_pass_and_fail(ctx):
    before = {
        "subOrders": [
            {"orderId": 10, "strategySubId": 1, "status": "NEW"},
            {"orderId": 11, "strategySubId": 2, "status": "NEW"},
        ]
    }
    after = {"subOrders": [{"orderId": 11, "strategySubId": 2, "status": "NEW"}]}
    verdict, evidence = probe.eval_item5(
        ctx,
        {
            "place_oco": _ok({"strategyId": 7, "failureCode": 0}),
            "query_before": _ok(before),
            "cancel_leg": {
                **_ok({"orderId": 10, "status": "CANCELED"}),
                "request": {"method": "DELETE", "path": "/fapi/v3/order",
                            "params": {"orderId": "10"}},
            },
            "query_after": _ok(after),
        },
    )
    assert verdict == "PASS"
    assert "sibling leg still open" in evidence
    verdict, _ = probe.eval_item5(
        ctx,
        {
            "place_oco": _ok({"strategyId": 7}),
            "query_before": _ok(before),
            "cancel_leg": _err("-2011 UNKNOWN_ORDER"),
        },
    )
    assert verdict == "FAIL"


def test_eval_item6_pass_and_fail(ctx):
    before = {
        "subOrders": [
            {"orderId": 20, "strategySubId": 1, "status": "NEW"},
            {"orderId": 21, "strategySubId": 2, "status": "NEW"},
        ]
    }
    after = {"subOrders": [{"orderId": 21, "strategySubId": 2, "status": "CANCELED"}]}
    verdict, _ = probe.eval_item6(
        ctx,
        {
            "place_oco": _ok({"strategyId": 9, "failureCode": 0}),
            "query_before": _ok(before),
            "cancel_leg": {
                **_ok({"orderId": 20, "status": "CANCELED"}),
                "request": {"params": {"orderId": "20"}},
            },
            "query_after": _ok(after),
        },
    )
    assert verdict == "PASS"
    verdict, _ = probe.eval_item6(
        ctx,
        {"place_oco": _ok({"strategyId": 0, "failureCode": -4142})},
    )
    assert verdict == "FAIL"


def test_eval_item7_pass_and_fail(ctx):
    verdict, evidence = probe.eval_item7(
        ctx,
        {
            "order_cb5": _ok({"orderId": 1}),
            "batch_cb4": _ok([{"orderId": 2}]),
            "batch_cb5": _err("-1115 invalid callbackRate"),
        },
    )
    assert verdict == "PASS"
    assert "callbackRate=5 rejected" in evidence
    verdict, _ = probe.eval_item7(
        ctx,
        {
            "order_cb5": _err("-1115"),
            "batch_cb4": _ok([{"orderId": 2}]),
        },
    )
    assert verdict == "FAIL"


# ---------------------------------------------------------------------------
# Execution layer: dry run, import safety, mainnet guard, secrets
# ---------------------------------------------------------------------------

class _SpySender:
    def __init__(self):
        self.calls = []

    def __call__(self, method, path, params):
        self.calls.append((method, path, params))
        return {"orderId": 1, "status": "NEW"}


def test_dry_run_makes_zero_sender_calls(ctx):
    spy = _SpySender()
    out = io.StringIO()
    summary = probe.run_probe(
        ctx,
        [1, 2, 3, 4, 5, 6, 7],
        sender=spy,
        place=False,
        printer=lambda line: out.write(line + "\n"),
    )
    assert spy.calls == []
    assert len(summary) == 7
    assert all(row["verdict"] == "UNKNOWN" for row in summary)
    text = out.getvalue()
    summary_lines = [ln for ln in text.splitlines() if ln.startswith("ITEM ")]
    assert len(summary_lines) == 7
    for number in range(1, 8):
        assert f"ITEM {number} " in text


def test_main_without_place_is_dry_run_and_exits_zero(capsys):
    rc = probe.main([])
    captured = capsys.readouterr()
    assert rc == 0
    assert "ITEM 1 PEG_PRICE_ZERO: UNKNOWN - dry run" in captured.out
    assert "/fapi/v3/placeStrategyOrder" in captured.out


def test_dry_run_output_contains_no_secret_material(ctx):
    out = io.StringIO()
    probe.run_probe(
        ctx,
        [1, 2, 3, 4, 5, 6, 7],
        sender=None,
        place=False,
        printer=lambda line: out.write(line + "\n"),
    )
    text = out.getvalue().lower()
    for token in ("signature", "private_key", "privatekey", "api_key", "apikey", "secret"):
        assert token not in text


def test_mainnet_guard_raises_on_place():
    with pytest.raises(probe.MainnetRefusal):
        probe.guard_base_url("https://fapi.asterdex.com", place=True)
    with pytest.raises(probe.MainnetRefusal):
        probe.guard_base_url("https://sapi.asterdex.com", place=True)
    # Testnet host must not raise.
    probe.guard_base_url("https://fapi.asterdex-testnet.com", place=True)
    # Dry run is never blocked.
    probe.guard_base_url("https://fapi.asterdex.com", place=False)


def test_main_blocks_place_against_mainnet(capsys):
    rc = probe.main(["--place", "--base-url", "https://fapi.asterdex.com"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "REFUSED" in captured.err
    assert "mainnet" in captured.err.lower()


def test_module_import_has_no_side_effects(capsys):
    _load_probe("probe_order_matrix_reimport")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_parse_items_rejects_unknown():
    assert probe.parse_items("3,4") == [3, 4]
    with pytest.raises(ValueError):
        probe.parse_items("9")
    with pytest.raises(ValueError):
        probe.parse_items("")
