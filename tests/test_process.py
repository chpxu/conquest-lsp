"""Run with: python3 -m unittest discover tests"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.char import path_to_uri
from conquest_lsp.check_process import ProcessChecker
from conquest_lsp.globals import ERROR, WARNING
from conquest_lsp.parser import parse_input
from conquest_lsp.server import Workspace
from conquest_lsp.tags import TagDatabase

DB = TagDatabase()
BASE = """
IO.Coordinates c.dat
General.NumberOfSpecies 1
%block ChemicalSpeciesLabel
1 55.8 Fe
%endblock
"""
COORDS = "10 0 0\n0 10 0\n0 0 10\n1\n0 0 0 1 T T T\n"
SPIN = "\nSpin.SpinPolarised T"


def read(path):
    return path.read_text() if path.is_file() else None


class ProcessCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.write("c.dat", COORDS)
        self.write("Fe.ion")

    def write(self, name, text=""):
        (self.folder / name).write_text(text)

    def remove(self, name):
        (self.folder / name).unlink()

    def blocks(self, total, name="hilbert_make_blk.dat"):
        self.write(
            name, f"       2       2       2\n{total:8}\n       1       1       1\n"
        )

    def outputs(self, pattern, total):
        """Write one file for each process, such as chden.{:03} or Process{:07}WF.dat."""
        for number in range(1, total + 1):
            self.write(pattern.format(number))

    def check(self, text, folder=True):
        found = ProcessChecker(
            parse_input(text + BASE), DB, self.folder if folder else None, read
        ).run()
        return sorted(found, key=lambda d: d.line)

    def messages(self, text):
        """Messages without the leading `Process.Job x: `, which must be warnings."""
        found = self.check(text)
        for problem in found:
            self.assertEqual((problem.line, problem.severity), (0, WARNING))
        return [problem.message.split(": ", 1)[1] for problem in found]

    def assertMessages(self, text, *expected):
        found = self.messages(text)
        self.assertEqual(len(found), len(expected), found)
        for message, part in zip(found, expected):
            self.assertIn(part, message)


class Charge(ProcessCase):
    def test_present(self):
        self.blocks(2)
        self.outputs("chden.{:03}", 2)
        for job in ("chg", "cha", "den", "CHG", "charge"):
            with self.subTest(job):
                self.assertMessages(f"Process.Job {job}")

    def test_absent(self):
        self.blocks(2)
        self.assertMessages("Process.Job chg", "no chden.NNN files")

    def test_cube_files_do_not_count(self):
        self.blocks(1)
        for name in ("chden.cube", "chden.01", "chden.001.cube", "xchden.001"):
            self.write(name)
        self.assertMessages("Process.Job chg", "no chden.NNN files")

    def test_spin(self):
        self.blocks(2)
        self.outputs("chden.{:03}", 2)  # the total, which the tool does not read
        self.assertMessages(
            "Process.Job chg" + SPIN, "no chden_up.NNN, chden_dn.NNN files"
        )
        self.outputs("chden_up.{:03}", 2)
        self.assertMessages("Process.Job chg" + SPIN, "no chden_dn.NNN files")
        self.write("chden_dn.001")
        self.assertMessages("Process.Job chg" + SPIN, "2 chden_up.NNN, 1 chden_dn.NNN")
        self.write("chden_dn.002")
        self.assertMessages("Process.Job chg" + SPIN)

    def test_stub(self):
        self.blocks(1)
        self.write("chden.001")
        text = "Process.Job chg\nProcess.ChargeStub rho+1"
        self.assertMessages(text, "no rho+1.NNN files")
        self.write("rho+1.001")
        self.assertMessages(text)
        (self.folder / "old").mkdir()
        text = "Process.Job chg\nProcess.ChargeStub old/chden"
        self.assertMessages(text, "no old/chden.NNN files")
        self.write("old/chden.001")
        self.assertMessages(text)

    def test_over_999_processes(self):
        self.blocks(1000)
        self.outputs("chden.{:04}", 1000)
        self.assertMessages("Process.Job chg")


class Blocks(ProcessCase):
    def test_file(self):
        self.write("chden.001")
        self.assertMessages("Process.Job chg", "hilbert_make_blk.dat not found")
        raster = "Process.Job chg\nGeneral.BlockAssign Raster"
        self.blocks(1)
        self.assertMessages("Process.Job chg")
        self.assertMessages(raster, "raster_make_blk.dat not found")
        self.blocks(1, "raster_make_blk.dat")
        self.assertMessages(raster)

    def test_unreadable(self):
        self.write("chden.001")
        for text in ("", "2 2 2\n", "2 2 2\nx\n", "2 2 2\n0\n"):
            with self.subTest(text):
                self.write("hilbert_make_blk.dat", text)
                self.assertMessages("Process.Job chg", "on line 2")

    def test_same_number_missing_from_each(self):
        self.blocks(4)
        self.outputs("chden_up.{:03}", 3)
        self.outputs("chden_dn.{:03}", 3)
        part = "for 4 processes, but 1 file missing from {}.NNN, starting with number 4"
        self.assertMessages(
            "Process.Job chg" + SPIN, part.format("chden_up"), part.format("chden_dn")
        )

    def test_too_many(self):
        self.blocks(1)
        self.outputs("chden.{:03}", 3)
        self.assertMessages("Process.Job chg", "there are 3 chden.NNN files")

    def test_very_large_number(self):
        self.blocks(1)
        self.write("chden.001")
        self.write("chden.999999999999")
        self.assertMessages("Process.Job chg", "there are 2 chden.NNN files")
        self.remove("hilbert_make_blk.dat")
        self.assertMessages("Process.Job chg", "not found", "starting with number 2")

    def test_gap_without_a_block_file(self):
        self.write("chden.001")
        self.write("chden.003")
        self.assertMessages(
            "Process.Job chg",
            "hilbert_make_blk.dat not found",
            "1 file missing from chden.NNN, starting with number 2",
        )


class Coefficients(ProcessCase):
    def test_bands(self):
        self.blocks(2)
        for job in ("ban", "ter", "th"):
            with self.subTest(job):
                self.assertMessages(
                    f"Process.Job {job}",
                    "eigenvalues.dat not found",
                    "no ProcessNNNNNNNWF.dat files",
                )
        self.write("eigenvalues.dat")
        self.outputs("ProcessSij{:07}WF.dat", 2)  # not a substitute
        self.assertMessages("Process.Job ban", "no ProcessNNNNNNNWF.dat files")
        self.outputs("Process{:07}WF.dat", 2)
        self.assertMessages("Process.Job ban")
        self.assertMessages(
            "Process.Job ban" + SPIN,
            "no ProcessNNNNNNNWF1.dat, ProcessNNNNNNNWF2.dat files",
        )

    def test_spin(self):
        self.blocks(3)
        self.write("eigenvalues.dat")
        self.outputs("Process{:07}WF1.dat", 3)
        self.outputs("Process{:07}WF2.dat", 2)
        self.assertMessages(
            "Process.Job ban" + SPIN, "3 ProcessNNNNNNNWF1.dat, 2 ProcessNNNNNNNWF2.dat"
        )
        self.outputs("Process{:07}WF2.dat", 3)
        self.assertMessages("Process.Job ban" + SPIN)

    def test_pdos(self):
        self.blocks(2)
        self.write("eigenvalues.dat")
        self.outputs("Process{:07}WF.dat", 2)
        for job in ("pdos", "pro"):
            self.assertMessages(
                f"Process.Job {job}", "no ProcessSijNNNNNNNWF.dat files"
            )
        self.write("ProcessSij0000001WF.dat")
        self.assertMessages(
            "Process.Job pdos", "2 ProcessNNNNNNNWF.dat, 1 ProcessSijNNNNNNNWF.dat"
        )
        self.write("ProcessSij0000002WF.dat")
        self.assertMessages("Process.Job pdos")
        self.remove("eigenvalues.dat")
        self.assertMessages("Process.Job pdos", "eigenvalues.dat not found")

    def test_pdos_with_spin(self):
        self.blocks(2)
        self.write("eigenvalues.dat")
        for stub in ("Process", "ProcessSij"):
            for spin in (1, 2):
                self.outputs(stub + "{:07}WF" + f"{spin}.dat", 2)
        self.assertMessages("Process.Job pdos" + SPIN)
        self.remove("ProcessSij0000002WF2.dat")
        self.assertMessages("Process.Job pdos" + SPIN, "1 ProcessSijNNNNNNNWF2.dat")


class Jobs(ProcessCase):
    def test_only_eigenvalues(self):
        for job in ("dos", "bst", "str"):
            with self.subTest(job):
                self.assertMessages(f"Process.Job {job}", "eigenvalues.dat not found")
        self.write("eigenvalues.dat")
        self.assertMessages("Process.Job dos")

    def test_nothing_to_check(self):
        for text in ("", "Process.Job coo", "Process.Job pos", "Process.Job stm"):
            self.assertEqual(self.check(text), [])
        self.assertEqual(self.check("Process.Job ban", folder=False), [])
        self.assertEqual([d.code for d in self.check("Process.Job x")], ["option"])
        self.assertEqual([d.code for d in self.check("Process.Job")], ["missing-value"])

    def test_coordinates(self):
        def found(text):
            return [(d.line, d.severity, d.code) for d in self.check(text)]

        text = "Process.Coordinates out.dat"
        self.assertEqual(found(text), [(0, WARNING, "coordinates")])
        self.write("out.dat", COORDS)
        self.assertEqual(found(text), [])
        self.write("out.dat", COORDS.replace("0 0 0 1", "0 0 0 2"))
        self.assertEqual(found(text), [(0, ERROR, "coordinates")])
        # CONQUEST itself still needs this one
        self.write("out.dat", COORDS)
        self.remove("c.dat")
        self.assertEqual(found(text), [(1, ERROR, "coordinates")])

    def test_server(self):
        workspace = Workspace(DB)
        uri = path_to_uri(self.folder / "Conquest_input")
        workspace.open = {uri: ("conquest", "Process.Job dos" + BASE)}
        self.assertEqual([d.code for d in workspace.diagnose(uri)], ["process-file"])


if __name__ == "__main__":
    unittest.main()
