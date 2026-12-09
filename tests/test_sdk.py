"""SDK behaviour, validation and scoring checks, on small fixture graphs."""

import copy

import pytest
import yaml

from musiql_kg import KGError, load
from musiql_kg.scoring import check, fingerprint, write_meta

SOUND = {
    "style": {
        "kind": "sound",
        "definition": "Genre.",
        "clap_templates": ["{} music"],
        "concepts": {
            "hip-hop": {"label": "hip hop", "scored": False},
            "rock": {"label": "rock", "scored": False},
            "trap": {"label": "trap", "broader": ["hip-hop"], "related": ["drill", "drums/808"]},
            "drill": {"label": "drill", "broader": ["hip-hop"]},
            "funk": {"label": "funk"},
            "funk-rock": {"label": "funk rock", "broader": ["rock", "funk"]},
            "pop": {"label": "pop"},
        },
    },
    "drums": {
        "kind": "sound",
        "clap_templates": ["a beat with {}"],
        "concepts": {
            "808": {"label": "heavy 808", "clap_text": "heavy 808 bass"},
            "none": {"label": "no drums", "stored": "ambient music without any drums"},
        },
    },
}
LYRIC = {
    "themes": {
        "kind": "lyric",
        "max_labels": 2,
        "concepts": {"money": {"label": "money"}, "love": {"label": "love"}},
    }
}
SCHEMA = {
    "classes": {"Record": {"table": "music_repository"}, "Artist": {"definition": "A musician."}},
    "properties": {"performedBy": {"domain": "Record", "range": "Artist"}},
}


def write_graphs(root, sound=SOUND, lyric=LYRIC, schema=SCHEMA, meta=None):
    (root / "tags").mkdir(parents=True, exist_ok=True)
    (root / "tags" / "sound.yaml").write_text(yaml.safe_dump(sound, sort_keys=False))
    (root / "tags" / "lyrics.yaml").write_text(yaml.safe_dump(lyric, sort_keys=False))
    (root / "schema.yaml").write_text(yaml.safe_dump(schema, sort_keys=False))
    (root / "meta.yaml").write_text(yaml.safe_dump(meta or {"version": 1, "labels_version": 1}))
    return root


@pytest.fixture
def kg(tmp_path):
    return load(write_graphs(tmp_path))


def errors_for(tmp_path, **kwargs) -> list[str]:
    with pytest.raises(KGError) as e:
        load(write_graphs(tmp_path, **kwargs))
    return e.value.errors


# --- lookups ---


def test_concept_by_id_and_uri(kg):
    assert kg.concept("style/trap") is kg.concept("tag:style/trap")
    assert kg.concept("style/trap").uri == "tag:style/trap"
    with pytest.raises(KeyError):
        kg.concept("style/nope")


def test_stored_and_clap_text_default_to_label(kg):
    trap = kg.concept("style/trap")
    assert (trap.stored, trap.clap_text) == ("trap", "trap")
    assert kg.concept("drums/808").clap_text == "heavy 808 bass"
    assert kg.concept("drums/808").stored == "heavy 808"


def test_by_label_and_by_stored(kg):
    none = kg.concept("drums/none")
    assert kg.by_label("drums", "no drums") is none
    assert kg.by_stored("drums", "ambient music without any drums") is none
    assert kg.by_stored("drums", "no drums") is None
    assert kg.by_stored("style", "hip hop") is None  # abstract: never stored


def test_labels(kg):
    assert kg.labels("style") == ["trap", "drill", "funk", "funk rock", "pop"]
    assert kg.labels("style", abstract=True)[:2] == ["hip hop", "rock"]
    with pytest.raises(KeyError):
        kg.labels("nope")


def test_categories_sound_first(kg):
    assert list(kg.categories) == ["style", "drums", "themes"]
    assert [c.name for c in kg.lyric_categories()] == ["themes"]


def test_terms(kg):
    assert kg.term("Artist").definition == "A musician."
    assert kg.term("performedBy").attributes == {"domain": "Record", "range": "Artist"}
    with pytest.raises(KeyError):
        kg.term("Nope")


