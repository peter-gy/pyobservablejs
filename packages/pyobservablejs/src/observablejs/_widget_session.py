"""Lazy anywidget transport for controller state shared by browser views."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import anywidget
import traitlets

from ._controller import NotebookController, VariableRevision
from ._imports import ImportChannel
from ._model import NotebookModel
from ._variables import same_wire_value

_VARIABLE_PREFIX = "_variable:"
_SHARED_TRAITS = (
    "_source",
    "_spec",
    "theme",
    "_attachments",
    "_view_values",
    "_options",
    "_cell_keys",
)


class _NotebookSession(anywidget.AnyWidget):
    """Mirror a controller for the browser.

    Each variable is a model field of its own, so a change sends only that value.
    ``_variable_update`` names the changed variables in a later message, because
    hosts can announce the fields of one message in any order.
    """

    _esm = "export default { initialize() {} };"
    _model_role = traitlets.Unicode("session").tag(sync=True)
    _source = traitlets.Unicode("").tag(sync=True)
    _spec = traitlets.Dict().tag(sync=True)
    theme = traitlets.Any(default_value=None).tag(sync=True)
    _attachments = traitlets.Dict().tag(sync=True)
    _variable_names = traitlets.List(traitlets.Unicode()).tag(sync=True)
    _variable_update = traitlets.Dict().tag(sync=True)
    _view_values = traitlets.Dict().tag(sync=True)
    _options = traitlets.Dict().tag(sync=True)
    _cell_keys = traitlets.List(traitlets.Unicode()).tag(sync=True)

    def __init__(self, controller: NotebookController, model: NotebookModel) -> None:
        self._controller = controller
        self._closed = False
        revision = controller.revision
        self._variables = _fields(revision.variables)
        super().__init__(
            _variable_names=list(revision.variables),
            _variable_update=self._variable_update_for(revision) or {},
            **{name: getattr(controller, name) for name in _SHARED_TRAITS},
        )
        controller.observe(self._publish, names=(*_SHARED_TRAITS, "revision"))
        self.observe(self._inputs, names="_view_values")
        self._imports = ImportChannel(self, model)

    def _publish(self, _change: Any) -> None:
        if self._closed:
            return
        revision = self._controller.revision
        update = self._variable_update_for(revision)
        if update is not None:
            previous, self._variables = self._variables, _fields(revision.variables)
            changed = [
                name
                for name in previous | self._variables
                if previous.get(name) is not self._variables.get(name)
            ]
            if changed:
                self.send_state(changed)
        with self.hold_sync():
            for name in _SHARED_TRAITS:
                self._set(name, getattr(self._controller, name))
            if update is not None:
                self.set_trait("_variable_names", list(revision.variables))
                self.set_trait("_variable_update", update)

    def _variable_update_for(self, revision: VariableRevision) -> dict[str, Any] | None:
        previous = self._variable_update.get("seq", 0)
        if revision.sequence == previous:
            return None
        # A thread can publish a second revision before this one reports the first.
        kind, changes = (
            (revision.kind, revision.changes)
            if revision.sequence == previous + 1
            else ("replace", revision.variables)
        )
        return {"seq": revision.sequence, "kind": kind, "names": list(changes)}

    def get_state(self, key: Any = None, drop_defaults: bool = False) -> dict[str, Any]:
        """Add the variables, which have no traits because each would need a class."""

        if key is None:
            traits = super().get_state(None, drop_defaults)
            return {**traits, **self._variables}
        names = {key} if isinstance(key, str) else set(key)
        variables = {name for name in names if name.startswith(_VARIABLE_PREFIX)}
        return {
            **super().get_state(names - variables, drop_defaults),
            **{name: self._variables.get(name) for name in variables},
        }

    def _set(self, name: str, value: Any) -> None:
        previous = getattr(self, name)
        if previous is value:
            return
        self.set_trait(name, value)
        # Traitlets sends no update for a change that Python calls equal, such as
        # 1 to True. JavaScript tells these values apart.
        if previous == value and not same_wire_value(previous, value):
            self.send_state(name)

    def _inputs(self, change: Any) -> None:
        if not self._closed:
            self._controller.set_trait("_view_values", change["new"])

    def close(self) -> None:
        if getattr(self, "_closed", True):
            return
        self._closed = True
        self._controller.unobserve(self._publish, names=(*_SHARED_TRAITS, "revision"))
        self.unobserve(self._inputs, names="_view_values")
        self._imports.close()
        super().close()


def _fields(variables: Mapping[str, Any]) -> dict[str, Any]:
    return {f"{_VARIABLE_PREFIX}{name}": value for name, value in variables.items()}
