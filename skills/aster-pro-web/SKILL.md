---
name: aster-pro-web
description: Drive the Aster DEX Pro web UI (futures trading page) with a browser agent — where to click for each order type, what to look for to confirm an order or position, and how to verify before and after submitting. Use when the user wants something the MCP tools cannot express (TWAP, a scaled ladder of more than 5 orders, per-leg Mark/Last triggers, the slippage-tolerance field), when the MCP order was rejected and you need to see what the UI does differently, or when asked to place, modify, cancel or inspect orders on asterdex.com.
---

# Aster Pro web UI — driving it

This skill is the **interface half** of the aster-mcp MCP. The MCP talks to the
exchange API; the trade page is a separate client that signs with the wallet and
carries products the API does not expose. Use the MCP first for anything it
covers (see the `aster-orders` skill); come here when the user needs a UI-only
product, or to cross-check what the UI actually does.

Everything here is symbol-agnostic. Never hard-code a symbol, price or quantity:
read them from the page, and place sizes the user asked for.

## 0. Before you touch anything

1. **Read the account state first.** On the trade page, the portfolio strip shows
   `Avbl` (available balance) and the open order / position counts. Scroll or
   switch to **Portfolio** and note every existing order and position — you must
   be able to tell your own orders from the user's afterwards.
2. **Check trading is enabled.** If the order panel shows *Enable Trading* instead
   of Buy/Sell, or the portfolio shows `--` and *"Please enable trading first"*,
   the account cannot trade. Ask the user to enable trading themselves; do not
   attempt it.
3. **Ask for size confirmation** when the requested size is not obviously small
   relative to the visible available balance. Confirm the unit (USDT vs coin) on
   screen before typing a number — the unit selector is sticky.
4. **One action at a time**, and re-read the screen after every click. The order
   panel re-renders and rows re-order.

## 1. Map of the page

The futures trade page has three working areas:

| Area | What you do there |
|---|---|
| Left — **order form** | pick symbol, choose the order tab, set price/size/flags, submit |
| Centre — chart and symbol bar | mark price, last price, your open orders above the chart, order book |
| Bottom / right — **portfolio & tabs** | Positions, Open Orders, Order History, Trade History, **TWAP**, **Grid** |

**The order-form tabs are not all visible.** Two tabs are always there (`Market`,
`Limit`); a third tab shows whatever you last chose from the full list. The full
list sits behind that third tab's chevron — it contains `Conditional`,
`Trailing Stop`, `Post Only`, `Scaled Order`, `TWAP`, `Chase Order`, and more.
To open it: click the chevron (`[aria-label="dropdown"]`) or click the third tab
a second time, then pick with `role=option`. See `references/ui-map.md` for the
element anchors.

**Things to read on the order form, always:** the symbol in the symbol bar, the
`Mark` / `Last` prices shown next to it, the `Avbl` figure, and the unit selector
next to the size box.

## 2. Which tab for what

| The user wants | Go to | Notes |
|---|---|---|
| plain buy/sell now | `Market` | market entry with a cap → see Slippage below |
| buy/sell at a price | `Limit` | `GTC` or `IOC` in the time-in-force list |
| hidden order | `Limit` → **Hidden Order** checkbox | time-in-force list greys out while checked |
| post-only (maker) | `Post Only` | |
| stop / take-profit / breakout | `Conditional` | trigger price + trigger source (`Mark` / `Last`) + order-price-type (`Limit` / `Market`) |
| trailing stop | `Trailing Stop` | callback rate % + activation price |
| TP and SL on a position | positions row → `TP/SL for position` | per-leg trigger source |
| ladder of limit orders (2–110) | `Scaled Order` | each sub-order is an ordinary limit order |
| order over time (min size ~1,000 USDT) | `TWAP` | minimum notional makes small sizes impossible |
| order that follows the book | `Chase Order` | size in USDT, hidden is on by default |

## 3. Order types — where to click, what to look for

