"""Run with: python3 -m unittest discover tests"""

import sys
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.check_input import InputChecker
from conquest_lsp.globals import ERROR, WARNING
from conquest_lsp.parser import parse_input
from conquest_lsp.read_ion import Ion, IonCache, Orbital
from conquest_lsp.tags import TagDatabase

DB = TagDatabase()
COORDS = "10 0 0\n0 10 0\n0 0 10\n1\n0 0 0 1 T T T\n"


def ion(*orbitals):
    """An ion file, with orbitals given as (n, l, zeta, population)."""
    return Ion(
        "X", 4.0, 1.0, tuple(Orbital(n, l, z, False, p) for n, l, z, p in orbitals)
    )


# Double zeta with polarisation: SZ is 4, SZP is 9, and there are 13 PAOs
SI = ion((3, 0, 1, 2.0), (3, 0, 2, 0.0), (3, 1, 1, 2.0), (3, 1, 2, 0.0), (3, 2, 1, 0.0))
# Single zeta: SZ, SZP and the number of PAOs are all 1
H = ion((1, 0, 1, 1.0))


class Loaded(IonCache):
    """Stands in for ion files on disk."""

    def __init__(self, ions):
        super().__init__()
        self.loaded = ions

    def load(self, folder, names):
        return self.loaded


class Case(unittest.TestCase):
    ions: ClassVar[dict[int, Ion]] = {1: SI}

    def check(self, block, settings="", labels="1 28.09 Si\n", total=1, ions=None):
        text = (
            f"Basis.MultisiteSF T\n{settings}\nIO.Coordinates c.dat\n"
            + f"General.NumberOfSpecies {total}\n"
            + f"%block ChemicalSpeciesLabel\n{labels}%endblock\n{block}"
        )
        found = InputChecker(
            parse_input(text),
            DB,
            ROOT,
            lambda p: COORDS,
            Loaded(self.ions if ions is None else ions),
        ).run()
        return [d for d in found if d.code not in ("ion-file", "restart-file")]

    def supports(self, number, settings="", **kwargs):
        text = f"%block Si\nAtom.NumberOfSupports {number}\n%endblock\n"
        return self.check(text, settings, **kwargs)

    def assertFound(self, found, *messages):
        self.assertEqual(len(found), len(messages), found)
        for problem, message in zip(found, messages):
            self.assertIn(message, problem.message)


