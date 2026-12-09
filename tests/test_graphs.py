"""The bundled graphs: valid, and the scoring record in meta.yaml is up to date."""

from musiql_kg import load
from musiql_kg.scoring import check


def test_bundled_graphs_load():
    kg = load()
    assert kg.categories
    assert all(c.concepts for c in kg.categories.values())


def test_bundled_scoring_record_matches():
    assert check(load()) == []


def test_sound_categories_come_first():
    kinds = [c.kind for c in load().categories.values()]
    assert kinds == sorted(kinds, key=["sound", "lyric"].index)


def test_every_abstract_concept_expands_to_stored_values():
    kg = load()
    for k in kg.concepts():
        if not k.scored:
            assert kg.expand(k.category, [k.label]), k.id
