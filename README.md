# Aster MCP Server

[![GitHub](https://img.shields.io/badge/GitHub-asterdex%2Faster--mcp-blue)](https://github.com/asterdex/aster-mcp)

An [Model Context Protocol](https://modelcontextprotocol.io/) server for **Aster Futures and Spot** APIs, enabling AI agents (e.g. Cursor, Claude, LangChain) to securely query market data, place orders, and check positions and accounts.

## Features

- **Config & security**: Multi-account, local Fernet-encrypted credential storage (`~/.config/aster-mcp/`)
- **Auth**: **EIP-712 key signing only** (user / signer / private key). One V3 account serves **both futures and spot**
- **MCP tools**: **16 tools** consolidated with discriminators, covering futures market data, futures account/trading, strategy (bracket) orders, spot, transfers, and system info
- **CLI**: `config` / `list` / `start` / `stop` / `status` / `test` / `backup`

## Installation

```bash
pip install -e .
# or
pip install git+https://github.com/asterdex/aster-mcp.git
```

## Quick start

```bash
# 1. Configure a V3 account (EIP-712): user (main account wallet),
#    signer (API wallet), private_key (signer private key)
aster-mcp config --account-id main --auth-type v3

# 2. List accounts
aster-mcp list

# 3. Start MCP service (default stdio for Cursor/Claude)
aster-mcp start

# 4. Test connection (probes BOTH futures and spot)
aster-mcp test main
```

### Authentication (V3 EIP-712, one account for both markets)

Every account stores three values, each encrypted with Fernet under `~/.config/aster-mcp/`:

- `user` — the main account wallet address (login wallet)
- `signer` — the API wallet address (created at <https://www.asterdex.com/en/api-wallet>)
- `private_key` — the **signer's** private key (used to produce the EIP-712 signature)

Requests are signed over the URL-encoded parameter string with `nonce`, `user`, and
`signer` appended (the spot client signs without `user`, matching the spot doc's
signing example). See `aster_mcp/signing.py`.

**One account covers both futures (`https://fapi.asterdex.com`, `/fapi/v3/*`) and
spot (`https://sapi.asterdex.com`, `/api/v3/*`).** You no longer configure separate
futures and spot accounts.

**HMAC v1 accounts are no longer supported.** The old `client.py` (FAPI v1 HMAC) and
`spot_client.py` (spot v1 HMAC) have been deleted, and the spot v1 `/api/v1/*` routes
are gone (V1 keys can no longer be created). If you load a legacy HMAC account, the
server raises a `ValueError` such as:

```
Account main uses the obsolete HMAC format or is incomplete.
Re-add it with: aster-mcp config --account-id main --auth-type v3
```

That message means the stored account has no `user`/`signer`/`private_key` — delete
it and re-add it with the V3 flow above. Public market-data tools need no credentials
at all.

### Testing an account

`aster-mcp test <account_id>` now probes **both** markets: a public and a signed
request against futures and against spot. If both markets succeed it reports success;
if only one succeeds it continues but prints a warning that the other market's
permission is missing (e.g. a spot-only or futures-only account).

## Using with Cursor

1. Configure at least one account with `aster-mcp config --account-id main --auth-type v3`.
2. Add Aster MCP in Cursor’s MCP settings; command example:
   - `python -m aster_mcp.simple_server` (use a Python environment where `aster_mcp` is installed).
3. Use natural language in chat (e.g. “get Aster BTC price”, “place an Aster order”).

## Tool list (16 tools)

The authoritative list is returned by the MCP `tools/list` call, the
`aster://ref/tools` resource, or `server_info`. The 16 tools below replace the
earlier per-endpoint tools; the categories further down use the
pre-consolidation names and are kept as a parameter reference.

| Tool | Discriminator | Purpose |
|---|---|---|
| `order_place` | `orders=[...]` for batch | Place futures order or TP/SL bracket |
| `order_modify` | `orders=[...]` for batch | Amend open LIMIT futures order(s) |
| `order_cancel` | `scope` (ID\|CLIENT_ID\|LIST\|SYMBOL_ALL\|ALL\|STRATEGY), `market` | Cancel futures/spot orders |
| `order_get` | `market` FUTURES\|SPOT, `open` | Query one order |
| `order_list` | `filter` OPEN\|ALL\|KNOWN\|MY_TRADES, `market` | List orders or trades |
| `order_status` | — | Composite open orders + journal + brackets |
| `strategy_place` | — | Raw OTO/OCO/OTOCO strategy order |
| `strategy_modify` | `mode` UPDATE\|REPLACE | Update sub-orders or replace a leg |
| `strategy_get` | `filter` OPEN\|HISTORY | Query strategy orders |
| `chase_order` | `mode` PLACE\|UPDATE | Place or update a chase order |
| `countdown_cancel_all` | — | Auto-cancel timer for a symbol |
| `spot_place` | — | Place a spot order |
| `market_data` | `kind`, `market` FUTURES\|SPOT | Public market data |
| `account_get` | `view`, `market` FUTURES\|SPOT | Read account state |
| `account_set` | `setting` | Change settings / transfers |
| `server_info` | `kind` INFO\|PING | Server metadata or REST ping |

### Rename map (old -> new + discriminator)

| Old tool | New tool | Discriminator / notes |
|---|---|---|
| `create_order` | `order_place` | single order or TP/SL bracket |
| `place_batch_orders` | `order_place` | `orders=[...]` |
| `modify_order` | `order_modify` | single (order_id/orig_client_order_id) |
| `modify_batch_orders` | `order_modify` | `orders=[...]` |
| `cancel_order` | `order_cancel` | `scope` ID / CLIENT_ID, `market` FUTURES |
| `cancel_orders` | `order_cancel` | `scope` STRATEGY or ALL (+ `dry_run`) |
| `cancel_all_orders` | `order_cancel` | `scope` SYMBOL_ALL, `market` FUTURES |
| `cancel_batch_orders` | `order_cancel` | `scope` LIST, `market` FUTURES |
| `cancel_spot_order` | `order_cancel` | `scope` ID/CLIENT_ID, `market` SPOT |
| `cancel_spot_all_orders` | `order_cancel` | `scope` SYMBOL_ALL, `market` SPOT |
| `get_order` | `order_get` | `market` FUTURES, `open` false |
| `get_open_order` | `order_get` | `market` FUTURES, `open` true |
| `get_spot_order` | `order_get` | `market` SPOT, `open` false |
| `get_spot_open_order` | `order_get` | `market` SPOT, `open` true |
| `get_open_orders` | `order_list` | `filter` OPEN, `market` FUTURES |
| `get_all_orders` | `order_list` | `filter` ALL, `market` FUTURES |
| `get_my_trades` | `order_list` | `filter` MY_TRADES, `market` FUTURES |
| `list_known_orders` | `order_list` | `filter` KNOWN, `market` FUTURES |
| `get_spot_open_orders` | `order_list` | `filter` OPEN, `market` SPOT |
| `get_spot_all_orders` | `order_list` | `filter` ALL, `market` SPOT |
| `get_spot_my_trades` | `order_list` | `filter` MY_TRADES, `market` SPOT |
| `get_order_status` | `order_status` | unchanged composite view |
| `place_strategy_order` | `strategy_place` | raw OTO/OCO/OTOCO |
| `update_strategy_order` | `strategy_modify` | `mode` UPDATE |
| `replace_strategy_legs` | `strategy_modify` | `mode` REPLACE |
| `get_strategy_open_order` | `strategy_get` | `filter` OPEN |
| `get_strategy_history_order` | `strategy_get` | `filter` HISTORY |
| `place_chase_order` | `chase_order` | `mode` PLACE |
| `update_chase_order` | `chase_order` | `mode` UPDATE |
| `countdown_cancel_all` | `countdown_cancel_all` | unchanged |
| `create_spot_order` | `spot_place` | unchanged params |
| `get_ticker` | `market_data` | `kind` TICKER, `market` FUTURES |
| `get_order_book` | `market_data` | `kind` BOOK, `market` FUTURES |
| `get_book_ticker` | `market_data` | `kind` BOOK_TICKER, `market` FUTURES |
| `get_klines` | `market_data` | `kind` KLINES, `market` FUTURES |
| `get_funding_rate_history` | `market_data` | `kind` FUNDING, `market` FUTURES |
| `get_funding_info` | `market_data` | `kind` FUNDING_INFO, `market` FUTURES |
| `get_premium_index` | `market_data` | `kind` PREMIUM, `market` FUTURES |
| `get_exchange_info` | `market_data` | `kind` EXCHANGE_INFO, `market` FUTURES |
| `get_remaining_openable_notional` | `market_data` | `kind` OPENABLE_NOTIONAL, `market` FUTURES |
| `get_spot_ticker` | `market_data` | `kind` TICKER, `market` SPOT |
| `get_spot_price` | `market_data` | `kind` PRICE, `market` SPOT |
| `get_spot_order_book` | `market_data` | `kind` BOOK, `market` SPOT |
| `get_spot_book_ticker` | `market_data` | `kind` BOOK_TICKER, `market` SPOT |
| `get_spot_klines` | `market_data` | `kind` KLINES, `market` SPOT |
| `get_spot_exchange_info` | `market_data` | `kind` EXCHANGE_INFO, `market` SPOT |
| `get_spot_trades` | `market_data` | `kind` TRADES, `market` SPOT |
| `get_positions` | `account_get` | `view` POSITIONS, `market` FUTURES |
| `get_balance` | `account_get` | `view` BALANCE, `market` FUTURES |
| `get_account_info` | `account_get` | `view` ACCOUNT, `market` FUTURES |
| `get_account_v4` | `account_get` | `view` ACCOUNT_V4, `market` FUTURES |
| `get_income` | `account_get` | `view` INCOME, `market` FUTURES |
| `get_commission_rate` | `account_get` | `view` FEES, `market` FUTURES |
| `get_leverage_bracket` | `account_get` | `view` LEVERAGE_BRACKET, `market` FUTURES |
| `get_adl_quantile` | `account_get` | `view` ADL, `market` FUTURES |
| `get_position_margin_history` | `account_get` | `view` MARGIN_HISTORY, `market` FUTURES |
| `get_multi_assets_mode` | `account_get` | `view` MULTI_ASSETS_MODE, `market` FUTURES |
| `get_force_orders` | `account_get` | `view` FORCE_ORDERS, `market` FUTURES |
| `get_spot_account` | `account_get` | `view` ACCOUNT, `market` SPOT |
| `get_spot_commission_rate` | `account_get` | `view` FEES, `market` SPOT |
| `get_spot_transaction_history` | `account_get` | `view` TRANSACTIONS, `market` SPOT |
| `set_leverage` | `account_set` | `setting` SET_LEVERAGE |
| `set_margin_mode` | `account_set` | `setting` SET_MARGIN_MODE |
| `set_position_side_dual` | `account_set` | `setting` SET_POSITION_SIDE_DUAL |
| `get_position_side_dual` | `account_get` | `view` POSITION_SIDE_DUAL, `market` FUTURES (still accepted as `account_set` `setting` GET_POSITION_SIDE_DUAL) |
| `set_multi_assets_mode` | `account_set` | `setting` SET_MULTI_ASSETS_MODE |
| `set_stp_mode` | `account_set` | `setting` SET_STP_MODE |
| `get_stp_mode` | `account_get` | `view` STP_MODE, `market` FUTURES (still accepted as `account_set` `setting` GET_STP_MODE) |
| `modify_position_margin` | `account_set` | `setting` MODIFY_POSITION_MARGIN |
| `asset_exchange` | `account_set` | `setting` ASSET_EXCHANGE |
| `transfer_funds` | `account_set` | `setting` TRANSFER_FUTURES |
| `transfer_spot_futures` | `account_set` | `setting` TRANSFER_SPOT |
| `ping` | `server_info` | `kind` PING |
| `get_server_info` | `server_info` | `kind` INFO |
| `noop` | (deleted) | no-op wrapper removed in Phase 1 |

Profiles: `--toolset full|core|readonly` (or `ASTER_TOOLSET`), default `full`
(16 tools); `core` selects 13 (order lifecycle, strategy, `market_data`,
`account_get`, `spot_place`, `server_info`) and excludes `chase_order`,
`countdown_cancel_all` and `account_set`; `readonly` disables every write tool (7).

### Futures — market data (no `account_id`)

`ping`, `get_ticker`, `get_order_book`, `get_klines`, `get_premium_index`,
`get_funding_rate_history`, `get_funding_info`, `get_exchange_info`,
`get_book_ticker`, `get_remaining_openable_notional`

### Futures — account & positions (`account_id`)

`get_balance`, `get_positions`, `get_account_info`, `get_account_v4`, `get_income`,
`get_commission_rate`, `get_leverage_bracket`

> `get_leverage_bracket` still exists; it calls the plural `GET /fapi/v3/leverageBrackets`
> endpoint (the singular path is deprecated but still works server-side).

### Futures — order settings (`account_id`)

`get_position_side_dual`, `set_position_side_dual`, `set_stp_mode`, `get_stp_mode`

### Futures — orders, batch & chase (`account_id`)

`create_order`, `cancel_order`, `cancel_all_orders`, `get_order`, `get_open_order`,
`get_open_orders`, `get_order_status`, `list_known_orders`, `get_all_orders`,
`get_my_trades`, `countdown_cancel_all`, `place_batch_orders`, `modify_batch_orders`,
`cancel_batch_orders`, `cancel_orders`, `place_chase_order`, `update_chase_order`

`order_place` is the **single place-order tool**. Its parameters:
`account_id`, `symbol`, `side`, `order_type`, `quantity` (optional — forbidden with
`close_position=true`), `price`, `stop_price`, `time_in_force`, `reduce_only`,
`close_position`, `working_type`, `price_protect`, `position_side`, `activation_price`,
`callback_rate`, `new_client_order_id`, `peg_price_type`, `stp_mode`,
`new_order_resp_type`, `take_profit_price`, `stop_loss_price`, `exit_quantity`,
`security_type`, `client_strategy_id`, `dry_run`, `recv_window`, `nonce_window`, `preflight` (default true).

### Futures — strategy (bracket) orders (`account_id`)

`place_strategy_order`, `update_strategy_order`, `replace_strategy_legs`,
`get_strategy_open_order`, `get_strategy_history_order`

### Futures — leverage, margin, risk & transfers (`account_id`)

`set_leverage`, `set_margin_mode`, `modify_order`, `modify_position_margin`,
`get_position_margin_history`, `get_adl_quantile`, `get_force_orders`,
`get_multi_assets_mode`, `set_multi_assets_mode`, `asset_exchange`, `transfer_funds`
(futures-side transfer, `transfer_type`: 1 = spot→futures, 2 = futures→spot)

### Spot — market data (no `account_id`)

`get_spot_ticker`, `get_spot_price`, `get_spot_order_book`, `get_spot_klines`,
`get_spot_exchange_info`, `get_spot_trades`, `get_spot_book_ticker`

### Spot — account, orders & transfers (`account_id`)

`get_spot_account`, `create_spot_order`, `cancel_spot_order`, `cancel_spot_all_orders`,
`get_spot_order`, `get_spot_open_order`, `get_spot_open_orders`, `get_spot_all_orders`,
`get_spot_my_trades`, `get_spot_transaction_history`, `get_spot_commission_rate`,
`transfer_spot_futures` (spot-side transfer, `kind_type`: `SPOT_FUTURE` / `FUTURE_SPOT`)

`create_spot_order` parameters: `account_id`, `symbol`, `side`, `order_type`,
`quantity`, `quote_order_qty`, `price`, `stop_price`, `time_in_force` (no default —
only sent when provided; LIMIT requires it, MARKET must omit it),
`new_client_order_id`, `self_trading_protection_mode`.

### System (no `account_id`)

`get_server_info`

Full parameters and integration details: [Aster-MCP External Integration Guide](docs/Aster-MCP-External-Integration.md).

## Which tool do I use?

| Goal | Tool |
|---|---|
| Place a plain single order (no TP/SL) | `order_place` |
| Place an entry with a take-profit and/or stop-loss in one call | `order_place` with `take_profit_price` / `stop_loss_price` |
| Place an entry with partial TP/SL exits | `order_place` with `take_profit_price` / `stop_loss_price` + `exit_quantity` |
| Preview the exact request an `order_place` call would send | `order_place` with `dry_run=true` |
| Place a raw OTO / OCO / OTOCO bracket with custom legs | `strategy_place` |
| Amend the trigger price of a TP/SL exit leg of a bracket | `strategy_modify` with `mode=REPLACE` |
| Update several sub-orders of a bracket in place | `strategy_modify` with `mode=UPDATE` |
| Amend a resting LIMIT order's price/quantity | `order_modify` (LIMIT only) |
| Cancel one order | `order_cancel` with `scope=ID` (or `CLIENT_ID`) |
| Cancel a whole bracket (all legs, per-leg results) | `order_cancel` with `scope=STRATEGY` and `strategy_id` / `client_strategy_id` |
| Cancel everything open on a symbol | `order_cancel` with `scope=ALL` (`dry_run=true` to preview) |
| Check what is open / bracket coverage on a symbol | `order_status` |
| See what this server placed (local journal, no API call) | `order_list` with `filter=KNOWN` |
| Place a market or conditional (STOP / TAKE_PROFIT / trailing) order | `order_place` with the matching `order_type` |
| Place a BBO-pegged order | `order_place` with `peg_price_type` and `price="0"` |
| Place a chase order | `chase_order` with `mode=PLACE` |
| Place a batch of up to 5 orders (max 5 per request) | `order_place` with `orders=[...]` |
| List or query orders / trades | `order_list` with `filter=OPEN|ALL|KNOWN|MY_TRADES` and `market` |

## Order options

The module `aster_mcp/order_rules.py` is the single source of truth for this
matrix. The table below was hand-written and cross-checked value by value against
that module; if you change `order_rules.py`, update this table too.

### Futures order types (7)

"Mandatory" lists the additional required parameters beyond `symbol`, `side` and the
order type (which are always required). "Allowed" lists every parameter accepted for
that type, on top of the always-common set:

Common to all futures types: `symbol`, `side`, `type`, `positionSide`,
`newClientOrderId`, `newOrderRespType`, `stpMode`, `reduceOnly`.
`workingType` and `priceProtect` are allowed only on conditional/trailing types
(shown below).

| Type | Mandatory (in addition to symbol/side/type) | Other allowed parameters |
|---|---|---|
| `LIMIT` | `timeInForce`, `quantity`, `price` | `price`, `quantity`, `timeInForce`, `pegPriceType` + common |
| `MARKET` | `quantity` | `quantity` + common |
| `STOP` | `quantity`, `price`, `stopPrice` | `price`, `quantity`, `stopPrice`, `timeInForce`, `pegPriceType`, `workingType`, `priceProtect` + common |
| `TAKE_PROFIT` | `quantity`, `price`, `stopPrice` | `price`, `quantity`, `stopPrice`, `timeInForce`, `pegPriceType`, `workingType`, `priceProtect` + common |
| `STOP_MARKET` | `stopPrice`; `quantity` is required unless `closePosition=true` | `stopPrice`, `quantity`, `closePosition`, `timeInForce`, `workingType`, `priceProtect` + common |
| `TAKE_PROFIT_MARKET` | `stopPrice`; `quantity` is required unless `closePosition=true` | `stopPrice`, `quantity`, `closePosition`, `timeInForce`, `workingType`, `priceProtect` + common |
| `TRAILING_STOP_MARKET` | `callbackRate` | `callbackRate`, `activationPrice`, `quantity`, `timeInForce`, `workingType`, `priceProtect` + common |

Cross-field rules enforced by `order_rules.py` (a violation raises before any HTTP
call, naming the offending parameter and the allowed set):

- `closePosition=true` is valid only on `STOP_MARKET` / `TAKE_PROFIT_MARKET`; it
  forbids `quantity`. It MAY be combined with `reduceOnly=true` (the exchange
  echoes `reduceOnly: true` on a closePosition leg).
- `reduceOnly` is forbidden in Hedge Mode (`positionSide` `LONG` or `SHORT`).
- A `STOP_MARKET`/`TAKE_PROFIT_MARKET` strategy leg that carries `quantity` must
  also send `reduceOnly=true`; otherwise omit `quantity` and use
  `closePosition=true` (the exchange rejects it with `-1102`).
- `pegPriceType` is valid only on `LIMIT`, `STOP`, `TAKE_PROFIT` and requires
  `price="0"`.
- `timeInForce` on `STOP_MARKET`, `TAKE_PROFIT_MARKET` and `TRAILING_STOP_MARKET`
  must be `GTC`.
- `MARKET` takes no `timeInForce` on futures or spot (omit it); `HIDDEN` is
  valid only on `LIMIT` (and `STOP`/`TAKE_PROFIT`) on futures.
- A conditional entry leg (`STOP`/`STOP_MARKET`/`TAKE_PROFIT`/`TAKE_PROFIT_MARKET`)
  accepts `workingType` (forwarded when `working_type` is passed to `order_place`);
  a `LIMIT`/`MARKET` entry rejects it.
- `newClientOrderId` must match `^[\.A-Z\:/a-z0-9_-]{1,36}$`.

### Enums

| Field | Values |
|---|---|
| `timeInForce` (futures / spot order) | `GTC`, `IOC`, `GTX`, `HIDDEN` |
| `timeInForce` (strategy sub-order) | `GTC`, `GTX`, `HIDDEN` |
| `workingType` | `MARK_PRICE`, `CONTRACT_PRICE` |
| `stpMode` | `EXPIRE_TAKER`, `EXPIRE_MAKER`, `EXPIRE_BOTH` |
| `pegPriceType` (order-level) | `COUNTERPARTY_1`, `QUEUE_1` |
| `pegPriceType` (strategy leg) | `COUNTERPARTY_1/3/5/10/20`, `QUEUE_1/3/5/10/20` (10 values, no `MID_PRICE`) |
| `newOrderRespType` (futures) | `ACK`, `RESULT` |
| `securityType` (strategy leg) | `USDT_FUTURES`, `COIN_FUTURES`, `OPTIONS` |
| `strategyType` | `OTO`, `OCO`, `OTOCO` |
| `side` | `BUY`, `SELL` |
| `positionSide` | `BOTH`, `LONG`, `SHORT` |
| strategy leg `firstDrivenOn` / `secondDrivenOn` | `NEW`, `PARTIALLY_FILLED_OR_FILLED`, `FILLED`, `CANCELED`, `REPLACED`, `STOPPED`, `REJECTED`, `EXPIRED` |
| strategy leg `firstTrigger` / `secondTrigger` | `PLACE_ORDER`, `CANCEL_ORDER` |

Strategy cardinality: `OTO` and `OCO` require exactly **2** sub-orders; `OTOCO`
requires exactly **3**. Each leg's `strategySubId` must be sequential from `"1"`
matching its array position, and every leg requires `strategySubId`, `securityType`,
`symbol`, `side`, `type`.

### `callbackRate` divergence (5 vs 4)

`callbackRate` has endpoint-scoped bounds: min `0.1`, max `5` on a single
`POST /fapi/v3/order`, but min `0.1`, max `4` in the batch endpoint
(`POST /fapi/v3/batchOrders`). `order_rules.py` enforces the correct bound per
endpoint.

### Doc-vs-live filter drift

The live BTCUSDT `exchangeInfo` filters differ from some doc snapshots: the live
`MIN_NOTIONAL` is **5** and `MAX_NUM_ALGO_ORDERS` is **10**. `aster_mcp/preflight.py`
checks price/quantity against these filters and returns violations with a suggested
legal value and never rounds. `create_order` invokes it automatically (default
`preflight=true`) before signing: on the plain path it checks the order, and on the
bracket path it checks the entry leg AND the exit legs' TP/SL `stopPrice`. A
violation raises a `ValueError` naming the parameter, offending value, rule and a
suggested legal value; values are never auto-rounded, clamped or dropped. The
`exchangeInfo` lookup is cached per symbol (~10 min TTL) using the public client
(a read, not a write). **Failure policy:** if `exchangeInfo` cannot be fetched
(network down, unknown symbol, parse error) the check is logged as a warning and
skipped; the order proceeds without filter validation. Pass `preflight=false` to
skip the check explicitly.

## Take-profit / stop-loss (TP/SL)

The old advice ("TP/SL cannot be attached, place two separate orders") is out of
date. There are two mechanisms:

1. **Strategy-order bracket built by `create_order`** — supply `take_profit_price`
   and/or `stop_loss_price`. This routes the call through
   `POST /fapi/v3/placeStrategyOrder` (weight 50):
   - one price supplied → `OTO` with 2 legs (entry + exit);
   - both supplied → `OTOCO` with 3 legs (entry, TP exit, SL exit); the two exits
     cancel each other.
   Exit legs are `TAKE_PROFIT_MARKET` (TP) and `STOP_MARKET` (SL), on the opposite
   side from the entry, with `workingType` forwarded from the call; `priceProtect`
   is **not** forwarded to bracket exit legs because the exchange rejects it on a
   strategy leg in any form (`-1102`) — omit it.
   By default exit legs use `closePosition=true` (whole-position exit); pass
   `exit_quantity` to instead send `quantity` + `reduceOnly=true` for a partial exit.
   All 7 futures order types are accepted as the entry. `security_type` applies only to
   the strategy legs (the plain `/fapi/v3/order` endpoint has no `securityType`).
   `client_strategy_id` is forwarded on this path only.
2. **Separate conditional orders** — place a plain order with `create_order`, then
   place independent `STOP_MARKET` / `TAKE_PROFIT_MARKET` orders with
   `close_position=true` (or `quantity` + `reduce_only`).

Limitations of the bracket path:

- If `take_profit_price` / `stop_loss_price` is on the wrong side of (or equal to) an
  unambiguous entry price, the call is rejected client-side naming the parameter and
  the required side; nothing is clamped.
- `exit_quantity` combined with `close_position=true` is rejected; `exit_quantity`
  without TP/SL is rejected; supplying TP/SL requires `quantity` and requires
  `close_position=false`.
- **Strategy-leg wiring (verified live):** every leg (`subOrderList`) must carry
  both `firstDrivenId` and `secondDrivenId`, each set to one of the strategy's
  `strategySubId` values; missing either returns `-1102` (the MCP bracket builder
  fills these automatically). The On/Trigger half (`firstDrivenOn`, `firstTrigger`,
  `secondDrivenOn`, `secondTrigger`) is server-defaulted to `FILLED` /
  `PLACE_ORDER` / `NEW` / `PLACE_ORDER` when omitted. `closePosition` on a strategy
  leg must be a JSON boolean (`"true"` as a string returns `-1102`), and may be
  combined with `reduceOnly` on the same leg (`quantity` still cannot be combined
  with `closePosition=true`). `priceProtect` is rejected on a strategy leg in any
  form (`-1102`); omit it and the read-back shows `priceProtect: false`.
  A 3-leg OTOCO and a 2-leg OTO were verified live to place WORKING (entry NEW
  with a real orderId, exits PENDING with orderId 0); cancelling the entry's
  orderId cancels the whole strategy (`strategyOpenOrder` then returns `-2013`).
- The bracket shortcut only builds fixed `TAKE_PROFIT_MARKET`/`STOP_MARKET`
  exits. A trailing exit (`TRAILING_STOP_MARKET` with `callbackRate`/`activationPrice`)
  cannot be expressed through `take_profit_price`/`stop_loss_price`; place it
  with `strategy_place` raw sub-order legs.
- `dry_run=true` on the bracket path returns the request plan and sends nothing, but
  note that `cancel_orders` and `replace_strategy_legs` with `dry_run=true` still
  perform the read query needed to resolve leg ids before showing the plan.

## Local order journal

Because the strategy-order query endpoints (`/fapi/v3/strategyOpenOrder`) require a
`strategyId` or `clientStrategyId`, the API cannot enumerate the brackets it holds.
This server therefore keeps a local append-only JSONL journal of the orders it placed:

- **Location**: `~/.config/aster-mcp/orders.jsonl` (same config directory as
  `config.json`). Override with `ASTER_MCP_JOURNAL_PATH`.
- **No secrets**: only a fixed whitelist of non-secret fields is written (symbol,
  side, order type, quantities, prices, ids, status, timestamps). Credentials and
  signatures are never written.
- **Disable it**: set `ASTER_MCP_JOURNAL_PATH` to an empty string, `off`, or `none`,
  or set `ASTER_MCP_JOURNAL_ENABLED=0`.
- **Rotation**: the file is trimmed to the newest `ASTER_MCP_JOURNAL_MAX_LINES`
  entries (default 1000).
- **Why it matters**: it is the only way to enumerate a bracket. `get_order_status`
  and `cancel_orders` resolve brackets from these journal records; an unjournaled
  bracket cannot be looked up by the API (it shows up only as `orphan_legs` when
  exit-like open orders are visible). `list_known_orders` reads the journal with no
  exchange call. Chase orders are journaled too (`kind=chase`): their
  `strategyId`/`clientStrategyId` is the only handle for inspecting them, and
  cancellation is done with `order_cancel(order_id=<leg order id>)` because
  `strategy_get`/`order_cancel` do not accept `CHASE`.

## Testnet probe: `scripts/probe_order_matrix.py`

`scripts/probe_order_matrix.py` probes the 7 behaviours the official doc does not
settle (pegPriceType with price 0, order-level stpMode, OTO trigger wiring,
closePosition+reduceOnly, cancelling a strategy leg, OCO-only, and the callbackRate
4-vs-5 boundary). Item 3 (OTO/OTOCO trigger wiring) has been run and settled:
wiring lives on every leg, both driven ids are required, `closePosition` must be a
JSON boolean, and `priceProtect` is rejected on strategy legs.

- It is **dry-run by default**: with no `--place` flag it prints the planned requests
  and makes zero HTTP calls.
- With `--place` it **refuses to run against a mainnet host** (any `asterdex.com`
  host); point it at a testnet URL such as `https://fapi.asterdex-testnet.com`.
- It needs your own configured testnet credentials (`--account-id`).
- The **OTO trigger wiring** it probes (item 3) has been run and settled: wiring
  lives on every leg, both `firstDrivenId` and `secondDrivenId` are required,
  `closePosition` must be a JSON boolean, and `priceProtect` is rejected on
  strategy legs (see the verified rule set above).

## Migrating from v0.x (HMAC)

- HMAC accounts are gone. Delete the old entry and re-add it:
  `aster-mcp config --account-id main --auth-type v3` (user / signer / private key).
- The old `client.py` (futures HMAC) and `spot_client.py` (spot HMAC) modules are deleted.
- Spot tools now work on the **same V3 account** as futures — you no longer need a second
  HMAC account for spot.
- `get_leverage_bracket` still exists (it now talks to the plural `leverageBrackets`
  endpoint).
- The spot API moved from `/api/v1/*` to `/api/v3/*`; futures are on `/fapi/v3/*`.
- New tool surface: 16 tools, including batch/chase orders, STP mode,
  hedge-mode (`position_side_dual`), `countdown_cancel_all`, strategy (bracket) orders,
  the local order journal, and extra market-data/risk tools.
- The old separate bracket tool has been folded away; `order_place` with
  `take_profit_price` / `stop_loss_price` is the single place-order tool.
- `create_spot_order` no longer defaults `time_in_force` to `GTC` — pass it explicitly for
  LIMIT orders and omit it for MARKET orders.
- `create_order` gained `close_position`, `working_type`, `price_protect`, `position_side`,
  `activation_price`, `callback_rate`, `peg_price_type`, `stp_mode`, `new_order_resp_type`,
  `take_profit_price`, `stop_loss_price`, `exit_quantity`, `security_type`,
  `client_strategy_id`, `dry_run`; `quantity` is optional (forbidden when
  `close_position=true`).

## Project structure

```
aster-mcp/
├── aster_mcp/
│   ├── __init__.py
│   ├── config.py          # Config & Fernet encryption (V3 accounts only)
│   ├── signing.py         # Shared EIP-712 signer (AsterSignTransaction)
│   ├── v3_client.py       # Aster FAPI v3 client (futures, EIP-712)
│   ├── spot_v3_client.py  # Aster Spot v3 client (EIP-712, /api/v3/*)
│   ├── order_rules.py     # Single source of truth: order type/param matrix + enums
│   ├── preflight.py       # Cached exchangeInfo filter checker (wired into create_order)
│   ├── journal.py         # Local JSONL order journal
│   ├── tools.py           # MCP tool implementations
│   ├── simple_server.py   # FastMCP server (16 tools)
│   └── cli.py
├── docs/
│   └── Aster-MCP-External-Integration.md
├── scripts/
│   └── probe_order_matrix.py  # Testnet probe for undocumented order behaviours
├── tests/
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Relation to Aster APIs

- This repo includes **Aster FAPI v3** (`v3_client.py`, futures) and **Aster Spot v3**
  (`spot_v3_client.py`, spot) clients, both using the shared EIP-712 signer
  (`signing.py`).
- **Auth**: EIP-712 key signing only — `user` (main wallet), `signer` (API wallet),
  `private_key` (signer key). Requires `eth-account` (install hint is shown if it is
  missing). Legacy HMAC API keys are not supported.
- **Endpoints**: futures on `https://fapi.asterdex.com` under `/fapi/v3/*`; spot on
  `https://sapi.asterdex.com` under `/api/v3/*`. Public market data needs no credentials.
- API docs: <https://github.com/asterdex/api-docs> (current V3 futures and spot
  references).

## Risk and compliance

- Futures trading involves risk; verify in a test environment first.
- Credentials are stored locally with encryption; do not leak or commit the key file or
  the decrypted config.
- Comply with local regulations and Aster platform terms.

## License

MIT