# --- graph operations ---


def test_narrower_is_derived(kg):
    assert kg.concept("style/hip-hop").narrower == ("style/trap", "style/drill")
    assert kg.concept("style/funk").narrower == ("style/funk-rock",)


def test_expand_abstract_to_stored_values_in_file_order(kg):
    assert kg.expand("style", ["hip hop"]) == ["trap", "drill"]
    assert kg.expand("style", ["pop", "hip hop"]) == ["trap", "drill", "pop"]


def test_expand_scored_parent_includes_itself_and_dedupes(kg):
    assert kg.expand("style", ["funk", "rock"]) == ["funk", "funk rock"]
    assert kg.expand("style", ["trap", "trap"]) == ["trap"]


def test_expand_returns_stored_not_label(kg):
    assert kg.expand("drums", ["no drums"]) == ["ambient music without any drums"]


def test_expand_unknown_label(kg):
    with pytest.raises(KeyError):
        kg.expand("style", ["polka"])
    with pytest.raises(KeyError):
        kg.expand("style", ["heavy 808"])  # wrong category


def test_related_is_symmetric(kg):
    assert [k.id for k in kg.related("style/trap")] == ["style/drill", "drums/808"]
    assert [k.id for k in kg.related("style/drill")] == ["style/trap"]
    assert [k.id for k in kg.related("drums/808")] == ["style/trap"]


def test_related_same_category(kg):
    trap = kg.concept("style/trap")
    assert [k.id for k in kg.related(trap, same_category=True)] == ["style/drill"]


def test_bundled_load_is_cached():
    assert load() is load()


# --- validation ---


def edited(**changes):
    sound = copy.deepcopy(SOUND)
    for cid, fields in changes.items():
        cat, key = cid.split("/")
        sound[cat]["concepts"][key] = fields
    return sound


def test_missing_reference(tmp_path):
    errs = errors_for(
        tmp_path, sound=edited(**{"style/pop": {"label": "pop", "related": ["nope"]}})
    )
    assert errs == ["style/pop: related 'nope' does not exist"]


def test_broader_cycle(tmp_path):
    errs = errors_for(
        tmp_path,
        sound=edited(
            **{
                "style/pop": {"label": "pop", "broader": ["funk"]},
                "style/funk": {"label": "funk", "broader": ["pop"]},
            }
        ),
    )
    assert any("broader cycle" in e for e in errs)


def test_broader_across_categories(tmp_path):
    errs = errors_for(
        tmp_path, sound=edited(**{"style/pop": {"label": "pop", "broader": ["drums/808"]}})
    )
    assert errs == ["style/pop: broader drums/808 is in another category"]


def test_abstract_rules(tmp_path):
    errs = errors_for(
        tmp_path,
        sound=edited(**{"style/pop": {"label": "pop", "scored": False, "stored": "pop"}}),
    )
    assert "style/pop: abstract concepts have no stored value" in errs
    assert "style/pop: abstract concept with no narrower concepts" in errs


def test_duplicate_label_and_stored(tmp_path):
    errs = errors_for(
        tmp_path,
        sound=edited(
            **{"style/pop": {"label": "trap"}, "style/funk": {"label": "funk", "stored": "drill"}}
        ),
    )
    assert "style/pop: label 'trap' already used by style/trap" in errs
    assert "style/funk: stored 'drill' already used by style/drill" in errs


def test_unknown_key_catches_unquoted_commas(tmp_path):
    # `{label: x, definition: a, b}` in YAML flow style turns "b" into a key.
    root = write_graphs(tmp_path)
    (root / "tags" / "lyrics.yaml").write_text(
        "themes:\n  kind: lyric\n  max_labels: 1\n  concepts:\n"
        "    money: {label: money, definition: Earning, chasing money.}\n"
    )
    with pytest.raises(KGError) as e:
        load(root)
    assert e.value.errors == ["themes/money: unknown key 'chasing money.'"]


