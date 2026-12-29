"""CONQUEST language server.

conquest-lsp                  run the server on stdin/stdout
conquest-lsp --check FILE...  print diagnostics, exit 1 on any error
conquest-lsp --version        print the version
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from . import __version__
from .char import path_to_uri
from .globals import ERROR
from .server import Server, Workspace
from .tags import TagDatabase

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
            print(
                f"{name}:{d.line + 1}:{d.start + 1}: {LEVELS[d.severity]}: {d.message}"
            )
            failed |= d.severity == ERROR
    return 1 if failed else 0


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--check"]:
        return check(args[1:])
    if args == ["--version"]:
        print(__version__)
        return 0
    if args and args != ["--stdio"]:
        print(__doc__)
        return 2
    logging.basicConfig(format="%(levelname)s: %(message)s")
    return Server(sys.stdin.buffer, sys.stdout.buffer).run()


if __name__ == "__main__":
    sys.exit(main())