class Sizes(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual((SI.sz, SI.szp, SI.npao), (4, 9, 13))
        self.assertEqual((H.sz, H.szp, H.npao), (1, 1, 1))

    def test_semicore_shells_count(self):
        # 5s and 6s are separate shells, each with a single zeta
        barium = ion((5, 0, 1, 2.0), (6, 0, 1, 2.0), (6, 0, 2, 0.0), (5, 1, 1, 6.0))
        self.assertEqual((barium.sz, barium.szp, barium.npao), (5, 5, 6))


class Supports(Case):
    def test_minimal(self):
        self.assertFound(self.supports(4))
        self.assertFound(self.supports(9), "needs 4 support functions (SZ size), not 9")
        self.assertEqual(self.supports(9)[0].severity, ERROR)

    def test_nonminimal(self):
        settings = "Multisite.nonminimal T"
        self.assertFound(self.supports(4, settings))
        self.assertFound(self.supports(9, settings))
        self.assertFound(self.supports(6, settings), "4 (SZ size) or 9 (SZP size)")

    def test_other_sizes_need_coefficients(self):
        settings = "Multisite.nonminimal T\n"
        self.assertFound(self.supports(6, settings + "Basis.LoadCoeffs T"))
        self.assertFound(self.supports(6, settings + "AtomMove.RestartRun T"))
        off = "AtomMove.RestartRun T\nBasis.LoadCoeffs F\nGeneral.LoadDM F"
        self.assertFound(self.supports(6, settings + off), "not 6")
        # Trial vectors: the only complaint is that their block is missing
        found = self.supports(6, settings + "Multisite.LFD.ReadTVEC T")
        self.assertEqual([d.code for d in found], ["missing-block"])
        off = "Multisite.LFD.ReadTVEC T\nMultisite.LFD F"
        self.assertFound(self.supports(6, settings + off), "not 6")
        # and they do not remove the need for Multisite.nonminimal
        self.assertFound(self.supports(6, "Basis.LoadCoeffs T"), "nonminimal is T")

    def test_as_many_as_paos(self):
        self.assertFound(self.supports(13), "fewer support functions than PAOs")
        self.assertFound(self.supports(14), "has only 13 PAOs")

    def test_not_set(self):
        empty = "%block Si\nAtom.MultisiteRange 8.0\n%endblock\n"
        for ions in ({1: SI}, {}):  # certain even without the ion file
            found = self.check(empty, ions=ions)
            self.assertFound(found, "set Atom.NumberOfSupports for each species")
            self.assertEqual(found[0].line, 0)

    def test_unknown_ion_file(self):
        self.assertFound(self.supports(9, ions={}))

    def test_not_multisite(self):
        for value in ("0", "4", "9", "13"):
            text = f"Basis.MultisiteSF F\n%block Si\nAtom.NumberOfSupports {value}\n%endblock\n"
            found = InputChecker(
                parse_input(
                    text
                    + "IO.Coordinates c.dat\nGeneral.NumberOfSpecies 1\n"
                    + "%block ChemicalSpeciesLabel\n1 28.09 Si\n%endblock\n"
                ),
                DB,
                None,
                lambda p: COORDS,
            ).run()
            self.assertEqual(found, [])


class SeveralSpecies(Case):
    ions: ClassVar[dict[int, Ion]] = {1: SI, 2: H}
    labels = "1 28.09 Si\n2 1.01 H\n"

    def both(self, silicon, hydrogen):
        block = f"%block Si\n{silicon}\n%endblock\n%block H\n{hydrogen}\n%endblock\n"
        return self.check(block, labels=self.labels, total=2)

    def test_one_may_keep_all_its_paos(self):
        # For H, the default is already the right size
        self.assertFound(self.both("Atom.NumberOfSupports 4", ""))
        self.assertFound(
            self.both("", "Atom.NumberOfSupports 1"), "fewer support functions"
        )

    def test_not_set_for_one(self):
        block = "%block Si\nAtom.NumberOfSupports 4\n%endblock\n%block O\n%endblock\n"
        found = self.check(
            block, labels="1 28.09 Si\n2 16.0 O\n", total=2, ions={1: SI, 2: SI}
        )
        self.assertFound(found, "Atom.NumberOfSupports is not set. O needs 4")
        self.assertEqual(found[0].line, 11)  # %block O

    def test_every_species_needs_a_block(self):
        block = "%block Si\nAtom.NumberOfSupports 4\n%endblock\n"
        found = self.check(block, labels=self.labels, total=2)
        self.assertFound(found, "add %block H")


class Ranges(Case):
    def test_ranges(self):
        for inner, outer, bad in (
            ("8.0", "8.0", False),
            ("8.0", "10", False),
            ("0.1", "8.0", False),
            ("8.0", "7.9", True),
            ("8.0d0", "5", True),
            ("8.0", "x", False),  # reported as a wrong type
            ("8.0", None, False),
            (None, "8.0", False),
        ):
            with self.subTest(inner=inner, outer=outer):
                text = "%block Si\nAtom.NumberOfSupports 4\n"
                text += f"Atom.MultisiteRange {inner}\n" if inner else ""
                text += f"Atom.LFDRange {outer}\n" if outer else ""
                found = self.check(text + "%endblock\n")
                found = [d.severity for d in found if d.code == "multisite"]
                self.assertEqual(found, [WARNING] if bad else [])


if __name__ == "__main__":
    unittest.main()
