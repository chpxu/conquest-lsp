from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .check_coords import CoordContext, check_coords
from .diagnostics import check_columns, count, value_problem
from .globals import ERROR, MAX_LINE, WARNING, Diagnostic
from .parser import Block, Entry, InputFile, Token, to_boolean, to_integer
from .tags import Tag, TagDatabase

GROUP_COLUMNS = [{"name": "atom", "type": "integer", "doc": "atom number"}]
SPECIES_BLOCK, TABLE_BLOCK, GROUP_BLOCK, UNKNOWN_BLOCK = (
    "species",
    "table",
    "group",
    "unknown",
)


def block_kind(doc: InputFile, block: Block, db: TagDatabase) -> str:
    name = block.name.lower()
    if db.block(name):
        return TABLE_BLOCK
    if name in (label.lower() for label in doc.species()):
        return SPECIES_BLOCK
    if name in doc.atom_groups():
        return GROUP_BLOCK
    return UNKNOWN_BLOCK


def boolean(doc: InputFile, db: TagDatabase, name: str) -> bool:
    entry = doc.find(name)
    if entry:
        return to_boolean(entry.values[0].text) is not False if entry.values else True
    tag = db.get(name)
    return bool(tag and tag.default and to_boolean(tag.default))


def integer(doc: InputFile, db: TagDatabase, name: str) -> int | None:
    entry = doc.find(name)
    if entry:
        return to_integer(entry.values[0].text) if entry.values else None
    tag = db.get(name)
    return to_integer((tag.default or "").split(" ")[0]) if tag else None


def coord_context(doc: InputFile, db: TagDatabase) -> CoordContext:
    units = doc.find("General.DistanceUnits")
    return CoordContext(
        species=integer(doc, db, "General.NumberOfSpecies"),
        labels=tuple(doc.species()),
        fractional=boolean(doc, db, "IO.FractionalAtomicCoords"),
        unit="Å"
        if units
        and units.value.lower().startswith("a")
        and not units.value.lower().startswith("a0")
        else "Bohr",
    )


def coord_path(doc: InputFile, folder: Path) -> Path | None:
    entry = doc.find("IO.Coordinates")
    return folder / entry.value if entry and entry.value else None


