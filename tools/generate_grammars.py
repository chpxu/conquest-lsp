"""Build the VS Code grammars from the tag files.

    python3 tools/generate_grammars.py

Writes vscode/syntaxes/*.tmLanguage.json.

Run after changing data/tags.json, data/extra_tags.json or data/ion_tags.json.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from conquest_lsp.check_ion_input import IonTagDatabase
from conquest_lsp.tags import Tag, TagDatabase

OUT = ROOT / "vscode" / "syntaxes"
NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[edq][+-]?\d+|[+-]\d+)?"
BOOLEAN = r"\.true\.|\.false\.|true|false|yes|no|[tfyn]"
STRING = r"[^\s#!;](?:[^#!;]*[^\s#!;])?"
QUOTED = r""""[^"]*"|'[^']*'|`[^`]*`"""
WORD = r"[^\s#!;]"
VALUE_END = r"(?=\s*(?:[#!;]|$))"

Rule = dict[str, Any]


def scope(name: str) -> Rule:
    return {"name": f"{name}.conquest"}


def any_of(items: list[str]) -> str:
    return "|".join(items)


def tag_rule(names: str, value: str, *scopes: str) -> Rule:
    """`Tag value`, where each scope belongs to one group in `value`."""
    captures = {
        "1": scope("entity.name.type.section"),
        "2": scope("variable.parameter.tag"),
    }
    captures |= {str(i): scope(s) for i, s in enumerate(scopes, 3)}
    return {
        "match": rf"(?i)^\s*(?=(?:{names})(?:[\s=:]|$))([a-z][\w-]*(?=\.))?([\w.-]+)(?:[\s=:]+(?:{value}))?",
        "captures": captures,
    }


def options(tag: Tag) -> str:
    """Pattern for the values that a tag accepts, following Tag.accepts."""
    if tag.pattern:
        values = tag.pattern.replace(".*", f"{WORD}*")
    else:
        # CONQUEST only reads the first `length` characters, so any ending is valid
        length = tag.length or sys.maxsize
        values = any_of(
            [
                re.escape(o[:length]) + (f"{WORD}*" if len(o) >= length else "")
                for o in tag.options
            ]
        )
    case = "-i" if tag.case_sensitive else ""
    return f"[\"'`]?(?{case}:{values})[\"'`]?"


def tag_rules(tags: list[Tag]) -> list[Rule]:
    chosen = [t for t in tags if t.options or t.pattern]
    rules = [
        tag_rule(
            re.escape(t.name), f"({options(t)}){VALUE_END}", "support.constant.option"
        )
        for t in chosen
    ]

    def names(*types: str) -> str:
        return any_of(
            [re.escape(t.name) for t in tags if t.type in types and t not in chosen]
        )

    text = [f"({QUOTED})", f"({STRING})"]
    return [
        *rules,
        tag_rule(
            names("boolean", "presence"),
            f"({BOOLEAN}){VALUE_END}",
            "constant.language.boolean",
        ),
        tag_rule(
            names("integer", "real"),
            rf"({NUMBER})(?=[\s#!;]|$)",
            "constant.numeric",
        ),
        tag_rule(names("string"), any_of(text), "string.quoted", "string.unquoted"),
        tag_rule(
            r"[a-z][\w.-]*",
            any_of(
                [f"({BOOLEAN}){VALUE_END}", rf"({NUMBER})(?=[\s#!;]|$)", *text],
            ),
            "constant.language.boolean",
            "constant.numeric",
            "string.quoted",
            "string.unquoted",
        ),
    ]


def input_grammar(db: TagDatabase, name: str, scope_name: str) -> Rule:
    """Conquest_input and Conquest_ion_input differ only in their tags."""
    tags = [t for t in db.tags.values() if not t.is_block]
    block_name = {
        "1": scope("keyword.control.block"),
        "2": scope("entity.name.function.block"),
    }
    todo = {"match": r"\b(?:TODO|FIXME|NOTE|XXX)\b", **scope("keyword.other.todo")}
    return {
        "name": name,
        "scopeName": scope_name,
        "patterns": [
            {"include": "#comment"},
            {"include": "#block"},
            {"include": "#tag"},
        ],
        "repository": {
            "comment": {
                "match": r"[#!;].*$",
                **scope("comment.line"),
                "captures": {"0": {"patterns": [todo]}},
            },
            "block": {
                "begin": r"(?i)^\s*(%block)(?=\s|$)\s*([^\s#!;]*)[^#!;]*([#!;].*)?$",
                "beginCaptures": {**block_name, "3": scope("comment.line")},
                "end": r"(?i)^\s*(%endblock)(?=[\s#!;]|$)[^\S\n]*([^\s#!;]*)",
                "endCaptures": block_name,
                "patterns": [
                    # Comments are not allowed inside a block
                    {"match": r"[#!;].*$", **scope("invalid.illegal.comment")},
                    {"include": "#row"},
                    {"include": "#tag"},
                ],
            },
            "row": {
                "match": r"^\s*[-+.\d][^#!;]*",
                "captures": {
                    "0": {
                        "patterns": [
                            {
                                "match": rf"(?i)(?<![^\s,]){NUMBER}(?=[\s,]|$)",
                                **scope("constant.numeric"),
                            },
                            {
                                "match": r"(?<![^\s,])[A-Za-z][^\s,]*",
                                **scope("string.unquoted.label"),
                            },
                        ]
                    }
                },
            },
            "tag": {"patterns": tag_rules(tags)},
        },
    }


def coords_grammar() -> Rule:
    end = r"(?=[\s,]|$)"
    gap = r"[\s,]+"
    position = gap.join([f"({NUMBER}){end}"] * 3)
    flag = rf"(?:(\.?(?:true|t)\.?)|(\.?(?:false|f)\.?)){end}"
    flags = rf"(?:{gap}{flag}(?:{gap}{flag}(?:{gap}{flag})?)?)?"
    atom = {str(i): scope("constant.numeric.position") for i in (1, 2, 3)}
    atom["4"] = scope("entity.name.type.species")
    atom |= {str(i): scope("constant.language.boolean.move") for i in (5, 7, 9)}
    atom |= {str(i): scope("keyword.other.fixed") for i in (6, 8, 10)}
    return {
        "name": "CONQUEST coordinates",
        "scopeName": "source.conquest.coords",
        "patterns": [
            {
                "match": rf"(?i)^\s*{position}(?:{gap}(\d+){end}{flags})?",
                "captures": atom,
            },
            {
                "match": r"^\s*(\d+)(?=\s|$)(?!\s+\S+\s+\S)",
                "captures": {"1": scope("support.constant.count")},
            },
        ],
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, grammar in {
        "conquest": input_grammar(TagDatabase(), "CONQUEST input", "source.conquest"),
        "conquest_ion": input_grammar(
            IonTagDatabase(), "CONQUEST ion input", "source.conquest.ion"
        ),
        "conquest_coords": coords_grammar(),
    }.items():
        path = OUT / f"{name}.tmLanguage.json"
        text = json.dumps(grammar, indent=2, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        print(path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
