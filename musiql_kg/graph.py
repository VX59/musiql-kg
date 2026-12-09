"""KnowledgeGraph: lookups and graph operations over a loaded, validated graph."""

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

from musiql_kg.model import URI_PREFIX, Category, Concept, Term


class KnowledgeGraph:
    """Read-only view of the graphs. Build one with `musiql_kg.load()`."""

    def __init__(
        self,
        categories: list[Category],
        terms: list[Term],
        version: int,
        labels_version: int,
        scoring: Mapping[str, Any] | None,
    ):
        self.version = version
        self.labels_version = labels_version
        # The scoring record from meta.yaml (labels_version, fingerprint, published),
        # or None before the first `python -m musiql_kg fingerprint`.
        self.scoring = scoring
        self.categories: Mapping[str, Category] = MappingProxyType({c.name: c for c in categories})
        self._concepts = {k.id: k for c in categories for k in c.concepts}
        self._by_label = {(k.category, k.label): k for k in self._concepts.values()}
        self._by_stored = {(k.category, k.stored): k for k in self._concepts.values() if k.stored}
        self._terms = {t.name: t for t in terms}

    def __repr__(self) -> str:
        return (
            f"<KnowledgeGraph version={self.version} labels_version={self.labels_version} "
            f"categories={len(self.categories)} concepts={len(self._concepts)}>"
        )

    # --- categories and concepts ---

    def sound_categories(self) -> list[Category]:
        return [c for c in self.categories.values() if c.kind == "sound"]

    def lyric_categories(self) -> list[Category]:
        return [c for c in self.categories.values() if c.kind == "lyric"]

    def concepts(self) -> list[Concept]:
        """Every concept, category by category, in file order."""
        return list(self._concepts.values())

    def concept(self, ref: str) -> Concept:
        """Look up by id ("style/trap") or URI ("tag:style/trap"). KeyError if unknown."""
        key = ref.removeprefix(URI_PREFIX)
        try:
            return self._concepts[key]
        except KeyError:
            raise KeyError(f"unknown concept {ref!r}") from None

    def by_label(self, category: str, label: str) -> Concept | None:
        return self._by_label.get((category, label))

    def by_stored(self, category: str, value: str) -> Concept | None:
        """The concept a stored tag value belongs to (for reading tags from Postgres)."""
        return self._by_stored.get((category, value))

    def labels(self, category: str, abstract: bool = False) -> list[str]:
        """Labels in file order. abstract=True includes abstract concepts, for tool
        enums that accept broad tags like "hip hop"."""
        return [k.label for k in self._category(category).concepts if abstract or k.scored]

    # --- graph operations ---

    def expand(self, category: str, labels: Iterable[str]) -> list[str]:
        """Stored values of the given labels and all their narrower concepts.

        Transitive, abstract concepts dropped, duplicates removed, in file order:
        expand("style", ["hip hop", "pop"]) -> ["trap", "drill", ..., "pop", "indie pop"].
        KeyError on a label the category doesn't have.
        """
        cat = self._category(category)
        wanted: set[str] = set()
        stack = []
        for label in labels:
            found = self._by_label.get((category, label))
            if found is None:
                raise KeyError(f"unknown {category} label {label!r}")
            stack.append(found.id)
        while stack:
            cid = stack.pop()
            if cid not in wanted:
                wanted.add(cid)
                stack.extend(self._concepts[cid].narrower)
        return [k.stored for k in cat.concepts if k.id in wanted and k.stored]

    def related(self, concept: Concept | str, same_category: bool = False) -> list[Concept]:
        """Concepts linked by `related`. same_category=True keeps only links inside the
        concept's own category (what the search fallback uses)."""
        k = concept if isinstance(concept, Concept) else self.concept(concept)
        out = [self._concepts[r] for r in k.related]
        return [r for r in out if r.category == k.category] if same_category else out

    def term(self, name: str) -> Term:
        """A class or property from schema.yaml. KeyError if unknown."""
        try:
            return self._terms[name]
        except KeyError:
            raise KeyError(f"unknown schema term {name!r}") from None

    def terms(self) -> list[Term]:
        return list(self._terms.values())

    def _category(self, name: str) -> Category:
        try:
            return self.categories[name]
        except KeyError:
            raise KeyError(f"unknown category {name!r}") from None
