#!/usr/bin/env python3
"""Build data/tags.json from a CONQUEST checkout.

    python3 tools/generate_tags.py /path/to/CONQUEST-release

docs/input_tags.rst supplies types, defaults and descriptions. The Fortran
source supplies every tag that the code really reads, including those the docs
do not mention. Hand-written entries belong in data/extra_tags.json, which this
script never touches.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DOC_TYPES = {
    "boolean": "boolean",
    "integer": "integer",
    "real": "real",
    "string": "string",
    "block": "block",
    "presence flag": "presence",
}
CALL_TYPES = {
    "boolean": "boolean",
    "integer": "integer",
    "double": "real",
    "string": "string",
    "block": "block",
    "defined": "presence",
}
CONSTANTS = {"zero": "0.0", "one": "1.0", "two": "2.0", ".true.": "T", ".false.": "F"}
TAG_LINE = re.compile(r"^([A-Za-z][^\s(]*)\s*\(\*([^*]+)\*\)\s*(.*)$")


# --- documentation ---------------------------------------------------------


def clean(text: str) -> str:
    """Turn the reStructuredText used in the docs into plain Markdown."""
    text = re.sub(r"\s*:cite:`[^`]*`", "", text)
    text = re.sub(r":ref:`([^`<]*?)\s*<[^`]*>`", r"\1", text, flags=re.S)
    text = re.sub(r":ref:`([^`]*)`", r"\1", text)
    text = text.replace("``", "`")
    text = re.sub(r"1\\ ?:math:`\\times`\\ ?10\\ ?:math:`\^\{?(-?\d+)\}?`", r"1e\1", text)
    text = re.sub(r":math:`10\^\{?(-?\d+)\}?`|\b10\\ ?:math:`\^\{(-\d+)\}`",
                  lambda m: "1e" + (m.group(1) or m.group(2)), text)
    text = re.sub(r"\\ ?:math:`", ":math:`", text)
    text = re.sub(r":math:`([^`]*)`", lambda m: tidy_math(m.group(1)), text)
    return re.sub(r"\\([_ ])", lambda m: m.group(1).strip(), text)


def tidy_math(text: str) -> str:
    text = re.sub(r"\\(mathrm|left|right)\b", "", text)
    return re.sub(r"\\([A-Za-z]+)", r"\1", text).replace("{", "").replace("}", "")


def expand(name: str) -> list[str]:
    """Diag.MPMesh[X/Y/Z] -> three names."""
    match = re.search(r"\[([^\]]*)\]", name)
    if not match:
        return [name]
    return [name[: match.start()] + o + name[match.end():] for o in re.split(r"[/|]", match.group(1))]


def markdown(lines: list[str]) -> str:
    """Join a description, fencing tables and literal blocks."""
    out: list[str] = []
    fenced = False
    for line in clean("\n".join(raw.rstrip() for raw in lines)).split("\n"):
        table = bool(re.match(r"^\s*(\+[-=+]+\+|={3,}[ =]*$|\|.*\|$)", line)) or (
            fenced and out[-1] != "" and line.strip() != "" and "===" in "".join(out[-14:])
        )
        if table and not fenced:
            out.append("```text")
            fenced = True
        elif fenced and not table:
            out.append("```")
            fenced = False
        if not table:
            line = re.sub(r"^\s*\| ?", "- ", line)
            if line.strip() == "::":
                continue
        out.append(line)
    if fenced:
        out.append("```")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def read_docs(path: Path) -> dict[str, dict]:
    tags: dict[str, dict] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        match = TAG_LINE.match(lines[i])
        if not match:
            i += 1
            continue
        kind = DOC_TYPES[match.group(2).lower()]
        i += 1
        body: list[str] = []
        while i < len(lines) and (not lines[i].strip() or lines[i].startswith((" ", "\t"))):
            body.append(lines[i][4:] if lines[i].startswith("    ") else lines[i].strip())
            i += 1
        default: list[str] = []
        text: list[str] = []
        in_default = False
        for line in body:
            found = re.match(r"^\s*(?:\*default\*|Default):\s*(.*)$", line)
            if found:
                in_default = True
                default.append(found.group(1))
            elif in_default and line.strip():
                default.append(line.strip())
            else:
                in_default = False
                text.append(line)
        entry = {"type": kind, "source": "docs"}
        if default:
            entry["default"] = clean(" ".join(default)).strip()
        description = markdown(text)
        if description:
            entry["doc"] = description
        options = re.match(r"^\(?([\w-]+(?:/[\w-]+)+)\)?$", match.group(3).strip())
        listed = re.search(r"^values: ([\w-]+(?:/[\w-]+)+)\s*$", "\n".join(text), re.M)
        if options or listed:
            entry["options"] = (options or listed).group(1).split("/")
        for name in expand(match.group(1).replace("\\", "")):
            old = tags.get(name.lower())
            if old is None or len(old.get("doc", "")) < len(description):
                tags[name.lower()] = {"name": name, **entry}
    return tags


# --- Fortran source --------------------------------------------------------


def join_source(path: Path) -> str:
    """Drop comments and join continuation lines."""
    kept = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        out, quote = "", ""
        for char in line:
            if quote:
                quote = "" if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char == "!":
                break
            out += char
        kept.append(out.rstrip())
    return re.sub(r"&\s*\n\s*&?", " ", "\n".join(kept))


def arguments(text: str, start: int) -> list[str]:
    """Split the argument list whose opening bracket ends at `start`."""
    args, depth, quote, current = [], 1, "", ""
    for char in text[start:]:
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                break
        elif char == "," and depth == 1:
            args.append(current.strip())
            current = ""
            continue
        current += char
    return args + [current.strip()]


def tidy_default(value: str) -> str | None:
    if value.lower() in CONSTANTS:
        return CONSTANTS[value.lower()]
    if value[:1] in "'\"":
        return value[1:-1].strip() or None
    number = re.fullmatch(r"(-?[\d.]+(?:[ed][+-]?\d+)?)(_double)?", value, re.I)
    return number.group(1) if number else None


def read_source(folder: Path, origin: str) -> dict[str, dict]:
    tags: dict[str, dict] = {}
    call = re.compile(r"\bfdf_(boolean|integer|double|string|block|defined)\s*\(", re.I)
    for path in sorted(folder.glob("*.f90")):
        if path.name == "input_module.f90":
            continue
        text = join_source(path)
        for match in call.finditer(text):
            args = arguments(text, match.end())
            kind = CALL_TYPES[match.group(1).lower()]
            entry: dict = {"type": kind, "source": origin}
            if kind == "string":
                if args[0].isdigit():
                    entry["length"] = int(args[0])
                args = args[1:]
            if not args or args[0][:1] not in "'\"" or not args[0]:
                continue  # label held in a variable, e.g. a species block
            name = args[0][1:-1].strip()
            default = tidy_default(args[1]) if len(args) > 1 else None
            if default is not None:
                entry["default"] = default
            old = tags.get(name.lower())
            if old is None or old["type"] == "presence":
                tags[name.lower()] = {"name": name, **entry}
            elif kind != "presence" and old.get("default") != entry.get("default"):
                old.pop("default", None)  # default depends on other settings
    return tags


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    docs = read_docs(root / "docs" / "input_tags.rst")
    code = read_source(root / "tools" / "PostProcessing", "post-processing")
    code.update(read_source(root / "src", "source"))

    tags = dict(docs)
    for key, entry in code.items():
        if key not in tags:
            tags[key] = entry
            continue
        if "length" in entry:
            tags[key]["length"] = entry["length"]
        if tags[key]["type"] != entry["type"] and entry["type"] != "presence":
            print(f"type differs: {entry['name']}: docs {tags[key]['type']}, source {entry['type']}")

    out = Path(__file__).resolve().parent.parent / "data" / "tags.json"
    ordered = {}
    for key in sorted(tags):
        entry = dict(tags[key])
        ordered[entry.pop("name")] = entry
    out.write_text(json.dumps({"tags": ordered}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    documented = sum(e["source"] == "docs" for e in ordered.values())
    print(f"{len(ordered)} tags written: {documented} documented, {len(ordered) - documented} from source only")
    only = sorted(e["name"] for k, e in docs.items() if k not in code)
    if only:
        print("documented but never read by the source:", ", ".join(only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
