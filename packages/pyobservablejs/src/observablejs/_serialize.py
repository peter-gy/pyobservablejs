"""Serialize Python-authored notebooks to Observable Notebook Kit HTML."""

from __future__ import annotations

import html as _html
import json
import re
from collections.abc import Mapping
from typing import Any, Literal

from ._themes import serialize_theme
from .types import CellMode

Mode = CellMode
RuntimeProfile = Literal["notebook-kit", "observable"]

RUNTIME_PROFILE_ATTRIBUTE = "data-pyobservablejs-runtime-profile"
ORIGIN_ATTRIBUTE = "data-pyobservablejs-origin"
CELL_KEY_ATTRIBUTE = "data-pyobservablejs-key"

SCRIPT_TYPES = {
    "js": "module",
    "ts": "text/x-typescript",
    "tsx": "text/x-tsx",
    "ojs": "application/vnd.observable.javascript",
    "md": "text/markdown",
    "html": "text/html",
    "tex": "application/x-tex",
    "dot": "text/vnd.graphviz",
    "sql": "application/sql",
    "sql.view": "application/sql+view",
    "node": "application/vnd.node.javascript",
    "python": "text/x-python",
    "r": "text/x-r",
}


def serialize(
    spec: Mapping[str, Any],
    *,
    runtime_profile: RuntimeProfile = "notebook-kit",
    origin: Mapping[str, Any] | None = None,
) -> str:
    """Render a Notebook Kit HTML document from the Python cell spec."""

    notebook_attrs = []
    if (theme := spec.get("theme")) is not None:
        notebook_attrs.append(f'theme="{serialize_theme(theme)}"')
    if runtime_profile == "observable":
        notebook_attrs.append(f'{RUNTIME_PROFILE_ATTRIBUTE}="observable"')
    if origin:
        notebook_attrs.append(
            f'{ORIGIN_ATTRIBUTE}="{_html.escape(json.dumps(dict(origin)), quote=True)}"'
        )
    parts = [
        "<!doctype html>",
        f"<{' '.join(['notebook', *notebook_attrs])}>",
        f"  <title>{_html.escape(str(spec.get('title', 'Untitled')))}</title>",
    ]
    for item in spec.get("cells", []):
        parts.append(_serialize_cell(item))
    parts.append("</notebook>")
    return "\n".join(parts) + "\n"


def _serialize_cell(item: Mapping[str, Any]) -> str:
    mode = item.get("mode", "js")
    script_type = SCRIPT_TYPES.get(mode)
    if script_type is None:
        raise ValueError(f"Unsupported Observable cell mode: {mode!r}")
    attrs = [f'id="{int(item["id"])}"', f'type="{script_type}"']
    key = item.get("key")
    if key is not None:
        attrs.append(f'{CELL_KEY_ATTRIBUTE}="{_html.escape(str(key), quote=True)}"')
    for key in ("pinned", "hidden"):
        if item.get(key):
            attrs.append(f'{key}=""')
    for key in ("database", "format", "output", "since"):
        value = item.get(key)
        if value is not None:
            attrs.append(f'{key}="{_html.escape(str(value), quote=True)}"')
    value = re.sub(
        r"<(?=\\*/script(?:\s|>))",
        r"<\\",
        str(item.get("value", "")),
        flags=re.IGNORECASE,
    )
    indented = "\n".join(f"    {line}" for line in re.split(r"\r\n?|\n", value))
    return f"  <script {' '.join(attrs)}>\n{indented}\n  </script>"