class InputChecker:
    def __init__(
        self,
        doc: InputFile,
        db: TagDatabase,
        folder: Path | None,
        read: Callable[[Path], str | None],
    ):
        self.doc: InputFile = doc
        self.db: TagDatabase = db
        self.folder: Path | None = folder
        self.read: Callable[[Path], str | None] = read
        self.found: list[Diagnostic] = []

    def add(
        self,
        line: int,
        start: int,
        end: int,
        severity: int,
        message: str,
        code: str,
        related: int | None = None,
    ) -> None:
        self.found.append(
            Diagnostic(line, start, end, severity, message, code, related)
        )

    def run(self) -> list[Diagnostic]:
        for line, start, end, message in self.doc.problems:
            self.add(line, start, end, ERROR, message, "block")
        for number, line in enumerate(self.doc.lines):
            if len(line.rstrip()) > MAX_LINE and not line.lstrip().startswith("#"):
                self.add(
                    number,
                    MAX_LINE,
                    len(line),
                    WARNING,
                    f"CONQUEST only reads the first {MAX_LINE} characters of a line",
                    "length",
                )
        self.check_entries(self.doc.entries, species=False)
        self.check_blocks()
        self.check_block_needs()
        self.check_species()
        self.check_groups()
        self.check_coordinates()
        return self.found

    def check_entries(self, entries: list[Entry], species: bool) -> None:
        seen: dict[str, Entry] = {}
        for entry in entries:
            name = entry.name
            key = name.text.lower()
            tag = self.db.flag(key)
            if key in seen:
                first = seen[key]
                used = f"'{first.value}'" if first.value else "the value"
                self.add(
                    entry.line,
                    name.start,
                    name.end,
                    WARNING,
                    f"{name.text} is repeated: CONQUEST uses the first one, {used} on line {first.line + 1}",
                    "duplicate",
                    first.line,
                )
            else:
                seen[key] = entry
            if tag is None:
                self.unknown_flag(entry)
                continue
            if tag.per_species and not species:
                self.add(
                    entry.line,
                    name.start,
                    name.end,
                    WARNING,
                    f"{tag.name} is only read inside a species block, such as %block Fe",
                    "context",
                )
            elif species and not tag.per_species:
                self.add(
                    entry.line,
                    name.start,
                    name.end,
                    WARNING,
                    f"{tag.name} is not a species setting: move it outside the block",
                    "context",
                )
            self.check_value(entry, tag)

    def unknown_flag(self, entry: Entry) -> None:
        name = entry.name
        if self.db.block(name.text):
            message = f"{name.text} is a block: write %block {name.text}"
        else:
            guess = self.db.suggest(name.text, blocks=False)
            message = f"Unknown tag '{name.text}'"
            message += f": did you mean {guess.name}?" if guess else ""
        self.add(entry.line, name.start, name.end, WARNING, message, "unknown-tag")

    def check_value(self, entry: Entry, tag: Tag) -> None:
        if tag.type == "presence":
            if entry.values and to_boolean(entry.values[0].text) is False:
                self.add(
                    entry.line,
                    entry.name.start,
                    entry.values[0].end,
                    WARNING,
                    f"{tag.name} takes effect whenever it is present, even with F: remove it to turn it off",
                    "presence",
                )
            return
        if not entry.values:
            if tag.type != "boolean" and not tag.empty:  # a bare boolean means true
                self.add(
                    entry.line,
                    entry.name.start,
                    entry.name.end,
                    ERROR,
                    f"{tag.name} needs a value ({tag.type})",
                    "missing-value",
                )
            return
        value, last = entry.values[0], entry.values[-1]
        if tag.type == "string":
            if not tag.accepts(entry.value):
                self.bad_option(entry, tag, entry.value, value.start, last.end)
            return
        if tag.type == "boolean":
            if to_boolean(value.text) is None:
                self.add(
                    entry.line,
                    value.start,
                    value.end,
                    ERROR,
                    f"{tag.name} must be T or F, not '{value.text}'",
                    "type",
                )
        else:
            problem = value_problem(value.text, tag.type)
            if problem:
                self.add(
                    entry.line,
                    value.start,
                    value.end,
                    ERROR,
                    f"{tag.name} must be {problem}",
                    "type",
                )
            elif not tag.accepts(value.text):
                self.bad_option(entry, tag, value.text, value.start, value.end)
        if len(entry.values) > 1:
            extra = entry.values[1]
            text = self.doc.lines[entry.line][extra.start : last.end]
            self.add(
                entry.line,
                extra.start,
                last.end,
                WARNING,
                f"'{text}' is ignored: {tag.name} takes one value",
                "extra-value",
            )

    def bad_option(
        self, entry: Entry, tag: Tag, value: str, start: int, end: int
    ) -> None:
        note = " (case matters here)" if tag.case_sensitive else ""
        self.add(
            entry.line,
            start,
            end,
            ERROR,
            f"{tag.name} must be one of {', '.join(tag.options)}{note}, not '{value}'",
            "option",
        )

    def check_blocks(self) -> None:
        seen: dict[str, Block] = {}
        for block in self.doc.blocks:
            for line, start, end in block.comments:
                self.add(
                    line,
                    start,
                    end,
                    ERROR,
                    "Comments are not allowed inside a block",
                    "block-comment",
                )
            if not block.label:
                continue
            label = block.label
            key = label.text.lower()
            if key in seen:
                self.add(
                    block.line,
                    label.start,
                    label.end,
                    WARNING,
                    f"Block {label.text} is repeated: CONQUEST uses the first one, online {seen[key].line + 1}",
                    "duplicate",
                    seen[key].line,
                )
            _ = seen.setdefault(key, block)
            if block.end_label and block.end_label.text.lower() != key:
                self.add(
                    block.end,
                    block.end_label.start,
                    block.end_label.end,
                    WARNING,
                    f"This closes block {label.text}, not {block.end_label.text}",
                    "block",
                )
            kind = block_kind(self.doc, block, self.db)
            if kind == SPECIES_BLOCK:
                self.check_entries(block.entries, species=True)
            elif kind == GROUP_BLOCK:
                self.check_rows(block, GROUP_COLUMNS)
            elif kind == TABLE_BLOCK:
                tag = self.db.block(key)
                if tag is not None and tag.columns:
                    self.check_rows(block, tag.columns)
            else:
                guess = self.db.suggest(label.text, blocks=True)
                message = f"Block '{label.text}' is not a known block or a species in ChemicalSpeciesLabel"
                message += f": did you mean {guess.name}?" if guess else ""
                if self.db.flag(key):
                    message = f"{label.text} is not a block: write '{label.text} value'"
                self.add(
                    block.line,
                    label.start,
                    label.end,
                    WARNING,
                    message,
                    "unknown-block",
                )

    def check_rows(self, block: Block, columns: list[dict]) -> None:
        for line, row in block.rows:
            self.found += check_columns(line, row, columns, block.name)

    def used(self, tag: Tag) -> dict[str, str] | None:
        if not tag.used_when:
            return {}
        for settings in tag.used_when:
            if all(
                boolean(self.doc, self.db, name) == to_boolean(value)
                for name, value in settings.items()
            ):
                return settings
        return None

    def check_block_needs(self) -> None:
        """Missing blocks, and blocks with incorrect number of entries."""
        for tag in self.db.tags.values():
            if not tag.is_block:
                continue
            settings = self.used(tag)
            if settings is None:
                continue
            block = self.doc.find_block(tag.name)
            rows = tag.rows
            needed = rows.get("count")
            if "tag" in rows:
                number = integer(self.doc, self.db, rows["tag"])
                needed = (
                    None
                    if number is None
                    else number * rows.get("times", 1) + rows.get("plus", 0)
                )
            if block is None:
                if tag.required and needed != 0:
                    cause = next((e for e in map(self.doc.find, settings) if e), None)
                    why = (
                        f" when {cause.name.text} is {cause.value or 'T'}"
                        if cause
                        else ""
                    )
                    at = (
                        (cause.line, cause.name.start, cause.name.end)
                        if cause
                        else (0, 0, 1)
                    )
                    self.add(
                        *at,
                        ERROR,
                        f"Block {tag.name} is required{why}",
                        "missing-block",
                    )
                continue
            if needed is None or block.end is None or not block.label:
                continue
            have = len(block.rows)
            reason = (
                f" ({rows['tag']} is {integer(self.doc, self.db, rows['tag'])})"
                if "tag" in rows
                else ""
            )
            if have < needed:
                self.add(
                    block.line,
                    block.label.start,
                    block.label.end,
                    ERROR,
                    f"{tag.name} needs {count(needed, 'line')}{reason}, but has {have}",
                    "rows",
                )
            elif have > needed and rows.get("exact"):
                self.add(
                    block.rows[needed][0],
                    block.rows[needed][1][0].start,
                    block.rows[needed][1][-1].end,
                    WARNING,
                    f"{tag.name}: lines after the first {needed} are ignored{reason}",
                    "rows",
                )

    def check_species(self) -> None:
        total = integer(self.doc, self.db, "General.NumberOfSpecies")
        block = self.doc.find_block("ChemicalSpeciesLabel")
        if block:
            seen: dict[int, int] = {}
            files = boolean(self.doc, self.db, "General.PAOFromFiles")
            for line, row in block.rows[:total]:
                index = to_integer(row[0].text)
                if index is not None and index in seen:
                    self.add(
                        line,
                        row[0].start,
                        row[0].end,
                        ERROR,
                        f"Species {index} is already defined on line {seen[index] + 1}",
                        "species",
                        seen[index],
                    )
                elif index is not None:
                    seen[index] = line
                    self.species_range(line, row[0], index, total)
                if files and len(row) == 3:
                    self.add(
                        line,
                        row[0].start,
                        row[-1].end,
                        ERROR,
                        "ChemicalSpeciesLabel needs a fourth column, the ion file, when General.PAOFromFiles is T",
                        "columns",
                    )
                self.check_ion_file(line, row, files)
        block = self.doc.find_block("DFTplusU")
        for line, row in block.rows if block else []:
            index = to_integer(row[0].text)
            if index is not None:
                self.species_range(line, row[0], index, total)

    def check_ion_file(self, line: int, row: list[Token], files: bool) -> None:
        """Each species needs label.ion, or the fourth column with General.PAOFromFiles."""
        column = 3 if files else 2
        if self.folder is None or len(row) <= column:
            return
        token = row[column]
        name = token.text if files else f"{token.text}.ion"
        if not (self.folder / name).is_file():
            self.add(
                line,
                token.start,
                token.end,
                ERROR,
                f"Ion file '{name}' not found in {self.folder}",
                "ion-file",
            )

    def species_range(self, line: int, token, index: int, total: int | None) -> None:
        if total is not None and not 1 <= index <= total:
            self.add(
                line,
                token.start,
                token.end,
                ERROR,
                f"Species {index} is out of range: General.NumberOfSpecies is {total}",
                "species",
            )

    def check_groups(self) -> None:
        parent = self.doc.find_block("cDFT.AtomGroups")
        for line, row in parent.rows if parent else []:
            if len(row) < 4:
                continue
            label, atoms = row[3], to_integer(row[1].text)
            block = self.doc.find_block(label.text)
            if block is None:
                self.add(
                    line,
                    label.start,
                    label.end,
                    ERROR,
                    f"No %block {label.text} lists the atoms in this group",
                    "missing-block",
                )
            elif (
                atoms is not None and block.end is not None and len(block.rows) < atoms
            ):
                self.add(
                    block.line,
                    block.label.start,
                    block.label.end,
                    ERROR,
                    f"{label.text} should list {count(atoms, 'atom')}, one per line, but has {len(block.rows)}",
                    "rows",
                )

    def check_coordinates(self) -> None:
        entry = self.doc.find("IO.Coordinates")
        if entry is None:
            if any(line.strip() for line in self.doc.lines):
                self.add(
                    0,
                    0,
                    1,
                    ERROR,
                    "IO.Coordinates is not set: CONQUEST needs a coordinate file",
                    "coordinates",
                )
            return
        if boolean(self.doc, self.db, "AtomMove.RestartRun"):
            self.check_coordinate_file(
                entry,
                WARNING,
                "(this restart reads positions from md.position instead)",
            )
        else:
            self.check_coordinate_file(entry)

    def check_coordinate_file(
        self, entry: Entry, missing: int = ERROR, note: str = ""
    ) -> None:
        if not entry.values or self.folder is None:
            return
        at = (entry.line, entry.values[0].start, entry.values[-1].end)
        text = self.read(self.folder / entry.value)
        if text is None:
            self.add(
                *at,
                missing,
                f"Coordinate file '{entry.value}' not found {note or f'in {self.folder}'}",
                "coordinates",
            )
            return
        if boolean(self.doc, self.db, "IO.PdbIn"):
            return
        problems = check_coords(text, coord_context(self.doc, self.db))
        if problems:
            worst = min(problems, key=lambda d: (d.severity, d.line))  # errors first
            more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
            self.add(
                *at,
                worst.severity,
                f"{entry.value}, line {worst.line + 1}: {worst.message}{more}",
                "coordinates",
            )
