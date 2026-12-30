"""Run with: python3 -m unittest discover tests"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.check_input import InputChecker
from conquest_lsp.globals import ERROR
from conquest_lsp.parser import parse_input
from conquest_lsp.tags import TagDatabase

DB = TagDatabase()
COORDS = "10 0 0\n0 10 0\n0 0 10\n1\n0 0 0 1 T T T\n"
BASE = """
IO.Coordinates c.dat
General.NumberOfSpecies 1
%block ChemicalSpeciesLabel
1 28.09 Si
%endblock
%block Si
Atom.NumberOfSupports 4
%endblock
"""
LOAD_DM = "General.LoadDM T"
MULTISITE = "Basis.MultisiteSF T\nBasis.LoadCoeffs T"


class SavedMatrices(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def info(self, total, index=0):
        text = f" F T  = flag_velocity, flag_MDstep\n 8 {total}  # of atoms, # of process\n"
        (self.folder / f"InfoGlobal.i{index:02}").write_text(text)

    def matrix(self, stub, numbers, index=0):
        for number in numbers:
            (self.folder / f"{stub}matrix2.i{index:02}.p{number:06}").touch()

    def check(self, settings, folder=True):
        found = InputChecker(
            parse_input(settings + BASE),
            DB,
            self.folder if folder else None,
            lambda p: COORDS,
        ).run()
        return [d for d in found if d.code in ("restart-file", "multisite")]

    def assertFound(self, settings, *messages):
        found = self.check(settings)
        self.assertEqual(len(found), len(messages), found)
        for problem, message in zip(found, messages):
            self.assertIn(message, problem.message)
            self.assertEqual(problem.severity, ERROR)

    def test_density_matrix(self):
        self.assertFound(
            LOAD_DM, "InfoGlobal.i00 not found", "no Kmatrix2.i00.pNNNNNN files"
        )
        self.info(2)
        self.matrix("K", [0, 1])
        self.assertFound(LOAD_DM)
        self.assertFound("General.LoadDM")  # a bare tag means T
        self.assertFound(
            LOAD_DM + "\nDM.SolutionMethod ordern", "no Lmatrix2.i00.pNNNNNN files"
        )
        self.matrix("L", [0, 1])
        self.assertFound(LOAD_DM + "\nDM.SolutionMethod ordern")

    def test_not_loading(self):
        for text in ("", "General.LoadDM F", "Basis.LoadCoeffs T"):
            self.assertFound(text)
        self.assertEqual(self.check(LOAD_DM, folder=False), [])

    def test_coefficients(self):
        self.info(1)
        self.assertFound(MULTISITE, "no SFcoeffmatrix2.i00.pNNNNNN files")
        self.matrix("SFcoeff", [0])
        self.assertFound(MULTISITE)
        self.assertFound(MULTISITE + "\nGeneral.LoadDM T", "no Kmatrix2")

    def test_blips_read_other_files(self):
        self.assertFound("Basis.BasisSet blips\nBasis.LoadCoeffs T")
        self.assertFound("Basis.BasisSet blips\n" + MULTISITE)

    def test_number_of_files(self):
        self.info(4)
        self.matrix("K", [0, 1, 3])
        part = "is for 4 processes, but 1 file missing from Kmatrix2.i00.pNNNNNN"
        self.assertFound(LOAD_DM, part + ", starting with number 2")
        self.matrix("K", [2, 4, 5])  # more, from an earlier run, do no harm
        self.assertFound(LOAD_DM)

    def test_number_from_one(self):
        self.info(2)
        self.matrix("K", [1, 2])
        self.assertFound(LOAD_DM, "starting with number 0")
        self.assertFound(LOAD_DM + "\nIO.MatrixFile.RankFromZero F")

    def test_index(self):
        self.info(1)
        self.matrix("K", [0])
        text = LOAD_DM + "\nIO.MatrixFile.FileIndex 99"
        self.assertFound(text, "InfoGlobal.i99 not found", "no Kmatrix2.i99")
        self.info(1, index=99)
        self.matrix("K", [0], index=99)
        self.assertFound(text)

    def test_unreadable_info(self):
        self.matrix("K", [0])
        for text in ("", "F T\n", "F T\n8\n", "F T\n8 x\n"):
            (self.folder / "InfoGlobal.i00").write_text(text)
            self.assertFound(LOAD_DM, "on line 2")

    def test_restart(self):
        restart = "AtomMove.RestartRun T"
        self.assertFound(restart, "InfoGlobal.i00 not found", "no Kmatrix2")
        self.assertEqual(self.check(restart)[0].line, 0)
        self.assertFound(restart + "\nGeneral.LoadDM F")
        self.info(1)
        self.assertFound(
            restart + "\nBasis.MultisiteSF T", "no Kmatrix2", "no SFcoeffmatrix2"
        )

    def test_density_matrix_needs_the_coefficients(self):
        self.info(1)
        self.matrix("K", [0])
        for text in ("", "\nBasis.LoadCoeffs F"):
            self.assertFound(
                LOAD_DM + "\nBasis.MultisiteSF T" + text, "needs Basis.LoadCoeffs T too"
            )


if __name__ == "__main__":
    unittest.main()
