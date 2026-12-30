"""Checks that the files needed by PostProcessCQ, for Process.Job, are present.

They are warnings, because CONQUEST itself does not use the Process.* tags.
"""

from __future__ import annotations

import itertools
import os
import re
from pathlib import Path

from .check_input import InputChecker, boolean
from .diagnostics import count
from .globals import WARNING, Diagnostic
from .parser import to_integer

# PostProcessCQ compares the first three characters of Process.Job
CHARGE = {"chg", "cha", "den"}
BANDS = {"ban"}
STM = {"ter", "th"}
DOS = {"dos"}
PDOS = {"pdo", "pro"}
BAND_STRUCTURE = {"bst", "str"}

NEEDS_EIGENVALUES = BANDS | STM | DOS | PDOS | BAND_STRUCTURE
NEEDS_COEFFICIENTS = BANDS | STM | PDOS
NEEDS_BLOCKS = CHARGE | NEEDS_COEFFICIENTS

EIGENVALUES = "eigenvalues.dat"


def processes(path: Path) -> int | None:
    """The number of processes in a block file, which is on its second line."""
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            _ = file.readline()
            words = file.readline().split()
    except OSError:
        return None
    number = to_integer(words[0]) if words else None
    return number if number and number > 0 else None


def runs(number: int) -> str:
    return "1 process" if number == 1 else f"{number} processes"


def numbered(folder: Path, name: str) -> set[int]:
    """The numbers of the files called `name`, where N... stands for the number.

    A number can have more digits, as when CONQUEST runs on over 999 processes.
    """
    path = folder / name
    before, digits, after = re.split(r"(N{3,})(?!.*N{3})", path.name)
    pattern = re.compile(
        rf"{re.escape(before)}(\d{{{len(digits)},}}){re.escape(after)}"
    )
    try:
        matches = [pattern.fullmatch(file) for file in os.listdir(path.parent)]
    except OSError:
        return set()
    return {int(match[1]) for match in matches if match}


class ProcessChecker(InputChecker):
    def run(self) -> list[Diagnostic]:
        _ = super().run()
        coordinates = self.doc.find("Process.Coordinates")
        if coordinates:
            self.check_coordinate_file(coordinates, missing=WARNING)
        self.check_job()
        return self.found

    def check_job(self) -> None:
        entry = self.doc.find("Process.Job")
        if entry is None or not entry.values or self.folder is None:
            return
        job = entry.value[:3].strip().lower()
        if job in NEEDS_EIGENVALUES and not (self.folder / EIGENVALUES).is_file():
            self.warn(f"{EIGENVALUES} not found in {self.folder}", "process-file")
        total = self.check_block_file(self.folder) if job in NEEDS_BLOCKS else None
        if job in CHARGE:
            self.check_files(self.charge_files(), total)
        elif job in NEEDS_COEFFICIENTS:
            stubs = ["Process", "ProcessSij"] if job in PDOS else ["Process"]
            ends = ["WF1.dat", "WF2.dat"] if self.spin() else ["WF.dat"]
            self.check_files([f"{s}NNNNNNN{e}" for s in stubs for e in ends], total)

    def warn(self, message: str, code: str) -> None:
        entry = self.doc.find("Process.Job")
        if entry:
            start, end = entry.values[0].start, entry.values[-1].end
            text = f"Process.Job {entry.value}: {message}"
            self.add(entry.line, start, end, WARNING, text, code)

    def spin(self) -> bool:
        return boolean(self.doc, self.db, "Spin.SpinPolarised")

    def charge_files(self) -> list[str]:
        entry = self.doc.find("Process.ChargeStub")
        stub = entry.value if entry and entry.value else "chden"
        ends = ["_up", "_dn"] if self.spin() else [""]
        return [f"{stub}{end}.NNN" for end in ends]

    def check_block_file(self, folder: Path) -> int | None:
        """Look for the block file, and return its number of processes."""
        entry = self.doc.find("General.BlockAssign")
        raster = entry is not None and entry.value.lower() == "raster"
        name = f"{'raster' if raster else 'hilbert'}_make_blk.dat"
        if not (folder / name).is_file():
            self.warn(f"{name} not found in {folder}", "process-file")
            return None
        total = processes(folder / name)
        if total is None:
            self.warn(
                f"{name} should have the number of processes on line 2", "process-file"
            )
        return total

    def check_files(self, names: list[str], total: int | None) -> None:
        """Each process writes one file of each name for each spin."""
        if self.folder is None:
            return
        found = {name: numbered(self.folder, name) for name in names}
        absent = [name for name in names if not found[name]]
        if absent:
            spin = " (Spin.SpinPolarised is T)" if self.spin() else ""
            self.warn(
                f"no {', '.join(absent)} files found in {self.folder}{spin}",
                "process-file",
            )
        present = {name: numbers for name, numbers in found.items() if numbers}
        if len({len(numbers) for numbers in present.values()}) > 1:
            each = ", ".join(f"{len(n)} {name}" for name, n in present.items())
            self.warn(f"the numbers of files do not match: {each}", "process-count")
            return
        for name, numbers in present.items():
            last = total or max(numbers)
            missing = last - sum(1 <= number <= last for number in numbers)
            if missing:
                run = f"the block file is for {runs(total)}, but " if total else ""
                self.warn(
                    f"{run}{count(missing, 'file')} missing from {name}, "
                    + f"starting with number {next(n for n in itertools.count(1) if n not in numbers)}",
                    "process-count",
                )
            elif max(numbers) > last:
                self.warn(
                    f"the block file is for {runs(total or 0)}, but there are "
                    + f"{len(numbers)} {name} files: some may be from another run",
                    "process-count",
                )
