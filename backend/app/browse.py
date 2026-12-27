"""The source files as they are: to read them, to search in them, and what each line is about."""

import re
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

from app.errors import ToolError
from app.output import Result
from app.parsing.source import SourceFile

MOST_FOUND = 500
MOST_IN_FILE = 50  # so that one file does not hide all others
LONGEST_LINE = 2000
_CACHED_BYTES = 20_000_000  # larger files are read each time
_SPAN = 200  # lines that one row of a table can have at most


def files(result: Result) -> list[dict]:
    modules = {path: m["name"] for m in result.index["modules"] for path in m["files"]}
    return [
        {"path": path, "module": modules.get(path, ""), "bytes": size(result.source / path)}
        for path in result.paths
    ]


def size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def lines_of(root: Path, file: str) -> list[str]:
    path = (root / file).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ToolError("This file is not in the project.", 404)
    stat = path.stat()
    if stat.st_size > _CACHED_BYTES:
        return _read(root, file)
    return _cached(root, file, stat.st_mtime_ns)


def _read(root: Path, file: str) -> list[str]:
    return SourceFile(root, file).text.split("\n")


@lru_cache(maxsize=8)
def _cached(root: Path, file: str, _changed: int) -> list[str]:
    return _read(root, file)


def window(result: Result, file: str, first: int, count: int) -> dict:
    """Some lines of a file, and the objects that begin there."""
    lines = lines_of(result.source, file)
    some = lines[first - 1 : first - 1 + count]
    return {
        "file": file, "first": first, "total": len(lines),
        "lines": [text[:LONGEST_LINE] for text in some],
        "about": about(result, file, range(first, first + len(some)), begins=True),
    }  # fmt: skip


def about(result: Result, file: str, lines, begins: bool = False) -> dict[int, list[dict]]:
    """What the lines say something about: objects such as an event, else the row of the table."""
    tables, found = result.index["tables"], {}
    for number, table in enumerate(tables):
        if table["file"] != file or table["kind"] in ("view", "report"):
            continue
        rows = result.rows(table["id"])
        starts = sorted((row["l"], place) for place, row in enumerate(rows) if row["l"] > 0)
        numbers = [line for line, _ in starts]
        for line in lines:
            at = bisect_right(numbers, line) - 1
            if at < 0 or (numbers[at] != line and (begins or not _inside(numbers, at, line))):
                continue
            place = starts[at][1]
            objects = result.connections.get(f"{number}:{place}", {}).get("objects", ())
            things = [(tables[n]["id"], p) for n, p in objects] or [(table["id"], place)]
            for id, position in things:
                name = result.rows(id)[position]["n"]
                thing = {"table": id, "row": position, "name": name}
                if name and thing not in found.setdefault(line, []):
                    found[line].append(thing)
    for line, things in _defines(result, file, set(lines)).items():
        found.setdefault(line, []).extend(t for t in things if t not in found[line])
    return {line: things for line, things in found.items() if things}


def _defines(result: Result, file: str, lines: set[int]) -> dict[int, list[dict]]:
    """A define such as the number of an event is in no table, but the event knows its line."""
    found: dict[int, list[dict]] = {}
    for table in result.index["tables"]:
        own = [i for i, g in enumerate(table["groups"]) if g["own"] and g["symbol"].endswith("…")]
        for place, row in enumerate(result.rows(table["id"]) if own else ()):
            for i in own:
                origin = row["o"][i]
                if origin and origin[2] == file and origin[3] in lines:
                    thing = {"table": table["id"], "row": place, "name": row["n"]}
                    found.setdefault(origin[3], []).append(thing)
    return found


def _inside(starts: list[int], at: int, line: int) -> bool:
    """A row can go over several lines, until the next one begins. After the last one is no row."""
    return at + 1 < len(starts) and line - starts[at] < _SPAN


def find(result: Result, words: str, file: str = "") -> dict:
    """Each line with this text, in one file or in all of them. Capital letters do not matter."""
    wanted = re.compile(re.escape(words.encode()), re.I)
    if file and file not in result.paths:
        raise ToolError("This file is not in the variant.", 404)
    most = MOST_FOUND if file else MOST_IN_FILE
    found, total, listed = [], 0, 0
    for path in [file] if file else result.paths:
        source = result.source / path
        data = source.read_bytes() if source.is_file() else b""
        if not wanted.search(data):
            continue
        lines, count = [], 0
        for number, text in enumerate(data.replace(b"\r\n", b"\n").split(b"\n"), 1):
            if wanted.search(text):
                count += 1
                if len(lines) < most and listed < MOST_FOUND:
                    listed += 1
                    lines.append(
                        {"line": number, "text": text.decode("utf-8", "replace").strip()[:300]}
                    )
        total += count
        found.append({"file": path, "total": count, "lines": lines})
    return {"total": total, "files": found}