def test_category_rules(tmp_path):
    lyric = {
        "themes": {"kind": "lyric", "clap_templates": ["{}"], "concepts": {"a": {"label": "a"}}}
    }
    errs = errors_for(tmp_path, lyric=lyric)
    assert "tags/lyrics.yaml: themes: clap_templates is for sound categories" in errs
    assert "tags/lyrics.yaml: themes: max_labels must be a positive integer" in errs


def test_schema_domain_must_be_a_class(tmp_path):
    schema = {"classes": {"Record": {}}, "properties": {"p": {"domain": "Nope"}}}
    assert errors_for(tmp_path, schema=schema) == ["schema.yaml: p.domain 'Nope' is not a class"]


# --- scoring ---


def fingerprinted(tmp_path, sound=SOUND):
    root = write_graphs(tmp_path, sound=sound)
    write_meta(load(root), root / "meta.yaml")
    return root


def set_labels_version(root, n):
    meta = yaml.safe_load((root / "meta.yaml").read_text())
    meta["labels_version"] = n
    (root / "meta.yaml").write_text(yaml.safe_dump(meta))


def test_no_scoring_record(kg):
    assert check(kg) == ["meta.yaml has no scoring record: run `python -m musiql_kg fingerprint`"]


def test_fresh_record_passes(tmp_path):
    root = fingerprinted(tmp_path)
    assert check(load(root)) == []


@pytest.mark.parametrize(
    "change",
    [
        {"style/trap": {"label": "trap music", "broader": ["hip-hop"]}},  # label = clap text
        {"drums/808": {"label": "heavy 808", "clap_text": "808 bass"}},
        {"style/pop": {"label": "pop"}, "style/new": {"label": "new"}},
    ],
)
def test_scoring_change_needs_a_bump(tmp_path, change):
    root = fingerprinted(tmp_path)
    write_graphs(
        root, sound=edited(**change), meta=yaml.safe_load((root / "meta.yaml").read_text())
    )
    problems = check(load(root))
    assert len(problems) == 1 and "bump labels_version" in problems[0]
    with pytest.raises(ValueError):
        write_meta(load(root), root / "meta.yaml")


def test_rename_with_pinned_clap_text_needs_no_bump(tmp_path):
    root = fingerprinted(tmp_path)
    change = {
        "style/trap": {
            "label": "trap music",
            "stored": "trap",
            "clap_text": "trap",
            "broader": ["hip-hop"],
        }
    }
    write_graphs(
        root, sound=edited(**change), meta=yaml.safe_load((root / "meta.yaml").read_text())
    )
    assert check(load(root)) == []


def test_removed_stored_value_is_named(tmp_path):
    root = fingerprinted(tmp_path)
    sound = copy.deepcopy(SOUND)
    del sound["style"]["concepts"]["pop"]
    write_graphs(root, sound=sound, meta=yaml.safe_load((root / "meta.yaml").read_text()))
    (problem,) = check(load(root))
    assert "style: pop" in problem


def test_bump_then_fingerprint(tmp_path):
    root = fingerprinted(tmp_path)
    sound = edited(**{"style/pop": {"label": "pop", "clap_text": "pop song"}})
    write_graphs(root, sound=sound, meta=yaml.safe_load((root / "meta.yaml").read_text()))
    set_labels_version(root, 2)
    (problem,) = check(load(root))
    assert "run `python -m musiql_kg fingerprint`" in problem
    write_meta(load(root), root / "meta.yaml")
    kg = load(root)
    assert check(kg) == []
    assert kg.scoring["labels_version"] == 2
    assert kg.scoring["fingerprint"] == fingerprint(kg)


def test_definitions_and_relations_do_not_change_fingerprint(tmp_path):
    before = fingerprint(load(write_graphs(tmp_path / "a")))
    sound = edited(**{"style/pop": {"label": "pop", "definition": "Hooks.", "related": ["funk"]}})
    after = fingerprint(load(write_graphs(tmp_path / "b", sound=sound)))
    assert before == after
