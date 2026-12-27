"""What is different in two variants, of one project or of two uploads.

Objects are found again by their name. One more event in the middle moves the numbers of all that
come after it, so a number that only says which row it is does not count as a change.
"""

import re

from app.output import Result
from app.parsing.objects import spelling

MOST_MACROS = 5000
MOST_TEXT = 300
STATES = ("changed", "new", "gone")
# Defines that number things: another value only says that something came before it
_NUMBERS = re.compile(r"Conf_|IDX_")
_PLACES = {"DEM_DEBPARAM_IDX"}  # columns with only such a number, without its name


def summary(one: Result, two: Result) -> dict:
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
            "same": sizes[0].get(id, 0) - states.count("changed") - states.count("gone"),
            **{state: states.count(state) for state in STATES},
        })  # fmt: skip
    settings = [_settings(r) for r in (one, two)]
    macros = [
        {"module": key[0], "name": key[1], "a": settings[0].get(key), "b": settings[1].get(key)}
        for key in {**settings[0], **settings[1]}
        if settings[0].get(key) != settings[1].get(key)
    ]
    return {
        "objects": objects, "tables": tables,
        "macros": macros[:MOST_MACROS], "macros_total": len(macros),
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
    sides = [_Side(result, id) for result in (one, two)]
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
    changed, gone = [], []
    for key, place in a.places.items():
        name = a.rows[place]["n"] or f"No. {a.rows[place]['i']}"
        if key not in b.places:
            gone.append({"state": "gone", "name": name, "a": place, "b": None, "changes": []})
            continue
        other = b.places[key]
        changes = []
        for symbol, column in compared:
            cells = a.cell(place, symbol, column), b.cell(other, symbol, column)
            if not _same(*cells, sides):
                texts = [_text(cell) for cell in cells]
                if texts[0] == texts[1]:  # one name with two values
                    texts = [f"{t} = {c.get('v')}" for t, c in zip(texts, cells) if c]
                changes.append({"symbol": symbol, "name": column, "a": texts[0], "b": texts[1]})
        if changes:
            changed.append(
                {"state": "changed", "name": name, "a": place, "b": other, "changes": changes}
            )
    new = [
        {"state": "new", "name": b.rows[p]["n"] or f"No. {b.rows[p]['i']}", "a": None, "b": p,
         "changes": []}
        for key, p in b.places.items() if key not in a.places
    ]  # fmt: skip
    return changed + new + gone, list(missing.values())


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
