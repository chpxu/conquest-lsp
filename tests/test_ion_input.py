"""Run with: python3 -m unittest discover tests"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.char import path_to_uri
from conquest_lsp.check_ion_input import (
    IonInputChecker,
    IonTagDatabase,
    hover_ion,
    parse_ion_input,
)
from conquest_lsp.features import complete_input
from conquest_lsp.globals import ERROR, WARNING
from conquest_lsp.server import Workspace
from conquest_lsp.tags import TagDatabase

DB = IonTagDatabase()
# The example for strontium in the CONQUEST manual, without its comments
SR = """General.NumberOfSpecies 1
%block SpeciesLabels
1 Sr
%endblock
%block Sr
Atom.PseudopotentialFile Sr.in
Atom.VKBFile Sr.pot
Atom.Perturbative_Polarised F
Atom.PAO_N_Shells 5
Atom.BasisBlock SrBlock
%endblock
%block SrBlock
4 0 1
4 1 1
5 0 2
5 1 1
4 2 1
4.0
5.0
10.1 5.7
10.1
10.1
%endblock
"""


def check(text, folder=None):
    return IonInputChecker(parse_ion_input(text), DB, folder, lambda p: None).run()


def codes(text, folder=None):
    """Diagnostics as (line, code) pairs, with lines counted from 1."""
    return [(d.line + 1, d.code) for d in check(text, folder)]


def edit(old, new, text=SR):
    assert text.count(old) == 1, f"{old!r} should occur once"
    return text.replace(old, new)


def with_tag(line):
    """The Sr example, with another line in the species block."""
    return edit("Atom.VKBFile Sr.pot\n", f"Atom.VKBFile Sr.pot\n{line}\n")


class Tags(unittest.TestCase):
    def test_example(self):
        self.assertEqual(codes(SR), [])

    def test_unknown_and_misplaced(self):
        self.assertEqual(codes(with_tag("Atom.BasisSise small")), [(8, "unknown-tag")])
        self.assertEqual(codes(with_tag("General.UseVl T")), [(8, "context")])
        self.assertEqual(codes(with_tag("Mesh.Alpha 0.01")), [])
        self.assertEqual(codes("Atom.UseVl T\n" + SR), [(1, "context")])
        # A Conquest_input tag means nothing here
        self.assertEqual(codes("Grid.GridCutoff 50\n" + SR), [(1, "unknown-tag")])

    def test_types(self):
        self.assertEqual(codes("General.SCFMaxIters 1.5\n" + SR), [(1, "type")])
        self.assertEqual(codes(with_tag("Atom.UseVl maybe")), [(8, "type")])
        self.assertEqual(codes(with_tag("Atom.WidthConfine")), [(8, "missing-value")])

    def test_options(self):
        for line in (
            "Atom.Cutoffs radii",
            "Atom.Cutoffs ra",
            "Atom.Cutoffs energy",
            "Atom.Cutoffs en",
            "Atom.Cutoffs default",
            "Atom.ZetaForm com",
            "Atom.ZetaForm split",
            "Atom.EnergyUnits eV",
            "Atom.EnergyUnits ha",
            "Atom.BasisSize LARGE",
            "Atom.BasisSize full",
        ):
            with self.subTest(line):
                self.assertEqual(codes(with_tag(line)), [])
        for line in (
            "Atom.Cutoffs r",
            "Atom.ZetaForm sp",
            "Atom.EnergyUnits Ry",
            "Atom.BasisSize huge",
        ):
            with self.subTest(line):
                self.assertEqual(codes(with_tag(line)), [(8, "option")])

    def test_listed_options_are_accepted(self):
        for tag in DB.tags.values():
            for option in tag.options:
                self.assertTrue(tag.accepts(option), f"{tag.name} {option}")

    def test_line_length(self):
        title = "Atom.UseVl T" + " " * 125 + "T"
        self.assertIn((8, "length"), codes(with_tag(title)))

    def test_comments_in_blocks_are_rejected(self):
        text = edit("4 0 1\n", "# n, l, number of zetas\n4 0 1\n")
        self.assertEqual(codes(text), [(13, "block-comment")])


class Species(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(codes("IO.Iprint 1"), [(1, "missing-block")])
        self.assertEqual(
            codes(edit("NumberOfSpecies 1", "NumberOfSpecies 2")), [(2, "rows")]
        )
        self.assertEqual(codes(edit("1 Sr\n", "2 Sr\n")), [(3, "species")])
        self.assertEqual(codes(edit("1 Sr\n", "1 Sr\n2 Si\n")), [(4, "rows")])

    def test_every_label_has_a_block(self):
        text = edit("NumberOfSpecies 1", "NumberOfSpecies 2")
        text = edit("1 Sr\n", "1 Sr\n2 Si\n", text)
        self.assertEqual(codes(text), [(4, "missing-block")])

    def test_block_that_nothing_names(self):
        found = check(SR + "%block Si\n%endblock\n")
        self.assertEqual([d.code for d in found], ["unknown-block"])
        self.assertIn("SpeciesLabels", found[0].message)
        self.assertNotIn("Chemical", found[0].message)

    def test_required_files(self):
        self.assertEqual(
            codes(edit("Atom.PseudopotentialFile Sr.in\n", "")), [(5, "missing-tag")]
        )
        no_vkb = edit("Atom.VKBFile Sr.pot\n", "")
        self.assertEqual(codes(no_vkb), [(5, "missing-tag")])
        self.assertEqual(
            codes("General.PSFormat hamann\n" + no_vkb), [(6, "missing-tag")]
        )
        for name in ("hgh", "GTH"):
            self.assertEqual(codes(f"General.PSFormat {name}\n" + no_vkb), [])

    def test_files_exist(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            missing = "pseudopotential-file"
            self.assertEqual(codes(SR, folder), [(6, missing), (7, missing)])
            (folder / "Sr.in").touch()
            self.assertEqual(codes(SR, folder), [(7, missing)])
            (folder / "Sr.pot").touch()
            self.assertEqual(codes(SR, folder), [])


class Basis(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(
            codes(edit("Atom.BasisBlock SrBlock", "Atom.BasisBlock Other")),
            [(12, "unknown-block"), (10, "missing-block")],
        )
        self.assertEqual(codes(edit("Atom.PAO_N_Shells 5\n", "")), [(9, "missing-tag")])
        self.assertEqual(codes(edit("Shells 5", "Shells 0")), [(9, "option")])
        default = SR[: SR.index("%block SrBlock")]
        default = edit("BasisBlock SrBlock", "BasisBlock none", default)
        self.assertEqual(codes(default), [])

    def test_number_of_shells(self):
        self.assertEqual(codes(edit("4 2 1\n", "")), [(12, "rows")])
        self.assertEqual(codes(edit("4 2 1\n", "4 2 1\n5 2 1\n")), [(18, "rows")])
        self.assertEqual(codes(edit("Shells 5", "Shells 4")), [(17, "rows")])
        self.assertEqual(codes(edit("Shells 5", "Shells 6")), [(12, "rows")])
        self.assertEqual(codes(SR[: SR.index("4 0 1")] + "%endblock"), [(12, "rows")])

    def test_number_of_cutoff_lines(self):
        self.assertEqual(codes(edit("5.0\n", "")), [(12, "rows")])
        self.assertEqual(codes(edit("5.0\n", "5.0\n5.0\n")), [(23, "rows")])
        found = check(edit("5.0\n", ""))
        self.assertIn("radii", found[0].message)
        found = check(edit("5.0\n", "", with_tag("Atom.Cutoffs en")))
        self.assertIn("energies", found[0].message)

    def test_one_cutoff_per_zeta(self):
        for old, new, severity in (
            ("10.1 5.7\n", "10.1\n", ERROR),
            ("10.1 5.7\n", "10.1 5.7 3.0\n", WARNING),
            ("5.0\n", "5.0 3.0\n", WARNING),
            ("5 0 2\n", "5 0 3\n", ERROR),
        ):
            with self.subTest(new=new):
                found = check(edit(old, new))
                self.assertEqual([d.code for d in found], ["zetas"])
                self.assertEqual(found[0].severity, severity)
        self.assertIn(
            "expected 2 radii, found 1: nzeta is 2 for shell '5 0 2' on line 15",
            check(edit("10.1 5.7\n", "10.1\n"))[0].message,
        )

    def test_whole_number_radii(self):
        # 8 6 4 could also be read as n l nzeta
        text = edit("4 0 1\n", "4 0 3\n")
        self.assertEqual(codes(edit("4.0\n", "8 6 4\n", text)), [])

    def test_bad_values(self):
        self.assertEqual(codes(edit("5 1 1\n", "5 1\n")), [(16, "columns")])
        self.assertEqual(codes(edit("5 1 1\n", "5 p 1\n")), [(16, "type")])
        self.assertEqual(codes(edit("5 1 1\n", "5 1 0\n")), [(16, "type")])
        self.assertEqual(codes(edit("10.1 5.7\n", "10.1 x\n")), [(20, "type")])

    def test_confinement(self):
        rows = "1.0 0.0\n"
        self.assertEqual(codes(edit("10.1\n10.1\n", "10.1\n10.1\n" + rows * 5)), [])
        for number, line in ((2, 23), (6, 28)):
            text = edit("10.1\n10.1\n", "10.1\n10.1\n" + rows * number)
            self.assertEqual(codes(text), [(line, "rows")])

    def test_perturbative_polarisation_lists_every_shell(self):
        # The example for silicon in the manual, where the default is T
        text = """%block SpeciesLabels
