"""Notebook state and mutation semantics, independent of evaluation transports."""

from __future__ import annotations

import dataclasses
import weakref
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Protocol

import traitlets

from ._model import NotebookModel
from ._serialize import serialize
from ._themes import normalize_theme
from ._variables import (
    OBSERVABLE_RESERVED_VARIABLE_NAMES,
    prepare_variables,
    same_wire_value,
)
from .types import Theme

_MISSING_VARIABLE = object()


class Closable(Protocol):
    def close(self) -> None: ...


@dataclasses.dataclass(frozen=True)
class VariableRevision:
    """The variables after one change, published to other threads as a unit."""

    sequence: int
    kind: Literal["set", "replace"]
    variables: Mapping[str, Any]
    changes: Mapping[str, Any]


class NotebookController(traitlets.HasTraits):
    """Transport-independent notebook definition and mutable controller state."""

    _source = traitlets.Unicode("")
    _spec = traitlets.Dict()
    theme = traitlets.Any(default_value="air")
    _attachments = traitlets.Dict()
    _variables = traitlets.Dict(default_value={})
    _variable_update = traitlets.Dict(default_value={})
    _view_values = traitlets.Dict(default_value={})
    _options = traitlets.Dict()
    _cell_keys = traitlets.List(traitlets.Unicode(), default_value=[])

    def __init__(
        self,
        model: NotebookModel,
        *,
        variables: Mapping[str, Any] | None,
        show_pinned_source: bool,
    ) -> None:
        self._reserved_variable_names = (
            OBSERVABLE_RESERVED_VARIABLE_NAMES
            if model.runtime_profile == "observable"
            else frozenset()
        )
        self._variable_values, variable_wire = self._prepare_variables(variables)
        self._resources: weakref.WeakSet[Closable] = weakref.WeakSet()
        self._notebook_closed = False
        self.revision = VariableRevision(0, "replace", variable_wire, variable_wire)
        spec = dict(model.spec)
        if not model.source:
            spec["theme"] = model.theme
            spec["cells"] = [
                {**node.to_spec(), "pinned": node.pinned} for node in model.nodes
            ]
        self._initializing_notebook = True
        try:
            super().__init__(
                _source=model.source,
                _spec=spec,
                theme=model.theme,
                _attachments=dict(model.attachments),
                _variables=variable_wire,
                _options={"show_source": show_pinned_source},
                _cell_keys=list(model.cell_keys),
            )
        finally:
            self._initializing_notebook = False

    @traitlets.validate("theme")
    def _validate_theme(self, proposal: Any) -> Theme:
        self._require_open()
        theme = normalize_theme(proposal["value"])
        if (
            not getattr(self, "_initializing_notebook", False)
            and getattr(self, "_source", "")
            and theme != self.theme
        ):
            raise traitlets.TraitError(
                "source-backed notebook themes are defined by the source HTML"
            )
        return theme

    @traitlets.observe("theme")
    def _sync_theme_to_spec(self, change: Any) -> None:
        if getattr(self, "_initializing_notebook", False) or self._source:
            return
        spec = dict(self._spec)
        spec["theme"] = change["new"]
        self.set_trait("_spec", spec)

    @property
    def variables(self) -> dict[str, Any]:
        return dict(self._variable_values)

    def set_variables(self, updates: Mapping[str, object]) -> bool:
        """Merge values as one patch and return whether anything changed."""

        self._require_open()
        prepared, serialized = self._prepare_variables(updates)
        cleared_view_names = set(serialized).intersection(self._view_values)
        changed = {
            name: value
            for name, value in prepared.items()
            if name in cleared_view_names
            or not same_wire_value(
                self._variables.get(name, _MISSING_VARIABLE), serialized[name]
            )
        }
        if not changed:
            return False
        changed_wire = {name: serialized[name] for name in changed}
        self._variable_values = {**self._variable_values, **changed}
        self._publish_variables(
            "set", {**self._variables, **changed_wire}, changed_wire, serialized
        )
        return True

    def replace_variables(self, values: Mapping[str, object]) -> bool:
        """Replace every value and return whether anything changed."""

        self._require_open()
        return self._replace_variables(*self._prepare_variables(values))

    def release_variable(self, name: str) -> bool:
        """Drop one value and return whether it was set."""

        self._require_open()
        return self._replace_variables(
            {key: value for key, value in self._variable_values.items() if key != name},
            {key: value for key, value in self._variables.items() if key != name},
        )

    def _require_open(self) -> None:
        if self._notebook_closed:
            raise RuntimeError("The Notebook is closed")

    def _prepare_variables(
        self, values: Mapping[str, Any] | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        return prepare_variables(values, reserved_names=self._reserved_variable_names)

    def _replace_variables(
        self, values: Mapping[str, Any], wire: Mapping[str, Any]
    ) -> bool:
        python_names = set(self._variable_values).union(wire)
        if same_wire_value(self._variables, wire) and not (
            python_names.intersection(self._view_values)
        ):
            return False
        self._variable_values = dict(values)
        wire = dict(wire)
        self._publish_variables("replace", wire, wire, python_names)
        return True

    def _publish_variables(
        self,
        kind: Literal["set", "replace"],
        variables: Mapping[str, Any],
        update: Mapping[str, Any],
        python_names: Iterable[str],
    ) -> None:
        sequence = self.revision.sequence + 1
        self.revision = VariableRevision(sequence, kind, variables, update)
        with self.hold_trait_notifications():
            self._clear_view_values(python_names)
            self.set_trait("_variables", variables)
            self.set_trait(
                "_variable_update",
                {"seq": sequence, "kind": kind, "values": update},
            )

    def _clear_view_values(self, names: Iterable[str]) -> None:
        cleared = set(names).intersection(self._view_values)
        if cleared:
            self.set_trait(
                "_view_values",
                {
                    name: value
                    for name, value in self._view_values.items()
                    if name not in cleared
                },
            )

    def to_html(self) -> str:
        return self._source or serialize(self._spec)

    def close(self) -> None:
        if getattr(self, "_notebook_closed", False):
            return
        self._notebook_closed = True
        for resource in tuple(getattr(self, "_resources", ())):
            resource.close()
