"""Parse and validate the YAML graphs into a KnowledgeGraph.

Every structural problem is collected and raised together as one KGError, so a broken
edit reports everything wrong at once. Scoring checks (fingerprint, published values)
live in `musiql_kg.scoring`: they compare against meta.yaml and only run in `check`.
"""

import re
from typing import Any

import yaml

from musiql_kg.graph import KnowledgeGraph
from musiql_kg.model import URI_PREFIX, Category, Concept, KGError, Term

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
CATEGORY_RE = re.compile(r"^[a-z][a-z_]*$")
KINDS = ("sound", "lyric")
CATEGORY_KEYS = {"kind", "definition", "clap_templates", "max_labels", "concepts"}
CONCEPT_KEYS = {"label", "stored", "scored", "clap_text", "definition", "broader", "related"}
TERM_KINDS = {"classes": "class", "properties": "property"}


def read(root: Any) -> KnowledgeGraph:
    """Load meta.yaml, schema.yaml and tags/*.yaml from `root` (a Path or an
    importlib.resources Traversable) and validate them."""
    errors: list[str] = []
    meta = _yaml(root / "meta.yaml", errors)
    schema = _yaml(root / "schema.yaml", errors)
    tags_dir = root / "tags"
    files = []
    if _is_dir(tags_dir):
        files = sorted(
            (f for f in tags_dir.iterdir() if f.name.endswith(".yaml")), key=lambda f: f.name
        )
    if not files:
        errors.append("tags/: no *.yaml files")
    tag_files = [(f"tags/{f.name}", _yaml(f, errors)) for f in files]
    if errors:
        raise KGError(errors)
    return build(tag_files, schema, meta)


def build(tag_files: list[tuple[str, Any]], schema: Any, meta: Any) -> KnowledgeGraph:
    """Validate parsed YAML and build the graph. Raises KGError listing every problem."""
    errors: list[str] = []
    version, labels_version, scoring = _meta(meta, errors)
    terms = _schema(schema, errors)

    # Pass 1: categories and concepts, with references still unresolved.
    cats: dict[str, dict] = {}
    raw: dict[str, dict] = {}  # concept id -> fields
    for source, doc in tag_files:
        if not isinstance(doc, dict):
            errors.append(f"{source}: expected a mapping of categories")
            continue
        for name, body in doc.items():
            cat = _category(source, str(name), body, cats, errors)
            if cat is None:
                continue
            for key, fields in (body.get("concepts") or {}).items():
                concept = _concept(cat, str(key), fields, errors)
                if concept is not None:
                    raw[concept["id"]] = concept
                    cat["ids"].append(concept["id"])

    # Pass 2: resolve broader / related, derive narrower and symmetric related.
    narrower: dict[str, list[str]] = {cid: [] for cid in raw}
    related: dict[str, list[str]] = {cid: [] for cid in raw}
    for cid, c in raw.items():
        for ref in c["broader_refs"]:
            target = _resolve(c, ref, raw, "broader", errors)
            if target is None:
                continue
            if raw[target]["category"] != c["category"]:
                errors.append(f"{cid}: broader {target} is in another category")
            elif target == cid:
                errors.append(f"{cid}: broader than itself")
            else:
                c["broader"].append(target)
                narrower[target].append(cid)
        for ref in c["related_refs"]:
            target = _resolve(c, ref, raw, "related", errors)
            if target is None:
                continue
            if target == cid:
                errors.append(f"{cid}: related to itself")
                continue
            _append(related[cid], target)
            _append(related[target], cid)

    for cid, c in raw.items():
        if not c["scored"] and not narrower[cid]:
            errors.append(f"{cid}: abstract concept with no narrower concepts")
    _check_cycles(raw, errors)
    _check_unique(cats, raw, errors)
    if errors:
        raise KGError(errors)

    categories = []
    for cat in sorted(cats.values(), key=lambda c: KINDS.index(c["kind"])):
        concepts = tuple(
            Concept(
                id=cid,
                uri=URI_PREFIX + cid,
                category=cat["name"],
                label=raw[cid]["label"],
                stored=raw[cid]["stored"],
                scored=raw[cid]["scored"],
                clap_text=raw[cid]["clap_text"],
                definition=raw[cid]["definition"],
                broader=tuple(raw[cid]["broader"]),
                narrower=tuple(narrower[cid]),
                related=tuple(related[cid]),
            )
            for cid in cat["ids"]
        )
        categories.append(
            Category(
                name=cat["name"],
                kind=cat["kind"],
                definition=cat["definition"],
                clap_templates=cat["clap_templates"],
                max_labels=cat["max_labels"],
                concepts=concepts,
            )
        )
    return KnowledgeGraph(categories, terms, version, labels_version, scoring)


