"""The SDK's value types. All are frozen: the graph is read-only once loaded."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

URI_PREFIX = "tag:"


class KGError(ValueError):
    """The graphs failed to load or validate. `errors` lists every problem found."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(
            f"{len(errors)} knowledge graph error(s):\n" + "\n".join(f"  - {e}" for e in errors)
        )


@dataclass(frozen=True)
class Concept:
    """One tag. `broader`, `narrower` and `related` hold concept ids."""

    id: str  # "style/trap"
    uri: str  # "tag:style/trap"
    category: str
    label: str  # what the LLM sees in tool enums
    stored: str | None  # value in music_repository.tags -> 'labels'; None if abstract
    scored: bool  # False for abstract concepts
    clap_text: str  # text CLAP embeds; the label unless overridden
    definition: str | None
    broader: tuple[str, ...]
    narrower: tuple[str, ...]  # derived from broader
    related: tuple[str, ...]  # symmetric


@dataclass(frozen=True)
class Category:
    """A group of tags answering one question (style, mood, themes, ...)."""

    name: str
    kind: Literal["sound", "lyric"]
    definition: str | None
    clap_templates: tuple[str, ...]  # sound only
    max_labels: int | None  # lyric only
    concepts: tuple[Concept, ...]  # file order


@dataclass(frozen=True)
class Term:
    """A class or property from schema.yaml. `attributes` holds everything but the
    definition (table, column, domain, range, ...)."""

    name: str
    kind: Literal["class", "property"]
    definition: str | None
    attributes: Mapping[str, Any] = field(default_factory=dict)
