"""Brings the messages and signals of a DBC or KCD file into the configuration.

A message is spread over four modules, and the references between them hold it together:

    CanIfRxPduCfg -> Pdu -> PduRRoutingPath -> Pdu -> ComIPdu -> ComSignal, several
    CanIfTxPduCfg -> Pdu <- PduRRoutingPath <- Pdu <- ComIPdu -> ComSignal, several

One that is there is found by its CAN ID, and gets the lengths, the places of the signals and the
times of the file. A new one is a copy of a message that is there, with other names, IDs and
signals. So all that the file does not say, such as the hardware object or the settings of the
vendor, is as in this message. Nothing is ever deleted.
"""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field

import cantools
from cantools.database.can import Database, Message, Signal

from app.arxml.document import Container
from app.arxml.edits import Edit
from app.errors import ToolError

# Kind, ID, type of the ID, and the reference to the Pdu
_CANIF = {
    "rx": ("CanIfRxPduCfg", "CanIfRxPduCanId", "CanIfRxPduCanIdType", "CanIfRxPduRef"),
    "tx": ("CanIfTxPduCfg", "CanIfTxPduCanId", "CanIfTxPduCanIdType", "CanIfTxPduRef"),
}
_WORDS = {"rx": "received", "tx": "sent"}
_LENGTHS = ("CanIfRxPduDataLength", "CanIfRxPduDlc", "CanIfTxPduDlc")
# Numbers that the tool gives itself, or that have to be free if somebody gave them
_HANDLES = {
    "CanIfRxPduId", "CanIfTxPduId", "PduRSourcePduHandleId", "PduRDestPduHandleId",
    "ComIPduHandleId", "ComHandleId",
}  # fmt: skip
_PERIOD = "ComTxModeTimePeriod"
_POSITION, _SIZE = "ComBitPosition", "ComBitSize"
_ENDIAN, _TYPE, _INITIAL = "ComSignalEndianness", "ComSignalType", "ComSignalInitValue"
_NOBODY = {"Vector__XXX", ""}
FORMATS = (".dbc", ".kcd")

_last: list[tuple[str, Database]] = []  # the page sends the same file several times


def read(name: str, data: bytes) -> Database:
    kind = name.lower()[-4:]
    if kind not in FORMATS:
        raise ToolError("Choose a DBC or KCD file.")
    sum = hashlib.sha256(kind.encode() + data).hexdigest()
    for known, database in _last:
        if known == sum:
            return database
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    try:
        database = cantools.database.load_string(text, kind[1:], strict=False)
    except Exception as error:  # each format has its own ones
        why = " ".join(str(error).split())[:200]
        raise ToolError(f"This file cannot be read: {why or type(error).__name__}") from error
    if not isinstance(database, Database):
        raise ToolError("This file has no CAN messages.")
    _last[:] = [(sum, database), *_last[:1]]
    return database


@dataclass(eq=False)
class Chain:
    """One message through all modules, as far as it goes."""

    way: str  # rx or tx
    id: int
    extended: bool
    canif: Container
    lower: Container | None = None
    route: Container | None = None
    upper: Container | None = None
    ipdu: Container | None = None
    alone: bool = True  # no other way in PduR
    signals: list[Container] = field(default_factory=list)
    grouped: list[Container] = field(default_factory=list)  # in signal groups
    controller: str = ""
    hardware: str = ""

    @property
    def name(self) -> str:
        return self.canif.name

    @property
    def cyclic(self) -> bool:
        return self.ipdu is not None and bool(_period(self.ipdu))

    @property
    def whole(self) -> bool:
        """It can be the model for a new message."""
        there = (self.lower, self.route, self.upper, self.ipdu)
        return all(there) and self.alone and bool(self.signals) and not self.grouped

    def containers(self) -> list[Container]:
        """Without the signals, each once."""
        found = (self.canif, self.lower, self.route, self.upper, self.ipdu)
        return list(dict.fromkeys(c for c in found if c))


