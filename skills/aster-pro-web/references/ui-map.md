# Finding a control on the Aster Pro trade page

Anchors are stable attributes; labels are visible text and may be localised. Prefer
the attribute, fall back to a role + label. Always take a fresh snapshot after a
click that changes the panel — the order form re-renders.

Never hard-code a symbol: read it from the symbol bar, and use it in the
`<SYMBOL>` placeholders below.

## Order form tabs

| What | How to find it |
|---|---|
| A visible tab | `button[role="tab"][data-value]` — `MARKET`, `LIMIT`, or the last module chosen (`SCALED_ORDER`, `TWAP`, …); the selected one has `aria-selected="true"` |
| Full module list | the chevron **inside the order-type `[role="tablist"]`**: `[aria-label="dropdown"]` (the page has other `aria-label="dropdown"` icons — the symbol picker and inputs — so scope it to that tablist), or click the third tab a second time |
| A module in that list | `role=option`, label text (`Conditional`, `Trailing Stop`, `Post Only`, `Scaled Order`, `TWAP`, `Chase Order`) |
| Known `data-value` values | `MARKET`, `LIMIT`, `SCALED_ORDER`, `TWAP` (verified live); the module menu offers `Conditional`, `Trailing Stop`, `Post Only`, `TWAP`, `Scaled Order`, `Chase Order` |

The third tab's label is a **memory** of the last module chosen; it is not a fixed
"Conditional" tab.

## Inputs on the order form

| Field | Anchor |
|---|---|
| size | `input[name="orderSize"]` (id `form_qty_input`; other panels: `input[name="amount"]`) |
| price | `input[name="limitPrice"]` — present only on modules that ask for a price |
| time in force | dropdown next to the price; options are `GTC` and `IOC` |
| hidden order | checkbox `input[name="hiddenOrder"]` (label `Hidden Order`) — present on limit-based modules, **absent on the Market tab** |
| reduce only | checkbox `input[name="reduceOnly"]` (label `Reduce-Only`) |
| slippage tolerance | the toggle `#slippage-tolerance` (a button, not a checkbox) + the unnamed percent input beside it (Market tab; also Conditional when order price type is Market) |
| TP/SL expander | checkbox `input[name="showTpSl"]` |
| trigger source (Conditional) | a plain button labelled `Mark` or `Last`, opening a two-option list |
| TP and SL trigger sources | two separate dropdown buttons, each labelled `Mark` or `Last` |

Read `placeholder` on the slippage percent input: the range shown is the symbol's
own `marketTakeBound`, expressed in **percent** — verified live, BTCUSDT
(`marketTakeBound` 0.02) shows `0.1 ~ 2`, NATGASUSDT (0.10) shows `0.1 ~ 10`.
Read the unit selector beside size before typing.

## Submitting and feedback

| What | How to find it |
|---|---|
| submit | the Buy / Sell button under the form — `Enable Trading` in that spot means the account cannot trade |
| result | a toast (transient); it carries bounds and error text (`Minimum Qty is …`, `Order will be triggered immediately`) |

## Portfolio area

| Panel | How to get there |
|---|---|
| Positions | tab or section `Positions` in the portfolio area |
| Open Orders | `Open Orders` |
| Order History / Trade History | the corresponding tabs |
| TWAP | `TWAP` tab of the portfolio (not the one in the order form) |
| Grid | `Grid` |

Position row controls:

| Control | Anchor |
|---|---|
| partial TP/SL | `[data-id="<SYMBOL>_partialTpsl"]` (verified live: `XAUUSDT_partialTpsl`; the same elements exist unprefixed as a row template) |
| TP/SL for the whole position | `[data-id="<SYMBOL>_tpslForPosition"]` (verified live: `XAUUSDT_tpslForPosition`) |
| close position | the row's close action (market close) |

Open-order row controls are buttons labelled `Modify order`, `Chase`, `Cancel`.
Rows are re-ordered after each cancel — match a row by its text (symbol, type,
price) before clicking anything inside it.

## Reading prices and balance

- **Mark** and **Last** are printed in the symbol bar and again in the order form
  header. Note which is which — the trigger source selector uses the same words.
- `Avbl` on the order form is the available balance for the selected margin
  account; the portfolio summary shows account-level figures.
- `Max` next to the size box is the page's own size limit calculation; it reflects
  the unit currently selected.

## Symbols

The symbol bar at the top of the chart is a search — type the symbol name and
pick the result. Confirm the symbol in the bar and in the order form header match
before any action; a quote currency (USDT vs USD) can be a different market.
