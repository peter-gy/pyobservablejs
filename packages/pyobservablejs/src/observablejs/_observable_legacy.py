"""Adapt classic Observable node records to Notebook Kit cell inputs."""

from __future__ import annotations

import datetime as _dt
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from ._attachment_names import attachment_name
from ._cell_ids import _MAX_SAFE_CELL_ID, _CellIdAllocator, _is_safe_cell_id
from ._cells import NotebookCellSpec
from ._files import FileAttachment
from ._identifiers import is_js_identifier
from .types import (
    ObservableFile as ObservableFileRecord,
)
from .types import (
    ObservableNode as ObservableNodeRecord,
)

_ASCII_INTEGER_RE = re.compile(r"[+-]?[0-9]+")
_HOSTED_DATABASE_TYPES = frozenset({"DatabaseClient", "database"})


ObservableNodeInput = ObservableNodeRecord | Mapping[str, Any]
ObservableFileInput = ObservableFileRecord | Mapping[str, Any]


@dataclass(frozen=True)
class ObservableNode:
    index: int
    id: int
    mode: str
    value: object
    name: str | None
    pinned: bool
    hidden: bool
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class DataSource:
    """The cell, file, or hosted database that a data node reads."""

    name: str
    type: str


def observable_nodes_to_cells(
    nodes: Sequence[ObservableNodeInput],
) -> list[NotebookCellSpec]:
    """Convert ObservableHQ document nodes to Notebook Kit cell specs, one for each."""

    return [_lower_node(node) for node in _normalize_nodes(nodes)]


def observable_files_to_attachments(
    files: Sequence[ObservableFileInput] | None,
) -> dict[str, FileAttachment]:
    """Convert ObservableHQ file records to frontend FileAttachment records."""

    return _files_to_attachments(files)


def _normalize_nodes(nodes: Sequence[ObservableNodeInput]) -> list[ObservableNode]:
    records: list[tuple[ObservableNodeInput, int, int | None]] = []
    reserved: set[int] = set()
    for index, node in enumerate(nodes):
        if not isinstance(node, Mapping):
            raise TypeError("Observable document node must be an object")
        cell_id = _explicit_node_id(node.get("id"))
        records.append((node, index, cell_id))
        if cell_id is not None:
            reserved.add(cell_id)

    allocator = _CellIdAllocator(reserved)
    normalized: list[ObservableNode] = []
    for node, index, cell_id in records:
        if cell_id is None:
            cell_id = allocator.allocate()
        normalized.append(_normalize_node(node, index, cell_id))
    return normalized


def _normalize_node(
    node: ObservableNodeInput,
    index: int,
    cell_id: int,
) -> ObservableNode:
    raw = dict(node)
    mode = raw.get("mode") or "js"
    if not isinstance(mode, str):
        mode = str(mode)
    return ObservableNode(
        index=index,
        id=cell_id,
        mode=mode,
        value=raw.get("value"),
        name=_valid_cell_name(raw.get("name")),
        pinned=raw.get("pinned") is True,
        hidden=raw.get("hidden") is True,
        raw=raw,
    )


def _lower_node(node: ObservableNode) -> NotebookCellSpec:
    if node.mode == "table":
        return _table_node_to_cell(node)
    if node.mode == "chart":
        return _chart_node_to_cell(node)
    return _code_node_to_cell(node)


def _code_node_to_cell(node: ObservableNode) -> NotebookCellSpec:
    cell: dict[str, Any] = {
        "id": node.id,
        "value": "" if node.value is None else str(node.value),
        # ObservableHQ hosted notebooks label OJS cells as "js". Notebook Kit
        # reserves "js" for ES modules, so imported cells keep OJS semantics.
        "mode": "ojs" if node.mode == "js" else node.mode,
    }
    if node.name is not None:
        cell["key"] = node.name
    _copy_visibility_attrs(cell, node)
    if node.mode == "sql" and _data_display_mode(node.raw.get("data")) == "none":
        cell["hidden"] = True
    if node.mode in {"dot", "html", "md", "sql", "tex"} and node.name is not None:
        cell["output"] = node.name
    if node.mode == "sql" and (database := _sql_database(node)) is not None:
        cell["database"] = database
    for key in ("database", "format", "output"):
        value = node.raw.get(key)
        if value is not None and key not in cell:
            cell[key] = value
    return cast(NotebookCellSpec, cell)


