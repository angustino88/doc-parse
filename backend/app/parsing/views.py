"""Tables across modules: what a person wants to know, but no single file says.

Each one is left out when the tables that it needs are not there.
"""

from collections import Counter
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
        self.table, self.start = table, start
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


def _first_symbol(row: Row | None, prefix: str) -> tuple[str, Cell] | None:
    for cell in row.cells if row else ():
        for name in (cell or {}).get("s", ()):
            if name.startswith(prefix):
                return name, cell
    return None


def _target(links: Links, row: Row | None) -> tuple[Cell | None, Cell | None]:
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


def _can_id(value: object) -> Cell | None:
    if not isinstance(value, int):
        return None
    return {"r": f"0x{value:X}", "v": value, "t": "int"}


def can_receive(links: Links) -> Table | None:
    pdus, router = part(links, "CanIf_Prv_RxPduConfig_tacst"), part(links, "PduR_CanIfRxToUp")
    objects = part(links, "CanIf_Prv_HrhConfig_tacst")
    controllers = part(links, "CanIf_CtrlGen_a")
    if not pdus:
        return None
    signals = _signals_of(links, "Com_Prv_xRxSigCfg_acst")
    rows = []
    for row in pdus:
        handle = objects.row(pdus.value(row, "hrh")) if objects else None
        controller = objects.value(handle, "ctrl|controller") if objects else None
        user = target = None
        if found := _first_symbol(row, "PduRConf_PduRSrcPdu_"):
            if router and "CanIf2PduR" in found[0]:
                user, target = _target(links, router.row(found[1].get("v")))
            else:
                user = text("PduR")
        elif found := _first_symbol(row, "XcpConf_"):
            user, target = text("Xcp"), text(found[0].removeprefix("XcpConf_"))
        rows.append((row.name, [
            _can_id(pdus.value(row, r"can_?id(?!.?type)")),
            pdus.cell(row, r"can_?id.?type"),
            pdus.cell(row, r"dlc|len"),
            _controller(controllers, controller),
            pdus.jump(row), user, target,
            number(_count(signals, target)),
        ]))  # fmt: skip
    return _made(
        "CAN_receive", "Received CAN messages, and which module gets them",
        ["CAN ID", "ID type", "Length", "Controller", "CanIf PDU", "Goes to", "PDU there",
         "Signals"], rows,
    )  # fmt: skip


def can_send(links: Links) -> Table | None:
    pdus, router = part(links, "CanIf_TxPduGen_a"), part(links, "PduR_CanIfTxToUp")
    controllers = part(links, "CanIf_CtrlGen_a")
    if not pdus:
        return None
    signals = _signals_of(links, "Com_Prv_xTxSigCfg_acst")
    owners = _controllers_of_pdus(links)
    rows = []
    for row in pdus:
        user = pdus.cell(row, "user(ul)?$", "txuser")
        source, target = user, None
        if router and user and (user["r"] == "PDUR" or "PduR" in str(_names(row))):
            source, target = _target(links, router.row(pdus.value(row, "targetpdu")))
        rows.append((row.name, [
            _can_id(pdus.value(row, r"can_?id(?!.?type)")),
            pdus.cell(row, r"can_?id.?type"),
            pdus.cell(row, r"len|dlc"),
            _controller(controllers, owners.get(row.index)),
            pdus.jump(row), source, target,
            number(_count(signals, target)),
        ]))  # fmt: skip
    return _made(
        "CAN_send", "Sent CAN messages, and which module they are from",
        ["CAN ID", "ID type", "Length", "Controller", "CanIf PDU", "Comes from", "PDU there",
         "Signals"], rows,
    )  # fmt: skip


def _names(row: Row) -> list[str]:
    return [n for c in row.cells if c for n in c.get("s", ())]


def _controller(controllers: Part | None, index: object) -> Cell | None:
    if not isinstance(index, int):
        return None
    row = controllers.row(index) if controllers else None
    return controllers.jump(row) if controllers and row else number(index)


def _controllers_of_pdus(links: Links) -> dict[int, int]:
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


def _signals_of(links: Links, symbol: str) -> Counter[int]:
    signals = part(links, symbol)
    if not signals:
        return Counter()
    column = signals.table.column(r"i-?pdu")
    if column is None:
        return Counter()
    cells = (row.cells[column] for row in signals)
    return Counter(c["v"] for c in cells if c and isinstance(c.get("v"), int))


def _count(signals: Counter[int], target: Cell | None) -> int | None:
    if not signals or not target or not str(target.get("to", [""])[0]).startswith("Com."):
        return None
    return signals[target["to"][1]]