# --- pieces ---


def _yaml(resource, errors: list[str]) -> Any:
    try:
        return yaml.safe_load(resource.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"{resource.name}: missing")
    except yaml.YAMLError as e:
        errors.append(f"{resource.name}: invalid YAML: {e}")
    return None


def _is_dir(resource) -> bool:
    try:
        return resource.is_dir()
    except (FileNotFoundError, NotADirectoryError):
        return False


def _meta(meta: Any, errors: list[str]) -> tuple[int, int, dict | None]:
    if not isinstance(meta, dict):
        errors.append("meta.yaml: expected a mapping")
        return 0, 0, None
    out = []
    for key in ("version", "labels_version"):
        value = meta.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            errors.append(f"meta.yaml: {key} must be a positive integer")
            value = 0
        out.append(value)
    scoring = meta.get("scoring")
    if scoring is not None:
        ok = (
            isinstance(scoring, dict)
            and isinstance(scoring.get("labels_version"), int)
            and isinstance(scoring.get("fingerprint"), str)
            and isinstance(scoring.get("published"), dict)
        )
        if not ok:
            errors.append(
                "meta.yaml: scoring must have labels_version, fingerprint and published; "
                "rewrite it with `python -m musiql_kg fingerprint`"
            )
            scoring = None
    return out[0], out[1], scoring


def _schema(schema: Any, errors: list[str]) -> list[Term]:
    if not isinstance(schema, dict):
        errors.append("schema.yaml: expected a mapping with classes and properties")
        return []
    terms: list[Term] = []
    for section, kind in TERM_KINDS.items():
        entries = schema.get(section) or {}
        if not isinstance(entries, dict):
            errors.append(f"schema.yaml: {section} must be a mapping")
            continue
        for name, body in entries.items():
            if not isinstance(body, dict):
                errors.append(f"schema.yaml: {section}.{name} must be a mapping")
                continue
            attrs = {k: v for k, v in body.items() if k != "definition"}
            terms.append(Term(str(name), kind, body.get("definition"), attrs))
    names = [t.name for t in terms]
    for name in {n for n in names if names.count(n) > 1}:
        errors.append(f"schema.yaml: {name} is defined more than once")
    classes = {t.name for t in terms if t.kind == "class"}
    for t in terms:
        for key in ("domain", "range"):
            target = t.attributes.get(key)
            if t.kind == "property" and target is not None and target not in classes:
                errors.append(f"schema.yaml: {t.name}.{key} {target!r} is not a class")
    return terms


def _category(
    source: str, name: str, body: Any, cats: dict[str, dict], errors: list[str]
) -> dict | None:
    where = f"{source}: {name}"
    if not CATEGORY_RE.match(name):
        errors.append(f"{where}: category names are lower-case letters and underscores")
        return None
    if name in cats:
        errors.append(f"{where}: category already defined in {cats[name]['source']}")
        return None
    if not isinstance(body, dict):
        errors.append(f"{where}: expected a mapping")
        return None
    for key in set(body) - CATEGORY_KEYS:
        errors.append(f"{where}: unknown key {key!r}")
    kind = body.get("kind")
    if kind not in KINDS:
        errors.append(f"{where}: kind must be one of {', '.join(KINDS)}")
        return None
    templates = body.get("clap_templates")
    max_labels = body.get("max_labels")
    if kind == "sound":
        if (
            not isinstance(templates, list)
            or not templates
            or not all(isinstance(t, str) and t.count("{}") == 1 for t in templates)
        ):
            errors.append(f"{where}: clap_templates must be a list of strings with one {{}}")
            templates = []
        if max_labels is not None:
            errors.append(f"{where}: max_labels is for lyric categories")
    else:
        if templates is not None:
            errors.append(f"{where}: clap_templates is for sound categories")
        if not isinstance(max_labels, int) or isinstance(max_labels, bool) or max_labels < 1:
            errors.append(f"{where}: max_labels must be a positive integer")
    if not isinstance(body.get("concepts"), dict) or not body["concepts"]:
        errors.append(f"{where}: concepts must be a non-empty mapping")
        body["concepts"] = {}
    cat = {
        "name": name,
        "source": source,
        "kind": kind,
        "definition": body.get("definition"),
        "clap_templates": tuple(templates or ()) if kind == "sound" else (),
        "max_labels": max_labels if kind == "lyric" else None,
        "ids": [],
    }
    cats[name] = cat
    return cat


