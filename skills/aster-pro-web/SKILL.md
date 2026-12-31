---
name: aster-pro-web
description: How the Aster DEX Pro web UI maps to the exchange — which order types only exist there (TWAP, Scaled, Chase, hidden order, slippage tolerance, per-leg Mark/Last triggers), what each UI control actually sends, and where it disagrees with the MCP tool surface. Use when a user asks for TWAP, scaled/ladder orders, chase orders, hidden orders, a market order with slippage tolerance, mark-vs-last triggers per leg, or when an MCP order cannot express what the UI shows.
---

# Aster Pro web UI — what it sends, and what the MCP cannot do

All payloads below were captured from signed requests made by the Pro UI
(www.asterdex.com/en/trade/pro/futures) during a live session; see
`references/ui-to-payload.md` for the raw evidence and the exchangeInfo facts.

The web UI does **not** call `/fapi/v3`. It signs with the wallet + a session
signer and posts to `/bapi/futures/v{1,3}/private/future/...`. Field names and
semantics mirror the REST API, so everything here transfers — the paths do not.

## Which door for which order

| Need | Use |
|---|---|
| LIMIT / MARKET / STOP / STOP_MARKET / TAKE_PROFIT_MARKET / TRAILING_STOP_MARKET, brackets, OTO/OCO/OTOCO | MCP (`order_place`, `strategy_place`) |
| `HIDDEN`, `GTX` (post-only), `IOC` | MCP `time_in_force` — both are accepted live |
| Market order with a slippage cap | MCP: `LIMIT` + `IOC` at worst price. No slippage parameter exists |
| Batch of N limit orders, N ≤ 5 | MCP `order_place(orders=[...])` |
| Ladder of 6–110 limit orders | **web only** (Scaled Order, `place-order-scaled`) |
| TWAP (min 1,000 USDT notional) | **web only** (`twap/place-twap`); no exchange API endpoint |
| Chase order with a gap from best bid/ask | MCP `chase_order` exists but the web adds the *Gap from best bid/ask* preset and a one-click convert on an open order |
| Per-leg Mark/Last on a bracket | MCP `working_type` is one value for TP and SL; **web has a selector per leg** |

## UI control → payload field

| UI | Payload |
|---|---|
| Limit tab, `Hidden Order` checkbox | `timeInForce: "HIDDEN"` (the TIF selector greys out while checked) |
| `Post Only` order type | `type: "LIMIT", timeInForce: "GTX"` |
| TIF dropdown | `GTC` / `IOC` only |
| `Slippage Tolerance` % (Market tab, or Conditional with order-price-type Market) | converts the order to `LIMIT` + `IOC` at `current price × (1 + slippage)` |
| Conditional, trigger source `Mark` / `Last` | `workingType: "MARK_PRICE"` / `"CONTRACT_PRICE"` |
| Conditional, order price type `Limit` | `type: "STOP"` (or `TAKE_PROFIT`), `price`, `stopPrice`, `timeInForce: "GTC"`, `priceProtect: true` |
| Conditional, order price type `Market` + slippage | `type: "STOP"`, `timeInForce: "IOC"`, `price = current × (1 + slippage)` — **not** `STOP_MARKET` |
| Trailing Stop, `Callback rate %` / `Activation price` | `type: "TRAILING_STOP_MARKET"`, `priceRate: "<pct>"`, `activatePrice`, `workingType` |
| TP/SL expander, TP and SL each with own `Mark`/`Last` | two exit orders, each with its own `workingType` |
| Positions → `TP/SL for position` (Entire close) | `closePosition: true`, `quantity: 0`, `timeInForce: "GTE_GTC"`, `priceProtect: true`, `placeType: "position"` |
| Position row → `Market` close | `type: "MARKET"`, `reduceOnly: true`, `newOrderRespType: "RESULT"` |
| Chase tab, size in USDT | `quantityUnit: "QUOTE"`, `quantity: "<usdt>"`, `clientStrategyId`, `chaseOffset`, `chaseOffsetType: "ABSOLUTE"`, `timeInForce: "HIDDEN"` (hidden is on by default) |
| Scaled Order tab | `placeOrderScaledRequestList: [ {…LIMIT…}, … ]` — plain limit orders, 2–110 of them |
| TWAP tab | `twap/place-twap`; `duration` (seconds) on the order record |

