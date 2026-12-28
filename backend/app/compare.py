"""What is different in two variants, of one project or of two uploads.

Objects are found again by their name. One more event in the middle moves the numbers of all that
come after it, so a number that only says which row it is does not count as a change.

What is left on both sides can be one object with another name. It counts as renamed if it still has
a number that nothing else has, such as its DTC code, or if both its name and its values are close.
"""

import hashlib
import re
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import orjson

from app.output import Result
from app.parsing.objects import spelling

MOST_MACROS = 5000
MOST_TEXT = 300
STATES = ("changed", "renamed", "new", "gone")
# Defines that number things: another value only says that something came before it
_NUMBERS = re.compile(r"Conf_|IDX_")
_PLACES = {"DEM_DEBPARAM_IDX"}  # columns with only such a number, without its name

# What an object keeps when somebody gives it another name. The first one must be there
_IDENTITY = {
    "Overview.DTCs": ("DTC code",),
    "Overview.CAN_receive": ("CAN ID", "ID type", "Controller"),
    "Overview.CAN_send": ("CAN ID", "ID type", "Controller"),
    "Overview.NVRAM_blocks": ("Persistent ID",),
}
_CLOSE_NAME, _CLOSE_VALUES = 0.75, 0.8  # without such a number, both have to be so much the same
_FEWEST_VALUES = 3  # less says nothing: many objects have the same two settings
_MOST_PAIRS = 20_000  # of names to look at. With more, whole parts of the project are different


def summary(one: Result, two: Result, most: int | None = MOST_MACROS) -> dict:
    """Objects, sizes of tables, and settings that are not the same."""
    sizes = [
        {t["id"]: t["rows"] for t in r.index["tables"] if t["kind"] != "report"} for r in (one, two)
    ]
    tables = [
        {"id": id, "a": sizes[0].get(id), "b": sizes[1].get(id)}
        for id in {**sizes[0], **sizes[1]}
    ]  # fmt: skip
    kinds = {t["id"]: t["title"] for r in (one, two) for t in r.index["tables"] if t["groups"]}
    objects = []
    for id, title in kinds.items():
        found, missing = differences(one, two, id)
        states = [entry["state"] for entry in found]
        objects.append({
            "id": id, "title": title, "missing": missing,
            "same": sizes[0].get(id, 0)
            - sum(states.count(state) for state in ("changed", "renamed", "gone")),
            **{state: states.count(state) for state in STATES},
        })  # fmt: skip
    settings = [_settings(r) for r in (one, two)]
    macros = [
        {
            "module": key[0], "name": key[1], "a": settings[0].get(key), "b": settings[1].get(key),
            "print": _hash([key, settings[0].get(key), settings[1].get(key)]),
        }
        for key in {**settings[0], **settings[1]}
        if settings[0].get(key) != settings[1].get(key)
    ]  # fmt: skip
    return {
        "objects": objects, "tables": tables,
        "macros": macros[:most], "macros_total": len(macros),
    }  # fmt: skip


def _settings(result: Result) -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for macro in result.macros:
        if macro["kind"] in ("switch", "value", "empty"):
            value = macro.get("value", macro["raw"])
            text = macro["raw"] if macro["kind"] == "switch" else str(value)
            found.setdefault((macro["module"], macro["name"]), text or "defined")
    return found


def differences(one: Result, two: Result, id: str) -> tuple[list[dict], list[dict]]:
    """The objects of one kind that differ, and the places that only one of the two has.

    These places are not compared: a file that was not uploaded is no change of each event.
    """
    return _differences(one.key, two.key, id)


@lru_cache(maxsize=24)  # the page asks for each part and each filter again
def _differences(
    one: tuple[Path, Path, int], two: tuple[Path, Path, int], id: str
) -> tuple[list[dict], list[dict]]:  # fmt: skip
    sides = [_Side(Result(folder, source), id) for folder, source, _changed in (one, two)]
    a, b = sides
    keys = list({**a.columns, **b.columns})
    missing, compared = {}, []
    for symbol, name in keys:
        there = [side.has(symbol) for side in sides]
        if all(there):
            if name not in _PLACES and not (a.own_number(symbol, name, b)):
                compared.append((symbol, name))
        elif any(there):
            missing[symbol] = {"symbol": symbol, "only": "a" if there[0] else "b"}
    found: dict[str, list[dict]] = {state: [] for state in STATES}
    for key, place in a.places.items():
        if key in b.places:
            other = b.places[key]
            if changes := _changes(place, other, compared, sides):
                found["changed"].append(
                    _entry("changed", key, a.label(place), place, other, changes)
                )
    gone = {key: place for key, place in a.places.items() if key not in b.places}
    new = {key: place for key, place in b.places.items() if key not in a.places}
    renamed = _renamed(id, gone, new, compared, sides)
    for key, place in gone.items():
        if key in renamed:
            to, why = renamed[key]
            other = new.pop(to)
            changes = _changes(place, other, compared, sides)
            found["renamed"].append(
                _entry("renamed", to, a.label(place), place, other, changes)
                | {"to": b.label(other), "why": why}
            )
        else:
            found["gone"].append(_entry("gone", key, a.label(place), place, None, []))
    found["new"] = [
        _entry("new", key, b.label(place), None, place, []) for key, place in new.items()
    ]  # fmt: skip
    entries = [entry for state in STATES for entry in found[state]]
    for entry in entries:
        entry["print"] = _hash(
            [side.values(entry[name], compared) for side, name in ((a, "a"), (b, "b"))]
        )
    return entries, list(missing.values())


