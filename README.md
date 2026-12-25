# Aster MCP Server

[![GitHub](https://img.shields.io/badge/GitHub-asterdex%2Faster--mcp-blue)](https://github.com/asterdex/aster-mcp)

An [Model Context Protocol](https://modelcontextprotocol.io/) server for **Aster Futures and Spot** APIs, enabling AI agents (e.g. Cursor, Claude, LangChain) to securely query market data, place orders, and check positions and accounts.

## Features

- **Config & security**: Multi-account, local Fernet-encrypted credential storage (`~/.config/aster-mcp/`)
- **Auth**: **EIP-712 key signing only** (user / signer / private key). One V3 account serves **both futures and spot**
- **MCP tools**: **56 tools**, covering futures market data, futures account/trading, spot, transfers, and system info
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

## Tool list (56 tools)

The authoritative list is returned by the MCP `tools/list` call or `get_server_info`.

### Futures — market data (no `account_id`)

`ping`, `get_ticker`, `get_order_book`, `get_klines`, `get_funding_rate`,
`get_funding_info`, `get_exchange_info`, `get_book_ticker`

### Futures — account & positions (`account_id`)

`get_balance`, `get_positions`, `get_account_info`, `get_account_v4`, `get_income`,
`get_commission_rate`, `get_leverage_bracket`

> `get_leverage_bracket` still exists; it calls the plural `GET /fapi/v3/leverageBrackets`
> endpoint (the singular path is deprecated but still works server-side).

### Futures — order settings (`account_id`)

`get_position_side_dual`, `set_position_side_dual`, `set_stp_mode`, `get_stp_mode`

### Futures — orders, batch & chase (`account_id`)

`create_order`, `cancel_order`, `cancel_all_orders`, `get_order`, `get_open_order`,
`get_open_orders`, `get_all_orders`, `get_my_trades`, `countdown_cancel_all`,
`place_batch_orders`, `modify_batch_orders`, `cancel_batch_orders`,
`place_chase_order`, `update_chase_order`

`create_order` parameters: `account_id`, `symbol`, `side`, `order_type`, `quantity`
(optional — forbidden with `close_position=true`), `price`, `stop_price`,
`time_in_force`, `reduce_only`, `close_position`, `working_type`, `price_protect`,
`position_side`, `activation_price`, `callback_rate`.

### Futures — leverage & margin (`account_id`)

`set_leverage`, `set_margin_mode`

### Transfers (`account_id`)

`transfer_funds` (futures-side transfer, `transfer_type`: 1 = spot→futures, 2 = futures→spot),
`transfer_spot_futures` (spot-side transfer, `kind_type`: `SPOT_FUTURE` / `FUTURE_SPOT`)

### Spot — market data (no `account_id`)

`get_spot_ticker`, `get_spot_price`, `get_spot_order_book`, `get_spot_klines`,
`get_spot_exchange_info`, `get_spot_trades`, `get_spot_book_ticker`

### Spot — account & orders (`account_id`)

`get_spot_account`, `create_spot_order`, `cancel_spot_order`, `cancel_spot_all_orders`,
`get_spot_order`, `get_spot_open_order`, `get_spot_open_orders`, `get_spot_all_orders`,
`get_spot_my_trades`, `get_spot_transaction_history`, `get_spot_commission_rate`

`create_spot_order` parameters: `account_id`, `symbol`, `side`, `order_type`,
`quantity`, `quote_order_qty`, `price`, `stop_price`, `time_in_force` (no default —
only sent when provided; LIMIT requires it, MARKET must omit it),
`new_client_order_id`, `self_trading_protection_mode`.

### System (no `account_id`)

`get_server_info`

Full parameters and integration details: [Aster-MCP External Integration Guide](docs/Aster-MCP-External-Integration.md).

## Take-profit / stop-loss (TP/SL) limitation — read this first

**TP/SL cannot be attached to an entry order through the REST API.** The Aster web UI's
TP/SL tick-box is a front-end feature: it stores the bracket server-side (for example a
client order id prefixed `web_st_...`). The `POST /fapi/v3/order` parameter table has no
`tp` / `sl` / bracket / OCO field, and a `reduceOnly` / `closePosition` exit order needs an
existing position to act on. Sending TP/SL fields on the entry order does nothing.

Via MCP, use a **two-step workflow**:

1. Place the entry order with `create_order` (e.g. `MARKET` or `LIMIT`).
2. Once the position exists (entry filled), place a **separate** exit order with
   `close_position=true`, `order_type` = `STOP_MARKET` (stop-loss) or
   `TAKE_PROFIT_MARKET` (take-profit). `close_position=true` forbids `quantity`, so pass
   `stop_price` only. Set `working_type="MARK_PRICE"` to avoid getting wicked out by a
   single-print wick on `CONTRACT_PRICE`.

Example (long BTCUSDT entry, then a stop-loss):

```python
# Step 1 — entry
create_order(account_id="main", symbol="BTCUSDT", side="BUY",
             order_type="MARKET", quantity=0.01)

# Step 2 — stop-loss exit, only after the position exists
create_order(account_id="main", symbol="BTCUSDT", side="SELL",
             order_type="STOP_MARKET", stop_price=58000,
             close_position=True, working_type="MARK_PRICE")

# Take-profit would be an analogous TAKE_PROFIT_MARKET + close_position=True order.
```

If you need both a TP and an SL, place two separate `close_position=true` orders; the
first one to trigger closes the position and the other becomes a no-op/expires.

## Migrating from v0.x (HMAC)

- HMAC accounts are gone. Delete the old entry and re-add it:
  `aster-mcp config --account-id main --auth-type v3` (user / signer / private key).
- The old `client.py` (futures HMAC) and `spot_client.py` (spot HMAC) modules are deleted.
- Spot tools now work on the **same V3 account** as futures — you no longer need a second
  HMAC account for spot.
- `get_leverage_bracket` still exists (it now talks to the plural `leverageBrackets`
  endpoint).
- The spot API moved from `/api/v1/*` to `/api/v3/*`; futures are on `/fapi/v3/*`.
- New tool surface: 56 tools (was 41), including batch orders, chase orders, STP mode,
  hedge-mode (`position_side_dual`), `countdown_cancel_all`, and extra market-data tools.
- `create_spot_order` no longer defaults `time_in_force` to `GTC` — pass it explicitly for
  LIMIT orders and omit it for MARKET orders.
- `create_order` gained `close_position`, `working_type`, `price_protect`, `position_side`,
  `activation_price`, `callback_rate`; `quantity` is now optional (forbidden when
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
│   ├── tools.py           # MCP tool implementations
│   ├── simple_server.py   # FastMCP server (56 tools)
│   └── cli.py
├── docs/
│   └── Aster-MCP-External-Integration.md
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
