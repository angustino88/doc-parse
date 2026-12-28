"""What hangs together, to draw it: the neighbours of an object, and how modules use each other."""

import re
from collections import Counter, deque
from functools import lru_cache
from pathlib import Path

from app.output import Result

MOST = 500  # neighbours of one node
FARTHEST = 30_000  # nodes to look at, so that one question does not take forever

# What a column of an object says about the other one, and if the arrow goes there. It goes the way
# that things happen: a message has signals, an event sets a DTC and blocks a function.
_SAID = {
    ("Events", "DTC", ""): ("sets", True),
    ("DTCs", "Events", ""): ("sets", False),
    ("Events", "Blocks", ""): ("blocks", True),
    ("Functions", "Blocked by", ""): ("blocks", False),
    ("CAN_receive", "Controller", ""): ("receives", False),
    ("CAN_receive", "Names of the signals", ""): ("carries", True),
    ("CAN_receive", "PDU there", ""): ("goes to", True),
    ("Signals", "CAN message", "CAN_receive"): ("carries", False),
    ("Signals", "CAN message", "CAN_send"): ("is sent in", True),
    ("CAN_send", "Names of the signals", ""): ("is sent in", False),
    ("CAN_send", "Controller", ""): ("is sent by", True),
    ("CAN_send", "PDU there", ""): ("goes to", False),
}
# The PDU between a message and its signals says nothing more, if both are there
_BETWEEN = {"PDU there": "Names of the signals", "I-PDU": "CAN message"}

Node = tuple[int, int]  # number of the table, and row
Links = dict[Node, tuple[str, bool]]  # what a neighbour is to it, and if the arrow goes there


def _said(result: Result, number: int, position: int) -> Links:
    """What the row itself says. Of an object, only its summary: the rest repeats its parts."""
    tables = result.index["tables"]
    table = tables[number]
    kind = table["symbol"] if table["groups"] else ""
    cells = result.rows(table["id"])[position]["c"]
    there = {c["name"] for c, cell in zip(table["columns"], cells) if cell}
    found: Links = {}
    for column, cell in zip(table["columns"], cells):
        name = column["name"]
        if not cell or kind and (column["group"] != 0 or _BETWEEN.get(name) in there):
            continue
        targets = [cell["to"]] if "to" in cell else cell.get("links", ())
        for *_, id, place in targets:
            if id not in result.numbers:
                continue
            other = tables[result.numbers[id]]["symbol"]
            said = _SAID.get((kind, name, "")) or _SAID.get((kind, name, other))
            for node in _meant(result, (result.numbers[id], place)):
                found.setdefault(node, said or (_words(table, name), True))
    return found


def _meant(result: Result, node: Node) -> list[Node]:
    """A row that objects are made of stands for these objects."""
    holders = result.connections.get(f"{node[0]}:{node[1]}", {}).get("objects", ())
    return [(number, position) for number, position in holders] or [node]


@lru_cache(maxsize=16)
def _said_by_objects(key: tuple[Path, Path, int]) -> dict[Node, Links]:
    """The other way round: a CAN controller does not say itself which messages it has."""
    result = Result(*key[:2])
    found: dict[Node, Links] = {}
    for number, table in enumerate(result.index["tables"]):
        for position in range(table["rows"] if table["groups"] else 0):
            for node, (label, away) in _said(result, number, position).items():
                found.setdefault(node, {})[number, position] = label, not away
    return found


