"""What objects.py needs to go from one table to another, and the list of what events block."""

from collections.abc import Callable, Iterator

from app.parsing.links import Links
from app.parsing.tables import Column, Row, Table
from app.parsing.values import Cell

OVERVIEW = "Overview"


def text(value: object) -> Cell | None:
    return None if value in (None, "") else {"r": str(value), "v": value, "t": "text"}


def number(value: int | None) -> Cell | None:
    return None if value is None else {"r": str(value), "v": value, "t": "int"}


def jump(label: str, table: Table, row: int) -> Cell:
    return {"r": label, "v": label, "t": "text", "to": [table.id, row]}


class Part:
    """The rows of one array, also when it was put into a table with others."""

    def __init__(self, table: Table, start: int, symbol: str):
        self.table, self.start, self.symbol = table, start, symbol
        self.length = table.array_length(symbol)

    def __iter__(self) -> Iterator[Row]:
        return iter(self.table.rows[self.start : self.start + self.length])

    def row(self, index: object) -> Row | None:
        if isinstance(index, int) and 0 <= index < self.length:
            return self.table.rows[self.start + index]
        return None

    def cell(self, row: Row | None, *patterns: str) -> Cell | None:
        column = self.table.column(*patterns)
        return row.cells[column] if row and column is not None else None

    def value(self, row: Row | None, *patterns: str):
        cell = self.cell(row, *patterns)
        return cell.get("v") if cell else None

    def jump(self, row: Row | None, label: str = "") -> Cell | None:
        if row is None:
            return None
        return jump(label or row.name or str(row.index), self.table, self.start + row.index)


def part(links: Links, symbol: str) -> Part | None:
    found = links.rows(symbol)
    return Part(*found, symbol) if found else None


def _made(name: str, title: str, columns: list[str], rows: list[tuple[str, list]]) -> Table | None:
    if not rows:
        return None
    return Table(
        f"{OVERVIEW}.{name}", OVERVIEW, name, "view", "", "", 0,
        [Column(c, "struct") for c in columns],
        [Row(i, label, 0, cells) for i, (label, cells) in enumerate(rows)],
        title=title,
        arrays={name: 0},
    )  # fmt: skip


def first_symbol(row: Row | None, prefix: str) -> tuple[str, Cell] | None:
    for cell in row.cells if row else ():
        for name in (cell or {}).get("s", ()):
            if name.startswith(prefix):
                return name, cell
    return None


def target_of(links: Links, row: Row | None) -> tuple[Cell | None, Cell | None]:
    """Where a row of the PDU router goes: the module, and the PDU there."""
    if row is None or not row.cells:
        return None, None
    first = row.cells[0]
    name = (first or {}).get("s", [""])[0]
    if name:
        module = name.partition("Conf_")[0] if "Conf_" in name else ""
        short = name.partition("Conf_")[2].partition("_")[2] or name
        cell: Cell = {"r": short, "v": short, "t": "text"}
        if first and "to" in first:
            cell["to"] = first["to"]
        return text(module), cell
    function = next((n for c in row.cells[1:] for n in (c or {}).get("s", ())), "")
    if "_GF_" in function or function.startswith("PduR_mcGw"):
        gateway = part(links, "PduR_gwIfTx")
        index = first.get("v") if first else None
        found = gateway.row(index) if gateway else None
        return text("PduR gateway"), (gateway.jump(found) if gateway else None) or number(index)
    return text(function), number(first.get("v") if first else None)


def can_id(value: object) -> Cell | None:
    if not isinstance(value, int):
        return None
    return {"r": f"0x{value:X}", "v": value, "t": "int"}


def names_in(row: Row) -> list[str]:
    return [n for c in row.cells if c for n in c.get("s", ())]


def controllers_of_pdus(links: Links) -> dict[int, int]:
    """Each controller points to the list of its PDUs, and says how many there are."""
    controllers, result = part(links, "CanIf_CtrlGen_a"), {}
    for controller in controllers or ():
        for index, cell in enumerate(controller.cells):
            if not cell or "TxPdu" not in cell["r"] or "to" not in cell:
                continue
            after = controller.cells[index + 1] if index + 1 < len(controller.cells) else None
            count = (after or {}).get("v")
            pdu_list = links.tables[cell["to"][0]]
            for row in pdu_list.rows[cell["to"][1] : cell["to"][1] + (count or 0)]:
                value = row.cells[-1].get("v") if row.cells and row.cells[-1] else None
                if isinstance(value, int):
                    result[value] = controller.index
    return result


def inhibitions(links: Links, numbers: Callable[[str], dict[int, str]]) -> Table | None:
    offsets = part(links, "FiM_Cfg_NumOffsetEvent_auo")
    sources = part(links, "FiM_CfgInhibitSourceMatrix_au16")
    masks = part(links, "FiM_CfgInhibitMaskMatrix_au16")
    if not offsets or not sources:
        return None
    names = numbers("FiMConf_FiMFID_")
    starts = [(r.name, (r.cells[0] or {}).get("v")) for r in offsets]
    events = numbers("DemConf_DemEventParameter_")
    rows = []
    for event, ((name, start), (_next, end)) in enumerate(zip(starts, starts[1:])):
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        for index in range(start, min(end, sources.length)):
            fid = (sources.row(index).cells[0] or {}).get("v")
            mask = masks.row(index) if masks else None
            label = events.get(event) or name.removeprefix("DemConf_DemEventParameter_")
            rows.append((label, [
                number(event), number(fid), text(names.get(fid, "")),
                mask.cells[0] if mask else None,
            ]))  # fmt: skip
    return _made(
        "Inhibitions", "Functions blocked by events",
        ["Event ID", "FID", "Function", "Mask"], rows,
    )  # fmt: skip