def _concept(cat: dict, key: str, fields: Any, errors: list[str]) -> dict | None:
    cid = f"{cat['name']}/{key}"
    if not SLUG_RE.match(key):
        errors.append(f"{cid}: ids are lower-case letters, digits and hyphens")
        return None
    if not isinstance(fields, dict):
        errors.append(f"{cid}: expected a mapping")
        return None
    for k in set(fields) - CONCEPT_KEYS:
        errors.append(f"{cid}: unknown key {k!r}")
    label = fields.get("label")
    if not isinstance(label, str) or not label.strip():
        errors.append(
            f"{cid}: label must be a non-empty string (quote it if YAML reads it as something else)"
        )
        return None
    scored = fields.get("scored", True)
    if not isinstance(scored, bool):
        errors.append(f"{cid}: scored must be true or false")
        scored = True
    stored = fields.get("stored")
    clap_text = fields.get("clap_text")
    if not scored:
        if stored is not None:
            errors.append(f"{cid}: abstract concepts have no stored value")
        if clap_text is not None:
            errors.append(f"{cid}: abstract concepts are not scored, so have no clap_text")
        stored = None
    else:
        for k, v in (("stored", stored), ("clap_text", clap_text)):
            if v is not None and (not isinstance(v, str) or not v.strip()):
                errors.append(f"{cid}: {k} must be a non-empty string")
        stored = stored if isinstance(stored, str) else label
    if clap_text is not None and cat["kind"] == "lyric":
        errors.append(f"{cid}: clap_text is for sound concepts")
    definition = fields.get("definition")
    if definition is not None and not isinstance(definition, str):
        errors.append(f"{cid}: definition must be a string")
        definition = None
    refs = {}
    for k in ("broader", "related"):
        value = fields.get(k) or []
        if not isinstance(value, list):
            errors.append(f"{cid}: {k} must be a list")
            value = []
        refs[k] = [str(v) for v in value]
    return {
        "id": cid,
        "category": cat["name"],
        "label": label,
        "stored": stored,
        "scored": scored,
        "clap_text": clap_text if isinstance(clap_text, str) else label,
        "definition": definition,
        "broader_refs": refs["broader"],
        "related_refs": refs["related"],
        "broader": [],
    }


def _resolve(c: dict, ref: str, raw: dict, kind: str, errors: list[str]) -> str | None:
    """`trap` -> `style/trap` inside c's category; `drums/x` stays as written."""
    target = ref.removeprefix(URI_PREFIX)
    if "/" not in target:
        target = f"{c['category']}/{target}"
    if target not in raw:
        errors.append(f"{c['id']}: {kind} {ref!r} does not exist")
        return None
    return target


def _append(items: list[str], item: str) -> None:
    if item not in items:
        items.append(item)


def _check_cycles(raw: dict[str, dict], errors: list[str]) -> None:
    done: set[str] = set()

    def visit(cid: str, path: list[str]) -> None:
        if cid in path:
            cycle = path[path.index(cid) :] + [cid]
            errors.append(f"broader cycle: {' -> '.join(cycle)}")
            return
        if cid in done:
            return
        for parent in raw[cid]["broader"]:
            visit(parent, path + [cid])
        done.add(cid)

    for cid in raw:
        visit(cid, [])


def _check_unique(cats: dict[str, dict], raw: dict[str, dict], errors: list[str]) -> None:
    for cat in cats.values():
        for field in ("label", "stored"):
            seen: dict[str, str] = {}
            for cid in cat["ids"]:
                value = raw[cid][field]
                if value is None:
                    continue
                if value in seen:
                    errors.append(f"{cid}: {field} {value!r} already used by {seen[value]}")
                else:
                    seen[value] = cid
