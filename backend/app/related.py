"""What is connected with one row, and all places in the files that have the name of an object."""

import re
from pathlib import Path

from app.output import Result
from app.parsing.objects import spelling

MOST_USES = 200
MOST_PLACES = 300
_WORD = re.compile(rb"\w+")


def related(result: Result, table_id: str, position: int) -> dict:
    """The objects that a row is about, and the values elsewhere that point to it."""
    tables = result.index["tables"]
    table, row = tables[result.numbers[table_id]], result.rows(table_id)[position]
    own = [(result.numbers[table_id], position)]
    if table["groups"]:
        origins = zip(table["groups"], row.get("o", ()))
        own = [
            (result.numbers[o[0]], o[1]) for g, o in origins if g["own"] and o and o[0]
        ]  # fmt: skip
    objects, used, seen = [], [], set()
    for number, place in own:
        entry = result.connections.get(f"{number}:{place}", {})
        if not table["groups"]:
            objects += [
                {"table": tables[n]["id"], "row": p, "name": result.rows(tables[n]["id"])[p]["n"]}
                for n, p in entry.get("objects", ())
            ]
        for source, source_row, column in entry.get("used", ()):
            # The parts of one object also point to each other
            if (source, source_row) in own or (source, source_row, column) in seen:
                continue
            seen.add((source, source_row, column))
            used.append((source, source_row, column))
    shown = []
    for source, source_row, column in used[:MOST_USES]:
        about = tables[source]
        found = result.rows(about["id"])[source_row]
        holders = result.connections.get(f"{source}:{source_row}", {}).get("objects", ())
        shown.append({
            "table": about["id"], "row": source_row, "name": found["n"], "index": found["i"],
            "column": about["columns"][column]["name"], "file": about["file"], "line": found["l"],
            "objects": [
                {"table": tables[n]["id"], "row": p,
                 "name": result.rows(tables[n]["id"])[p]["n"]} for n, p in holders
            ],
        })  # fmt: skip
    return {"objects": objects, "used": shown, "used_total": len(used)}


def places(result: Result, root: Path, table_id: str, position: int) -> dict:
    """Each line of all files with the name in it, in every spelling: in code and comments too."""
    rows = result.rows(table_id)
    name = spelling(rows[position]["n"])
    if len(name) < 3:
        return {"name": name, "total": 0, "files": []}
    # "Timeout" is also the end of "Sensor_Timeout", which is another object
    longer = {
        other.encode() for row in rows
        if (other := spelling(row["n"])) != name and name in other
    }  # fmt: skip
    wanted = name.encode()
    files, total = [], 0
    for path in result.paths:
        data = (root / path).read_bytes()
        upper = data.upper()
        lines, start, line, counted = [], 0, 1, 0
        while (at := upper.find(wanted, start)) >= 0:
            end = upper.find(b"\n", at)
            end = len(upper) if end < 0 else end
            first = upper.rfind(b"\n", 0, at) + 1
            if any(_means(word, wanted, longer) for word in _WORD.findall(upper[first:end])):
                line += upper.count(b"\n", counted, first)
                counted = first
                total += 1
                if len(lines) < 50 and total <= MOST_PLACES:
                    text = data[first:end].decode("utf-8", "replace").strip()
                    lines.append({"line": line, "text": text[:300]})
            start = end
        if lines:
            files.append({"file": path, "lines": lines})
    return {"name": name, "total": total, "files": files}


def _means(word: bytes, name: bytes, longer: set[bytes]) -> bool:
    """A word that is the name, or has it with something before or after it: DEM_IDX_<name>."""
    if name not in word:
        return False
    at = word.find(name)
    before, after = word[:at], word[at + len(name) :]
    if before and not before.endswith(b"_") or after and not after.startswith(b"_"):
        return False
    return not any(other in word for other in longer)
