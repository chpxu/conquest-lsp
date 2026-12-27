"""Checks for the coordinate file, following read_atomic_positions"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .globals import Diagnostic, ERROR, WARNING, TOLERANCE, LOGICAL
from .diagnostics import check_columns, count
from .parser import split_lines, split_row, to_integer, to_real

AXES = "xyz"
VECTOR = [{"name": n, "type": "real"} for n in AXES]
ATOM = [
    {"name": "x", "type": "real", "doc": "position along x"},
    {"name": "y", "type": "real", "doc": "position along y"},
    {"name": "z", "type": "real", "doc": "position along z"},
    {
        "name": "species",
        "type": "integer",
        "doc": "species index from `ChemicalSpeciesLabel`",
    },
    {"name": "MoveX", "type": "logical", "doc": "T if the atom may move along x"},
    {"name": "MoveY", "type": "logical", "doc": "T if the atom may move along y"},
    {"name": "MoveZ", "type": "logical", "doc": "T if the atom may move along z"},
]


@dataclass(frozen=True)
class CoordContext:
    species: int | None = None
    labels: tuple[str, ...] = ()
    fractional: bool = True
    unit: str = "Bohr"


def data_lines(text: str) -> list[tuple[int, str]]:
    return [(i, line) for i, line in enumerate(split_lines(text)) if line.strip()]


@lru_cache(maxsize=4)
def check_coords(text: str, context: CoordContext) -> tuple[Diagnostic, ...]:
    return tuple(find_problems(text, context))


def find_problems(text: str, context: CoordContext) -> list[Diagnostic]:
    lines = data_lines(text)
    found: list[Diagnostic] = []
    if len(lines) < 4:
        last = lines[-1][0] if lines else 0
        return [
            Diagnostic(
                last,
                0,
                1,
                ERROR,
                "Coordinate file is incomplete: expected three lattice vectors, then the number of atoms",
                "incomplete",
            )
        ]

    for axis in range(3):
        number, line = lines[axis]
        row = split_row(line)
        bad = check_columns(number, row[:3], VECTOR, f"Lattice vector {axis + 1}")
        found += bad
        if bad:
            continue
        values = [to_real(t.text) or 0.0 for t in row[:3]]
        if values[axis] <= 0:
            found.append(
                Diagnostic(
                    number,
                    row[axis].start,
                    row[axis].end,
                    ERROR,
                    f"Lattice vector {axis + 1} must have a positive {AXES[axis]} component",
                    "lattice",
                )
            )
        if any(abs(v) > TOLERANCE for i, v in enumerate(values) if i != axis):
            found.append(
                Diagnostic(
                    number,
                    row[0].start,
                    row[2].end,
                    WARNING,
                    "CONQUEST only supports orthorhombic cells: off-diagonal components are ignored",
                    "lattice",
                )
            )

    number, line = lines[3]
    head = split_row(line)[0]
    atoms = to_integer(head.text)
    if atoms is None or atoms < 1:
        found.append(
            Diagnostic(
                number,
                head.start,
                head.end,
                ERROR,
                f"Expected the number of atoms (a positive integer), found '{head.text}'",
                "count",
            )
        )
        return found
    body = lines[4:]
    if len(body) < atoms:
        found.append(
            Diagnostic(
                number,
                head.start,
                head.end,
                ERROR,
                f"Number of atoms is {atoms}, but only {count(len(body), 'atom line')} "
                + f"{'follows' if len(body) == 1 else 'follow'}",
                "count",
            )
        )
    elif len(body) > atoms:
        extra, text_line = body[atoms]
        found.append(
            Diagnostic(
                extra,
                0,
                len(text_line),
                WARNING,
                f"Number of atoms is {atoms}, so this line and any after it "
                + f"({count(len(body) - atoms, 'line')}) are ignored",
                "count",
            )
        )

    suspicious: list[tuple[int, int, int]] = []
    for number, line in body[:atoms]:
        row = split_row(line)[:7]  # anything further is ignored by CONQUEST
        found += check_columns(number, row, ATOM, "Atom")
        for token, column in zip(row[4:], ATOM[4:]):
            if not LOGICAL.fullmatch(token.text):
                found.append(
                    Diagnostic(
                        number,
                        token.start,
                        token.end,
                        ERROR,
                        f"Atom: {column['name']} must be T or F, not '{token.text}'",
                        "type",
                    )
                )
        if len(row) > 3:
            species = to_integer(row[3].text)
            if (
                species is not None
                and context.species is not None
                and not 1 <= species <= context.species
            ):
                found.append(
                    Diagnostic(
                        number,
                        row[3].start,
                        row[3].end,
                        ERROR,
                        f"Species {species} is not defined: Conquest_input has "
                        + f"General.NumberOfSpecies {context.species}",
                        "species",
                    )
                )
        position = [to_real(t.text) for t in row[:3]]
        if len(position) == 3 and None not in position:
            if context.fractional and all(abs(v) > 2 for v in position):
                suspicious.append((number, row[0].start, row[2].end))
            elif not context.fractional and all(abs(v) < 1 for v in position):
                suspicious.append((number, row[0].start, row[2].end))

    if len(suspicious) > 2:
        if context.fractional:
            message = (
                f"{len(suspicious)} atoms have positions well above 1, but fractional coordinates are expected; "
                "set IO.FractionalAtomicCoords F for Cartesian positions"
            )
        else:
            message = (
                f"{len(suspicious)} atoms have positions below 1, but Cartesian coordinates are expected "
                "(IO.FractionalAtomicCoords F)"
            )
        found.append(Diagnostic(*suspicious[0], WARNING, message, "units"))
    return found
