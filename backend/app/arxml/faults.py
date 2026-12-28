"""Dem and FiM from one fault list: a row for each event, with its DTC and what it blocks.

    Event | DTC | DTC code | Functions | parameters of the event | parameters of the DTC

One event is spread over several containers, which name each other:

    DemEventParameter -> DemDTC                             older: DemDTCClass
    FiMInhibitionConfiguration -> DemEventParameter, several since AUTOSAR 4.2
                               -> FiMFID

An event, a DTC, a function or an inhibition that is new is a copy of one that is there, with
other names, numbers and values. So all that the list does not say is as in that one, and it
does not matter which version of AUTOSAR or which vendor the files are from. No event, DTC or
function is ever deleted. Only an inhibition goes, if the list does not have it any more.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from app.arxml import ids, sheet
from app.arxml.document import Container
from app.arxml.draft import Draft
from app.arxml.edits import Edit
from app.errors import ToolError

KIND = "faults"  # what the hidden sheet of our own file says
EVENT, LIKE, DTC, CODE, FUNCTIONS = "Event", "Like", "DTC", "DTC code", "Functions"
_ALSO = {
    EVENT: ("event", "eventname", "name", "demeventparameter", "demevent"),
    LIKE: ("like", "sameas", "copyof"),
    DTC: ("dtc", "dtcname", "demdtc", "demdtcclass"),
    CODE: ("dtccode", "dtcvalue", "udsdtc", "demdtcvalue", "demudsdtc"),
    FUNCTIONS: ("functions", "function", "fid", "fids", "blockedfunctions", "inhibitedfunctions"),
}
_DTC_KINDS, _DTC_REFS = ("DemDTC", "DemDTCClass"), ("DemDTCRef", "DemDTCClassRef")
_CODES = ("DemDtcValue", "DemUdsDTC")
_EVENT_ID, _FUNCTION_ID, _MASK = "DemEventId", "FiMFunctionId", "FiMInhInhibitionMask"
_MASKS = ("FIM_LAST_FAILED", "FIM_NOT_TESTED", "FIM_TESTED", "FIM_TESTED_AND_FAILED")
_BOOLEAN = {"true": True, "false": False}

Values = dict[Container, dict[str, list[str]]]


@dataclass(eq=False)
class Inhibition:
    config: Container
    holder: Container  # what has the references to the events. It can be deep inside
    column: str
    events: list[str]
    functions: list[tuple[Container, str, str]]  # container, column and path
    mask: str
    more: bool  # it also depends on something else, such as a component


@dataclass
class New:
    """A DTC or function that several rows can name."""

    model: Container
    path: str
    values: dict[tuple[str, str], list[str]] = field(default_factory=dict)  # by kind and column


class Faults:
    def __init__(self, edit: Edit):
        self.edit = edit
        self.file_of: dict[Container, str] = {}
        self.kinds: dict[str, list[Container]] = defaultdict(list)
        for file, container in edit.everything():
            self.file_of[container] = file
            self.kinds[container.last].append(container)
        self.events = self.kinds["DemEventParameter"]
        self.dtcs = [c for kind in _DTC_KINDS for c in self.kinds[kind]]
        self.functions = self.kinds["FiMFID"]
        self.inhibitions = self._inhibitions()
        self.of_dtcs, self.of_functions = _by(self.dtcs, _name), _by(self.functions, _name)
        self.users = _by(self.events, self._dtc_of)
        self.codes = _by(self.dtcs, lambda c: next((ids.number(c.text(n)) for n in _CODES
                                                    if c.of(n)), None))  # fmt: skip
        self.blocked: dict[str, list[Inhibition]] = defaultdict(list)
        for one in self.inhibitions:
            for path in dict.fromkeys(one.events):
                self.blocked[path].append(one)
        self.masks = {*_MASKS, *(i.mask for i in self.inhibitions)}
        # Which kind of container has a parameter. The number is given by this tool
        self.of_event = _parameters(self.events, {_EVENT_ID, *_DTC_REFS})
        self.of_dtc = _parameters(self.dtcs, {*_CODES, *self.of_event})
        self.names: dict[tuple[str, str], dict[str, list[str]]] = {}  # targets of a reference
        self.set: Values = defaultdict(dict)
        self.next: dict[str, int] = {}
        self.new_dtcs: dict[str, New] = {}
        self.new_functions: dict[str, New] = {}
        self.said: dict[tuple[str, str], tuple[list[str], str]] = {}
        self.moved: Counter[str] = Counter()  # DTCs, and how many events they lose
        self.named: set[str] = set()  # DTCs that a row names
        self.dropped: dict[Inhibition, set[str]] = defaultdict(set)
        self.added: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.errors: list[str] = []
        self.rows: list[dict] = []

    # What is there

    def _inhibitions(self) -> list[Inhibition]:
        found = []
        for config in self.kinds["FiMInhibitionConfiguration"]:
            events, functions, more = defaultdict(list), [], False
            for one in config.all():
                for value in one.values:
                    if not value.reference:
                        continue
                    kind = next((c.last for _f, c in self.edit.at(value.text)), "")
                    if kind == "DemEventParameter":
                        events[one, value.column].append(value.text)
                    elif kind == "FiMFID":
                        functions.append((one, value.column, value.text))
                    else:
                        more = True
            if len(events) == 1 and functions:
                [((holder, column), paths)] = events.items()
                mask = config.text(_MASK)
                found.append(Inhibition(config, holder, column, paths, functions, mask, more))
        return found

    def about(self) -> dict:
        return {
            "events": len(self.events), "dtcs": len(self.dtcs), "functions": len(self.functions),
            "inhibitions": len(self.inhibitions),
        }  # fmt: skip

    def _reference(self) -> str:
        """The column of an event that names its DTC."""
        known = self.edit.patterns.known.get(self.events[0].kind, {})
        return next((c for c in _DTC_REFS if c in known), "")

    def _dtc_of(self, event: Container) -> Container | None:
        for column in _DTC_REFS:
            for _file, found in self.edit.at(event.text(column)):
                if found.last in _DTC_KINDS:
                    return found
        return None

    def _targets(self, kind: str, column: str) -> dict[str, list[str]]:
        """The paths that a reference can go to, by their names."""
        if (kind, column) not in self.names:
            wanted = {
                c.kind for one in self.kinds[kind.rpartition("/")[2]] for v in one.of(column)
                for _f, c in self.edit.at(v.text)
            }  # fmt: skip
            found: dict[str, dict[str, None]] = defaultdict(dict)
            for container in self.file_of:
                if container.kind in wanted:
                    found[container.name][container.path] = None
            self.names[kind, column] = {name: list(paths) for name, paths in found.items()}
        return self.names[kind, column]

    def _is_reference(self, kind: str, column: str) -> bool:
        pattern = self.edit.patterns.known.get(kind, {}).get(column)
        return pattern is not None and pattern.reference

    # The list as it is

    def header(self) -> list[str]:
        return [EVENT, DTC, CODE, FUNCTIONS, *self.of_event, *self.of_dtc]

    def lines(self) -> Iterable[dict[str, str]]:
        blocked: dict[str, list[str]] = defaultdict(list)
        for one in self.inhibitions:
            for event in one.events:
                for _container, _column, path in one.functions:
                    mask = f": {one.mask}" if one.mask else ""
                    blocked[event].append(f"{path.rpartition('/')[2]}{mask}")
        for event in self.events:
            row = {EVENT: event.name, FUNCTIONS: "\n".join(blocked[event.path])}
            row |= self._texts(event, self.of_event)
            if dtc := self._dtc_of(event):
                code = next((v.text for c in _CODES for v in dtc.of(c)), "")
                found = ids.number(code)
                row |= {DTC: dtc.name, CODE: f"0x{found:06X}" if found is not None else code}
                row |= self._texts(dtc, self.of_dtc)
            yield row

    def _texts(self, container: Container, parameters: dict[str, str]) -> dict[str, str]:
        found: dict[str, list[str]] = defaultdict(list)
        for one in container.all():
            for value in one.values:
                if parameters.get(value.column) == one.kind:
                    text = value.text
                    if value.reference:
                        name = text.rpartition("/")[2]
                        known = self._targets(one.kind, value.column).get(name)
                        text = name if known == [text] else text
                    found[value.column].append(text)
        return {column: "\n".join(texts) for column, texts in found.items()}

    # What to change

    def run(self, rows: list[tuple[int, dict[str, str]]]) -> None:
        if not self.events:
            raise ToolError("There is no DemEventParameter in these files.")
        rows = self._columns(rows)
        by_name: dict[str, list[Container]] = defaultdict(list)
        for event in self.events:
            by_name[event.name].append(event)
        seen: set[str] = set()
        for number, row in rows:
            try:
                name = row[EVENT].strip()
                if not name:
                    raise ToolError("It has no event.")
                if name in seen:
                    raise ToolError(f"“{name}” is there twice.")
                seen.add(name)
                if len(by_name[name]) > 1:
                    raise ToolError(
                        f"Several events are named “{name}”. Choose the folder of one variant "
                        "at the top left."
                    )
                if by_name[name]:
                    state, why = self._update(by_name[name][0], row)
                else:
                    state, why = self._new(name, row, by_name)
                self.rows.append({"name": name, "state": state, "why": ". ".join(why)})
            except ToolError as error:
                self.errors.append(f"Row {number}: {error.message}")
                if len(self.errors) >= 50:
                    return
        if self.errors:
            return
        self._finish()
        self.rows += [
            {"name": e.name, "state": "gone", "why": "It stays as it is."}
            for e in self.events if e.name not in seen
        ]  # fmt: skip

    def _columns(self, rows: list[tuple[int, dict[str, str]]]) -> list[tuple[int, dict]]:
        """With the names of the columns as they are here."""
        names = {also: name for name, others in _ALSO.items() for also in others}
        names |= {_plain(c): c for c in (*self.of_event, *self.of_dtc)}
        first = rows[0][1] if rows else {}
        known = {column: names.get(_plain(column), "") for column in first}
        twice = [c for c, n in Counter(filter(None, known.values())).items() if n > 1]
        if twice:
            raise ToolError(f"Several columns are for “{twice[0]}”.")
        if EVENT not in known.values():
            raise ToolError("The first row needs the names of the columns, one of them “Event”.")
        left = [column for column, name in known.items() if not name]
        if left:
            self.edit.notes.append(
                f"Left out, because no event and no DTC here has it: {', '.join(left[:20])}."
            )
        return [(n, {known[c]: text for c, text in row.items() if known[c]}) for n, row in rows]

    def _values(self, row: dict[str, str], of: dict[str, str]) -> dict[tuple[str, str], list[str]]:
        """What a row says about the parameters. An empty cell says nothing."""
        found = {}
        for column, kind in of.items():
            texts = [t.strip() for t in row.get(column, "").splitlines() if t.strip()]
            if not texts:
                continue
            if self._is_reference(kind, column):
                texts = [self._path(kind, column, text) for text in texts]
            elif self.edit.patterns.find(kind, column).dest == "ECUC-BOOLEAN-PARAM-DEF":
                texts = [t.lower() if t.lower() in _BOOLEAN else t for t in texts]
            self.edit.check(kind, column, texts)
            found[kind, column] = texts
        return found

    def _path(self, kind: str, column: str, text: str) -> str:
        if text.startswith("/"):
            return text
        paths = self._targets(kind, column).get(text, [])
        if len(paths) != 1:
            what = f"Several are named “{text}”" if paths else f"There is no “{text}”"
            raise ToolError(f"{what} for “{column}”. Use its whole path.")
        return paths[0]

    def _put(self, container: Container, column: str, texts: list[str]) -> bool:
        old = self.set[container].get(column, [v.text for v in container.of(column)])
        if _alike(old, texts):
            return False
        self.set[container][column] = texts
        return True

    def _update(self, event: Container, row: dict[str, str]) -> tuple[str, list[str]]:
        done, why = False, []
        inside = {c.kind: c for c in event.all()}
        for (kind, column), texts in self._values(row, self.of_event).items():
            if kind not in inside:
                raise ToolError(
                    f"“{event.name}” has no {kind.rpartition('/')[2]}, so it cannot get "
                    f"“{column}”. Add the container in the table of events first."
                )
            done |= self._put(inside[kind], column, texts)
        path, touched = self._dtc(row, event)
        done |= touched
        self.named.add(path or "")
        if path is not None:
            old = self._dtc_of(event)
            if path != (old.path if old else ""):
                self._put(event, self._reference(), [path] if path else [])
                if old:
                    self.moved[old.path] += 1
                done = True
        done |= self._block(event.path, row)
        return "changed" if done else "same", why

    # DTCs

    def _dtc(self, row: dict[str, str], event: Container | None) -> tuple[str | None, bool]:
        """The path of the DTC of a row, and whether the DTC itself changes. No path if the list
        does not say anything about it, and an empty one for an event without a DTC."""
        if DTC not in row and CODE not in row:
            return None, False
        name, text = row.get(DTC, "").strip(), row.get(CODE, "").strip()
        code = read_code(text) if text else None
        if not name and code is None:
            return "", False
        if not self._reference():
            raise ToolError("No event here has a DTC, so it is not known how to write it.")
        if not name:
            name = self._name_of(code, event)
        found = self.of_dtcs.get(name, [])
        if len(found) > 1:
            raise ToolError(f"Several DTCs are named “{name}”.")
        values = self._values(row, self.of_dtc)
        if not found:
            return self._new_dtc(name, code, values, row[EVENT]), True
        dtc, done = found[0], False
        inside = {c.kind: c for c in dtc.all()}
        if code is not None:
            column = self._code_column(dtc)
            self._agree(name, CODE, [str(code)], row[EVENT])
            old = dtc.text(column)
            if ids.number(old) != code:
                done |= self._put(dtc, column, [_written(code, old)])
        for (kind, column), texts in values.items():
            if kind not in inside:
                raise ToolError(f"“{name}” has no {kind.rpartition('/')[2]} for “{column}”.")
            self._agree(name, column, texts, row[EVENT])
            done |= self._put(inside[kind], column, texts)
        return dtc.path, done

    def _name_of(self, code: int, event: Container | None) -> str:
        """If a list only has the code."""
        names = {c.name for c in self.codes.get(code, ())}
        if len(names) > 1:
            raise ToolError(f"Several DTCs have the code 0x{code:06X}. Say which one with “DTC”.")
        if names:
            return names.pop()
        own = self._dtc_of(event) if event else None
        if own and len(self.users[own]) == 1:
            return own.name  # it is only of this event, so its code is another one now
        return f"DTC_{code:06X}"

    def _code_column(self, dtc: Container) -> str:
        known = self.edit.patterns.known.get(dtc.kind, {})
        if column := next((c for c in _CODES if c in known), ""):
            return column
        raise ToolError("No DTC here has a code, so it is not known how to write it.")

    def _agree(self, name: str, column: str, texts: list[str], event: str) -> None:
        """Several events can have the same DTC, and then all rows have to say the same."""
        before, other = self.said.setdefault((name, column), (texts, event))
        if not _alike(before, texts):
            raise ToolError(f"“{name}” has another “{column}” in the row of “{other}”.")

    def _new_dtc(self, name: str, code: int | None, values: dict, event: str) -> str:
        if name not in self.new_dtcs:
            if code is None:
                raise ToolError(f"“{name}” is new, so it needs a “{CODE}”.")
            if not self.dtcs:
                raise ToolError("There is no DTC here that a new one could be made like.")
            model = self._best(self.dtcs, values)
            if model is None:
                raise ToolError(f"No DTC here has all that the row says about “{name}”.")
            path = self.edit.free(model.path.rpartition("/")[0], name)
            self.new_dtcs[name] = New(model, path)
        new = self.new_dtcs[name]
        if code is not None:
            self._agree(name, CODE, [str(code)], event)
            column = self._code_column(new.model)
            new.values[new.model.kind, column] = [_written(code, new.model.text(column))]
        for (kind, column), texts in values.items():
            self._agree(name, column, texts, event)
            new.values[kind, column] = texts
        return new.path

    # Events

    def _new(self, name: str, row: dict[str, str], by_name: dict) -> tuple[str, list[str]]:
        values = self._values(row, self.of_event)
        if like := row.get(LIKE, "").strip():
            if len(by_name.get(like, ())) != 1:
                raise ToolError(f"There is no event “{like}” to make “{name}” like.")
            model = self._best(by_name[like], values)
        else:
            # One with a DTC first, because a new one mostly has one too
            own = [e for e in self.events if self._dtc_of(e)] if row.get(CODE) else []
            model = self._best(own, values) or self._best(self.events, values)
        if model is None:
            raise ToolError(
                f"{f'“{like}” does not have' if like else 'No event here has'} all containers "
                f"that the row of “{name}” has values for."
            )
        path, _touched = self._dtc(row, None)
        self.named.add(path or "")
        values[model.kind, _EVENT_ID] = self._number(model, _EVENT_ID)
        for column in _DTC_REFS:
            if model.of(column):
                values[model.kind, column] = []
        if path:
            values[model.kind, self._reference()] = [path]
        where = self.edit.free(model.path.rpartition("/")[0], name)
        self._copy(model, where, values)
        self._block(where, row)
        why = [f"Made like {model.name}"]
        if not path:
            why.append("It has no DTC")
        return "new", why

    def _best(self, models: list[Container], values: dict) -> Container | None:
        """What a new one is made like: it has all containers that are needed, and most of the
        same values."""
        needed, best, most = {kind for kind, _column in values}, None, -1
        for model in models:
            inside = {c.kind: c for c in model.all()}
            if needed <= inside.keys():
                same = sum(
                    _alike([v.text for v in inside[kind].of(column)], texts)
                    for (kind, column), texts in values.items()
                )
                if same > most:
                    best, most = model, same
        return best

    def _number(self, model: Container, column: str) -> list[str]:
        """The next free one, if the others have one. Else the build tool counts them."""
        if not model.of(column):
            return []
        if column not in self.next:
            used = (ids.number(c.text(column)) for c in self.kinds[model.last])
            self.next[column] = max((n for n in used if n is not None), default=0) + 1
        self.next[column] += 1
        return [str(self.next[column] - 1)]

    def _copy(self, model: Container, path: str, values: dict[tuple[str, str], list[str]]) -> None:
        own: dict[int, dict[str, list[str]]] = {}
        for one in model.all():
            for (kind, column), texts in values.items():
                if kind == one.kind:
                    own.setdefault(one.number, {})[column] = texts
        self._copy_with(model, path, own)

    def _copy_with(self, model: Container, path: str, own: dict[int, dict]) -> None:
        changes = self.edit.of(self.file_of[model])
        moved = {model.path: path}
        name = path.rpartition("/")[2]
        changes.add(model.parent, changes.copy(model, name, moved, own, self.edit.patterns))

    # Functions

    def _block(self, event: str, row: dict[str, str]) -> bool:
        """What an event blocks. Returns whether it is something else than before."""
        if FUNCTIONS not in row:
            return False
        wanted: dict[tuple[str, str], None] = {}
        for text in re.split(r"[\n,;]", row[FUNCTIONS]):
            name, _, mask = (part.strip() for part in text.partition(":"))
            if name:
                if mask and mask not in self.masks:
                    raise ToolError(f"“{mask}” is not a mask of FiM, such as {_MASKS[0]}.")
                wanted[self._function(name), mask] = None
        done, open_ = False, []
        for one in self.blocked.get(event, ()):
            for _container, _column, path in one.functions:
                fits = next((w for w in wanted if w[0] == path and w[1] in ("", one.mask)), None)
                if fits:
                    del wanted[fits]
                else:
                    open_.append((one, path))
        for one, path in open_:
            done = True
            if len(one.functions) > 1:
                raise ToolError(
                    f"“{one.config.name}” is for several functions, so change it in its table."
                )
            other = next((w for w in wanted if w[0] == path), None)
            if other and len(one.events) == 1 and one.config.of(_MASK):
                del wanted[other]
                self._put(one.config, _MASK, [other[1]])
            else:
                self.dropped[one].add(event)
        for path, mask in wanted:
            done = True
            self.added[path, mask or self._mask()].append(event)
        return done

    def _mask(self) -> str:
        """What most have, for a function without one."""
        found = Counter(i.mask for i in self.inhibitions if i.mask).most_common(1)
        if not found:
            return ""
        note = f"A new inhibition without a mask gets {found[0][0]}, as most of those here have."
        if note not in self.edit.notes:
            self.edit.notes.append(note)
        return found[0][0]

    def _function(self, name: str) -> str:
        found = self.of_functions.get(name, [])
        if len(found) > 1:
            raise ToolError(f"Several functions are named “{name}”.")
        if found:
            return found[0].path
        if name not in self.new_functions:
            if not self.functions or not self.inhibitions:
                raise ToolError(
                    "There is no FiMFID with an inhibition by an event here that a new one could "
                    "be made like. Make one in your AUTOSAR editor first."
                )
            model = self.functions[0]
            new = New(model, self.edit.free(model.path.rpartition("/")[0], name))
            new.values[model.kind, _FUNCTION_ID] = self._number(model, _FUNCTION_ID)
            self.new_functions[name] = new
        return self.new_functions[name].path

    # At the end, when all rows are known

    def _finish(self) -> None:
        for new in (*self.new_dtcs.values(), *self.new_functions.values()):
            self._copy(new.model, new.path, new.values)
        if self.new_functions:
            names = ", ".join(list(self.new_functions)[:20])
            self.edit.notes.append(
                f"No function had this name, so it is a new one: {names}. Look if it is written "
                "right."
            )
        self._inhibit()
        for container, values in self.set.items():
            self.edit.set(self.file_of[container], container, values)
        self._unused()

    def _inhibit(self) -> None:
        lists = any(len(i.events) > 1 for i in self.inhibitions)
        events = {i: [e for e in i.events if e not in self.dropped[i]] for i in self.inhibitions}
        places = {
            (i.functions[0][2], i.mask): i
            for i in reversed(self.inhibitions) if lists and len(i.functions) == 1
        }  # fmt: skip
        for (function, mask), names in self.added.items():
            if place := places.get((function, mask)):
                events[place] += names
                continue
            for group in [names] if lists else [[name] for name in names]:
                self._new_inhibition(function, mask, group)
        for one, left in events.items():
            if left == one.events:
                continue
            if not left and not one.more:
                self.edit.remove(self.file_of[one.config], one.config, False)
            else:
                self._put(one.holder, one.column, left)

    def _new_inhibition(self, function: str, mask: str, events: list[str]) -> None:
        models = [i for i in self.inhibitions if not i.more and len(i.functions) == 1]
        if not models:
            raise ToolError("There is no inhibition for one function that a new one could be like.")
        model = next((i for i in models if i.mask == mask), models[0])
        container, column, old = model.functions[0]
        own: dict[int, dict[str, list[str]]] = defaultdict(dict)
        own[container.number][column] = [function]
        own[model.holder.number][model.column] = events
        if mask and model.config.of(_MASK):
            own[model.config.number][_MASK] = [mask]
        name = model.config.name
        for before, after in ((old, function), (model.events[0], events[0])):
            name = name.replace(before.rpartition("/")[2], after.rpartition("/")[2])
        self._copy_with(model.config, self._free(model.config, name[:120]), own)

    def _free(self, model: Container, name: str) -> str:
        """A name with a number, if it does not say what it is for."""
        parent = model.path.rpartition("/")[0]
        if name != model.name and not self._taken(f"{parent}/{name}"):
            return self.edit.free(parent, name)
        stem, line = name, "_"
        if name == model.name and (match := re.fullmatch(r"(.*?)(_?)\d+", name)):
            stem, line = match.groups()
        key = f"{parent}/{stem}{line}"
        count = self.next.get(key, 1)
        while self._taken(f"{key}{count}"):
            count += 1
        self.next[key] = count + 1
        return self.edit.free(parent, f"{stem}{line}{count}")

    def _taken(self, path: str) -> bool:
        return path in self.edit.taken or bool(self.edit.at(path))

    def _unused(self) -> None:
        """DTCs that lost their last event."""
        now = {dtc.path: len(events) for dtc, events in self.users.items() if dtc}
        lost = [
            path.rpartition("/")[2] for path, count in self.moved.items()
            if now.get(path) == count and path not in self.named
        ]  # fmt: skip
        if lost:
            self.edit.notes.append(f"No event has this DTC any more. It stays: {', '.join(lost)}.")


def _parameters(containers: list[Container], without: set[str]) -> dict[str, str]:
    """The parameters of a container and of what is inside of it, each with the kind of container
    that has it. Not of those that can be inside several times: a cell could not say which."""
    several, found, left = set(), {}, set(without)
    for container in containers:
        count = Counter(c.kind for c in container.all())
        several |= {kind for kind, n in count.items() if n > 1}
    for container in containers:
        for one in container.all():
            if any(one.kind == k or one.kind.startswith(f"{k}/") for k in several):
                continue
            for value in one.values:
                if value.fixed or found.setdefault(value.column, one.kind) != one.kind:
                    left.add(value.column)
    return {column: kind for column, kind in found.items() if column not in left}


def _name(container: Container) -> str:
    return container.name


def _by(containers: list[Container], key: Callable) -> dict:
    found = defaultdict(list)
    for container in containers:
        found[key(container)].append(container)
    return found


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _alike(a: list[str], b: list[str]) -> bool:
    return a == b or (len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b)))


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    if a.lower() in _BOOLEAN or b.lower() in _BOOLEAN:
        words = _BOOLEAN | {"1": True, "0": False}
        return words.get(a.lower(), a) == words.get(b.lower(), b)
    one, other = ids.number(a), ids.number(b)
    if one is not None and other is not None:
        return one == other
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def _written(code: int, old: str) -> str:
    """As the others are written."""
    return f"0x{code:X}" if old.lower().startswith("0x") else str(code)


def read_code(text: str) -> int:
    """0xC10011, C10011, U0100-11 as in SAE J2012, or a decimal number."""
    plain = re.sub(r"(?<=\w)[\s_-]+(?=\w)", "", text.strip()).upper()
    if match := re.fullmatch(r"([PCBU])([0-3][0-9A-F]{5})", plain):
        code = ("PCBU".index(match[1]) << 22) | int(match[2], 16)
    elif re.fullmatch(r"[PCBU][0-3][0-9A-F]{3}", plain):
        raise ToolError(f"The code “{text}” needs its failure type too, such as {text}-11.")
    elif re.fullmatch(r"0X[0-9A-F]{1,6}", plain):
        code = int(plain[2:], 16)
    elif re.fullmatch(r"[0-9]{6}", plain):
        raise ToolError(f"The code “{text}” can be read in two ways. Write 0x{plain} if it is hex.")
    elif re.fullmatch(r"[0-9]+", plain):
        code = int(plain)
    elif re.fullmatch(r"[0-9A-F]{6}", plain):
        code = int(plain, 16)
    else:
        raise ToolError(f"“{text}” is no code of a DTC, such as 0xC10011 or U0100-11.")
    if not 0 < code < 0xFFFFFF:
        raise ToolError(f"The code “{text}” is not between 0x000001 and 0xFFFFFE.")
    return code


def write(draft: Draft, scope: str, path: Path) -> None:
    """The list as Excel, to change it and to load it again."""
    edit = Edit(draft, scope)
    faults = Faults(edit)
    if not faults.events:
        raise ToolError("There is no DemEventParameter in these files.", 404)
    names = faults.header()
    choices = {}
    for column, kind in (faults.of_event | faults.of_dtc).items():
        if edit.patterns.find(kind, column).dest == "ECUC-BOOLEAN-PARAM-DEF":
            choices[column] = ["true", "false"]
        elif faults._is_reference(kind, column):
            choices[column] = sorted(faults._targets(kind, column))
    sheet.write_table(
        path, "Fault list", KIND, names, faults.lines(), [("scope", scope), ("print", draft.print)],
        choices,
    )  # fmt: skip


def take(edit: Edit, about: dict[str, str], sheets: list) -> Faults:
    """`about` and `sheets` are from sheet.read."""
    if not sheets or sheets[0][1] != KIND:
        raise ToolError("This file has other tables. Load it above the table of a container.")
    if about.get("print", edit.draft.print) != edit.draft.print:
        edit.notes.append(sheet.OLDER)
    faults = Faults(edit)
    faults.run(sheets[0][2])
    return faults
