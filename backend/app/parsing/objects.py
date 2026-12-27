"""Objects: what all files together say about one event, one DTC, one CAN message.

No file has all of it. The settings of an event are in packed bits, its number and its debouncing in
defines, its DTC in a macro, the functions that it blocks in FiM, and more is in reports. Here, each
object is one row, and the columns are in groups: one for each place that says something about it.

What belongs together is found in four ways, the most certain first:
    number    the row of an array is the number of the object
    pointer   a value of one row means the other row
    define    the name of a define is a prefix and the name of the object
    name      the rows of a table have the names of the objects, in comments or in a report
"""

import re
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from functools import cache, reduce
from operator import or_
from pathlib import PurePosixPath

from app.parsing.expression import integer
from app.parsing.links import Links
from app.parsing.source import Macro
from app.parsing.tables import Column, Group, Row, Table
from app.parsing.values import Cell
from app.parsing.views import (
    OVERVIEW,
    Part,
    can_id,
    controllers_of_pdus,
    first_symbol,
    names_in,
    number,
    part,
    target_of,
    text,
)

_SPELLINGS = re.compile(
    r"^(DemConf_DemEventParameter_|DemConf_DemDTCClass_|NvMConf_NvMBlockDescriptor_"
    r"|FeeConf_FeeBlockConfiguration_|FiMConf_FiMFID_|DemEventParameter_|Event_)",
    re.I,
)
_ENOUGH = 0.6  # of the named rows, to say that a table is about these objects


@dataclass
class Names:
    """The defines: `numbers` gives all of a kind by number, `macro` finds one."""

    numbers: Callable[[str], dict[int, str]]
    value: Callable[[str], object | None]
    macros: Iterable[Macro]

    def __post_init__(self):
        self.numbers = cache(self.numbers)
        self._known = {m.name: m for m in self.macros}
        self._by_prefix: dict[str, dict[str, Macro]] = {}

    def macro(self, name: str) -> Macro | None:
        return self._known.get(name)

    def of(self, prefix: str, name: str) -> Macro | None:
        """The generators write the name of an event in capital letters in some of its defines."""
        if prefix not in self._by_prefix:
            self._by_prefix[prefix] = {
                n.removeprefix(prefix).upper(): m
                for n, m in self._known.items() if n.startswith(prefix)
            }  # fmt: skip
        return self._by_prefix[prefix].get(name.upper())


def several(entries: list[tuple[str, str | None, int]]) -> Cell | None:
    """A list of other objects, with a way to each of them: name, table, row."""
    if not entries:
        return None
    names = [name for name, _, _ in entries]
    return {
        "r": ", ".join(names), "v": names, "t": "list",
        "links": [list(entry) for entry in entries],
    }  # fmt: skip


