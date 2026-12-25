"""Serialize Python values for Observable JavaScript variables.

Python sends variables through widget or server transports as JSON. Plain values
stay normal JSON. Values that need a browser-side type use
``__observablejs_type__`` tags that ``packages/protocol/src/values.ts`` revives
before the OJS runtime evaluates cells.
"""

from __future__ import annotations

import base64
import datetime as _dt
import math
import re
import sys
import types
from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any

from .types import BrowserErrorValue


def freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return types.MappingProxyType(
            {key: freeze_value(item) for key, item in value.items()}
        )
    if isinstance(value, list | tuple):
        return tuple(freeze_value(item) for item in value)
    if isinstance(value, set | frozenset):
        return frozenset(freeze_value(item) for item in value)
    return value


class VariableSnapshot(Mapping[str, object]):
    """Read-only Python values of serialized variables, each decoded on first use."""

    def __init__(
        self, wire: Mapping[str, Any], previous: VariableSnapshot | None = None
    ) -> None:
        self._wire = wire
        self._values: dict[str, object] = {}
        if previous is not None:
            self._values = {
                name: value
                for name, value in previous._values.items()
                if name in wire and wire[name] is previous._wire[name]
            }

    def __getitem__(self, name: str) -> object:
        if name not in self._values:
            self._values[name] = freeze_value(deserialize_value(self._wire[name]))
        return self._values[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._wire)

    def __len__(self) -> int:
        return len(self._wire)

    def __repr__(self) -> str:
        return repr(dict(self))


TYPE_KEY = "__observablejs_type__"
_MAX_SAFE_JS_INTEGER = 9_007_199_254_740_991
_JSON_SCALAR_TYPES = frozenset({type(None), bool, int, float, str})

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
RESERVED_VARIABLE_NAMES = frozenset(
    {
        "Arrow",
        "DOM",
        "DatabaseClient",
        "DuckDBClient",
        "FileAttachment",
        "Files",
        "Generators",
        "Inputs",
        "Interpreter",
        "L",
        "Mutable",
        "Plot",
        "Promises",
        "React",
        "ReactDOM",
        "SQLite",
        "SQLiteDatabaseClient",
        "_",
        "__ojs_observer",
        "aapl",
        "alphabet",
        "aq",
        "cars",
        "citywages",
        "d3",
        "dark",
        "diamonds",
        "document",
        "dot",
        "duckdb",
        "echarts",
        "flare",
        "htl",
        "html",
        "industries",
        "invalidation",
        "mapboxgl",
        "md",
        "mermaid",
        "miserables",
        "now",
        "olympians",
        "penguins",
        "pizza",
        "sql",
        "svg",
        "tex",
        "topojson",
        "vl",
        "visibility",
        "weather",
        "width",
    }
)
OBSERVABLE_RESERVED_VARIABLE_NAMES = frozenset({"__query", "require", "resolve"})


