# musiql-kg

The musiql knowledge graph: the official vocabulary of tags and core concepts, plus a small Python SDK for reading it.

This repo holds **definitions, not data**. Tracks, albums, artists and the tags each track carries live in Postgres in the main repo. This repo says what a tag *is*: its stable id, its label, its definition, and how it relates to other tags. The musiql API, the tagging worker and the nl-search agent all read it through the SDK.

Why it exists and how the API uses it: [musiql/docs/knowledge-graph.md](../docs/knowledge-graph.md).

---

## Layout

```
musiql-kg/
  pyproject.toml            # package musiql-kg, depends only on PyYAML
  musiql_kg/
    __init__.py             # load(), bundled_path()
    model.py                # Concept, Category, Term, KGError
    graph.py                # KnowledgeGraph: lookups, expand, related
    loader.py               # parse + validate the YAML graphs
    scoring.py              # scoring fingerprint, meta.yaml checks
    __main__.py             # CLI: check, show, fingerprint
    graphs/
      meta.yaml             # version, labels_version, scoring record
      schema.yaml           # core classes and properties (Record, Album, Artist, Library, …)
      tags/
        sound.yaml          # CLAP-scored categories: style, era, vocals, mood, …
        lyrics.yaml         # LLM-tagged categories: themes, sentiment, lyric_style
  tests/
    test_graphs.py          # the bundled graphs load and pass `check`
    test_sdk.py             # SDK, validation and scoring rules on small fixture graphs
```

The graphs live inside the package, so `pip install` ships them and `load()` finds them with `importlib.resources`. No database and no network.

---

## Vocabulary

