---
name: aster-orders
description: Authoritative order rules and allowed combinations for the Aster DEX MCP server (futures + spot). Use whenever you place, modify, cancel or inspect orders, attach TP/SL, build a bracket, or discuss OCO/OTO/OTOCO strategy orders, stop or take-profit orders, trailing stops, order types, time-in-force, or ask "is this order combination allowed" on Aster futures or spot — including cases where you think you can guess the parameters from memory.
---

# Aster orders

Aster has two order endpoints plus a strategy-order endpoint, and their
parameter matrices differ. Guessing from the 16 tool descriptions is how
wrong rules get shipped, so read this before composing a payload. Everything
below is derived from `aster_mcp/order_rules.py`; when the generated
`aster://ref/orders` resource or this skill disagree with the module, the
module wins.

## Which tool to call

- `order_place` is the default. Plain call = one order on `/fapi/v3/order`.
  Add `take_profit_price` and/or `stop_loss_price` and it routes to the
  strategy endpoint as a bracket (one -> OTO, both -> OTOCO). Pass
  `orders=[...]` for a batch (max 5 orders per request). Exit legs default to
  `closePosition=true` unless you pass `exit_quantity`.
- `strategy_place` only when you need raw control of OTO/OCO/OTOCO legs
  (`strategy_type`, `sub_orders`). Prefer `order_place` for ordinary brackets.
- `strategy_get` reads strategy orders back (`filter=OPEN` or `HISTORY`,
  90-day lookback). `strategy_modify` updates legs or replaces a TP/SL leg
  price.
- `order_cancel` cancels orders. Use `scope=STRATEGY` for a bracket; there is
  no cancel-strategy endpoint, so the server resolves legs and cancels each.
- `order_status` gives the composite view: open orders, journal, bracket
  coverage, orphan legs. Use it before assuming a bracket is flat.
- `order_modify` amends open orders in place — LIMIT orders only; it resets
  time priority. It cannot amend conditional orders; use `strategy_modify`
  for a bracket exit leg.
- `chase_order` places/updates a BBO-pegged GTX order. The journal records its
  `strategyId`/`clientStrategyId`; inspect it with `order_list` filter=KNOWN and
  cancel via `order_cancel(order_id=<leg order id>)` because `strategy_get` and
  `order_cancel` do not accept `CHASE`.
- `spot_place` handles spot orders (a separate endpoint and rule set).
- `order_get` / `order_list` read individual or listed futures/spot orders.

## Futures order types (7)

Mandatory base on every future order: `symbol`, `side` (plus the type). Extra
mandatory parameters per type:

| type | also mandatory |
|---|---|
| `LIMIT` | `timeInForce`, `quantity`, `price` |
| `MARKET` | `quantity` |
| `STOP` | `quantity`, `price`, `stopPrice` |
| `TAKE_PROFIT` | `quantity`, `price`, `stopPrice` |
| `STOP_MARKET` | `stopPrice` (needs `quantity` unless `closePosition=true`) |
| `TAKE_PROFIT_MARKET` | `stopPrice` (needs `quantity` unless `closePosition=true`) |
| `TRAILING_STOP_MARKET` | `callbackRate` (optional `activationPrice`) |

Full allowed-parameter sets per type are in `references/order-matrix.md`.

## Time in force

Futures and spot accept `GTC`, `IOC`, `GTX`, `HIDDEN`. There is no `FOK` and
no `GTD`; spot rejects FOK with `-1115 INVALID_TIF` even though a doc table
lists it. Strategy legs accept only `GTC`, `GTX`, `HIDDEN` (no `IOC`).
`MARKET` takes no `timeInForce` on either futures or spot (omit it).
`HIDDEN` is valid only on `LIMIT` (and `STOP`/`TAKE_PROFIT`) on futures.
`STOP_MARKET`, `TAKE_PROFIT_MARKET` and `TRAILING_STOP_MARKET` accept only
`GTC` if `timeInForce` is sent at all.

## Attaching TP/SL

TP/SL are **not** attached fields on the entry order. There are two ways to
get them.

1. Place separate conditional orders (`STOP_MARKET` / `TAKE_PROFIT_MARKET` via
   `order_place`), each targeting the position.
2. Place a strategy order (`order_place` with `take_profit_price` /
   `stop_loss_price`, or raw `strategy_place`) so the exchange manages the
   entry + exit legs as one object.