class Objects:
    """The table of one kind of objects, while it is made. A key is what the caller likes."""

    def __init__(self, name: str, title: str, objects: list[tuple[Hashable, int, str]]):
        self.table = Table(
            f"{OVERVIEW}.{name}", OVERVIEW, name, "view", "", "", 0, [],
            [Row(index, label, 0, []) for _, index, label in objects],
            title=title, arrays={name: 0},
        )  # fmt: skip
        self.keys = [key for key, _, _ in objects]
        self.place = {key: i for i, key in enumerate(self.keys)}
        self.by_name = {spelling(label): key for key, _, label in objects if label}
        self.joined: set[str] = set()  # arrays that are already in it
        self._names: set[str] = set()

    def row_of(self, name: str) -> int | None:
        return self.place.get(self.by_name.get(spelling(name)))

    def jump(self, key: Hashable, label: str = "") -> Cell | None:
        place = self.place.get(key)
        if place is None:
            return None
        label = label or self.table.rows[place].name
        return {"r": label, "v": label, "t": "text", "to": [self.table.id, place]}

    def add(
        self,
        group: Group,
        columns: list[Column],
        found: Callable[[Hashable], tuple[list[Cell | None], list | None] | None],
    ) -> None:
        """`found` gives the cells, and where they are from: [table, row, file, line]."""
        empty: tuple = ([None] * len(columns), None)
        rows = [found(key) or empty for key in self.keys]
        used = [i for i in range(len(columns)) if any(cells[i] is not None for cells, _ in rows)]
        if not used:
            return
        self.table.groups.append(group)
        for index in used:
            column = columns[index]
            self.table.columns.append(
                Column(self._unique(column.name, group), column.source, column.note,
                       len(self.table.groups) - 1)
            )  # fmt: skip
        for row, (cells, origin) in zip(self.table.rows, rows, strict=True):
            row.cells += [cells[i] for i in used]
            row.origins.append(origin)

    def _unique(self, name: str, group: Group) -> str:
        """Two files can use the same name, and a program that reads the JSON needs both."""
        if name == "value" or re.fullmatch(r"\[\d+\]", name):
            name = f"{group.symbol}{'' if name == 'value' else name}"
        elif name in self._names:
            name = f"{group.symbol or group.title}.{name}"
        base, count = name, 1
        while name in self._names:
            count += 1
            name = f"{base} ({count})"
        self._names.add(name)
        return name

    def summary(self, names: list[str], cells: Callable[[Hashable], list[Cell | None]]) -> None:
        columns = [Column(name, "struct") for name in names]
        self.add(Group("Summary"), columns, lambda key: (cells(key), None))

    def join(
        self, source: Part | None, how: str, row_of: Callable[[Hashable], Row | None],
        own: bool = False,
    ) -> None:  # fmt: skip
        """All columns of an array, with the row that `row_of` finds."""
        if source is None:
            return
        if own:
            self.joined.add(source.symbol)
        file = source.table.file
        columns = source.table.columns
        # A number with several values in its bits is only shown as these values
        packed = {c.name.rpartition(".")[0] for c in columns if c.source == "bits"}
        shown = [i for i, c in enumerate(columns) if c.name not in packed]

        def found(key):
            row = row_of(key)
            if row is None or row.kind:
                return None
            place = source.start + row.index
            return [row.cells[i] for i in shown], [source.table.id, place, file, row.line]

        group = Group(PurePosixPath(file).name, source.symbol, how, own)
        self.add(group, [columns[i] for i in shown], found)

    def same_number(self, links: Links, *symbols: str) -> None:
        for symbol in symbols:
            source = part(links, symbol)
            self.join(source, "same number", source.row if source else lambda _: None, own=True)

    def same_name(self, links: Links, modules: str) -> None:
        """Tables that nobody told us about, such as reports: their rows have the same names."""
        if len(self.by_name) < 1:
            return
        for symbol, (table, _) in list(links.by_symbol.items()):
            if symbol in self.joined or not re.match(modules, table.module):
                continue
            source = part(links, symbol)
            named = [row for row in source if row.name and not row.kind]
            rows: dict[Hashable, Row] = {}
            for row in named:
                key = self.by_name.get(spelling(row.name))
                if key is not None:
                    rows.setdefault(key, row)
            if named and len(rows) >= len(named) * _ENOUGH:
                self.join(source, "same name", rows.get, own=True)

    def defines(self, names: Names, prefix: str) -> None:
        """A define for each object, such as DEM_DEBPARAM_IDX_<event>."""

        def found(key):
            macro = names.of(prefix, self.table.rows[self.place[key]].name)
            if macro is None:
                return None
            value = names.value(macro.name)
            cell: Cell = {
                "r": macro.body,
                "t": "int" if integer(macro.body) is not None else "text",
            }
            if cell["t"] != "int" and value is not None:
                cell |= {"t": "expression"}
            if value is not None:
                cell["v"] = value
            files[macro.file] = files.get(macro.file, 0) + 1
            return [cell], [None, None, macro.file, macro.line]

        files: dict[str, int] = {}
        group = Group("", f"{prefix}…", "name of the define", True)
        self.add(group, [Column(prefix.rstrip("_"), "struct")], found)
        if files:
            group.title = PurePosixPath(max(files, key=files.get)).name