def _sql_database(node: ObservableNode) -> str | None:
    """Return the ``database`` attribute that names the data source of a SQL cell."""

    database = node.raw.get("database")
    if isinstance(database, str) and database:
        return f"var:{database}"
    source = _data_source(node)
    if source is None:
        return None
    if source.type == "FileAttachment":
        return f"file:{source.name}"
    if source.type in _HOSTED_DATABASE_TYPES:
        return source.name
    return f"var:{source.name}" if is_js_identifier(source.name) else None


def _data_source(node: ObservableNode) -> DataSource | None:
    data = node.raw.get("data")
    source = data.get("source") if isinstance(data, Mapping) else None
    if not isinstance(source, Mapping):
        return None
    name, source_type = source.get("name"), source.get("type")
    if not isinstance(name, str) or not name:
        return None
    return DataSource(name, source_type if isinstance(source_type, str) else "cell")


def _table_node_to_cell(node: ObservableNode) -> NotebookCellSpec:
    data = node.raw.get("data")
    raw_operations = data.get("operations") if isinstance(data, Mapping) else None
    operations: dict[str, Any] = {
        "from": {"table": None},
        "select": {"columns": None},
        "filter": [],
        "sort": [],
        "slice": {"from": None, "to": None},
        **(dict(raw_operations) if isinstance(raw_operations, Mapping) else {}),
    }
    statements = [f"const _operations = {_json_literal(operations)};"]
    for filter_index, filter_spec in enumerate(operations["filter"]):
        for operand_index, operand in enumerate(filter_spec.get("operands", [])):
            if operand.get("type") == "date":
                statements.append(
                    f"_operations.filter[{filter_index}].operands[{operand_index}].value = "
                    f"new Date({_json_literal(operand.get('value'))});"
                )
    for index, derive in enumerate(operations.get("derive", [])):
        expression = derive.get("value")
        if not isinstance(expression, str):
            raise TypeError(
                "Observable table derived column value must be an expression"
            )
        statements.append(
            f"_operations.derive[{index}].value = (row) => (\n{expression}\n);"
        )
    source = _data_source(node)
    arguments = [_source_expression(source), "_operations", "invalidation"]
    if source is not None and source.type == "cell":
        arguments.append(_json_literal(source.name))
    statements += [
        f"const _rows = await __query({', '.join(arguments)});",
        # A database streams its rows as an async iterator of growing arrays.
        (
            "for await (const _page of Array.isArray(_rows) ? [_rows] : _rows) "
            "yield Inputs.table(_page, {columns: _page.schema "
            "&& Array.from(new Set(_page.schema.map(({name}) => name)))});"
        ),
    ]
    value = "{\n" + "\n".join(statements) + "\n}"
    cell = _data_cell(
        node, value if node.name is None else f"viewof {node.name} = {value}"
    )
    if _data_display_mode(node.raw.get("data")) == "none":
        cell["hidden"] = True
    return cast(NotebookCellSpec, cell)


def _chart_node_to_cell(node: ObservableNode) -> NotebookCellSpec:
    channels, options = _chart_options(node.raw.get("data"))
    value = "undefined"
    if channels:
        source = _chart_source_expression(_data_source(node))
        value = (
            f"Plot.auto(await {source}, {_json_literal(channels)})"
            f".plot({_json_literal(options) if options else ''})"
        )
    return cast(
        NotebookCellSpec,
        _data_cell(node, value if node.name is None else f"{node.name} = {value}"),
    )


def _data_cell(node: ObservableNode, value: str) -> dict[str, Any]:
    cell: dict[str, Any] = {"id": node.id, "value": value, "mode": "ojs"}
    if node.name is not None:
        cell["key"] = node.name
    _copy_visibility_attrs(cell, node)
    return cell


def _copy_visibility_attrs(cell: dict[str, Any], node: ObservableNode) -> None:
    if node.pinned:
        cell["pinned"] = True
    if node.hidden:
        cell["hidden"] = True


