"""Descriptions of evaluated values and the payloads of explicit reads."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from ._wire import (
    optional_string,
    wire_integer,
    wire_object,
    wire_sequence,
    wire_string,
)

if TYPE_CHECKING:
    from ._notebook import Notebook
    from ._notebook_cells import NotebookCell

ReadFormat = Literal["arrow", "html", "python"]


@dataclasses.dataclass(frozen=True)
class ColumnInfo:
    """One dataset column and its native or inferred type."""

    name: str
    type: str
    nullable: bool | None


@dataclasses.dataclass(frozen=True)
class DataDescription:
    """The shape of an evaluated value.

    Values other than datasets report their JavaScript ``kind`` and no rows.
    ``schema_source`` is ``"native"`` for declared column types and
    ``"sampled"`` for types inferred from ``sampled_rows`` rows.
    """

    kind: str
    row_count: int | None = None
    columns: tuple[ColumnInfo, ...] = ()
    schema_source: Literal["native", "sampled"] | None = None
    sampled_rows: int = 0

    @property
    def schema(self) -> Mapping[str, str]:
        """Column types by column name."""

        return MappingProxyType({column.name: column.type for column in self.columns})


@dataclasses.dataclass(frozen=True)
class DatasetInfo(DataDescription):
    """A dataset that one evaluation produced, at one revision of its value."""

    cell: NotebookCell = dataclasses.field(kw_only=True)
    name: str | None = dataclasses.field(kw_only=True)
    revision: int = dataclasses.field(kw_only=True)
    generation: str = dataclasses.field(kw_only=True)
    _owner: object = dataclasses.field(kw_only=True, repr=False, compare=False)


_DATASET_FIELDS = {"kind", "rowCount", "columns", "schemaSource", "sampledRows"}


def _description_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    if raw["kind"] not in {"arrow", "arquero", "rows", "array"} or raw[
        "schemaSource"
    ] not in {"native", "sampled"}:
        raise ValueError(
            "Notebook response has an invalid dataset kind or schema source"
        )
    columns = []
    for item in wire_sequence(raw["columns"]):
        column = wire_object(item, {"name", "type", "nullable"})
        if column["nullable"] is not None and type(column["nullable"]) is not bool:
            raise ValueError("Column nullable must be a boolean or None")
        columns.append(
            ColumnInfo(
                wire_string(column["name"]),
                wire_string(column["type"]),
                column["nullable"],
            )
        )
    return {
        "kind": raw["kind"],
        "row_count": wire_integer(raw["rowCount"]),
        "columns": tuple(columns),
        "schema_source": raw["schemaSource"],
        "sampled_rows": wire_integer(raw["sampledRows"]),
    }


def decode_description(value: object) -> DataDescription:
    raw = wire_object(value, {"kind", "dataset"})
    if raw["dataset"] is None:
        return DataDescription(wire_string(raw["kind"]))
    return DataDescription(
        **_description_fields(wire_object(raw["dataset"], _DATASET_FIELDS))
    )


def decode_datasets(
    value: object, notebook: Notebook, generation: str, owner: object
) -> tuple[DatasetInfo, ...]:
    datasets = []
    for item in wire_sequence(value):
        raw = wire_object(item, _DATASET_FIELDS | {"cell", "name", "revision"})
        datasets.append(
            DatasetInfo(
                **_description_fields(raw),
                cell=_cell(notebook, raw["cell"]),
                name=optional_string(raw["name"]),
                revision=wire_integer(raw["revision"]),
                generation=generation,
                _owner=owner,
            )
        )
    return tuple(datasets)


def decode_read(value: object, notebook: Notebook, buffers: Sequence[bytes]) -> object:
    """Validate one read response and return its bytes or detached Python value."""

    from ._variables import deserialize_value

    raw = wire_object(
        value,
        {"cell", "name", "revision", "format"},
        {"data", "dataset", "mimeType", "binary"},
    )
    if raw["cell"] is not None:
        _cell(notebook, raw["cell"])
    optional_string(raw["name"])
    wire_integer(raw["revision"])
    if raw["format"] not in {"rows", "arrow", "json", "bytes", "html"}:
        raise ValueError("Notebook response has an invalid read format")
    if raw.get("binary") is True:
        if (
            len(buffers) != 1
            or "data" in raw
            or raw["format"] not in {"arrow", "bytes"}
        ):
            raise ValueError("Binary reads require one buffer")
        return buffers[0]
    if "data" not in raw or buffers or raw["format"] in {"arrow", "bytes"}:
        raise ValueError("Notebook read has an invalid payload")
    return deserialize_value(raw["data"])


def _cell(notebook: Notebook, value: object) -> NotebookCell:
    index = wire_integer(value)
    if index >= len(notebook.cells):
        raise ValueError("Notebook response references an unknown cell")
    return notebook.cells[index]