def _period(ipdu: Container) -> Container | None:
    return next((c for c in ipdu.all() if _number(c.text(_PERIOD))), None)


def _number(text: str) -> float | int | None:
    try:
        return int(text, 0)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return None


class Import:
    def __init__(self, edit: Edit, database: Database, order: str = ""):
        self.edit, self.database = edit, database
        self.file_of: dict[Container, str] = {}
        self.kinds: dict[str, list[Container]] = defaultdict(list)
        for file, container in edit.everything():
            self.file_of[container] = file
            self.kinds[container.last].append(container)
        self.chains = self._chains()
        self.order = order or self._order()
        self.node = ""
        self.next: dict[str, int] = {}
        self.set: dict[Container, dict[str, list[str]]] = defaultdict(dict)
        self.errors: list[str] = []
        self.messages: list[dict] = []

    # What is there

    def _to(self, container: Container, column: str, kind: str) -> list[Container]:
        """What its references go to. A path should be there only once, but files can be wrong."""
        found = (self.edit.at(v.text) for v in container.of(column))
        return [c for places in found for _f, c in places[:20] if c.last == kind]

    def _chains(self) -> list[Chain]:
        ends: dict[Container, list[tuple[Container, set, set]]] = defaultdict(list)
        for route in self.kinds["PduRRoutingPath"]:
            sources = {p for c in route.all() for p in self._to(c, "PduRSrcPduRef", "Pdu")}
            targets = {p for c in route.all() for p in self._to(c, "PduRDestPduRef", "Pdu")}
            for pdu in sources | targets:
                ends[pdu].append((route, sources, targets))
        ipdus = {p: i for i in self.kinds["ComIPdu"] for p in self._to(i, "ComPduIdRef", "Pdu")}
        found = []
        for way, (kind, id, type, reference) in _CANIF.items():
            for canif in self.kinds[kind]:
                number = _number(canif.text(id))
                if not isinstance(number, int):
                    continue
                chain = Chain(way, number, "EXTENDED" in canif.text(type).upper(), canif)
                chain.lower = next(iter(self._to(canif, reference, "Pdu")), None)
                ways = ends.get(chain.lower, [])
                for route, sources, targets in ways:
                    if chain.lower not in (sources if way == "rx" else targets):
                        continue
                    for pdu in targets if way == "rx" else sources:
                        if pdu in ipdus or chain.route is None:
                            chain.route, chain.upper = route, pdu
                            chain.ipdu = ipdus.get(pdu)
                            chain.alone = len(ways) == len(sources) == len(targets) == 1
                        if chain.ipdu:
                            break
                if chain.ipdu:
                    chain.signals = self._to(chain.ipdu, "ComIPduSignalRef", "ComSignal")
                    groups = self._to(chain.ipdu, "ComIPduSignalGroupRef", "ComSignalGroup")
                    chain.grouped = [
                        c for g in groups for c in g.children if c.last == "ComGroupSignal"
                    ]
                self._place(chain)
                found.append(chain)
        return found

    def _place(self, chain: Chain) -> None:
        """The controller: over the hardware objects, which have other names in each version."""
        level, seen = [chain.canif], set()
        for depth in range(5):
            outer, level = level, []
            for container in outer:
                for value in container.values:
                    if value.reference and (places := self.edit.at(value.text)):
                        target = places[0][1]
                        if target.last == "CanIfCtrlCfg":
                            chain.controller = target.name
                            return
                        if depth == 0 and re.search("Hrh|Hth|Buffer|Hoh", value.column):
                            chain.hardware = target.path
                        if target not in seen and target.kind.startswith("CanIf/"):
                            seen.add(target)
                            level.append(target)

    def _order(self) -> str:
        """Which bit of a big-endian signal the files here name: AUTOSAR tools do not agree."""
        votes = {"msb": 0, "lsb": 0}
        by_id = {(m.frame_id, m.is_extended_frame): m for m in self.database.messages}
        for chain in self.chains:
            if message := by_id.get((chain.id, chain.extended)):
                for signal, container in self._pairs(chain, message, by_place=False)[0]:
                    now = _number(container.text(_POSITION))
                    if signal.byte_order == "big_endian" and signal.length > 1:
                        for order in votes:
                            votes[order] += now == _position(signal, order)
        if votes["msb"] == votes["lsb"]:
            return ""
        return max(votes, key=votes.get)

    @property
    def controllers(self) -> list[str]:
        return sorted({c.controller for c in self.chains if c.controller})

    def _at(self, controller: str) -> list[Chain]:
        """Also those of which the controller could not be found, so that none is made twice."""
        return [c for c in self.chains if not controller or c.controller in ("", controller)]

    def options(self, controller: str = "") -> dict:
        """What there is to choose from."""
        names: dict[str, dict] = {
            n.name: {"name": n.name, "rx": 0, "tx": 0} for n in self.database.nodes
        }
        for message in self.database.messages:
            for way, nodes in (("tx", message.senders), ("rx", message.receivers)):
                for node in set(nodes) - _NOBODY:
                    names.setdefault(node, {"name": node, "rx": 0, "tx": 0})[way] += 1
        return {
            "nodes": sorted((n for n in names.values() if n["name"] not in _NOBODY),
                            key=lambda n: -n["rx"] - n["tx"]),
            "controllers": self.controllers,
            "models": {
                way: [c.name for c in self._at(controller) if c.way == way and c.whole]
                for way in _WORDS
            },
            "order": self.order, "messages": len(self.database.messages),
        }  # fmt: skip

    # What to change

    def run(self, node: str, controller: str, models: dict[str, str]) -> None:
        self.node = node
        chains = self._at(controller)
        if not controller and len(self.controllers) > 1:
            self.errors.append(
                "The files have several CAN controllers. Choose the one of this file."
            )
            return
        there = {(c.way, c.id, c.extended): c for c in chains}
        chosen: dict[str, list[Chain]] = {}
        for way, name in models.items():
            chosen[way] = [c for c in chains if c.way == way and c.whole and name in ("", c.name)]
        seen = set()
        for message in self.database.messages:
            for way, nodes in (("tx", message.senders), ("rx", message.receivers)):
                if node not in nodes:
                    continue
                chain = there.get((way, message.frame_id, message.is_extended_frame))
                if chain:
                    seen.add(chain)
                state, why = self._one(way, message, chain, chosen[way])
                self.messages.append({
                    "name": message.name, "id": message.frame_id, "way": way, "state": state,
                    "why": why, "extended": message.is_extended_frame,
                })  # fmt: skip
        for chain in chains:
            if chain not in seen and chain.ipdu:
                self.messages.append({
                    "name": chain.name, "id": chain.id, "way": chain.way, "state": "gone",
                    "why": "Not in the file for this node. It stays as it is.",
                    "extended": chain.extended,
                })  # fmt: skip
        for container, values in self.set.items():
            self.edit.set(self.file_of[container], container, values)

    def _one(
        self, way: str, message: Message, chain: Chain | None, models: list[Chain]
    ) -> tuple[str, str]:
        if message.is_multiplexed():
            return "skipped", "It has multiplexed signals, which need IpduM. Do this one by hand."
        if self._asks(message, chain):
            return (
                "skipped",
                "It is not known how these files count the bits of big-endian signals.",
            )
        if chain is None:
            if not models:
                return "skipped", (
                    f"There is no {_WORDS[way]} message with CanIf, PduR, Com and signals that it "
                    "could be made like. Make one in your AUTOSAR editor first."
                )
            return self._new(way, message, models)
        if not chain.ipdu:
            return "skipped", "It does not go to Com, so it is left as it is."
        return self._update(chain, message)

    def _asks(self, message: Message, chain: Chain | None) -> bool:
        if self.order or not any(
            s.byte_order == "big_endian" and s.length > 1 for s in message.signals
        ):
            return False
        text = (
            "The file has big-endian signals. Choose which bit “ComBitPosition” means for your "
            "tool, because the files here have none to learn it from."
        )
        if text not in self.errors:
            self.errors.append(text)
        return True

    def _put(self, container: Container, column: str, text: str) -> bool:
        """Only if it has such a value, and it is another one."""
        old = self.set[container].get(column, [container.text(column)])[0]
        if not container.of(column) or old == text:
            return False
        a, b = _number(old), _number(text)
        if a is not None and a == b:
            return False
        if isinstance(b, int) and old.lower().startswith("0x"):
            text = hex(b)
        self.set[container][column] = [text]
        return True

    def _update(self, chain: Chain, message: Message) -> tuple[str, str]:
        done, why = False, []
        for pdu in dict.fromkeys((chain.lower, chain.upper)):
            done |= bool(pdu) and self._put(pdu, "PduLength", str(message.length))
        for column in _LENGTHS:
            done |= self._put(chain.canif, column, str(message.length))
        if chain.way == "tx" and message.cycle_time:
            if period := _period(chain.ipdu):
                done |= self._put(period, _PERIOD, f"{message.cycle_time / 1000:g}")
            else:
                why.append(f"The file has a cycle of {message.cycle_time} ms, and Com has none")
        pairs, new, left = self._pairs(chain, message)
        new = self._wanted(chain.way, new)
        for signal, container in pairs:
            for column, text in self._place_of(signal, container).items():
                done |= self._put(container, column, text)
            initial = _initial(signal)
            if initial is not None:
                done |= self._put(container, _INITIAL, initial)
        if new and chain.grouped:
            why.append(f"New, but it has signal groups, so add them by hand: {_list(new)}")
        elif new:
            model = (chain.signals or [None])[0]
            model = model or next((s for c in self.chains for s in c.signals), None)
            if model is None:
                why.append(f"New, but no signal is there to make them like: {_list(new)}")
            else:
                now = [v.text for v in chain.ipdu.of("ComIPduSignalRef")]
                old = next((s for s, c in pairs if c is model), None)
                paths = [self._signal(model, old, s, "", "") for s in new]
                self.set[chain.ipdu]["ComIPduSignalRef"] = [*now, *paths]
                done = True
        if left:
            why.append(f"Not in the file any more, but still here: {_list(left)}")
        return "changed" if done else "same", ". ".join(why)

    def _wanted(self, way: str, signals: list[Signal]) -> list[Signal]:
        """Of a received message, only what is for this node."""
        return [s for s in signals if way == "tx" or self.node in s.receivers]

    def _pairs(
        self, chain: Chain, message: Message, by_place: bool = True
    ) -> tuple[list[tuple[Signal, Container]], list[Signal], list[Container]]:
        """Which signal is which: by its name in the name, else by the same place and size."""
        rest, found = [*chain.signals, *chain.grouped], []
        # Long names first, so that Speed does not take what is of SpeedLimit
        for signal in sorted(message.signals, key=lambda s: -len(s.name)):
            fits = [c for c in rest if _has(c.name, signal.name)]
            if fits:
                best = min(fits, key=lambda c: len(c.name))
                rest.remove(best)
                found.append((signal, best))
        named = {id(s) for s, _c in found}
        others = [s for s in message.signals if id(s) not in named]
        if by_place:
            for signal in list(others):
                for container in rest:
                    same = _number(container.text(_POSITION)) == _position(signal, self.order)
                    if same and _number(container.text(_SIZE)) == signal.length:
                        self.edit.notes.append(
                            f"{message.name}: “{container.name}” has the place of “{signal.name}”, "
                            "so it is taken for the same signal. Its name stays."
                        )
                        rest.remove(container)
                        others.remove(signal)
                        found.append((signal, container))
                        break
        return found, others, rest

    def _place_of(self, signal: Signal, container: Container, new: bool = False) -> dict[str, str]:
        found = {_POSITION: str(_position(signal, self.order)), _SIZE: str(signal.length)}
        if container.text(_ENDIAN) != "OPAQUE":
            found[_ENDIAN] = signal.byte_order.upper()
        now = container.text(_TYPE)
        if now and not now.endswith(("_N", "_DYN")):
            if new or not _holds(now, signal):
                found[_TYPE] = _type(signal)
        elif now:
            self.edit.notes.append(f"“{container.name}” is of type {now}. Check its length.")
        return found

    # New ones

    def _new(self, way: str, message: Message, models: list[Chain]) -> tuple[str, str]:
        by_id = {(m.frame_id, m.is_extended_frame): m for m in self.database.messages}
        shared = defaultdict(int)
        for chain in self.chains:
            shared[chain.hardware] += 1

        def fits(chain: Chain) -> tuple:
            own = by_id.get((chain.id, chain.extended))
            return (
                chain.cyclic == bool(message.cycle_time) or way == "rx",
                own is None or own.is_fd == message.is_fd,
                chain.extended == message.is_extended_frame,
                shared[chain.hardware] > 1, own is not None, -len(chain.signals),
            )  # fmt: skip

        model = max(models, key=fits)
        own, why = by_id.get((model.id, model.extended)), [f"Made like {model.name}"]
        if own and own.is_fd != message.is_fd:
            why.append("One of the two is CAN FD, so check the type of the CAN ID")
        if model.hardware and shared[model.hardware] == 1:
            why.append("Nothing else uses its hardware object, so check if both fit there")
        id, type = _CANIF[way][1:3]
        pair = ("STANDARD", "EXTENDED") if message.is_extended_frame else ("EXTENDED", "STANDARD")
        other = message.is_extended_frame != model.extended
        if other and pair[0] not in model.canif.text(type):
            return "skipped", f"{model.name} does not say what kind of CAN ID it has."
        word = self._word(model, own)
        moved: dict[str, str] = {}
        names: dict[Container, str] = {}
        for container in model.containers():
            name = (
                _renamed(container.name, word, message.name) or f"{message.name}_{container.last}"
            )
            names[container] = self._free(container, name, moved)
        values: dict[Container, dict[str, list[str]]] = defaultdict(dict)
        old_id = model.canif.text(id)
        values[model.canif][id] = [
            hex(message.frame_id) if old_id.lower().startswith("0x") else str(message.frame_id)
        ]
        if other:
            values[model.canif][type] = [model.canif.text(type).replace(*pair)]
        for pdu in (model.lower, model.upper):
            values[pdu]["PduLength"] = [str(message.length)]
        for column in _LENGTHS:
            if model.canif.of(column):
                values[model.canif][column] = [str(message.length)]
        if way == "tx" and (period := _period(model.ipdu)):
            if message.cycle_time:
                values[period][_PERIOD] = [f"{message.cycle_time / 1000:g}"]
            else:
                why.append("The file has no cycle for it, so it has that of the other one")
        elif way == "tx" and message.cycle_time:
            why.append(
                f"The file has a cycle of {message.cycle_time} ms, which it does not have yet"
            )
        signals = self._wanted(way, message.signals)
        if not signals:
            why.append("It has no signals")
        old = self._pairs(model, own, by_place=False)[0] if own else []
        first = model.signals[0]
        name = next((s for s, c in old if c is first), None)
        values[model.ipdu]["ComIPduSignalRef"] = [
            self._signal(first, name, signal, word, message.name) for signal in signals
        ]
        for container in model.containers():
            for one in container.all():
                self._handles(one, values)
        for container in model.containers():
            self._copy(container, names[container], moved, values)
        return "new", ". ".join(why)

    def _signal(
        self, model: Container, old: Signal | None, signal: Signal, word: str, message: str
    ) -> str:
        """A copy of a signal for another one. Returns its path."""
        name = _renamed(model.name, old.name if old else "", signal.name) or signal.name
        if word and message:
            name = _renamed(name, word, message) or name
        moved: dict[str, str] = {}
        name = self._free(model, name, moved)
        values = defaultdict(dict)
        known = self.edit.patterns.known[model.kind]
        for column, text in self._place_of(signal, model, new=True).items():
            if column in known:
                values[model][column] = [text]
        if model.of(_INITIAL):
            values[model][_INITIAL] = [_initial(signal) or "0"]
        for one in model.all():
            self._handles(one, values)
        self._copy(model, name, moved, values)
        return moved[model.path]

    def _copy(self, model: Container, name: str, moved: dict, values: dict) -> None:
        changes = self.edit.of(self.file_of[model])
        own = {c.number: values[c] for c in model.all() if c in values}
        changes.add(model.parent, changes.copy(model, name, moved, own, self.edit.patterns))

    def _free(self, model: Container, name: str, moved: dict[str, str]) -> str:
        parent, chosen, count = model.path.rpartition("/")[0], name, 1
        while f"{parent}/{chosen}" in self.edit.taken or self.edit.at(f"{parent}/{chosen}"):
            count += 1
            chosen = f"{name}_{count}"
        moved[model.path] = self.edit.free(parent, chosen)
        return chosen

    def _handles(self, container: Container, values: dict) -> None:
        for value in container.values:
            if value.column in _HANDLES and _number(value.text) is not None:
                if value.column not in self.next:
                    used = [
                        n for c in self.file_of for v in c.of(value.column)
                        if isinstance(n := _number(v.text), int)
                    ]  # fmt: skip
                    self.next[value.column] = max(used, default=-1) + 1
                values[container][value.column] = [str(self.next[value.column])]
                self.next[value.column] += 1

    def _word(self, chain: Chain, own: Message | None) -> str:
        """The part of the names that is the message, and not the direction or the network."""
        names = [c.name for c in chain.containers()]
        if own and any(_has(name, own.name) for name in names):
            return own.name
        parts, best = names[0].split("_"), ""
        for start in range(len(parts)):
            for end in range(start + 1, len(parts) + 1):
                run = "_".join(parts[start:end])
                if len(run) > len(best) and all(_has(name, run) for name in names):
                    best = run
        return best if len(best) > 2 else ""


