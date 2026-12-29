"""Drift test: README "Order options" section must match order_rules.py."""

import asyncio
import re
from pathlib import Path

from aster_mcp.order_rules import (
    FUTURES_ORDER_TYPES,
    PEG_PRICE_TYPE,
    SPOT_ORDER_TYPES,
    STRATEGY_LEG_MANDATORY_FIELDS,
    STRATEGY_TYPE,
    STP_MODE,
    TIME_IN_FORCE,
    WORKING_TYPE,
)
from aster_mcp.simple_server import SimpleAsterMCPServer
from aster_mcp.surface import build_order_reference

BANNED_VALUES = ("FOK", "GTD", "ICEBERG")


def _readme_path() -> Path:
    here = Path(__file__).resolve()
    for ancestor in here.parents:
        candidate = ancestor / "README.md"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[2] / "README.md"


def _readme() -> str:
    return _readme_path().read_text()


def _order_options_section() -> str:
    text = _readme()
    marker = "## Order options"
    start = text.index(marker)
    rest = text[start:]
    # End at the next level-2 heading after the section marker.
    tail = rest[len(marker):]
    m = re.search(r"\n## ", tail)
    if m:
        return rest[: len(marker) + m.start()]
    return rest


def _has_token(section: str, value: str) -> bool:
    """Whole-token match so e.g. STOP does not match inside STOP_MARKET."""
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])"
    return re.search(pattern, section) is not None


def test_every_futures_order_type_is_documented():
    section = _order_options_section()
    missing = [ot for ot in FUTURES_ORDER_TYPES if not _has_token(section, ot)]
    assert not missing, f"futures order types missing from README: {missing}"


def test_every_spot_order_type_is_documented():
    section = _order_options_section()
    missing = [ot for ot in SPOT_ORDER_TYPES if not _has_token(section, ot)]
    assert not missing, f"spot order types missing from README: {missing}"


def test_every_enum_value_is_documented():
    section = _order_options_section()
    enum_sets = {
        "TIME_IN_FORCE": TIME_IN_FORCE,
        "WORKING_TYPE": WORKING_TYPE,
        "STP_MODE": STP_MODE,
        "PEG_PRICE_TYPE": PEG_PRICE_TYPE,
        "STRATEGY_TYPE": STRATEGY_TYPE,
    }
    missing = [
        f"{name}:{value}"
        for name, values in enum_sets.items()
        for value in values
        if not _has_token(section, value)
    ]
    assert not missing, f"enum values missing from README: {missing}"


def test_strategy_leg_mandatory_fields_are_documented():
    section = _order_options_section()
    missing = [
        field
        for field in STRATEGY_LEG_MANDATORY_FIELDS
        if not _has_token(section, field)
    ]
    assert not missing, f"strategy-leg mandatory fields missing: {missing}"


def test_banned_values_are_not_documented():
    section = _order_options_section()
    for banned in BANNED_VALUES:
        assert banned not in section, banned


def test_order_reference_allows_close_position_with_reduce_only():
    reference = build_order_reference()
    assert "forbids quantity and reduceOnly" not in reference
    assert "may be combined with reduceOnly" in reference
    assert "firstDrivenId" in reference
    assert "secondDrivenId" in reference
    assert "priceProtect is rejected on strategy legs" in reference


def test_readme_tool_count_matches_registered_tools():
    server = SimpleAsterMCPServer()
    registered = len(asyncio.run(server.mcp.list_tools()))
    text = _readme()
    counts = {int(m.group(1)) for m in re.finditer(r"(\d+)\s+tools", text)}
    assert counts, "no '<N> tools' tool-count string found in README"
    assert counts == {registered}, (counts, registered)
