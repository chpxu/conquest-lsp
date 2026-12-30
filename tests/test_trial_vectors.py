"""Run with: python3 -m unittest discover tests"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.char import path_to_uri
from conquest_lsp.check_input import InputChecker
from conquest_lsp.globals import ERROR, WARNING
from conquest_lsp.parser import parse_input
from conquest_lsp.read_ion import Ion, IonCache
from conquest_lsp.server import Workspace
from conquest_lsp.tags import TagDatabase

DB = TagDatabase()
FE = ROOT / "tests/fixtures/good/Fe.ion"
FE_PAOS = 19  # 3s 3p 3d 3d 4s 4s 4p
COORDS = "10 0 0\n0 10 0\n0 0 10\n1\n0 0 0 1 T T T\n"
BASE = """Basis.MultisiteSF T
Multisite.LFD.ReadTVEC T
IO.Coordinates c.dat
General.NumberOfSpecies 2
%block ChemicalSpeciesLabel
1 28.09 Si
2 1.01 H
%endblock
%block Si
Atom.NumberOfSupports 4
%endblock
%block H
Atom.NumberOfSupports 1
%endblock
"""
FIRST = BASE.count("\n") + 1  # the line of %block LFDTrialVector, from 1


def ion_text(symbol, orbitals, preamble=True):
    """A small ion file, with orbitals given as (l, n, zeta, polarised)."""
    text = "<preamble>\nx\n</preamble>\n" if preamble else ""
    text += f"{symbol}  # Element symbol\n{symbol}  # Label\n 14  # Atomic number\n"
    text += "  4.0  # Valence charge\n  28.09  # Mass\n  0.0  # Self energy\n"
    text += f"  1  {len(orbitals)}  # Lmax for basis, no of orbitals\n"
    text += "  1  2  # Lmax for projectors, no of proj\n# PAOs:___\n"
    for l, n, zeta, polarised in orbitals:
        text += f"  {l}  {n}  {zeta}  {polarised}  2.0  #orbital l, n, z\n"
        text += "  3  0.5  1.0\n  0.0  0.1\n  0.5  0.2\n  1.0  0.0\n"
    return text + "# KBs:___\n"


SI = ion_text("Si", [(0, 3, 1, 0), (0, 3, 2, 0), (1, 3, 1, 0), (1, 3, 2, 0)])  # 8 PAOs
H = ion_text("H", [(0, 1, 1, 0), (0, 1, 2, 0)])  # 2 PAOs


def row(species, sf, npao, have=None):
    return f"{species} {sf} {npao} " + " ".join(
        ["0.0"] * (npao if have is None else have)
    )


GOOD = [row(1, sf, 8) for sf in range(1, 5)] + [row(2, 1, 2)]


def with_rows(rows, base=BASE):
    return base + "\n".join(["%block LFDTrialVector", *rows, "%endblock"]) + "\n"


def check(text, folder=None, cache=None):
    found = InputChecker(parse_input(text), DB, folder, lambda p: COORDS, cache).run()
    return sorted(found, key=lambda d: d.line)


class Temporary(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        (self.folder / "Si.ion").write_text(SI)
        (self.folder / "H.ion").write_text(H)
        (self.folder / "c.dat").write_text(COORDS)


class ReadIon(unittest.TestCase):
    def parse(self, text):
        return Ion.parse(iter(text.splitlines(keepends=True)))

    def test_real_file(self):
        with FE.open() as file:
            ion = Ion.parse(file)
        self.assertEqual((ion.symbol, ion.valence, ion.npao), ("Fe", 16.0, FE_PAOS))
        self.assertAlmostEqual(ion.mass, 55.85, 1)

    def test_contents(self):
        for preamble in (True, False):
            ion = self.parse(ion_text("Si", [(0, 3, 1, 0), (2, 4, 1, 1)], preamble))
            self.assertEqual((ion.valence, ion.mass, ion.npao), (4.0, 28.09, 6))
            last = ion.orbitals[-1]
            self.assertEqual((last.n, last.l, last.zeta), (4, 2, 1))
            self.assertTrue(last.polarised)
            self.assertFalse(ion.orbitals[0].polarised)

    def test_bad_files(self):
        cut = SI[: SI.rindex("  0.5  0.2")]
        for text in ("", "<preamble>\n", "Si\n", "a\n" * 20, cut):
            with self.subTest(text[:12]), self.assertRaises(ValueError):
                self.parse(text)


class Cache(Temporary):
    def setUp(self):
        super().setUp()
        self.cache = IonCache()
        patch = mock.patch.object(Ion, "parse", side_effect=Ion.parse)
        self.parse = patch.start()
        self.addCleanup(patch.stop)

    def reads(self, text):
        """How many ion files are read when the text is checked."""
        self.parse.reset_mock()
        check(text, self.folder, self.cache)
        return self.parse.call_count

    def test_read_only_when_the_labels_change(self):
        self.assertEqual(self.reads(BASE), 2)
        self.assertEqual(self.reads(BASE), 0)
        self.assertEqual(self.reads(with_rows(GOOD)), 0)
        self.assertEqual(self.reads(BASE.replace("28.09", "28.1")), 0)
        (self.folder / "O.ion").write_text(H)
        self.assertEqual(self.reads(BASE.replace("1.01 H", "16.0 O")), 2)
        self.assertEqual(self.reads(BASE), 2)

    def test_not_read_while_the_labels_are_wrong(self):
        for old, new in (
            ("2 1.01 H\n", ""),
            ("2 1.01 H\n", "2 1.01\n"),
            ("2 1.01 H\n", "1 1.01 H\n"),
            ("2 1.01 H\n", "3 1.01 H\n"),
        ):
            self.assertEqual(self.reads(BASE.replace(old, new)), 0)
        self.assertEqual(self.reads(BASE), 2)
        # The cache survives a mistake that is put right
        self.assertEqual(self.reads(BASE.replace("2 1.01 H\n", "2 1.01\n")), 0)
        self.assertEqual(self.reads(BASE), 0)

    def test_missing_and_bad_files(self):
        (self.folder / "H.ion").unlink()
        self.assertEqual(self.reads(BASE), 1)
        (self.folder / "H.ion").write_text(H)  # found as soon as it is there
        self.assertEqual(self.reads(BASE), 1)
        self.assertEqual(self.reads(BASE), 0)
        (self.folder / "O.ion").write_text("not an ion file\n")
        text = BASE.replace("1.01 H", "16.0 O")
        self.assertEqual(self.reads(text), 2)
        self.assertEqual(self.reads(text), 0)

    def test_fourth_column(self):
        os.rename(self.folder / "Si.ion", self.folder / "Si_DZP.ion")
        text = "General.PAOFromFiles T\n" + BASE.replace(" Si\n2", " Si Si_DZP.ion\n2")
        text = text.replace("1.01 H\n", "1.01 H H.ion\n")
        self.assertEqual(self.reads(text), 2)
        self.assertEqual(self.cache.ions[1].npao, 8)

    def test_server_keeps_one_for_each_document(self):
        workspace = Workspace(DB)
        uri = path_to_uri(self.folder / "Conquest_input")
        self.parse.reset_mock()
        for text in (BASE, with_rows(GOOD), with_rows(GOOD[1:])):
            workspace.open[uri] = ("conquest", text)
            workspace.diagnose(uri)
        self.assertEqual(self.parse.call_count, 2)


class TrialVectors(Temporary):
    """Lines are counted from the first line of the block's contents, from 1."""

    def found(self, rows, base=BASE, ions=False):
        problems = check(with_rows(rows, base), self.folder if ions else None)
        first = base.count("\n") + 1
        return [(d.line + 1 - first, d.severity) for d in problems]

    def test_good(self):
        self.assertEqual(self.found(GOOD), [])
        self.assertEqual(self.found(GOOD, ions=True), [])

    def test_coefficients(self):
        for ions in (True, False):
            for have, severity in ((7, ERROR), (1, ERROR), (0, ERROR), (9, WARNING)):
                with self.subTest(have=have, ions=ions):
                    rows = [GOOD[0], row(1, 2, 8, have), *GOOD[2:]]
                    self.assertEqual(self.found(rows, ions=ions), [(2, severity)])

    def test_npao_against_the_ion_file(self):
        rows = [row(1, sf, 7) for sf in range(1, 5)] + [GOOD[4]]
        self.assertEqual(self.found(rows), [])
        found = check(with_rows(rows), self.folder)
        self.assertEqual({d.line + 1 - FIRST for d in found}, {1, 2, 3, 4})
        self.assertIn("npao should be 8", found[0].message)
        # Only npao is wrong here: the coefficients match the ion file
        rows = [row(1, 1, 7, 8), *GOOD[1:]]
        self.assertEqual(self.found(rows, ions=True), [(1, ERROR)])

    def test_npao_without_the_ion_file(self):
        rows = [*GOOD[:2], row(1, 3, 7), *GOOD[3:]]
        self.assertEqual(self.found(rows), [(3, ERROR)])
        self.assertEqual(self.found([row(1, 1, 0, 1), *GOOD[1:]])[0], (1, ERROR))

    def test_order(self):
        for rows, line in (
            ([GOOD[1], GOOD[0], *GOOD[2:]], 1),
            ([*GOOD[:2], *GOOD[3:]], 3),  # sf 3 is missing
            ([*GOOD[:3], GOOD[4]], 4),  # sf 4 is missing
            ([*GOOD[:4], row(1, 5, 8), GOOD[4]], 5),  # one too many
            ([GOOD[4], *GOOD[:4]], 1),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.found(rows), [(line, ERROR)])

    def test_number_of_lines(self):
        self.assertEqual(self.found(GOOD[:4]), [(0, ERROR)])
        self.assertEqual(self.found(GOOD[:2]), [(0, ERROR)])
        self.assertEqual(self.found([*GOOD, GOOD[4], GOOD[4]]), [(6, WARNING)])

    def test_unknown_number_of_supports(self):
        base = BASE.replace("Atom.NumberOfSupports 4\n", "")
        self.assertEqual(self.found(GOOD, base), [])
        self.assertEqual(self.found(GOOD[:2] + GOOD[4:], base), [])
        self.assertEqual(self.found(GOOD[:4], base), [(0, ERROR)])
        self.assertEqual(self.found(GOOD[1:], base), [(1, ERROR)])
        # The default is the number of PAOs, which the ion file gives
        found = check(with_rows(GOOD, base), self.folder)
        self.assertEqual([d.code for d in found], ["multisite", "trial-vector"])
        self.assertIn("species 1 has 8 support functions", found[1].message)

    def test_limits(self):
        base = BASE.replace("Atom.NumberOfSupports 4", "Atom.NumberOfSupports 26")
        rows = [row(1, sf, 30) for sf in range(1, 27)] + [GOOD[4]]
        found = check(with_rows(rows, base))
        self.assertEqual([(d.line, d.severity) for d in found], [(9, ERROR)])
        rows = [row(1, sf, 101) for sf in range(1, 5)] + [GOOD[4]]
        found = [d for d in check(with_rows(rows)) if d.code == "trial-vector"]
        self.assertEqual([d.line + 1 - FIRST for d in found], [1])
        self.assertIn("at most 100", found[0].message)

    def test_not_used(self):
        for old, new in (
            ("Multisite.LFD.ReadTVEC T", "Multisite.LFD.ReadTVEC F"),
            ("Multisite.LFD.ReadTVEC T\n", ""),
            ("Basis.MultisiteSF T", "Basis.MultisiteSF F"),
            ("Basis.MultisiteSF T\n", "Basis.MultisiteSF T\nMultisite.LFD F\n"),
        ):
            with self.subTest(new=new):
                base = BASE.replace(old, new)
                self.assertEqual(self.found(GOOD, base), [(0, WARNING)])
                self.assertEqual(check(base), [])  # and it is not required

    def test_required(self):
        self.assertEqual([d.code for d in check(BASE)], ["missing-block"])


if __name__ == "__main__":
    unittest.main()