def _has(name: str, word: str) -> bool:
    """As a word of its own: Speed is in Speed_CAN1, and not in SpeedLimit_CAN1."""
    return bool(word) and f"_{word}_".lower() in f"_{name}_".lower()


def _renamed(name: str, old: str, new: str) -> str:
    """With one word in place of another one, or nothing if it does not have it."""
    if not _has(name, old):
        return ""
    at = f"_{name}_".lower().index(f"_{old}_".lower())
    return name[:at] + new + name[at + len(old) :]


def _position(signal: Signal, order: str) -> int:
    """A DBC file names the first bit of a signal. In big-endian, this is the highest one."""
    if signal.byte_order != "big_endian" or order != "lsb":
        return signal.start
    last = 8 * (signal.start // 8) + 7 - signal.start % 8 + signal.length - 1
    return 8 * (last // 8) + 7 - last % 8


def _type(signal: Signal) -> str:
    size = next((s for s in (8, 16, 32, 64) if signal.length <= s), 64)
    if signal.is_float:
        return f"FLOAT{max(32, size)}"
    if signal.length == 1:
        return "BOOLEAN"
    return f"{'S' if signal.is_signed else 'U'}INT{size}"


def _holds(type: str, signal: Signal) -> bool:
    """Whether a type fits already: it can be larger than it has to be."""
    match = re.fullmatch(r"(BOOLEAN|UINT|SINT|FLOAT)(\d*)", type)
    if not match:
        return True
    if match[1] == "BOOLEAN":
        return signal.length == 1
    kind = "FLOAT" if signal.is_float else "SINT" if signal.is_signed else "UINT"
    return kind == match[1] and signal.length <= int(match[2] or 0)


def _initial(signal: Signal) -> str | None:
    raw = signal.raw_initial
    if raw is None:
        return None
    return str(int(raw)) if float(raw).is_integer() else str(raw)


def _list(things: list) -> str:
    names = [thing.name for thing in things]
    return ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
