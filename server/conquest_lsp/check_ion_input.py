from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .check_input import GROUP_BLOCK, InputChecker, block_kind, integer
from .diagnostics import check_columns, count, value_problem
from .features import column_hover, hover_input
from .globals import ERROR, WARNING, Column, Diagnostic
from .parser import (
    Block,
    Entry,
    InputFile,
    Token,
    parse_input,
    split_row,
    to_integer,
    tokenize,
)
from .tags import DATA, Tag, TagDatabase

ION_INPUT_NAME = "conquest_ion_input"
ION_LANGUAGE = "conquest_ion"
ION_MAX_LINE = 132

SHELL_COLUMNS: list[Column] = [
    {"name": "n", "type": "integer", "doc": "principal quantum number"},
    {"name": "l", "type": "integer", "doc": "angular-momentum quantum number"},
    {"name": "nzeta", "type": "integer", "doc": "number of zeta functions"},
]
RADIUS_COLUMNS: list[Column] = [
    {
        "name": "radius",
        "type": "real",
        "doc": "PAO cutoff radius in Bohr, one per zeta",
        "repeat": True,
    }
]
ENERGY_COLUMNS: list[Column] = [
    {
        "name": "energy",
        "type": "real",
        "doc": "energy shift in Hartree, one per zeta",
        "repeat": True,
    }
]
CONFINE_COLUMNS: list[Column] = [
    {"name": "width", "type": "real", "doc": "width of the exponential confinement"},
    {"name": "prefactor", "type": "real", "doc": "prefactor of the confinement"},
]

Row = tuple[int, list[Token]]


def is_ion_input(name: str, language: str) -> bool:
    return name.lower().startswith(ION_INPUT_NAME) or language == ION_LANGUAGE


class IonTag(Tag):
    @property
    def per_species(self) -> bool:
        return self.name.lower().startswith(("atom.", "mesh."))


class IonTagDatabase(TagDatabase):
    def __init__(self) -> None:
        text = (DATA / "ion_tags.json").read_text(encoding="utf-8")
        self.tags = {
            name.lower(): IonTag(name, fields)
            for name, fields in json.loads(text)["tags"].items()
        }
        self._loose = {self.loose(key): tag for key, tag in self.tags.items()}


def setting(block: Block, name: str) -> Entry | None:
    """The first occurrence of a tag in a species block, if it has a value."""
    found = next(
        (e for e in block.entries if e.name.text.lower() == name.lower()), None
    )
    return found if found and found.values else None


class IonInputFile(InputFile):
    def species(self) -> list[str]:
        block = self.find_block("SpeciesLabels")
        return [row[1].text for _, row in block.rows if len(row) > 1] if block else []

    def atom_groups(self) -> dict[str, int | None]:
        """Basis blocks named by Atom.BasisBlock, with their number of shells.

        The shared code looks up the blocks that a file names itself here.
        """
        groups: dict[str, int | None] = {}
        for label in dict.fromkeys(self.species()):
            block = self.find_block(label)
            basis = basis_entry(block) if block else None
            if block and basis:
                shells = setting(block, "Atom.PAO_N_Shells")
                number = to_integer(shells.values[0].text) if shells else None
                groups.setdefault(basis.value.lower(), number)
        return groups


def basis_entry(block: Block) -> Entry | None:
    entry = setting(block, "Atom.BasisBlock")
    return entry if entry and not entry.value.lower().startswith("none") else None


def uses_energies(block: Block) -> bool:
    cutoffs = setting(block, "Atom.Cutoffs")
    return bool(cutoffs and cutoffs.value.lower().startswith("en"))


def parse_ion_input(text: str) -> IonInputFile:
    doc = parse_input(text)
    return IonInputFile(doc.lines, doc.entries, doc.blocks, doc.problems)


def is_shell(row: list[Token]) -> bool:
    return len(row) == 3 and all(to_integer(token.text) is not None for token in row)


def zetas(row: list[Token]) -> int | None:
    return to_integer(row[2].text) if len(row) > 2 else None


