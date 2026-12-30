from __future__ import annotations

import json
import logging
import os
import queue
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from . import __version__
from .char import from_utf16, to_utf16, uri_to_path
from .check_coords import CoordContext, check_coords
from .check_input import coord_context, coord_path
from .check_ion_input import (
    IonInputChecker,
    IonTagDatabase,
    hover_ion,
    is_ion_input,
    parse_ion_input,
)
from .check_process import ProcessChecker
from .features import complete_input, describe, detail, hover_coords, hover_input
from .globals import Diagnostic
from .parser import InputFile, parse_input, split_lines
from .read_ion import IonCache
from .tags import TagDatabase

METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32601, -32602, -32603
MAX_DIAGNOSTICS = 200
INPUT_NAME = "conquest_input"
logger = logging.getLogger(__name__)


# https://realpython.com/ref/best-practices/exception-handling/
class InvalidParams(Exception):
    """The editor sent a request that cannot be handled by conquest-lsp"""


class Workspace:
    def __init__(self, db: TagDatabase):
        self.db: TagDatabase = db
        self.ion_db: IonTagDatabase = IonTagDatabase()
        self.open: dict[str, tuple[str, str]] = {}
        self.ions: dict[str, IonCache] = {}

    def read(self, path: Path) -> str | None:
        path = Path(os.path.abspath(path))
        for uri, (_, text) in self.open.items():
            if uri_to_path(uri) == path:
                return text
        try:
            return (
                path.read_text(encoding="utf-8", errors="replace")
                if path.is_file()
                else None
            )
        except OSError:
            return None

    def is_input(self, uri: str) -> bool:
        path = uri_to_path(uri)
        name = path.name if path else uri.rsplit("/", 1)[-1]
        if name.lower().startswith(INPUT_NAME):
            return True
        return self.open.get(uri, ("", ""))[0] == "conquest"

    def is_ion(self, uri: str) -> bool:
        path = uri_to_path(uri)
        name = path.name if path else uri.rsplit("/", 1)[-1]
        return is_ion_input(name, self.open.get(uri, ("", ""))[0])

    def input_for(self, path: Path) -> InputFile | None:
        """The Conquest_input that names this coordinate file."""
        fallback = None
        for folder in (path.parent, path.parent.parent):
            names = {p for p in map(uri_to_path, self.open) if p and p.parent == folder}
            try:
                names.update(folder.iterdir())
            except OSError:
                pass
            for candidate in sorted(
                p for p in names if p.name.lower().startswith(INPUT_NAME)
            ):
                text = self.read(candidate)
                if text is None:
                    continue
                doc = parse_input(text)
                target = coord_path(doc, folder)
                if target and os.path.abspath(target) == str(path):
                    return doc
                if folder == path.parent and candidate.name.lower() == INPUT_NAME:
                    fallback = doc  # e.g. coord_next.dat, written by a CONQUEST run
        return fallback

    def context(self, path: Path | None) -> CoordContext:
        doc = self.input_for(path) if path else None
        return coord_context(doc, self.db) if doc else CoordContext()

    def diagnose(self, uri: str) -> list[Diagnostic]:
        text = self.open[uri][1]
        path = uri_to_path(uri)
        if self.is_ion(uri):
            found = IonInputChecker(
                parse_ion_input(text),
                self.ion_db,
                path.parent if path else None,
                self.read,
            ).run()
        elif self.is_input(uri):
            found = ProcessChecker(
                parse_input(text),
                self.db,
                path.parent if path else None,
                self.read,
                self.ions.setdefault(uri, IonCache()),
            ).run()
        else:
            found = check_coords(text, self.context(path))
        return sorted(found, key=lambda d: (d.line, d.start))


