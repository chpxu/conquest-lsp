#!/usr/bin/env python3
"""
Entrypoint for the Conquest LSP.
"""
from __future__ import annotations

import sys
from pathlib import Path
from conquest_lsp.char import path_to_uri
from conquest_lsp.globals import ERROR
from conquest_lsp.server import Server, Workspace 
from conquest_lsp.tags import TagDatabase

LEVELS = {1: "error", 2: "warning", 3: "info", 4: "hint"}


def check(names: list[str]) -> int:
    workspace = Workspace(TagDatabase())
    failed = False
    for name in names:
        path = Path(name).absolute()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            print(f"{name}: error: {error.strerror}")
            failed = True
            continue
        uri = path_to_uri(path)
        workspace.open = {uri: ("", text)}
        for d in workspace.diagnose(uri):
            print(f"{name}:{d.line + 1}:{d.start + 1}: {LEVELS[d.severity]}: {d.message}")
            failed |= d.severity == ERROR
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        sys.exit(check(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] != "--stdio":
        print(__doc__)
        sys.exit(2)
    sys.exit(Server(sys.stdin.buffer, sys.stdout.buffer).run())
