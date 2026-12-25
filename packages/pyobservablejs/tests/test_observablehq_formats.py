"""ObservableHQ documents become notebooks that evaluate and round-trip."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import observablejs as obs
import pytest


def test_classic_data_cells_evaluate_with_the_attachments_of_the_document() -> None:
    document = {
        "title": "Sales",
        "nodes": [
            {"id": 1, "mode": "js", "value": 'rows = FileAttachment("a.csv").csv()'},
            {
                "id": 2,
                "mode": "table",
                "name": "large",
                "data": {
                    "source": {"type": "cell", "name": "rows"},
                    "operations": {
                        "filter": [
                            {
                                "type": "gt",
                                "operands": [
                                    {"type": "column", "value": "n"},
                                    {"type": "primitive", "value": "4"},
                                ],
                            }
                        ]
                    },
                },
            },
        ],
        "files": [{"name": "a.csv", "download_url": "data:text/csv,n%0A3%0A5%0A"}],
    }
    with obs.Notebook.from_observablehq_document(document) as notebook:
        assert (notebook.title, notebook.runtime_profile) == ("Sales", "observable")
        assert notebook.files["a.csv"].url == "data:text/csv,n%0A3%0A5%0A"
        assert notebook.cells.keys() == ("cell-1", "large")
        assert notebook.cells["large"].defines == ("large",)
        assert notebook.cells["large"].upstream() == (notebook.cells[0],)
        assert notebook.data["rows"].to_python() == [{"n": "3"}, {"n": "5"}]


def test_lost_languages_are_restored_and_survive_html() -> None:
    values = ("const answer = 42;", "const text: string = `${answer}`;", "Chart it")
    document: Any = {
        "nodes": [
            {"id": 1, "mode": "js", "value": values[0]},
            {"id": 2, "mode": "js", "value": values[1]},
            {
                "id": 3,
                "mode": "js",
                "value": values[2],
                "data": {"agent": False, "attachments": []},
            },
        ],
        "resolutions": [
            {"type": "stdlib", "specifier": "stdlib", "value": "2"},
            {"type": "stdlib", "specifier": "theme", "value": "light-dark(air, ink)"},
            *(
                {"type": "unsupported_mode", "specifier": mode, "value": "js"}
                for mode in ("chat", "mjs", "ts")
            ),
        ],
    }
    with (
        obs.Notebook.from_observablehq_document(document) as notebook,
        obs.Notebook.from_html(notebook.to_html()) as restored,
    ):
        for candidate in (notebook, restored):
            assert [cell.mode for cell in candidate.cells] == ["js", "ts"]
            assert candidate.cells.keys() == ("cell-1", "cell-2")
            assert candidate.theme == {"light": "air", "dark": "ink"}
            assert candidate.runtime_profile == "notebook-kit"
        assert notebook.data["text"].to_python() == "42"
        assert notebook.source_document is not None
        nodes = notebook.source_document["nodes"]
        assert isinstance(nodes, Sequence) and len(nodes) == 3
        assert restored.source_document is None


@pytest.mark.parametrize(
    ("document", "error"),
    [([], TypeError), ({}, ValueError), ({"nodes": [{"value": 1}]}, ValueError)],
)
def test_other_records_are_rejected(document: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        obs.Notebook.from_observablehq_document(document)
