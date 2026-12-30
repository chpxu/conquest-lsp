"""The parts of an ion file that are useful for checks, and a cache of them."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path


@dataclass(frozen=True)
class Orbital:
    """One radial function, which gives 2l + 1 PAOs."""

    n: int
    l: int
    zeta: int
    polarised: bool
    population: float


@dataclass(frozen=True)
class Ion:
    symbol: str
    valence: float
    mass: float
    orbitals: tuple[Orbital, ...]

    @property
    def npao(self) -> int:
        return sum(2 * orbital.l + 1 for orbital in self.orbitals)

    @property
    def sz(self) -> int:
        shells = {(o.n, o.l) for o in self.orbitals if o.population > 0}
        return sum(2 * l + 1 for _, l in shells)

    @property
    def szp(self) -> int:
        shells = {(o.n, o.l) for o in self.orbitals}
        return sum(2 * l + 1 for _, l in shells)

    @classmethod
    def parse(cls, lines: Iterator[str]) -> Ion:
        """Read as far as the last PAO. Raises ValueError if the format is wrong."""

        def values() -> list[str]:
            return next(lines).split("#")[0].split()

        try:
            first = next(lines)
            if first.strip() == "<preamble>":
                while next(lines).strip() != "</preamble>":
                    pass
                first = next(lines)
            symbol = first.split()[0]
            _ = next(lines), next(lines)  # label, atomic number
            valence, mass = float(values()[0]), float(values()[0])
            _ = next(lines)  # self energy
            number = int(values()[1])
            _ = next(lines), next(lines)  # projectors, and the heading "# PAOs"
            orbitals: list[Orbital] = []
            for _ in range(number):
                l, n, zeta, polarised, population = values()[:5]
                orbitals.append(
                    Orbital(
                        int(n), int(l), int(zeta), polarised != "0", float(population)
                    )
                )
                points = int(values()[0])
                if sum(1 for _ in islice(lines, points)) < points:
                    raise ValueError("the file ends inside a PAO")
        except (IndexError, StopIteration) as error:
            raise ValueError("this is not an ion file") from error
        return cls(symbol, valence, mass, tuple(orbitals))


class IonCache:
    """The ion files of one Conquest_input.

    They are read again only when ChemicalSpeciesLabel names different ones, so
    that editing the rest of the file does not wait for them.
    """

    def __init__(self) -> None:
        self.key: tuple[Path, dict[int, str]] | None = None
        self.ions: dict[int, Ion | None] = {}

    def load(self, folder: Path, names: dict[int, str]) -> dict[int, Ion]:
        """The ion file of each species, without those that cannot be read."""
        if self.key != (folder, names):
            self.key = (folder, dict(names))
            self.ions = {}
        for species, name in names.items():
            if species in self.ions:
                continue
            try:
                with (folder / name).open(encoding="utf-8", errors="replace") as file:
                    self.ions[species] = Ion.parse(file)
            except ValueError:
                self.ions[species] = None
            except OSError:
                pass  # not there yet: try again next time
        return {species: ion for species, ion in self.ions.items() if ion}
