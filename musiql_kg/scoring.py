"""The scoring fingerprint: guards against changes that make stored tags stale.

The tagger stores raw CLAP scores and selected labels. Anything that changes what CLAP
embeds, or which values are stored, means existing tags need a rescore (sound) or a
re-tag (lyric). meta.yaml's `scoring` block records the fingerprint of those inputs and
the stored values at a given labels_version; `check()` fails when the inputs change
without a labels_version bump, so a rescore can't be forgotten.
"""

import hashlib
import json

import yaml

from musiql_kg.graph import KnowledgeGraph

META_HEADER = """\
# Bump `version` on every change to any graph. Bump `labels_version` when stored
# values or scoring inputs change (README: When a change needs a rescore), then run
# `python -m musiql_kg fingerprint`.
"""

SCORING_HEADER = """\
# Written by `python -m musiql_kg fingerprint`; don't edit by hand.
# `published` lists every stored value tracks may carry.
"""


def fingerprint(kg: KnowledgeGraph) -> str:
    """Hash of every input that affects stored tags.

    Sound: each category's CLAP templates and its scored concepts' (stored, clap_text).
    Lyric: each category's max_labels and its stored values. Labels, definitions and
    relations are not included: changing them needs no rescore.
    """
    inputs = []
    for cat in kg.categories.values():
        if cat.kind == "sound":
            body = {
                "templates": list(cat.clap_templates),
                "concepts": [[k.stored, k.clap_text] for k in cat.concepts if k.scored],
            }
        else:
            body = {
                "max_labels": cat.max_labels,
                "concepts": [k.stored for k in cat.concepts if k.scored],
            }
        inputs.append([cat.name, cat.kind, body])
    blob = json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def published(kg: KnowledgeGraph) -> dict[str, list[str]]:
    """{category: [stored value, ...]} in file order."""
    return {
        cat.name: [k.stored for k in cat.concepts if k.stored] for cat in kg.categories.values()
    }


def check(kg: KnowledgeGraph) -> list[str]:
    """Problems with meta.yaml's scoring record; [] when it matches the graphs."""
    rec = kg.scoring
    if rec is None:
        return ["meta.yaml has no scoring record: run `python -m musiql_kg fingerprint`"]
    errors = []
    if kg.labels_version < rec["labels_version"]:
        errors.append(
            f"labels_version {kg.labels_version} is lower than the recorded {rec['labels_version']}"
        )
        return errors
    bumped = kg.labels_version > rec["labels_version"]
    if bumped:
        errors.append(
            f"labels_version bumped to {kg.labels_version}: run "
            "`python -m musiql_kg fingerprint` to record it"
        )
        return errors

    current = published(kg)
    removed = {
        cat: [v for v in values if v not in current.get(cat, [])]
        for cat, values in rec["published"].items()
    }
    removed = {cat: values for cat, values in removed.items() if values}
    if removed:
        listed = "; ".join(f"{cat}: {', '.join(v)}" for cat, v in removed.items())
        errors.append(
            f"stored values removed or changed ({listed}). Tracks still carry them: "
            "bump labels_version, run `python -m musiql_kg fingerprint`, then rescore"
        )
    elif fingerprint(kg) != rec["fingerprint"]:
        errors.append(
            "scoring inputs changed (CLAP templates, clap_text, scored concepts or "
            "max_labels) without a labels_version bump: bump labels_version, run "
            "`python -m musiql_kg fingerprint`, then rescore"
        )
    return errors


def write_meta(kg: KnowledgeGraph, path) -> None:
    """Rewrite meta.yaml at `path` with a fresh scoring record.

    Refuses (ValueError) when the scoring inputs changed but labels_version wasn't
    bumped, so the fingerprint can't be used to paper over a missing rescore.
    """
    rec = kg.scoring
    if rec is not None and kg.labels_version == rec["labels_version"]:
        problems = check(kg)
        if problems:
            raise ValueError(problems[0])
    scoring = {
        "labels_version": kg.labels_version,
        "fingerprint": fingerprint(kg),
        "published": published(kg),
    }
    text = (
        META_HEADER
        + yaml.safe_dump(
            {"version": kg.version, "labels_version": kg.labels_version}, sort_keys=False
        )
        + "\n"
        + SCORING_HEADER
        + yaml.safe_dump({"scoring": scoring}, sort_keys=False, allow_unicode=True, width=100)
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
