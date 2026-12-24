"""Shape checks for JSON values that the notebook runtime sends."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

_MAX_SAFE_INTEGER = (1 << 53) - 1


def wire_object(
    value: object, required: set[str], optional: set[str] | frozenset[str] = frozenset()
) -> Mapping[str, Any]:
    if (
        not isinstance(value, Mapping)
        or not required <= set(value)
        or set(value) - required - optional
    ):
        raise ValueError("Notebook response has an invalid object shape")
    return cast(Mapping[str, Any], value)


def wire_string(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("Notebook response requires a string")
    return value


def optional_string(value: object) -> str | None:
    return None if value is None else wire_string(value)


def wire_bool(value: object) -> bool:
    if type(value) is not bool:
        raise TypeError("Notebook response requires a boolean")
    return value


def wire_integer(value: object) -> int:
    if type(value) is not int or not 0 <= value <= _MAX_SAFE_INTEGER:
        raise ValueError("Notebook response requires a non-negative safe integer")
    return value


def wire_sequence(value: object) -> Sequence[Any]:
    if not isinstance(value, list | tuple):
        raise TypeError("Notebook response requires a list")
    return value


def wire_strings(value: object) -> tuple[str, ...]:
    return tuple(wire_string(item) for item in wire_sequence(value))