def spelling(name: str) -> str:
    """The same for all ways in which the generators write one name."""
    return _SPELLINGS.sub("", name).upper()


def _value(cell: Cell | None):
    return cell.get("v") if cell else None


def _bits(mask: int, names: dict[int, str]) -> list[str]:
    return [names.get(i, f"bit {i}") for i in range(mask.bit_length()) if mask >> i & 1]


# Diagnostics


class _Diagnostics:
    """Events, DTCs and the functions that events block. Each of them knows the other two."""

    def __init__(self, links: Links, names: Names):
        self.links, self.names = links, names
        main = part(links, "Dem_EvtParam_32")
        events = names.numbers("DemConf_DemEventParameter_") or {
            row.index: row.name for row in main or () if row.index and row.name
        }
        codes = part(links, "Dem_Cfg_CalibDtc_32")
        dtcs = names.numbers("DemConf_DemDTCClass_") or {
            row.index: row.name for row in codes or () if row.index and row.name
        }
        functions = names.numbers("FiMConf_FiMFID_")
        self.events = Objects("Events", "Diagnostic events", _numbered(events))
        self.dtcs = Objects("DTCs", "DTCs", _numbered(dtcs))
        self.functions = Objects("Functions", "Functions with inhibition", _numbered(functions))
        self.codes = codes
        self.dtc_of = self._dtc_of(events)
        self.blocks = self._blocks(events)

    def _dtc_of(self, events: dict[int, str]) -> dict[int, int]:
        """From the map of Dem, and without it from the report."""
        found = {}
        if source := part(self.links, "Dem_MapEventIdToDtcId"):
            for event in events:
                row = source.row(event)
                value = _value(row.cells[0]) if row and row.cells else None
                if isinstance(value, int) and value in self.dtcs.place:
                    found[event] = value
        elif source := part(self.links, "Dem_DDL"):
            for row in source:
                event = self.events.by_name.get(spelling(row.name))
                dtc = source.value(row, "^DTCClassRef")
                key = self.dtcs.by_name.get(spelling(str(dtc)))
                if event is not None and key is not None:
                    found[event] = key
        return found

    def _blocks(self, events: dict[int, str]) -> dict[int, list[int]]:
        """The functions of each event: FiM has the first one of each event in a long list."""
        offsets = part(self.links, "FiM_Cfg_NumOffsetEvent_auo")
        source = part(self.links, "FiM_CfgInhibitSourceMatrix_au16")
        found: dict[int, list[int]] = {}
        if not offsets or not source:
            return found
        for event in events:
            first, after = offsets.row(event), offsets.row(event + 1)
            start = _value(first.cells[0]) if first else None
            end = _value(after.cells[0]) if after else None
            if isinstance(start, int) and isinstance(end, int):
                rows = [source.row(i) for i in range(max(start, 0), min(end, source.length))]
                found[event] = [v for r in rows if isinstance(v := _value(r.cells[0]), int)]
        return found

    def _dtc_code(self, dtc: object) -> Cell | None:
        row = self.codes.row(dtc) if self.codes else None
        cell = next((c for c in reversed(row.cells) if c), None) if row else None
        value = _value(cell)
        return {"r": f"0x{value:06X}", "v": value, "t": "int"} if isinstance(value, int) else None

    def _events_list(self, events: Iterable[int]) -> Cell | None:
        table, place = self.events.table, self.events.place
        return several([(table.rows[place[e]].name, table.id, place[e]) for e in events])

    def make(self) -> list[Table]:
        self._make_events()
        events_of: dict[int, list[int]] = {}
        for event, dtc in self.dtc_of.items():
            events_of.setdefault(dtc, []).append(event)
        self.dtcs.summary(
            ["DTC code", "Events", "Number of events"],
            lambda key: [
                self._dtc_code(key), self._events_list(events_of.get(key, ())),
                number(len(events_of.get(key, ()))),
            ],
        )  # fmt: skip
        self.dtcs.same_number(self.links, "Dem_Cfg_CalibDtc_32", "Dem_Cfg_Dtc_8", "Dem_DtcSeverity")
        self.dtcs.same_name(self.links, "Dem|rba_Dem|Dcm")
        self.dtcs.defines(self.names, "DemConf_DemDTCClass_")

        blocked_by: dict[int, list[int]] = {}
        for event, functions in self.blocks.items():
            for function in functions:
                blocked_by.setdefault(function, []).append(event)
        self.functions.summary(
            ["Blocked by", "Number of events"],
            lambda key: [
                self._events_list(blocked_by.get(key, ())), number(len(blocked_by.get(key, ())))
            ],
        )  # fmt: skip
        self.functions.same_name(self.links, "FiM|Dem")
        self.functions.defines(self.names, "FiMConf_FiMFID_")
        return [o.table for o in (self.events, self.dtcs, self.functions) if o.keys]

    def _make_events(self) -> None:
        events, links, main = self.events, self.links, part(self.links, "Dem_EvtParam_32")
        # Which of the three arrays has a setting is not the same in all projects
        arrays = ("Dem_EvtParam_32", "Dem_EvtParam_16", "Dem_EvtParam_8")
        parameters = [found for symbol in arrays if (found := part(links, symbol))]

        def setting(key, pattern: str) -> Cell | None:
            for array in parameters:
                if array.table.column(pattern) is not None:
                    return array.cell(array.row(key), pattern)
            return None

        conditions = self.names.numbers("DemConf_DemEnableCondition_")
        storage = self.names.numbers("DemConf_DemStorageCondition_")

        def functions(key) -> Cell | None:
            table, place = self.functions.table, self.functions.place
            return several([
                (table.rows[place[f]].name if f in place else str(f),
                 table.id if f in place else None, place.get(f, 0))
                for f in dict.fromkeys(self.blocks.get(key, ()))
            ])  # fmt: skip

        def behind(name: str, prefix: str) -> str | None:
            """The define of a group can be behind another one, such as DEM_ENCO_<event>."""
            for _ in range(5):
                if name.startswith(prefix):
                    return name
                macro = self.names.macro(name)
                if not macro:
                    break
                name = macro.body.strip("() ")
            return None

        def group(key, pattern: str, prefix: str, known: dict[int, str]) -> Cell | None:
            """DEM_ENCOGRPIDX_X is the number of a group, and DEM_ENCOGROUP_X has its bits."""
            cell = setting(key, pattern)
            said = (cell or {}).get("s", ())
            by_name = [n for name in said if (n := behind(name, prefix))]
            # A plain number is only surely the number of a group if the field is named so
            numbered = any(array.table.column(f"{pattern}.*Index") is not None
                           for array in parameters)  # fmt: skip
            value = _value(cell) if numbered else None
            by_number = self.names.numbers(prefix).get(value) if value else None
            for name in by_name or ([prefix + by_number] if by_number else []):
                macro = self.names.macro(name.replace("GRPIDX_", "GROUP_"))
                if macro and macro.name != name:
                    masks = [integer(p.strip()) for p in macro.body.strip("{} ").split("|")]
                    if None not in masks:
                        return text(", ".join(_bits(reduce(or_, masks), known)))
            return None

        events.summary(
            ["Event ID", "DTC", "DTC code", "Blocks", "Enable conditions", "Storage conditions"],
            lambda key: [
                number(key), self.dtcs.jump(self.dtc_of.get(key)),
                self._dtc_code(self.dtc_of.get(key)), functions(key),
                group(key, "EnableCondition(GroupIndex|s$)", "DEM_ENCOGRPIDX_", conditions),
                group(key, "StorageCondition(GroupIndex|s$)", "DEM_STOCOGRPIDX_", storage),
            ],
        )  # fmt: skip
        events.same_number(
            links, "Dem_EvtParam_32", "Dem_EvtParam_16", "Dem_EvtParam_8", "Dem_MapEventIdToDtcId"
        )
        environment = part(links, "DEM_CFG_ENVEVENTID2ENVDATA")
        if environment and main and environment.length == main.length:
            events.same_number(links, environment.symbol)  # else it does not count like events
        self._debouncing(setting)
        # The numbers in these lists are of no use alone. What they mean is under "Blocks"
        events.joined |= {
            "FiM_Cfg_NumOffsetEvent_auo",
            "FiM_CfgInhibitSourceMatrix_au16",
            "FiM_CfgInhibitMaskMatrix_au16",
        }
        events.same_name(links, "Dem|rba_Dem|FiM")
        events.defines(self.names, "DEM_DEBPARAM_IDX_")
        events.defines(self.names, "DEM_ENCO_")
        events.defines(self.names, "DemConf_DemEventParameter_")
        for symbol in ("Dem_Cfg_Dtc_8", "Dem_DtcSeverity"):
            source = part(links, symbol)
            if source:
                events.join(
                    source, "through its DTC",
                    lambda key, source=source: source.row(self.dtc_of.get(key)),
                )  # fmt: skip

    def _debouncing(self, setting: Callable[[Hashable, str], Cell | None]) -> None:
        """The method says which of three tables has the parameters, the index says which row."""
        methods = self.names.numbers("DEM_DEBMETH_IDX_")

        def method(key) -> str:
            cell = setting(key, "DebounceMethodIndex")
            said = " ".join((cell or {}).get("s", ()))
            return (said or methods.get(_value(cell), "")).upper()

        for symbol, words in (
            ("DEM_CFG_DEBMONINTERNAL_PARAMSET", ("MONINTERNAL",)),
            ("DEM_CFG_DEBARTIME_PARAMSET1", ("ARTIME",)),
            ("DEM_CFG_DEBCOUNTERCLASS_PARAMSETS", ("ARCTR", "COUNTER")),
        ):
            source = part(self.links, symbol)

            def row(key, source=source, words=words) -> Row | None:
                if source and any(word in method(key) for word in words):
                    return source.row(_value(setting(key, "DebounceParamSettingIndex")))
                return None

            self.events.join(source, "through its debounce method and index", row)