**Limit / Market**
- Click `Limit` (or `Market`), type the size, type the price on Limit.
- `Market` with a cap: tick the **Slippage Tolerance** box and enter a percent.
  The field's placeholder states its allowed range for this symbol, in percent
  (the symbol's `marketTakeBound` × 100). Out-of-range is refused on submit.
- What to look for: on submit a toast reports the result; the order appears in
  **Open Orders** immediately for a Limit, and a fill appears under **Positions**
  (or as a position change) for a Market.

**Conditional (stop / take-profit)**
- Tab → select **Order Price Type** (`Limit` / `Market`) and **Trigger Source**
  (`Mark` / `Last`) → enter the trigger price and the limit price if Limit.
- What to look for: the trigger type chip in the order row; the working type is
  whatever you selected — `Mark` means mark price, `Last` means last trade price.
- **Careful:** with `Market` + a filled slippage percent, the result is *not* a
  `STOP_MARKET`. It becomes a `STOP` with `IOC` whose limit price is frozen at the
  moment you submit. Look for a limit price appearing in the row if you did not
  type one.

**Trailing Stop**
- Enter callback rate % and activation price. Activation must be on the correct
  side of the market: a **BUY** trailing stop activates **below** the market, a
  **SELL** above.
- What to look for: the error `"Order will be triggered immediately"` when the
  activation price is on the wrong side — that is the page telling you the order
  would fire at once, not a server fault. Correct the activation price and submit.

**TP / SL on a position**
- From **Positions**, open the position's TP/SL control. There are two flavours:
  one for **partial** TP/SL (covers part of the position) and one for **TP/SL for
  position** (closes the whole position). Choose the one that matches intent.
- Each of TP and SL has its own **Mark / Last** selector. Set both, then submit.
- What to look for: the position row shows small TP and SL tags once accepted;
  two exit orders appear in **Open Orders**.

**Chase Order**
- Put the size in USDT (the unit selector offers it) and choose to chase *best
  bid/ask* or *at a gap from best bid/ask*, and the gap size.
- What to look for: it appears in **Open Orders** as a chase row, and opens as a
  child limit order. To stop it, cancel the child order from its row.

**Scaled Order**
- Order count (2–110), total size, price range, and a distribution (equal,
  random, increasing, decreasing). Submit and look for a toast counting the
  orders that were accepted.
- What to look for: each sub-order shows in **Open Orders** as a limit order.
  The minimum notional applies **per sub-order**, so a small total splits below
  the minimum and is refused with a message naming the smallest allowed size.

**TWAP**
- On the `TWAP` tab: total size, total duration, and the Hidden / Reduce-Only
  options. The `Min` button fills the smallest size the page accepts.
- What to look for: the minimum notional is far above a test size — the page
  refuses with a message like `Minimum Qty is …` and the `Min` button shows the
  figure. Open TWAPs are listed on the **TWAP** panel of the portfolio, with the
  running quantity and duration.

## 4. What to look for to be sure it worked

- **A toast** is the only place the page states exact bounds and errors. Read it,
  do not dismiss it.
- **Open Orders** holds live Limit / Conditional / Trailing / Chase / Scaled /
  TWAP entries. An order you placed must appear there with the intended type and
  trigger price.
- **Positions** holds exposure; a filled market order changes it, and the
  position's TP/SL tags show attached protection.
- **Order History / Trade History** is for what already happened; do not look for
  a resting order there.
- A row that disappears is cancelled or filled — check Trade History to tell
  which.
- If you cannot find a symbol, use the symbol search in the symbol bar; do not
  assume the page is showing the right symbol because the tab title says so.
- Every figure on the page (`Avbl`, `Max`, position size, PnL) belongs to the
  selected symbol when shown in the order form, and to the whole account when
  shown in the portfolio summary. Read the label, not the position on screen.

## 5. Traps

1. **A conditional order with a slippage percent freezes its limit price.** It
   cannot fill if the market gaps past that price on trigger. When the user means
   "fire at any price", prefer an MCP `STOP_MARKET` / `TAKE_PROFIT_MARKET`.
2. **TWAP minimum is not a small-client product** (order of 1,000 USDT notional).
   Do not promise a TWAP test with tiny size.
3. **Hidden Order is sticky.** It stays ticked across tab switches and is on by
   default on some tabs. Re-read the checkbox before every submit.
4. **Size unit is sticky** (USDT vs coin). Typing a number while the unit is USDT
   buys far more than the same number in coin.
5. **Cancel buttons are re-indexed after each cancel.** Scope a cancel to the row
   whose text names your symbol and price/type. Never act on an index.
6. **The third order-form tab is a memory tab.** Its label is whatever was last
   chosen; open the chevron list to be sure which module is actually in front of
   you before typing.
7. The page signs with a session signer, not your MCP API key. A browser action
   and an MCP action are the same account but appear under different client ids —
   size your position from the account state, not from what the MCP last did.

## 6. Guardrails

- Never cancel, modify or close an order or position you did not create in this
  session. If you must clear space, list the rows and confirm with the user first.
- Before submitting anything, state the two numbers you are about to send (price
  and quantity, or notional) and read their units back from the page.
- After any cancel, re-read **Open Orders** and confirm the rows you meant to keep
  are still there.
- If the page asks for a wallet signature, that is the user's step — stop and ask.

## 7. Verifying what the page sent (optional)

If an action is refused and the toast is not enough, open the browser's network
panel and look at the request body of the last write — the field names are the
exchange's own (`timeInForce`, `workingType`, `stopPrice`, `priceRate`,
`closePosition`, `reduceOnly`). `references/ui-wire.md` lists what each control
sends, so you can match the field to the control and tell "the UI is doing
something else" from "the exchange refused a valid order".

## Reference files

- `references/ui-map.md` — how to locate each control (anchors, attributes, labels).
- `references/ui-wire.md` — what each control sends on the wire and the symbol
  limits that bound it, for verification.