class IonInputChecker(InputChecker):
    def __init__(
        self,
        doc: IonInputFile,
        db: IonTagDatabase,
        folder: Path | None,
        read: Callable[[Path], str | None],
    ):
        super().__init__(doc, db, folder, read)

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
        message = message.replace(
            "a species in ChemicalSpeciesLabel",
            "a species in SpeciesLabels, and no corresonding Atom.BasisBlock found",
        )
        super().add(line, start, end, severity, message, code, related)

    def add_token(self, line: int, token: Token, message: str, code: str) -> None:
        self.add(line, token.start, token.end, ERROR, message, code)

    def run(self) -> list[Diagnostic]:
        for line, start, end, message in self.doc.problems:
            self.add(line, start, end, ERROR, message, "block")
        for number, text in enumerate(self.doc.lines):
            if len(text.rstrip()) > ION_MAX_LINE and not text.lstrip().startswith("#"):
                self.add(
                    number,
                    ION_MAX_LINE,
                    len(text),
                    WARNING,
                    f"MakeIonFiles only reads the first {ION_MAX_LINE} characters of a line",
                    "length",
                )
        self.check_entries(self.doc.entries, species=False)
        self.check_blocks()
        self.check_block_needs()
        self.check_species()
        return self.found

    def check_rows(self, block: Block, columns: list[dict[str, Any]]) -> None:
        if block_kind(self.doc, block, self.db) != GROUP_BLOCK:
            super().check_rows(block, columns)

    def check_species(self) -> None:
        total = integer(self.doc, self.db, "General.NumberOfSpecies")
        labels = self.doc.find_block("SpeciesLabels")
        seen: dict[int, int] = {}
        for line, row in labels.rows[:total] if labels else []:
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
            if len(row) < 2:
                continue
            block = self.doc.find_block(row[1].text)
            if block is None:
                self.add_token(
                    line,
                    row[1],
                    f"Species {row[1].text} needs its own block: %block {row[1].text}",
                    "missing-block",
                )
        for label in dict.fromkeys(name.lower() for name in self.doc.species()):
            block = self.doc.find_block(label)
            if block and block.label and block.end is not None:
                self.check_files(block, block.label)
                self.check_basis_settings(block)

    def check_files(self, block: Block, label: Token) -> None:
        names = ["Atom.PseudopotentialFile"]
        chosen = self.doc.find("General.PSFormat")
        kind = chosen.value[:3].lower() if chosen and chosen.values else "onc"
        if kind in ("onc", "ham"):
            names.append("Atom.VKBFile")
        for name in names:
            entry = setting(block, name)
            if entry is None:
                if not any(e.name.text.lower() == name.lower() for e in block.entries):
                    self.add_token(
                        block.line, label, f"{label.text} needs {name}", "missing-tag"
                    )
            elif self.folder and not (self.folder / entry.value).is_file():
                self.add(
                    entry.line,
                    entry.values[0].start,
                    entry.values[-1].end,
                    ERROR,
                    f"File '{entry.value}' not found in {self.folder}",
                    "pseudopotential-file",
                )

    def check_basis_settings(self, species: Block) -> None:
        entry = basis_entry(species)
        if entry is None:
            return
        basis = self.doc.find_block(entry.value)
        if basis is None:
            self.add(
                entry.line,
                entry.values[0].start,
                entry.values[-1].end,
                ERROR,
                f"Atom.BasisBlock names a block that does not exist: %block {entry.value}",
                "missing-block",
            )
        shells = setting(species, "Atom.PAO_N_Shells")
        if shells is None:
            if not any(
                e.name.text.lower() == "atom.pao_n_shells" for e in species.entries
            ):
                self.add_token(
                    entry.line,
                    entry.name,
                    "Atom.BasisBlock needs Atom.PAO_N_Shells, the number of shells",
                    "missing-tag",
                )
            return
        number = to_integer(shells.values[0].text)
        if number is None:
            return  # reported by check_value
        if number < 1:
            self.add_token(
                shells.line,
                shells.values[0],
                "Atom.PAO_N_Shells must be at least 1",
                "option",
            )
        elif basis and basis.label and basis.end is not None:
            self.check_basis(basis, basis.label, number, uses_energies(species))

    def check_basis(
        self, block: Block, label: Token, number: int, energies: bool
    ) -> None:
        """Lines of n l nzeta, then of radii or energies, then maybe confinement."""
        why = f" (Atom.PAO_N_Shells is {number})"
        rows = block.rows
        if not self.check_shell_count(block, label, number, why):
            return
        shells = rows[:number]
        for line, row in shells:
            self.found += check_columns(line, row, SHELL_COLUMNS, label.text)
            nzeta = zetas(row)
            if nzeta is not None and nzeta < 1:
                self.add_token(
                    line, row[2], f"{label.text}: nzeta must be at least 1", "type"
                )

        one, many = ("energy", "energies") if energies else ("radius", "radii")
        have = len(rows) - number
        cutoffs = rows[number : 2 * number]
        if have < number:
            self.add_token(
                block.line,
                label,
                f"{label.text} needs {count(number, 'line')} of {many}, one per shell{why}, but has {have}",
                "rows",
            )
        elif number < have < 2 * number:
            line, row = rows[2 * number]
            self.add(
                line,
                row[0].start,
                row[-1].end,
                ERROR,
                f"{label.text} should end after {count(number, 'line')} of {many}{why},"
                + f" or have {number} more of width and prefactor, not {have - number}",
                "rows",
            )
        for line, row in cutoffs:
            for token in row:
                problem = value_problem(token.text, "real")
                if problem:
                    self.add_token(
                        line, token, f"{label.text}: {one} must be {problem}", "type"
                    )
        # Otherwise it is not clear which line belongs to which shell
        if have == number or have >= 2 * number:
            for shell, cutoff in zip(shells, cutoffs):
                self.check_zetas(label.text, shell, cutoff, one, many)
        if have >= 2 * number:
            for line, row in rows[2 * number : 3 * number]:
                self.found += check_columns(line, row, CONFINE_COLUMNS, label.text)
        if have > 2 * number:
            line, row = rows[3 * number]
            self.add(
                line,
                row[0].start,
                row[-1].end,
                WARNING,
                f"{label.text}: lines after the first {3 * number} are ignored{why}",
                "rows",
            )

    def check_shell_count(
        self, block: Block, label: Token, number: int, why: str
    ) -> bool:
        """Does the block start with the right number of n l nzeta lines?"""
        rows = block.rows
        have = next(
            (i for i, (_, row) in enumerate(rows) if not is_shell(row)), len(rows)
        )
        if have > number and len(rows[number][1]) == zetas(rows[0][1]):
            have = number  # three whole-number radii look the same as n l nzeta
        if have == number:
            return True
        if have > number:
            line, row = rows[number]
            self.add(
                line,
                row[0].start,
                row[-1].end,
                ERROR,
                f"{label.text} has {count(have, 'line')} of n l nzeta, but should have {number}{why}",
                "rows",
            )
            return False
        # Column mismatch: warn if more columns than necessary
        if have < len(rows):
            row = rows[have][1]
            whole = to_integer(row[0].text) is not None
            if (whole and len(row) > 1) or value_problem(row[0].text, "real"):
                return True
        self.add_token(
            block.line,
            label,
            f"{label.text} has {count(have, 'line')} of n l nzeta, but should have {number}{why}",
            "rows",
        )
        return False

    def check_zetas(
        self, name: str, shell: Row, cutoff: Row, one: str, many: str
    ) -> None:
        nzeta = zetas(shell[1])
        line, row = cutoff
        if nzeta is None or nzeta < 1 or len(row) == nzeta:
            return
        values = " ".join(token.text for token in shell[1][:3])
        few = len(row) < nzeta
        extra = row[0] if few else row[nzeta]
        self.add(
            line,
            extra.start,
            row[-1].end,
            ERROR if few else WARNING,
            f"{name}: expected {nzeta} {one if nzeta == 1 else many}, found {len(row)}:"
            + f" nzeta is {nzeta} for shell '{values}' on line {shell[0] + 1}",
            "zetas",
        )


def hover_ion(
    doc: IonInputFile, db: IonTagDatabase, line: int, column: int
) -> str | None:
    block = doc.block_at(line)
    if not block or block_kind(doc, block, db) != GROUP_BLOCK:
        return hover_input(doc, db, line, column)
    number = doc.atom_groups()[block.name.lower()]
    index = next((i for i, (at, _) in enumerate(block.rows) if at == line), None)
    comment = tokenize(doc.lines[line])[1]
    if not number or number < 1 or index is None:
        return None
    if index < number:
        columns = SHELL_COLUMNS
    elif index < 2 * number:
        owner = next(
            b
            for b in map(doc.find_block, doc.species())
            if b
            and (basis := basis_entry(b))
            and basis.value.lower() == block.name.lower()
        )
        columns = ENERGY_COLUMNS if uses_energies(owner) else RADIUS_COLUMNS
    elif index < 3 * number:
        columns = CONFINE_COLUMNS
    else:
        return None
    return column_hover(columns, split_row(doc.lines[line], comment), column)