def _numbered(names: dict[int, str]) -> list[tuple[Hashable, int, str]]:
    return [(i, i, names[i]) for i in sorted(names)]


# Memory


def nvm_blocks(links: Links, names: Names) -> list[Table]:
    blocks = part(links, "NvM_Prv_BlockDescriptors_acst")
    fee = part(links, "rba_FeeFs2_Prv_Cfg_BlockPropertiesTable_ast")
    if not blocks:
        return []
    persistent = {}
    ids = part(links, "NvM_Prv_PersId_BlockId_acst")
    for row in ids or ():
        values = [_value(c) for c in row.cells]
        if len(values) >= 2:
            persistent[values[1]] = values[0], row
    made = Objects("NVRAM_blocks", "NVRAM blocks", [(r.index, r.index, r.name) for r in blocks])

    def fee_row(key) -> Row | None:
        memory = blocks.cell(blocks.row(key), "idBlockMemIf")
        # Blocks that are only in the RAM have a plain 0 there, which is no row
        return fee.row(_value(memory)) if fee and memory and memory.get("s") else None

    def cells(key) -> list[Cell | None]:
        row, found = blocks.row(key), fee_row(key)
        return [
            number(persistent.get(key, (None,))[0]),
            blocks.cell(row, r"^nrBlockBytes(?!Stored)"), blocks.cell(row, "BytesStored"),
            fee.jump(found) if fee and found else None,
            fee.cell(found, "len", r"^\[2\]$") if fee else None,
        ]  # fmt: skip

    made.summary(["Persistent ID", "Bytes", "Bytes stored", "Fee block", "Fee length"], cells)
    made.same_number(links, "NvM_Prv_BlockDescriptors_acst")
    made.join(fee, "through idBlockMemIf", fee_row, own=True)
    made.join(ids, "block ID in it", lambda key: persistent.get(key, (0, None))[1], own=True)
    made.same_name(links, "NvM|Fee|rba_Fee|MemIf|Dem")
    for prefix in ("NvMConf_NvMBlockDescriptor_", "FeeConf_FeeBlockConfiguration_",
                   "NVM_CFG_NV_BLOCK_LENGTH_"):  # fmt: skip
        made.defines(names, prefix)
    return [made.table]


