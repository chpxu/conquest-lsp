"""Run with: python3 -m unittest discover tests"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.char import *
from conquest_lsp.check_coords import CoordContext, check_coords
from conquest_lsp.check_input import InputChecker
from conquest_lsp.features import complete_input, describe, hover_coords, hover_input
from conquest_lsp.globals import *
from conquest_lsp.parser import parse_input, to_boolean, to_real, tokenize
from conquest_lsp.server import Workspace, from_utf16, to_utf16, uri_to_path
from conquest_lsp.tags import TagDatabase

DB = TagDatabase()
SPECIES = (
    "General.NumberOfSpecies 1\n%block ChemicalSpeciesLabel\n1 55.8 Fe\n%endblock\n"
)
CELL = "10 0 0\n0 10 0\n0 0 10\n"


def check(text, base=True):
    """Diagnostics as (line, code) pairs, with a valid base unless told otherwise."""
    body = text + "\nIO.Coordinates c.dat\n" + (SPECIES if base else "")
    found = InputChecker(
        parse_input(body),
        DB,
        ROOT / "tests/fixtures/good",
        lambda p: CELL + "1\n0 0 0 1 T T T\n",
    ).run()
    return [(d.line, d.code) for d in found]


class Parsing(unittest.TestCase):
    def test_tokens(self):
        tokens, comment = tokenize('IO.Title = "a ; b" c # d')
        self.assertEqual([t.text for t in tokens], ["IO.Title", "a ; b", "c"])
        self.assertEqual(comment, 21)
        for mark in "#!;":
            self.assertEqual(tokenize(f"a {mark} b")[1], 2)

    def test_values(self):
        for text, value in {
            "1": 1,
            "-2.0": -2,
            ".5": 0.5,
            "1e-6": 1e-6,
            "1.0D-6": 1e-6,
            "1.5-3": 1.5e-3,
            "2.": 2,
        }.items():
            self.assertEqual(to_real(text), value)
        for text in ("", "x", "1e", "1.2.3", "--1"):
            self.assertIsNone(to_real(text))
        self.assertTrue(all(to_boolean(v) for v in ("T", "true", ".TRUE.", "yes", "Y")))
        self.assertTrue(
            all(to_boolean(v) is False for v in ("F", "False", ".false.", "no", "n"))
        )

    def test_utf16(self):
        line = "# Å 😀 x"
        for index in range(len(line) + 1):
            self.assertEqual(from_utf16(line, to_utf16(line, index)), index)

    def test_uri(self):
        path = Path("/tmp/a b/Conquest_input")
        self.assertEqual(uri_to_path(path_to_uri(path)), path)


class Flags(unittest.TestCase):
    def test_names_are_strict_apart_from_case(self):
        self.assertEqual(check("mine.sctolerance 1e-6"), [])
        self.assertEqual(check("DM.L_range 16.0\nIO.iprint_sc 1\nDFT-D2_range 20"), [])
        for name in (
            "minESCTolerance",
            "minE_SCTolerance",
            "minE.SC.Tolerance",
            "minE.SC-Tolerance",
        ):
            self.assertEqual(check(f"{name} 1e-6"), [(0, "unknown-tag")], name)
        self.assertEqual(check("DM.Lrange 16.0"), [(0, "unknown-tag")])

    def test_types(self):
        self.assertEqual(check("Diag.MPMeshX 2.5"), [(0, "type")])
        self.assertEqual(check("Grid.GridCutoff fifty"), [(0, "type")])
        self.assertEqual(check("Grid.GridCutoff 4"), [])
        self.assertEqual(check("Diag.MPMesh 1"), [(0, "type")])
        self.assertEqual(check("Diag.MPMesh"), [])  # a bare boolean is true
        self.assertEqual(check("Grid.GridCutoff"), [(0, "missing-value")])
        self.assertEqual(check("Grid.GridCutoff 100 Ha"), [(0, "extra-value")])

    def test_options(self):
        self.assertEqual(check("AtomMove.TypeOfRun SQNM"), [])
        self.assertEqual(check("AtomMove.TypeOfRun relax"), [(0, "option")])
        self.assertEqual(
            check("DM.SolutionMethod diagonalisation"), []
        )  # only six characters are read
        self.assertEqual(check("MD.Ensemble NVT"), [(0, "option")])
        self.assertEqual(check("General.DistanceUnits Ang"), [])

    def test_first_occurrence_wins(self):
        text = "Diag.MPMeshX 1\nDiag.MPMeshY 1\nDIAG.MPMESHX 9"
        doc = parse_input(text)
        self.assertEqual(doc.find("diag.mpmeshx").value, "1")
        self.assertEqual(check(text), [(2, "duplicate")])

    def test_both_fractional_tags(self):
        self.assertEqual(
            check("IO.FractionalCoordinates T\nIO.FractionalAtomicCoords T"), []
        )

    def test_presence_flag(self):
        self.assertEqual(check("DM.ConstantMu F"), [(0, "presence")])


class Blocks(unittest.TestCase):
    def test_comments_are_rejected(self):
        for row in ("# note", "1 3 2 1 0.07 ! U"):
            text = f"DM.DFTplusU T\n%block DFTplusU\n1 3 2 1 0.07\n{row}\n%endblock"
            self.assertIn((3, "block-comment"), check(text))
        self.assertEqual(
            check(
                "DM.DFTplusU T\n%block DFTplusU # fine\n1 3 2 1 0.07\n%endblock # fine"
            ),
            [],
        )

    def test_structure(self):
        self.assertEqual(check("%endblock"), [(0, "block")])
        self.assertIn((0, "block"), check("%block DFTplusU\n1 3 2 1 0.07", base=False))
        self.assertIn(
            (2, "block"), check("%block DFTplusU\n1 3 2 1 0.07\n%endblock Other")
        )
        self.assertEqual(check("%block DFTplusX\n%endblock"), [(0, "unknown-block")])

    def test_columns(self):
        self.assertEqual(
            check("%block DFTplusU\n1 3 2 0.07\n%endblock"), [(1, "columns")]
        )
        self.assertEqual(
            check("%block DFTplusU\n1 3 2.0 1 0.07\n%endblock"), [(1, "type")]
        )
        self.assertEqual(check("%block MD.NHCMass\n1 1 1 1 1 1.5\n%endblock"), [])

    def test_required(self):
        self.assertEqual(check("DM.DFTplusU T"), [(0, "missing-block")])
        self.assertEqual(check("Diag.KspaceLines T"), [(0, "missing-block")])
        rows = "Diag.KspaceLines T\nDiag.NumKptLines 2\n%block Diag.KpointLines\n0 0 0\n0 0 .5\n%endblock"
        self.assertEqual(check(rows), [(2, "rows")])

    def test_species(self):
        two = "General.NumberOfSpecies 2\n%block ChemicalSpeciesLabel\n1 55.8 Fe\n%endblock"
        self.assertEqual(check(two, base=False), [(1, "rows")])
        self.assertEqual(check("%block Fe\nAtom.SpinNeUp 9\n%endblock"), [])
        self.assertEqual(check("Atom.SpinNeUp 9"), [(0, "context")])
        self.assertEqual(
            check("%block Fe\nGrid.GridCutoff 9\n%endblock"), [(1, "context")]
        )

    def test_ion_files(self):
        def block(rows, count=1):
            return f"General.NumberOfSpecies {count}\n%block ChemicalSpeciesLabel\n{rows}\n%endblock"

        self.assertEqual(check(block("1 55.8 Fe"), base=False), [])
        self.assertEqual(check(block("1 12.0 C"), base=False), [(2, "ion-file")])
        # Here, also test PAOFromFiles which lets you supply file name explicitly as a fourth column
        files = "General.PAOFromFiles T\n"
        # This one should fail because it doesn't exist
        self.assertEqual(check(files + block("1 12.0 C Fe.ion"), base=False), [])
        self.assertEqual(
            check(files + block("1 55.8 Fe C.ion"), base=False), [(3, "ion-file")]
        )
        self.assertEqual(
            check(files + block("1 55.8 Fe"), base=False), [(3, "columns")]
        )

    def test_cdft_groups(self):
        text = "cDFT.Perform_cDFT T\n%block cDFT.AtomGroups\n1 2 0.5 donor\n%endblock\n"
        self.assertEqual(check(text), [(2, "missing-block")])
        self.assertEqual(check(text + "%block donor\n1\n2\n%endblock"), [])
        self.assertEqual(check(text + "%block donor\n1\n%endblock"), [(4, "rows")])


class Coordinates(unittest.TestCase):
    def codes(self, text, **context):
        return [(d.line, d.code) for d in check_coords(text, CoordContext(**context))]

    def test_valid(self):
        self.assertEqual(
            self.codes(CELL + "1\n0 0 0 1 T .false. true\n", species=1), []
        )
        self.assertEqual(
            self.codes("\n" + CELL + "\n1\n\n0 0 0 1 T T T\n"), []
        )  # blank lines are skipped

    def test_count(self):
        self.assertEqual(self.codes(CELL + "2\n0 0 0 1 T T T\n"), [(3, "count")])
        self.assertEqual(
            self.codes(CELL + "1\n0 0 0 1 T T T\n0 0 .5 1 T T T\n"), [(5, "count")]
        )
        self.assertEqual(self.codes(CELL + "two\n"), [(3, "count")])
        self.assertEqual(self.codes(""), [(0, "incomplete")])

    def test_atoms(self):
        self.assertEqual(
            self.codes(CELL + "1\n0 0 0 2 T T T\n", species=1), [(4, "species")]
        )
        self.assertEqual(
            self.codes(CELL + "1\n0 0 0 2 T T T\n"), []
        )  # no Conquest_input to compare with
        self.assertEqual(self.codes(CELL + "1\n0 0 0\n"), [(4, "columns")])
        self.assertEqual(self.codes(CELL + "1\n0 0 0 1 T T 1\n"), [(4, "type")])

    def test_flags(self):
        for flags in ("T T F", "t f T", ".true. .FALSE. T", "True false .f."):
            self.assertEqual(self.codes(CELL + f"1\n0 0 0 1 {flags}\n"), [], flags)
        for flag in ("Fish", "TF", "Txyz", "yes"):
            self.assertEqual(
                self.codes(CELL + f"1\n0 0 0 1 T T {flag}\n"), [(4, "type")], flag
            )

    def test_extra_columns(self):
        atom = "0 0 0 1 T T T"
        self.assertEqual(
            self.codes(f"10 0 0 0.0\n0 10 0 x\n0 0 10\n1\n{atom}\n"),
            [(0, "columns"), (1, "columns")],
        )
        self.assertEqual(self.codes(CELL + f"1 14\n{atom}\n"), [(3, "columns")])
        self.assertEqual(self.codes(CELL + f"1\n{atom} F\n"), [(4, "columns")])
        # The other checks still run on a line with an extra column
        self.assertEqual(
            self.codes(f"10 1 0 0.0\n0 10 0\n0 0 10\n1\n{atom}\n"),
            [(0, "columns"), (0, "lattice")],
        )

    def test_cell_and_units(self):
        self.assertEqual(
            self.codes("10 1 0\n0 10 0\n0 0 10\n1\n0 0 0 1 T T T\n"), [(0, "lattice")]
        )
        atoms = "3\n" + "5 5 5 1 T T T\n" * 3
        self.assertEqual(self.codes(CELL + atoms), [(4, "units")])
        self.assertEqual(self.codes(CELL + atoms, fractional=False), [])


class CoordinateFile(unittest.TestCase):
    def test_missing_and_linked(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            space = Workspace(DB)
            (folder / "Fe.ion").touch()
            uri, other = (
                path_to_uri(folder / "Conquest_input"),
                path_to_uri(folder / "geom.xyz"),
            )

            def codes(target):
                return [d.code for d in space.diagnose(target)]

            space.open[uri] = ("", SPECIES)
            self.assertEqual(codes(uri), ["coordinates"])  # not set
            space.open[uri] = ("", SPECIES + "IO.Coordinates geom.xyz\n")
            self.assertEqual(codes(uri), ["coordinates"])  # not found
            (folder / "geom.xyz").write_text(CELL + "1\n0 0 0 1 T T T\n")
            self.assertEqual(codes(uri), [])
            space.open[other] = (
                "conquest_coords",
                CELL + "1\n0 0 0 2 T T T\n",
            )  # unsaved edit
            self.assertEqual(codes(uri), ["coordinates"])
            self.assertEqual(codes(other), ["species"])

            def reported(coords):
                space.open[other] = ("conquest_coords", coords)
                return [(d.severity, d.message) for d in space.diagnose(uri)]

            [(severity, message)] = reported(CELL + "1 14\n0 0 0 1 T T T\n")
            self.assertEqual(severity, WARNING)
            self.assertIn("geom.xyz, line 4", message)
            [(severity, message)] = reported(CELL + "1 14\n0 0 0 1 T T Fish\n")
            self.assertEqual(severity, ERROR)
            self.assertIn("line 5", message)
            self.assertIn("(and 1 more)", message)


class Features(unittest.TestCase):
    def labels(self, text, snippets=False):
        """Complete at the | mark."""
        before = text[: text.index("|")]
        line = before.count("\n")
        doc = parse_input(text.replace("|", ""))
        found = complete_input(
            doc,
            DB,
            ROOT / "tests/fixtures/good",
            line,
            len(before.split("\n")[-1]),
            snippets,
        )
        return [i["label"] for i in found]

    def test_completion(self):
        self.assertIn("minE.SCTolerance", self.labels("minE.|"))
        self.assertNotIn("Grid.GridCutoff", self.labels("minE.|"))
        self.assertIn("%block DFTplusU", self.labels("|"))
        self.assertEqual(self.labels("Diag.MPMesh |"), ["T", "F"])
        self.assertIn("sqnm", self.labels("AtomMove.TypeOfRun s|"))
        self.assertIn("bccFe.in", self.labels("IO.Coordinates |"))
        self.assertEqual(self.labels("Grid.GridCutoff 50 # m|"), [])
        self.assertIn("DFTplusU", self.labels("%block D|"))
        self.assertEqual(self.labels("%block DFTplusU\n|\n%endblock"), ["%endblock"])
        self.assertEqual(
            self.labels("%block DFTplusU\n1 3 2 1 0.1\n%endblock |"), ["DFTplusU"]
        )
        species = self.labels(SPECIES + "%block Fe\nAtom.|\n%endblock")
        self.assertTrue(species and all(name.startswith("Atom.") for name in species))

    def test_hover(self):
        doc = parse_input(
            "minE.SCTolerance 1e-6\n%block DFTplusU\n1 3 2 1 0.07\n%endblock"
        )
        self.assertIn("1e-6", hover_input(doc, DB, 0, 3))
        self.assertIn("Hubbard", hover_input(doc, DB, 1, 10))
        self.assertIn("**U** (real)", hover_input(doc, DB, 2, 9))
        self.assertIn("Undocumented", describe(DB.get("AtomMove.RigidBonds")))
        text = CELL + "1\n0 0 0 1 T T T\n"
        self.assertIn("**Fe**", hover_coords(text, CoordContext(labels=("Fe",)), 4, 6))


class Protocol(unittest.TestCase):
    def test_session(self):
        folder = ROOT / "tests/fixtures/bad"
        uri = path_to_uri(folder / "Conquest_input")
        doc = {"textDocument": {"uri": uri}}
        messages = [
            {
                "id": 1,
                "method": "initialize",
                "params": {"capabilities": {}, "processId": None},
            },
            {"method": "initialized", "params": {}},
            {
                "method": "textDocument/didOpen",
                "params": {
                    "textDocument": {
                        "uri": uri,
                        "languageId": "conquest",
                        "version": 1,
                        "text": (folder / "Conquest_input").read_text(),
                    }
                },
            },
            {
                "id": 2,
                "method": "textDocument/hover",
                "params": {**doc, "position": {"line": 1, "character": 2}},
            },
            {
                "id": 3,
                "method": "textDocument/completion",
                "params": {**doc, "position": {"line": 1, "character": 5}},
            },
            {"id": 4, "method": "textDocument/unknown", "params": {}},
            {
                "method": "textDocument/didChange",
                "params": {**doc, "contentChanges": [{"text": "Grid.GridCutoff x"}]},
            },
            {"id": 5, "method": "shutdown"},
            {"method": "exit"},
        ]
        server = subprocess.Popen(
            [sys.executable, "-m", "conquest_lsp"],
            cwd=ROOT / "server",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.stderr.close)
        replies, notes = {}, []

        def send(message):
            body = json.dumps({"jsonrpc": "2.0", **message}).encode()
            server.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            server.stdin.flush()

        def receive():
            length = int(server.stdout.readline().split(b":")[1])
            server.stdout.readline()
            message = json.loads(server.stdout.read(length))
            (
                replies.__setitem__(message["id"], message)
                if "id" in message
                else notes.append(message)
            )

        for message in messages:
            before = len(notes)
            send(message)
            if "id" in message:
                while message["id"] not in replies:
                    receive()
            elif message["method"] in (
                "textDocument/didOpen",
                "textDocument/didChange",
            ):
                while len(notes) == before:
                    receive()
        server.stdin.close()
        self.assertEqual(server.wait(10), 0)
        self.assertEqual(server.stderr.read(), b"")
        self.assertTrue(replies[1]["result"]["capabilities"]["hoverProvider"])
        self.assertIn("GridCutoff", replies[2]["result"]["contents"]["value"])
        edit = next(
            i for i in replies[3]["result"]["items"] if i["label"] == "Grid.GridCutoff"
        )["textEdit"]
        self.assertEqual(edit["range"]["start"]["character"], 0)
        self.assertEqual(edit["range"]["end"]["character"], 15)
        self.assertEqual(replies[4]["error"]["code"], -32601)
        self.assertGreater(len(notes[0]["params"]["diagnostics"]), 10)
        self.assertEqual(
            {d["code"] for d in notes[-1]["params"]["diagnostics"]},
            {"type", "coordinates", "missing-block"},
        )


if __name__ == "__main__":
    unittest.main()