def com_signals(links: Links) -> Table | None:
    rows = []
    for direction, symbol, pdu_symbol in (
        ("Tx", "Com_Prv_xTxSigCfg_acst", "Com_Prv_xTxIpduCfg_acst"),
        ("Rx", "Com_Prv_xRxSigCfg_acst", "Com_Prv_xRxIpduCfg_acst"),
    ):
        signals, pdus = part(links, symbol), part(links, pdu_symbol)
        for row in signals or ():
            pdu = signals.cell(row, r"i-?pdu")
            index = (pdu or {}).get("v")
            found = pdus.row(index) if pdus else None
            rows.append((row.name, [
                text(direction),
                (pdus.jump(found) if pdus and found else None) or pdu,
                signals.cell(row, r"^bit_?pos", "bit ?position"),
                signals.cell(row, r"^bit_?size", "bit ?(size|length)"),
                signals.cell(row, r"^initval", "^init"),
                signals.jump(row, "row"),
            ]))  # fmt: skip
    return _made(
        "Signals", "All signals with their I-PDU and place",
        ["Direction", "I-PDU", "Bit position", "Bit size", "Initial value", "In Com"], rows,
    )  # fmt: skip


def dem_events(links: Links) -> Table | None:
    main = part(links, "Dem_EvtParam_32")
    if not main:
        return None
    others = [p for s in ("Dem_EvtParam_16", "Dem_EvtParam_8") if (p := part(links, s))]
    to_dtc, codes = part(links, "Dem_MapEventIdToDtcId"), part(links, "Dem_Cfg_CalibDtc_32")
    parts = [
        (i, c.name.partition(".")[2]) for i, c in enumerate(main.table.columns)
        if c.source == "bits"
    ]  # fmt: skip
    rows = []
    for row in main:
        if row.index == 0:
            continue
        dtc = codes.row(to_dtc.row(row.index).cells[0].get("v")) if codes and to_dtc and (
            to_dtc.row(row.index) and to_dtc.row(row.index).cells[0]
        ) else None  # fmt: skip
        dtc = dtc if dtc and dtc.index else None
        code = next((c for c in reversed(dtc.cells) if c), None) if dtc else None
        value = code.get("v") if code else None
        rows.append((row.name, [
            number(row.index),
            codes.jump(dtc) if codes else None,
            {"r": f"0x{value:06X}", "v": value, "t": "int"} if isinstance(value, int) else None,
            *[row.cells[i] for i, _ in parts],
            *[c for p in others for c in _only(p, row.index)],
        ]))  # fmt: skip
    extra = [f"{p.table.symbol}.{c.name}" for p in others for c in p.table.columns]
    return _made(
        "Events", "Diagnostic events with their DTC and settings",
        ["Event ID", "DTC", "DTC code", *[name for _, name in parts], *extra], rows,
    )  # fmt: skip


def _only(source: Part, index: int) -> list[Cell | None]:
    row = source.row(index)
    return row.cells if row else [None] * len(source.table.columns)


def nvm_blocks(links: Links) -> Table | None:
    blocks = part(links, "NvM_Prv_BlockDescriptors_acst")
    persistent = part(links, "NvM_Prv_PersId_BlockId_acst")
    fee = part(links, "rba_FeeFs2_Prv_Cfg_BlockPropertiesTable_ast")
    if not blocks:
        return None
    ids = {}
    for row in persistent or ():
        values = [(c or {}).get("v") for c in row.cells]
        if len(values) >= 2:
            ids[values[1]] = values[0]
    rows = []
    for row in blocks:
        memory = blocks.cell(row, "idBlockMemIf")
        named = bool(memory and memory.get("s"))
        found = fee.row(memory.get("v")) if fee and named else None
        rows.append((row.name, [
            number(row.index), number(ids.get(row.index)),
            blocks.cell(row, r"^nrBlockBytes(?!Stored)"), blocks.cell(row, "BytesStored"),
            fee.jump(found) if fee and found else memory if named else None,
            fee.cell(found, "len", r"^\[2\]$") if fee else None,
            blocks.cell(row, "nrNvBlocks"), blocks.cell(row, "ManagementType"),
            blocks.cell(row, "stFlags"), blocks.cell(row, "TypeCrc"),
        ]))  # fmt: skip
    return _made(
        "NVRAM_blocks", "NVRAM blocks and where they are in the flash",
        ["Block ID", "Persistent ID", "Bytes", "Bytes stored", "Fee block", "Fee length",
         "NV blocks", "Management", "Flags", "CRC"], rows,
    )  # fmt: skip


def fim_links(links: Links, numbers: Callable[[str], dict[int, str]]) -> Table | None:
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
        "Inhibitions", "Which event blocks which function",
        ["Event ID", "FID", "Function", "Mask"], rows,
    )  # fmt: skip


def views(links: Links, numbers: Callable[[str], dict[int, str]]) -> list[Table]:
    made = [
        can_receive(links), can_send(links), com_signals(links), dem_events(links),
        nvm_blocks(links), fim_links(links, numbers),
    ]  # fmt: skip
    return [table for table in made if table]
