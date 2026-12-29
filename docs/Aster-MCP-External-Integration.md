# Aster MCP External Integration Guide

> For third-party or internal AI clients (Cursor, Claude, LangChain, etc.) integrating with the Aster MCP service.

---
## 1. Overview

**Aster MCP** is a [Model Context Protocol](https://modelcontextprotocol.io/) server that exposes Aster **Futures** and **Spot** APIs as a set of MCP tools for AI agents to call. Clients connect to this service via an MCP client to access market data, place/cancel orders, and query positions/balances without calling Aster REST APIs directly.

- **Protocol**: MCP (implemented with FastMCP 2.x; transport options below).
- **Compatible with**: Claude, Cursor, LangChain, CrewAI, AutoGen, and other MCP-capable AI frameworks.
- **Security**: Credentials (user / signer / private key) are stored only on the machine running Aster MCP, encrypted with Fernet; communication between the MCP client and Aster MCP is local or on a controlled network.
- **Tool surface**: **16 consolidated MCP tools** (futures market data, futures account/trading, strategy/bracket orders, spot, transfers, risk, system info). Phase 2 merged the earlier 74 per-endpoint tools via discriminators; see the README rename map.
- **API reference**: <https://github.com/asterdex/api-docs> (current V3 futures and spot references).

---
## 2. Installation and Running

### 2.1 Installation

```bash
# Install from source (recommended)
pip install git+https://github.com/asterdex/aster-mcp.git

# Or clone and install locally
git clone https://github.com/asterdex/aster-mcp.git && cd aster-mcp
pip install -e .
```

### 2.2 Account Configuration

```bash
# Interactive config wizard (prompts for user, signer, private key, etc.)
aster-mcp config

# Config for a specific account ID (V3 EIP-712 is the only auth type)
aster-mcp config --account-id main --auth-type v3
```

**Auth (V3 EIP-712 only)**:
- **user**: the main account wallet address (login wallet).
- **signer**: the API wallet address.
- **private_key**: the signer's private key (used to produce the EIP-712 signature).

One account entry serves **both futures and spot** — you do not configure separate
accounts per market. Legacy HMAC API-key accounts are **no longer supported**: loading
one raises a `ValueError` instructing you to re-add it with
`aster-mcp config --account-id <id> --auth-type v3`.

Config is written to `~/.config/aster-mcp/config.json`; values are encrypted with
Fernet. Do not expose the `.key` file or the decrypted config.

### 2.3 Start the Service

```bash
# Foreground (default 127.0.0.1:9002)
aster-mcp start

# Custom port and host
aster-mcp start --port 9002 --host 0.0.0.0

# Background
aster-mcp start -d
```

Default port is **9002**. Other commands: `aster-mcp stop`, `aster-mcp status`,
`aster-mcp list`, `aster-mcp test <account_id>`. `aster-mcp test` probes both futures
and spot (public + signed) and warns if one market's permission is missing.

---
## 3. Integration with Cursor / Claude

### 3.1 Cursor

1. Ensure Aster MCP is running via `aster-mcp start` (or a method Cursor can invoke).
2. Add the Aster MCP server in Cursor’s MCP configuration (see Cursor docs for the exact path), e.g.:
   - If Cursor uses **stdio**: configure a subprocess that runs `python -m aster_mcp.simple_server` in an environment where `aster_mcp` is installed.
   - If Cursor uses **HTTP/SSE**: set the server URL to `http://127.0.0.1:9002` (requires Aster MCP to enable that transport).
3. Save and restart or refresh MCP; you can then use natural language in chat (e.g. “get Aster market”, “place an Aster order”) and the AI will call the corresponding MCP tools.

### 3.2 Claude (or other MCP clients)

- Use the official or community MCP client to connect to the local Aster MCP process (stdio or HTTP, depending on implementation).
- Tool list and parameters are returned via MCP; pass required parameters such as `account_id`, `symbol`, etc. when calling.

---
## 4. Architecture, Auth and Endpoints

### 4.1 Modules

- `aster_mcp/signing.py` — shared `EIP712Signer`. Domain: `AsterSignTransaction`,
  version `1`, chainId `1666`, zero `verifyingContract`.
- `aster_mcp/v3_client.py` — `AsterClientV3`, futures client on `/fapi/v3/*`.
- `aster_mcp/spot_v3_client.py` — `AsterSpotClientV3`, spot client on `/api/v3/*`.
- `aster_mcp/config.py` — Fernet-encrypted multi-account config (V3 only).
- `aster_mcp/tools.py`, `aster_mcp/simple_server.py`, `aster_mcp/cli.py` — tool logic,
  FastMCP registration, CLI.

The legacy `client.py` (FAPI v1 HMAC) and `spot_client.py` (spot v1 HMAC) modules were
**deleted**.

### 4.2 Endpoint families

- **Futures**: `https://fapi.asterdex.com` under `/fapi/v3/*`.
- **Spot**: `https://sapi.asterdex.com` under `/api/v3/*` (the spot v1 `/api/v1/*`
  routes are gone; V1 keys can no longer be created).
- Public market data needs no credentials.

### 4.3 Signing

Signed requests are built by `signing.py`:

1. Take the request parameters, serialize them with `urlencode` in insertion order.
2. Append `nonce`, `user`, and `signer` (futures). **Spot signs without `user`** by
   default (`include_user=False`), matching the spot doc's signing example.
3. Sign that URL-encoded string with EIP-712 (`AsterSignTransaction` / v1 / chainId 1666
   / zero verifying contract; message field `msg` = the encoded string).
4. Transmit the signed string **verbatim**, with `signature=<hex>` appended — do not
   re-encode or re-order parameters after signing.

### 4.4 Nonce rules

- Nonce is the **current timestamp in microseconds**.
- Valid only within **±60 seconds** of server time.
- Nonce state is tracked **per agent address** (not per user), keeping the most recent
  100 nonces; duplicates are rejected and too-old nonces are rejected as expired.
- Optional `nonceWindow` (integer milliseconds, valid range 1–60000) sets a deadline for
  the request (`nonce + nonceWindow`); it is part of the signed parameter string and
  applies to sequencer-submitted requests (orders, transfers), not read-only endpoints.
  Failure returns `{"code": -4227, "msg": "Request was not processed within the nonceWindow"}`.

---
## 5. Tool List and Parameter Summary

The following is the current tool set (16 tools); the authoritative list is from
`server_info` (kind=INFO) or MCP `tools/list`.

> **Phase 2 consolidation:** the old per-endpoint tool names were merged into 16
tools with discriminators. Examples: `create_order` -> `order_place`; `cancel_order` /
`cancel_orders` / `cancel_all_orders` / `cancel_batch_orders` / `cancel_spot_*` ->
`order_cancel` (`scope`, `market`); `get_order` / `get_open_order` / `get_spot_*_order`
-> `order_get` (`market`, `open`); `get_open_orders` / `get_all_orders` /
`get_spot_*_orders` / `list_known_orders` / `get_*_trades` -> `order_list` (`filter`,
`market`); market tools -> `market_data` (`kind`, `market`); account reads ->
`account_get` (`view`, `market`); account settings/transfers -> `account_set`
(`setting`); `ping` / `get_server_info` -> `server_info` (`kind`). The full old -> new
table lives in the README rename map. The tables below list the pre-Phase-2 names and
their parameters.

### 5.1 Futures – Market Data (no account_id)

| Tool            | Description              | Main parameters                          |
|-----------------|--------------------------|------------------------------------------|
| get_ticker      | 24h ticker / last price  | symbol (e.g. BTCUSDT)                    |
| get_order_book  | Order book               | symbol, limit (optional)                  |
| get_klines      | Candlestick data         | symbol, interval, limit (opt), since (opt)|
| get_premium_index | Mark/index price, last funding rate, next funding time | symbol (optional) |
| get_funding_rate_history | Historical funding rate | symbol (optional), start_time/end_time (opt), limit (opt) |
| get_funding_info| Funding rate config      | symbol (optional)                        |
| get_exchange_info| Exchange / contract info | none or symbol (optional)                 |
| get_book_ticker | Best bid/ask             | symbol (optional)                        |
| get_remaining_openable_notional | Remaining openable notional at a leverage | symbol, leverage |
| ping            | Connectivity check       | none                                     |

### 5.2 Futures – Account and Positions (account_id required)

| Tool            | Description        | Main parameters     |
|-----------------|--------------------|---------------------|
| get_balance     | Account balance    | account_id          |
| get_positions   | Position risk      | account_id, symbol (opt) |
| get_account_info| Account info       | account_id          |
| get_account_v4  | Account info V4    | account_id          |
| get_income      | Income / PnL flow  | account_id, symbol (opt), income_type (opt), limit, start_time/end_time (opt) |
| get_commission_rate | Futures commission rate | account_id, symbol |
| get_leverage_bracket | Leverage bracket (plural `leverageBrackets` endpoint) | account_id, symbol (optional) |

### 5.3 Futures – Order Settings (account_id required)

| Tool                    | Description                     | Main parameters |
|-------------------------|---------------------------------|-----------------|
| get_position_side_dual  | Query hedge mode (dual side)    | account_id |
| set_position_side_dual  | Enable/disable hedge mode       | account_id, dual_side_position |
| set_stp_mode            | Set self-trade prevention mode  | account_id, stp_mode, symbol (opt) |
| get_stp_mode            | Query self-trade prevention mode| account_id |

### 5.4 Futures – Orders, Journal and Trades (account_id required)

| Tool             | Description           | Main parameters |
|------------------|-----------------------|-----------------|
| create_order     | Single place-order tool: plain order, or entry + TP/SL bracket | account_id, symbol, side, order_type, quantity (opt), price (opt), stop_price (opt), time_in_force, reduce_only, close_position, working_type, price_protect, position_side, activation_price, callback_rate, new_client_order_id, peg_price_type, stp_mode, new_order_resp_type, take_profit_price, stop_loss_price, exit_quantity, security_type, client_strategy_id, dry_run |
| cancel_order     | Cancel order          | account_id, symbol, order_id (or orig_client_order_id) |
| cancel_all_orders| Cancel all open orders for a symbol | account_id, symbol |
| cancel_orders    | Cancel one order, one strategy bracket (all legs, per-leg results) or all orders on a symbol; `dry_run` supported | account_id, symbol, plus exactly one of order_id, client_order_id, strategy_id, client_strategy_id, cancel_all=true; strategy_type (opt), dry_run |
| get_order        | Get single order      | account_id, symbol, order_id (or orig_client_order_id) |
| get_open_order   | Get single open order | account_id, symbol, order_id (or orig_client_order_id) |
| get_open_orders  | Open orders           | account_id, symbol (optional) |
| get_order_status | Composite read-only view: open orders, journal, live bracket legs, coverage | account_id, symbol |
| list_known_orders| Read the local order journal (no API call) | account_id, symbol (optional), limit (opt) |
| get_all_orders   | Order history         | account_id, symbol, limit (opt) |
| get_my_trades    | Trade history         | account_id, symbol, limit (opt), start_time/end_time (opt) |
| countdown_cancel_all | Auto-cancel all open orders after N ms | account_id, symbol, countdown_time |
| place_batch_orders  | Place multiple orders | account_id, orders (list of order dicts) |
| modify_batch_orders | Modify multiple orders | account_id, orders (list of order dicts) |
| cancel_batch_orders | Cancel multiple orders | account_id, symbol, order_id_list / orig_client_order_id_list |
| modify_order     | Amend an open LIMIT order's price/quantity | account_id, symbol, quantity, price, order_id or orig_client_order_id, side (opt) |
| place_chase_order   | Place a chase order   | account_id, symbol, side, quantity, quantity_unit, position_side, reduce_only, chase_offset, max_chase_offset, ... |
| update_chase_order  | Update/query a chase order | account_id, symbol, strategy_id / client_strategy_id, quantity, ..., query |

### 5.5 Futures – Strategy (Bracket) Orders (account_id required)

| Tool                     | Description              | Main parameters |
|--------------------------|--------------------------|-----------------|
| place_strategy_order     | Place a raw OTO/OCO/OTOCO bracket from caller-supplied legs | account_id, strategy_type, sub_orders, client_strategy_id (opt) |
| update_strategy_order    | Update sub-orders of an existing strategy order in place | account_id, strategy_id, strategy_type, sub_orders |
| replace_strategy_legs    | Change the trigger price of an existing TP or SL exit leg | account_id, symbol, new_price, strategy_id or client_strategy_id, strategy_sub_id or role, strategy_type (opt), dry_run |
| get_strategy_open_order  | Query one open strategy order (needs strategy id) | account_id, strategy_type, strategy_id or client_strategy_id |
| get_strategy_history_order | Query historical strategy orders (90-day max lookback) | account_id, strategy_type, strategy_id or client_strategy_id, start_time/end_time (opt), limit (opt) |

### 5.6 Futures – Leverage, Margin, Risk and Transfers (account_id required)

| Tool                 | Description           | Main parameters |
|----------------------|-----------------------|-----------------|
| set_leverage         | Set leverage          | account_id, symbol, leverage |
| set_margin_mode      | Set margin mode       | account_id, symbol, margin_mode (ISOLATED/CROSSED) |
| modify_position_margin | Add/reduce isolated position margin | account_id, symbol, amount, type (1 add, 2 reduce), position_side (opt), client_tran_id (opt) |
| get_position_margin_history | Isolated margin modification history | account_id, symbol, type (opt), start_time/end_time (opt), limit (opt) |
| get_adl_quantile     | Auto-deleveraging quantile per position | account_id, symbol (opt) |
| get_force_orders     | Liquidation / ADL orders | account_id, symbol (opt), auto_close_type (opt), start_time/end_time (opt), limit (opt) |
| noop                 | Invalidate a queued request carrying a nonce | account_id, nonce (opt) |
| get_multi_assets_mode| Query Multi-Assets Mode | account_id |
| set_multi_assets_mode| Set Multi-Assets Mode account-wide | account_id, enabled |
| asset_exchange       | Trigger auto asset exchange (Multi-Assets Mode only) | account_id |
| transfer_funds       | Transfer to/from futures | account_id, asset, amount, transfer_type (1: spot→futures, 2: futures→spot) |

### 5.7 Spot – Market Data (no account_id)

| Tool                   | Description        | Main parameters                |
|------------------------|--------------------|--------------------------------|
| get_spot_ticker        | Spot 24h ticker     | symbol                         |
| get_spot_price         | Spot last price     | symbol (optional)              |
| get_spot_order_book    | Spot order book     | symbol, limit (optional)       |
| get_spot_klines        | Spot candlesticks  | symbol, interval, limit (opt), since (opt) |
| get_spot_exchange_info | Spot trading rules | symbol (optional)              |
| get_spot_trades        | Recent market trades | symbol, limit (opt)           |
| get_spot_book_ticker   | Best bid/ask       | symbol (optional)              |

### 5.8 Spot – Account, Orders and Transfers (account_id required)

| Tool                      | Description              | Main parameters |
|---------------------------|--------------------------|-----------------|
| get_spot_account          | Spot account info        | account_id      |
| create_spot_order         | Place spot order         | account_id, symbol, side, order_type, quantity or quote_order_qty, price, stop_price, time_in_force (opt, no default), new_client_order_id, self_trading_protection_mode |
| cancel_spot_order         | Cancel spot order        | account_id, symbol, order_id (or orig_client_order_id) |
| cancel_spot_all_orders    | Cancel all spot orders for symbol | account_id, symbol |
| get_spot_order            | Get single spot order    | account_id, symbol, order_id (or orig_client_order_id) |
| get_spot_open_order       | Query a single open spot order | account_id, symbol, order_id (or orig_client_order_id) |
| get_spot_open_orders      | Spot open orders         | account_id, symbol (optional) |
| get_spot_all_orders       | Spot order history       | account_id, symbol, limit, etc. |
| get_spot_my_trades        | Spot trade history       | account_id, symbol (opt), limit, etc. |
| get_spot_transaction_history | Spot transaction history | account_id, asset (opt), type (opt), etc. |
| get_spot_commission_rate  | Spot symbol commission   | account_id, symbol |
| transfer_spot_futures     | Spot ↔ futures transfer  | account_id, asset, amount, kind_type (SPOT_FUTURE/FUTURE_SPOT), client_tran_id (opt) |

### 5.9 System

| Tool            | Description                                      | Main parameters |
|-----------------|--------------------------------------------------|-----------------|
| get_server_info | MCP server info, configured accounts, tool count, supported markets | none |

- **account_id**: The identifier set in `aster-mcp config`. One V3 account maps to a
  user/signer pair and serves **both** futures and spot.
- **symbol**: Aster uses no-slash format (e.g. BTCUSDT). Some tools accept BTC/USDT; the server normalizes internally.

### 5.10 Order options, TP/SL, journal and probe

`create_order` is the single place-order tool. Without `take_profit_price` /
`stop_loss_price` it posts one `POST /fapi/v3/order` (weight 0 in the dry-run plan).
With exactly one, it routes to `POST /fapi/v3/placeStrategyOrder` (weight 50) as an
`OTO` (2 legs: entry + exit). With both, it places an `OTOCO` (3 legs: entry, TP
exit, SL exit), where the two exits cancel each other. Exit legs are
`TAKE_PROFIT_MARKET` / `STOP_MARKET` on the opposite side of the entry, with
`closePosition=true` (whole-position exit) unless `exit_quantity` is given, in which
case they carry `quantity` + `reduceOnly=true`. All 7 futures order types are accepted
as the entry. `security_type` applies only to the strategy legs; the plain `/order`
endpoint has no `securityType` parameter. `dry_run=true` returns the request plan and
sends nothing.

Futures order types (7) and their required parameters beyond `symbol`/`side`/`type`:

| Type | Mandatory | Other allowed (beyond the common set) |
|---|---|---|
| `LIMIT` | `timeInForce`, `quantity`, `price` | `pegPriceType` |
| `MARKET` | `quantity` | — |
| `STOP` | `quantity`, `price`, `stopPrice` | `timeInForce`, `pegPriceType`, `workingType`, `priceProtect` |
| `TAKE_PROFIT` | `quantity`, `price`, `stopPrice` | `timeInForce`, `pegPriceType`, `workingType`, `priceProtect` |
| `STOP_MARKET` | `stopPrice` (and `quantity` unless `closePosition=true`) | `quantity`, `closePosition`, `timeInForce`, `workingType`, `priceProtect` |
| `TAKE_PROFIT_MARKET` | `stopPrice` (and `quantity` unless `closePosition=true`) | `quantity`, `closePosition`, `timeInForce`, `workingType`, `priceProtect` |
| `TRAILING_STOP_MARKET` | `callbackRate` | `activationPrice`, `quantity`, `timeInForce`, `workingType`, `priceProtect` |

Common set: `symbol`, `side`, `type`, `positionSide`, `newClientOrderId`,
`newOrderRespType`, `stpMode`, `reduceOnly`.

Enums and bounds (defined in `aster_mcp/order_rules.py`, the source of truth):

- `timeInForce`: `GTC`, `IOC`, `GTX`, `HIDDEN` (strategy legs: `GTC`, `GTX`, `HIDDEN`).
- `workingType`: `MARK_PRICE`, `CONTRACT_PRICE`.
- `stpMode`: `EXPIRE_TAKER`, `EXPIRE_MAKER`, `EXPIRE_BOTH`.
- `pegPriceType`: order-level `COUNTERPARTY_1`/`QUEUE_1`; strategy-leg
  `COUNTERPARTY_1/3/5/10/20` and `QUEUE_1/3/5/10/20` (10 values).
- `newOrderRespType`: `ACK`, `RESULT`.
- `securityType`: `USDT_FUTURES`, `COIN_FUTURES`, `OPTIONS`.
- `strategyType`: `OTO` (2 legs), `OCO` (2 legs), `OTOCO` (3 legs); `strategySubId`
  must be sequential from `"1"`.
- `callbackRate`: min 0.1, max 5 on `/order`, but max 4 in `/batchOrders`.
- Doc-vs-live filter drift: live BTCUSDT `MIN_NOTIONAL` is 5 and
  `MAX_NUM_ALGO_ORDERS` is 10. `aster_mcp/preflight.py` is a cached
  `exchangeInfo` filter checker (returns violations with legal suggestions, never
  rounds). `create_order` runs it automatically by default (`preflight=true`)
  before signing; it is cache-backed per symbol, is skipped with a warning if
  `exchangeInfo` cannot be fetched (and the order proceeds), and can be disabled
  with `preflight=false`.

Settled/verified points from live testing:

- Strategy-leg wiring: every leg (`subOrderList`) must carry both `firstDrivenId`
  and `secondDrivenId`, each equal to one of the strategy's `strategySubId` values;
  missing either returns `-1102` (the MCP bracket builder fills these automatically).
  The On/Trigger half (`firstDrivenOn`, `firstTrigger`, `secondDrivenOn`,
  `secondTrigger`) is server-defaulted to `FILLED` / `PLACE_ORDER` / `NEW` /
  `PLACE_ORDER` when omitted. `closePosition` on a strategy leg must be a JSON
  boolean (`"true"` as a string returns `-1102`) and may be combined with
  `reduceOnly` on the same leg (`quantity` still cannot be combined with
  `closePosition=true`). `priceProtect` is rejected on a strategy leg in any form
  (`-1102`); omit it and the read-back shows `priceProtect: false`.
  A 3-leg OTOCO and a 2-leg OTO were verified live to place WORKING (entry NEW
  with a real orderId, exits PENDING with orderId 0); cancelling the entry's
  orderId cancels the whole strategy (`strategyOpenOrder` then returns `-2013`).
- `scripts/probe_order_matrix.py` item 3 (the OTO/OTOCO trigger wiring) has been
  run and settled as above.
- Wrong-side TP/SL prices, `exit_quantity` with `close_position=true`, and
  `exit_quantity` without TP/SL are all rejected client-side; nothing is clamped.
- `dry_run` on the bracket-cancel and leg-replace paths still performs the read query
  to resolve leg ids before returning the plan.

Local order journal:

- Stored at `~/.config/aster-mcp/orders.jsonl` (override with
  `ASTER_MCP_JOURNAL_PATH`; set it to empty/`off`/`none` or set
  `ASTER_MCP_JOURNAL_ENABLED=0` to disable; trimmed to the newest
  `ASTER_MCP_JOURNAL_MAX_LINES`, default 1000).
- Holds only a whitelist of non-secret order metadata — never credentials or
  signatures.
- Because `/fapi/v3/strategyOpenOrder` requires a strategy id, the journal is the only
  way to enumerate a bracket; `get_order_status` and `cancel_orders` resolve brackets
  from it.

Testnet probe `scripts/probe_order_matrix.py`:

- Probes the 7 behaviours the official doc does not settle.
- Dry-run by default (no `--place` flag → prints planned requests, zero HTTP).
- Refuses `--place` against any mainnet `asterdex.com` host; use a testnet base URL.
- Its item 3 (OTO/OTOCO trigger wiring) has been run and settled: wiring lives on
  every leg, both driven ids are required, `closePosition` must be a JSON boolean,
  and `priceProtect` is rejected on strategy legs.

Agent playbook:

```python
# Open a position with TP and SL in one call (OTOCO, weight 50):
create_order(account_id="main", symbol="BTCUSDT", side="BUY",
             order_type="LIMIT", quantity=0.01, price=60000,
             time_in_force="GTC", take_profit_price=65000,
             stop_loss_price=58000, working_type="MARK_PRICE")

# Check what is open / bracket coverage on the symbol:
get_order_status(account_id="main", symbol="BTCUSDT")

# Cancel a whole bracket (resolves leg ids from the journal):
cancel_orders(account_id="main", symbol="BTCUSDT", strategy_id=12345, dry_run=True)
```

---
## 6. LangChain / LangGraph Integration

To use Aster MCP tools in LangChain/LangGraph, load tools via an MCP adapter and attach them to your agent, for example:

```python
# Example: load tools via MCP adapter (package names may vary)
from mcp_langchain import MCPToolkit  # or langchain_community, etc.

toolkit = MCPToolkit(
    server_command="python",
    server_args=["-m", "aster_mcp.simple_server"],
    server_env={}
)
aster_tools = toolkit.get_tools()

# Add aster_tools to the agent's tools list
# llm_with_tools = llm.bind_tools(aster_tools)
```

Ensure the current Python environment has `aster-mcp` installed and at least one account configured with `aster-mcp config`.

---
## 7. Errors and Rate Limits

- **Auth failure**: Check that account_id is configured, user/signer/private_key are correct, and read/trade permissions are enabled. If the error mentions the obsolete HMAC format, re-add the account with `--auth-type v3`.
- **Nonce errors**: Check system clock (nonce valid ±60s); duplicates are rejected per agent address.
- **Network/timeout**: Check connectivity to `fapi.asterdex.com` and `sapi.asterdex.com`; use `ping`, `aster-mcp test`, or `get_server_info` to verify.
- **Business errors**: For place/cancel order, change leverage, etc., 4xx/5xx or business error codes are returned by MCP to the caller; handle via the message or user flow.
- **TP/SL**: See §5.10 — use `create_order` with `take_profit_price`/`stop_loss_price` (OTO/OTOCO bracket), or separate conditional orders.
- **Rate limits**: Follow Aster’s official API limits; MCP does not add extra throttling; control call frequency on the agent side.

---
## 8. Version and Support

- **Current version**: See `aster-mcp --version` or `get_server_info` response.
- **Protocol**: MCP follows [modelcontextprotocol.io](https://modelcontextprotocol.io/); the server follows FastMCP 2.x and community updates as the protocol evolves.
- **Feedback**: Via the project repository Issues or internal channels.

---
## 9. References

- This repo’s README.md (installation and quick start)
- Aster API docs: <https://github.com/asterdex/api-docs>
- Aster Futures API: `https://fapi.asterdex.com` — `/fapi/v3/*`
- Aster Spot API: `https://sapi.asterdex.com` — `/api/v3/*`
