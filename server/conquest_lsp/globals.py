from __future__ import annotations

import re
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


TOLERANCE = 1.0e-8
TOKEN_CHARS = set("$%&*+-./@^_~")
COMMENT_CHARS = set("#!;")
QUOTES = set("\"'`")
MAX_LINE = 256

INTEGER = re.compile(r"[+-]?\d+")
REAL = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([edq][+-]?\d+|[+-]\d+)?", re.IGNORECASE)
TRUE = {"t", "true", ".true.", "y", "yes"}
FALSE = {"f", "false", ".false.", "n", "no"}
LOGICAL = re.compile(r"\.?(t|f|true|false)\.?", re.IGNORECASE)
