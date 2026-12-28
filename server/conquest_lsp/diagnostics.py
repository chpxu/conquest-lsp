from __future__ import annotations

from .globals import ERROR, INTEGER, LOGICAL, REAL, WARNING, Column, Diagnostic
from .parser import Token


def count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def check_columns(
    line: int, row: list[Token], columns: list[Column], what: str
) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    needed = [c for c in columns if not c.get("optional")]
    layout = " ".join(c["name"] for c in needed) + (
        " ..." if columns[-1].get("repeat") else ""
    )
    if len(row) < len(needed):
        found.append(
            Diagnostic(
                line,
                row[0].start,
                row[-1].end,
                ERROR,
                f"{what}: expected {count(len(needed), 'column')} ({layout}), found {len(row)}",
                "columns",
            )
        )
        return found  # the values cannot be matched to columns

    for i, token in enumerate(row):
        if i >= len(columns):
            if columns[-1].get("repeat"):
                column = columns[-1]
            else:
                found.append(
                    Diagnostic(
                        line,
                        token.start,
                        row[-1].end,
                        WARNING,
                        f"{what}: extra columns are ignored (expected {layout})",
                        "columns",
                    )
                )
                break
        else:
            column = columns[i]
        problem = value_problem(token.text, column["type"])
        if problem:
            found.append(
                Diagnostic(
                    line,
                    token.start,
                    token.end,
                    ERROR,
                    f"{what}: {column['name']} must be {problem}",
                    "type",
                )
            )
    return found


def value_problem(text: str, kind: str) -> str | None:
    """What the value should have been, or None when it is fine."""
    if kind == "integer" and not INTEGER.fullmatch(text):
        return f"an integer, not '{text}'"
    if kind == "real" and not REAL.fullmatch(text):
        return f"a real number, not '{text}'"

    if kind == "logical" and not LOGICAL.fullmatch(text):
        return f"T or F, not '{text}'"
    return None
