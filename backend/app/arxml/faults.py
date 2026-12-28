"""Dem and FiM from one fault list: a row for each event, with its DTC and what it blocks.

    Event | DTC | DTC code | Functions | parameters of the event | parameters of the DTC

One event is spread over several containers, which name each other:

    DemEventParameter -> DemDTC -> DemDTCAttributes         older: DemDTCClass
                      -> DemDebounceCounterBasedClass       since AUTOSAR 4.2
    FiMInhibitionConfiguration -> DemEventParameter, several since AUTOSAR 4.2
                               -> FiMFID

An event, a DTC, a function or an inhibition that is new is a copy of one that is there, with
other names, numbers and values. So all that the list does not say is as in that one, and it
does not matter which version of AUTOSAR or which vendor the files are from. No event, DTC or
function is ever deleted. Only an inhibition goes, if the list does not have it any more.

DemDTCAttributes and the classes for debouncing belong to several. If only some of these get
other values, they get another one of these containers, and the others keep theirs.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from app.arxml import ids, sheet
from app.arxml.attributes import Field, Fields, Key, Shared, plain
from app.arxml.document import Container, Fresh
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
    """An event, a DTC or a function that is not there yet."""

    model: Container
    path: str
    values: dict[Key, list[str]] = field(default_factory=dict)


@dataclass
class Row:
    """What a row says about an event, or about its DTC."""

    values: dict[Key, list[str]] = field(default_factory=dict)
    names: dict[Shared, str] = field(default_factory=dict)  # which container it should be
    cells: dict[Shared, dict[str, list[str]]] = field(default_factory=dict)  # what is in it

    def __bool__(self) -> bool:
        return bool(self.values or self.names or self.cells)

    @property
    def needs(self) -> set[tuple[str, int]]:
        own = {(kind, at) for kind, at, _column in self.values}
        return own | {(s.owner, 0) for s in (*self.names, *self.cells)}


@dataclass
class Want:
    """The values that an event or a DTC should have in a shared container."""

    shared: Shared
    base: Container
    cells: dict[str, list[str]]  # those that are not as in `base`
    before: Container | None  # None for a new event or DTC
    name: str
    give: Callable[[str], object]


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
        self.fields = Fields(edit, _old(self.events, self.dtcs))
        # The numbers are given by this tool
        self.fields.add("event", self.events, {_EVENT_ID, *_DTC_REFS})
        self.fields.add("dtc", self.dtcs, _CODES)
        self.fields.name(_CODES)
        self.allowed: dict[tuple[str, str], set[str]] = {}
        self.given: list[Field] = []  # those that the list has
        self.wants: dict[tuple[str, Shared], Want] = {}
        self.rest: dict[str, Row] = defaultdict(Row)  # of a DTC, from all its rows
        self.new_events: list[New] = []
        self.inner: list[tuple[Container, dict[Key, list[str]]]] = []  # containers to be made
        self.empty: dict[tuple[str, str], list[str]] = defaultdict(list)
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
            "attributes": [
                {
                    "name": f.header, "container": f.kind.rpartition("/")[2], "of": f.group,
                    "used": f.used, "all": f.of, "choices": self._choices(f),
                    "release": f.standard.release if f.standard else "",
                }
                for f in self.fields.all
            ],
            "missing": self.fields.missing() if self.events else [],
        }  # fmt: skip

    def _choices(self, field: Field) -> list[str]:
        """The values that somebody can choose from, but not the names of other containers."""
        if self.edit.patterns.find(field.kind, field.column).dest == "ECUC-BOOLEAN-PARAM-DEF":
            return ["true", "false"]
        if not field.standard or field.standard.type != "e":
            return []
        # Some build tools have others
        others = self.kinds[field.kind.rpartition("/")[2]]
        used = {text for one in others for text in _texts(one, field.column)}
        return [*field.standard.choices, *sorted(used - {*field.standard.choices})]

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
            standard = self.fields.table.get(kind.rpartition("/")[2], ())
            for last in next((a.choices for a in standard if a.column == column), ()):
                wanted |= {c.kind for c in self.kinds[last]}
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

    def header(self, all: bool = False) -> list[str]:
        own = [f.header for f in self.fields.all if f.used or all]
        return [EVENT, DTC, CODE, FUNCTIONS, *own]

    def lines(self) -> Iterable[dict[str, str]]:
        blocked: dict[str, list[str]] = defaultdict(list)
        for one in self.inhibitions:
            for event in one.events:
                for _container, _column, path in one.functions:
                    mask = f": {one.mask}" if one.mask else ""
                    blocked[event].append(f"{path.rpartition('/')[2]}{mask}")
        for event in self.events:
            row = {EVENT: event.name, FUNCTIONS: "\n".join(blocked[event.path])}
            row |= self._cells(event, "event")
            if dtc := self._dtc_of(event):
                code = next((v.text for c in _CODES for v in dtc.of(c)), "")
                found = ids.number(code)
                row |= {DTC: dtc.name, CODE: f"0x{found:06X}" if found is not None else code}
                row |= self._cells(dtc, "dtc")
            yield row

    def _cells(self, root: Container, group: str) -> dict[str, str]:
        inside, found = _inside(root), {}
        classes = {s: self._class_of(inside, s) for s in self.fields.shared if s.group == group}
        for one in self.fields.all:
            if one.group != group:
                continue
            container = classes[one.shared] if one.shared else inside.get((one.kind, one.at))
            if (
                container
                and container.kind == one.kind
                and (texts := _texts(container, one.column))
            ):
                if self._is_reference(one.kind, one.column):
                    texts = [self._short(one, text) for text in texts]
                found[one.header] = "\n".join(texts)
        return found

    def _short(self, field: Field, path: str) -> str:
        name = path.rpartition("/")[2]
        return name if self._targets(field.kind, field.column).get(name) == [path] else path

    def _class_of(self, inside: dict, shared: Shared) -> Container | None:
        """The shared container that an event or a DTC has now."""
        owner = inside.get((shared.owner, 0))
        found = self.edit.at(owner.text(shared.column)) if owner else []
        return found[0][1] if found else None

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
        first = rows[0][1] if rows else {}
        known, own = {column: names.get(plain(column), "") for column in first}, False
        for column in [c for c, name in known.items() if not name]:
            if plain(column) in self.fields.unclear:
                raise ToolError(
                    f"Several containers have “{column}”. Write it with the one that you mean, "
                    "such as “DemDebounceCounterBasedClass/DemDebounceBehavior”."
                )
            if found := self.fields.find(column):
                known[column] = found.header
                self.given.append(found)
            elif plain(column) == plain(_EVENT_ID):
                known[column], own = "", True
        self.given.sort(key=lambda f: f.at)
        if own:
            self.edit.notes.append(
                f"{_EVENT_ID} is not taken from the list. A new event gets the next free one."
            )
        twice = [c for c, n in Counter(filter(None, known.values())).items() if n > 1]
        if twice:
            raise ToolError(f"Several columns are for “{twice[0]}”.")
        if EVENT not in known.values():
            raise ToolError("The first row needs the names of the columns, one of them “Event”.")
        left = [c for c, name in known.items() if not name and plain(c) != plain(_EVENT_ID)]
        if left:
            self.edit.notes.append(
                f"Left out, because no event and no DTC can have it: {', '.join(left[:20])}."
            )
        return [(n, {known[c]: text for c, text in row.items() if known[c]}) for n, row in rows]

    def _row(self, row: dict[str, str], group: str) -> Row:
        """What a row says about the attributes. An empty cell says nothing."""
        found = Row()
        shared = {s.key: s for s in self.fields.shared if s.group == group}
        for one in self.given:
            texts = [t.strip() for t in row.get(one.header, "").splitlines() if t.strip()]
            if one.group != group or not texts:
                continue
            if self._is_reference(one.kind, one.column):
                texts = [self._path(one.kind, one.column, text) for text in texts]
            elif self.edit.patterns.find(one.kind, one.column).dest == "ECUC-BOOLEAN-PARAM-DEF":
                texts = [t.lower() if t.lower() in _BOOLEAN else t for t in texts]
            self.edit.check(one.kind, one.column, texts)
            if one.standard and one.standard.type == "e":
                self._unusual(one, texts)
            if one.shared:
                found.cells.setdefault(one.shared, {})[one.column] = texts
            elif one.key in shared:
                found.names[shared[one.key]] = texts[0]
            else:
                found.values[one.key] = texts
        return found

    def _unusual(self, field: Field, texts: list[str]) -> None:
        if (field.kind, field.column) not in self.allowed:
            self.allowed[field.kind, field.column] = set(self._choices(field))
        for text in set(texts) - self.allowed[field.kind, field.column]:
            note = f"“{text}” is not a value that AUTOSAR has for {field.column}."
            if note not in self.edit.notes:
                self.edit.notes.append(note)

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
        said, why = self._row(row, "event"), []
        done = self._put_all(event, said)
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

    def _put_all(self, root: Container, said: Row) -> bool:
        """The values of an event or a DTC that is there."""
        inside, done = _inside(root), False
        self._check(root, said.needs)
        new: dict[Key, list[str]] = {}
        for (kind, at, column), texts in said.values.items():
            if container := inside.get((kind, at)):
                done |= self._put(container, column, texts)
            else:
                new[kind, at, column] = texts
        if new:
            self.inner.append((root, new))
        for shared in dict.fromkeys((*said.names, *said.cells)):
            owner = inside[shared.owner, 0]

            def give(path: str, owner: Container = owner, column: str = shared.column) -> None:
                self._put(owner, column, [path])

            now = self._class_of(inside, shared)
            done |= self._share(shared, root.path, root.name, said, now, give, False)
        return done or bool(new)

    def _check(self, root: Container, needs: set[tuple[str, int]]) -> None:
        """What is not in the container has to be something that can be made in it."""
        inside = _inside(root)
        for kind, at in sorted(needs - inside.keys()):
            last = kind.rpartition("/")[2]
            if kind not in self.fields.creatable or (kind.rpartition("/")[0], 0) not in inside:
                raise ToolError(
                    f"“{root.name}” has no {last}, so it cannot get its values. Make it in your "
                    "AUTOSAR editor first."
                )
            if at and (kind, at - 1) not in inside and (kind, at - 1) not in needs:
                raise ToolError(f"The row has values for {last} {at + 1}, but not for {last} {at}.")

    # Containers that several share

    def _share(
        self, shared: Shared, place: str, name: str, said: Row, now: Container | None,
        give: Callable[[str], object], new: bool,
    ) -> bool:  # fmt: skip
        """Notes which values are wanted. All rows have to be known to say what this means. `now`
        is the shared container of this one, or of the one that a new one is made like."""
        cells = said.cells.get(shared, {})
        base, moved = now, False
        if path := said.names.get(shared, ""):
            base = next((c for _f, c in self.edit.at(path)), None)
            if base is None:
                if cells:
                    raise ToolError(f"There is no “{path}”, so its values cannot be set.")
                give(path)
                return True
            moved = base is not now
            if moved and now and not new:  # the other cells are still those of the old one
                cells = {c: t for c, t in cells.items() if not _alike(_texts(now, c), t)}
        elif new or now is None:
            base = self._closest(shared, cells, now)
        if base is None:
            return False
        cells = {c: t for c, t in cells.items() if not _alike(_texts(base, c), t)}
        self.wants[place, shared] = Want(shared, base, cells, None if new else now, name, give)
        return bool(cells) or moved or now is None

    def _closest(self, shared: Shared, cells: dict, now: Container | None) -> Container | None:
        def same(one: Container) -> tuple[int, bool, int]:
            count = sum(_alike(_texts(one, c), t) for c, t in cells.items())
            return count, one is now, len(shared.users.get(one.path, ()))

        best = max(shared.classes, key=same, default=None)
        return best if best and same(best)[0] == len(cells) else now or best

    def _give_shared(self) -> None:
        by_base: dict[Container, list[Want]] = defaultdict(list)
        for want in self.wants.values():
            by_base[want.base].append(want)
        left = []
        for base, wants in by_base.items():
            if self._for_all(base, wants):
                for column, texts in next(w.cells for w in wants if w.cells).items():
                    self._put(base, column, texts)
                for want in wants:
                    want.cells = {}
            left += wants
        made: dict[tuple, str] = {}
        for want in left:
            path = want.base.path
            if want.cells:
                path = self._with(want, made)
            if want.before is None or path != want.before.path:
                want.give(path)

    def _for_all(self, base: Container, wants: list[Want]) -> bool:
        """Whether all that share a container want the same new values. Then it is changed."""
        shared, cells = wants[0].shared, next((w.cells for w in wants if w.cells), {})
        if not cells or not any(w.before is base for w in wants):
            return False
        if any((place, shared) not in self.wants for place in shared.users.get(base.path, ())):
            return False
        # A new one that says nothing about it takes it as it is then
        return all(_equal(w.cells, cells) or (w.before is None and not w.cells) for w in wants)

    def _with(self, want: Want, made: dict[tuple, str]) -> str:
        """The container that has these values, or a new one."""
        base = want.base
        values = {c: self._now(base, c) for c in dict.fromkeys(v.column for v in base.values)}
        values |= want.cells
        for one in want.shared.classes:
            columns = {*values, *(v.column for v in one.values)}
            if one.kind == base.kind and all(
                _alike(self._now(one, c), values.get(c, [])) for c in columns
            ):
                return one.path
        key = (base, tuple(sorted((c, tuple(map(_normal, t))) for c, t in want.cells.items())))
        if key not in made:
            path = made[key] = self._free(base, base.name)
            self._copy_with(base, path, {base.number: want.cells})
            what = ", ".join(f"{c} {' '.join(t)}" for c, t in want.cells.items())
            self.edit.notes.append(
                f"{base.name} is also for others, so there is a new {path.rpartition('/')[2]} like "
                f"it with {what}, for {want.name}."
            )
        return made[key]

    def _now(self, container: Container, column: str) -> list[str]:
        return self.set[container].get(column, _texts(container, column))

    # DTCs

    def _dtc(self, row: dict[str, str], event: Container | None) -> tuple[str | None, bool]:
        """The path of the DTC of a row, and whether the DTC itself changes. No path if the list
        does not say anything about it, and an empty one for an event without a DTC."""
        said, old = self._row(row, "dtc"), self._dtc_of(event) if event else None
        if DTC not in row and CODE not in row:
            if said and not old:
                raise ToolError("It has no DTC, but the row has values for one.")
            return None, bool(said) and self._change_dtc(old, None, said, row[EVENT])
        name, text = row.get(DTC, "").strip(), row.get(CODE, "").strip()
        code = read_code(text) if text else None
        if not name and code is None:
            if said and not old:
                raise ToolError("The row has values for a DTC, but no DTC.")
            return "", False
        if not self._reference():
            raise ToolError("No event here has a DTC, so it is not known how to write it.")
        if not name:
            name = self._name_of(code, event)
        found = self.of_dtcs.get(name, [])
        if len(found) > 1:
            raise ToolError(f"Several DTCs are named “{name}”.")
        if not found:
            return self._new_dtc(name, code, said, row[EVENT]), True
        if old and old is not found[0]:  # the other cells can still be those of the old one
            said = self._without(said, old)
            if DTC in row and code == self._code(old):
                code = None
        return found[0].path, self._change_dtc(found[0], code, said, row[EVENT])

    def _change_dtc(self, dtc: Container, code: int | None, said: Row, event: str) -> bool:
        done = False
        if code is not None:
            column = self._code_column(dtc)
            self._agree(dtc.name, CODE, [str(code)], event)
            old = dtc.text(column)
            if ids.number(old) != code:
                done |= self._put(dtc, column, [_written(code, old)])
        return self._put_all(dtc, self._together(dtc.path, dtc.name, said, event)) or done

    def _together(self, path: str, name: str, said: Row, event: str) -> Row:
        """What all rows with this DTC say. They cannot say different things."""
        for (_kind, at, column), texts in said.values.items():
            self._agree(name, f"{column} {at + 1}" if at else column, texts, event)
        for shared in dict.fromkeys((*said.names, *said.cells)):
            if shared in said.names:
                self._agree(name, shared.column, [said.names[shared]], event)
            for column, texts in said.cells.get(shared, {}).items():
                self._agree(name, column, texts, event)
        all = self.rest[path]
        new = {k: v for k, v in said.values.items() if k not in all.values}
        all.values |= said.values
        all.names |= said.names
        for shared, cells in said.cells.items():
            all.cells[shared] = all.cells.get(shared, {}) | cells
        return Row(new, all.names, all.cells)

    def _without(self, said: Row, old: Container) -> Row:
        """Without what is only there because the list was made for another DTC."""
        inside = _inside(old)
        found = Row({
            (kind, at, column): texts for (kind, at, column), texts in said.values.items()
            if not ((c := inside.get((kind, at))) and _alike(_texts(c, column), texts))
        })  # fmt: skip
        for shared in dict.fromkeys((*said.names, *said.cells)):
            now = self._class_of(inside, shared)
            if (path := said.names.get(shared)) and not (now and now.path == path):
                found.names[shared] = path
            cells = {
                c: t for c, t in said.cells.get(shared, {}).items()
                if not (now and _alike(_texts(now, c), t))
            }  # fmt: skip
            if cells:
                found.cells[shared] = cells
        return found

    def _code(self, dtc: Container) -> int | None:
        return ids.number(dtc.text(self._code_column(dtc)))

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

    def _new_dtc(self, name: str, code: int | None, said: Row, event: str) -> str:
        if name not in self.new_dtcs:
            if code is None:
                raise ToolError(f"“{name}” is new, so it needs a “{CODE}”.")
            if not self.dtcs:
                raise ToolError("There is no DTC here that a new one could be made like.")
            model = self._best(self.dtcs, said)
            if model is None:
                raise ToolError(f"No DTC here has all that the row says about “{name}”.")
            path = self.edit.free(model.path.rpartition("/")[0], name)
            self.new_dtcs[name] = New(model, path)
        new = self.new_dtcs[name]
        if code is not None:
            self._agree(name, CODE, [str(code)], event)
            column = self._code_column(new.model)
            new.values[new.model.kind, 0, column] = [_written(code, new.model.text(column))]
        self._put_new(new, self._together(new.path, name, said, event))
        return new.path

    def _put_new(self, new: New, said: Row) -> None:
        inside = _inside(new.model)
        self._check(new.model, said.needs)
        new.values |= said.values
        for shared in dict.fromkeys((*said.names, *said.cells)):

            def give(path: str, key: Key = shared.key) -> None:
                new.values[key] = [path]

            name = new.path.rpartition("/")[2]
            now = self._class_of(inside, shared)
            self._share(shared, new.path, name, said, now, give, True)

    # Events

    def _new(self, name: str, row: dict[str, str], by_name: dict) -> tuple[str, list[str]]:
        said = self._row(row, "event")
        if like := row.get(LIKE, "").strip():
            if len(by_name.get(like, ())) != 1:
                raise ToolError(f"There is no event “{like}” to make “{name}” like.")
            model = self._best(by_name[like], said)
        else:
            # One with a DTC first, because a new one mostly has one too
            own = [e for e in self.events if self._dtc_of(e)] if row.get(CODE) else []
            model = self._best(own, said) or self._best(self.events, said)
        if model is None:
            raise ToolError(
                f"{f'“{like}” does not have' if like else 'No event here has'} all containers "
                f"that the row of “{name}” has values for."
            )
        path, _touched = self._dtc(row, None)
        self.named.add(path or "")
        where = self.edit.free(model.path.rpartition("/")[0], name)
        new = New(model, where)
        new.values[model.kind, 0, _EVENT_ID] = self._number(model, _EVENT_ID)
        for column in _DTC_REFS:
            if model.of(column):
                new.values[model.kind, 0, column] = []
        if path:
            new.values[model.kind, 0, self._reference()] = [path]
        self._put_new(new, said)
        self.new_events.append(new)
        self._block(where, row)
        why = [f"Made like {model.name}"]
        if not path:
            why.append("It has no DTC")
        return "new", why

    def _best(self, models: list[Container], said: Row) -> Container | None:
        """What a new one is made like: it has all containers that are needed, or they can be made
        in it, and most of the same values."""
        best, most = None, (-1, -1)
        for model in models:
            inside = _inside(model)
            absent = said.needs - inside.keys()
            if any(
                kind not in self.fields.creatable or (kind.rpartition("/")[0], 0) not in inside
                for kind, _at in absent
            ):
                continue
            same = sum(
                _alike(_texts(inside[kind, at], column), texts)
                for (kind, at, column), texts in said.values.items() if (kind, at) in inside
            )  # fmt: skip
            for shared, cells in said.cells.items():
                if now := self._class_of(inside, shared):
                    same += sum(_alike(_texts(now, c), t) for c, t in cells.items())
            if (-len(absent), same) > most or best is None:
                best, most = model, (-len(absent), same)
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

    def _copy(self, new: New) -> None:
        own: dict[int, dict[str, list[str]]] = defaultdict(dict)
        inside = _inside(new.model)
        rest: dict[Key, list[str]] = {}
        for (kind, at, column), texts in new.values.items():
            if container := inside.get((kind, at)):
                own[container.number][column] = texts
            else:
                rest[kind, at, column] = texts
        inner = defaultdict(list)
        for parent, one in self._made(new.model, new.path.rpartition("/")[2], rest):
            inner[parent.number].append(one)
        self._copy_with(new.model, new.path, own, inner)

    def _copy_with(
        self, model: Container, path: str, own: dict[int, dict], inner: dict | None = None
    ) -> None:  # fmt: skip
        changes, patterns = self.edit.of(self.file_of[model]), self.edit.patterns
        moved = {model.path: path}
        name = path.rpartition("/")[2]
        changes.add(model.parent, changes.copy(model, name, moved, own, patterns, inner))

    def _made(
        self, root: Container, event: str, values: dict[Key, list[str]]
    ) -> list[tuple[Container, Fresh]]:  # fmt: skip
        """Containers that are not in an event yet, such as the one for a warning lamp."""
        inside, found = _inside(root), []
        by_place: dict[tuple[str, int], dict[str, list[str]]] = defaultdict(dict)
        for (kind, at, column), texts in sorted(values.items(), key=lambda v: v[0][:2]):
            by_place[kind, at][column] = texts
        used: dict[Container, set[str]] = {}
        for kind, at in by_place:
            own = by_place[kind, at]
            above, _, last = kind.rpartition("/")
            parent = inside[above, 0]
            names = used.setdefault(parent, {c.name for c in parent.children})
            count = 2
            name = last
            while name in names:
                name, count = f"{last}_{count}", count + 1
            names.add(name)
            fresh = Fresh(self.file_of[root], f"{parent.path}/{name}", kind, own)
            found.append((parent, fresh))
            for one in self.fields.table.get(last, ()):
                if one.needed and not one.release and one.column not in own:
                    self.empty[last, one.column].append(event)
        return found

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
            new.values[model.kind, 0, _FUNCTION_ID] = self._number(model, _FUNCTION_ID)
            self.new_functions[name] = new
        return self.new_functions[name].path

    # At the end, when all rows are known

    def _finish(self) -> None:
        self._give_shared()
        for new in (*self.new_dtcs.values(), *self.new_events, *self.new_functions.values()):
            self._copy(new)
        for root, values in self.inner:
            for parent, one in self._made(root, root.name, values):
                self.edit.of(one.file).add(parent, one)
        for (last, column), names in self.empty.items():
            more = f" and {len(names) - 5} more" if len(names) > 5 else ""
            self.edit.notes.append(
                f"AUTOSAR wants {column} in each {last}, but the list has no value for it: "
                f"{', '.join(names[:5])}{more}."
            )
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


def _old(events: list[Container], dtcs: list[Container]) -> bool:
    """Whether the files have the containers of AUTOSAR 4.0 and 4.1."""
    return any(c.last == "DemDTCClass" for c in dtcs) or any(
        c.last == "DemEventClass" for e in events for c in e.children
    )


def _inside(root: Container) -> dict[tuple[str, int], Container]:
    """All containers of an event, by their kind. Several of a kind have a number too."""
    count: Counter[str] = Counter()
    found = {}
    for one in root.all():
        found[one.kind, count[one.kind]] = one
        count[one.kind] += 1
    return found


def _texts(container: Container, column: str) -> list[str]:
    return [v.text for v in container.of(column)]


def _equal(a: dict[str, list[str]], b: dict[str, list[str]]) -> bool:
    return a.keys() == b.keys() and all(_alike(texts, b[column]) for column, texts in a.items())


def _normal(text: str) -> str:
    return str(number) if (number := ids.number(text)) is not None else text


def _name(container: Container) -> str:
    return container.name


def _by(containers: list[Container], key: Callable) -> dict:
    found = defaultdict(list)
    for container in containers:
        found[key(container)].append(container)
    return found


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


def write(draft: Draft, scope: str, path: Path, all: bool = False) -> None:
    """The list as Excel, to change it and to load it again. With `all`, it has a column for each
    attribute that is possible, also if nothing has it yet."""
    edit = Edit(draft, scope)
    faults = Faults(edit)
    if not faults.events:
        raise ToolError("There is no DemEventParameter in these files.", 404)
    choices = {}
    for one in faults.fields.all:
        if faults._is_reference(one.kind, one.column):
            choices[one.header] = sorted(faults._targets(one.kind, one.column))
        else:
            choices[one.header] = faults._choices(one)
    sheet.write_table(
        path, "Fault list", KIND, faults.header(all), faults.lines(),
        [("scope", scope), ("print", draft.print)], choices,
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
