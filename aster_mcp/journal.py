"""Append-only local order journal (JSONL).

The Aster v3 strategy-order query endpoints require a strategyId or
clientStrategyId, so after an OTO/OTOCO bracket is placed the server cannot
enumerate it again unless it remembered the id. This journal records the
non-secret order metadata this server placed, so the management tools can
answer "what did I place and is it still covered?".

Default location is the same config directory ConfigManager uses
(~/.config/aster-mcp/orders.jsonl). Override it with the constructor ``path``
argument or the ASTER_MCP_JOURNAL_PATH environment variable (set it to an empty
string, "off" or "none" to disable). ASTER_MCP_JOURNAL_ENABLED=0 disables too.
Tests must always point the path at tmp_path.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)

DEFAULT_FILENAME = "orders.jsonl"

# Only these fields are ever written. This whitelist is the hard guarantee that
# no credential or signature material can leak into the journal.
ALLOWED_FIELDS = (
    "timestamp",
    "account_id",
    "symbol",
    "kind",
    "side",
    "order_type",
    "quantity",
    "price",
    "stop_price",
    "take_profit_price",
    "stop_loss_price",
    "exit_quantity",
    "reduce_only",
    "close_position",
    "time_in_force",
    "working_type",
    "position_side",
    "security_type",
    "strategy_type",
    "strategy_id",
    "client_strategy_id",
    "client_order_id",
    "order_id",
    "status",
)

DISABLED_VALUES = ("", "off", "none", "disabled", "false", "0")


def default_journal_path() -> Path:
    """Same config directory resolution as ConfigManager (config.py)."""
    return Path.home() / ".config" / "aster-mcp" / DEFAULT_FILENAME


def _norm_symbol(symbol: Optional[str]) -> Optional[str]:
    if symbol is None:
        return None
    return str(symbol).replace("/", "").upper()


class OrderJournal:
    """Append-only JSONL journal of non-secret order metadata."""

    def __init__(
        self,
        path: Optional[Union[str, Path]] = None,
        max_lines: Optional[int] = None,
        enabled: bool = True,
    ) -> None:
        raw_path: Optional[Union[str, Path]]
        if path is not None:
            raw_path = path
        elif "ASTER_MCP_JOURNAL_PATH" in os.environ:
            raw_path = os.environ["ASTER_MCP_JOURNAL_PATH"]
        else:
            raw_path = default_journal_path()

        if raw_path is None or str(raw_path).strip().lower() in DISABLED_VALUES:
            self.path: Optional[Path] = None
        else:
            self.path = Path(raw_path)

        env_enabled = os.environ.get("ASTER_MCP_JOURNAL_ENABLED", "1")
        self.enabled = bool(enabled) and env_enabled.strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )

        if max_lines is None:
            try:
                max_lines = int(os.environ.get("ASTER_MCP_JOURNAL_MAX_LINES", "1000"))
            except (TypeError, ValueError):
                max_lines = 1000
        self.max_lines = max(1, int(max_lines))

    def record(self, entry: Dict[str, Any]) -> None:
        """Append one record. Never raises: failures are logged as warnings."""
        if not self.enabled or self.path is None:
            return
        try:
            rec: Dict[str, Any] = {field: None for field in ALLOWED_FIELDS}
            for field in ALLOWED_FIELDS:
                if field in entry:
                    rec[field] = entry[field]
            if not rec.get("timestamp"):
                rec["timestamp"] = datetime.now(timezone.utc).isoformat()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(rec, default=str, separators=(",", ":"))
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            self._rotate_if_needed()
        except Exception as exc:  # noqa: BLE001 - journal writes must be non-fatal
            logger.warning("Failed to write order journal %s: %s", self.path, exc)

    def _rotate_if_needed(self) -> None:
        """When the file exceeds max_lines, rewrite it keeping the newest N."""
        if self.path is None or not self.path.exists():
            return
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            logger.warning("Failed to read order journal %s for rotation: %s", self.path, exc)
            return
        if len(lines) <= self.max_lines:
            return
        kept = [ln for ln in lines if ln.strip()][-self.max_lines :]
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            logger.warning("Failed to rotate order journal %s: %s", self.path, exc)
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def read_all(self) -> List[Dict[str, Any]]:
        """Return all parseable records in append order (oldest first)."""
        if not self.enabled or self.path is None or not self.path.exists():
            return []
        entries: List[Dict[str, Any]] = []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    if isinstance(obj, dict):
                        entries.append(obj)
        except OSError as exc:
            logger.warning("Failed to read order journal %s: %s", self.path, exc)
            return []
        return entries

    def latest_for(
        self,
        account_id: str,
        symbol: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Records for an account (and optional symbol), newest first."""
        norm_symbol = _norm_symbol(symbol)
        entries = [
            e
            for e in self.read_all()
            if e.get("account_id") == account_id
            and (
                norm_symbol is None
                or _norm_symbol(e.get("symbol")) == norm_symbol
            )
        ]
        entries.reverse()
        if limit is not None:
            return entries[: max(0, int(limit))]
        return entries

    def find_by(
        self,
        account_id: Optional[str] = None,
        client_order_id: Optional[str] = None,
        strategy_id: Optional[int] = None,
        client_strategy_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Lookup helper by client order id / strategy id, newest first."""
        out: List[Dict[str, Any]] = []
        for entry in reversed(self.read_all()):
            if account_id is not None and entry.get("account_id") != account_id:
                continue
            if client_order_id is not None and entry.get("client_order_id") != client_order_id:
                continue
            if strategy_id is not None and entry.get("strategy_id") != strategy_id:
                continue
            if client_strategy_id is not None and entry.get("client_strategy_id") != client_strategy_id:
                continue
            out.append(entry)
        return out
