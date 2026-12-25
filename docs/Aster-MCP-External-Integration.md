# Aster MCP External Integration Guide

> For third-party or internal AI clients (Cursor, Claude, LangChain, etc.) integrating with the Aster MCP service.

---
## 1. Overview

**Aster MCP** is a [Model Context Protocol](https://modelcontextprotocol.io/) server that exposes Aster **Futures** and **Spot** APIs as a set of MCP tools for AI agents to call. Clients connect to this service via an MCP client to access market data, place/cancel orders, and query positions/balances without calling Aster REST APIs directly.

- **Protocol**: MCP (implemented with FastMCP 2.x; transport options below).
- **Compatible with**: Claude, Cursor, LangChain, CrewAI, AutoGen, and other MCP-capable AI frameworks.
- **Security**: Credentials (user / signer / private key) are stored only on the machine running Aster MCP, encrypted with Fernet; communication between the MCP client and Aster MCP is local or on a controlled network.
- **Tool surface**: **56 MCP tools** (futures market data, futures account/trading, spot, transfers, system info).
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

The following is the current tool set (56 tools); the authoritative list is from
`get_server_info` or MCP `tools/list`.

### 5.1 Futures – Market Data (no account_id)

| Tool            | Description              | Main parameters                          |
|-----------------|--------------------------|------------------------------------------|
| get_ticker      | 24h ticker / last price  | symbol (e.g. BTCUSDT)                    |
| get_order_book  | Order book               | symbol, limit (optional)                  |
| get_klines      | Candlestick data         | symbol, interval, limit (opt), since (opt)|
| get_funding_rate| Funding rate / mark price | symbol (optional)                        |
| get_funding_info| Funding rate config      | symbol (optional)                        |
| get_exchange_info| Exchange / contract info | none or symbol (optional)                 |
| get_book_ticker | Best bid/ask             | symbol (optional)                        |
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

### 5.4 Futures – Orders and Trades (account_id required)

| Tool             | Description           | Main parameters |
|------------------|-----------------------|-----------------|
| create_order     | Place order           | account_id, symbol, side, order_type, quantity (opt; forbidden with close_position), price (opt), stop_price (opt), time_in_force, reduce_only, close_position, working_type, price_protect, position_side, activation_price, callback_rate |
| cancel_order     | Cancel order          | account_id, symbol, order_id (or orig_client_order_id) |
| cancel_all_orders| Cancel all open orders for a symbol | account_id, symbol |
| get_order        | Get single order      | account_id, symbol, order_id (or orig_client_order_id) |
| get_open_order   | Get single open order | account_id, symbol, order_id (or orig_client_order_id) |
| get_open_orders  | Open orders           | account_id, symbol (optional) |
| get_all_orders   | Order history         | account_id, symbol, limit (opt) |
| get_my_trades    | Trade history         | account_id, symbol, limit (opt), start_time/end_time (opt) |
| countdown_cancel_all | Auto-cancel all open orders after N ms | account_id, symbol, countdown_time |
| place_batch_orders  | Place multiple orders | account_id, orders (list of order dicts) |
| modify_batch_orders | Modify multiple orders | account_id, orders (list of order dicts) |
| cancel_batch_orders | Cancel multiple orders | account_id, symbol, order_id_list / orig_client_order_id_list |
| place_chase_order   | Place a chase order   | account_id, symbol, side, quantity, quantity_unit, position_side, reduce_only, chase_offset, max_chase_offset, ... |
| update_chase_order  | Update/query a chase order | account_id, symbol, strategy_id / client_strategy_id, quantity, ..., query |

### 5.5 Futures – Leverage, Margin and Transfers (account_id required)

| Tool                 | Description           | Main parameters |
|----------------------|-----------------------|-----------------|
| set_leverage         | Set leverage          | account_id, symbol, leverage |
| set_margin_mode      | Set margin mode       | account_id, symbol, margin_mode (ISOLATED/CROSSED) |
| transfer_funds       | Transfer to/from futures | account_id, asset, amount, transfer_type (1: spot→futures, 2: futures→spot) |

### 5.6 Spot – Market Data (no account_id)

| Tool                   | Description        | Main parameters                |
|------------------------|--------------------|--------------------------------|
| get_spot_ticker        | Spot 24h ticker     | symbol                         |
| get_spot_price         | Spot last price     | symbol (optional)              |
| get_spot_order_book    | Spot order book     | symbol, limit (optional)       |
| get_spot_klines        | Spot candlesticks  | symbol, interval, limit (opt), since (opt) |
| get_spot_exchange_info | Spot trading rules | symbol (optional)              |
| get_spot_trades        | Recent market trades | symbol, limit (opt)           |
| get_spot_book_ticker   | Best bid/ask       | symbol (optional)              |

### 5.7 Spot – Account, Orders and Transfers (account_id required)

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

### 5.8 System

| Tool            | Description                                      | Main parameters |
|-----------------|--------------------------------------------------|-----------------|
| get_server_info | MCP server info, configured accounts, tool count, supported markets | none |

- **account_id**: The identifier set in `aster-mcp config`. One V3 account maps to a
  user/signer pair and serves **both** futures and spot.
- **symbol**: Aster uses no-slash format (e.g. BTCUSDT). Some tools accept BTC/USDT; the server normalizes internally.

### 5.9 TP/SL limitation

Take-profit / stop-loss **cannot be attached to an entry order through the REST API**.
The web UI's TP/SL tick-box is a front-end feature that stores the bracket server-side
(e.g. client order id prefix `web_st_...`); `POST /fapi/v3/order` has no tp/sl/bracket/OCO
field, and a `reduceOnly`/`closePosition` exit order requires an existing position.

Recommended two-step workflow via MCP:

1. Place the entry with `create_order`.
2. Once the position exists, place a separate `close_position=true`
   `STOP_MARKET` / `TAKE_PROFIT_MARKET` exit order (`quantity` must be omitted), using
   `working_type="MARK_PRICE"` to avoid single-print wick triggers.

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
- **TP/SL**: See §5.9 — attach exits as separate `close_position=true` orders after the position exists.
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
