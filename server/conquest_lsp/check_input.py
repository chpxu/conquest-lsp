from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path

from .check_coords import CoordContext, check_coords
from .diagnostics import check_columns, count, value_problem
from .globals import ERROR, MAX_LINE, WARNING, Diagnostic
from .output_files import numbered, processes, runs
from .parser import (
    Block,
    Entry,
    InputFile,
    Token,
    to_boolean,
    to_integer,
    to_real,
)
from .read_ion import Ion, IonCache
from .tags import Tag, TagDatabase

GROUP_COLUMNS = [{"name": "atom", "type": "integer", "doc": "atom number"}]
SPECIES_BLOCK, TABLE_BLOCK, GROUP_BLOCK, UNKNOWN_BLOCK = (
    "species",
    "table",
    "group",
    "unknown",
)
MAX_SUPPORTS, MAX_PAOS = 25, 100  # with trial vectors, for each species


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
        ions: IonCache | None = None,
    ):
        self.doc: InputFile = doc
        self.db: TagDatabase = db
        self.folder: Path | None = folder
        self.read: Callable[[Path], str | None] = read
        self.ion_cache: IonCache = ions or IonCache()
        self.ions: dict[int, Ion] = {}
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
        self.check_multisite()
        self.check_trial_vectors()
        self.check_saved_matrices()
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
            self.load_ions(block, total, files)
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

    def load_ions(self, block: Block, total: int | None, files: bool) -> None:
        """Read the ion files, once ChemicalSpeciesLabel is complete and correct."""
        names: dict[int, str] = {}
        for _, row in block.rows[:total]:
            number = to_integer(row[0].text)
            if number is not None and len(row) > (3 if files else 2):
                names[number] = row[3].text if files else f"{row[2].text}.ion"
        if (
            self.folder
            and total
            and block.end is not None
            and set(names) == set(range(1, len(names) + 1))
            and len(names) == total
        ):
            self.ions = self.ion_cache.load(self.folder, names)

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

    def species_entry(self, species: int, name: str) -> Entry | None:
        """An Atom.* setting for a species, if it has a value."""
        labels = self.doc.find_block("ChemicalSpeciesLabel")
        for _, row in labels.rows if labels else []:
            if len(row) > 2 and to_integer(row[0].text) == species:
                block = self.doc.find_block(row[2].text)
                for entry in block.entries if block else []:
                    if entry.name.text.lower() == name.lower():
                        return entry if entry.values else None
        return None

    def supports(self, species: int) -> int | None:
        """The number of support functions, which defaults to the number of PAOs."""
        entry = self.supports_entry(species)
        number = to_integer(entry.values[0].text) if entry else 0
        if number == 0 and species in self.ions:
            return self.ions[species].npao
        return number if number and number > 0 else None

    def supports_entry(self, species: int) -> Entry | None:
        return self.species_entry(species, "Atom.NumberOfSupports")

    def check_multisite(self) -> None:
        """Settings for multi-site and on-site support functions."""
        total = integer(self.doc, self.db, "General.NumberOfSpecies")
        labels = self.doc.find_block("ChemicalSpeciesLabel")
        if labels is None or not boolean(self.doc, self.db, "Basis.MultisiteSF"):
            return
        species: dict[int, tuple[int, Token]] = {}
        for line, row in labels.rows[:total]:
            number = to_integer(row[0].text)
            if number is not None and len(row) > 2:
                species.setdefault(number, (line, row[2]))
        for number, (line, label) in species.items():
            if self.doc.find_block(label.text) is None:
                self.add(
                    line,
                    label.start,
                    label.end,
                    ERROR,
                    f"Basis.MultisiteSF needs a block for each species: add %block {label.text}",
                    "missing-block",
                )
            self.check_ranges(number)
        loaded = self.loading("Basis.LoadCoeffs") is not None
        if not loaded and species and all(map(self.uncontracted, species)):
            entry = self.doc.find("Basis.MultisiteSF")
            if entry:
                self.add(
                    entry.line,
                    entry.name.start,
                    entry.name.end,
                    ERROR,
                    "Basis.MultisiteSF needs fewer support functions than PAOs: "
                    + "set Atom.NumberOfSupports for each species",
                    "multisite",
                )
            return
        for number, (line, label) in species.items():
            problem = self.supports_problem(number, loaded)
            if problem is None:
                continue
            entry = self.supports_entry(number)
            block = self.doc.find_block(label.text)
            if entry:
                at = (entry.line, entry.values[0].start, entry.values[-1].end)
            elif block and block.label:
                at = (block.line, block.label.start, block.label.end)
            else:
                at = (line, label.start, label.end)
            unset = "" if entry else "Atom.NumberOfSupports is not set. "
            self.add(*at, ERROR, f"{unset}{label.text} {problem}", "multisite")

    def check_ranges(self, species: int) -> None:
        inner = self.species_entry(species, "Atom.MultisiteRange")
        outer = self.species_entry(species, "Atom.LFDRange")
        if inner is None or outer is None:
            return  # Atom.LFDRange defaults to Atom.MultisiteRange
        small, large = to_real(inner.values[0].text), to_real(outer.values[0].text)
        if small is not None and large is not None and large < small:
            self.add(
                outer.line,
                outer.values[0].start,
                outer.values[0].end,
                WARNING,
                f"Atom.LFDRange should be at least Atom.MultisiteRange, which is {inner.values[0].text}",
                "multisite",
            )

    def uncontracted(self, species: int) -> bool:
        """Does a species have as many support functions as PAOs?"""
        entry = self.supports_entry(species)
        number = to_integer(entry.values[0].text) if entry else 0
        ion = self.ions.get(species)
        return number == 0 or (ion is not None and number == ion.npao)

    def supports_problem(self, species: int, loaded: bool) -> str | None:
        """Why CONQUEST would reject the number of multi-site support functions."""
        ion, number = self.ions.get(species), self.supports(species)
        if ion is None or number is None or number == ion.sz:
            return None
        if number > ion.npao:
            return f"has only {count(ion.npao, 'PAO')}, so it cannot have {number} support functions"
        if not boolean(self.doc, self.db, "Multisite.nonminimal"):
            return f"needs {count(ion.sz, 'support function')} (SZ size), not {number}, unless Multisite.nonminimal is T"
        trial = all(
            boolean(self.doc, self.db, name)
            for name in ("Multisite.LFD", "Multisite.LFD.ReadTVEC")
        )
        if number == ion.szp or trial or loaded:
            return None
        return (
            f"needs {ion.sz} (SZ size) or {ion.szp} (SZP size) support functions, not {number}, "
            + "unless Multisite.LFD.ReadTVEC or Basis.LoadCoeffs is T"
        )

    def check_trial_vectors(self) -> None:
        block = self.doc.find_block("LFDTrialVector")
        if block is None or block.label is None or block.end is None:
            return
        at = (block.line, block.label.start, block.label.end)
        needs = ["Basis.MultisiteSF", "Multisite.LFD", "Multisite.LFD.ReadTVEC"]
        off = [name for name in needs if not boolean(self.doc, self.db, name)]
        if off:
            self.add(
                *at,
                WARNING,
                f"LFDTrialVector is not read unless {' and '.join(off)} {'is' if len(off) == 1 else 'are'} T",
                "unused-block",
            )
            return
        self.check_trial_order(block, at)
        paos: dict[int, tuple[int, int]] = {}
        for line, row in block.rows:
            species = to_integer(row[0].text)
            npao = to_integer(row[2].text) if len(row) > 2 else None
            if species is None or npao is None:
                continue  # reported by check_columns
            first, first_line = paos.setdefault(species, (npao, line))
            ion = self.ions.get(species)
            problem = None
            if npao < 1:
                problem = "npao must be at least 1"
            elif ion and npao != ion.npao:
                problem = f"npao should be {ion.npao}, the number of PAOs in the ion file of species {species}"
            elif ion is None and npao != first:
                problem = f"npao is {npao}, but {first} for the same species on line {first_line + 1}"
            elif npao > MAX_PAOS and line == first_line:
                problem = f"CONQUEST allows at most {MAX_PAOS} PAOs for trial vectors"
            if problem:
                self.add(line, row[2].start, row[2].end, ERROR, problem, "trial-vector")
            wanted, have = ion.npao if ion else npao, len(row) - 3
            if 0 < have < wanted:
                self.add(
                    line,
                    row[3].start,
                    row[-1].end,
                    ERROR,
                    f"Expected {count(wanted, 'coefficient')}, one per PAO, but found {have}",
                    "trial-vector",
                )
            elif have > wanted > 0:
                self.add(
                    line,
                    row[3 + wanted].start,
                    row[-1].end,
                    WARNING,
                    f"Expected {count(wanted, 'coefficient')}, one per PAO, but found {have}: the rest are ignored",
                    "trial-vector",
                )

    def check_trial_order(self, block: Block, at: tuple[int, int, int]) -> None:
        """There is a line for each support function of species 1, then 2, and so on."""
        total = integer(self.doc, self.db, "General.NumberOfSpecies")
        if total is None or total < 1:
            return
        species, sf = 1, 1
        number = self.supports(species)
        for line, row in block.rows:
            whole = (line, row[0].start, row[-1].end)
            if species > total:
                self.add(
                    *whole,
                    WARNING,
                    "LFDTrialVector: lines after the last support function are ignored",
                    "rows",
                )
                return
            if sf == 1 and number and number > MAX_SUPPORTS:
                entry = self.supports_entry(species)
                self.add(
                    *(
                        (entry.line, entry.values[0].start, entry.values[-1].end)
                        if entry
                        else at
                    ),
                    ERROR,
                    f"Species {species} has {number} support functions, but CONQUEST allows at most {MAX_SUPPORTS} for trial vectors",
                    "trial-vector",
                )
            given = [to_integer(token.text) for token in row[:2]]
            if number is None and sf > 1 and given == [species + 1, 1]:
                species, sf = species + 1, 1  # the end of a species of unknown size
                number = self.supports(species)
            if len(given) == 2 and None not in given and given != [species, sf]:
                self.add(
                    line,
                    row[0].start,
                    row[1].end,
                    ERROR,
                    f"Expected species {species}, sf {sf} here: {self.trial_layout(species, sf)}",
                    "trial-vector",
                )
                return  # the lines after this would all be wrong too otherwise
            sf += 1
            if number and sf > number:
                species, sf = species + 1, 1
                number = self.supports(species) if species <= total else None
        if species < total or (species == total and (sf == 1 or number)):
            self.add(
                *at,
                ERROR,
                f"LFDTrialVector ends too soon: the next line should be for species {species}, sf {sf}",
                "rows",
            )

    def trial_layout(self, species: int, sf: int) -> str:
        """Analyse order of support functions in LFDTrialVector"""
        before = species - 1 if sf == 1 and species > 1 else species
        number = self.supports(before)
        if number is None:
            return "each species needs its support functions in order"
        return (
            f"species {before} has {count(number, 'support function')}, listed in order"
        )

    def loading(self, name: str) -> Entry | None:
        """The setting that turns on General.LoadDM or Basis.LoadCoeffs, if any.

        Both default to T in a run with AtomMove.RestartRun.
        """
        name = name if self.doc.find(name) else "AtomMove.RestartRun"
        return self.doc.find(name) if boolean(self.doc, self.db, name) else None

    def check_saved_matrices(self) -> None:
        """Matrices from an earlier run: one file for each of its processes."""
        basis = self.doc.find("Basis.BasisSet")
        blips = basis is not None and basis.value.lower() == "blips"
        multisite = boolean(self.doc, self.db, "Basis.MultisiteSF") and not blips
        density = self.loading("General.LoadDM")
        supports = self.loading("Basis.LoadCoeffs") if multisite else None
        if density and multisite and not supports:
            self.saved_problem(
                density,
                "loading the density matrix needs Basis.LoadCoeffs T too, because Basis.MultisiteSF is T",
                "multisite",
            )
        first = density or supports
        index = integer(self.doc, self.db, "IO.MatrixFile.FileIndex")
        if first is None or index is None or self.folder is None:
            return
        name = f"InfoGlobal.i{index:02}"
        total = processes(self.folder / name, word=1)
        if not (self.folder / name).is_file():
            self.saved_problem(first, f"{name} not found in {self.folder}")
        elif total is None:
            self.saved_problem(
                first, f"{name} should have the number of processes on line 2"
            )
        if density:
            method = self.doc.find("DM.SolutionMethod")
            ordern = method is not None and method.value[:6].lower() == "ordern"
            stub = "Lmatrix2" if ordern else "Kmatrix2"
            self.check_matrix_files(density, f"{stub}.i{index:02}", name, total)
        if supports:
            self.check_matrix_files(
                supports, f"SFcoeffmatrix2.i{index:02}", name, total
            )

    def saved_problem(
        self, entry: Entry, message: str, code: str = "restart-file"
    ) -> None:
        self.add(
            entry.line,
            entry.name.start,
            entry.values[-1].end if entry.values else entry.name.end,
            ERROR,
            f"{entry.name.text}: {message}",
            code,
        )

    def check_matrix_files(
        self, entry: Entry, stub: str, info: str, total: int | None
    ) -> None:
        if self.folder is None:
            return
        name = f"{stub}.pNNNNNN"
        numbers = numbered(self.folder, name)
        if not numbers:
            self.saved_problem(entry, f"no {name} files found in {self.folder}")
        elif total:
            start = 0 if boolean(self.doc, self.db, "IO.MatrixFile.RankFromZero") else 1
            missing = total - sum(start <= n < start + total for n in numbers)
            if missing:
                gap = next(n for n in itertools.count(start) if n not in numbers)
                self.saved_problem(
                    entry,
                    f"{info} is for {runs(total)}, but {count(missing, 'file')} missing "
                    + f"from {name}, starting with number {gap}",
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
