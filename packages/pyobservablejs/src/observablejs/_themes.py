"""Notebook Kit theme names and validation."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, get_args

from .types import NotebookTheme, Theme

NOTEBOOK_THEMES: tuple[NotebookTheme, ...] = get_args(NotebookTheme)

_THEME_NAMES = frozenset(NOTEBOOK_THEMES)
_LIGHT_DARK_RE = re.compile(r"^light-dark\(([\w-]+),\s*([\w-]+)\)$")


def normalize_theme(value: Any) -> Theme | None:
    """Return a validated Notebook Kit theme, or None to follow the host."""

    if value is None:
        return None
    if isinstance(value, str):
        return _normalize_theme_name(value)
    if isinstance(value, Mapping):
        keys = set(value)
        if keys != {"light", "dark"}:
            raise ValueError("theme mapping must contain exactly 'light' and 'dark'")
        return {
            "light": _normalize_theme_name(value["light"]),
            "dark": _normalize_theme_name(value["dark"]),
        }
    raise TypeError(
        "theme must be a Notebook Kit theme name or a mapping with 'light' and 'dark'"
    )


def serialize_theme(theme: Theme) -> str:
    """Return the Notebook Kit HTML theme attribute value."""

    if isinstance(theme, Mapping):
        return f"light-dark({theme['light']}, {theme['dark']})"
    return theme


def deserialize_theme_attribute(value: str | None) -> Theme | None:
    """Parse the Notebook Kit HTML theme attribute."""

    theme = (value or "").strip().lower()
    if not theme:
        return None
    match = _LIGHT_DARK_RE.match(theme)
    if match:
        light, dark = match.groups()
        return {
            "light": _normalize_theme_name(light),
            "dark": _normalize_theme_name(dark),
        }
    return _normalize_theme_name(theme)


def _normalize_theme_name(value: Any) -> NotebookTheme:
    if not isinstance(value, str):
        raise TypeError("theme name must be a string")
    theme = value.strip().lower()
    if theme not in _THEME_NAMES:
        raise ValueError(f"Unsupported Notebook Kit theme: {value!r}")
    return theme
