"""Notebook state and mutation semantics, independent of evaluation transports."""

from __future__ import annotations

import dataclasses
import weakref
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Protocol, cast

import traitlets

from ._model import NotebookModel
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


# Compared by identity, so observers hear of every change.
@dataclasses.dataclass(frozen=True, eq=False)
class VariableRevision:
    """The variables after one change, published to other threads as a unit."""

    sequence: int
    kind: Literal["set", "replace"]
    variables: Mapping[str, Any]
    changes: Mapping[str, Any]


class NotebookController(traitlets.HasTraits):
    """What Python can change about a notebook, independent of evaluation transports."""

    theme = traitlets.Any(default_value=None)
    revision: VariableRevision = cast(Any, traitlets.Any())
    _view_values = traitlets.Dict(default_value={})

    def __init__(
        self, model: NotebookModel, *, variables: Mapping[str, Any] | None
    ) -> None:
        self._theme_editable = True
        self._reserved_variable_names = (
            OBSERVABLE_RESERVED_VARIABLE_NAMES
            if model.runtime_profile == "observable"
            else frozenset()
        )
        self._variable_values, variable_wire = self._prepare_variables(variables)
        self._resources: weakref.WeakSet[Closable] = weakref.WeakSet()
        self._notebook_closed = False
        super().__init__(
            theme=model.theme,
            revision=VariableRevision(0, "replace", variable_wire, variable_wire),
        )
        self._theme_editable = model.authored

    @traitlets.validate("theme")
    def _validate_theme(self, proposal: Any) -> Theme | None:
        self._require_open()
        theme = normalize_theme(proposal["value"])
        if not self._theme_editable and theme != self.theme:
            raise traitlets.TraitError("The source of the notebook defines its theme")
        return theme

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
                self.revision.variables.get(name, _MISSING_VARIABLE), serialized[name]
            )
        }
        if not changed:
            return False
        changed_wire = {name: serialized[name] for name in changed}
        self._variable_values = {**self._variable_values, **changed}
        self._publish_variables(
            "set",
            {**self.revision.variables, **changed_wire},
            changed_wire,
            serialized,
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
            {
                key: value
                for key, value in self.revision.variables.items()
                if key != name
            },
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
        if same_wire_value(self.revision.variables, wire) and not (
            python_names.intersection(self._view_values)
        ):
            return False
        self._variable_values = dict(values)
        # Equal values keep their identity, so views receive only the changed ones.
        previous = self.revision.variables
        wire = {
            name: previous[name]
            if name in previous and same_wire_value(previous[name], value)
            else value
            for name, value in wire.items()
        }
        self._publish_variables("replace", wire, wire, python_names)
        return True

    def _publish_variables(
        self,
        kind: Literal["set", "replace"],
        variables: Mapping[str, Any],
        update: Mapping[str, Any],
        python_names: Iterable[str],
    ) -> None:
        with self.hold_trait_notifications():
            self._clear_view_values(python_names)
            self.revision = VariableRevision(
                self.revision.sequence + 1, kind, variables, update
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

    def close(self) -> None:
        if getattr(self, "_notebook_closed", False):
            return
        self._notebook_closed = True
        for resource in tuple(getattr(self, "_resources", ())):
            resource.close()
