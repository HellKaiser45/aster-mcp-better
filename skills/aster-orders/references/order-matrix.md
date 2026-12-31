# Aster order matrix (futures + spot)

Generated from `aster_mcp/order_rules.py`. If this file and the module
disagree, the module is authoritative and this file needs regenerating.

## Futures order types

Mandatory base: `symbol`, `side` (plus the order type argument). Extra mandatory below.

| type | extra mandatory | allowed |
|---|---|---|
| LIMIT | price, quantity, timeInForce | newClientOrderId, newOrderRespType, nonceWindow, pegPriceType, positionSide, price, quantity, recvWindow, reduceOnly, side, stpMode, symbol, timeInForce, type |
| MARKET | quantity | newClientOrderId, newOrderRespType, nonceWindow, positionSide, quantity, recvWindow, reduceOnly, side, stpMode, symbol, type |
| STOP | price, quantity, stopPrice | newClientOrderId, newOrderRespType, nonceWindow, pegPriceType, positionSide, price, priceProtect, quantity, recvWindow, reduceOnly, side, stopPrice, stpMode, symbol, timeInForce, type, workingType |
| STOP_MARKET | stopPrice | closePosition, newClientOrderId, newOrderRespType, nonceWindow, positionSide, priceProtect, quantity, recvWindow, reduceOnly, side, stopPrice, stpMode, symbol, timeInForce, type, workingType |
| TAKE_PROFIT | price, quantity, stopPrice | newClientOrderId, newOrderRespType, nonceWindow, pegPriceType, positionSide, price, priceProtect, quantity, recvWindow, reduceOnly, side, stopPrice, stpMode, symbol, timeInForce, type, workingType |
| TAKE_PROFIT_MARKET | stopPrice | closePosition, newClientOrderId, newOrderRespType, nonceWindow, positionSide, priceProtect, quantity, recvWindow, reduceOnly, side, stopPrice, stpMode, symbol, timeInForce, type, workingType |
| TRAILING_STOP_MARKET | callbackRate | activationPrice, callbackRate, newClientOrderId, newOrderRespType, nonceWindow, positionSide, priceProtect, quantity, recvWindow, reduceOnly, side, stpMode, symbol, timeInForce, type, workingType |

## Spot order types

Mandatory base: `symbol`, `side` (plus the order type argument). Spot has no
trailing stop, no brackets/OCO, and no reduceOnly/closePosition/workingType/priceProtect.

| type | extra mandatory | allowed |
|---|---|---|
| LIMIT | price, quantity, timeInForce | newClientOrderId, price, quantity, recvWindow, selfTradingProtectionMode, side, symbol, timeInForce, type |
| MARKET |  | newClientOrderId, quantity, quoteOrderQty, recvWindow, selfTradingProtectionMode, side, symbol, type |
| STOP | price, quantity, stopPrice | newClientOrderId, price, quantity, recvWindow, selfTradingProtectionMode, side, stopPrice, symbol, timeInForce, type |
| TAKE_PROFIT | price, quantity, stopPrice | newClientOrderId, price, quantity, recvWindow, selfTradingProtectionMode, side, stopPrice, symbol, timeInForce, type |
| STOP_MARKET | quantity, stopPrice | newClientOrderId, quantity, recvWindow, selfTradingProtectionMode, side, stopPrice, symbol, timeInForce, type |
| TAKE_PROFIT_MARKET | quantity, stopPrice | newClientOrderId, quantity, recvWindow, selfTradingProtectionMode, side, stopPrice, symbol, timeInForce, type |

Spot `MARKET` requires either `quantity` or `quoteOrderQty` (one-of).

## Enums

| enum | values |
|---|---|
| side | BUY, SELL |
| positionSide | BOTH, LONG, SHORT |
| timeInForce (futures) | GTC, IOC, GTX, HIDDEN |
| timeInForce (spot) | GTC, IOC, GTX, HIDDEN |
| timeInForce (strategy leg) | GTC, GTX, HIDDEN |
| workingType | MARK_PRICE, CONTRACT_PRICE |
| newOrderRespType (futures) | ACK, RESULT |
| newOrderRespType (spot) | ACK, RESULT, FULL |
| stpMode | EXPIRE_TAKER, EXPIRE_MAKER, EXPIRE_BOTH |
| pegPriceType | COUNTERPARTY_1, QUEUE_1 |
| pegPriceType (strategy leg) | COUNTERPARTY_1, COUNTERPARTY_3, COUNTERPARTY_5, COUNTERPARTY_10, COUNTERPARTY_20, QUEUE_1, QUEUE_3, QUEUE_5, QUEUE_10, QUEUE_20 |
| securityType (strategy leg) | USDT_FUTURES, COIN_FUTURES, OPTIONS |
| strategyType | OTO, OCO, OTOCO |
| chaseOffsetType | ABSOLUTE |
| maxChaseOffsetType | ABSOLUTE, PERCENTAGE |
| firstDrivenOn/secondDrivenOn | NEW, PARTIALLY_FILLED_OR_FILLED, FILLED, CANCELED, REPLACED, STOPPED, REJECTED, EXPIRED |
| firstTrigger/secondTrigger | PLACE_ORDER, CANCEL_ORDER |
| selfTradingProtectionMode (spot) | 1, 2, 4, 8 |

## Strategy types

| strategyType | leg count |
|---|---|
| OTO | 2 |
| OCO | 2 |
| OTOCO | 3 |