class Server:
    def __init__(self, reader: BinaryIO, writer: BinaryIO):
        self.reader: BinaryIO = reader
        self.writer: BinaryIO = writer
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.workspace = Workspace(TagDatabase())
        self.snippets: bool = False
        self.stale: bool = False
        self.shutdown: bool = False
        self.handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "initialize": self.initialize,
            "shutdown": self.on_shutdown,
            "textDocument/didOpen": self.did_open,
            "textDocument/didChange": self.did_change,
            "textDocument/didSave": self.did_save,
            "textDocument/didClose": self.did_close,
            "textDocument/completion": self.completion,
            "textDocument/hover": self.hover,
        }

    def read_messages(self) -> None:
        try:
            while True:
                length = None
                while True:
                    header = self.reader.readline()
                    if not header:
                        return
                    if not header.strip():
                        break
                    name, _, value = header.decode("ascii", "replace").partition(":")
                    if name.strip().lower() == "content-length":
                        length = int(value)
                if length is not None:
                    message = json.loads(self.reader.read(length))
                    self.inbox.put(message)
                    if message.get("method") == "exit":
                        return
        except (OSError, ValueError):
            logger.error("server/read_messages: error in reading JSON tags")
        finally:
            self.inbox.put(None)

    def send(self, message: dict[str, Any]) -> None:
        body = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode(
            "utf-8"
        )
        _ = self.writer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.writer.flush()

    def run(self) -> int:
        threading.Thread(target=self.read_messages, daemon=True).start()
        while True:
            # Batch calls
            if self.stale and self.inbox.empty():
                self.stale = False
                self.publish_all()
            message = self.inbox.get()
            if message is None or message.get("method") == "exit":
                return 0 if self.shutdown else 1
            self.dispatch(message)

    def dispatch(self, message: dict[str, Any]) -> None:
        method, ident = message.get("method"), message.get("id")
        if method is None:
            return
        handler = self.handlers.get(method)
        if handler is None:
            if ident is not None:
                self.send(
                    {
                        "id": ident,
                        "error": {
                            "code": METHOD_NOT_FOUND,
                            "message": f"Unsupported method: {method}",
                        },
                    }
                )
            return
        try:
            reply = {"result": handler(message.get("params") or {})}
        except InvalidParams as error:
            logger.warning("%s: %s", method, error)
            reply = {"error": {"code": INVALID_PARAMS, "message": str(error)}}
        except Exception as error:  # a bug in one request must not stop the server
            logger.exception("%s failed", method)
            reply = {"error": {"code": INTERNAL_ERROR, "message": repr(error)}}
        if ident is not None:
            self.send({"id": ident, **reply})

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        support = (
            params.get("capabilities", {}).get("textDocument", {}).get("completion", {})
        )
        self.snippets = bool(support.get("completionItem", {}).get("snippetSupport"))
        extra = (params.get("initializationOptions") or {}).get("extraTags") or []
        paths = [
            Path(p).expanduser() for p in ([extra] if isinstance(extra, str) else extra)
        ]
        if paths:
            try:
                self.workspace.db = TagDatabase(paths)
            except (OSError, ValueError, KeyError) as error:
                self.send(
                    {
                        "method": "window/showMessage",
                        "params": {
                            "type": 1,
                            "message": f"conquest: could not load extra tags: {error}",
                        },
                    }
                )
        return {
            "capabilities": {
                "positionEncoding": "utf-16",
                "textDocumentSync": {"openClose": True, "change": 1, "save": True},
                "completionProvider": {"triggerCharacters": [".", "%", " "]},
                "hoverProvider": True,
            },
            "serverInfo": {"name": "conquest-lsp", "version": __version__},
        }

    def on_shutdown(self, _params: dict[str, Any]) -> None:
        self.shutdown = True

    def did_open(self, params: dict) -> None:
        doc = params["textDocument"]
        self.workspace.open[doc["uri"]] = (doc.get("languageId", ""), doc["text"])
        self.stale = True

    def did_change(self, params: dict) -> None:
        uri = params["textDocument"]["uri"]
        language = self.workspace.open.get(uri, ("", ""))[0]
        self.workspace.open[uri] = (language, params["contentChanges"][-1]["text"])
        self.stale = True

    def did_save(self, _params: dict) -> None:
        self.stale = True

    def did_close(self, params: dict) -> None:
        uri = params["textDocument"]["uri"]
        self.workspace.open.pop(uri, None)
        self.workspace.ions.pop(uri, None)
        self.send(
            {
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": []},
            }
        )
        self.stale = True

    def publish_all(self) -> None:
        # The two files are checked against each other, so refresh both
        for uri in list(self.workspace.open):
            try:
                self.publish(uri)
            except Exception:
                logger.exception("server/publish_all: could not check %s", uri)

    def publish(self, uri: str) -> None:
        lines = split_lines(self.workspace.open[uri][1])

        def span(line: int, start: int, end: int) -> dict:
            text = lines[line] if line < len(lines) else ""
            return {
                "start": {"line": line, "character": to_utf16(text, start)},
                "end": {"line": line, "character": to_utf16(text, end)},
            }

        items = []
        for d in self.workspace.diagnose(uri)[:MAX_DIAGNOSTICS]:
            item = {
                "range": span(d.line, d.start, d.end),
                "severity": d.severity,
                "source": "conquest",
                "code": d.code,
                "message": d.message,
            }
            if d.related_line is not None:
                place = span(d.related_line, 0, len(lines[d.related_line]))
                item["relatedInformation"] = [
                    {
                        "location": {"uri": uri, "range": place},
                        "message": "First occurrence",
                    }
                ]
            items.append(item)
        self.send(
            {
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": items},
            }
        )

    def locate(self, params: dict) -> tuple[str, str, int, int]:
        try:
            uri = params["textDocument"]["uri"]
            line = params["position"]["line"]
            character = params["position"]["character"]
        except (KeyError, TypeError) as error:
            raise InvalidParams(
                f"server/Server.locate: missing or malformed field: {error}"
            ) from error
        if uri not in self.workspace.open:
            raise InvalidParams(f"server/Server.locate: file is not open: {uri}")

        text = self.workspace.open[uri][1]
        lines = split_lines(text)
        content = lines[line] if line < len(lines) else ""
        return uri, text, line, from_utf16(content, character)

    def completion(self, params: dict) -> dict:
        uri, text, line, column = self.locate(params)
        doc: InputFile
        db: TagDatabase
        if self.workspace.is_ion(uri):
            doc, db = parse_ion_input(text), self.workspace.ion_db
        elif self.workspace.is_input(uri):
            doc, db = parse_input(text), self.workspace.db
        else:
            return {"isIncomplete": False, "items": []}
        path = uri_to_path(uri)
        content = doc.lines[line] if line < len(doc.lines) else ""
        items = []
        for found in complete_input(
            doc,
            db,
            path.parent if path else None,
            line,
            column,
            self.snippets,
        ):
            start, end = found.pop("range")
            tag, snippet = found.pop("tag", None), found.pop("snippet", None)
            item = {**found, "filterText": found["label"]}
            if tag:
                item["detail"] = detail(tag)
                item["documentation"] = {"kind": "markdown", "value": describe(tag)}
            item["insertTextFormat"] = 2 if snippet else 1
            item["textEdit"] = {
                "newText": snippet or found["label"],
                "range": {
                    "start": {"line": line, "character": to_utf16(content, start)},
                    "end": {"line": line, "character": to_utf16(content, end)},
                },
            }
            items.append(item)
        return {"isIncomplete": True, "items": items}

    def hover(self, params: dict) -> dict | None:
        uri, text, line, column = self.locate(params)
        if self.workspace.is_ion(uri):
            found = hover_ion(
                parse_ion_input(text), self.workspace.ion_db, line, column
            )
        elif self.workspace.is_input(uri):
            found = hover_input(parse_input(text), self.workspace.db, line, column)
        else:
            found = hover_coords(
                text, self.workspace.context(uri_to_path(uri)), line, column
            )
        return {"contents": {"kind": "markdown", "value": found}} if found else None