`order_place` with one TP/SL price builds an OTO (2 legs); with both it builds
an OTOCO (3 legs). Exit legs are `closePosition=true` by default, or
`quantity` + `reduceOnly=true` when `exit_quantity` is supplied. A bracket
rejects `price_protect=true`. The shortcut only builds fixed
`TAKE_PROFIT_MARKET`/`STOP_MARKET` exits; a trailing exit
(`TRAILING_STOP_MARKET` with `callbackRate`/`activationPrice`) cannot be
expressed with `take_profit_price`/`stop_loss_price` and must be placed with
`strategy_place` raw sub-order legs.

## Strategy orders (OTO / OCO / OTOCO)

`strategyType` values and exact leg counts:

| strategyType | legs |
|---|---|
| `OTO` | 2 |
| `OCO` | 2 |
| `OTOCO` | 3 |

Leg cardinality is enforced: OTO = 2 legs, OCO = 2 legs, OTOCO = 3 legs.

Every leg needs `strategySubId`, `securityType`, `symbol`, `side`, `type`.
`strategySubId` is a **string**, sequential from `"1"` matching array
position; when placing through the MCP tools it is auto-filled `1..N` if you
omit it on every leg, `securityType` defaults to `USDT_FUTURES`, and both
camelCase and snake_case keys are accepted. `securityType` is `USDT_FUTURES`,
`COIN_FUTURES` or `OPTIONS`.
Per-type mandatory fields apply to each leg too (LIMIT: `timeInForce`,
`quantity`, `price`; MARKET: `quantity`; STOP/TAKE_PROFIT: `quantity`,
`price`, `stopPrice`; STOP_MARKET/TAKE_PROFIT_MARKET: `stopPrice`;
TRAILING_STOP_MARKET: `callbackRate`). A conditional entry leg
(STOP/STOP_MARKET/TAKE_PROFIT/TAKE_PROFIT_MARKET) accepts `workingType`; a
`LIMIT`/`MARKET` entry rejects it. See `references/order-matrix.md` for the
full allowed-leg field set. Legs accept only the leg field set — no `stpMode`,
`newOrderRespType`, `priceProtect` or `recvWindow` — and a leg's client id is
`clientOrderId`, not `newClientOrderId`.

### Trigger wiring (verified against the live API)

- Every strategy leg must carry **both** `firstDrivenId` and `secondDrivenId`,
  each equal to one of the strategy's `strategySubId` values. Only those two
  ids are supplied; `firstDrivenOn`, `firstTrigger`, `secondDrivenOn` and
  `secondTrigger` default server-side to `STRATEGY_TRIGGER_DEFAULTS`:
  `firstDrivenOn=FILLED`, `firstTrigger=PLACE_ORDER`,
  `secondDrivenOn=NEW`, `secondTrigger=PLACE_ORDER`.
- Allowed `firstDrivenOn`/`secondDrivenOn` values: `NEW`,
  `PARTIALLY_FILLED_OR_FILLED`, `FILLED`, `CANCELED`, `REPLACED`, `STOPPED`,
  `REJECTED`, `EXPIRED`. Allowed trigger values: `PLACE_ORDER`,
  `CANCEL_ORDER`.
- Observed wiring: in a 2-leg OTO the entry leg is `NEW` with a real
  `orderId`; the exit leg starts `PENDING` with `orderId: 0` and only becomes
  live after the entry fills. Cancelling the live leg's `orderId` kills the
  whole strategy.

## Live-API gotchas that cost calls

- `closePosition` must be a JSON boolean on a strategy leg. The string
  `"true"` is rejected live with `-1102 ... malformed`. (The module's
  `normalize_strategy_legs` coerces strings before sending through the MCP
  tools, but do not rely on that — send a real boolean.)
- `reduceOnly: true` together with `closePosition: true` IS accepted. Some
  doc parameter tables claim the pair is forbidden; that table is wrong. The
  real rule is error `-4138` when close-position semantics are violated.
- `priceProtect` cannot be sent on a strategy leg at all (boolean or string
  returns `-1102`); omit it.
- A `STOP_MARKET`/`TAKE_PROFIT_MARKET` strategy leg that carries `quantity`
  needs `reduceOnly: true`; otherwise the exchange rejects it with `-1102`
  Mandatory parameter 'reduceOnly'. Full-position exits use
  `closePosition: true` with no `quantity`. Standalone `STOP_MARKET`/`TAKE_PROFIT_MARKET`
  orders placed through `order_place` do accept `priceProtect`.
