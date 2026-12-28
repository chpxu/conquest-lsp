from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

from .globals import Column, Rows

BUNDLED = files(__package__) / "data"
DATA = BUNDLED if BUNDLED.is_dir() else Path(__file__).resolve().parents[2] / "data"


class Tag:
    """

    Attributes:
        name:
        type:
        default:
        doc:
        source:
        options:
        pattern:
        case_sensitive:
        length:
        path:
        empty:
        columns:
        required:
        used_when:
        rows:
    """

    def __init__(self, name: str, fields: dict[str, Any]):
        self.name: str = name
        self.type: str = fields.get("type", "string")
        self.default: str | None = fields.get("default")
        self.doc: str = fields.get("doc", "")
        self.source: str = fields.get("source", "extra")
        self.options: list[str] = fields.get("options", [])
        self.pattern: str | None = fields.get("pattern")
        self.case_sensitive: bool = fields.get("case_sensitive", False)
        self.length: int | None = fields.get("length")
        self.path: bool = fields.get("path", False)
        self.empty: bool = fields.get("empty", False)
        self.columns: list[Column] = fields.get("columns", [])
        self.required: bool = fields.get("required", False)
        self.used_when: list[dict[str, str]] = fields.get("used_when", [])
        self.rows: Rows = fields.get("rows", {})

    @property
    def is_block(self) -> bool:
        return self.type == "block"

    @property
    def per_species(self) -> bool:
        return self.name.lower().startswith("atom.")

    @property
    def undocumented(self) -> bool:
        return self.source in ("source", "post-processing") and not self.doc

    def accepts(self, value: str) -> bool:
        """Does a value match the listed options, as CONQUEST compares them?"""
        if self.pattern:
            return re.fullmatch(self.pattern, value, re.IGNORECASE) is not None
        if not self.options:
            return True

        def key(text: str) -> str:
            text = text[: self.length] if self.length else text
            return text if self.case_sensitive else text.lower()

        return key(value) in {key(option) for option in self.options}


class TagDatabase:
    def __init__(self, extra_files: list[Path] | None = None):
        fields: dict[str, dict[str, str]] = {}
        names: dict[str, str] = {}
        for path in [
            DATA / "tags.json",
            DATA / "extra_tags.json",
            *(extra_files or []),
        ]:
            for name, entry in json.loads(path.read_text(encoding="utf-8"))[
                "tags"
            ].items():
                key = name.lower()
                names.setdefault(key, name)
                fields[key] = {**fields.get(key, {}), **entry}
        self.tags = {key: Tag(names[key], entry) for key, entry in fields.items()}
        self._loose = {self.loose(key): tag for key, tag in self.tags.items()}

    @staticmethod
    def loose(name: str) -> str:
        return re.sub(r"[._-]", "", name).lower()

    def get(self, name: str) -> Tag | None:
        return self.tags.get(name.lower())

    def flag(self, name: str) -> Tag | None:
        tag = self.get(name)
        return tag if tag and not tag.is_block else None

    def block(self, name: str) -> Tag | None:
        tag = self.get(name)
        return tag if tag and tag.is_block else None

    def suggest(self, name: str, blocks: bool) -> Tag | None:
        import difflib

        tag = self._loose.get(self.loose(name))
        if tag and tag.is_block == blocks:
            return tag
        pool = [key for key, tag in self.tags.items() if tag.is_block == blocks]
        close = difflib.get_close_matches(name.lower(), pool, n=1, cutoff=0.8)
        return self.tags[close[0]] if close else None
