"""All containers and attributes that AUTOSAR has for Dcm and NvM, also those that no file uses yet.

They are from the chapter “Configuration specification” of the documents of AUTOSAR, releases 4.0.3,
4.2.2 and R22-11, and stand in the folder `standard`:

    DcmDspDidSignal < DcmDspDid *, DcmDspDidSignalCompositePool * | 4.2
        DcmDspDidDataRef r(DcmDspData)!

First a container, the ones that it can be in, with “*” if several of it can be there, and the
release if only one of 4.2.2 and R22-11 has it. With “?” before it, only one of those in it can be
there. Then its attributes: name, type, “!” if AUTOSAR wants it always, “*” if it can have several
values, and the release. The types are

    i whole number    f number      b true or false    s name of a function    t text
    e one of these values           r c y a reference to one of these containers
    x a reference to something outside of the configuration    - only with parts of its own

How a value is written is learned from the files if one of them has it, see Patterns. Only for
the others it comes from here.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from app.arxml.document import Container, Document, Pattern, Patterns

_FOLDER = Path(__file__).parent / "standard"
MODULES = ("Dcm", "NvM")
_CONTAINER = "ECUC-PARAM-CONF-CONTAINER-DEF"
_DEST = {
    "i": ("NUMERICAL", "INTEGER-PARAM-DEF"), "f": ("NUMERICAL", "FLOAT-PARAM-DEF"),
    "b": ("NUMERICAL", "BOOLEAN-PARAM-DEF"), "e": ("TEXTUAL", "ENUMERATION-PARAM-DEF"),
    "s": ("TEXTUAL", "FUNCTION-NAME-DEF"), "t": ("TEXTUAL", "STRING-PARAM-DEF"),
}  # fmt: skip
_REFERENCES = {
    "r": "REFERENCE-DEF", "c": "CHOICE-REFERENCE-DEF", "y": "SYMBOLIC-NAME-REFERENCE-DEF",
    "x": "FOREIGN-REFERENCE-DEF",
}  # fmt: skip


@dataclass(frozen=True)
class Attribute:
    container: str
    column: str
    type: str
    needed: bool = False
    many: bool = False
    choices: tuple[str, ...] = ()  # texts, or the kinds of container that a reference can go to
    release: str = ""  # “4.2” or “R22-11”, if only this one has it

    @property
    def reference(self) -> bool:
        return self.type in _REFERENCES

    @property
    def targets(self) -> tuple[str, ...]:
        return self.choices if self.reference and self.type != "x" else ()

    @property
    def tag(self) -> str:
        return (
            "ECUC-REFERENCE-VALUE" if self.reference else f"ECUC-{_DEST[self.type][0]}-PARAM-VALUE"
        )

    @property
    def dest(self) -> str:
        return f"ECUC-{_REFERENCES.get(self.type) or _DEST[self.type][1]}"

    def pattern(self, above: bytes) -> Pattern:
        """How it is written. `above` is the path of the definition of its container."""
        opening = b"<VALUE>"
        if self.reference:
            of = self.choices[0] if self.type == "x" else "ECUC-CONTAINER-VALUE"
            opening = b'<VALUE-REF DEST="%s">' % of.encode()
        return Pattern(
            self.column, self.tag, definition(self.dest, above, self.column), opening, self.dest,
            self.reference, True,
        )  # fmt: skip


def attribute(container: str, text: str) -> Attribute:
    """Reads a line such as “DcmDspDidDataRef r(DcmDspData)! 4.2”."""
    column, type, choices, more = re.fullmatch(r"(\w+) (.)(?:\(([^)]*)\))?(.*)", text).groups()
    release = more.strip("!* ")
    return Attribute(
        container, column, type, "!" in more, "*" in more, tuple((choices or "").split()), release
    )


@dataclass(frozen=True)
class Box:
    """A container."""

    name: str
    parents: dict[str, bool]  # and whether several can be in it
    choice: bool
    release: str
    attributes: list[Attribute] = field(default_factory=list)


class Standard:
    def __init__(self, name: str, text: str):
        self.boxes: dict[str, Box] = {}
        self.children: dict[str, list[str]] = {name: []}
        box = Box(name, {}, False, "")
        for line in text.splitlines():
            if line.startswith(" "):
                box.attributes.append(attribute(box.name, line.strip()))
            elif line and not line.startswith("#"):
                first, _, release = line.partition(" | ")
                own, _, above = first.partition(" < ")
                parents = {p.rstrip(" *"): p.endswith("*") for p in above.split(", ")}
                box = Box(own.lstrip("?"), parents, own.startswith("?"), release)
                self.boxes[box.name] = box
                for parent in parents:
                    self.children.setdefault(parent, []).append(box.name)


@cache
def load(module: str, old: bool) -> Standard:
    file = _FOLDER / f"{module}{'_4.0' if old else ''}.txt"
    return Standard(module, file.read_text("utf-8"))


@cache
def _names(old: bool) -> frozenset[tuple[str, str]]:
    """All attributes. One module can look the same in both, but the others then say which one."""
    boxes = (b for m in MODULES for b in load(m, old).boxes.values())
    return frozenset((b.name, a.column) for b in boxes for a in b.attributes)


def of(documents: Iterable[Document], module: str) -> Standard | None:
    """The one that fits to the files: before AUTOSAR 4.2, or since then."""
    if module not in MODULES:
        return None
    used = set().union(*(d.used for d in documents))
    return load(module, len(used & _names(True)) > len(used & _names(False)))


def attributes(documents: Iterable[Document], kind: str) -> list[Attribute]:
    """Those of a kind of container that can be set here."""
    standard = of(documents, kind.partition("/")[0])
    box = standard and standard.boxes.get(kind.rpartition("/")[2])
    return [a for a in box.attributes if a.type != "-"] if box else []


def possible(documents: Iterable[Document], patterns: Patterns, container: Container) -> list[str]:
    """The kinds of container that can still be made in this one."""
    documents = list(documents)
    standard = of(documents, container.kind.partition("/")[0])
    boxes = standard.boxes if standard else {}
    there = {c.kind for c in container.children}
    if there and container.last in boxes and boxes[container.last].choice:
        return []
    found = []
    for kind in patterns.children(container.kind):
        box = boxes.get(kind.rpartition("/")[2])
        if kind not in there or not box or box.parents.get(container.last, True):
            found.append(kind)
    return found


def teach(patterns: Patterns, documents: Iterable[Document]) -> None:
    """What no file has yet can be written too, if its module is there."""
    documents = list(documents)
    for module in MODULES:
        if module in patterns.definitions and (standard := of(documents, module)):
            _teach(patterns, standard, module, module)


def _teach(patterns: Patterns, standard: Standard, kind: str, last: str) -> None:
    above = path_of(patterns.definitions[kind])
    for name in standard.children.get(last, ()):
        box, own = standard.boxes[name], f"{kind}/{name}"
        patterns.parents.setdefault(own, kind)
        if own not in patterns.definitions:
            dest = "ECUC-CHOICE-CONTAINER-DEF" if box.choice else _CONTAINER
            patterns.definitions[own] = definition(dest, above, name)
            patterns.unused.add(own)
        known = patterns.known.setdefault(own, {})
        place = path_of(patterns.definitions[own])
        for one in box.attributes:
            if one.column not in known and one.type != "-":
                known[one.column] = one.pattern(place)
        _teach(patterns, standard, own, name)


def definition(dest: str, above: bytes, last: str) -> bytes:
    return b'<DEFINITION-REF DEST="%s">%s/%s</DEFINITION-REF>' % (
        dest.encode(), above, last.encode(),
    )  # fmt: skip


def path_of(definition: bytes) -> bytes:
    return re.search(rb">\s*([^<\s]+)", definition)[1]
