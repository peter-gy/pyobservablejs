from __future__ import annotations

import sys

import marimo
import observablejs as obs
import pytest


def test_notebook_view_is_a_marimo_ui_element_in_marimo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(marimo, "running_in_notebook", lambda: True)
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))

    view = notebook.view(capture_state=False)

    assert isinstance(view, marimo.ui.anywidget)
    assert isinstance(view.widget, obs.NotebookView)
    assert view.notebook is notebook
    assert tuple(view.cells) == tuple(notebook.cells)
    assert view.widget.get_state(["_capture_state"]) == {"_capture_state": False}

    view.close()
    sibling = notebook.view()
    sibling.close()
    notebook.close()


def test_marimo_displays_a_notebook_as_its_own_ui_element(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(marimo, "running_in_notebook", lambda: True)
    with obs.Notebook(obs.ojs("answer = 42", key="answer")) as notebook:
        first, second = notebook._display_(), notebook._display_()
        for view in (first, second):
            assert isinstance(view, marimo.ui.anywidget)
            assert view.notebook is notebook
        assert first is not second


def test_notebook_view_stays_an_anywidget_outside_marimo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(marimo, "running_in_notebook", lambda: False)
    view = obs.Notebook().view()

    assert isinstance(view, obs.NotebookView)
    view.close()


def test_notebook_view_stays_an_anywidget_when_marimo_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "marimo", None)
    view = obs.Notebook().view()

    assert isinstance(view, obs.NotebookView)
    view.close()