# Communication


class _Communication:
    """From a CAN message over the PDU router to the signals of Com, and back."""

    def __init__(self, links: Links, names: Names):
        self.links, self.names = links, names
        self.controllers = part(links, "CanIf_CtrlGen_a")
        self.signals = Objects("Signals", "Signals", [
            ((direction, row.index), row.index, row.name)
            for direction in ("Tx", "Rx")
            for row in part(links, f"Com_Prv_x{direction}SigCfg_acst") or ()
        ])  # fmt: skip
        self.signals_of: dict[tuple[str, int], list[int]] = {}  # direction and I-PDU: rows
        for direction, index in self.signals.keys:
            source = part(links, f"Com_Prv_x{direction}SigCfg_acst")
            pdu = source.value(source.row(index), r"i-?pdu")
            if isinstance(pdu, int):
                place = self.signals.place[direction, index]
                self.signals_of.setdefault((direction, pdu), []).append(place)
        self.messages: dict[tuple[str, int], list[Cell]] = {}  # direction and I-PDU: CAN messages
        self.can_ids: dict[tuple[str, int], list[Cell]] = {}

    def make(self) -> list[Table]:
        tables = [t for t in (self._messages("Rx"), self._messages("Tx"), self._signals()) if t]
        return tables

    def _signal_list(self, direction: str, target: Cell | None) -> tuple[Cell | None, Cell | None]:
        table, row = (target or {}).get("to", ("", 0))
        if not table.startswith("Com."):
            return None, None
        places = self.signals_of.get((direction, row), [])
        rows = self.signals.table.rows
        listed = several([(rows[p].name or str(p), self.signals.table.id, p) for p in places])
        return listed, number(len(places)) if self.signals.keys else None

    def _controller(self, index: object) -> Cell | None:
        if not isinstance(index, int):
            return None
        row = self.controllers.row(index) if self.controllers else None
        return self.controllers.jump(row) if self.controllers and row else number(index)

    def _messages(self, direction: str) -> Table | None:
        receive = direction == "Rx"
        symbol = "CanIf_Prv_RxPduConfig_tacst" if receive else "CanIf_TxPduGen_a"
        pdus = part(self.links, symbol)
        if not pdus:
            return None
        router = part(self.links, "PduR_CanIfRxToUp" if receive else "PduR_CanIfTxToUp")
        objects = part(self.links, "CanIf_Prv_HrhConfig_tacst")
        i_pdus = part(self.links, f"Com_Prv_x{direction}IpduCfg_acst")
        owners = {} if receive else controllers_of_pdus(self.links)
        made = Objects(
            "CAN_receive" if receive else "CAN_send",
            "Received CAN messages" if receive else "Sent CAN messages",
            [(row.index, row.index, row.name) for row in pdus],
        )

        def handle(key) -> Row | None:
            return objects.row(pdus.value(pdus.row(key), "hrh")) if objects else None

        def route(key) -> Row | None:
            row = pdus.row(key)
            if not router or not row:
                return None
            if receive:
                found = first_symbol(row, "PduRConf_PduRSrcPdu_")
                return router.row(_value(found[1])) if found and "CanIf2PduR" in found[0] else None
            user = pdus.cell(row, "user(ul)?$", "txuser")
            if user and (user["r"] == "PDUR" or "PduR" in str(names_in(row))):
                return router.row(pdus.value(row, "targetpdu"))
            return None

        def other_side(key) -> tuple[Cell | None, Cell | None]:
            if found := route(key):
                return target_of(self.links, found)
            row = pdus.row(key)
            if not receive:
                return pdus.cell(row, "user(ul)?$", "txuser"), None
            if first_symbol(row, "PduRConf_PduRSrcPdu_"):
                return text("PduR"), None
            if found := first_symbol(row, "XcpConf_"):
                return text("Xcp"), text(found[0].removeprefix("XcpConf_"))
            return None, None

        def i_pdu(key) -> Row | None:
            table, row = (other_side(key)[1] or {}).get("to", ("", 0))
            return i_pdus.row(row - i_pdus.start) if i_pdus and i_pdus.table.id == table else None

        def cells(key) -> list[Cell | None]:
            row = pdus.row(key)
            controller = owners.get(key)
            if receive and objects:
                controller = objects.value(handle(key), "ctrl|controller")
            module, target = other_side(key)
            listed, count = self._signal_list(direction, target)
            identifier = can_id(pdus.value(row, r"can_?id(?!.?type)"))
            if (found := i_pdu(key)) is not None:
                self.messages.setdefault((direction, found.index), []).append(made.jump(key))
                if identifier:
                    self.can_ids.setdefault((direction, found.index), []).append(identifier)
            return [
                identifier, pdus.cell(row, r"can_?id.?type"), pdus.cell(row, r"dlc|len"),
                self._controller(controller), module, target, count, listed,
            ]  # fmt: skip

        made.summary(
            ["CAN ID", "ID type", "Length", "Controller", "Goes to" if receive else "Comes from",
             "PDU there", "Signals", "Names of the signals"], cells,
        )  # fmt: skip
        made.same_number(self.links, symbol)
        if receive:
            made.join(objects, "through its receive object", handle, own=True)
        made.join(router, "through the PDU router", route, own=True)
        made.join(i_pdus, "through the PDU router", i_pdu)
        made.same_name(self.links, "CanIf")
        kind = "CanIfRxPduCfg" if receive else "CanIfTxPduCfg"
        made.defines(self.names, f"CanIfConf_{kind}_")
        return made.table

    def _signals(self) -> Table | None:
        if not self.signals.keys:
            return None
        parts = {
            d: (part(self.links, f"Com_Prv_x{d}SigCfg_acst"),
                part(self.links, f"Com_Prv_x{d}IpduCfg_acst"))
            for d in ("Tx", "Rx")
        }  # fmt: skip

        def i_pdu(key) -> Row | None:
            signals, pdus = parts[key[0]]
            return pdus.row(signals.value(signals.row(key[1]), r"i-?pdu")) if pdus else None

        def cells(key) -> list[Cell | None]:
            signals, pdus = parts[key[0]]
            row, found = signals.row(key[1]), i_pdu(key)
            pdu = signals.cell(row, r"i-?pdu")
            place = (key[0], _value(pdu))
            messages = self.messages.get(place, [])
            ids = self.can_ids.get(place, [])
            return [
                text("sent" if key[0] == "Tx" else "received"),
                (pdus.jump(found) if pdus and found else None) or pdu,
                messages[0] if len(messages) == 1 else several(
                    [(m["r"], *m["to"]) for m in messages]
                ),
                ids[0] if len(ids) == 1 else text(", ".join(i["r"] for i in ids)),
                signals.cell(row, r"^bit_?pos", "bit ?position"),
                signals.cell(row, r"^bit_?size", "bit ?(size|length)"),
                signals.cell(row, r"^initval", "^init"),
            ]  # fmt: skip

        self.signals.summary(
            ["Direction", "I-PDU", "CAN message", "CAN ID", "Bit position", "Bit size",
             "Initial value"], cells,
        )  # fmt: skip
        for direction, (signals, pdus) in parts.items():
            of = lambda key, d=direction: key[0] == d  # noqa: E731
            if signals:
                self.signals.join(
                    signals, "same number",
                    lambda key, s=signals, of=of: s.row(key[1]) if of(key) else None, own=True,
                )  # fmt: skip
                self.signals.join(
                    pdus, "through its I-PDU", lambda key, of=of: i_pdu(key) if of(key) else None
                )
        return self.signals.table


def objects(links: Links, names: Names) -> list[Table]:
    return [
        *_Communication(links, names).make(),
        *_Diagnostics(links, names).make(),
        *nvm_blocks(links, names),
    ]
