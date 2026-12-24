from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

ERROR, WARNING, INFORMATION, HINT = 1, 2, 3, 4


@dataclass
class Diagnostic:
    line: int
    start: int
    end: int
    severity: int
    message: str
    code: str
    related_line: int | None = None

class ColumnBase(TypedDict):
    name: str
    type: str


class Column(ColumnBase, total=False):
    """One column of a table block or coordinate file."""

    doc: str
    optional: bool
    repeat: bool


class Rows(TypedDict, total=False):
    """How many lines a block needs: count, or tag * times + plus."""

    count: int
    tag: str
    times: int
    plus: int
    exact: bool
