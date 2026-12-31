# What the page sends, and the limits that bound it

Captured from signed requests issued by the Pro web UI. Values are shown as
placeholders — read the real ones from the page and from the symbol's
`exchangeInfo`; nothing here depends on a specific symbol.

The page does not call `/fapi/v3`. It signs with the wallet plus a session signer
and posts to `/bapi/futures/v{1,3}/private/future/...`. Field names and meanings
mirror the REST API, so they transfer; the paths do not.

Common envelope on writes: `{signer, user, nonce, signature}`.

## Order form → body

| Control | Body fields that matter |
|---|---|
| Limit | `{"side","quantity","type":"LIMIT","timeInForce":"GTC"|"IOC","price"}` |
| Limit + Hidden Order | same with `timeInForce:"HIDDEN"`, client order id carries an `hd` infix |
| Post Only | `{"type":"LIMIT","timeInForce":"GTX","price"}` |
| Market | `{"type":"MARKET","quantity"}` |
| Market + Slippage Tolerance n % | `{"type":"LIMIT","price":"<current × (1+n%)>","timeInForce":"IOC","quantity"}` |
| Conditional, Limit, trigger Last | `{"type":"STOP"|"TAKE_PROFIT","stopPrice","price","workingType":"CONTRACT_PRICE","timeInForce":"GTC","priceProtect":true}` |
| Conditional, Market + slippage, trigger Mark | `{"type":"STOP"|"TAKE_PROFIT","stopPrice","price":"<current × (1+n%)>","timeInForce":"IOC","workingType":"MARK_PRICE"}` |
| Trailing Stop | `{"type":"TRAILING_STOP_MARKET","priceRate":"<pct>","activatePrice","workingType","priceProtect":true}` |
| TP/SL for position (whole position) | `{"type":"TAKE_PROFIT_MARKET"|"STOP_MARKET","timeInForce":"GTE_GTC","quantity":0,"stopPrice","workingType","closePosition":true,"placeType":"position","priceProtect":true}` |
| Position market close | `{"type":"MARKET","quantity","reduceOnly":true,"newOrderRespType":"RESULT","placeType":"position"}` |

`placeType` seen: `order-form`, `position`.
`workingType` seen: `MARK_PRICE` (the `Mark` selector), `CONTRACT_PRICE` (the
`Last` selector).

## Multi-order modules

**Scaled** — `…/order/place-order-scaled`, body
`{"placeOrderScaledRequestList":[ {plain LIMIT body}, … ]}`; each entry is an
ordinary limit order with its own `clientOrderId`; count 2–110; distributions
equal / random / increasing / decreasing. The reply is a success count.

**Chase** — `…/chase/place-chase`, body
`{"quantityUnit":"QUOTE","quantity":"<usdt>","chaseOffset","chaseOffsetType":"ABSOLUTE","timeInForce":"HIDDEN","clientStrategyId"}`;
reply carries `strategyId` + `clientStrategyId`. `quantityUnit: "QUOTE"` is the
page's USDT-sized mode. Chase price modes: best bid/ask, or a gap from best
bid/ask. Cancel = the ordinary cancel on the child order it opens.

**TWAP** — `…/twap/place-twap`; the order record carries `duration` (seconds),
`origQty`, `executedQty`, `avgPrice`, `reduceOnly`, `strategyStatus`, start/end
time. Not placed at small size (see limits).

## Limits — read them, do not assume magnitudes

From the public `exchangeInfo` for the symbol and from the page's own messages:

| Limit | Where it shows |
|---|---|
| `timeInForce` list (`GTC`, `IOC`, `GTX`, `HIDDEN`) | TIF dropdown shows only GTC / IOC; GTX and HIDDEN are their own controls |
| order types (`LIMIT`, `MARKET`, `STOP`, `STOP_MARKET`, `TAKE_PROFIT`, `TAKE_PROFIT_MARKET`, `TRAILING_STOP_MARKET`) | the module you picked |
| `MIN_NOTIONAL` | smallest order value; toasts quote the resulting `Minimum Qty is …`, and a scaled ladder needs it per sub-order |
| `twapMinNotional` | TWAP `Min` button fills 1.2× this value in coin units |
| `marketTakeBound` | the slippage field's `placeholder` range; it differs per symbol |
| `triggerProtect` | the distance a stop trigger must keep from the mark price |
| `PERCENT_PRICE` (`multiplierUp` / `multiplierDown`) | how far a limit price may sit from the last price |

## Error strings seen live

| code | message | meaning |
|---|---|---|
| `90802021` | `Order will be triggered immediately.` | trailing-stop activation on the wrong side of the market |
| — | `Minimum Qty is <n> <SYMBOL>` | size below the per-order (or per-sub-order / TWAP) minimum |

TWAP error codes from the page bundle: insufficient balance, max open order
limit, market closed, close position failed, max allowable notional exceeded,
order placement failed.
