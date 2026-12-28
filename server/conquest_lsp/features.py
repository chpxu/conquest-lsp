"""Completion and hover."""

from __future__ import annotations

import re
from pathlib import Path

from .check_coords import ATOM, CoordContext, data_lines
from .check_input import (
    GROUP_BLOCK,
    GROUP_COLUMNS,
    SPECIES_BLOCK,
    TABLE_BLOCK,
    block_kind,
)
from .parser import InputFile, split_row, to_integer, tokenize
from .tags import Tag, TagDatabase

KIND_PROPERTY, KIND_VALUE, KIND_FILE, KIND_STRUCT = 10, 12, 17, 22
WORD = r"[\w.%/+-]*"


def describe(tag: Tag) -> str:
    """Hover text for a tag."""
    kind = {"presence": "presence flag"}.get(tag.type, tag.type)
    title = f"**{'%block ' if tag.is_block else ''}{tag.name}** ({kind})"
    parts = [title]
    if tag.columns:
        parts.append("```text\n" + " ".join(c["name"] for c in tag.columns) + "\n```")
    if tag.options:
        parts.append("Options: " + ", ".join(f"`{o}`" for o in tag.options))
    if tag.default is not None:
        parts.append(f"Default: {tag.default}")
    if tag.doc:
        parts.append(tag.doc)
    if tag.undocumented:
        where = "post-processing" if tag.source == "post-processing" else "CONQUEST"
        parts.append(
            f"*Undocumented: read by the {where} source, but not described in the manual.*"
        )
    return "\n\n".join(parts)


def detail(tag: Tag) -> str:
    text = tag.type + (f", default {tag.default}" if tag.default is not None else "")
    return text + (" (undocumented)" if tag.undocumented else "")


def complete_input(
    doc: InputFile,
    db: TagDatabase,
    folder: Path | None,
    line: int,
    column: int,
    snippets: bool,
) -> list[dict]:
    """Items carry `range` as (start, end) string indices on the line."""
    text = doc.lines[line] if line < len(doc.lines) else ""
    prefix = text[:column]
    if tokenize(prefix)[1] is not None:
        return []  # inside a comment
    rest = re.match(WORD, text[column:]).end()

    def item(label: str, kind: int, start: int, **fields) -> dict:
        return {"label": label, "kind": kind, "range": (start, column + rest), **fields}

    block = doc.block_at(line)
    kind = block_kind(doc, block, db) if block else None

    match = re.match(r"\s*%(block|endblock)\s+(" + WORD + ")$", prefix, re.IGNORECASE)
    if match:
        start = match.start(2)
        if match.group(1).lower() == "endblock":
            opened = next((b for b in reversed(doc.blocks) if b.line < line), None)
            return (
                [item(opened.name, KIND_STRUCT, start)]
                if opened and opened.name
                else []
            )
        items = [
            item(t.name, KIND_STRUCT, start, tag=t)
            for t in db.tags.values()
            if t.is_block
        ]
        items += [
            item(s, KIND_STRUCT, start, detail="species block")
            for s in dict.fromkeys(doc.species())
        ]
        return items

    match = re.match(r"\s*(" + WORD + ")$", prefix)
    if match:
        start, typed = match.start(1), match.group(1).lower()
        items = []
        if block:
            items.append(item("%endblock", KIND_STRUCT, start))
            if kind in (TABLE_BLOCK, GROUP_BLOCK):
                return items
        else:
            names = [(t.name, t) for t in db.tags.values() if t.is_block]
            names += [
                (s, None) for s in dict.fromkeys(doc.species()) if not doc.find_block(s)
            ]
            for name, tag in names:
                fields = {"tag": tag} if tag else {"detail": "species block"}
                if snippets:
                    fields["snippet"] = f"%block {name}\n$0\n%endblock"
                items.append(item(f"%block {name}", KIND_STRUCT, start, **fields))
        # After "minE." only offer minE.*;
        space = typed[: typed.rfind(".") + 1]
        for tag in db.tags.values():
            if (
                tag.is_block
                or tag.per_species != bool(block)
                or not tag.name.lower().startswith(space)
            ):
                continue
            items.append(item(tag.name, KIND_PROPERTY, start, tag=tag))
        if space:
            items = [i for i in items if i["label"].lower().startswith(space)]
        return items

    match = re.match(r"\s*([\w.-]+)[\s=:]+(\S*)$", prefix)
    tag = (
        db.flag(match.group(1))
        if match and kind not in (TABLE_BLOCK, GROUP_BLOCK)
        else None
    )
    if not tag:
        return []
    start = match.start(2)
    if tag.type == "boolean":
        return [
            item(v, KIND_VALUE, start, detail="default" if tag.default == v else "")
            for v in ("T", "F")
        ]
    if tag.options:
        return [
            item(o, KIND_VALUE, start, detail="default" if tag.default == o else "")
            for o in tag.options
        ]
    if tag.path and folder and folder.is_dir():
        files = sorted(
            p.name
            for p in folder.iterdir()
            if p.is_file() and not p.name.startswith(".")
        )
        return [item(name, KIND_FILE, start) for name in files[:200]]
    return []


def column_hover(columns: list[dict], row: list, column: int) -> str | None:
    for i, token in enumerate(row):
        if token.start <= column <= token.end:
            if i >= len(columns) and not columns[-1].get("repeat"):
                return None
            spec = columns[min(i, len(columns) - 1)]
            return f"**{spec['name']}** ({spec['type']}): {spec.get('doc', '')}"
    return None


def hover_input(doc: InputFile, db: TagDatabase, line: int, column: int) -> str | None:
    if line >= len(doc.lines):
        return None
    tokens, comment = tokenize(doc.lines[line])
    if not tokens or (comment is not None and column >= comment):
        return None
    first = tokens[0]
    if first.text.lower() in ("%block", "%endblock"):
        block = next((b for b in doc.blocks if line in (b.line, b.end)), None)
        if not block:
            return None
        tag = db.block(block.name)
        if tag:
            return describe(tag)
        if block_kind(doc, block, db) == SPECIES_BLOCK:
            return f"**%block {block.name}**\n\nSettings for species {block.name} (`Atom.*` tags)."
        return None
    block = doc.block_at(line)
    kind = block_kind(doc, block, db) if block else None
    if kind == TABLE_BLOCK or kind == GROUP_BLOCK:
        columns = db.block(block.name).columns if kind == TABLE_BLOCK else GROUP_COLUMNS
        return (
            column_hover(columns, split_row(doc.lines[line], comment), column)
            if columns
            else None
        )
    tag = db.flag(first.text)
    return describe(tag) if tag and first.start <= column <= tokens[-1].end else None


def hover_coords(
    text: str, context: CoordContext, line: int, column: int
) -> str | None:
    order = next(
        ((i, t) for i, (n, t) in enumerate(data_lines(text)) if n == line), None
    )
    if order is None:
        return None
    index, content = order
    if index < 3:
        return f"**Lattice vector {index + 1}** ({context.unit})"
    if index == 3:
        return "**Number of atoms**"
    row = split_row(content)
    found = column_hover(ATOM, row[:7], column)
    if not found:
        return None
    if row[0].start <= column <= row[min(2, len(row) - 1)].end:
        found += (
            f", {'fractional' if context.fractional else 'Cartesian, ' + context.unit}"
        )
    elif len(row) > 3 and row[3].start <= column <= row[3].end:
        species = to_integer(row[3].text)
        if species and species <= len(context.labels):
            found += f"\n\nSpecies {species} is **{context.labels[species - 1]}**"
    return found + f"\n\nAtom {index - 3}"
