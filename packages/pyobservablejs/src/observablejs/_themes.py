"""Notebook Kit theme names and validation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, get_args

from .types import NotebookTheme, Theme

NOTEBOOK_THEMES: tuple[NotebookTheme, ...] = get_args(NotebookTheme)

_THEME_NAMES = frozenset(NOTEBOOK_THEMES)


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


def _normalize_theme_name(value: Any) -> NotebookTheme:
    if not isinstance(value, str):
        raise TypeError("theme name must be a string")
    theme = value.strip().lower()
    if theme not in _THEME_NAMES:
        raise ValueError(f"Unsupported Notebook Kit theme: {value!r}")
    return theme
