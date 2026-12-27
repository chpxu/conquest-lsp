import os
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from urllib.request import url2pathname


def uri_to_path(uri: str) -> Path | None:
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return None
    return Path(
        os.path.abspath(
            url2pathname(unquote(parsed.path) if os.name != "nt" else parsed.path)
        )
    )


def path_to_uri(path: Path) -> str:
    return "file://" + quote(str(path))


def to_utf16(line: str, index: int) -> int:
    return len(line[:index].encode("utf-16-le", "surrogatepass")) // 2


def from_utf16(line: str, units: int) -> int:
    return len(
        line.encode("utf-16-le", "surrogatepass")[: units * 2].decode(
            "utf-16-le", "ignore"
        )
    )
