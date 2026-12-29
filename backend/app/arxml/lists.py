"""NVRAM blocks, DIDs and routines, each kind in one list with all that belongs to it.

    Name | DcmDspDidIdentifier | DcmDspDidSignal | DcmDspDataSize | DcmDspDidReadSessionRef | ...

One of them is spread over several containers. Some are inside of it, and others are only named:

    NvMBlockDescriptor -> NvMTargetBlockReference with the block of Fee or Ea
                       => NvMBlockCiphering
    DcmDspDid -> DcmDspDidSignal, several => DcmDspData => DcmDspDataInfo
              => DcmDspDidInfo with DcmDspDidRead, DcmDspDidWrite and DcmDspDidControl
    DcmDspRoutine -> DcmDspStartRoutine -> In and Out -> signals, several
                  => DcmDspCommonAuthorization            in AUTOSAR 4.0: DcmDspRoutineInfo

What one can have several of, such as signals, is in more rows with the same name. Which containers
and columns there are comes from the files and from AUTOSAR, see standard.py, and not from here.

A new one is a copy of the one that fits best, with other names and values. What it names can be
its own, such as DcmDspData, and then it gets its own copy. Or several share it, such as
DcmDspDidInfo. If only some of these get other values, they get another one, and the others
keep theirs. A list never deletes anything. A cell with “-” takes a value away.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from functools import cached_property
from os.path import commonprefix
from pathlib import Path

from app.arxml import ids, sheet, standard
from app.arxml.attributes import plain
from app.arxml.compare import BOOLEAN, alike, normal, texts_of
from app.arxml.document import Container, Fresh
from app.arxml.draft import Draft
from app.arxml.edits import Edit
from app.errors import ToolError

NAME, LIKE, ABOUT = "Name", "Like", "Description"
NOTHING = "-"  # in a cell: no value, or no such container
_NAME = ""  # the name of a container, between the columns that it has


@dataclass(frozen=True)
class List:
    root: str
    title: str
    what: str  # one of them
    id: str
    hex: bool  # its ID means something outside, so nobody else can choose it
    shared: dict[str, str] = field(default_factory=dict)  # reference: container that it goes to
    own: dict[str, str] = field(default_factory=dict)
    single: frozenset[str] = frozenset()  # no two of them can have the same


LISTS = {
    "blocks": List(
        "NvMBlockDescriptor", "NvM blocks", "block", "NvMNvramBlockIdentifier", False,
        {"NvMBlockCipheringRef": "NvMBlockCiphering"},
        single=frozenset({
            "NvMRamBlockDataAddress", "NvMRomBlockDataAddress", "NvMNameOfFeeBlock",
            "NvMNameOfEaBlock",
        }),
    ),
    "dids": List(
        "DcmDspDid", "DIDs", "DID", "DcmDspDidIdentifier", True,
        {"DcmDspDidInfoRef": "DcmDspDidInfo", "DcmDspDataInfoRef": "DcmDspDataInfo"},
        {"DcmDspDidDataRef": "DcmDspData"},
        frozenset({
            "DcmDspDataEcuSignal", "DcmDspDataReadEcuSignal", "DcmDspDataBlockIdRef",
            "DcmDspDidBndMBlockIdRef",
        }),
    ),
    "routines": List(
        "DcmDspRoutine", "Routines", "routine", "DcmDspRoutineIdentifier", True,
        dict.fromkeys((
            "DcmDspCommonAuthorizationRef", "DcmDspStartRoutineCommonAuthorizationRef",
            "DcmDspStopRoutineCommonAuthorizationRef",
            "DcmDspRequestRoutineResultsCommonAuthorizationRef",
        ), "DcmDspCommonAuthorization"),
        {"DcmDspRoutineInfoRef": "DcmDspRoutineInfo"},
    ),
}  # fmt: skip
# Two signals cannot be at the same place, so a new one has to say it
_PLACES = {"DcmDspDidDataPos", "DcmDspDidByteOffset", "DcmDspRoutineSignalPos"}


@dataclass(eq=False)
class Place:
    """Where something of an item is: in the item, or in what it names."""

    kind: str
    above: Place | None = None
    hop: str = ""  # the column that names it, if it is not inside
    many: bool = False
    own: bool = False
    inner: list[Place] = field(default_factory=list)
    hops: list[Place] = field(default_factory=list)

    @property
    def last(self) -> str:
        return self.kind.rpartition("/")[2]

    @property
    def label(self) -> str:
        return self.hop or self.last

    @cached_property
    def unit(self) -> Place:
        """The outermost container that this one is in."""
        return self if self.hop or not self.above else self.above.unit

    @cached_property
    def inside(self) -> str:
        """The way from there."""
        return "" if self.unit is self else self.kind[len(self.unit.kind) + 1 :]

    @cached_property
    def repeat(self) -> Place | None:
        """This one or one above it, if an item can have several of them."""
        return self if self.many else self.above and self.above.repeat

    @cached_property
    def depth(self) -> int:
        return (self.above.depth if self.above else 0) + bool(self.hop)

    def all(self) -> Iterable[Place]:
        yield self
        for one in (*self.inner, *self.hops):
            yield from one.all()


@dataclass(frozen=True)
class Field:
    header: str
    place: Place
    column: str  # or the name of the container
    used: int
    of: int
    standard: standard.Attribute | None

    @property
    def container(self) -> str:
        return self.place.last


Texts = dict[str, list[str]]  # by column
At = tuple[Place, int]  # and which one, if there are several


class Wish(dict[tuple[str, int], Texts]):
    """What a container and those in it should have. Each is known by its way from the outermost
    one, and its number."""

    def ats(self, place: Place) -> list[int]:
        return sorted({at for inside, at in self if _in(inside, place)})

    def has(self, place: Place, at: int) -> bool:
        several = any(p.many for p in place.all()) and place.repeat is None
        return any(_in(inside, place) and (several or n == at) for inside, n in self)


def _in(inside: str, place: Place) -> bool:
    return f"{inside}/".startswith(f"{place.inside}/")


@dataclass
class Copy:
    """What is different in a container, by the numbers of those in it."""

    own: dict[int, Texts] = field(default_factory=dict)
    inner: dict[int, list[bytes | Fresh]] = field(default_factory=lambda: defaultdict(list))
    names: dict[int, str] = field(default_factory=dict)
    without: list[Container] = field(default_factory=list)


@dataclass(eq=False)
class Item:
    name: str
    row: int
    root: Container | None  # None for a new one
    model: Container | None  # the root, or what a new one is made like
    there: dict[At, Container]
    values: dict[At, Texts]
    names: dict[At, str]  # of containers that are not there yet, but others will name them
    about: str = ""  # its description
    changed: bool = False
    why: list[str] = field(default_factory=list)


@dataclass(eq=False)
class Want:
    """The values that an item should have in a container that it names."""

    item: Item
    place: Place
    at: int
    base: Container | None
    wish: Wish  # without what `base` has
    before: Container | None
    name: str
    alone: bool  # it is for this item only

    @property
    def new(self) -> bool:
        return self.before is None


class Items:
    def __init__(self, edit: Edit, about: List):
        self.edit, self.list = edit, about
        self.file_of: dict[Container, str] = {}
        self.kinds: dict[str, list[Container]] = defaultdict(list)
        self.several: set[str] = set()  # kinds that are in one container more than once
        for file, container in edit.everything():
            self.file_of[container] = file
            self.kinds[container.kind].append(container)
            count = Counter(c.kind for c in container.children)
            self.several |= {kind for kind, n in count.items() if n > 1}
        self.boxes = getattr(
            standard.of(edit.documents.values(), about.root[:3]), "boxes", {}
        )  # fmt: skip
        self.apart: dict[str, None] = {}  # containers that have only their own table
        self.fixed: dict[str, None] = {}  # columns that nobody can set here
        self.inside: dict[str, list[str]] = defaultdict(list)
        for kind, parent in edit.patterns.parents.items():
            self.inside[parent].append(kind)
        found = self._kind(about.root)
        self.root = self._place(Place(found)) if found else None
        self.items = self.kinds[found] if found else []
        self.there = {root: self._find(root) for root in self.items}
        self.users: dict[Container, set[tuple[Container, Place, int]]] = defaultdict(set)
        for root, there in self.there.items():
            for (place, at), container in there.items():
                if place.hop:
                    self.users[container].add((root, place, at))
        self.fields = self._fields()
        self.by_name = {plain(f.header): f for f in self.fields}
        self.by_place: dict[Place, list[Field]] = defaultdict(list)
        for one in self.fields:
            self.by_place[one.place].append(one)
        self.targets_of: dict[tuple[str, str], dict[str, list[str]]] = {}
        self.set: dict[Container, Texts] = defaultdict(dict)
        self.touched: set[Container] = set()  # others that several share, and that change
        self.made: dict[tuple, tuple[str, Wish]] = {}
        self.left: dict[str, list[str]] = defaultdict(list)  # not copied, because they are single
        self.empty: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.todo: list[Item] = []
        self.next = 0
        self.errors: list[str] = []
        self.rows: list[dict] = []

    # What there can be

    def _kind(self, last: str) -> str:
        """The one that is in the files, or that AUTOSAR has."""
        kinds = [k for k in self.edit.patterns.definitions if k.rpartition("/")[2] == last]
        return max(kinds, key=lambda k: len(self.kinds[k]), default="")

    def _place(self, place: Place) -> Place:
        for kind in self.inside[place.kind]:
            last = kind.rpartition("/")[2]
            box = self.boxes.get(last)
            many = kind in self.several or bool(box and box.parents.get(place.last))
            inner = Place(kind, place, many=many)
            if many and (place.repeat or not self.edit.patterns.known.get(kind)):
                self.apart |= dict.fromkeys(p.last for p in self._place(Place(kind)).all())
            else:
                place.inner.append(self._place(inner))
        for column, pattern in self.edit.patterns.known.get(place.kind, {}).items():
            goes = (self.list.own | self.list.shared).get(column)
            if goes and pattern.reference and (kind := self._kind(goes)):
                own = column in self.list.own
                place.hops.append(self._place(Place(kind, place, column, own=own)))
        return place

    def _find(self, root: Container) -> dict[At, Container]:
        found: dict[At, Container] = {}

        def walk(place: Place, container: Container, at: int) -> None:
            found[place, at] = container
            for inner in place.inner:
                there = [c for c in container.children if c.kind == inner.kind]
                for n, one in enumerate(there if inner.many else there[:1]):
                    walk(inner, one, n if inner.many else at)
            for hop in place.hops:
                if (target := self._at(container.text(hop.hop))) and target.kind == hop.kind:
                    walk(hop, target, at)

        walk(self.root, root, 0)
        return found

    def _at(self, path: str) -> Container | None:
        return next((c for _f, c in self.edit.at(path)), None) if path else None

    def _fields(self) -> list[Field]:
        if self.root is None:
            return []
        containers: dict[Place, dict[Container, None]] = defaultdict(dict)
        for there in self.there.values():
            for (place, _at), container in there.items():
                containers[place][container] = None
        found = []
        for place in self.root.all():
            box, all = self.boxes.get(place.last), containers[place]
            attributes = {a.column: a for a in box.attributes} if box else {}
            known = self.edit.patterns.known.get(place.kind, {})
            fixed = {v.column for c in all for v in c.values if v.fixed}
            fixed |= {a.column for a in attributes.values() if a.type == "-"}
            self.fixed |= dict.fromkeys(sorted(fixed))
            if self._named(place, attributes):
                found.append(Field("", place, _NAME, len(all), len(all), None))
            used = Counter(column for c in all for column in {v.column for v in c.values})
            found += [
                Field("", place, column, used[column], len(all), attributes.get(column))
                for column in known if column not in fixed
            ]  # fmt: skip
        return _with_headers(found)

    def _named(self, place: Place, attributes: dict[str, standard.Attribute]) -> bool:
        """Whether the list needs the name of a container, to know which one or if it is there."""
        if place.many:
            return True
        if place.above and place.last in self.edit.patterns.known.get(place.above.kind, {}):
            return False  # AUTOSAR 4.2 has an attribute with this name, and R22-11 a container
        box = self.boxes.get(place.last)
        optional = attributes and not any(a.needed for a in attributes.values())
        return bool(place.above and not place.hop and box and not box.choice and optional)

    def _dest(self, place: Place, column: str) -> str:
        return self.edit.patterns.find(place.kind, column).dest

    def _is_reference(self, field: Field) -> bool:
        known = self.edit.patterns.known.get(field.place.kind, {})
        return field.column in known and known[field.column].reference

    def choices(self, field: Field) -> list[str]:
        """The values that somebody can choose from, but not the names of other containers."""
        if field.column == _NAME:
            return []
        if self._dest(field.place, field.column) == "ECUC-BOOLEAN-PARAM-DEF":
            return ["true", "false"]
        if not field.standard or field.standard.type != "e":
            return []
        used = {t for c in self.kinds[field.place.kind] for t in texts_of(c, field.column)}
        return list(dict.fromkeys([*field.standard.choices, *sorted(used)]))

    def targets(self, place: Place, column: str) -> dict[str, list[str]]:
        """The paths that a reference can go to, by their names."""
        key = (place.kind, column)
        if key not in self.targets_of:
            used = {t for c in self.kinds[place.kind] for t in texts_of(c, column)}
            kinds = {c.kind for t in used if (c := self._at(t))}
            box = self.boxes.get(place.last)
            lasts = {t for a in (box.attributes if box else ()) if a.column == column
                     for t in a.targets}  # fmt: skip
            found: dict[str, dict[str, None]] = defaultdict(dict)
            for kind, containers in self.kinds.items():
                if kind in kinds or kind.rpartition("/")[2] in lasts:
                    for container in containers:
                        found[container.name][container.path] = None
            self.targets_of[key] = {name: list(paths) for name, paths in found.items()}
        return self.targets_of[key]

    def about(self) -> dict:
        return {
            "possible": self.root is not None, "count": len(self.items),
            "attributes": [
                {
                    "name": f.header, "container": f.container, "of": f.place.label,
                    "used": f.used, "all": f.of, "choices": self.choices(f),
                    "release": f.standard.release if f.standard else "",
                    "is_name": f.column == _NAME, "many": f.place.repeat is not None,
                }
                for f in self.fields
            ],
            "apart": sorted(
                self.apart.keys() - {p.last for p in self.root.all()} if self.root else ()
            ),
            "fixed": sorted(self.fixed),
        }  # fmt: skip

    # The list as it is

    def header(self, all: bool = False) -> list[str]:
        return [NAME, *(f.header for f in self.fields if f.used or all or f.place is self.root
                        and f.column == self.list.id)]  # fmt: skip

    def lines(self) -> Iterable[dict[str, str]]:
        for root in self.items:
            there = self.there[root]
            count = max(at for _place, at in there) + 1
            for at in range(count):
                row = {NAME: root.name}
                for one in self.fields:
                    if at and one.place.repeat is None:
                        continue
                    if container := there.get((one.place, at)):
                        row[one.header] = "\n".join(self._shown(one, container))
                yield row

    def _shown(self, field: Field, container: Container) -> list[str]:
        if field.column == _NAME:
            return [container.name]
        texts = texts_of(container, field.column)
        if self._is_reference(field):
            targets = self.targets(field.place, field.column)
            names = [(t, t.rpartition("/")[2]) for t in texts]
            return [name if targets.get(name) == [path] else path for path, name in names]
        if self._is_id(field) and self.list.hex:
            return [f"0x{n:04X}" if (n := ids.number(t)) is not None else t for t in texts]
        return texts

    def _is_id(self, field: Field) -> bool:
        return field.place is self.root and field.column == self.list.id

    # What to change

    def run(self, rows: list[tuple[int, dict[str, str]]]) -> None:
        if self.root is None:
            raise ToolError(f"There is no {self.list.root[:3]} in these files.")
        by_name: dict[str, list[Container]] = defaultdict(list)
        for root in self.items:
            by_name[root.name].append(root)
        groups: dict[str, list[tuple[int, dict[Field | str, str]]]] = {}
        for number, row in self._columns(rows):
            if name := row.get(NAME, "").strip():
                groups.setdefault(name, []).append((number, row))
            else:
                self.errors.append(f"Row {number}: It has no name.")
        for name, lines in groups.items():
            self._try(lines[0][0], lambda n=name, w=lines: self._item(n, w, by_name))
        for depth in sorted({p.depth for p in self.root.all() if p.hop}, reverse=True):
            if not self.errors:
                self._name_others(depth)
        if self.errors:
            return
        for item in self.todo:
            self._try(item.row, lambda i=item: self._put(i))
        if self.errors:
            return
        for container, values in self.set.items():
            self.edit.set(self.file_of[container], container, values)
        self._say()
        for item in self.todo:
            state = "new" if not item.root else "changed" if item.changed else "same"
            why = ". ".join(dict.fromkeys(item.why))
            self.rows.append({"name": item.name, "state": state, "why": why})
        self.rows += [
            {"name": i.name, "state": "gone", "why": "It stays as it is."}
            for i in self.items if i.name not in groups
        ]  # fmt: skip

    def _try(self, row: int, what) -> None:
        if len(self.errors) >= 50:
            return
        try:
            what()
        except ToolError as error:
            text = error.message
            self.errors.append(text if text.startswith("Row ") else f"Row {row}: {text}")

    def _columns(
        self, rows: list[tuple[int, dict[str, str]]]
    ) -> list[tuple[int, dict[Field | str, str]]]:
        """With the fields instead of the names of the columns."""
        root = plain(self.list.root)
        words = {"name": NAME, "shortname": NAME, root: NAME, "like": LIKE, "sameas": LIKE}
        words |= {"description": ABOUT, "desc": ABOUT}
        known: dict[str, Field | str] = {}
        for column in rows[0][1] if rows else {}:
            if found := words.get(plain(column)) or self.by_name.get(plain(column)):
                known[column] = found
            elif several := [f.header for f in self.fields if plain(f.column) == plain(column)]:
                raise ToolError(
                    f"Several containers have “{column}”. Write it with the one that you mean, "
                    f"such as “{several[0]}”."
                )
        twice = [k for k, n in Counter(known.values()).items() if n > 1]
        if twice:
            name = twice[0] if isinstance(twice[0], str) else twice[0].header
            raise ToolError(f"Several columns are for “{name}”.")
        if NAME not in known.values():
            raise ToolError("The first row needs the names of the columns, one of them “Name”.")
        if left := [c for c in (rows[0][1] if rows else ()) if c not in known]:
            self.edit.notes.append(
                f"Left out, because no {self.list.what} can have it: {', '.join(left[:20])}."
            )
        return [(n, {known[c]: t for c, t in row.items() if c in known}) for n, row in rows]

    def _item(self, name: str, lines: list[tuple], by_name: dict[str, list[Container]]) -> None:
        if len(by_name[name]) > 1:
            raise ToolError(
                f"Several are named “{name}”. Choose the folder of one variant at the top left."
            )
        root = by_name[name][0] if by_name[name] else None
        item = Item(name, lines[0][0], root, root, self.there[root] if root else {}, {}, {})
        item.about = next((a for _n, row in lines if (a := row.get(ABOUT, "").strip())), "")
        rows: dict[tuple[At, str], int] = {}
        for number, row in lines:
            cells = {
                f: texts for f, text in row.items() if isinstance(f, Field)
                and (texts := [t.strip() for t in text.splitlines() if t.strip()])
            }  # fmt: skip
            ats = self._which(item, cells)
            for one, texts in cells.items():
                at = one.place, ats.get(one.place.repeat, 0)
                texts = self._read(item, one, at, texts)
                before = item.values.setdefault(at, {}).setdefault(one.column, texts)
                if not alike(before, texts):
                    other = rows[at, one.column]
                    raise ToolError(
                        f"Row {number}: “{name}” has another “{one.header}” in row {other}."
                    )
                rows.setdefault((at, one.column), number)
        if root is None:
            self._new(item, {row[LIKE].strip() for _n, row in lines if row.get(LIKE)}, by_name)
        elif more := self._more(item):
            item.why.append(f"New in it: {', '.join(more)}")
        own = item.values.get((self.root, 0), {})
        if (texts := own.get(self.list.id)) and self.list.hex:  # as others are written
            old = item.model.text(self.list.id) if item.model else ""
            if not old.lower().startswith("0x"):
                own[self.list.id] = [str(ids.number(texts[0]))]
        self.todo.append(item)

    def _which(self, item: Item, cells: dict[Field, list[str]]) -> dict[Place | None, int]:
        """Which signal a row is for: the one with this name, or the next one."""
        found: dict[Place | None, int] = {}
        for place in dict.fromkeys(f.place.repeat for f in cells if f.place.repeat):
            texts = next(
                (t for f, t in cells.items() if f.place is place and f.column == _NAME), []
            )
            there = {c.name: at for (p, at), c in item.there.items() if p is place}
            given = {
                (v.get(_NAME) or [""])[0]: at for (p, at), v in item.values.items() if p is place
            }  # fmt: skip
            used = {at for (p, at) in item.values if p.repeat is place}
            if texts and texts[0] in there | given:
                at = (there | given)[texts[0]]
                if at in used:
                    raise ToolError(f"“{item.name}” has “{texts[0]}” in several rows.")
            elif texts:
                at = max([-1, *there.values(), *used]) + 1
            else:
                at = max([-1, *used]) + 1
            found[place] = at
        return found

    def _read(self, item: Item, field: Field, at: At, texts: list[str]) -> list[str]:
        if texts == [NOTHING] and not self._is_id(field):
            if field.place.many and field.column == _NAME:
                raise ToolError(f"A list deletes no {field.container}. Delete it in its table.")
            return []
        if field.column == _NAME:
            container = item.there.get(at)
            if len(texts) > 1 or (container and item.root and container.name != texts[0]):
                raise ToolError(
                    f"“{item.name}” already has “{container.name if container else texts[0]}” as "
                    f"its {field.container}. A list gives no other names."
                )
            return texts
        if self._is_id(field):
            return [self._id(texts)]
        kind, column = field.place.kind, field.column
        if self._is_reference(field):
            texts = self._paths(item, field, at, texts)
        elif self._dest(field.place, column) == "ECUC-BOOLEAN-PARAM-DEF":
            texts = [t.lower() if t.lower() in BOOLEAN else t for t in texts]
        self.edit.check(kind, column, texts)
        if field.standard and field.standard.type == "e":
            for text in set(texts) - set(self.choices(field)):
                note = f"“{text}” is not a value that AUTOSAR has for {column}."
                if note not in self.edit.notes:
                    self.edit.notes.append(note)
        return texts

    def _id(self, texts: list[str]) -> str:
        """0xF190 or F190 is hex. Four digits can be both."""
        what, [text, *more] = self.list.id, texts
        if self.list.hex and re.fullmatch(r"[0-9a-fA-F]{4}", text):
            if text.isdigit():
                raise ToolError(
                    f"“{text}” for {what} can be read in two ways. Write 0x{text} if it is hex."
                )
            text = f"0x{text}"
        number = ids.number(text)
        if more or number is None or not 0 <= number <= 0xFFFF:
            raise ToolError(f"“{' '.join(texts)}” is no {what}, such as 0xF190.")
        return text

    def _paths(self, item: Item, field: Field, at: At, texts: list[str]) -> list[str]:
        """A name can be of something that does not exist yet, if the list makes it."""
        hop = next((h for h in field.place.hops if h.hop == field.column), None)
        found = []
        for text in texts:
            paths = self.targets(field.place, field.column).get(text, [])
            if text.startswith("/") or len(paths) == 1:
                found.append(text if text.startswith("/") else paths[0])
            elif paths:
                raise ToolError(f"Several are named “{text}” for “{field.header}”. Use its path.")
            elif hop and len(texts) == 1:
                item.names[hop, at[1]] = text
                return []
            else:
                raise ToolError(f"There is no “{text}” for “{field.header}”. Use its whole path.")
        return found

    def _more(self, item: Item) -> list[str]:
        """Containers that the item does not have yet."""
        return [
            (values.get(_NAME) or [place.last])[0]
            for (place, at), values in item.values.items()
            if not place.hop and (place, at) not in item.there and any(values.values())
        ]  # fmt: skip

    # New ones

    def _new(self, item: Item, like: set[str], by_name: dict[str, list[Container]]) -> None:
        own = item.values.setdefault((self.root, 0), {})
        if self.list.hex and not own.get(self.list.id):
            raise ToolError(f"“{item.name}” is new, so it needs a “{self.list.id}”.")
        if like:
            name = like.pop()
            if like or len(by_name.get(name, ())) != 1:
                raise ToolError(f"There is no “{name}” to make “{item.name}” like.")
            item.model = by_name[name][0]
        else:
            item.model = self._best(item)
        if item.model:
            item.there = self.there[item.model]
            item.why.append(f"Made like {item.model.name}")
        if not own.get(self.list.id):
            own[self.list.id] = [str(self._next())]

    def _next(self) -> int:
        if not self.next:
            used = (ids.number(c.text(self.list.id)) for c in self.items)
            self.next = max((n for n in used if n is not None), default=1)
        self.next += 1
        return self.next

    @cached_property
    def _having(self) -> dict[tuple, list[Container]]:
        """The items by each of their values, to find those that are like a new one."""
        found = defaultdict(list)
        for root, there in self.there.items():
            for (place, at), container in there.items():
                found[place, at].append(root)
                for value in container.values:
                    found[place, at, value.column, normal(value.text)].append(root)
        return found

    def _best(self, item: Item) -> Container | None:
        """The one with most of the containers that are needed, and then most of the values."""
        places: Counter[Container] = Counter()
        same: Counter[Container] = Counter()
        for at, values in item.values.items():
            if values.get(_NAME) == []:
                places.subtract(self._having.get(at, ()))
            elif any(values.values()):
                places.update(self._having.get(at, ()))
            for column, texts in values.items():
                for text in texts if column != _NAME else ():
                    same.update(set(self._having.get((*at, column, normal(text)), ())))

        def fits(one: Container) -> tuple[int, int, int]:
            return places[one], same[one], -len(self.there[one])

        return max(self.items, key=fits, default=None)

    # Containers that items name

    def _name_others(self, depth: int) -> None:
        wants: list[Want] = []
        for item in self.todo:
            for place in (p for p in self.root.all() if p.hop and p.depth == depth):
                for at in self._ats(item, place):
                    self._try(item.row, lambda i=item, p=place, a=at: self._want(i, p, a, wants))
        if self.errors:
            return
        by_base: dict[Container | None, list[Want]] = defaultdict(list)
        for want in wants:
            by_base[want.base].append(want)
        for base, some in by_base.items():
            for want in self._for_all(base, some):
                self._try(want.item.row, lambda w=want: self._give(w))

    def _ats(self, item: Item, place: Place) -> list[int]:
        """For which of its signals an item could need another one. All others stay."""
        keys = [*item.values, *item.names]
        found = {at for p, at in keys if p.unit is place}
        if not place.repeat:
            return [0] if found or (place.own and not item.root) else []
        given = {at for p, at in keys if p.repeat is place.repeat}
        if item.root:  # a signal that is new needs its own data
            return sorted(found | {at for at in given if (place.repeat, at) not in item.there})
        return sorted(given or {at for p, at in item.there if p is place})

    def _want(self, item: Item, place: Place, at: int, wants: list[Want]) -> None:
        above = (place.above, at)
        now = item.there.get((place, at))
        new = item.root is None or above not in item.there
        given = (item.values.get(above, {}).get(place.hop) or [""])[0]
        name = item.names.get((place, at), "")
        if new and now is None and place.repeat:  # like the last one that is there
            last = max((n for (p, n) in item.there if p is place), default=-1)
            now = item.there.get((place, last))
        wish = Wish()
        for (p, n), values in item.values.items():
            if p.unit is place and values and (n == at or place.repeat is None):
                wish[p.inside, 0 if place.repeat else n] = dict(values)
        base = now
        if given:
            base = self._at(given)
            if base is None or base.kind != place.kind:
                old = item.there.get(above)
                if wish or not (old and old.text(place.hop) == given):
                    raise ToolError(f"There is no {place.last} “{given}” in these files.")
                return
            if base is not now and now and not new:
                # The other cells are still those of the old one
                wish = self._less(wish, now, place)
        elif not name and not place.own and (new or now is None):
            if not wish:
                return
            base = self._closest(place, wish, now)
        elif now is None:
            if not wish and not name:
                return
            base = self._closest(place, wish, None)
        wish = self._less(wish, base, place)
        alone = place.own and new and not given
        if base is now and not new and not wish and not name:
            return
        before = None if new else now
        wants.append(Want(item, place, at, base, wish, before, name, alone))

    def _less(
        self, wish: Wish, base: Container | None = None, place: Place | None = None
    ) -> Wish:  # fmt: skip
        """Without what the container already has."""
        there, found = self._in_unit(place, base) if base else {}, Wish()
        for key, values in wish.items():
            container = there.get(key)
            left = {
                c: t for c, t in values.items()
                if (t if not container else not t if c == _NAME
                    else not alike(texts_of(container, c), t))
            }  # fmt: skip
            if left:
                found[key] = left
        return found

    def _in_unit(self, place: Place, base: Container) -> dict[tuple[str, int], Container]:
        found: dict[tuple[str, int], Container] = {}

        def walk(place: Place, container: Container, at: int) -> None:
            found[place.inside, at] = container
            for inner in place.inner:
                there = [c for c in container.children if c.kind == inner.kind]
                for n, one in enumerate(there if inner.many else there[:1]):
                    walk(inner, one, n if inner.many else at)

        walk(place, base, 0)
        return found

    def _closest(self, place: Place, wish: Wish, now: Container | None) -> Container | None:
        """The one that has all of these values, or the one that it is now."""
        kinds = self.kinds[place.kind]
        fits = [one for one in kinds if not self._less(wish, one, place)]
        if now in fits:
            return now
        most = max(fits, key=lambda one: len(self.users[one]), default=None)
        return most or now or max(kinds, key=lambda one: len(self.users[one]), default=None)

    def _for_all(self, base: Container | None, wants: list[Want]) -> list[Want]:
        """If all that share a container want the same new values, it is changed. Returns those
        that still need one."""
        own = [w for w in wants if base and w.before is base]
        wish = next((w.wish for w in own if w.wish), None)
        if not wish or any(w.name or not _equal(w.wish, wish) for w in own):
            return wants
        if any(values.get(_NAME) == [] for values in wish.values()):
            return wants  # nothing is deleted, so they get another one
        if self._others(base) or not self.users[base] <= {
            (w.item.root, w.place, w.at) for w in own
        }:
            return wants
        copy = Copy()
        self._plan(base, own[0].place, 0, wish, copy, base.name)
        self._change(base, copy)
        self.touched.add(base)
        for want in own:
            want.item.changed = True
        left = []
        for want in (w for w in wants if w not in own):
            # Without values of its own, it takes the container as it is then
            if want.alone or want.name or not (not want.wish or _equal(want.wish, wish)):
                left.append(want)
            else:
                self._refer(want, base.path)
        return left

    def _others(self, base: Container) -> bool:
        """Whether something else names it, such as a service of Dcm."""
        own = {
            id(self.there[root].get((place.above, at))) for root, place, at in self.users[base]
        }  # fmt: skip
        return any(id(c) not in own for c in self._referring.get(base.path, ()))

    @cached_property
    def _referring(self) -> dict[str, list[Container]]:
        found = defaultdict(list)
        for container in self.file_of:
            for value in container.values:
                if value.reference:
                    found[value.text].append(container)
        return found

    def _give(self, want: Want) -> None:
        """Names a container that has the values, or a new one."""
        base, place = want.base, want.place
        if not want.name and not want.alone and base:
            fits = base if not want.wish else self._same(want)
            if fits:
                self._refer(want, fits.path)
                return
        key = (place.kind, want.name) if want.name else (base, _key(want.wish))
        if key in self.made and not want.alone:
            path, wish = self.made[key]
            if not _equal(wish, want.wish):
                raise ToolError(f"“{want.name}” is new, and another row has other values for it.")
            self._refer(want, path)
            return
        path = self._make(want)
        if not want.alone or want.name:
            self.made[key] = path, want.wish
        self._refer(want, path)

    def _refer(self, want: Want, path: str) -> None:
        above = want.item.values.setdefault((want.place.above, want.at), {})
        if want.before and want.before.path == path:
            above.pop(want.place.hop, None)
        else:
            above[want.place.hop] = [path]

    def _same(self, want: Want) -> Container | None:
        """Another container that has these values and no others."""
        if want.place.own:
            return None
        wanted, prefix = _sign(want.base), want.place.kind
        for (inside, at), values in want.wish.items():
            kind = f"{prefix}/{inside}" if inside else prefix
            while len(kind) > len(prefix):
                wanted.setdefault((kind, at, _NAME), [])
                kind = kind.rpartition("/")[0]
            kind = f"{prefix}/{inside}" if inside else prefix
            wanted |= {(kind, at, c): t for c, t in values.items() if c != _NAME}
            if values.get(_NAME) == []:
                wanted = {k: t for k, t in wanted.items() if not f"{k[0]}/".startswith(f"{kind}/")}
        wanted = {k: t for k, t in wanted.items() if t or k[2] == _NAME}
        for one in self.kinds[want.place.kind]:
            found = _sign(one)
            if one not in self.touched and found.keys() == wanted.keys():
                if all(alike(texts, wanted[key]) for key, texts in found.items()):
                    return one
        return None

    def _make(self, want: Want) -> str:
        """A new container, like `base` if there is one."""
        base, place, item = want.base, want.place, want.item
        if base is None:
            above = place.kind.rpartition("/")[0]
            parents = self.kinds[above]
            if not parents:
                raise ToolError(f"There is no {above.rpartition('/')[2]} for a {place.last} here.")
            own = self.file_of.get(item.model) if item.model else None
            parent = next((p for p in parents if self.file_of[p] == own), parents[0])
            if want.name:
                path = self.edit.free(parent.path, want.name)
            else:
                path = self.edit.numbered(parent.path, f"{item.name}_{place.last}"[:120])
            fresh = self._fresh(self.file_of[parent], path, place, 0, want.wish)
            self.edit.of(self.file_of[parent]).add(parent, fresh)
            return path
        name = want.name or self._derived(want)
        path = self.edit.numbered(base.parent.path, name, base.name)
        name = path.rpartition("/")[2]
        copy = Copy()
        self._plan(base, place, 0, want.wish, copy, name, want.alone)
        if want.alone:
            self._drop(base, copy, name)
        self._copy(base, path, copy)
        if not want.alone and not want.name:
            others = {root for root, _place, _at in self.users[base]} - {item.root}
            why = "is also for others" if others else "stays as it is"
            self.edit.notes.append(
                f"{base.name} {why}, so there is a new {name} like it, for {item.name}."
            )
        return path

    def _derived(self, want: Want) -> str:
        """Data_Speed becomes Data_Voltage, if DID_Speed becomes DID_Voltage."""
        item, name = want.item, want.base.name
        if not want.alone:
            return name
        if item.root is None:
            old, new = item.model.name if item.model else "", item.name
            cut = old.rfind("_", 0, len(commonprefix([old, new]))) + 1
            if len(old) - cut > 2 and new[cut:] and old[cut:] in name:
                name = name.replace(old[cut:], new[cut:])
            else:
                name = f"{new}_{want.place.last}"
        if (want.place.above, want.at) not in item.there:
            signal = item.values.get((want.place.repeat, want.at), {}).get(_NAME)
            name = f"{name}_{signal[0]}" if signal else name
        return name[:120]

    # What is written

    def _put(self, item: Item) -> None:
        wish = Wish()
        for (place, at), values in item.values.items():
            if place.unit is self.root and values:
                wish[place.inside, at] = values
        copy = Copy()
        if item.root:
            wish = self._less(wish, item.root, self.root)
            self._plan(item.root, self.root, 0, wish, copy, item.name)
            if copy.without:
                raise ToolError(
                    f"A list deletes no {copy.without[0].last}. Delete the one of “{item.name}” in "
                    "its table."
                )
            item.changed |= self._change(item.root, copy)
            if item.about:
                about = "" if item.about == NOTHING else item.about
                item.changed |= self.edit.describe(self.file_of[item.root], item.root, about)
            return
        item.about = "" if item.about == NOTHING else item.about
        if not item.model:
            above = self.root.kind.rpartition("/")[0]
            if not self.kinds[above]:
                raise ToolError(f"There is no {above.rpartition('/')[2]} in these files for it.")
            parent = self.kinds[above][0]
            path = self.edit.free(parent.path, item.name)
            fresh = self._fresh(self.file_of[parent], path, self.root, 0, self._less(wish))
            fresh.about = item.about
            self.edit.of(self.file_of[parent]).add(parent, fresh)
            return
        path = self.edit.free(item.model.path.rpartition("/")[0], item.name)
        self._plan(item.model, self.root, 0, wish, copy, item.name, True)
        self._drop(item.model, copy, item.name)
        self._copy(item.model, path, copy, item.about)

    def _change(self, container: Container, copy: Copy) -> bool:
        file = self.file_of[container]
        containers = self.edit.documents[file].containers
        done = bool(copy.inner)
        for number, values in copy.own.items():
            for column, texts in values.items():
                if not alike(texts_of(containers[number], column), texts):
                    self.set[containers[number]][column] = texts
                    done = True
        for number, elements in copy.inner.items():
            for one in elements:
                self.edit.of(file).add(containers[number], one)
        return done

    def _copy(self, model: Container, path: str, copy: Copy, about: str = "") -> None:
        """A description is not for the copy too."""
        element = self._element(model, path, copy, about)
        self.edit.of(self.file_of[model]).add(model.parent, element)

    def _element(self, model: Container, path: str, copy: Copy, about: str = "") -> bytes:
        changes = self.edit.of(self.file_of[model])
        return changes.copy(
            model, path.rpartition("/")[2], {model.path: path}, copy.own, self.edit.patterns,
            copy.inner, copy.without, copy.names, about,
        )  # fmt: skip

    def _plan(
        self, container: Container, place: Place, at: int, wish: Wish, copy: Copy, name: str,
        new: bool = False,
    ) -> None:  # fmt: skip
        """Compares a container with what it should have. If this is for a new one, it only gets
        the signals that the list has, and not the ones of its model too."""
        if own := {c: t for c, t in wish.get((place.inside, at), {}).items() if c != _NAME}:
            copy.own[container.number] = own
        names = {c.name for c in container.children}
        # Also not those for a response, if the list only has some for the request
        listed = (
            new
            and not place.repeat
            and any(wish.ats(p) for p in self.root.all() if p.many and p.unit is place.unit)
        )
        for inner in place.inner:
            there = [c for c in container.children if c.kind == inner.kind]
            if inner.many:
                ats = wish.ats(inner)
                for n in ats:
                    given = (wish.get((inner.inside, n), {}).get(_NAME) or [""])[0]
                    if n < len(there):
                        self._plan(there[n], inner, n, wish, copy, name)
                        if new and given and given != there[n].name:
                            copy.names[there[n].number] = given
                    else:
                        given = given or _unused(there[-1].name if there else inner.last, names)
                        names.add(given)
                        path = f"{container.path}/{given}"
                        copy.inner[container.number].append(
                            self._another(there[-1], path, inner, n, wish, name) if there
                            else self._fresh(self.file_of[container], path, inner, n, wish, name)
                        )  # fmt: skip
                if listed or (new and ats):
                    copy.without += there[max(ats, default=-1) + 1 :]
            elif there and wish.get((inner.inside, at), {}).get(_NAME) == []:
                copy.without.append(there[0])
            elif (
                there and listed and any(p.many for p in inner.inner) and not wish.has(inner, at)
            ):  # fmt: skip
                copy.without.append(there[0])
            elif there:
                self._plan(there[0], inner, at, wish, copy, name, new)
            elif wish.has(inner, at):
                self._one_only(place, container, copy, new)
                given = (wish.get((inner.inside, at), {}).get(_NAME) or [""])[0]
                given = given or _unused(inner.last, names)
                names.add(given)
                path = f"{container.path}/{given}"
                copy.inner[container.number].append(
                    self._fresh(self.file_of[container], path, inner, at, wish, name)
                )

    def _one_only(self, place: Place, container: Container, copy: Copy, new: bool) -> None:
        """Such as a block of Fee or of Ea. A new one does not need the one of its model."""
        box = self.boxes.get(place.last)
        if not box or not box.choice:
            return
        if new:
            copy.without += container.children
        there = [] if new else [c.last for c in container.children]
        if there or copy.inner.get(container.number):
            more = (
                f", and has {there[0]} already. Delete that one in its table first" if there else ""
            )
            raise ToolError(f"{place.last} can have only one{more}.")

    def _another(
        self, model: Container, path: str, place: Place, at: int, wish: Wish, name: str
    ) -> bytes:
        """One more signal, like the last one."""
        own = wish.get((place.inside, at), {})
        for value in model.values:
            if value.column in _PLACES and not own.get(value.column):
                raise ToolError(
                    f"“{path.rpartition('/')[2]}” is new in “{name}”, so it needs a "
                    f"“{value.column}”."
                )
        copy = Copy()
        self._plan(model, place, at, wish, copy, name)
        self._drop(model, copy, name)
        return self._element(model, path, copy)

    def _fresh(
        self, file: str, path: str, place: Place, at: int, wish: Wish, name: str = ""
    ) -> Fresh:  # fmt: skip
        """One that is like no other here."""
        name = name or path.rpartition("/")[2]
        own = {c: t for c, t in wish.get((place.inside, at), {}).items() if c != _NAME and t}
        fresh = Fresh(file, path, place.kind, own)
        if place.kind in self.edit.patterns.unused:
            self.edit.unused[place.last] = None
        box = self.boxes.get(place.last)
        for one in box.attributes if box else ():
            if one.needed and not one.release and one.type != "-" and one.column not in own:
                self.empty[place.last, one.column].append(name)
        inside = [p for p in place.inner if wish.has(p, at)]
        if box and box.choice and len(inside) > 1:
            some = ", ".join(p.last for p in inside)
            raise ToolError(f"{place.last} can have only one of {some}.")
        names: set[str] = set()
        for inner in inside:
            for n in wish.ats(inner) if inner.many else [at]:
                given = (wish.get((inner.inside, n), {}).get(_NAME) or [""])[0]
                given = given or _unused(inner.last, names)
                names.add(given)
                fresh.children.append(self._fresh(file, f"{path}/{given}", inner, n, wish, name))
        return fresh

    @cached_property
    def _counted(self) -> Counter[tuple[str, str]]:
        return Counter((v.column, v.text) for c in self.file_of for v in c.values)

    def _drop(self, model: Container, copy: Copy, name: str) -> None:
        """What is only for one of them does not go into a copy, or two would have the same."""
        for one in model.all():
            box = self.boxes.get(one.last)
            functions = {a.column for a in box.attributes if a.type == "s"} if box else set()
            single = self.list.single | functions
            for value in one.values:
                if value.column not in single and value.dest != "ECUC-FUNCTION-NAME-DEF":
                    continue
                own = copy.own.get(one.number, {})
                if value.column in own or self._counted[value.column, value.text] > 1:
                    continue
                if any(c.start <= one.start < c.end for c in copy.without):
                    continue
                copy.own.setdefault(one.number, {})[value.column] = []
                self.left[value.column].append(name)

    def _say(self) -> None:
        for column, names in self.left.items():
            self.edit.notes.append(
                f"{column} is not copied, because each needs its own. The list has none for "
                f"{_some(names)}."
            )
        for (last, column), names in self.empty.items():
            self.edit.notes.append(
                f"AUTOSAR wants {column} in each {last}, but the list has no value for it: "
                f"{_some(names)}."
            )


def _some(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _unused(name: str, names: set[str]) -> str:
    found, count = name, 2
    while found in names:
        found, count = f"{name}_{count}", count + 1
    return found


def _equal(a: Wish, b: Wish) -> bool:
    return a.keys() == b.keys() and all(
        a[k].keys() == b[k].keys() and all(alike(t, b[k][c]) for c, t in a[k].items()) for k in a
    )


def _key(wish: Wish) -> tuple:
    return tuple(sorted(
        (inside, at, c, tuple(map(normal, t)))
        for (inside, at), values in wish.items() for c, t in values.items()
    ))  # fmt: skip


def _sign(container: Container) -> dict[tuple[str, int, str], list[str]]:
    """All that is in a container, to compare it."""
    count: Counter[str] = Counter()
    found: dict[tuple[str, int, str], list[str]] = {}
    for one in container.all():
        at = count[one.kind]
        count[one.kind] += 1
        found[one.kind, at, _NAME] = []
        for value in one.values:
            found.setdefault((one.kind, at, value.column), []).append(value.text)
    return found


def _with_headers(fields: list[Field]) -> list[Field]:
    """Several containers can have an attribute of the same name. Then the header says which."""
    ways: dict[Field, list[str]] = {}
    for one in fields:
        above, way = one.place, []
        while above:
            way.append(above.label)
            above = above.above
        ways[one] = way if one.column == _NAME else [one.column, *way]
    same: dict[str, list[Field]] = defaultdict(list)
    for one, way in ways.items():
        same[way[0]].append(one)
    done = []
    for one, (name, *above) in ways.items():
        others = [o for o in same[name] if o is not one]
        if others:
            taken = {label for other in others for label in ways[other][1:]}
            place = next((label for label in above if label not in taken), "/".join(above[::-1]))
            if above[0] not in {ways[other][1] for other in others}:
                place = above[0]
            name = f"{place}/{name}"
        done.append(replace(one, header=name))
    return done


def write(draft: Draft, scope: str, path: Path, name: str, all: bool = False) -> None:
    """The list as Excel. With `all`, it has a column for each attribute that is possible."""
    items = Items(Edit(draft, scope), LISTS[name])
    if items.root is None:
        raise ToolError(f"There is no {LISTS[name].root[:3]} in these files.", 404)
    choices = {
        f.header: sorted(items.targets(f.place, f.column)) if items._is_reference(f)
        else items.choices(f) for f in items.fields
    }  # fmt: skip
    sheet.write_table(
        path, LISTS[name].title, name, items.header(all), items.lines(),
        [("scope", scope), ("print", draft.print)], choices,
    )  # fmt: skip
