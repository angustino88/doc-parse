"""Which attributes an event and a DTC can have in these files, and in which container each is.

Some are in containers that several events or DTCs share, such as DemDTCAttributes. Some can be
there several times, such as those of a warning lamp. And some are in no file yet.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from app.arxml import dem
from app.arxml.document import Container, Pattern
from app.arxml.edits import Edit

Key = tuple[str, int, str]  # kind of container, which one of them, and column
_CHOICE = "DemDebounceAlgorithmClass"


@dataclass(eq=False)
class Shared:
    """Containers that others name, and that have attributes of them."""

    group: str
    owner: str  # the kind that has the reference
    column: str
    classes: list[Container]
    users: dict[str, list[str]]  # path of a class: the events or DTCs with it

    @property
    def key(self) -> Key:
        return self.owner, 0, self.column


@dataclass(frozen=True)
class Field:
    header: str
    group: str  # “event” or “dtc”
    kind: str
    column: str
    at: int = 0
    used: int = 0  # how many containers have it
    of: int = 0
    standard: dem.Attribute | None = None
    shared: Shared | None = None  # it is in one of these containers

    @property
    def key(self) -> Key:
        return self.kind, self.at, self.column


@dataclass
class Fields:
    edit: Edit
    old: bool  # before AUTOSAR 4.2
    all: list[Field] = field(default_factory=list)
    shared: list[Shared] = field(default_factory=list)
    creatable: set[str] = field(default_factory=set)
    unclear: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.table = dem.OLD if self.old else dem.NEW

    def add(self, group: str, roots: list[Container], without: Iterable[str]) -> None:
        """The attributes of these containers, of what is inside, and of what they share."""
        inside: dict[str, list[Container]] = {}
        most: Counter[str] = Counter()
        for root in roots:
            count = Counter(c.kind for c in root.all())
            most |= count
            for one in root.all():
                inside.setdefault(one.kind, []).append(one)
        for kind in inside:
            above, _, last = kind.rpartition("/")
            choice = above.endswith(_CHOICE) or self._choice(above) or self._choice(kind)
            if above in inside and last != _CHOICE and not choice:
                self.creatable.add(kind)
        for last in self.table:
            above = dem.parent(last, self.old)
            if above and group == "event" and not any(_last(k) == last for k in inside):
                for kind in [k for k in inside if _last(k) == above]:
                    self._container(kind, last)
                    inside[f"{kind}/{last}"] = []
        for kind, containers in inside.items():
            for at in range(max(1, most[kind])):
                self._fields(group, kind, containers, at, without if not at else ())
        for shared in self._classes(group, roots):
            self.shared.append(shared)
            kinds = {
                c.kind: [d for d in shared.classes if d.kind == c.kind] for c in shared.classes
            }
            for kind, containers in kinds.items():
                self._fields(group, kind, containers, 0, (), shared)

    def _choice(self, kind: str) -> bool:
        return b"ECUC-CHOICE-CONTAINER-DEF" in self.edit.patterns.definitions.get(kind, b"")

    def _container(self, parent: str, last: str) -> None:
        """How to write a container that no file has yet."""
        patterns, kind = self.edit.patterns, f"{parent}/{last}"
        patterns.parents[kind] = parent
        patterns.definitions[kind] = _definition("ECUC-PARAM-CONF-CONTAINER-DEF",
                                                 self._path(parent), last)  # fmt: skip
        self.creatable.add(kind)

    def _path(self, kind: str) -> bytes:
        return re.search(rb">\s*([^<\s]+)", self.edit.patterns.definitions[kind])[1]

    def _fields(
        self, group: str, kind: str, containers: list[Container], at: int,
        without: Iterable[str], shared: Shared | None = None,
    ) -> None:  # fmt: skip
        used: Counter[str] = Counter()
        fixed = set(without)
        for container in containers:
            used.update({v.column: 1 for v in container.values})
            fixed |= {v.column for v in container.values if v.fixed}
        standard = {a.column: a for a in self.table.get(_last(kind), ())}
        for column in dict.fromkeys([*used, *standard]):
            if column in fixed:
                continue
            own = standard.get(column)
            known = self.edit.patterns.known.setdefault(kind, {})
            if column not in known and own:
                known[column] = Pattern(
                    column, own.tag, _definition(own.dest, self._path(kind), column),
                    b'<VALUE-REF DEST="ECUC-CONTAINER-VALUE">' if own.reference else b"<VALUE>",
                    own.dest, own.reference,
                )  # fmt: skip
            if column in known:
                self.all.append(
                    Field(f"{column} {at + 1}" if at else column, group, kind, column, at,
                          used[column], len(containers), own, shared)
                )  # fmt: skip

    def _classes(self, group: str, roots: list[Container]) -> list[Shared]:
        found = []
        for one in [f for f in self.all if f.group == group and f.column in dem.SHARED]:
            users: dict[str, list[str]] = defaultdict(list)
            for root in roots:
                for container in root.all():
                    if container.kind == one.kind and (path := container.text(one.column)):
                        users[path].append(root.path)
            kinds = {c.kind for path in users for _f, c in self.edit.at(path)}
            last = one.standard.choices[0] if one.standard else ""
            classes = [
                c for _f, c in self.edit.everything()
                if c.kind in kinds or (not kinds and c.last == last)
            ]  # fmt: skip
            if classes:
                found.append(Shared(group, one.kind, one.column, classes, users))
        return found

    def name(self, reserved: Iterable[str]) -> None:
        """Two containers can have an attribute of the same name. Then the header says which."""
        count = Counter(f.header for f in self.all) + Counter(reserved)
        self.unclear = {plain(h) for h, n in count.items() if n > 1} - {plain(r) for r in reserved}
        self.all = [
            replace(f, header=f"{_last(f.kind)}/{f.header}") if count[f.header] > 1 else f
            for f in self.all
        ]
        self.by_name = {plain(f.header): f for f in self.all}

    def find(self, header: str) -> Field | None:
        """Also the second one of something, if no event here has two."""
        if found := self.by_name.get(plain(header)):
            return found
        match = re.fullmatch(r"(.*\D)([2-9])", header.strip())
        first = match and self.by_name.get(plain(match[1]))
        if first and first.at == 0 and _last(first.kind) in dem.SEVERAL:
            return replace(first, header=f"{first.header} {match[2]}", at=int(match[2]) - 1, used=0)
        return None

    def missing(self) -> list[str]:
        """Containers of the standard that no event and no DTC here has, and that this tool cannot
        make."""
        there = {_last(f.kind) for f in self.all}
        return [
            name for name, attributes in self.table.items()
            if attributes and name not in there
        ]  # fmt: skip


def _definition(dest: str, above: bytes, last: str) -> bytes:
    return b'<DEFINITION-REF DEST="%s">%s/%s</DEFINITION-REF>' % (
        dest.encode(), above, last.encode(),
    )  # fmt: skip


def _last(kind: str) -> str:
    return kind.rpartition("/")[2]


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())