## Strategy leg fields

Base mandatory on every leg: `strategySubId`, `securityType`, `symbol`, `side`, `type`.

When placing through the MCP tools, `strategySubId` is auto-filled `1..N` if the
caller omits it on every leg, `securityType` defaults to `USDT_FUTURES`, and
snake_case keys (e.g. `stop_price`, `time_in_force`) are accepted and mapped to
the camelCase wire names. On update, ids are not auto-numbered.

Each leg also needs BOTH `firstDrivenId` and `secondDrivenId`, each equal to one of the strategy's `strategySubId` values. `strategySubId` is a string, sequential from `"1"` matching array position.

Allowed leg fields: activationPrice, callbackRate, clientOrderId, closePosition, firstDrivenId, firstDrivenOn, firstTrigger, pegPriceType, positionSide, price, quantity, reduceOnly, secondDrivenId, secondDrivenOn, secondTrigger, securityType, side, stopPrice, strategySubId, symbol, timeInForce, type, workingType.

The leg schema is not the `/fapi/v3/order` schema: it has no `stpMode`,
`newOrderRespType` or `priceProtect` (nor `recvWindow`), and a leg's client id
field is `clientOrderId`, not `newClientOrderId`.

Per-type mandatory fields on a leg:

| leg type | mandatory |
|---|---|
| LIMIT | price, quantity, timeInForce |
| MARKET | quantity |
| STOP | price, quantity, stopPrice |
| STOP_MARKET | stopPrice |
| TAKE_PROFIT | price, quantity, stopPrice |
| TAKE_PROFIT_MARKET | stopPrice |
| TRAILING_STOP_MARKET | callbackRate |

Trigger wiring fields:

| field | default supplied server-side |
|---|---|
| firstDrivenOn | FILLED |
| firstTrigger | PLACE_ORDER |
| secondDrivenOn | NEW |
| secondTrigger | PLACE_ORDER |

Driven ids supplied on every leg: `firstDrivenId`, `secondDrivenId`.

## Bounds and patterns

- `callbackRate` (batch): min 0.1, max 4.0
- `callbackRate` (order): min 0.1, max 5.0
- `newClientOrderId` pattern: `^[\.A-Z\:/a-z0-9_-]{1,36}$`

## Cross-field rules

- `closePosition=true` only on `STOP_MARKET`/`TAKE_PROFIT_MARKET`; forbids `quantity`; may be combined with `reduceOnly=true`. `closePosition` must be a JSON boolean.
- `reduceOnly` is forbidden in hedge mode (`positionSide` `LONG` or `SHORT`).
- `pegPriceType` only on `LIMIT`/`STOP`/`TAKE_PROFIT` and requires `price=0`; order level uses the short set, strategy legs use the wider set.
- `timeInForce` on `STOP_MARKET`/`TAKE_PROFIT_MARKET`/`TRAILING_STOP_MARKET` must be `GTC`.
- `MARKET` takes no `timeInForce` (futures and spot); `HIDDEN` is valid only on `LIMIT` (and `STOP`/`TAKE_PROFIT`) on futures.
- `workingType` is accepted on conditional entries (`STOP`/`STOP_MARKET`/`TAKE_PROFIT`/`TAKE_PROFIT_MARKET`) and rejected on `LIMIT`/`MARKET`.
- `STOP_MARKET`/`TAKE_PROFIT_MARKET` require `quantity` unless `closePosition=true`.
- A `STOP_MARKET`/`TAKE_PROFIT_MARKET` strategy leg that carries `quantity` must also send `reduceOnly=true`; otherwise the exchange rejects it with `-1102` Mandatory parameter 'reduceOnly'. Full-position exits use `closePosition=true` and omit `quantity`.
- `priceProtect` is not allowed on strategy legs at all; standalone conditional orders accept it.
- Spot `MARKET` requires `quantity` or `quoteOrderQty`; spot `MARKET` also takes no `timeInForce`.
- The `order_place` TP/SL shortcut only builds fixed `TAKE_PROFIT_MARKET`/`STOP_MARKET` exits. Trailing exits (`TRAILING_STOP_MARKET` with `callbackRate`/`activationPrice`) must be placed with `strategy_place` raw sub-order legs, not with `take_profit_price`/`stop_loss_price`.
- Batch placement (`orders=[...]`) accepts at most 5 orders per request.

## Not supported, and defaults that bite

| item | rule |
|---|---|
| TWAP | no exchange endpoint (UI-only; `/fapi/v3/twap` 404) and no MCP tool; emulate with repeated `order_place` or a batch (max 5); no scheduler |
| hidden position | not a parameter; only a by-product of `LIMIT` with `timeInForce="HIDDEN"`; no `hiddenPosition` field anywhere |
| market slippage tolerance | no such API parameter; use `LIMIT` with `timeInForce="IOC"` at the worst acceptable price; per-symbol `marketTakeBound` exists in `exchangeInfo` but is not read or checked by this MCP |
| `workingType` defaults | standalone conditional order omits `working_type` -> exchange default last price (`CONTRACT_PRICE`); bracket shortcut (`take_profit_price`/`stop_loss_price`) defaults both exit legs to `MARK_PRICE` and applies one `working_type` to TP and SL together; use `strategy_place` raw legs for different working types |
| chase order limits | at most 5 active chase orders per trading pair; `chase_order` is only in the default `full` toolset (tagged `write`, so excluded from `core` and disabled in `readonly`) |