The model follows [SKOS](https://www.w3.org/TR/skos-reference/), the W3C standard for controlled vocabularies, but is written as YAML and loaded by plain Python. No RDF library or triplestore is involved.

| Term | Meaning |
|---|---|
| **Category** | A group of tags that answer one question: `style`, `mood`, `themes`, … Each tag belongs to exactly one category. |
| **Concept** | One tag. Its id is `<category>/<slug>` (e.g. `style/trap`) and its URI is `tag:<id>` (`tag:style/trap`). Ids never change once published. |
| `label` | The preferred text. The LLM sees it in tool enums. Sound concepts are also scored with it unless `clap_text` is set. |
| `stored` | The value written to `music_repository.tags -> 'labels'`. Defaults to `label`. **Frozen** once any track carries it: changing or removing it means a `labels_version` bump and a rescore. |
| `definition` | One short sentence, written for humans and for the lyric-tagging LLM. |
| `broader` | Parent concepts in the same category. A concept can have more than one parent (`funk rock` → `rock`, `funk`). `narrower` is derived from it. |
| `related` | Concepts close enough to stand in for each other when a search finds nothing (`drill` ↔ `trap`), so opposites that co-occur (`loyalty` / `betrayal`) are not related. Links can cross categories (`style/trap` ↔ `drums/heavy-808-bass`), but the search fallback only uses links within a category. Write each link once: the SDK makes it symmetric. |
| `scored` | `false` for **abstract** concepts such as `style/hip-hop`. They have no CLAP score, are never stored on a track, and exist to be expanded to their narrower concepts. Default `true`. |

### `graphs/tags/sound.yaml`

```yaml
style:
  kind: sound
  definition: The genre or style the track sounds like.
  clap_templates: ["{} music", "a {} song"]
  concepts:
    hip-hop:
      label: hip hop
      scored: false
      definition: Rap-centred music in any of its sub-styles.
    trap:
      label: trap
      broader: [hip-hop]
      related: [drums/heavy-808-bass, drums/rapid-trap-hi-hats]
      definition: Southern hip hop with 808 bass, rapid hi-hats and dark synths.
    lo-fi-hip-hop:
      label: lo-fi hip hop
      broader: [hip-hop]
      related: [production/lo-fi]
    funk-rock:
      label: funk rock
      broader: [rock, funk]
    # …

energy:
  kind: sound
  clap_templates: ["{} music", "a song with {}"]
  concepts:
    very-calm: {label: very calm}
    laid-back: {label: laid back}
    # …

drums:
  kind: sound
  clap_templates: ["music with {}", "a beat with {}"]
  concepts:
    no-drums:                                      # a rename; the current graphs keep the old label
      label: no drums
      stored: ambient music without any drums      # the value tracks already carry
      clap_text: ambient music without any drums   # keeps scoring unchanged
```

Inside a category, ids in `broader` and `related` can be written without the category prefix (`hip-hop`). References to another category need it (`drums/heavy-808-bass`).

### `graphs/tags/lyrics.yaml`

```yaml
themes:
  kind: lyric
  max_labels: 3            # most labels the tagger may assign per track
  definition: What the lyrics are about.
  concepts:
    flexing-wealth:
      label: flexing wealth
      related: [money, lyric_style/braggadocio]
      definition: Showing off expensive things the narrator owns.
    money:
      label: money
      definition: Earning, needing or chasing money.
    # …
```

### `graphs/schema.yaml`

These are the core classes and properties, with definitions and the Postgres object each one maps to. This graph is mostly documentation kept as data. The API reads it only for definitions (`kg.term()`).

```yaml
classes:
  Record:   {table: music_repository, uri: "record:<22 chars>", definition: One recorded track.}
  Album:    {table: albums,           uri: "album:<22 chars>"}
  Artist:   {table: artists,          uri: "artist:<22 chars>"}
  Tag:      {source: musiql-kg,       uri: "tag:<category>/<slug>"}
  User:     {table: users,            uri: users.uri}
  Library:  {table: libraries,        identified_by: libraries.user_id,
             definition: The tracks a user has added to their collection. One per user.
               Not the same as what they have listened to (music_history).}
properties:
  performedBy: {domain: Record, range: Artist, table: record_artist_association}
  onAlbum:     {domain: Record, range: Album,  column: music_repository.album_uri}
  hasTag:      {domain: Record, range: Tag,    column: "music_repository.tags -> 'labels'"}
  ownsLibrary: {domain: User,   range: Library, column: libraries.user_id}
  contains:    {domain: Library, range: Record, table: libraries,
                definition: A track the user added. Added with /library/add, removed with /library/remove.}
  released:    {domain: Album,  column: albums.release_date,
                definition: When the album came out. Not the same as era.}
  soundsLikeEra: {domain: Record, range: Tag, category: era,
                  definition: The decade the track sounds like, whatever its release date.}
  similarTo:   {domain: Record, range: Record, derived: track_embeddings cosine distance}
  followedBy:  {domain: Record, range: Record, derived: per-user GraphAMP model}
```

### `graphs/meta.yaml`

```yaml
version: 1               # bump on every change to any graph
labels_version: 1        # bump when stored values or scoring inputs change (see below)

# Written by `python -m musiql_kg fingerprint`; don't edit by hand.
scoring:
  labels_version: 1      # the labels_version this record was taken at
  fingerprint: 6392f19169a56af5
  published:             # every stored value tracks may carry
    style: [trap, drill, …]
    # …
```

`fingerprint` rewrites the whole file, so comments added to it by hand are lost.

---

## Editing the graphs

1. Edit the YAML.
2. Run `python -m musiql_kg check`. It fails on:
   - duplicate ids, or a duplicate `label` / `stored` value within a category
   - `broader` / `related` pointing at an id that doesn't exist
   - a cycle in `broader`, or `broader` crossing categories
   - an abstract concept (`scored: false`) with no narrower concepts, or with a `stored` value
   - a key the format doesn't know. This also catches a common YAML mistake: in a one-line entry, `{label: x, definition: Fast, loud.}` reads `loud.` as a key, so quote definitions that contain commas
   - a `stored` value in `published` that no concept has any more, unless `labels_version` was bumped (tracks still carry it, so a rescore or re-tag must rewrite them)
   - **scoring inputs changed without a `labels_version` bump**, explained below
3. Bump `version` in `meta.yaml`.
4. Run `uv run pytest`.
5. Commit, then update the submodule pointer in the main repo.

### When a change needs a rescore

The tagger stores raw CLAP scores and selected labels. Anything that changes what CLAP embeds, or which values are stored, makes existing tags stale. The **scoring fingerprint** is a hash of every category's `clap_templates` and every scored sound concept's `(stored, clap_text or label)`, plus each lyric category's `max_labels` and its concepts' stored values. Lyric definitions aren't included, because the lyric tagger doesn't use them yet.

| Change | Scoring inputs change? | What to do |
|---|---|---|
| Add or edit `definition`, `broader`, `related` | No | Bump `version` |
| Add an abstract concept | No | Bump `version` |
| Change a sound concept's `label` **and** pin `clap_text` to the old text | No | Bump `version` |
| Change a sound `label` without pinning `clap_text`, change templates, add or remove a scored concept | Yes | Bump `version` and `labels_version`, run `python -m musiql_kg fingerprint`, then in the main repo run `python -m tagging.rescore` (sound) or re-tag the affected lyric rows (lyric) |

`check` fails if the fingerprint doesn't match and `labels_version` wasn't bumped, so a rescore can't be forgotten.

---

## SDK

```python
from musiql_kg import load

kg = load()  # bundled graphs, parsed and validated once per process
kg.version, kg.labels_version  # ints from meta.yaml
```

`load()` returns the bundled graphs, parsed and validated once per process. `load(path)` reads a directory (with `meta.yaml`, `schema.yaml` and `tags/`) fresh on every call, for tests or for trying edits before committing. Both raise `KGError` if the graphs are invalid, and its `.errors` lists every problem. `load()` checks structure only. The scoring record is checked by `python -m musiql_kg check` and the tests, so a stale fingerprint can't take the API down. The SDK is read-only and pure Python: importing it pulls in no torch, no SQLAlchemy and no LLM client.

### Categories and concepts

| Call | Returns |
|---|---|
| `kg.categories` | `dict[str, Category]` in file order, sound categories first |
| `kg.sound_categories()` / `kg.lyric_categories()` | `list[Category]` |
| `kg.concepts()` | Every `Concept`, category by category, in file order |
| `kg.concept("tag:style/trap")` or `kg.concept("style/trap")` | `Concept` (raises `KeyError` if unknown) |
| `kg.by_label("style", "trap")` | `Concept \| None` |
| `kg.by_stored("drums", "ambient music without any drums")` | `Concept \| None`, used to read tags from Postgres |
| `kg.labels("style", abstract=False)` | Labels in file order. With `abstract=True`, abstract concepts are included (for tool enums that accept `hip hop`). |

```python
@dataclass(frozen=True)
class Category:
    name: str  # "style"
    kind: Literal["sound", "lyric"]
    definition: str
    clap_templates: tuple[str, ...]  # sound only
    max_labels: int | None  # lyric only
    concepts: tuple[Concept, ...]  # file order


@dataclass(frozen=True)
class Concept:
    id: str  # "style/trap"
    uri: str  # "tag:style/trap"
    category: str
    label: str
    stored: str | None  # None for abstract concepts
    scored: bool
    clap_text: str  # label unless overridden
    definition: str | None
    broader: tuple[str, ...]  # ids
    narrower: tuple[str, ...]  # ids, derived
    related: tuple[str, ...]  # ids, symmetric
```

### Graph operations

| Call | Returns |
|---|---|
| `kg.expand("style", ["hip hop", "pop"])` | Stored values of the given labels and all their narrower concepts (transitive), with abstract concepts dropped and duplicates removed, in file order: `["trap", "drill", …, "pop", "indie pop"]` |
| `kg.related(concept, same_category=False)` | `list[Concept]` linked by `related` |
| `kg.term("soundsLikeEra")` / `kg.terms()` | A `Term` (a schema class or property: `name`, `kind`, `definition`, `attributes`) / all of them |
| `kg.scoring` | The `scoring` block of `meta.yaml`, or `None` before the first `fingerprint` |

### CLI

```
python -m musiql_kg check          # validate; exit 1 on any error
python -m musiql_kg show style     # print a category as a tree with definitions
python -m musiql_kg show style/trap
python -m musiql_kg fingerprint    # recompute and write scoring_fingerprint
```

---

## Using it from the main repo

The main repo includes this repo as a submodule at `musiql-kg/` and installs it as a uv workspace member:

```toml
# musiql/pyproject.toml
[project]
dependencies = [..., "musiql-kg"]

[tool.uv.workspace]
members = ["musiql-kg"]

[tool.uv.sources]
musiql-kg = { workspace = true, editable = true }
```

The Docker images copy `pyproject.toml`, `README.md` and `musiql_kg/` and `pip install` them.

The submodule commit pins the graph version. To pick up changes, run `git submodule update --remote musiql-kg`, commit the pointer, and follow the rescore table above if `labels_version` changed.

## Tests

```
uv run pytest
```

`test_graphs.py` loads the bundled graphs and runs `check`. `test_sdk.py` builds small fixture graphs to test lookups, `expand`, `related`, every validation rule and the scoring guard.
