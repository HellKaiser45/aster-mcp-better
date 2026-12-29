"""Testnet probe for the 7 undocumented Aster futures v3 order behaviours (T9).

Layout:
  * Pure request builders (``build_itemN`` + stage-based ``followup_itemN``)
    and pure response evaluators (``eval_itemN``) -- no network, import-safe.
  * A thin execution layer (``run_probe``) that takes an injectable sender
    callable, so unit tests can drive it with fakes.
  * Default mode is a DRY RUN: with no ``--place`` flag it prints the planned
    requests and performs zero HTTP calls. With ``--place`` it refuses to run
    against a mainnet base URL.

The 7 items mirror section 5 of artifacts/research/aster-dex-api-v3-order-types.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

TESTNET_BASE_URL = "https://fapi.asterdex-testnet.com"
MAINNET_HOSTS = {"asterdex.com", "fapi.asterdex.com", "sapi.asterdex.com"}

ORDER_PATH = "/fapi/v3/order"
BATCH_PATH = "/fapi/v3/batchOrders"
STRATEGY_PLACE_PATH = "/fapi/v3/placeStrategyOrder"
STRATEGY_OPEN_PATH = "/fapi/v3/strategyOpenOrder"

DEFAULT_QTY = "0.01"
DEFAULT_LIMIT_PRICE = "5000"
DEFAULT_STOP_PRICE = "1000"
DEFAULT_TP_PRICE = "1000000"
DEFAULT_ACTIVATION_PRICE = "1000000"


@dataclass
class Req:
    """One wire request the probe would send."""

    label: str
    method: str
    path: str
    params: Dict[str, Any]

    def public_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "method": self.method,
            "path": self.path,
            "params": self.params,
        }


def _position_side(ctx: Dict[str, Any], entry_side: str) -> Optional[str]:
    mode = str(ctx.get("position_mode", "one-way")).lower()
    if mode in ("hedge", "hedged"):
        return "LONG" if entry_side.upper() == "BUY" else "SHORT"
    return None


def _client_id(ctx: Dict[str, Any], tag: str) -> str:
    return f"probe-{ctx.get('run_id', 't9')}-{tag}"


def _strategy_query_params(
    strategy_type: str,
    strategy_id: Optional[Any] = None,
    client_strategy_id: Optional[str] = None,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"strategyType": strategy_type}
    if strategy_id is not None:
        params["strategyId"] = str(strategy_id)
    elif client_strategy_id:
        params["clientStrategyId"] = client_strategy_id
    return params


# ---------------------------------------------------------------------------
# Item 1 -- pegPriceType (BBO pegging) on POST /fapi/v3/order, price=0 required
# ---------------------------------------------------------------------------

def build_item1(ctx: Dict[str, Any]) -> List[Req]:
    symbol = ctx["symbol"]
    base: Dict[str, Any] = {
        "symbol": symbol,
        "side": "BUY",
        "type": "LIMIT",
        "timeInForce": "GTC",
        "quantity": ctx["quantity"],
    }
    ps = _position_side(ctx, "BUY")
    if ps:
        base["positionSide"] = ps
    zero = dict(base, price="0", pegPriceType="COUNTERPARTY_1")
    nonzero = dict(base, price=str(ctx["price"]), pegPriceType="COUNTERPARTY_1")
    return [
        Req("peg_price_zero", "POST", ORDER_PATH, zero),
        Req("peg_price_nonzero", "POST", ORDER_PATH, nonzero),
    ]


def eval_item1(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    zero = results.get("peg_price_zero")
    nonzero = results.get("peg_price_nonzero")
    if zero is None:
        return "UNKNOWN", "peg_price_zero request was not executed"
    z_ok = _accepted(zero)
    n_ok = _accepted(nonzero) if nonzero is not None else None
    if z_ok and n_ok is False:
        return "PASS", f"price=0 accepted; price!=0 rejected: {_err_text(nonzero)}"
    if z_ok and n_ok:
        return "FAIL", "price=0 accepted but price!=0 also accepted (doc expects -5035)"
    if not z_ok:
        return "FAIL", f"price=0 rejected: {_err_text(zero)}"
    return "UNKNOWN", "insufficient responses to evaluate pegPriceType"


# ---------------------------------------------------------------------------
# Item 2 -- order-level stpMode on POST /fapi/v3/order
# ---------------------------------------------------------------------------

def build_item2(ctx: Dict[str, Any]) -> List[Req]:
    params: Dict[str, Any] = {
        "symbol": ctx["symbol"],
        "side": "BUY",
        "type": "LIMIT",
        "timeInForce": "GTC",
        "quantity": ctx["quantity"],
        "price": str(ctx["price"]),
        "stpMode": "EXPIRE_BOTH",
    }
    ps = _position_side(ctx, "BUY")
    if ps:
        params["positionSide"] = ps
    return [Req("order_stpmode", "POST", ORDER_PATH, params)]


def eval_item2(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    result = results.get("order_stpmode")
    if result is None:
        return "UNKNOWN", "order_stpmode request was not executed"
    if _accepted(result):
        return "PASS", "order-level stpMode=EXPIRE_BOTH accepted on POST /fapi/v3/order"
    return "FAIL", f"order-level stpMode rejected: {_err_text(result)}"


# ---------------------------------------------------------------------------
# Item 3 -- OTO trigger wiring (firstDrivenId/firstDrivenOn/firstTrigger)
# ---------------------------------------------------------------------------

def build_item3(ctx: Dict[str, Any]) -> List[Req]:
    symbol = ctx["symbol"]
    ps = _position_side(ctx, "BUY")
    entry: Dict[str, Any] = {
        "strategySubId": "1",
        "securityType": "USDT_FUTURES",
        "symbol": symbol,
        "side": "BUY",
        "type": "LIMIT",
        "timeInForce": "GTC",
        "quantity": ctx["quantity"],
        "price": str(ctx["price"]),
        "firstDrivenId": "1",
        "firstDrivenOn": "FILLED",
        "firstTrigger": "PLACE_ORDER",
        "secondDrivenId": "2",
    }
    exit_leg: Dict[str, Any] = {
        "strategySubId": "2",
        "securityType": "USDT_FUTURES",
        "symbol": symbol,
        "side": "SELL",
        "type": "STOP_MARKET",
        "stopPrice": str(ctx["stop_price"]),
        "closePosition": True,
        "workingType": "MARK_PRICE",
        "priceProtect": True,
        "firstDrivenId": "1",
        "secondDrivenId": "2",
    }
    if ps:
        entry["positionSide"] = ps
        exit_leg["positionSide"] = ps
    params = {
        "strategyType": "OTO",
        "subOrderList": json.dumps([entry, exit_leg], separators=(",", ":")),
        "clientStrategyId": _client_id(ctx, "oto"),
    }
    return [Req("place_oto", "POST", STRATEGY_PLACE_PATH, params)]


def followup_item3(
    ctx: Dict[str, Any], results: Dict[str, Any], stage: int
) -> List[Req]:
    if stage != 1:
        return []
    place = results.get("place_oto")
    if not _accepted(place):
        return []
    sid = _strategy_id_from(place)
    cid = _client_id(ctx, "oto")
    params = _strategy_query_params(
        "OTO",
        strategy_id=sid,
        client_strategy_id=None if sid is not None else cid,
    )
    return [Req("query_open", "GET", STRATEGY_OPEN_PATH, params)]


def eval_item3(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    place = results.get("place_oto")
    if place is None:
        return "UNKNOWN", "place_oto request was not executed"
    if not _accepted(place):
        return "FAIL", f"OTO placement rejected: {_err_text(place)}"
    query = results.get("query_open")
    if not query or not query.get("ok"):
        return "UNKNOWN", f"OTO accepted but strategyOpenOrder query failed: {_err_text(query)}"
    legs = _extract_sub_orders(query.get("data"))
    if not legs:
        return "UNKNOWN", "OTO accepted but strategyOpenOrder returned no sub-order legs"
    wiring = [
        (
            leg.get("strategySubId"),
            leg.get("firstDrivenId"),
            leg.get("firstDrivenOn"),
            leg.get("firstTrigger"),
        )
        for leg in legs
    ]
    return "PASS", f"OTO accepted; {len(legs)} legs; trigger wiring={wiring}"


# ---------------------------------------------------------------------------
# Item 4 -- closePosition=true combined with reduceOnly=true
# ---------------------------------------------------------------------------

def build_item4(ctx: Dict[str, Any]) -> List[Req]:
    base: Dict[str, Any] = {
        "symbol": ctx["symbol"],
        "side": "SELL",
        "type": "STOP_MARKET",
        "stopPrice": str(ctx["stop_price"]),
        "closePosition": "true",
    }
    ps = _position_side(ctx, "BUY")
    if ps:
        base["positionSide"] = ps
    with_ro = dict(base, reduceOnly="true")
    without_ro = dict(base)
    return [
        Req("close_pos_with_reduce_only", "POST", ORDER_PATH, with_ro),
        Req("close_pos_only", "POST", ORDER_PATH, without_ro),
    ]


def eval_item4(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    a = results.get("close_pos_with_reduce_only")
    b = results.get("close_pos_only")
    if a is None or b is None:
        return "UNKNOWN", "closePosition/reduceOnly requests were not executed"
    a_ok = _accepted(a)
    b_ok = _accepted(b)
    if a_ok and not b_ok:
        return (
            "PASS",
            f"closePosition+reduceOnly accepted; closePosition alone rejected: {_err_text(b)}",
        )
    if b_ok and not a_ok:
        return (
            "PASS",
            f"closePosition alone accepted; closePosition+reduceOnly rejected: {_err_text(a)}",
        )
    if a_ok and b_ok:
        return "PASS", "both accepted; reduceOnly is optional with closePosition"
    return (
        "FAIL",
        f"both rejected: with_reduceOnly={_err_text(a)}; without_reduceOnly={_err_text(b)}",
    )


# ---------------------------------------------------------------------------
# Items 5 & 6 -- strategy leg cancel: place OCO, cancel one leg, re-query
# ---------------------------------------------------------------------------

def _build_oco(ctx: Dict[str, Any], prefix: str) -> Req:
    symbol = ctx["symbol"]
    ps = _position_side(ctx, "BUY")
    legs: List[Dict[str, Any]] = [
        {
            "strategySubId": "1",
            "securityType": "USDT_FUTURES",
            "symbol": symbol,
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": str(ctx["stop_price"]),
            "closePosition": True,
            "firstDrivenId": "2",
            "secondDrivenId": "1",
            "firstDrivenOn": "FILLED",
            "firstTrigger": "CANCEL_ORDER",
        },
        {
            "strategySubId": "2",
            "securityType": "USDT_FUTURES",
            "symbol": symbol,
            "side": "SELL",
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": str(ctx["tp_price"]),
            "closePosition": True,
            "firstDrivenId": "1",
            "secondDrivenId": "2",
            "firstDrivenOn": "FILLED",
            "firstTrigger": "CANCEL_ORDER",
        },
    ]
    if ps:
        for leg in legs:
            leg["positionSide"] = ps
    params = {
        "strategyType": "OCO",
        "subOrderList": json.dumps(legs, separators=(",", ":")),
        "clientStrategyId": _client_id(ctx, prefix),
    }
    return Req("place_oco", "POST", STRATEGY_PLACE_PATH, params)


def build_item5(ctx: Dict[str, Any]) -> List[Req]:
    return [_build_oco(ctx, "oco5")]


def build_item6(ctx: Dict[str, Any]) -> List[Req]:
    return [_build_oco(ctx, "oco6")]


def _followup_leg_cancel(
    ctx: Dict[str, Any], results: Dict[str, Any], stage: int, prefix: str
) -> List[Req]:
    place = results.get("place_oco")
    if stage == 1:
        if not _accepted(place):
            return []
        sid = _strategy_id_from(place)
        params = _strategy_query_params(
            "OCO",
            strategy_id=sid,
            client_strategy_id=None if sid is not None else _client_id(ctx, prefix),
        )
        return [Req("query_before", "GET", STRATEGY_OPEN_PATH, params)]
    if stage == 2:
        query = results.get("query_before")
        if not query or not query.get("ok"):
            return []
        legs = _extract_sub_orders(query.get("data"))
        if not legs:
            return []
        order_id = legs[0].get("orderId")
        if order_id in (None, ""):
            return []
        return [
            Req(
                "cancel_leg",
                "DELETE",
                ORDER_PATH,
                {"symbol": ctx["symbol"], "orderId": str(order_id)},
            )
        ]
    if stage == 3:
        if not _accepted(place):
            return []
        sid = _strategy_id_from(place)
        params = _strategy_query_params(
            "OCO",
            strategy_id=sid,
            client_strategy_id=None if sid is not None else _client_id(ctx, prefix),
        )
        return [Req("query_after", "GET", STRATEGY_OPEN_PATH, params)]
    return []


def followup_item5(
    ctx: Dict[str, Any], results: Dict[str, Any], stage: int
) -> List[Req]:
    return _followup_leg_cancel(ctx, results, stage, "oco5")


def followup_item6(
    ctx: Dict[str, Any], results: Dict[str, Any], stage: int
) -> List[Req]:
    return _followup_leg_cancel(ctx, results, stage, "oco6")


def _eval_leg_cancel(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    place = results.get("place_oco")
    if place is None:
        return "UNKNOWN", "OCO placement was not executed"
    if not _accepted(place):
        return "FAIL", f"OCO placement rejected: {_err_text(place)}"
    cancel = results.get("cancel_leg")
    if cancel is None:
        return "UNKNOWN", "no leg orderId from strategyOpenOrder; DELETE not sent"
    if not _accepted(cancel):
        return "FAIL", f"DELETE /fapi/v3/order leg failed: {_err_text(cancel)}"
    canceled_id = _cancel_order_id(cancel)
    before = results.get("query_before")
    before_legs = (
        _extract_sub_orders(before.get("data"))
        if before and before.get("ok")
        else []
    )
    sibling_ids = [
        str(leg.get("orderId"))
        for leg in before_legs
        if str(leg.get("orderId")) != str(canceled_id)
    ]
    after = results.get("query_after")
    if not sibling_ids or not after or not after.get("ok"):
        return (
            "PASS",
            f"single-leg DELETE accepted (orderId={canceled_id}); sibling state unobserved",
        )
    after_legs = _extract_sub_orders(after.get("data"))
    after_map = {str(leg.get("orderId")): leg for leg in after_legs}
    open_sibs = [
        sid
        for sid in sibling_ids
        if sid in after_map
        and str(after_map[sid].get("status", "")).upper()
        not in ("CANCELED", "EXPIRED", "REJECTED")
    ]
    if open_sibs:
        return (
            "PASS",
            f"single-leg DELETE accepted (orderId={canceled_id}); sibling leg still open "
            f"(status={after_map[open_sibs[0]].get('status')})",
        )
    return (
        "PASS",
        f"single-leg DELETE accepted (orderId={canceled_id}); sibling leg canceled/gone",
    )


def eval_item5(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    return _eval_leg_cancel(ctx, results)


def eval_item6(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    verdict, evidence = _eval_leg_cancel(ctx, results)
    if verdict == "PASS":
        evidence = (
            "OCO placed; " + evidence + "; filling a leg not exercised (requires price move)"
        )
    return verdict, evidence


# ---------------------------------------------------------------------------
# Item 7 -- callbackRate max: 5 on /order, 4 on /batchOrders
# ---------------------------------------------------------------------------

def _trailing_order(
    ctx: Dict[str, Any], callback_rate: str, tag: str
) -> Dict[str, Any]:
    order: Dict[str, Any] = {
        "symbol": ctx["symbol"],
        "side": "SELL",
        "type": "TRAILING_STOP_MARKET",
        "quantity": ctx["quantity"],
        "activationPrice": str(ctx["activation_price"]),
        "callbackRate": callback_rate,
        "timeInForce": "GTC",
        "newClientOrderId": _client_id(ctx, tag),
    }
    return order


def build_item7(ctx: Dict[str, Any]) -> List[Req]:
    order5 = _trailing_order(ctx, "5", "cb5")
    order5.pop("newClientOrderId", None)
    batch4 = _trailing_order(ctx, "4", "b4")
    batch4.pop("newClientOrderId", None)
    batch5 = _trailing_order(ctx, "5", "b5")
    batch5.pop("newClientOrderId", None)
    return [
        Req("order_cb5", "POST", ORDER_PATH, order5),
        Req(
            "batch_cb4",
            "POST",
            BATCH_PATH,
            {"batchOrders": json.dumps([batch4], separators=(",", ":"))},
        ),
        Req(
            "batch_cb5",
            "POST",
            BATCH_PATH,
            {"batchOrders": json.dumps([batch5], separators=(",", ":"))},
        ),
    ]


def eval_item7(ctx: Dict[str, Any], results: Dict[str, Any]) -> Tuple[str, str]:
    order5 = results.get("order_cb5")
    batch4 = results.get("batch_cb4")
    batch5 = results.get("batch_cb5")
    if order5 is None or batch4 is None:
        return "UNKNOWN", "callbackRate probes were not executed"
    o_ok = _accepted(order5)
    b4_ok = _accepted(batch4)
    b5_ok = _accepted(batch5) if batch5 is not None else None
    if o_ok and b4_ok:
        b5_state = "accepted" if b5_ok else "rejected"
        return (
            "PASS",
            f"/order callbackRate=5 accepted; /batchOrders callbackRate=4 accepted; "
            f"/batchOrders callbackRate=5 {b5_state}",
        )
    return (
        "FAIL",
        f"/order callbackRate=5 {'accepted' if o_ok else 'rejected: ' + _err_text(order5)}; "
        f"/batchOrders callbackRate=4 {'accepted' if b4_ok else 'rejected: ' + _err_text(batch4)}",
    )


# ---------------------------------------------------------------------------
# Response helpers (work on {"ok", "data", "error", "request"} records)
# ---------------------------------------------------------------------------

def _data_accepted(data: Any) -> bool:
    if data is None:
        return False
    if isinstance(data, list):
        if not data:
            return False
        return any(_data_accepted(item) for item in data)
    if isinstance(data, dict):
        for key in ("failureCode", "code"):
            if key in data and data[key] not in (None, "", 0, "0"):
                try:
                    if int(data[key]) != 0:
                        return False
                except (TypeError, ValueError):
                    return False
        return True
    return True


def _accepted(result: Optional[Dict[str, Any]]) -> bool:
    if not result or not result.get("ok"):
        return False
    return _data_accepted(result.get("data"))


def _err_text(result: Optional[Dict[str, Any]]) -> str:
    if not result:
        return "no response"
    if result.get("ok"):
        return json.dumps(result.get("data"), sort_keys=True, default=str)
    return str(result.get("error") or "error")


def _one_line(text: str) -> str:
    flat = " ".join(str(text).split())
    if len(flat) > 240:
        flat = flat[:237] + "..."
    return flat


def _strategy_id_from(result: Optional[Dict[str, Any]]) -> Optional[Any]:
    if not result or not result.get("ok"):
        return None
    data = result.get("data")
    if isinstance(data, dict):
        sid = data.get("strategyId")
        if sid not in (None, "", 0, "0"):
            return sid
    return None


def _extract_sub_orders(data: Any) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "orderId" in node and ("strategySubId" in node or "status" in node):
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    unique: Dict[str, Dict[str, Any]] = {}
    for leg in found:
        unique[str(leg.get("orderId"))] = leg
    legs = list(unique.values())
    legs.sort(key=lambda leg: str(leg.get("strategySubId", "")))
    return legs


def _cancel_order_id(result: Optional[Dict[str, Any]]) -> Optional[str]:
    if not result:
        return None
    request = result.get("request") or {}
    params = request.get("params") or {}
    if "orderId" in params:
        return str(params["orderId"])
    data = result.get("data")
    if isinstance(data, dict) and data.get("orderId") is not None:
        return str(data["orderId"])
    return None


# ---------------------------------------------------------------------------
# Item registry
# ---------------------------------------------------------------------------

@dataclass
class ProbeItem:
    number: int
    name: str
    build: Callable[[Dict[str, Any]], List[Req]]
    evaluate: Callable[[Dict[str, Any], Dict[str, Any]], Tuple[str, str]]
    followup: Optional[
        Callable[[Dict[str, Any], Dict[str, Any], int], List[Req]]
    ] = None


ITEMS: List[ProbeItem] = [
    ProbeItem(1, "PEG_PRICE_ZERO", build_item1, eval_item1),
    ProbeItem(2, "ORDER_STP_MODE", build_item2, eval_item2),
    ProbeItem(3, "OTO_TRIGGER_WIRING", build_item3, eval_item3, followup_item3),
    ProbeItem(4, "CLOSE_POSITION_REDUCE_ONLY", build_item4, eval_item4),
    ProbeItem(5, "CANCEL_STRATEGY_LEG", build_item5, eval_item5, followup_item5),
    ProbeItem(6, "OCO_LEG_CANCEL", build_item6, eval_item6, followup_item6),
    ProbeItem(7, "CALLBACK_RATE_MAX", build_item7, eval_item7),
]
ITEMS_BY_NUMBER: Dict[int, ProbeItem] = {item.number: item for item in ITEMS}


# ---------------------------------------------------------------------------
# Execution layer
# ---------------------------------------------------------------------------

def _send(sender: Callable[..., Any], req: Req) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "ok": False,
        "data": None,
        "error": None,
        "request": {
            "method": req.method,
            "path": req.path,
            "params": req.params,
        },
    }
    try:
        record["data"] = sender(req.method, req.path, req.params)
        record["ok"] = True
    except Exception as exc:  # noqa: BLE001 - probe records the API error verbatim
        record["error"] = str(exc)
    return record


def default_output_dir() -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    return repo_root / "artifacts" / "output"


def write_responses(out_dir: Any, payload: Dict[str, Any]) -> Path:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"probe_order_matrix_{stamp}.json"
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def run_probe(
    ctx: Dict[str, Any],
    item_numbers: List[int],
    sender: Optional[Callable[..., Any]] = None,
    place: bool = False,
    out_dir: Optional[Any] = None,
    printer: Callable[[str], None] = print,
) -> List[Dict[str, Any]]:
    selected = [ITEMS_BY_NUMBER[n] for n in item_numbers]
    summary: List[Dict[str, Any]] = []

    if not place:
        for item in selected:
            printer(f"--- ITEM {item.number} {item.name} (dry run) ---")
            for req in item.build(ctx):
                printer(
                    f"  {req.method} {req.path} "
                    f"{json.dumps(req.params, sort_keys=True)}"
                )
            evidence = "dry run; no requests sent"
            printer(f"ITEM {item.number} {item.name}: UNKNOWN - {evidence}")
            summary.append(
                {
                    "number": item.number,
                    "name": item.name,
                    "verdict": "UNKNOWN",
                    "evidence": evidence,
                }
            )
        return summary

    collected: Dict[str, Any] = {}
    for item in selected:
        results: Dict[str, Any] = {}
        pending = item.build(ctx)
        stage = 0
        for _ in range(6):
            if not pending:
                break
            for req in pending:
                results[req.label] = _send(sender, req)
            if item.followup is None:
                break
            stage += 1
            pending = item.followup(ctx, results, stage)
        verdict, evidence = item.evaluate(ctx, results)
        evidence = _one_line(evidence)
        printer(f"ITEM {item.number} {item.name}: {verdict} - {evidence}")
        summary.append(
            {
                "number": item.number,
                "name": item.name,
                "verdict": verdict,
                "evidence": evidence,
            }
        )
        collected[str(item.number)] = {
            "name": item.name,
            "verdict": verdict,
            "evidence": evidence,
            "responses": results,
        }

    if out_dir is not None:
        path = write_responses(out_dir, collected)
        printer(f"Raw responses written to {path}")
    return summary


def make_real_sender(
    base_url: str, account_id: Optional[str] = None
) -> Callable[..., Any]:
    from aster_mcp.config import ConfigManager
    from aster_mcp.v3_client import AsterClientV3

    config = ConfigManager()
    accounts = config.list_accounts()
    if not accounts:
        raise RuntimeError(
            "No configured accounts. Add one with: aster-mcp config --account-id ..."
        )
    if account_id is None:
        account_id = next(iter(accounts))
    acc = config.get_account(account_id)
    client = AsterClientV3(
        user=acc["user"],
        signer=acc["signer"],
        private_key=acc["private_key"],
        base_url=base_url,
    )

    def sender(method: str, path: str, params: Dict[str, Any]) -> Any:
        return client._request(method, path, signed=True, params=params)

    return sender


# ---------------------------------------------------------------------------
# Safety guard + CLI
# ---------------------------------------------------------------------------

class MainnetRefusal(RuntimeError):
    """Raised when --place targets a mainnet host."""


def is_mainnet_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    if host in MAINNET_HOSTS:
        return True
    return host.endswith("asterdex.com")


def guard_base_url(base_url: str, place: bool) -> None:
    if place and is_mainnet_url(base_url):
        raise MainnetRefusal(
            f"Refusing to --place against mainnet base URL {base_url!r}; "
            f"use a testnet URL such as {TESTNET_BASE_URL}."
        )


def make_context(
    symbol: str = "BTCUSDT",
    position_mode: str = "one-way",
    quantity: str = DEFAULT_QTY,
    price: str = DEFAULT_LIMIT_PRICE,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "symbol": symbol.replace("/", "").upper(),
        "position_mode": position_mode,
        "quantity": str(quantity),
        "price": str(price),
        "stop_price": DEFAULT_STOP_PRICE,
        "tp_price": DEFAULT_TP_PRICE,
        "activation_price": DEFAULT_ACTIVATION_PRICE,
        "run_id": run_id or uuid.uuid4().hex[:8],
    }


def parse_items(spec: str) -> List[int]:
    out: List[int] = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        number = int(part)
        if number not in ITEMS_BY_NUMBER:
            raise ValueError(f"unknown item {number}; valid items: 1-7")
        if number not in out:
            out.append(number)
    if not out:
        raise ValueError("no probe items selected")
    return out


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Testnet probe for the 7 undocumented Aster v3 order behaviours. "
            "Dry run by default; pass --place to actually send signed orders."
        )
    )
    parser.add_argument(
        "--place",
        action="store_true",
        help="Send the probe orders to testnet (default: dry run, no HTTP).",
    )
    parser.add_argument("--symbol", default="BTCUSDT", help="Trading pair.")
    parser.add_argument(
        "--items",
        default="1,2,3,4,5,6,7",
        help="Comma-separated probe item numbers to run.",
    )
    parser.add_argument(
        "--position-mode",
        choices=["one-way", "hedge"],
        default="one-way",
        help="Position mode the account uses (affects positionSide/reduceOnly).",
    )
    parser.add_argument("--account-id", default=None, help="Configured account id.")
    parser.add_argument(
        "--base-url",
        default=TESTNET_BASE_URL,
        help="Futures API base URL (must be testnet when --place is used).",
    )
    parser.add_argument("--quantity", default=DEFAULT_QTY, help="Order quantity.")
    parser.add_argument(
        "--price", default=DEFAULT_LIMIT_PRICE, help="Resting limit probe price."
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Where to dump raw JSON responses (default: <repo>/artifacts/output).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    try:
        items = parse_items(args.items)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    ctx = make_context(
        symbol=args.symbol,
        position_mode=args.position_mode,
        quantity=args.quantity,
        price=args.price,
    )
    if not args.place:
        run_probe(ctx, items, sender=None, place=False)
        return 0
    try:
        guard_base_url(args.base_url, place=True)
    except MainnetRefusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    sender = make_real_sender(args.base_url, args.account_id)
    out_dir = Path(args.output_dir) if args.output_dir else default_output_dir()
    run_probe(ctx, items, sender=sender, place=True, out_dir=out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
