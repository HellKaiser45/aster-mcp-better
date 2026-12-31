# Captured payloads — Aster Pro UI (live, 2026-12-31)

Every request below was issued by the Pro web UI and captured in the page.
Common envelope on writes:

```json
{"signer":"0x3F03757D612c02FC9cA00Fd263E7AD2dDFb5fF33",
 "user":"0xd5F3F1bCE213F4cf165D6d0c9AA68E320f88df98",
 "nonce":1798722323624000,
 "signature":"0x…"}
```

Endpoints seen: `/bapi/futures/v3/private/future/order/place-order`,
`…/order/place-order-scaled`, `…/order/cancel-order`, `…/order/open-orders`,
`…/chase/place-chase`, `…/chase/update-chase`, `…/chase/query-chase-history`,
`…/twap/place-twap`, `…/twap/close-twap`, `…/twap/query-open-twaps` (and detail/history/sub-orders).

## Order place-order variants

| UI | Body (trimmed to the meaningful fields) |
|---|---|
| Limit + Hidden | `{"side":"BUY","quantity":6896,"type":"LIMIT","timeInForce":"HIDDEN","price":"0.0290","clientOrderId":"web_hd_AD_…"}` |
| Post Only | `{"side":"BUY","quantity":221,"type":"LIMIT","timeInForce":"GTX","price":"0.0280"}` |
| Trailing Stop (SELL) | `{"side":"SELL","quantity":182,"type":"TRAILING_STOP_MARKET","priceRate":"1","workingType":"MARK_PRICE","activatePrice":"0.0340","priceProtect":true}` |
| Conditional, Limit, trigger = Last | `{"side":"BUY","quantity":179,"type":"STOP","stopPrice":"0.0340","workingType":"CONTRACT_PRICE","timeInForce":"GTC","priceProtect":true,"price":"0.0345"}` |
| Conditional, Market + 1 % slippage, trigger = Mark | `{"side":"BUY","quantity":182,"type":"STOP","stopPrice":"0.0340","workingType":"MARK_PRICE","priceProtect":true,"price":"0.03140","timeInForce":"IOC"}` |
| Market tab + 1 % slippage | `{"side":"BUY","quantity":199,"type":"LIMIT","price":"0.03142","timeInForce":"IOC"}` |
| Position close (Market Close) | `{"leverage":5,"type":"MARKET","side":"SELL","quantity":199,"reduceOnly":true,"newOrderRespType":"RESULT","placeType":"position"}` |
| TP/SL for position (Entire close) | `{"side":"BUY","type":"TAKE_PROFIT_MARKET","timeInForce":"GTE_GTC","quantity":0,"stopPrice":"3505","workingType":"MARK_PRICE","closePosition":true,"placeType":"position","priceProtect":true}` |

`placeType` observed values: `order-form`, `position`.

## Scaled order

`POST /bapi/futures/v3/private/future/order/place-order-scaled`

```json
{"placeOrderScaledRequestList":[
  {"symbol":"SEIUSDT","clientOrderId":"web_AD_…","placeType":"order-form","positionSide":"BOTH",
   "reduceOnly":false,"side":"BUY","quantity":"167","type":"LIMIT","price":"0.0305","timeInForce":"GTC"},
  {"symbol":"SEIUSDT","clientOrderId":"web_AD_…","placeType":"order-form","positionSide":"BOTH",
   "reduceOnly":false,"side":"BUY","quantity":"167","type":"LIMIT","price":"0.03","timeInForce":"GTC"}]}
```

Response `{"code":"000000","success":true}`; toast `Success: 2`.
Order count is 2–110; distributions: Equal, Random, Increasing / Decreasing with
Constant difference or Constant ratio. A tiny size was refused with
`Minimum Qty is 334 SEI` → `MIN_NOTIONAL 5 USDT` per sub-order.

## Chase order

`POST /bapi/futures/v3/private/future/chase/place-chase`

```json
{"symbol":"SEIUSDT","side":"BUY","positionSide":"BOTH","quantityUnit":"QUOTE","quantity":"6.2",
 "clientStrategyId":"web_AD_4o6mejlhmm9wi38p3","chaseOffset":"0.0005","chaseOffsetType":"ABSOLUTE",
 "timeInForce":"HIDDEN"}
```

Response `{"strategyId":40111852,"clientStrategyId":"web_AD_…"}`.
Chase price modes in the UI: `Best bid/ask`, `Gap from best bid/ask`.
Cancel = ordinary `order/cancel-order` on the child order (`clientOrderId: web_x_st_…_1`).

## TWAP

Not placed in the session (minimum 1,000 USDT). Evidence:

* `Min` button filled `0.024 BTC ≈ 1,223 USDT` (= `twapMinNotional 1000 × 1.2 / price`).
* Tiny size rejected: `Minimum Qty is 38,583 SEI` (≈ 1,200 USDT).
* Order record fields: `strategyId, clientStrategyId, origQty, executedQty,
  avgPrice, executedQuoteQty, reduceOnly, duration, strategyStatus, startTime, endTime`.
* Form: Total size, Total time (d/h/m, presets 1h/6h/12h/24h, default 7d),
  Hidden Order, Reduce-Only.

## UI error strings seen live

| code | message |
|---|---|
| `90802021` | `Order will be triggered immediately.` (trailing activation on the wrong side) |
| — | `Minimum Qty is 334 SEI` (scaled, count 2) |
| — | `Minimum Qty is 38,583 SEI` (TWAP) |

TWAP error catalogue from the bundle: `8008` insufficient balance, `8006` max open
order limit, `8010` market closed, `8011` close position failed, `8012` max
allowable notional exceeded, `8015` order placement failed.

## exchangeInfo (public, same day)

```
timeInForce            ["GTC","IOC","GTX","HIDDEN"]
orderTypes             ["LIMIT","MARKET","STOP","STOP_MARKET","TAKE_PROFIT",
                        "TAKE_PROFIT_MARKET","TRAILING_STOP_MARKET"]
MIN_NOTIONAL            5           (USDT)
twapMinNotional         1000        (USDT)
marketTakeBound         0.02 BTC/XAU/ASTER · 0.05 SEI/DOGE
triggerProtect          0.02 BTC/XAU        · 0.05 SEI/DOGE
PERCENT_PRICE           multiplierUp/Down 1.02/0.98 (BTC) · 1.05/0.95 (SEI)
```

The `Slippage Tolerance` placeholder in the UI matches `marketTakeBound`
(`0.1 ~ 2` on BTCUSDT, `0.1 ~ 5` on SEIUSDT).
