"""Keeps track of files that are outputn only from a CONQUEST run:
1. InfoGlobal.i00 - process info
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .parser import to_integer


def processes(path: Path, word: int = 0) -> int | None:
    """
    The number of processes that a CONQUEST run used, from line 2 of a file.

    It is the first word in a block file, and the second in InfoGlobal.i00.
    """
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            _ = file.readline()
            words = file.readline().split()
    except OSError:
        return None
    number = to_integer(words[word]) if len(words) > word else None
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