## Rules the UI taught us that the docs do not state

- `HIDDEN` is live: a hidden LIMIT order is accepted and comes back with
  `timeInForce: "HIDDEN"`. Its client order id gets an `hd` infix (`web_hd_…`).
- `GTX` (post-only) is accepted for a resting bid and comes back as `GTX`.
- Trailing stop direction: BUY needs activation **below** market, SELL needs it
  **above**. The wrong side is rejected with code `90802021 "Order will be
  triggered immediately."`
- Slippage cap is per symbol: the field placeholder is `0.1 ~ 2` on BTCUSDT and
  `0.1 ~ 5` on SEIUSDT — exactly the `marketTakeBound` value in exchangeInfo.
- Position-level TP/SL always uses `GTE_GTC` and `priceProtect: true`, and its
  quantity is `0` because `closePosition` is true.
- Chase orders show up in Open Orders as `Chase` and are cancelled through the
  ordinary `order/cancel-order` on the child order (`clientOrderId: web_x_st_…`).
- Scaled orders are individual limit orders: the UI reported `Success: 2` for a
  2-sub-order ladder, with `MIN_NOTIONAL 5 USDT` enforced **per sub-order**
  (SEIUSDT min total = 334 SEI ≈ 10.4 USDT at count 2).

## Traps

1. **Frozen slippage price on conditional market orders.** A stop "market" with
   1 % slippage becomes `STOP` + `IOC` with `price = price_at_placement × 1.01`
   (observed 0.03111 → 0.03140) while `stopPrice` is 0.0340. When it triggers at
   a price above that frozen limit, the IOC cannot fill. Prefer
   `STOP_MARKET` (MCP `order_place`) when the intent is "fire at any price".
2. **TWAP minimum 1,000 USDT** (`twapMinNotional`) × 1.2 in the UI's `Min`
   button. Cannot be tested with small size; a tiny size is rejected with
   `Minimum Qty is …`.
3. **Hidden checkboxes persist.** `Hidden Order` is pre-checked on the Chase tab
   and stays checked when you switch tabs — check it before submitting a plain
   limit order.
4. **Size unit is sticky** (USDT ↔ coin). A size typed as `200` while the unit
   is USDT is ~6,900 SEI, not 200 SEI.
5. **Row-indexed cancel buttons re-order after each cancel.** Scope a cancel by
   row text (symbol + price/type), never by nth index — a stray click cancels a
   user's live order.
6. **The third order-form tab is not a fixed tab.** It shows the last chosen
   member of Conditional / Trailing Stop / Post Only / TWAP / Scaled Order /
   Chase Order; its chevron opens the list. New tabs appear by clicking it twice
   or by dispatching a click on the `[aria-label=dropdown]` icon.

## Working the UI with a browser agent

- Order form tab buttons carry `data-value`: `MARKET`, `LIMIT`, `SCALED_ORDER`,
  `TWAP`, `CHASE_ORDER`, …; options render with `role=option`.
- Inputs carry `name="orderSize"`, `name="hiddenOrder"`, `name="reduceOnly"`,
  `name="amount"`; the TP/SL and trigger-source dropdowns are plain buttons
  labelled `Mark` / `Last`.
- Open-order rows have buttons `Modify order`, `Chase`, `Cancel`;
  positions expose `data-id="<SYMBOL>_partialTpsl"` and
  `data-id="<SYMBOL>_tpslForPosition"`.
- Toast messages give the exact bounds (`Minimum Qty is 334 SEI`,
  `Minimum Qty is 38,583 SEI`).

## Reference

`references/ui-to-payload.md` — the captured requests verbatim, exchangeInfo
fields, and the UI table for each order type.
