"""What has to be true when everything was read correctly.

A failed check is either a mistake of this reader, or a file that does not fit to the others.
Both are worth to know before somebody trusts the documents.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.parsing.links import Links
from app.parsing.tables import Row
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
        _signal_bits(links),
        _signal_lengths(links),
        _can_ids(links),
        _codes(links),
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


def _bits(position: int, size: int) -> list[int]:
    """All places that a signal can have, each as a mask of the bits of its I-PDU.

    The code does not say in a way that can be trusted which byte comes first, and if the position
    is the lowest or the highest bit. So a check only counts what is wrong in each of these ways.
    """
    found = [((1 << size) - 1) << position]
    if size > 64:  # not a number but a list of bytes
        return found
    for step, last, jump in ((1, 7, -15), (-1, 0, 15)):  # from the lowest bit, from the highest
        mask, at = 0, position
        for _ in range(size):
            if at < 0:
                break
            mask |= 1 << at
            at += jump if at % 8 == last else step
        else:
            found.append(mask)
    return found


def _placed(links: Links) -> tuple[Part | None, list[tuple[Row, tuple, int, int]]]:
    """The signals that say where they are: row, direction and I-PDU, position, size."""
    view = links.tables.get("Overview.Signals")
    if not view:
        return None, []
    whole, found = Part(view, 0, view.symbol), []
    for row in view.rows:
        pdu = whole.cell(row, "^I-PDU$")
        position, size = whole.value(row, "^Bit position$"), whole.value(row, "^Bit size$")
        if pdu and _is_count(position) and _is_count(size) and size:
            place = tuple(pdu["to"]) if "to" in pdu else (pdu.get("v"),)
            found.append((row, (whole.value(row, "^Direction$"), *place), position, size))
    return whole, found


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 1 << 16


def _signal_bits(links: Links) -> Check:
    id, title = "bits", "No two signals of an I-PDU use the same bits"
    _, placed = _placed(links)
    if not placed:
        return _skipped(id, title, "signals of Com with their position and size")
    pdus: dict[tuple, list[tuple[Row, int, int, list[int]]]] = {}
    for row, pdu, position, size in placed:
        pdus.setdefault(pdu, []).append((row, position, size, _bits(position, size)))
    wrong = []
    for signals in pdus.values():
        for number, (row, position, size, masks) in enumerate(signals):
            for other, at, length, others in signals[number + 1 :]:
                if all(a & b for a in masks for b in others):
                    wrong.append(
                        f"{row.name or row.index} (bit {position}, size {size}) and "
                        f"{other.name or other.index} (bit {at}, size {length})"
                    )
    return _result(id, title, wrong, f"{len(placed)} signals in {len(pdus)} I-PDUs")


def _signal_lengths(links: Links) -> Check:
    id, title = "fit", "Each signal fits into its CAN message"
    whole, placed = _placed(links)
    wrong, count = [], 0
    for row, _pdu, position, size in placed:
        message = whole.cell(row, "^CAN message$") or {}
        targets = [message["to"]] if "to" in message else [t[1:] for t in message.get("links", ())]
        lengths = []
        for table, place in targets:
            view = links.tables[table]
            length = Part(view, 0, view.symbol).value(view.rows[place], "^Length$")
            lengths += [length] if _is_count(length) and length else []
        if not lengths:
            continue
        count += 1
        if all(mask >> 8 * max(lengths) for mask in _bits(position, size)):
            wrong.append(
                f"{row.name or row.index}: bit {position} and size {size}, but {message['r']} "
                f"has {max(lengths)} bytes"
            )
    if not count:
        return _skipped(id, title, "signals of Com together with their CAN messages")
    return _result(id, title, wrong, f"{count} signals")


def _can_ids(links: Links) -> Check:
    id, title = "canids", "Each CAN ID is there only once for each controller and direction"
    wrong, count = [], 0
    for name, word in (("CAN_receive", "received"), ("CAN_send", "sent")):
        view = links.tables.get(f"Overview.{name}")
        if not view:
            continue
        whole, seen = Part(view, 0, view.symbol), {}
        for row in view.rows:
            identifier, controller = whole.cell(row, "^CAN ID$"), whole.cell(row, "^Controller$")
            if not identifier or not controller:
                continue
            count += 1
            key = identifier["v"], controller["r"], whole.value(row, "^ID type$")
            if key in seen:
                wrong.append(
                    f"{identifier['r']} on {controller['r']} is {word} as {seen[key]} "
                    f"and {row.name or row.index}"
                )
            seen.setdefault(key, row.name or row.index)
    if not count:
        return _skipped(id, title, "CAN messages with their controller")
    return _result(id, title, wrong, f"{count} messages")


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
