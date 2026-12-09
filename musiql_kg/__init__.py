"""musiql knowledge graph: the tag vocabulary and core concepts, read-only.

    from musiql_kg import load
    kg = load()
    kg.expand("style", ["hip hop"])  # ["trap", "drill", ...]

Pure Python (PyYAML only): importing this pulls in no torch, SQLAlchemy or LLM client.
"""

import functools
import os
from importlib.resources import files
from pathlib import Path

from musiql_kg.graph import KnowledgeGraph
from musiql_kg.loader import read
from musiql_kg.model import Category, Concept, KGError, Term

__all__ = [
    "Category",
    "Concept",
    "KGError",
    "KnowledgeGraph",
    "Term",
    "bundled_path",
    "load",
]


def bundled_path():
    """The graphs directory shipped inside the package."""
    return files("musiql_kg") / "graphs"


@functools.cache
def _load_bundled() -> KnowledgeGraph:
    return read(bundled_path())


def load(path: str | os.PathLike | None = None) -> KnowledgeGraph:
    """The bundled graphs, parsed and validated once per process.

    Pass a directory (with meta.yaml, schema.yaml and tags/) to load other graphs, e.g.
    edits being tried on the ComfyUI bench; those are read fresh on every call.
    Raises KGError listing every problem if the graphs are invalid.
    """
    if path is None:
        return _load_bundled()
    return read(Path(path))
