"""Drift test: skills/aster-orders must match order_rules.py."""

import re
from pathlib import Path

from aster_mcp.order_rules import (
    DRIVEN_ON,
    FUTURES_ORDER_TYPES,
    PEG_PRICE_TYPE,
    PEG_PRICE_TYPE_STRATEGY,
    POSITION_SIDE,
    SECURITY_TYPE,
    SPOT_ORDER_TYPES,
    SPOT_TIME_IN_FORCE,
    STP_MODE,
    STRATEGY_LEG_COUNTS,
    STRATEGY_TIME_IN_FORCE,
    STRATEGY_TRIGGER_DRIVEN_IDS,
    STRATEGY_TYPE,
    TIME_IN_FORCE,
    TRIGGER,
    WORKING_TYPE,
)

SKILL_DIR = Path(__file__).resolve().parents[2] / "skills" / "aster-orders"
SKILL_MD = SKILL_DIR / "SKILL.md"
MATRIX_MD = SKILL_DIR / "references" / "order-matrix.md"


def _combined() -> str:
    return SKILL_MD.read_text() + "\n" + MATRIX_MD.read_text()


def _has_token(text: str, value: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(str(value))}(?![A-Za-z0-9_])"
    return re.search(pattern, text) is not None


def _section(text: str, heading: str) -> str:
    marker = f"## {heading}"
    start = text.index(marker)
    rest = text[start + len(marker):]
    m = re.search(r"\n## ", rest)
    return rest[: m.start()] if m else rest


def _frontmatter(text: str):
    assert text.startswith("---\n")
    end = text.index("\n---", 4)
    fields = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields, text[end + 4:]


def _missing(text: str, values) -> list:
    return [str(v) for v in values if not _has_token(text, str(v))]


def test_frontmatter_has_name_and_description():
    fields, body = _frontmatter(SKILL_MD.read_text())
    assert fields.get("name") == "aster-orders"
    assert fields.get("description")
    assert len(body.splitlines()) < 500


def test_every_futures_order_type_is_named():
    missing = _missing(_combined(), FUTURES_ORDER_TYPES)
    assert not missing, f"futures order types missing: {missing}"


def test_every_spot_order_type_is_named():
    missing = _missing(_combined(), SPOT_ORDER_TYPES)
    assert not missing, f"spot order types missing: {missing}"


def test_every_time_in_force_is_named():
    for name, values in (
        ("TIME_IN_FORCE", TIME_IN_FORCE),
        ("STRATEGY_TIME_IN_FORCE", STRATEGY_TIME_IN_FORCE),
        ("SPOT_TIME_IN_FORCE", SPOT_TIME_IN_FORCE),
    ):
        missing = _missing(_combined(), values)
        assert not missing, f"{name} values missing: {missing}"


def test_every_strategy_type_is_named():
    missing = _missing(_combined(), STRATEGY_TYPE)
    assert not missing, f"strategy types missing: {missing}"


def test_every_enum_value_is_named():
    enum_sets = {
        "WORKING_TYPE": WORKING_TYPE,
        "PEG_PRICE_TYPE": PEG_PRICE_TYPE,
        "PEG_PRICE_TYPE_STRATEGY": PEG_PRICE_TYPE_STRATEGY,
        "STP_MODE": STP_MODE,
        "SECURITY_TYPE": SECURITY_TYPE,
        "POSITION_SIDE": POSITION_SIDE,
        "DRIVEN_ON": DRIVEN_ON,
        "TRIGGER": TRIGGER,
    }
    text = _combined()
    missing = [
        f"{name}:{value}"
        for name, values in enum_sets.items()
        for value in values
        if not _has_token(text, str(value))
    ]
    assert not missing, f"enum values missing: {missing}"


def test_reference_futures_types_match_module():
    section = _section(MATRIX_MD.read_text(), "Futures order types")
    found = set()
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and re.fullmatch(r"[A-Z][A-Z_]*", cells[0]):
            found.add(cells[0])
    assert found == set(FUTURES_ORDER_TYPES)


def test_reference_spot_types_match_module():
    section = _section(MATRIX_MD.read_text(), "Spot order types")
    found = set()
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and re.fullmatch(r"[A-Z][A-Z_]*", cells[0]):
            found.add(cells[0])
    assert found == set(SPOT_ORDER_TYPES)


def test_strategy_leg_counts_match_module():
    section = _section(MATRIX_MD.read_text(), "Strategy types")
    found = {}
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if (
            len(cells) >= 2
            and re.fullmatch(r"[A-Z]+", cells[0])
            and cells[1].isdigit()
        ):
            found[cells[0]] = int(cells[1])
    assert found == STRATEGY_LEG_COUNTS
    skill_text = SKILL_MD.read_text()
    for st, count in STRATEGY_LEG_COUNTS.items():
        assert _has_token(skill_text, st)
        assert re.search(rf"{st}[^\n]{{0,60}}\b{count}\b", skill_text), (st, count)


def test_both_driven_ids_are_mentioned():
    text = _combined()
    missing = _missing(text, STRATEGY_TRIGGER_DRIVEN_IDS)
    assert not missing
    assert "firstDrivenId" in text and "secondDrivenId" in text


def test_close_position_is_described_as_boolean():
    text = _combined()
    assert "closePosition" in text
    forward = re.search(
        r"closePosition.{0,160}(boolean|bool)", text, re.IGNORECASE | re.DOTALL
    )
    backward = re.search(
        r"(boolean|bool).{0,160}closePosition", text, re.IGNORECASE | re.DOTALL
    )
    assert forward or backward


def test_strategy_leg_description_states_reduce_only_and_client_order_id():
    from aster_mcp.simple_server import _STRATEGY_SUB_ORDERS_DESCRIPTION

    assert "reduceOnly" in _STRATEGY_SUB_ORDERS_DESCRIPTION
    assert "clientOrderId" in _STRATEGY_SUB_ORDERS_DESCRIPTION


def test_skill_states_reduce_only_requirement_for_quantity_legs():
    text = _combined()
    assert "reduceOnly" in text
    assert re.search(
        r"STOP_MARKET.{0,120}reduceOnly", text, re.IGNORECASE | re.DOTALL
    )
