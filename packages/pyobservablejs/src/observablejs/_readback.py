"""Decode evaluated cells from an engine or a browser view."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

import traitlets

from . import errors
from ._variables import deserialize_value, freeze_value
from .types import CellError, CellResult, ErrorPhase, ViewError, ViewState

if TYPE_CHECKING:
    from ._notebook import Notebook

_MAX_SAFE_REVISION = (1 << 53) - 1
_RESULT_PREFIX = "_result_"
_PHASES = {"analysis", "evaluation", "rendering", "serialization", "transport"}


def decode_state(
    notebook: Notebook,
    indexes: Sequence[int],
    value: object,
    result: Callable[[int, object], CellResult] | None = None,
) -> tuple[int, ViewState]:
    """Return the revision and state of a complete wire snapshot.

    ``result`` decodes one entry of ``results``. An engine sends each entry in
    full. A view sends a version, which names a result that arrived separately.
    """

    wire = _fields(
        value,
        {
            "revision",
            "input_revision",
            "settled_revision",
            "pending",
            "results",
            "errors",
        },
        "_readback",
    )
    revision = _revision(wire["revision"], "revision")
    input_revision = _optional_revision(wire["input_revision"], "input_revision")
    settled_revision = _optional_revision(wire["settled_revision"], "settled_revision")
    pending = wire["pending"]
    raw_results = wire["results"]
    raw_errors = wire["errors"]
    if not isinstance(pending, bool):
        raise traitlets.TraitError("_readback pending must be a boolean")
    if not isinstance(raw_results, Mapping):
        raise traitlets.TraitError("_readback results must be a mapping")
    if not isinstance(raw_errors, list | tuple):
        raise traitlets.TraitError("_readback errors must be a list")
    if input_revision is None:
        if settled_revision is not None or pending or raw_results:
            raise traitlets.TraitError("idle readback state is inconsistent")
    else:
        if settled_revision is not None and settled_revision > input_revision:
            raise traitlets.TraitError("settled_revision cannot exceed input_revision")
        if pending == (settled_revision == input_revision):
            raise traitlets.TraitError("pending state does not match settled_revision")
    raw_results = cast(Mapping[str, object], raw_results)
    if set(raw_results) - {str(index) for index in indexes}:
        raise traitlets.TraitError("readback result keys must be selected cell indexes")
    complete = len(raw_results) == len(indexes)
    if input_revision is not None and not complete and not raw_errors:
        raise traitlets.TraitError(
            "evaluating readback must contain every selected cell"
        )
    decode = result or (lambda index, raw: decode_result(notebook, index, raw))
    results = tuple(
        decode(index, raw_results[str(index)])
        for index in indexes
        if str(index) in raw_results
    )
    if any(input_revision is None or r.revision > input_revision for r in results):
        raise traitlets.TraitError("cell result revision is newer than the input")
    if pending != any(r.status == "pending" for r in results):
        raise traitlets.TraitError("readback pending state does not match results")
    return revision, ViewState(
        input_revision=input_revision,
        settled_revision=settled_revision,
        pending=pending,
        results=results,
        errors=tuple(_view_error(item) for item in raw_errors),
    )


def decode_result(notebook: Notebook, index: int, value: object) -> CellResult:
    """Validate and decode one evaluated cell."""

    wire = _fields(value, {"revision", "status", "values", "errors"}, "cell result")
    revision = _revision(wire["revision"], "cell result revision")
    status = wire["status"]
    if not isinstance(status, str) or status not in {"pending", "success", "error"}:
        raise traitlets.TraitError("cell result has an invalid status")
    values = wire["values"]
    raw_errors = wire["errors"]
    if not isinstance(values, Mapping) or any(
        not isinstance(name, str) for name in values
    ):
        raise traitlets.TraitError("cell result values must use string keys")
    if not isinstance(raw_errors, list | tuple):
        raise traitlets.TraitError("cell result errors must be a list")
    if status == "error" and not raw_errors:
        raise traitlets.TraitError("error results require a structured error")
    if status != "error" and raw_errors:
        raise traitlets.TraitError("structured cell errors require error status")
    if status == "pending" and values:
        raise traitlets.TraitError("pending results cannot expose values")
    try:
        decoded = {name: deserialize_value(item) for name, item in values.items()}
    except (ValueError, TypeError, OverflowError) as error:
        raise traitlets.TraitError(
            "cell result contains an invalid serialized value"
        ) from error
    return CellResult(
        cell=notebook.cells[index],
        revision=revision,
        status=status,
        values=cast(Mapping[str, object], freeze_value(decoded)),
        errors=tuple(_cell_error(item) for item in raw_errors),
    )


@dataclasses.dataclass(frozen=True)
class _Result:
    """One cell's result, with the browser tab and version that it came from."""

    source: tuple[str, int]
    result: CellResult


@dataclasses.dataclass(frozen=True)
class ReadbackUpdate:
    """What one browser message changes, before the view accepts it."""

    traits: dict[str, Any]
    results: Mapping[int, _Result]
    accepted: tuple[str, int]
    state: ViewState | None = None
    missing_from: str | None = None


