"""Command line: python -m musiql_kg {check, show, fingerprint} [--graphs DIR]."""

import argparse
import sys
from importlib.resources import as_file
from pathlib import Path

from musiql_kg import KGError, bundled_path, load
from musiql_kg.graph import KnowledgeGraph
from musiql_kg.model import Concept
from musiql_kg.scoring import check, write_meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m musiql_kg")
    parser.add_argument(
        "--graphs", type=Path, help="graphs directory (default: the bundled graphs)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate the graphs and meta.yaml; exit 1 on any error")
    show = sub.add_parser("show", help="print categories, one category's tree, or a concept")
    show.add_argument("ref", nargs="?", help="a category (style) or concept (style/trap)")
    sub.add_parser("fingerprint", help="record the scoring fingerprint in meta.yaml")
    args = parser.parse_args(argv)

    try:
        kg = load(args.graphs)
    except KGError as e:
        print(e, file=sys.stderr)
        return 1

    if args.command == "check":
        problems = check(kg)
        for p in problems:
            print(f"error: {p}", file=sys.stderr)
        if problems:
            return 1
        print(
            f"ok: {len(kg.categories)} categories, {len(kg.concepts())} concepts, "
            f"version {kg.version}, labels_version {kg.labels_version}"
        )
        return 0

    if args.command == "show":
        return _show(kg, args.ref)

    # fingerprint
    with as_file(args.graphs or bundled_path()) as root:
        try:
            write_meta(kg, Path(root) / "meta.yaml")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    print(f"wrote meta.yaml (labels_version {kg.labels_version})")
    return 0


def _show(kg: KnowledgeGraph, ref: str | None) -> int:
    if ref is None:
        for cat in kg.categories.values():
            scored = sum(k.scored for k in cat.concepts)
            print(f"{cat.name:12} {cat.kind:6} {scored:3} tags  {cat.definition or ''}")
        return 0
    if ref in kg.categories:
        cat = kg.categories[ref]
        print(f"{cat.name} ({cat.kind}): {cat.definition or ''}")
        for k in cat.concepts:
            if not k.broader:
                _tree(kg, k, 1)
        print("\n* abstract: expanded to its narrower tags, never stored")
        return 0
    try:
        k = kg.concept(ref)
    except KeyError as e:
        print(f"error: {e.args[0]}", file=sys.stderr)
        return 1
    print(k.uri)
    for name in ("label", "stored", "clap_text", "definition"):
        print(f"  {name:10} {getattr(k, name)}")
    print(f"  {'scored':10} {k.scored}")
    for name in ("broader", "narrower", "related"):
        print(f"  {name:10} {', '.join(getattr(k, name)) or '-'}")
    return 0


def _tree(kg: KnowledgeGraph, k: Concept, depth: int) -> None:
    mark = "*" if not k.scored else " "
    definition = f"  - {k.definition}" if k.definition else ""
    print(f"{'  ' * depth}{mark}{k.label}{definition}")
    for child in k.narrower:
        _tree(kg, kg.concept(child), depth + 1)


if __name__ == "__main__":
    sys.exit(main())
