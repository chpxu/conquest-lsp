from __future__ import annotations

import re
from dataclasses import dataclass, field

from .globals import COMMENT_CHARS, FALSE, INTEGER, QUOTES, REAL, TOKEN_CHARS, TRUE


@dataclass
class Token:
    text: str
    start: int
    end: int


@dataclass
class Entry:
    name: Token
    values: list[Token]
    line: int
    value: str


@dataclass
class Block:
    label: Token | None
    line: int
    end: int | None = None
    end_label: Token | None = None
    rows: list[tuple[int, list[Token]]] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    comments: list[tuple[int, int, int]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.label.text if self.label else ""

    def contains(self, line: int) -> bool:
        return self.line < line and (self.end is None or line < self.end)


@dataclass
class InputFile:
    lines: list[str]
    entries: list[Entry] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    problems: list[tuple[int, int, int, str]] = field(default_factory=list)

    def find(self, name: str) -> Entry | None:
        """The occurrence that CONQUEST uses, which is the first."""
        return next(
            (e for e in self.entries if e.name.text.lower() == name.lower()), None
        )

    def find_block(self, name: str) -> Block | None:
        return next((b for b in self.blocks if b.name.lower() == name.lower()), None)

    def block_at(self, line: int) -> Block | None:
        return next((b for b in self.blocks if b.contains(line)), None)

    def species(self) -> list[str]:
        block = self.find_block("ChemicalSpeciesLabel")
        return [row[2].text for _, row in block.rows if len(row) > 2] if block else []

    def atom_groups(self) -> dict[str, int | None]:
        """cDFT group blocks named in cDFT.AtomGroups, with their atom counts."""
        block = self.find_block("cDFT.AtomGroups")
        groups: dict[str, int | None] = {}
        for _, row in block.rows if block else []:
            if len(row) > 3:
                groups[row[3].text.lower()] = to_integer(row[1].text)
        return groups


def tokenize(line: str) -> tuple[list[Token], int | None]:
    tokens: list[Token] = []
    start: int | None = None
    quote = ""
    for i, char in enumerate(line):
        if quote:
            if char == quote:
                tokens.append(Token(line[start:i], start, i))
                start, quote = None, ""
        elif char in COMMENT_CHARS:
            if start is not None:
                tokens.append(Token(line[start:i], start, i))
            return tokens, i
        elif (
            (char.isascii() and char.isalnum())
            or char in TOKEN_CHARS
            or (char in QUOTES and start is not None)
        ):
            start = i if start is None else start
        elif char in QUOTES:
            start, quote = i + 1, char
        else:
            if start is not None:
                tokens.append(Token(line[start:i], start, i))
                start = None
            if char == "<":
                tokens.append(Token(char, i, i + 1))
    if start is not None:
        text = line[start:].rstrip() if quote else line[start:]
        tokens.append(Token(text, start, start + len(text)))
    return tokens, None


def split_row(line: str, stop: int | None = None) -> list[Token]:
    return [
        Token(m.group().strip("'\""), m.start(), m.end())
        for m in re.finditer(r"'[^']*'|\"[^\"]*\"|[^\s,]+", line[:stop])
    ]


def to_integer(text: str) -> int | None:
    return int(text) if INTEGER.fullmatch(text) else None


def to_real(text: str) -> float | None:
    if not REAL.fullmatch(text):
        return None
    text = re.sub(r"[dDqQ]", "e", text)
    text = (
        re.sub(r"(?<=[\d.])([+-]\d+)$", r"e\1", text)
        if "e" not in text.lower()
        else text
    )
    try:
        return float(text)
    except ValueError:
        return None


def to_boolean(text: str) -> bool | None:
    if text.lower() in TRUE:
        return True
    if text.lower() in FALSE:
        return False
    return None


def split_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def parse_input(text: str) -> InputFile:
    doc = InputFile(split_lines(text))
    block: Block | None = None

    def problem(line: int, start: int, end: int, message: str) -> None:
        doc.problems.append((line, start, end, message))

    def unclosed(open_block: Block) -> None:
        at = open_block.label or Token("%block", 0, len(doc.lines[open_block.line]))
        problem(
            open_block.line,
            at.start,
            at.end,
            f"Block '{open_block.name}' is never closed with %endblock",
        )

    for number, line in enumerate(doc.lines):
        tokens, comment = tokenize(line)
        first = tokens[0].text.lower() if tokens else ""
        if first == "%block":
            if block:
                unclosed(block)
            block = Block(tokens[1] if len(tokens) > 1 else None, number)
            doc.blocks.append(block)
            if not block.label:
                problem(number, tokens[0].start, tokens[0].end, "%block needs a name")
        elif first == "%endblock":
            if block:
                block.end = number
                block.end_label = tokens[1] if len(tokens) > 1 else None
                block = None
            else:
                problem(
                    number,
                    tokens[0].start,
                    tokens[0].end,
                    "%endblock without a matching %block",
                )
        else:
            if block and comment is not None:
                block.comments.append((number, comment, len(line.rstrip())))
            if not tokens:
                continue
            values = tokens[1:]
            text_value = line[values[0].start : values[-1].end] if values else ""
            entry = Entry(tokens[0], values, number, text_value)
            if block:
                block.rows.append((number, split_row(line, comment)))
                block.entries.append(entry)
            else:
                doc.entries.append(entry)
    if block:
        unclosed(block)
    return doc
