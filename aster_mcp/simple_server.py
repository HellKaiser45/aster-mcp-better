"""
Simplified Aster MCP server (Phase 2: consolidated tool surface).

Registers the 16 consolidated tools via FastMCP; all tool parameters are
declared explicitly (no **kwargs). Discriminator validation lives in
``tool_rules.py`` and raises ``ToolSpecError`` naming the param, the allowed
set and a hint before any implementation call.
"""

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastmcp import FastMCP
from fastmcp.resources import Resource
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__
from .config import ConfigManager
from .surface import (
    CORE_TOOLS,
    DEFAULT_PROFILE,
    PROFILES,
    RESOURCE_SPECS,
    SERVER_INSTRUCTIONS,
    TOOL_META,
)
from .order_rules import (
    DRIVEN_ON,
    FUTURES_ORDER_TYPES,
    NEW_ORDER_RESP_TYPE,
    PEG_PRICE_TYPE,
    PEG_PRICE_TYPE_STRATEGY,
    POSITION_SIDE,
    SECURITY_TYPE,
    SIDES,
    SPOT_ORDER_TYPES,
    SPOT_TIME_IN_FORCE,
    STP_MODE,
    STRATEGY_TIME_IN_FORCE,
    STRATEGY_TYPE,
    TIME_IN_FORCE,
    TRIGGER,
    WORKING_TYPE,
)
from .tool_rules import (
    ToolSpecError,
    choice,
    forbid_all,
    require,
    require_one_of,
    require_params,
)
from .tools import AsterMCPTools

logger = logging.getLogger(__name__)

Side = Literal[SIDES]
FuturesOrderType = Literal[FUTURES_ORDER_TYPES]
SpotOrderType = Literal[SPOT_ORDER_TYPES]
TimeInForce = Literal[TIME_IN_FORCE]
SpotTimeInForce = Literal[SPOT_TIME_IN_FORCE]
StrategyTimeInForce = Literal[STRATEGY_TIME_IN_FORCE]
WorkingType = Literal[WORKING_TYPE]
PositionSide = Literal[POSITION_SIDE]
StpMode = Literal[STP_MODE]
PegPriceType = Literal[PEG_PRICE_TYPE]
NewOrderRespType = Literal[NEW_ORDER_RESP_TYPE]
StrategyType = Literal[STRATEGY_TYPE]
ChaseQuantityUnit = Literal["BASE", "QUOTE"]
ChaseOffsetType = Literal["ABSOLUTE"]
MaxChaseOffsetType = Literal["ABSOLUTE", "PERCENTAGE"]

_STRATEGY_SUB_ORDERS_DESCRIPTION = (
    "snake/camel; strategySubId auto 1..N; securityType default USDT_FUTURES; "
    "OTO/OCO=2, OTOCO=3; symbol,side,type needed; "
    "firstDrivenId/secondDrivenId auto; dicts. "
    + "/".join(FUTURES_ORDER_TYPES)
    + ";securityType " + "/".join(SECURITY_TYPE)
    + ";pegPriceType " + "/".join(PEG_PRICE_TYPE_STRATEGY)
    + ";" + "/".join(STRATEGY_TIME_IN_FORCE)
    + ";" + "/".join(DRIVEN_ON)
    + ";" + "/".join(TRIGGER)
    + ". STOP_MARKET/TAKE_PROFIT_MARKET leg w/ quantity: reduceOnly=true, "
    "else closePosition=true w/o quantity. "
    "Legs: leg fields only (no stpMode/newOrderRespType/priceProtect); "
    "clientOrderId not newClientOrderId. aster://ref/orders"
)

_MARKET_FUTURES = ("FUTURES", "SPOT")
_CANCEL_SCOPES_FUTURES = ("ID", "CLIENT_ID", "LIST", "SYMBOL_ALL", "ALL", "STRATEGY")
_CANCEL_SCOPES_SPOT = ("ID", "CLIENT_ID", "SYMBOL_ALL")
_LIST_FILTERS = ("OPEN", "ALL", "KNOWN", "MY_TRADES")
_MARKETDATA_FUTURES = (
    "TICKER", "BOOK", "BOOK_TICKER", "KLINES", "FUNDING",
    "FUNDING_INFO", "PREMIUM", "EXCHANGE_INFO", "OPENABLE_NOTIONAL",
)
_MARKETDATA_SPOT = (
    "TICKER", "PRICE", "BOOK", "BOOK_TICKER", "KLINES",
    "EXCHANGE_INFO", "TRADES",
)
_ACCOUNT_VIEWS_FUTURES = (
    "POSITIONS", "BALANCE", "ACCOUNT", "ACCOUNT_V4", "INCOME", "FEES",
    "LEVERAGE_BRACKET", "ADL", "MARGIN_HISTORY", "MULTI_ASSETS_MODE",
    "FORCE_ORDERS", "STP_MODE", "POSITION_SIDE_DUAL",
)
_ACCOUNT_VIEWS_SPOT = ("ACCOUNT", "FEES", "TRANSACTIONS")
_ACCOUNT_SETTINGS = (
    "SET_LEVERAGE", "SET_MARGIN_MODE", "SET_POSITION_SIDE_DUAL",
    "GET_POSITION_SIDE_DUAL", "SET_MULTI_ASSETS_MODE", "SET_STP_MODE",
    "GET_STP_MODE", "MODIFY_POSITION_MARGIN", "ASSET_EXCHANGE",
    "TRANSFER_FUTURES", "TRANSFER_SPOT",
)