def prepare_variables(
    values: Mapping[str, Any] | None,
    *,
    reserved_names: Collection[str] = (),
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return replayable Python values and their serialized wire snapshot."""

    if values is None:
        return {}, {}
    if not isinstance(values, Mapping):
        raise TypeError(
            "variables must be a mapping of JavaScript identifier names to values"
        )
    prepared: dict[str, Any] = {}
    serialized: dict[str, Any] = {}
    for name, value in values.items():
        validate_variable_name(name, reserved_names=reserved_names)
        prepared_value = _materialize_iterators(value)
        prepared[name] = prepared_value
        serialized[name] = serialize_value(prepared_value)
    return prepared, serialized


def _materialize_iterators(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _materialize_iterators(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_materialize_iterators(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_materialize_iterators(item) for item in value)
    if isinstance(value, Iterator):
        return [_materialize_iterators(item) for item in value]

    return value


def same_wire_value(left: Any, right: Any) -> bool:
    """Compare serialized values using JavaScript value categories."""

    if left is right:
        return True
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, int | float) and isinstance(right, int | float):
        left_number = float(left)
        right_number = float(right)
        if math.isnan(left_number) or math.isnan(right_number):
            return math.isnan(left_number) and math.isnan(right_number)
        if left_number == 0 and right_number == 0:
            return math.copysign(1, left_number) == math.copysign(1, right_number)
        return left_number == right_number
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        # Python's own comparison finds a difference in a long column quickly.
        return left == right and all(
            same_wire_value(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=True)
        )
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            same_wire_value(left[key], right[key]) for key in left
        )
    return bool(left == right)


def validate_variable_name(
    name: object,
    *,
    reserved_names: Collection[str] = (),
) -> str:
    if not isinstance(name, str) or not _is_identifier(name):
        raise ValueError(f"Invalid Observable variable name: {name!r}")
    if name in RESERVED_VARIABLE_NAMES or name in reserved_names:
        raise ValueError(
            f"Reserved Observable runtime name: {name!r}. Choose another name"
        )
    return name


def _is_identifier(name: str) -> bool:
    # Python and JavaScript build names from the same Unicode classes. Only
    # JavaScript also accepts a dollar sign.
    return name.replace("$", "_").isidentifier()


def serialize_value(value: Any) -> Any:
    """Convert one Python value into the JSON-compatible wire format."""

    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        if abs(value) <= _MAX_SAFE_JS_INTEGER:
            return value
        return {TYPE_KEY: "bigint", "value": str(value)}
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        if math.isnan(value):
            return {TYPE_KEY: "number", "value": "NaN"}
        return {TYPE_KEY: "number", "value": "Infinity" if value > 0 else "-Infinity"}
    if isinstance(value, _dt.datetime | _dt.date):
        return {TYPE_KEY: "datetime", "value": value.isoformat()}
    if isinstance(value, bytes | bytearray | memoryview):
        data = bytes(value)
        return {
            TYPE_KEY: "bytes",
            "value": base64.standard_b64encode(data).decode("ascii"),
        }

    columns = _try_dataframe_columns(value)
    if columns is not None:
        return {
            TYPE_KEY: "table",
            "length": len(value),
            "columns": [_serialize_column(str(name), items) for name, items in columns],
        }

    series = _try_series_values(value)
    if series is not None:
        return serialize_value(series)

    numpy_value = _try_numpy_value(value)
    if numpy_value is not _MISSING:
        return serialize_value(numpy_value)

    if isinstance(value, Mapping):
        serialized = {str(k): serialize_value(v) for k, v in value.items()}
        if TYPE_KEY in serialized:
            return {TYPE_KEY: "object", "value": serialized}
        return serialized
    if isinstance(value, Iterable):
        items = list(value)
        return items if _is_json(items) else [serialize_value(v) for v in items]

    raise TypeError(f"Value of type {type(value).__name__!r} is not serializable")


def _serialize_column(name: str, values: list[Any]) -> dict[str, Any]:
    """Return one table column, whose type tells the browser what to revive."""

    if _is_json(values):
        return {"name": name, "type": "json", "values": values}
    kinds = set(map(type, values)) - {type(None)}
    if all(issubclass(kind, _dt.date) for kind in kinds):
        dates = [None if value is None else value.isoformat() for value in values]
        return {"name": name, "type": "datetime", "values": dates}
    return {
        "name": name,
        "type": "tagged",
        "values": [serialize_value(value) for value in values],
    }


def _is_json(values: list[Any]) -> bool:
    """Whether JSON carries every item without a type tag."""

    kinds = set(map(type, values))
    if not kinds <= _JSON_SCALAR_TYPES:
        return False
    integers = _of_type(values, int, kinds)
    if integers and not (
        -_MAX_SAFE_JS_INTEGER <= min(integers) and max(integers) <= _MAX_SAFE_JS_INTEGER
    ):
        return False
    return all(map(math.isfinite, _of_type(values, float, kinds)))


def _of_type(values: list[Any], kind: type, kinds: set[type]) -> list[Any]:
    if kinds == {kind}:
        return values
    return [value for value in values if type(value) is kind] if kind in kinds else []


def deserialize_value(value: Any) -> Any:
    """Convert browser wire values into Python-facing values.

    Dates, bytes, array buffers, typed arrays, bigints, maps, sets, files, and
    blobs are decoded to Python values or metadata. DOM elements and functions
    become readable strings. Error values become ``BrowserErrorValue`` records.
    Other browser-only values become summaries or plain dictionaries.
    """

    # Exact JSON scalar types are immutable; subclasses retain mapping checks.
    if type(value) in _JSON_SCALAR_TYPES:
        return value
    if isinstance(value, list):
        return [deserialize_value(item) for item in value]
    if not isinstance(value, Mapping):
        return value

    tag = value.get(TYPE_KEY)
    if tag is None:
        return {key: deserialize_value(item) for key, item in value.items()}
    if tag == "undefined":
        return None
    if tag == "number":
        raw = str(value.get("value"))
        if raw == "NaN":
            return math.nan
        if raw == "Infinity":
            return math.inf
        if raw == "-Infinity":
            return -math.inf
        return float(raw)
    if tag == "bigint":
        return int(str(value.get("value")))
    if tag == "datetime":
        raw = str(value.get("value"))
        try:
            if _DATE_RE.fullmatch(raw):
                return _dt.date.fromisoformat(raw)
            return _dt.datetime.fromisoformat(raw)
        except ValueError:
            return raw
    if tag == "bytes" or tag == "arraybuffer":
        return base64.standard_b64decode(str(value.get("value")))
    if tag == "typedarray":
        return base64.standard_b64decode(str(value.get("value")))
    if tag == "element":
        return f"<{value.get('value')}>"
    if tag == "function":
        return f"[Function {value.get('value')}]"
    if tag == "error":
        return BrowserErrorValue(
            name=str(value.get("name") or "Error"),
            message=str(value.get("message") or ""),
        )
    if tag == "regexp":
        return str(value.get("value"))
    if tag == "summary":
        return str(value.get("value"))
    if tag == "file":
        return {
            "name": value.get("name"),
            "size": value.get("size"),
            "mime_type": value.get("mimeType"),
        }
    if tag == "blob":
        return {"size": value.get("size"), "mime_type": value.get("mimeType")}
    if tag == "reference":
        return f"[Circular reference {value.get('value')}]"
    if tag == "object":
        raw = value.get("value")
        if isinstance(raw, Mapping):
            return {key: deserialize_value(item) for key, item in raw.items()}
        return deserialize_value(raw)
    if tag == "map" and isinstance(value.get("value"), list):
        return _map_value(value["value"])
    if tag == "set" and isinstance(value.get("value"), list):
        return [deserialize_value(item) for item in value["value"]]
    if tag == "table":
        return _table_rows(value)
    return {key: deserialize_value(item) for key, item in value.items()}


def _map_value(entries: list[Any]) -> Any:
    """Return a dictionary, or pairs when Python cannot tell the keys apart."""

    pairs = [(deserialize_value(key), deserialize_value(item)) for key, item in entries]
    try:
        mapping = dict(pairs)
    except TypeError:
        return pairs
    return mapping if len(mapping) == len(pairs) else pairs


def _table_rows(table: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [{} for _ in range(table["length"])]
    for column in table["columns"]:
        name, items = column["name"], column["values"]
        if column["type"] == "datetime":
            items = [
                item
                if item is None
                else deserialize_value({TYPE_KEY: "datetime", "value": item})
                for item in items
            ]
        elif column["type"] == "tagged":
            items = [deserialize_value(item) for item in items]
        for row, item in zip(rows, items, strict=True):
            row[name] = item
    return rows


def _try_dataframe_columns(value: Any) -> list[tuple[object, list[Any]]] | None:
    if _is_loaded_type(value, "polars", "DataFrame"):
        return list(value.to_dict(as_series=False).items())
    if _is_loaded_type(value, "pandas", "DataFrame"):
        return [
            (name, _pandas_values(value.iloc[:, index]))
            for index, name in enumerate(value.columns)
        ]
    if _is_loaded_type(value, "pyarrow", "Table"):
        return [
            (name, value.column(index).to_pylist())
            for index, name in enumerate(value.column_names)
        ]
    if _is_loaded_type(value, "polars", "LazyFrame"):
        raise TypeError("Call collect() on a LazyFrame to use it as a variable")
    return None


def _try_series_values(value: Any) -> Any | None:
    if _is_loaded_type(value, "polars", "Series") and hasattr(value, "to_list"):
        return value.to_list()
    if _is_loaded_type(value, "pandas", "Series") and hasattr(value, "tolist"):
        return _pandas_values(value)
    return None


def _pandas_values(series: Any) -> list[Any]:
    values = series.tolist()
    if not series.hasnans:
        return values
    # Nullable columns mark a missing value with an object that only pandas knows.
    missing = sys.modules["pandas"].NA
    return [None if value is missing else value for value in values]


_MISSING = object()


def _try_numpy_value(value: Any) -> Any:
    if not _is_loaded_module(value, "numpy"):
        return _MISSING
    if hasattr(value, "tolist"):
        return value.tolist()
    if hasattr(value, "item"):
        return value.item()
    return _MISSING


def _is_loaded_type(value: Any, module_name: str, type_name: str) -> bool:
    module = sys.modules.get(module_name)
    loaded_type = getattr(module, type_name, None)
    return isinstance(loaded_type, type) and isinstance(value, loaded_type)


def _is_loaded_module(value: Any, module_name: str) -> bool:
    return type(value).__module__.split(".", maxsplit=1)[0] == module_name
