"""What has to be true when everything was read correctly.

A failed check is either a mistake of this reader, or a file that does not fit to the others.
Both are worth to know before somebody trusts the documents.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.parsing.links import Links
from app.parsing.objects import spelling
from app.parsing.tables import Group
from app.parsing.views import Part, part

MOST = 50  # examples of one check


@dataclass(slots=True)
class Check:
    id: str
    title: str
    state: str  # ok, failed, skipped
    detail: str = ""
    examples: list[str] = field(default_factory=list)


def _result(id: str, title: str, wrong: list[str], fine: str) -> Check:
    if wrong:
        return Check(id, title, "failed", f"{len(wrong)} found", wrong[:MOST])
    return Check(id, title, "ok", fine)


def _skipped(id: str, title: str, missing: str) -> Check:
    return Check(id, title, "skipped", f"Not in the upload: {missing}")


# Array, the number of its elements as a macro, and how many there are more
_COUNTS = [
    ("CanIf_TxPduGen_a", "CANIF_TOTAL_TXPDUS", 0),
    ("CanIf_CtrlGen_a", "CANIF_TOTAL_CTRLS", 0),
    ("CanIf_Prv_RxPduConfig_tacst", "CANIF_CFG_NUM_CANRXPDUIDS", 0),
    ("CanIf_CFG_HrhIdMapping_au16", "CANIF_CFG_TOTAL_HOH_NUM", 0),
    ("Com_Prv_xRxSigCfg_acst", "COM_NUM_RX_SIGNALS", 0),
    ("Com_Prv_xTxSigCfg_acst", "COM_NUM_TX_SIGNALS", 0),
    ("Dem_EvtParam_8", "DEM_EVENTID_COUNT", 1),
    ("Dem_EvtParam_16", "DEM_EVENTID_COUNT", 1),
    ("Dem_EvtParam_32", "DEM_EVENTID_COUNT", 1),
    ("Dem_Cfg_Dtc_8", "DEM_DTCID_COUNT", 1),
    ("Dem_Cfg_CalibDtc_32", "DEM_DTCID_COUNT", 1),
    ("FiM_Cfg_NumOffsetEvent_auo", "FIM_CFG_NUMBEROFDEMEVENTIDS", 2),
    ("NvM_Prv_BlockDescriptors_acst", "NVM_CFG_NR_ALL_BLOCKS", 0),
    ("rba_FeeFs2_Prv_Cfg_BlockPropertiesTable_ast", "RBA_FEEFS2_PRV_CFG_NR_OF_BLOCKS", 0),
]

# Names whose numbers have no gap, and the first number
_FAMILIES = [
    ("CanIfConf_CanIfTxPduCfg_", 0),
    ("CanIfConf_CanIfRxPduCfg_", 0),
    ("DemConf_DemEventParameter_", 1),
    ("DemConf_DemDTCClass_", 1),
    ("NvMConf_NvMBlockDescriptor_", 0),
    ("FeeConf_FeeBlockConfiguration_", 0),
    ("ComMConf_ComMChannel_", 0),
]


def checks(
    links: Links,
    number: Callable[[str], object | None],
    numbers: Callable[[str], dict[int, str]],
) -> list[Check]:
    return [
        *_lengths(links, number),
        *_ids(numbers),
        _can_routes(links),
        _controllers(links, number),
        _receive_objects(links, number),
        _signal_pdus(links),
        _codes(links),
        _reports(links),
        _offsets(links),
        _blocks(links),
        _structs(links),
        _pointers(links),
    ]


def _lengths(links: Links, number: Callable) -> Iterable[Check]:
    # Every array whose length is written, and the counts of the modules
    title = "Arrays have as many rows as they declare"
    wrong, count = [], 0
    for table in links.tables.values():
        if table.kind != "array" or len(table.dims) != 1 or not table.dims[0]:
            continue
        declared = number(table.dims[0])
        if isinstance(declared, int):
            count += 1
            # C fills the rest with zeros, so only more rows are impossible
            if len(table.rows) != declared:
                wrong.append(f"{table.symbol}: declared {declared}, read {len(table.rows)}")
    yield (
        _result("lengths", title, wrong, f"{count} arrays")
        if count
        else _skipped("lengths", title, "arrays with a length")
    )
    title = "The counts of the modules fit to their arrays"
    wrong, count = [], 0
    for symbol, macro, more in _COUNTS:
        found, wanted = links.rows(symbol), number(macro)
        if not found or not isinstance(wanted, int):
            continue
        count += 1
        length = found[0].array_length(symbol)
        if length != wanted + more:
            extra = f" + {more}" if more else ""
            wrong.append(f"{symbol} has {length} rows, {macro}{extra} is {wanted + more}")
    yield (
        _result("counts", title, wrong, f"{count} counts")
        if count
        else _skipped("counts", title, "the counts")
    )


def _ids(numbers: Callable[[str], dict[int, str]]) -> Iterable[Check]:
    title = "Numbers of names have no gaps"
    wrong, count = [], 0
    for prefix, first in _FAMILIES:
        found = numbers(prefix)
        if not found:
            continue
        count += 1
        missing = sorted(set(range(first, first + len(found))) - set(found))
        if missing:
            shown = ", ".join(map(str, missing[:5]))
            wrong.append(f"{prefix}*: {len(found)} names, but nothing has the number {shown}")
    yield (
        _result("ids", title, wrong, f"{count} kinds of names")
        if count
        else _skipped("ids", title, "names with numbers")
    )


def _can_routes(links: Links) -> Check:
    id, title = "routes", "Each CAN PDU for the PDU router has a route there"
    wrong, count = [], 0
    receive, up = part(links, "CanIf_Prv_RxPduConfig_tacst"), part(links, "PduR_CanIfRxToUp")
    for row in (receive or ()) if up else ():
        for cell in row.cells:
            name = (cell or {}).get("s", [""])[0]
            if name.startswith("PduRConf_PduRSrcPdu_") and "CanIf2PduR" in name:
                count += 1
                if not up.row(cell.get("v")):
                    wrong.append(f"{row.name}: {name} is {cell.get('v')}")
    send, down = part(links, "CanIf_TxPduGen_a"), part(links, "PduR_CanIfTxToUp")
    for row in (send or ()) if down else ():
        if not any("PduR" in (c or {})["r"] for c in row.cells if c):
            continue
        target = send.value(row, "targetpdu")
        if isinstance(target, int):
            count += 1
            if not down.row(target):
                wrong.append(f"{row.name}: there is no route {target}")
    if not count:
        return _skipped(id, title, "CanIf together with PduR")
    return _result(id, title, wrong, f"{count} PDUs")


def _controllers(links: Links, number: Callable) -> Check:
    id, title = "controllers", "The controllers have all sent CAN PDUs together"
    controllers, total = part(links, "CanIf_CtrlGen_a"), number("CANIF_TOTAL_TXPDUS")
    if not controllers or not isinstance(total, int):
        return _skipped(id, title, "CanIf")
    found, seen = 0, False
    for row in controllers:
        for cell, after in zip(row.cells, row.cells[1:]):
            if cell and "TxPdu" in cell["r"] and "to" in cell and after:
                found, seen = found + (after.get("v") or 0), True
    if not seen:
        return _skipped(id, title, "the lists of the controllers")
    wrong = [] if found == total else [f"The controllers have {found}, all together are {total}"]
    return _result(id, title, wrong, f"{total} PDUs")


def _receive_objects(links: Links, number: Callable) -> Check:
    id, title = "hrh", "The receive objects have all received CAN PDUs together"
    objects, total = part(links, "CanIf_Prv_HrhConfig_tacst"), number("CANIF_CFG_NUM_CANRXPDUIDS")
    column = objects.table.column("numrxpdu", "number.*pdu") if objects else None
    if column is None or not isinstance(total, int):
        return _skipped(id, title, "CanIf with the names of its fields")
    found = sum((row.cells[column] or {}).get("v") or 0 for row in objects)
    wrong = [] if found == total else [f"The objects have {found}, all together are {total}"]
    return _result(id, title, wrong, f"{total} PDUs")


def _signal_pdus(links: Links) -> Check:
    id, title = "signals", "The I-PDU of each signal exists"
    wrong, count = [], 0
    for symbol, target in (
        ("Com_Prv_xRxSigCfg_acst", "Com_Prv_xRxIpduCfg_acst"),
        ("Com_Prv_xTxSigCfg_acst", "Com_Prv_xTxIpduCfg_acst"),
    ):
        signals, pdus = part(links, symbol), part(links, target)
        if not signals or not pdus or signals.table.column(r"i-?pdu") is None:
            continue
        for row in signals:
            value = signals.value(row, r"i-?pdu")
            count += 1
            if not pdus.row(value):
                wrong.append(f"{row.name or row.index}: I-PDU {value}")
    if not count:
        return _skipped(id, title, "signals and I-PDUs of Com")
    return _result(id, title, wrong, f"{count} signals")


def _codes(links: Links) -> Check:
    id, title = "dtcs", "Each DTC code is there only once"
    codes = part(links, "Dem_Cfg_CalibDtc_32")
    if not codes:
        return _skipped(id, title, "DTCs of Dem")
    seen: dict[object, str] = {}
    wrong = []
    for row in codes:
        value = next((c["v"] for c in reversed(row.cells) if c and "v" in c), None)
        if row.index == 0 or value is None:
            continue
        if value in seen:
            wrong.append(f"0x{value:06X}: {seen[value]} and {row.name}")
        seen[value] = row.name
    return _result(id, title, wrong, f"{len(seen)} codes")


def _reports(links: Links) -> Check:
    """The same event in the reports and in the code. objects.py put them side by side."""
    id, title = "ddl", "The CSV reports of Dem say the same as the C code"
    events = links.tables.get("Overview.Events")
    reports = [(i, g) for i, g in enumerate(events.groups if events else ()) if _is_report(g)]
    if not events or not reports:
        return _skipped(id, title, "the CSV reports and the events of Dem")
    unique = part(links, "Dem_EvtParam_16")
    code = events.column("^DTC code$")
    wrong, seen = [], set()
    for number, group in reports:
        columns = {
            c.name.rpartition(".")[2]: i for i, c in enumerate(events.columns) if c.group == number
        }
        for row in events.rows:
            if row.origins[number] is None:
                continue
            seen.add(row.index)
            found = unique.row(row.index) if unique else None
            own = next(
                (c["v"] for c in reversed(found.cells if found else ()) if c and "v" in c), None
            )
            dtc = (row.cells[code] if code is not None else None) or {}
            values = {"EventId": row.index, "UniqueId": own, "DemDtcValue": dtc.get("v")}
            for name, value in values.items():
                said = row.cells[columns[name]] if name in columns else None
                if value is not None and said and said.get("v") != value:
                    wrong.append(
                        f"{row.name}: {name} {said['r']} in {group.title}, {value} in the C code"
                    )
    known = {spelling(row.name) for row in events.rows}
    for _, group in reports:
        wrong += [
            f"{row.name}: in {group.title}, but not in the C code"
            for row in part(links, group.symbol)
            if row.name and spelling(row.name) not in known
        ]
    return _result(id, title, wrong, f"{len(seen)} events")


def _is_report(group: Group) -> bool:
    return group.title.lower().endswith(".csv")


def _offsets(links: Links) -> Check:
    id, title = "fim", "The lists of FiM follow one another"
    offsets = part(links, "FiM_Cfg_NumOffsetEvent_auo")
    sources = part(links, "FiM_CfgInhibitSourceMatrix_au16")
    if not offsets:
        return _skipped(id, title, "FiM")
    values = [(r.cells[0] or {}).get("v") for r in offsets]
    wrong = [
        f"Row {i + 1}: {b} after {a}"
        for i, (a, b) in enumerate(zip(values, values[1:]))
        if isinstance(a, int) and isinstance(b, int) and b < a
    ]
    if sources and isinstance(values[-1], int) and values[-1] > sources.length:
        wrong.append(f"The last list ends at {values[-1]}, but there are {sources.length} links")
    return _result(id, title, wrong, f"{len(values)} offsets")


def _blocks(links: Links) -> Check:
    id, title = "nvm", "NvM and Fee say the same about each block"
    view = links.tables.get("Overview.NVRAM_blocks")
    fee = part(links, "rba_FeeFs2_Prv_Cfg_BlockPropertiesTable_ast")
    if not view or not fee:
        return _skipped(id, title, "NvM together with Fee")
    whole = Part(view, 0, view.symbol)
    wrong, count = [], 0
    for row in view.rows:
        jump = whole.cell(row, "^Fee block$")
        if not jump or "to" not in jump:
            continue
        count += 1
        stored, length = whole.value(row, "^Bytes stored$"), whole.value(row, "^Fee length$")
        if None not in (stored, length) and stored != length:
            wrong.append(f"{row.name}: {stored} bytes in NvM, {length} in Fee")
        found = fee.row(jump["to"][1] - fee.start)
        own, other = whole.value(row, "^Persistent ID$"), (found.cells[0] or {}).get("v")
        if None not in (own, other) and own != other:
            wrong.append(f"{row.name}: persistent ID {own} in NvM, {other} in Fee")
    return (
        _result(id, title, wrong, f"{count} blocks")
        if count
        else _skipped(id, title, "blocks of NvM that are in Fee")
    )


def _structs(links: Links) -> Check:
    title = "Rows have as many values as their type has fields"
    wrong = [f"{t.symbol}: {p}" for t in links.tables.values() for p in t.problems]
    known = sum(any(c.source == "struct" for c in t.columns) for t in links.tables.values())
    if not known and not wrong:
        return _skipped("structs", title, "headers with the types")
    return _result("structs", title, wrong, f"{known} tables with known types")


def _pointers(links: Links) -> Check:
    count = sum(
        1 for t in links.tables.values() for r in t.rows for c in r.cells if c and "to" in c
    )
    wrong = [f"{file}: {text}" for text, file, _line in links.broken]
    return _result("pointers", "Pointers into an array hit one of its rows", wrong, f"{count}")