def _hash(values: list) -> str:
    """The print of a difference: a review is only for the one that somebody has seen."""
    return hashlib.sha256(orjson.dumps(values, default=str)).hexdigest()[:16]


type _Key = tuple[str, str, int]  # of an object: name, direction, and which one of these


def _entry(
    state: str, key: _Key, name: str, a: int | None, b: int | None, changes: list[dict]
) -> dict:  # fmt: skip
    subject = " ".join(str(part) for part in key if part)  # the same one after a refresh
    return {"state": state, "subject": subject, "name": name, "a": a, "b": b, "changes": changes}


def _changes(
    place: int, other: int, compared: list[tuple[str, str]], sides: list[_Side]
) -> list[dict]:  # fmt: skip
    a, b = sides
    changes = []
    for symbol, column in compared:
        cells = a.cell(place, symbol, column), b.cell(other, symbol, column)
        if not _same(*cells, sides):
            texts = [_text(cell) for cell in cells]
            if texts[0] == texts[1]:  # one name with two values
                texts = [f"{t} = {c.get('v')}" for t, c in zip(texts, cells) if c]
            changes.append({"symbol": symbol, "name": column, "a": texts[0], "b": texts[1]})
    return changes


def _renamed(
    id: str, gone: dict[_Key, int], new: dict[_Key, int],
    compared: list[tuple[str, str]], sides: list[_Side],
) -> dict[_Key, tuple[_Key, str]]:  # fmt: skip
    """The new name of an object that is gone, and why it is this one."""
    if not gone or not new:
        return {}
    found: dict[_Key, tuple[_Key, str]] = {}
    if columns := _IDENTITY.get(id):
        known = [side.identities(columns) for side in sides]
        # Two objects with the same number, also if one of them kept its name, prove nothing
        only = [Counter(k for k in side.values() if k) for side in known]
        by_identity = {known[1][place]: key for key, place in new.items()}
        for key, place in gone.items():
            identity = known[0][place]
            if identity in by_identity and only[0][identity] == only[1][identity] == 1:
                found[key] = by_identity[identity], f"same {columns[0]}"
    left = [key for key in gone if key not in found]
    taken = {to for to, _ in found.values()}
    return found | _close(
        {key: gone[key] for key in left}, {k: p for k, p in new.items() if k not in taken},
        compared, sides,
    )  # fmt: skip


def _close(
    gone: dict[_Key, int], new: dict[_Key, int], compared: list, sides: list[_Side]
) -> dict[_Key, tuple[_Key, str]]:  # fmt: skip
    """Pairs with a close name and close values, if neither of the two fits to a third one."""
    alike: dict[tuple, list[_Key]] = {}
    for key in gone:
        alike.setdefault(_numbered(key), []).append(key)
    if sum(len(alike.get(_numbered(key), ())) for key in new) > _MOST_PAIRS:
        return {}
    fits: list[tuple[_Key, _Key, str]] = []
    names = SequenceMatcher(autojunk=False)
    for other, place in new.items():
        names.set_seq2(other[0])  # it only looks through this one once
        for key in alike.get(_numbered(other), ()):
            names.set_seq1(key[0])
            if names.quick_ratio() < _CLOSE_NAME or names.ratio() < _CLOSE_NAME:
                continue
            same, all_values = _agreement(gone[key], place, compared, sides)
            if all_values >= _FEWEST_VALUES and same >= all_values * _CLOSE_VALUES:
                fits.append((key, other, f"close name, {same} of {all_values} values the same"))
    counts = Counter(a for a, _, _ in fits), Counter(b for _, b, _ in fits)
    return {a: (b, why) for a, b, why in fits if counts[0][a] == counts[1][b] == 1}