- `strategySubId` must be a string, not an int (`-1102` otherwise).
- `callbackRate` bounds are endpoint-scoped: `0.1`–`5.0` on the single-order
  endpoint, `0.1`–`4.0` in `batchOrders`. Read `CALLBACK_RATE_BOUNDS`.
- `pegPriceType` at order level is only `COUNTERPARTY_1` or `QUEUE_1` and
  requires `price=0`; it is valid only on `LIMIT`, `STOP`, `TAKE_PROFIT`.
  Strategy legs use the wider set `COUNTERPARTY_1/3/5/10/20` and
  `QUEUE_1/3/5/10/20`.
- `reduceOnly` is forbidden in hedge mode (`positionSide` `LONG` or `SHORT`).
- `closePosition=true` is valid only on `STOP_MARKET`/`TAKE_PROFIT_MARKET` and
  forbids `quantity`. Position sides are `BOTH`, `LONG`, `SHORT`; STP modes
  are `EXPIRE_TAKER`, `EXPIRE_MAKER`, `EXPIRE_BOTH`; working types are
  `MARK_PRICE`, `CONTRACT_PRICE`.

## Spot orders (6 types)

Spot supports `LIMIT`, `MARKET`, `STOP`, `TAKE_PROFIT`, `STOP_MARKET`,
`TAKE_PROFIT_MARKET` — no `TRAILING_STOP_MARKET`, no trailing stops, no
brackets/OCO, no `reduceOnly`/`closePosition`/`workingType`/`priceProtect`.
`LIMIT` requires `timeInForce`. Spot `MARKET` may use `quoteOrderQty` instead
of `quantity` (one of the two). Spot self-trading protection modes are
`1`, `2`, `4`, `8`.

## Placing a bracket, in order of calls

1. `order_place` with `symbol`, `side`, `type` (e.g. `LIMIT`), `quantity`,
   `price`, `time_in_force`, plus `take_profit_price` and/or
   `stop_loss_price`. This routes to the strategy endpoint as OTOCO (3 legs)
   or OTO (2 legs) and fills the trigger wiring for you.
2. `order_status` (or `strategy_get` with `filter=OPEN`) to confirm the entry
   and exit legs and coverage.
3. To move an exit leg's trigger price, call `strategy_modify` (the
   `order_modify` endpoint is LIMIT-only and cannot amend a conditional leg).
4. To cancel the bracket, call `order_cancel` with `scope=STRATEGY` (and the
   strategy id/type), or cancel the live leg's `orderId` — the latter kills
   the whole strategy.

## Full reference

For the complete allowed/mandatory table per type, enums, bounds and
cross-field rules, read `aster://ref/orders` (generated from
`order_rules.py`) or `references/order-matrix.md`.

## Not possible, and defaults that bite

- **TWAP**: there is no TWAP endpoint on the exchange API (UI-only, `/fapi/v3/twap`
  returns 404) and no MCP tool. Emulate with repeated `order_place` calls or a
  batch of at most 5 orders; there is no scheduler.
- **Hidden position**: not a parameter anywhere. It is only a by-product of
  entering with `timeInForce="HIDDEN"` on a `LIMIT` order; there is no
  `hiddenPosition` field on any endpoint.
- **Market order slippage tolerance**: no such parameter exists in the API. The
  equivalent of the UI feature is a `LIMIT` order with `timeInForce="IOC"` at
  the worst price you will accept; the exchange does expose a per-symbol
  `marketTakeBound` in `exchangeInfo` but it is not read or checked by this MCP.
- **`workingType` defaults differ by path**: on a standalone conditional order,
  omitting `working_type` means the exchange default last price
  (`CONTRACT_PRICE`); on the bracket shortcut (`order_place` with
  `take_profit_price`/`stop_loss_price`) both exit legs default to `MARK_PRICE`,
  and one `working_type` value applies to take-profit and stop-loss together.
  Use `strategy_place` raw legs when TP and SL need different working types.
- **Chase order limits**: at most 5 active chase orders per trading pair, and
  `chase_order` is only in the default `full` toolset; it is tagged `write`, so
  it is excluded from `core` and disabled in `readonly`.