1 Si
%endblock
%block Si
Atom.PseudopotentialFile Si.in
Atom.VKBFile Si.pot
Atom.PAO_N_Shells 3
Atom.BasisBlock SiBlock
%endblock
%block SiBlock
3 0 2
3 1 2
3 2 2
8.0 4.0
8.0 4.0
8.0 4.0
%endblock
"""
        self.assertEqual(codes(text), [])
        self.assertEqual(codes(edit("Shells 3", "Shells 2", text)), [(13, "rows")])


class Editor(unittest.TestCase):
    def labels(self, text):
        doc = parse_ion_input(text)
        line = len(doc.lines) - 1
        items = complete_input(doc, DB, None, line, len(doc.lines[line]), False)
        return [item["label"] for item in items]

    def test_completion(self):
        species = SR[: SR.index("%endblock\n%block SrBlock")]
        self.assertEqual(
            self.labels(species + "Atom.Cutoffs "), ["default", "radii", "energy"]
        )
        self.assertIn("Atom.BasisSize", self.labels(species + "Atom."))
        self.assertIn("Mesh.Alpha", self.labels(species + "Mesh."))
        self.assertIn("General.PSFormat", self.labels("General."))
        self.assertNotIn("General.DistanceUnits", self.labels("General."))
        self.assertIn("%block SpeciesLabels", self.labels("%bl"))
        # Nothing but the end of the block among the shells
        basis = SR[: SR.index("4 0 1")]
        self.assertEqual(self.labels(basis + "a"), ["%endblock"])

    def test_hover(self):
        doc = parse_ion_input(SR)
        self.assertIn("Atom.PAO_N_Shells", hover_ion(doc, DB, 8, 3))
        self.assertIn("nzeta", hover_ion(doc, DB, 12, 4))
        self.assertIn("radius", hover_ion(doc, DB, 19, 6))
        doc = parse_ion_input(with_tag("Atom.Cutoffs en"))
        self.assertIn("energy", hover_ion(doc, DB, 20, 6))

    def test_file_is_recognised(self):
        workspace = Workspace(TagDatabase())
        with tempfile.TemporaryDirectory() as name:
            for file, language in (
                ("Conquest_ion_input", ""),
                ("Conquest_ion_input_basic", ""),
                ("other", "conquest_ion"),
            ):
                uri = path_to_uri(Path(name) / file)
                workspace.open = {uri: (language, SR)}
                found = {d.code for d in workspace.diagnose(uri)}
                self.assertEqual(found, {"pseudopotential-file"})


if __name__ == "__main__":
    unittest.main()