def _links(result: Result, number: int, position: int) -> Links:
    """Each neighbour once."""
    node, tables, connections = (number, position), result.index["tables"], result.connections
    table = tables[number]
    found = _said(result, number, position)
    for other, said in _said_by_objects(result.key).get(node, {}).items():
        found.setdefault(other, said)
    parts = [node]
    if table["groups"]:
        origins = result.rows(table["id"])[position].get("o", ())
        parts = [
            (result.numbers[o[0]], o[1])
            for g, o in zip(table["groups"], origins)
            if g["own"] and o and o[0] in result.numbers
        ]
    else:
        for holder in connections.get(f"{number}:{position}", {}).get("objects", ()):
            found.setdefault((holder[0], holder[1]), ("is part of", True))
    for part in parts:
        for source, row, column in connections.get(f"{part[0]}:{part[1]}", {}).get("used", ()):
            if (source, row) in parts:
                continue
            label = _words(tables[source], tables[source]["columns"][column]["name"])
            for other in _meant(result, (source, row)):
                found.setdefault(other, (label, False))
    found.pop(node, None)
    return found


def _words(table: dict, column: str) -> str:
    """The name of a column, if it has one."""
    return table["symbol"] if re.fullmatch(r"value|\[\d+\]", column) else column


def neighbours(result: Result, table_id: str, position: int) -> dict:
    number = result.numbers[table_id]
    found = _links(result, number, position)
    links = [
        _neighbour(result, (number, position), other, said)
        for other, said in list(found.items())[:MOST]
    ]
    return {"node": _node(result, number, position), "links": links, "total": len(found)}


def _neighbour(result: Result, node: Node, other: Node, said: tuple[str, bool]) -> dict:
    others = _links(result, *other).keys() - {node}
    label, away = said
    return _node(result, *other) | {"label": label, "away": away, "others": len(others)}


def way(result: Result, start: tuple[str, int], end: tuple[str, int]) -> dict:
    """The shortest way from one object to another one, whichever way the arrows go. Each step says
    what it is to the one before. No steps: nothing connects them, or the search `stopped`."""
    first, last = [(result.numbers[id], position) for id, position in (start, end)]
    before: dict[Node, Node] = {first: first}
    waiting = deque([first])
    while waiting and last not in before and len(before) < FARTHEST:
        node = waiting.popleft()
        for other in _links(result, *node):
            if other not in before:
                before[other] = node
                waiting.append(other)
    steps = []
    node = last
    while node in before and node != first:
        said = _links(result, *before[node])[node]
        steps.append(_neighbour(result, before[node], node, said))
        node = before[node]
    stopped = last not in before and bool(waiting)
    return {"to": _node(result, *last), "steps": steps[::-1], "stopped": stopped}


def _node(result: Result, number: int, position: int) -> dict:
    id = result.index["tables"][number]["id"]
    row = result.rows(id)[position]
    return {"table": id, "row": position, "name": row["n"], "index": row["i"]}


def modules(result: Result) -> list[dict]:
    """How often the rows of one module point to rows of another one."""
    return _modules(result.key)


@lru_cache(maxsize=16)
def _modules(key: tuple[Path, Path, int]) -> list[dict]:
    result = Result(*key[:2])
    tables = result.index["tables"]
    found: Counter[tuple[str, str]] = Counter()  # by the tables
    for place, entry in result.connections.items():
        target = tables[int(place.partition(":")[0])]["id"]
        for source, _, _ in entry.get("used", ()):
            found[tables[source]["id"], target] += 1
    module = {table["id"]: table["module"] for table in tables}
    # The list of the FiM has no names of events in it, only their order says which one is meant
    events, functions = "Overview.Events", "Overview.Functions"
    if events in module and functions in module:
        for position in range(tables[result.numbers[events]]["rows"]):
            said = _said(result, result.numbers[events], position).values()
            found[functions, events] += sum(label == "blocks" for label, _ in said)
        module |= {events: "Dem", functions: "FiM"}
    links: dict[tuple[str, str], list[dict]] = {}
    for (a, b), count in found.most_common():
        if module[a] != module[b] and count:
            between = links.setdefault((module[a], module[b]), [])
            between.append({"from": a, "to": b, "count": count})
    return [
        {"from": a, "to": b, "count": sum(t["count"] for t in between), "tables": between}
        for (a, b), between in links.items()
    ]