class BrowserReadback:
    """Assemble view states from cells that arrive only when they change.

    ``_readback`` names the version of every cell in one consistent state. The
    latest tab to publish wins, since every tab that shows a view writes the same
    model. Python lacks a version after it rejected a message or accepted another
    tab. ``missing_from`` then names the tab to ask.
    """

    def __init__(self, notebook: Notebook, indexes: Sequence[int]) -> None:
        self._notebook = notebook
        self._indexes = {str(index): index for index in indexes}
        self._results: Mapping[int, _Result] = {}
        self._accepted = "", 0

    def receive(self, traits: Mapping[str, Any]) -> ReadbackUpdate:
        """Decode the readback fields of a message without accepting them."""

        remaining: dict[str, Any] = {}
        results = dict(self._results)
        for name, value in traits.items():
            if name.startswith(_RESULT_PREFIX):
                index = self._indexes.get(name.removeprefix(_RESULT_PREFIX))
                if index is None:
                    raise traitlets.TraitError(
                        "readback result keys must be selected cell indexes"
                    )
                results[index] = self._result(index, value)
            elif name != "_readback":
                remaining[name] = value
        if "_readback" not in traits:
            return ReadbackUpdate(remaining, results, self._accepted)
        readback = dict(_mapping(traits["_readback"], "_readback"))
        publisher = _publisher(readback.pop("publisher", None))
        revision = _revision(readback.get("revision"), "revision")
        if publisher == self._accepted[0] and revision <= self._accepted[1]:
            return ReadbackUpdate(remaining, results, self._accepted)
        versions = _mapping(readback.get("results"), "_readback results")
        for index in self._indexes.values():
            if str(index) in versions and (
                index not in results
                or results[index].source != (publisher, versions[str(index)])
            ):
                return ReadbackUpdate(
                    remaining, results, self._accepted, missing_from=publisher
                )
        _, state = decode_state(
            self._notebook,
            tuple(self._indexes.values()),
            readback,
            lambda index, _version: results[index].result,
        )
        remaining["_readback"] = traits["_readback"]
        return ReadbackUpdate(remaining, results, (publisher, revision), state)

    def accept(self, update: ReadbackUpdate) -> None:
        self._results = update.results
        self._accepted = update.accepted

    def _result(self, index: int, value: object) -> _Result:
        raw = dict(_mapping(value, "cell result"))
        publisher = _publisher(raw.pop("publisher", None))
        version = _revision(raw.pop("version", None), "cell result version")
        known = self._results.get(index)
        if known is not None and known.source == (publisher, version):
            return known
        result = decode_result(self._notebook, index, raw)
        return _Result((publisher, version), result)


def _publisher(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise traitlets.TraitError("readback publisher must be a string")
    return value


def _mapping(value: object, subject: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise traitlets.TraitError(f"{subject} must be a mapping")
    return cast(Mapping[str, object], value)


def _fields(value: object, names: set[str], subject: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != names:
        raise traitlets.TraitError(f"{subject} has an invalid shape")
    return cast(Mapping[str, object], value)


def _cell_error(value: object) -> CellError:
    error = _error_fields(value, cell=True)
    return CellError(variable=cast(str | None, error.pop("variable", None)), **error)


def _view_error(value: object) -> ViewError:
    return ViewError(**_error_fields(value, cell=False))


def _error_fields(value: object, *, cell: bool) -> dict[str, Any]:
    required = {"name", "message", "phase"}
    context = {"origin", "component", "operation", "stack", "cause", "cell"}
    allowed = required | context | ({"variable"} if cell else set())
    if (
        not isinstance(value, Mapping)
        or set(value) - allowed
        or not required <= set(value)
    ):
        raise traitlets.TraitError("structured error has an invalid shape")
    fields: dict[str, Any] = dict(cast(Mapping[str, Any], value))
    if not isinstance(fields["name"], str) or not fields["name"]:
        raise traitlets.TraitError("structured error name and message are required")
    if not isinstance(fields["message"], str):
        raise traitlets.TraitError("structured error name and message are required")
    if not isinstance(fields["phase"], str) or fields["phase"] not in _PHASES:
        raise traitlets.TraitError("structured error phase is invalid")
    fields["phase"] = cast(ErrorPhase, fields["phase"])
    if "origin" in fields and fields["origin"] not in {"notebook", "runtime", "widget"}:
        raise traitlets.TraitError("structured error origin is invalid")
    for name in ("component", "operation", "stack"):
        if name in fields and not isinstance(fields[name], str):
            raise traitlets.TraitError(f"structured error {name} must be a string")
    if not isinstance(fields.get("variable"), str | None):
        raise traitlets.TraitError("structured error variable must be a string")
    if "cause" in fields:
        fields["cause"] = errors._error_detail(fields["cause"])
    if "cell" in fields:
        fields["cell"] = errors._diagnostic_cell(fields["cell"])
    return fields


def _revision(value: object, field: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= _MAX_SAFE_REVISION
    ):
        raise traitlets.TraitError(f"{field} must be a safe non-negative integer")
    return value


def _optional_revision(value: object, field: str) -> int | None:
    return None if value is None else _revision(value, field)