def _count_registered_tools(mcp: FastMCP) -> int:
    """Number of tools registered on the FastMCP instance (same set as tools/list)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return len(asyncio.run(mcp.list_tools()))
    with ThreadPoolExecutor(max_workers=1) as pool:
        return len(pool.submit(lambda: asyncio.run(mcp.list_tools())).result())


class SimpleAsterMCPServer:
    """Simplified Aster MCP server (16 consolidated tools)."""

    def __init__(
        self,
        port: int = 9002,
        host: str = "127.0.0.1",
        toolset: Optional[str] = None,
    ) -> None:
        self.port = port
        self.host = host
        self.config_manager = ConfigManager()
        self.tools = AsterMCPTools(self.config_manager)
        resolved = toolset if toolset is not None else os.environ.get("ASTER_TOOLSET")
        resolved = (resolved or DEFAULT_PROFILE).strip().lower()
        if resolved not in PROFILES:
            raise ValueError(
                f"toolset must be one of {', '.join(PROFILES)}; got {resolved!r}"
            )
        self.toolset = resolved
        self.mcp = FastMCP(name="aster-mcp", instructions=SERVER_INSTRUCTIONS)
        self._install_tool_surface()
        self._register_resources()
        self._register_tools()
        self._apply_toolset(resolved)
        logger.info("Simple Aster MCP Server initialized on %s:%s", host, port)

    def _apply_toolset(self, toolset: str) -> None:
        if toolset == "readonly":
            self.mcp.disable(tags={"write"})
        elif toolset == "core":
            disable = set(TOOL_META) - set(CORE_TOOLS)
            self.mcp.disable(names=disable)

    def _install_tool_surface(self) -> None:
        register = self.mcp.tool
        destructive = {"order_cancel", "countdown_cancel_all"}

        def tool(fn):
            meta = TOOL_META.get(fn.__name__)
            if meta is None:
                raise KeyError(
                    f"tool {fn.__name__!r} has no TOOL_META entry in surface.py"
                )
            return register(
                name=fn.__name__,
                description=meta.short,
                tags=meta.tags,
                annotations=ToolAnnotations(
                    readOnlyHint=meta.read_only,
                    destructiveHint=fn.__name__ in destructive,
                ),
            )(fn)

        self.mcp.tool = tool

    def _register_resources(self) -> None:
        for uri, name, description, builder, mime_type in RESOURCE_SPECS:
            self.mcp.add_resource(
                Resource.from_function(
                    builder,
                    uri=uri,
                    name=name,
                    description=description,
                    mime_type=mime_type,
                )
            )

    def _register_tools(self) -> None:
        t = self.tools

        # ------------------------------------------------------------------
        # order_place  (create_order + place_batch_orders)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_place(
            account_id: str,
            symbol: Optional[str] = None,
            side: Optional[Side] = None,
            order_type: Optional[FuturesOrderType] = None,
            quantity: Optional[float] = None,
            price: Optional[float] = None,
            stop_price: Optional[float] = None,
            time_in_force: Optional[TimeInForce] = None,
            reduce_only: bool = False,
            close_position: bool = False,
            working_type: Optional[WorkingType] = None,
            price_protect: bool = False,
            position_side: Optional[PositionSide] = None,
            activation_price: Optional[float] = None,
            callback_rate: Optional[float] = None,
            new_client_order_id: Optional[str] = None,
            peg_price_type: Optional[PegPriceType] = None,
            stp_mode: Optional[StpMode] = None,
            new_order_resp_type: Optional[NewOrderRespType] = None,
            take_profit_price: Optional[float] = None,
            stop_loss_price: Optional[float] = None,
            exit_quantity: Optional[float] = None,
            security_type: Literal[SECURITY_TYPE] = "USDT_FUTURES",
            dry_run: bool = False,
            client_strategy_id: Optional[str] = None,
            recv_window: Optional[int] = None,
            nonce_window: Optional[int] = None,
            preflight: bool = True,
            orders: Annotated[
                Optional[List[Dict[str, Any]]],
                Field(description="batch; max 5 orders per request"),
            ] = None,
        ) -> Any:
            """Place a futures order (optional TP/SL bracket) or a batch of orders."""
            if orders is not None:
                if not isinstance(orders, list) or not orders:
                    raise ToolSpecError(
                        "INVALID_ORDERS", "orders",
                        "must be a non-empty list of order dicts",
                        allowed=("orders",),
                        hint="pass a list of order dicts for a batch place",
                    )
                if dry_run:
                    raise ToolSpecError(
                        "DRY_RUN_UNSUPPORTED", "dry_run",
                        "dry_run is not supported for batch order placement",
                        allowed=(),
                        hint="place orders one at a time with order_place(dry_run=true), or omit dry_run",
                    )
                return t.place_batch_orders(account_id, orders)
            require_params(
                ("symbol", "side", "order_type"),
                {"symbol": symbol, "side": side, "order_type": order_type},
            )
            return t.create_order(
                account_id=account_id,
                symbol=symbol,
                side=side,
                order_type=order_type,
                quantity=quantity,
                price=price,
                stop_price=stop_price,
                time_in_force=time_in_force,
                reduce_only=reduce_only,
                close_position=close_position,
                working_type=working_type,
                price_protect=price_protect,
                position_side=position_side,
                activation_price=activation_price,
                callback_rate=callback_rate,
                new_client_order_id=new_client_order_id,
                peg_price_type=peg_price_type,
                stp_mode=stp_mode,
                new_order_resp_type=new_order_resp_type,
                take_profit_price=take_profit_price,
                stop_loss_price=stop_loss_price,
                exit_quantity=exit_quantity,
                security_type=security_type,
                dry_run=dry_run,
                client_strategy_id=client_strategy_id,
                recv_window=recv_window,
                nonce_window=nonce_window,
                preflight=preflight,
            )

        # ------------------------------------------------------------------
        # order_modify  (modify_order + modify_batch_orders)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_modify(
            account_id: str,
            symbol: Optional[str] = None,
            quantity: Optional[float] = None,
            price: Optional[float] = None,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            side: Optional[Side] = None,
            orders: Optional[List[Dict[str, Any]]] = None,
        ) -> Any:
            """Amend an open LIMIT futures order, or a batch via orders=[...]."""
            if orders is not None:
                if not isinstance(orders, list) or not orders:
                    raise ToolSpecError(
                        "INVALID_ORDERS", "orders",
                        "must be a non-empty list of modify dicts",
                        allowed=("orders",),
                        hint="pass a list of {symbol, orderId|origClientOrderId, quantity, price}",
                    )
                return t.modify_batch_orders(account_id, orders)
            require_params(
                ("symbol", "quantity", "price"),
                {"symbol": symbol, "quantity": quantity, "price": price},
            )
            require_one_of(
                ("order_id", "orig_client_order_id"),
                {"order_id": order_id, "orig_client_order_id": orig_client_order_id},
            )
            return t.modify_order(
                account_id, symbol, quantity, price,
                order_id, orig_client_order_id, side,
            )

        # ------------------------------------------------------------------
        # order_cancel  (cancel_order, cancel_orders, cancel_all_orders,
        #                cancel_batch_orders, cancel_spot_order,
        #                cancel_spot_all_orders)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_cancel(
            account_id: str,
            symbol: str,
            scope: Annotated[
                str,
                Field(description="FUTURES: ID|CLIENT_ID|LIST|SYMBOL_ALL|ALL|STRATEGY; SPOT: ID|CLIENT_ID|SYMBOL_ALL."),
            ],
            market: Annotated[str, Field(description="FUTURES|SPOT.")] = "FUTURES",
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            client_order_id: Optional[str] = None,
            order_id_list: Optional[List[int]] = None,
            orig_client_order_id_list: Optional[List[str]] = None,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            strategy_type: Optional[StrategyType] = None,
            dry_run: bool = False,
        ) -> Any:
            """Cancel futures/spot orders by scope (ID|CLIENT_ID|LIST|SYMBOL_ALL|ALL|STRATEGY)."""
            mkt = choice("market", market, _MARKET_FUTURES)
            allowed_scopes = (
                _CANCEL_SCOPES_FUTURES if mkt == "FUTURES" else _CANCEL_SCOPES_SPOT
            )
            sc = choice("scope", scope, allowed_scopes)
            if mkt == "SPOT":
                if dry_run:
                    raise ToolSpecError(
                        "DRY_RUN_UNSUPPORTED", "dry_run",
                        "dry_run is not supported for spot cancellation",
                        allowed=(),
                        hint="use market=FUTURES with scope=STRATEGY or scope=ALL for a dry-run preview, or omit dry_run",
                    )
                if sc == "ID":
                    require(order_id, "order_id")
                    return t.cancel_spot_order(account_id, symbol, order_id=order_id)
                if sc == "CLIENT_ID":
                    ocid = orig_client_order_id or client_order_id
                    require(ocid, "orig_client_order_id")
                    return t.cancel_spot_order(
                        account_id, symbol, orig_client_order_id=ocid
                    )
                return t.cancel_spot_all_orders(account_id, symbol)
            # FUTURES
            if sc == "ID":
                require(order_id, "order_id")
                if dry_run or strategy_id is not None or client_strategy_id or client_order_id:
                    return t.cancel_orders(
                        account_id=account_id, symbol=symbol,
                        order_id=order_id, dry_run=dry_run,
                    )
                return t.cancel_order(account_id, symbol, order_id=order_id)
            if sc == "CLIENT_ID":
                ocid = orig_client_order_id or client_order_id
                require(ocid, "orig_client_order_id")
                if dry_run or strategy_id is not None or client_strategy_id:
                    return t.cancel_orders(
                        account_id=account_id, symbol=symbol,
                        client_order_id=ocid, dry_run=dry_run,
                    )
                return t.cancel_order(account_id, symbol, orig_client_order_id=ocid)
            if sc == "LIST":
                if dry_run:
                    raise ToolSpecError(
                        "DRY_RUN_UNSUPPORTED", "dry_run",
                        "dry_run is not supported for batch cancellation",
                        allowed=(),
                        hint="use scope=ID with dry_run=true to preview one cancel, or omit dry_run",
                    )
                if not order_id_list and not orig_client_order_id_list:
                    raise ToolSpecError(
                        "LIST_REQUIRED", "order_id_list",
                        "provide order_id_list or orig_client_order_id_list",
                        allowed=("order_id_list", "orig_client_order_id_list"),
                        hint="send at least one list of ids",
                    )
                return t.cancel_batch_orders(
                    account_id, symbol,
                    order_id_list=order_id_list,
                    orig_client_order_id_list=orig_client_order_id_list,
                )
            if sc == "SYMBOL_ALL":
                if dry_run:
                    raise ToolSpecError(
                        "DRY_RUN_UNSUPPORTED", "dry_run",
                        "dry_run is not supported for cancel-all on a symbol",
                        allowed=(),
                        hint="use scope=ALL with dry_run=true for a preview, or omit dry_run",
                    )
                return t.cancel_all_orders(account_id, symbol)
            if sc == "ALL":
                return t.cancel_orders(
                    account_id=account_id, symbol=symbol,
                    cancel_all=True, dry_run=dry_run,
                )
            # STRATEGY
            require_one_of(
                ("strategy_id", "client_strategy_id"),
                {"strategy_id": strategy_id, "client_strategy_id": client_strategy_id},
            )
            return t.cancel_orders(
                account_id=account_id, symbol=symbol,
                strategy_id=strategy_id, client_strategy_id=client_strategy_id,
                strategy_type=strategy_type, dry_run=dry_run,
            )

        # ------------------------------------------------------------------
        # order_get  (get_order, get_open_order, get_spot_order, get_spot_open_order)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_get(
            account_id: str,
            symbol: str,
            order_id: Optional[int] = None,
            orig_client_order_id: Optional[str] = None,
            recv_window: Optional[int] = None,
            market: Annotated[str, Field(description="FUTURES|SPOT.")] = "FUTURES",
            open: bool = False,
        ) -> Any:
            """Query one futures or spot order (open or any) by id / client id."""
            mkt = choice("market", market, _MARKET_FUTURES)
            require_one_of(
                ("order_id", "orig_client_order_id"),
                {"order_id": order_id, "orig_client_order_id": orig_client_order_id},
            )
            if mkt == "SPOT":
                if open:
                    return t.get_spot_open_order(
                        account_id, symbol, order_id, orig_client_order_id
                    )
                return t.get_spot_order(
                    account_id, symbol, order_id, orig_client_order_id
                )
            if open:
                return t.get_open_order(
                    account_id, symbol, order_id, orig_client_order_id, recv_window
                )
            return t.get_order(
                account_id, symbol, order_id, orig_client_order_id, recv_window
            )

        # ------------------------------------------------------------------
        # order_list  (get_open_orders, get_all_orders, get_spot_open_orders,
        #              get_spot_all_orders, list_known_orders, get_my_trades,
        #              get_spot_my_trades)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_list(
            account_id: str,
            filter: Annotated[str, Field(description="OPEN|ALL|KNOWN|MY_TRADES.")] = "OPEN",
            market: Annotated[str, Field(description="FUTURES|SPOT.")] = "FUTURES",
            symbol: Optional[str] = None,
            limit: Optional[int] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            recv_window: Optional[int] = None,
        ) -> Any:
            """List orders: filter OPEN|ALL|KNOWN|MY_TRADES, market FUTURES|SPOT."""
            mkt = choice("market", market, _MARKET_FUTURES)
            flt = choice("filter", filter, _LIST_FILTERS)
            if flt == "KNOWN":
                if mkt != "FUTURES":
                    raise ToolSpecError(
                        "INVALID_MARKET_FOR_FILTER", "market",
                        f"filter KNOWN is local-only (market={mkt})",
                        allowed=("FUTURES",),
                        hint="use market=FUTURES with filter=KNOWN",
                    )
                return t.list_known_orders(
                    account_id, symbol, 50 if limit is None else limit
                )
            if flt == "OPEN":
                if mkt == "SPOT":
                    return t.get_spot_open_orders(account_id, symbol)
                return t.get_open_orders(account_id, symbol, recv_window)
            require(symbol, "symbol", hint=f"symbol is required for filter {flt}")
            lim = 100 if limit is None else limit
            if flt == "ALL":
                if mkt == "SPOT":
                    return t.get_spot_all_orders(
                        account_id, symbol, lim, start_time, end_time
                    )
                return t.get_all_orders(
                    account_id, symbol, lim, start_time, end_time, recv_window
                )
            if mkt == "SPOT":
                return t.get_spot_my_trades(
                    account_id, symbol, lim, start_time, end_time
                )
            return t.get_my_trades(
                account_id, symbol, lim, start_time, end_time, recv_window
            )

        # ------------------------------------------------------------------
        # order_status  (get_order_status)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def order_status(account_id: str, symbol: str) -> Dict[str, Any]:
            """Composite view: open orders, journal and bracket coverage."""
            return t.get_order_status(account_id, symbol)

        # ------------------------------------------------------------------
        # strategy_place  (place_strategy_order)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def strategy_place(
            account_id: str,
            strategy_type: Annotated[
                StrategyType, Field(description="OTO, OCO or OTOCO.")
            ],
            sub_orders: Annotated[
                List[Dict[str, Any]],
                Field(description=_STRATEGY_SUB_ORDERS_DESCRIPTION),
            ],
            client_strategy_id: Optional[str] = None,
            dry_run: bool = False,
        ) -> Any:
            """Place a raw OTO/OCO/OTOCO strategy order from sub_orders."""
            return t.place_strategy_order(
                account_id, strategy_type, sub_orders, client_strategy_id,
                dry_run=dry_run,
            )

        # ------------------------------------------------------------------
        # strategy_modify  (update_strategy_order + replace_strategy_legs)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def strategy_modify(
            account_id: str,
            mode: Annotated[str, Field(description="UPDATE|REPLACE.")],
            symbol: Optional[str] = None,
            new_price: Optional[float] = None,
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            strategy_type: Optional[StrategyType] = None,
            strategy_sub_id: Optional[int] = None,
            role: Optional[str] = None,
            dry_run: bool = False,
            sub_orders: Optional[List[Dict[str, Any]]] = None,
        ) -> Any:
            """Modify a strategy order: mode UPDATE sub-orders or REPLACE a leg price."""
            md = choice("mode", mode, ("UPDATE", "REPLACE"))
            if md == "UPDATE":
                require_params(
                    ("strategy_id", "strategy_type", "sub_orders"),
                    {
                        "strategy_id": strategy_id,
                        "strategy_type": strategy_type,
                        "sub_orders": sub_orders,
                    },
                )
                if dry_run:
                    raise ToolSpecError(
                        "DRY_RUN_UNSUPPORTED", "dry_run",
                        "dry_run is not supported for strategy UPDATE",
                        allowed=(),
                        hint="use mode=REPLACE with dry_run=true to preview a leg-price change, or omit dry_run",
                    )
                return t.update_strategy_order(
                    account_id, strategy_id, strategy_type, sub_orders
                )
            require_params(
                ("symbol", "new_price"),
                {"symbol": symbol, "new_price": new_price},
            )
            require_one_of(
                ("strategy_id", "client_strategy_id"),
                {"strategy_id": strategy_id, "client_strategy_id": client_strategy_id},
            )
            require_one_of(
                ("strategy_sub_id", "role"),
                {"strategy_sub_id": strategy_sub_id, "role": role},
            )
            return t.replace_strategy_legs(
                account_id=account_id,
                symbol=symbol,
                new_price=new_price,
                strategy_id=strategy_id,
                client_strategy_id=client_strategy_id,
                strategy_type=strategy_type,
                strategy_sub_id=strategy_sub_id,
                role=role,
                dry_run=dry_run,
            )

        # ------------------------------------------------------------------
        # strategy_get  (get_strategy_open_order + get_strategy_history_order)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def strategy_get(
            account_id: str,
            strategy_type: StrategyType,
            filter: Annotated[str, Field(description="OPEN|HISTORY.")] = "OPEN",
            strategy_id: Optional[int] = None,
            client_strategy_id: Optional[str] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            limit: int = 500,
        ) -> Any:
            """Query strategy orders: filter OPEN or HISTORY."""
            flt = choice("filter", filter, ("OPEN", "HISTORY"))
            if flt == "HISTORY":
                return t.get_strategy_history_order(
                    account_id, strategy_type, strategy_id, client_strategy_id,
                    start_time, end_time, limit,
                )
            return t.get_strategy_open_order(
                account_id, strategy_type, strategy_id, client_strategy_id
            )

        # ------------------------------------------------------------------
        # chase_order  (place_chase_order + update_chase_order)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def chase_order(
            account_id: str,
            symbol: str,
            mode: Annotated[str, Field(description="PLACE|UPDATE.")] = "PLACE",
            side: Optional[Side] = None,
            quantity: Optional[float] = None,
            quantity_unit: ChaseQuantityUnit = "BASE",
            position_side: Optional[PositionSide] = None,
            reduce_only: bool = False,
            chase_offset: Optional[float] = None,
            chase_offset_type: Optional[ChaseOffsetType] = None,
            max_chase_offset: Optional[float] = None,
            max_chase_offset_type: Optional[MaxChaseOffsetType] = None,
            time_in_force: Optional[TimeInForce] = None,
            client_strategy_id: Optional[str] = None,
            strategy_id: Optional[int] = None,
            query: bool = False,
        ) -> Any:
            """Chase order: mode PLACE a new one or UPDATE an active one."""
            md = choice("mode", mode, ("PLACE", "UPDATE"))
            if md == "PLACE":
                require_params(
                    ("side", "quantity"),
                    {"side": side, "quantity": quantity},
                )
                return t.place_chase_order(
                    account_id, symbol, side, quantity, quantity_unit,
                    position_side, reduce_only, chase_offset, chase_offset_type,
                    max_chase_offset, max_chase_offset_type, time_in_force,
                    client_strategy_id,
                )
            require_one_of(
                ("strategy_id", "client_strategy_id"),
                {"strategy_id": strategy_id, "client_strategy_id": client_strategy_id},
            )
            forbid_all(
                (
                    "max_chase_offset_type", "chase_offset_type",
                    "time_in_force", "reduce_only", "position_side",
                ),
                {
                    "max_chase_offset_type": max_chase_offset_type,
                    "chase_offset_type": chase_offset_type,
                    "time_in_force": time_in_force,
                    "reduce_only": reduce_only if reduce_only else None,
                    "position_side": position_side,
                },
                hint="these fields apply to mode=PLACE only; omit them for UPDATE",
            )
            return t.update_chase_order(
                account_id, symbol, strategy_id, client_strategy_id,
                quantity,
                quantity_unit if quantity is not None else None,
                chase_offset, max_chase_offset, query,
            )

        # ------------------------------------------------------------------
        # countdown_cancel_all  (unchanged)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def countdown_cancel_all(
            account_id: str,
            symbol: str,
            countdown_time: int,
        ) -> Any:
            """Start/reset the auto-cancel countdown for a symbol (ms)."""
            return t.countdown_cancel_all(account_id, symbol, countdown_time)

        # ------------------------------------------------------------------
        # spot_place  (create_spot_order)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def spot_place(
            account_id: str,
            symbol: str,
            side: Side,
            order_type: SpotOrderType,
            quantity: Optional[float] = None,
            quote_order_qty: Optional[float] = None,
            price: Optional[float] = None,
            stop_price: Optional[float] = None,
            time_in_force: Optional[SpotTimeInForce] = None,
            new_client_order_id: Optional[str] = None,
            self_trading_protection_mode: Optional[int] = None,
        ) -> Dict[str, Any]:
            """Place a spot order."""
            return t.create_spot_order(
                account_id, symbol, side, order_type,
                quantity, quote_order_qty, price, stop_price, time_in_force,
                new_client_order_id, self_trading_protection_mode,
            )

        # ------------------------------------------------------------------
        # market_data  (all futures + spot public market tools)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def market_data(
            kind: Annotated[
                str,
                Field(description="FUTURES: TICKER|BOOK|BOOK_TICKER|KLINES|FUNDING|FUNDING_INFO|PREMIUM|EXCHANGE_INFO|OPENABLE_NOTIONAL; SPOT: TICKER|PRICE|BOOK|BOOK_TICKER|KLINES|EXCHANGE_INFO|TRADES."),
            ],
            market: Annotated[str, Field(description="FUTURES|SPOT.")] = "FUTURES",
            symbol: Optional[str] = None,
            limit: Optional[int] = None,
            interval: str = "1h",
            since: Optional[int] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            leverage: Optional[int] = None,
        ) -> Any:
            """Public futures/spot market data keyed by kind and market."""
            mkt = choice("market", market, _MARKET_FUTURES)
            if mkt == "FUTURES":
                kd = choice("kind", kind, _MARKETDATA_FUTURES)
                if kd == "TICKER":
                    require(symbol, "symbol")
                    return t.get_ticker(symbol)
                lim = 100 if limit is None else limit
                if kd == "BOOK":
                    require(symbol, "symbol")
                    return t.get_order_book(symbol, lim)
                if kd == "BOOK_TICKER":
                    return t.get_book_ticker(symbol)
                if kd == "KLINES":
                    require(symbol, "symbol")
                    return t.get_klines(symbol, interval, since, lim)
                if kd == "FUNDING":
                    return t.get_funding_rate_history(
                        symbol, start_time, end_time, lim
                    )
                if kd == "FUNDING_INFO":
                    return t.get_funding_info(symbol)
                if kd == "PREMIUM":
                    return t.get_premium_index(symbol)
                if kd == "EXCHANGE_INFO":
                    return t.get_exchange_info(symbol)
                require_params(
                    ("symbol", "leverage"),
                    {"symbol": symbol, "leverage": leverage},
                )
                return t.get_remaining_openable_notional(symbol, leverage)
            kd = choice("kind", kind, _MARKETDATA_SPOT)
            lim = 100 if limit is None else limit
            if kd == "TICKER":
                require(symbol, "symbol")
                return t.get_spot_ticker(symbol)
            if kd == "PRICE":
                return t.get_spot_price(symbol)
            if kd == "BOOK":
                require(symbol, "symbol")
                return t.get_spot_order_book(symbol, lim)
            if kd == "BOOK_TICKER":
                return t.get_spot_book_ticker(symbol)
            if kd == "KLINES":
                require(symbol, "symbol")
                return t.get_spot_klines(symbol, interval, since, lim)
            if kd == "EXCHANGE_INFO":
                return t.get_spot_exchange_info(symbol)
            require(symbol, "symbol")
            return t.get_spot_trades(symbol, 500 if limit is None else limit)

        # ------------------------------------------------------------------
        # account_get  (14 read account tools; asset_exchange moved to
        #               account_set because it is a write)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def account_get(
            account_id: str,
            view: Annotated[
                str,
                Field(description="FUTURES: POSITIONS|BALANCE|ACCOUNT|ACCOUNT_V4|INCOME|FEES|LEVERAGE_BRACKET|ADL|MARGIN_HISTORY|MULTI_ASSETS_MODE|FORCE_ORDERS|STP_MODE|POSITION_SIDE_DUAL; SPOT: ACCOUNT|FEES|TRANSACTIONS."),
            ],
            market: Annotated[str, Field(description="FUTURES|SPOT.")] = "FUTURES",
            symbol: Optional[str] = None,
            income_type: Optional[str] = None,
            limit: Optional[int] = None,
            start_time: Optional[int] = None,
            end_time: Optional[int] = None,
            type: Optional[int] = None,
            auto_close_type: Optional[str] = None,
            asset: Optional[str] = None,
            tx_type: Optional[str] = None,
        ) -> Any:
            """Read account state by view for futures or spot."""
            mkt = choice("market", market, _MARKET_FUTURES)
            if mkt == "SPOT":
                v = choice("view", view, _ACCOUNT_VIEWS_SPOT)
                if v == "ACCOUNT":
                    return t.get_spot_account(account_id)
                if v == "FEES":
                    require(symbol, "symbol")
                    return t.get_spot_commission_rate(account_id, symbol)
                return t.get_spot_transaction_history(
                    account_id, asset, tx_type,
                    100 if limit is None else limit, start_time, end_time,
                )
            v = choice("view", view, _ACCOUNT_VIEWS_FUTURES)
            if v == "POSITIONS":
                return t.get_positions(account_id, symbol)
            if v == "BALANCE":
                return t.get_balance(account_id)
            if v == "ACCOUNT":
                return t.get_account_info(account_id)
            if v == "ACCOUNT_V4":
                return t.get_account_v4(account_id)
            if v == "INCOME":
                return t.get_income(
                    account_id, symbol, income_type,
                    100 if limit is None else limit, start_time, end_time,
                )
            if v == "FEES":
                require(symbol, "symbol")
                return t.get_commission_rate(account_id, symbol)
            if v == "LEVERAGE_BRACKET":
                return t.get_leverage_bracket(account_id, symbol)
            if v == "ADL":
                return t.get_adl_quantile(account_id, symbol)
            if v == "MARGIN_HISTORY":
                require(symbol, "symbol")
                return t.get_position_margin_history(
                    account_id, symbol, type, start_time, end_time,
                    500 if limit is None else limit,
                )
            if v == "MULTI_ASSETS_MODE":
                return t.get_multi_assets_mode(account_id)
            if v == "STP_MODE":
                return t.get_stp_mode(account_id)
            if v == "POSITION_SIDE_DUAL":
                return t.get_position_side_dual(account_id)
            return t.get_force_orders(
                account_id, symbol, auto_close_type, start_time, end_time,
                50 if limit is None else limit,
            )

        # ------------------------------------------------------------------
        # account_set  (set_* + get_position_side_dual + get_stp_mode +
        #               modify_position_margin + transfers + asset_exchange)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def account_set(
            account_id: str,
            setting: Annotated[
                str,
                Field(description="SET_LEVERAGE|SET_MARGIN_MODE|SET_POSITION_SIDE_DUAL|GET_POSITION_SIDE_DUAL|SET_MULTI_ASSETS_MODE|SET_STP_MODE|GET_STP_MODE|MODIFY_POSITION_MARGIN|ASSET_EXCHANGE|TRANSFER_FUTURES|TRANSFER_SPOT."),
            ],
            symbol: Optional[str] = None,
            leverage: Optional[int] = None,
            margin_mode: Optional[str] = None,
            dual_side_position: Optional[bool] = None,
            enabled: Optional[bool] = None,
            stp_mode: Optional[StpMode] = None,
            amount: Optional[float] = None,
            type: int = 1,
            position_side: Optional[PositionSide] = None,
            client_tran_id: Optional[str] = None,
            asset: Optional[str] = None,
            transfer_type: Optional[int] = None,
            kind_type: Optional[str] = None,
        ) -> Any:
            """Change an account setting or transfer funds."""
            stg = choice("setting", setting, _ACCOUNT_SETTINGS)
            if stg == "SET_LEVERAGE":
                require_params(("symbol", "leverage"), {"symbol": symbol, "leverage": leverage})
                return t.set_leverage(account_id, symbol, leverage)
            if stg == "SET_MARGIN_MODE":
                require_params(("symbol", "margin_mode"), {"symbol": symbol, "margin_mode": margin_mode})
                return t.set_margin_mode(account_id, symbol, margin_mode)
            if stg == "SET_POSITION_SIDE_DUAL":
                require(dual_side_position, "dual_side_position")
                return t.set_position_side_dual(account_id, dual_side_position)
            if stg == "GET_POSITION_SIDE_DUAL":
                return account_get(account_id=account_id, view="POSITION_SIDE_DUAL")
            if stg == "SET_MULTI_ASSETS_MODE":
                require(enabled, "enabled")
                return t.set_multi_assets_mode(account_id, enabled)
            if stg == "SET_STP_MODE":
                require(stp_mode, "stp_mode")
                return t.set_stp_mode(account_id, stp_mode)
            if stg == "GET_STP_MODE":
                return account_get(account_id=account_id, view="STP_MODE")
            if stg == "MODIFY_POSITION_MARGIN":
                require_params(("symbol", "amount"), {"symbol": symbol, "amount": amount})
                return t.modify_position_margin(
                    account_id, symbol, amount, type, position_side, client_tran_id
                )
            if stg == "ASSET_EXCHANGE":
                return t.asset_exchange(account_id)
            if stg == "TRANSFER_FUTURES":
                require_params(
                    ("asset", "amount", "transfer_type"),
                    {"asset": asset, "amount": amount, "transfer_type": transfer_type},
                )
                return t.transfer_funds(account_id, asset, amount, transfer_type)
            require_params(
                ("asset", "amount", "kind_type"),
                {"asset": asset, "amount": amount, "kind_type": kind_type},
            )
            return t.transfer_spot_futures(
                account_id, asset, amount, kind_type, client_tran_id
            )

        # ------------------------------------------------------------------
        # server_info  (ping + get_server_info)
        # ------------------------------------------------------------------
        @self.mcp.tool
        def server_info(
            kind: Annotated[str, Field(description="INFO|PING.")] = "INFO",
        ) -> Dict[str, Any]:
            """Local server metadata (kind=INFO) or futures ping (kind=PING)."""
            kd = choice("kind", kind, ("INFO", "PING"))
            if kd == "PING":
                return t.ping()
            accounts = self.config_manager.list_accounts()
            return {
                "server_name": "aster-mcp",
                "version": __version__,
                "configured_accounts": len(accounts),
                "accounts": list(accounts.keys()) if accounts else [],
                "supported_markets": ["futures", "spot"],
                "total_tools": _count_registered_tools(self.mcp),
                "toolset": self.toolset,
            }

    def run(self, transport: str = "stdio") -> None:
        if transport in ("sse", "http", "streamable-http"):
            logger.info("Starting Aster MCP Server on %s:%s (transport=%s)", self.host, self.port, transport)
            self.mcp.run(transport=transport, host=self.host, port=self.port)
        else:
            logger.info("Starting Aster MCP Server (transport=stdio)")
            self.mcp.run(transport="stdio")


def create_simple_server(config_manager: Optional[ConfigManager] = None) -> SimpleAsterMCPServer:
    server = SimpleAsterMCPServer()
    if config_manager:
        server.config_manager = config_manager
        server.tools = AsterMCPTools(config_manager)
    return server


if __name__ == "__main__":
    server = SimpleAsterMCPServer()
    server.run()