def _numbered(key: _Key) -> tuple:
    """Sensor_1 and Sensor_2 have a close name, but are two objects."""
    return key[1], *re.findall(r"\d+", key[0])


def _agreement(place: int, other: int, compared: list, sides: list[_Side]) -> tuple[int, int]:
    pairs = [(sides[0].cell(place, *c), sides[1].cell(other, *c)) for c in compared]
    pairs = [(x, y) for x, y in pairs if x is not None or y is not None]
    return sum(_same(x, y, sides) for x, y in pairs), len(pairs)


class _Side:
    """The objects of one kind in one variant."""

    def __init__(self, result: Result, id: str):
        self.result = result
        number = result.numbers.get(id)
        table = result.index["tables"][number] if number is not None else None
        self.rows = result.rows(id) if table else []
        self.columns: dict[tuple[str, str], int] = {}
        for i, column in enumerate(table["columns"] if table else ()):
            symbol = table["groups"][column["group"]]["symbol"]
            self.columns[symbol, column["name"].removeprefix(f"{symbol}.")] = i
        self.places: dict[tuple[str, str, int], int] = {}
        for place, row in enumerate(self.rows):
            name = spelling(row["n"]) if row["n"] else f"#{row['i']}"
            # One signal can be sent and received, and these are two objects
            direction, count = _text(self.cell(place, "", "Direction")) or "", 0
            while (name, direction, count) in self.places:
                count += 1
            self.places[name, direction, count] = place
        self._symbols = {t["symbol"] for t in result.index["tables"]}

    def has(self, symbol: str) -> bool:
        """An array that is there but not used by any object has no columns, and still is there."""
        if symbol.endswith("…"):
            prefix = symbol.removesuffix("…")
            return any(m["name"].startswith(prefix) for m in self.result.macros)
        return not symbol or symbol in self._symbols

    def cell(self, place: int, symbol: str, name: str) -> dict | None:
        column = self.columns.get((symbol, name))
        return self.rows[place]["c"][column] if column is not None else None

    def label(self, place: int) -> str:
        row = self.rows[place]
        return row["n"] or f"No. {row['i']}"

    def values(self, place: int | None, compared: list[tuple[str, str]]) -> list | None:
        """The name and all values, without numbers that only say what came before."""
        if place is None:
            return None
        return [self.rows[place]["n"], [self._stable(self.cell(place, *c)) for c in compared]]

    def _stable(self, cell: dict | None) -> object:
        """What _same looks at."""
        if cell is None:
            return None
        if "links" in cell:
            return sorted(cell["v"])
        if cell.get("s"):
            return [cell["r"], None if _NUMBERS.search(cell["r"]) else cell.get("v")]
        if "to" in cell and (name := self.target(cell)):
            return name
        return cell["r"] if cell.get("v") is None else cell["v"]

    def identities(self, columns: tuple[str, ...]) -> dict[int, tuple | None]:
        """For each object the values that it keeps with another name, if it has them."""
        found = {}
        for place in range(len(self.rows)):
            cells = [self.cell(place, "", column) for column in columns]
            values = tuple(cell.get("v") if cell else None for cell in cells)
            found[place] = values if values[0] is not None else None
        return found

    def own_number(self, symbol: str, name: str, other: _Side) -> bool:
        """If the column has the number of the object itself, for all objects of both variants."""
        return all(
            (cell := side.cell(place, symbol, name)) is None or cell.get("v") == row["i"]
            for side in (self, other) for place, row in enumerate(side.rows)
        )  # fmt: skip

    def target(self, cell: dict) -> str:
        table, row = cell["to"]
        return spelling(self.result.rows(table)[row]["n"]) if table in self.result.numbers else ""


def _same(a: dict | None, b: dict | None, sides: list[_Side]) -> bool:
    if a is None or b is None:
        return a is b
    if "links" in a and "links" in b:
        return sorted(a["v"]) == sorted(b["v"])
    if a.get("s") and b.get("s"):
        return a["r"] == b["r"] and (a.get("v") == b.get("v") or bool(_NUMBERS.search(a["r"])))
    if "to" in a and "to" in b:
        names = [side.target(cell) for side, cell in zip(sides, (a, b))]
        if all(names):
            return names[0] == names[1]
    if a.get("v") is not None and b.get("v") is not None:
        return a["v"] == b["v"]
    return a["r"] == b["r"]


def _text(cell: dict | None) -> str | None:
    if cell is None:
        return None
    if cell["t"] == "expression" and cell.get("v") is not None:
        return str(cell["v"])
    text = re.sub(r"[uUlL]+$", "", cell["r"]) if cell["t"] == "int" else cell["r"]
    return text if len(text) <= MOST_TEXT else f"{text[:MOST_TEXT]}…"
