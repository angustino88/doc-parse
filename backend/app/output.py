"""Writes what was read as files, and reads them again for the page and the documents."""

import hashlib
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import orjson

from app.parsing.configuration import Configuration
from app.parsing.expression import fits
from app.parsing.tables import Table

FORMAT = 4  # of what is written here. Results with another one are read again


def _write(path: Path, data: object) -> None:
    try:
        path.write_bytes(orjson.dumps(data))
    except TypeError:  # one value that is too large must not cost the whole variant
        path.write_bytes(orjson.dumps(_without_too_large(data)))


def _without_too_large(data: object) -> object:
    """Those are None, as every value that is not known. The text of the code is still there."""
    if isinstance(data, dict):
        return {key: _without_too_large(value) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [_without_too_large(value) for value in data]
    return None if isinstance(data, int) and not fits(data) else data


def read_json(path: Path):
    return orjson.loads(path.read_bytes())


def table_data(table: Table) -> list[dict]:
    rows = []
    for row in table.rows:
        entry = {"i": row.index, "n": row.name, "l": row.line, "c": row.cells}
        for key, value in (("m", row.more), ("k", row.kind), ("a", row.array), ("o", row.origins)):
            if value:
                entry[key] = value
        rows.append(entry)
    return rows


def connections(result: Configuration) -> dict[str, dict[str, list]]:
    """For each row, by "table number:row": the objects that it is about, and who points to it."""
    numbers = {table.id: i for i, table in enumerate(result.tables)}
    found: dict[str, dict[str, list]] = {}
    for number, table in enumerate(result.tables):
        for place, row in enumerate(table.rows):
            for group, origin in zip(table.groups, row.origins):
                if group.own and origin and origin[0] in numbers:
                    key = f"{numbers[origin[0]]}:{origin[1]}"
                    entry = found.setdefault(key, {}).setdefault("objects", [])
                    if [number, place] not in entry:
                        entry.append([number, place])
            if table.kind == "view":
                continue  # it only repeats what other tables say
            for column, cell in enumerate(row.cells):
                if cell and (target := cell.get("to")) and target[0] in numbers:
                    key = f"{numbers[target[0]]}:{target[1]}"
                    entry = found.setdefault(key, {}).setdefault("used", [])
                    entry.append([number, place, column])
    return found


def save(result: Configuration, root: Path, folder: Path) -> dict:
    """`root` has the source files. Returns what the list of variants shows."""
    (folder / "tables").mkdir(parents=True)
    tables, names = [], []
    for number, table in enumerate(result.tables):
        _write(folder / "tables" / f"{number}.json", table_data(table))
        tables.append(
            {
                "id": table.id, "module": table.module, "symbol": table.symbol,
                "kind": table.kind, "type": table.ctype, "file": table.file, "line": table.line,
                "title": table.title, "rows": len(table.rows), "problems": table.problems,
                "columns": [asdict(c) for c in table.columns],
                "groups": [asdict(g) for g in table.groups],
                "arrays": sum(1 for _ in table.arrays) if table.title else 0,
                "named": any(r.name for r in table.rows), "second": any(r.more for r in table.rows),
            }
        )  # fmt: skip
        names += [[number, i, r.name] for i, r in enumerate(table.rows) if r.name]
    files = []
    for module in result.modules:
        for path in module.files:
            data = (root / path).read_bytes()
            files.append(
                {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
    states = [check.state for check in result.checks]
    summary = {
        "files": result.files,
        "modules": sum(m.configured for m in result.modules),
        "tables": len(tables),
        "rows": sum(t["rows"] for t in tables),
        "checks": {state: states.count(state) for state in ("ok", "failed", "skipped")},
        "problems": sum(d["level"] != "info" for d in result.diagnostics),
    }
    _write(folder / "names.json", names)
    _write(folder / "connections.json", connections(result))
    _write(folder / "paths.json", result.paths)
    _write(folder / "macros.json", result.macros)
    _write(folder / "diagnostics.json", result.diagnostics)
    _write(
        folder / "index.json",
        {
            "variant": result.variant.as_dict(),
            "summary": summary,
            "modules": [asdict(m) for m in result.modules],
            "tables": tables,
            "checks": [asdict(c) for c in result.checks],
            "source_files": files,
        },
    )  # fmt: skip
    return summary


class Result:
    """What was read of one variant."""

    def __init__(self, folder: Path, source: Path | None = None):
        self.folder = folder
        # The folder with the source files of the project
        self.source = source or folder.parent.parent / "source"
        self.index = _cached(folder / "index.json")
        self.numbers = {t["id"]: i for i, t in enumerate(self.index["tables"])}

    @property
    def key(self) -> tuple[Path, Path, int]:
        """Another one after the variant was read again."""
        return self.folder, self.source, (self.folder / "index.json").stat().st_mtime_ns

    def rows(self, table_id: str) -> list[dict]:
        return _cached(self.folder / "tables" / f"{self.numbers[table_id]}.json")

    def rows_once(self, table_id: str) -> list[dict]:
        """For documents, which go through all tables: this would only push others out."""
        return read_json(self.folder / "tables" / f"{self.numbers[table_id]}.json")

    @property
    def macros(self) -> list[dict]:
        return _cached(self.folder / "macros.json")

    @property
    def diagnostics(self) -> list[dict]:
        return _cached(self.folder / "diagnostics.json")

    @property
    def connections(self) -> dict[str, dict[str, list]]:
        return _cached(self.folder / "connections.json")

    @property
    def paths(self) -> list[str]:
        return _cached(self.folder / "paths.json")

    @property
    def names(self) -> list[list]:
        return _cached(self.folder / "names.json")


def _cached(path: Path):
    return _load(path, path.stat().st_mtime_ns)


@lru_cache(maxsize=48)
def _load(path: Path, _changed: int):
    return read_json(path)
