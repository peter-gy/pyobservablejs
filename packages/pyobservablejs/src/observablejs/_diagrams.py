"""Diagram source for a dependency graph."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._graph import NotebookGraph


def mermaid(graph: NotebookGraph) -> str:
    """Return a flowchart. See https://mermaid.js.org/syntax/flowchart.html."""

    nodes, edges = _diagram(graph)
    lines = [f'{name}["{_entities(label)}"]' for name, label in nodes.items()]
    lines += [
        f"{source} -->|{_entities(label)}| {target}" for source, target, label in edges
    ]
    return "\n  ".join(["flowchart LR", *lines]) + "\n"


def d2(graph: NotebookGraph) -> str:
    """Return a D2 diagram. See https://d2lang.com/tour/connections."""

    nodes, edges = _diagram(graph)
    lines = [f"{name}: {json.dumps(label)}" for name, label in nodes.items()]
    lines += [
        f"{source} -> {target}: {json.dumps(label)}" for source, target, label in edges
    ]
    return "\n".join(["direction: right", *lines]) + "\n"


def _diagram(graph: NotebookGraph) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    """Return the label of each node, and edges as source, target, and label."""

    external = {
        name: f"external_{i}" for i, name in enumerate(graph.external_references)
    }
    nodes = {}
    for cell in graph.cells:
        defines = f", defines: {', '.join(cell.defines)}" if cell.defines else ""
        label = f"{cell.key or f'Cell {cell.index}'}{defines}"
        nodes[f"cell_{cell.index}"] = " ".join(label.split())
    nodes |= {node: f"external: {name}" for name, node in external.items()}
    edges = [
        (f"cell_{edge.source.index}", f"cell_{edge.target.index}", edge.variable)
        for edge in graph.edges
    ]
    edges += [
        (external[name], f"cell_{cell.index}", name)
        for cell in graph.cells
        for name in dict.fromkeys(cell.references)
        if name in external
    ]
    return nodes, edges


def _entities(text: str) -> str:
    return "".join(f"#{ord(c)};" if c in '"#&<>|`' else c for c in text)