def _source_expression(source: DataSource | None) -> str:
    if source is None:
        return "[]"
    if source.type == "FileAttachment":
        return f"FileAttachment({_json_literal(source.name)})"
    if source.type in _HOSTED_DATABASE_TYPES:
        return f"DatabaseClient({_json_literal(source.name)})"
    if is_js_identifier(source.name):
        return source.name
    raise ValueError(
        "Observable data node cell source must be a JavaScript identifier: "
        f"{source.name!r}"
    )


def _chart_source_expression(source: DataSource | None) -> str:
    expression = _source_expression(source)
    if source is None or source.type != "FileAttachment":
        return expression
    lower = source.name.lower()
    if lower.endswith((".csv", ".tsv")):
        return f'{expression}.{lower[-3:]}({{typed: "auto"}})'
    if lower.endswith((".arrow", ".parquet")):
        return f"{expression}.{lower.rsplit('.', 1)[-1]}()"
    return f"{expression}.json()"


def _chart_options(data: object) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the channels for ``Plot.auto`` and the options for ``Plot.plot``."""

    config = data.get("config") if isinstance(data, Mapping) else None
    if not isinstance(config, Mapping):
        raise TypeError("Observable chart node config must be an object")
    channels = {
        name: channel
        for name in ("x", "y", "fx", "fy", "mark", "color", "size")
        if (channel := _chart_channel(config.get(name))) is not None
    }
    options = config.get("options")
    return channels, dict(options) if isinstance(options, Mapping) else {}


def _chart_channel(value: object) -> Any:
    if not isinstance(value, Mapping) or value.get("type") not in {"field", "constant"}:
        return None
    if value.get("reduce") is not None:
        return {"value": value.get("value"), "reduce": value["reduce"]}
    return value.get("value")


def _data_display_mode(data: object) -> str | None:
    if not isinstance(data, Mapping):
        return None
    data_map = cast(Mapping[str, Any], data)
    display = data_map.get("display")
    if not isinstance(display, Mapping):
        return None
    display_map = cast(Mapping[str, Any], display)
    mode = display_map.get("mode")
    return mode if isinstance(mode, str) else None


def _valid_cell_name(value: object) -> str | None:
    if isinstance(value, str) and is_js_identifier(value):
        return value
    return None


def _json_literal(value: object) -> str:
    def mapping_default(item: object) -> dict[Any, Any]:
        if isinstance(item, Mapping):
            return dict(item)
        raise TypeError(f"{type(item).__name__} is not JSON serializable")

    return json.dumps(value, ensure_ascii=False, default=mapping_default)


def _explicit_node_id(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        if not _ASCII_INTEGER_RE.fullmatch(value):
            return None
        sign = value[0] if value[0] in "+-" else ""
        digits = value[len(sign) :].lstrip("0")
        if sign == "-" or not digits:
            return None
        maximum = str(_MAX_SAFE_CELL_ID)
        if len(digits) > len(maximum) or (
            len(digits) == len(maximum) and digits > maximum
        ):
            raise ValueError(
                f"ObservableHQ cell id must be between 1 and {_MAX_SAFE_CELL_ID}"
            )
        value = int(digits)
    if not isinstance(value, int) or value <= 0:
        return None
    if not _is_safe_cell_id(value):
        raise ValueError(
            f"ObservableHQ cell id must be between 1 and {_MAX_SAFE_CELL_ID}"
        )
    return value


def _files_to_attachments(
    files: Sequence[ObservableFileInput] | None,
) -> dict[str, FileAttachment]:
    if files is None:
        return {}
    attachments: dict[str, FileAttachment] = {}
    for item in files:
        if not isinstance(item, Mapping):
            continue
        item = dict(item)
        name = item.get("name")
        url = item.get("download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        info: FileAttachment = {"url": url}
        mime_type = item.get("mime_type")
        size = item.get("size")
        create_time = item.get("create_time")
        if isinstance(mime_type, str):
            info["mimeType"] = mime_type
        if isinstance(size, int):
            info["size"] = size
        if isinstance(create_time, str):
            last_modified = _iso_timestamp_ms(create_time)
            if last_modified is not None:
                info["lastModified"] = last_modified
        attachments[attachment_name(name)] = info
    return attachments


def _iso_timestamp_ms(value: str) -> int | None:
    try:
        parsed = _dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return int(parsed.timestamp() * 1000)
