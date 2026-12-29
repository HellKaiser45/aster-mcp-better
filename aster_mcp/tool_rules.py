"""Generalised validation helpers for consolidated MCP tools.

Same discipline as ``order_rules.py``: every rejection raises an error that
names the offending parameter, the allowed set, a hint and ``retryable``.
Consolidated tools use these helpers to validate their discriminator
combinations before dispatching to an implementation method.

Error shape (see plan section 4.6)::

    {"error": "INVALID_SCOPE",
     "param": "scope",
     "allowed": ["ID", "CLIENT_ID", "LIST", "SYMBOL_ALL", "ALL", "STRATEGY"],
     "hint": "use one of ID, CLIENT_ID, ...",
     "retryable": true}
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple


class ToolSpecError(ValueError):
    """Raised when a consolidated tool gets an invalid discriminator combo."""

    def __init__(
        self,
        code: str,
        param: str,
        reason: str,
        *,
        allowed: Optional[Iterable[Any]] = None,
        hint: Optional[str] = None,
        retryable: bool = True,
    ) -> None:
        self.code = code
        self.param = param
        self.allowed = (
            tuple(str(a) for a in allowed) if allowed is not None else None
        )
        self.hint = hint
        self.retryable = retryable
        parts = [f"{param}: {reason}"]
        if self.allowed:
            parts.append("allowed: " + ", ".join(self.allowed))
        if hint:
            parts.append("hint: " + hint)
        parts.append("retryable: " + ("true" if retryable else "false"))
        super().__init__("; ".join(parts))

    @property
    def payload(self) -> Dict[str, Any]:
        return {
            "error": self.code,
            "param": self.param,
            "allowed": list(self.allowed) if self.allowed is not None else None,
            "hint": self.hint,
            "retryable": self.retryable,
        }


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def choice(
    param: str,
    value: Any,
    allowed: Sequence[str],
    *,
    default: Optional[str] = None,
    code: Optional[str] = None,
    hint: Optional[str] = None,
) -> str:
    """Validate a discriminator against ``allowed`` and return its upper form."""
    allowed_t = tuple(str(a) for a in allowed)
    if value is None:
        if default is not None:
            return default
        raise ToolSpecError(
            code or f"MISSING_{param.upper()}",
            param,
            "is required",
            allowed=allowed_t,
            hint=hint or f"set {param} to one of {', '.join(allowed_t)}",
        )
    norm = value.strip().upper() if isinstance(value, str) else value
    if norm not in allowed_t:
        raise ToolSpecError(
            code or f"INVALID_{param.upper()}",
            param,
            f"invalid value {value!r}",
            allowed=allowed_t,
            hint=hint or f"use one of {', '.join(allowed_t)}",
        )
    return str(norm)


def require(
    value: Any,
    param: str,
    *,
    code: Optional[str] = None,
    hint: Optional[str] = None,
) -> Any:
    if _is_blank(value):
        raise ToolSpecError(
            code or f"MISSING_{param.upper()}",
            param,
            "is required",
            allowed=None,
            hint=hint or f"supply {param}",
        )
    return value


def require_params(
    names: Iterable[str],
    values: Mapping[str, Any],
    *,
    code: Optional[str] = None,
    hint: Optional[str] = None,
) -> None:
    for name in names:
        if _is_blank(values.get(name)):
            raise ToolSpecError(
                code or f"MISSING_{name.upper()}",
                name,
                "is required",
                allowed=None,
                hint=hint or f"supply {name}",
            )


def require_one_of(
    names: Sequence[str],
    values: Mapping[str, Any],
    *,
    code: Optional[str] = None,
    hint: Optional[str] = None,
) -> str:
    present = [n for n in names if not _is_blank(values.get(n))]
    if len(present) != 1:
        joined = ", ".join(names)
        raise ToolSpecError(
            code or "SELECTOR_REQUIRED",
            "|".join(names),
            f"provide exactly one of {joined}; got {', '.join(present) or 'none'}",
            allowed=tuple(names),
            hint=hint or f"provide exactly one of {joined}",
        )
    return present[0]


def forbid_all(
    names: Iterable[str],
    values: Mapping[str, Any],
    *,
    code: Optional[str] = None,
    hint: Optional[str] = None,
) -> None:
    present = [n for n in names if not _is_blank(values.get(n))]
    if present:
        raise ToolSpecError(
            code or "PARAM_FORBIDDEN",
            present[0],
            "is not allowed for this operation",
            hint=hint or f"remove {present[0]}",
        )
