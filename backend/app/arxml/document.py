"""One ARXML file: where its containers and values are, and how to change them.

Nothing is written again that did not change. Each change replaces some bytes of the file, so that
comments, the order, the line ends and the indentation stay, and a comparison in Git only shows
what somebody really changed.
"""

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from xml.parsers import expat
from xml.sax.saxutils import escape

from app.errors import ToolError

MODULE = "ECUC-MODULE-CONFIGURATION-VALUES"
CONTAINER = "ECUC-CONTAINER-VALUE"
PARAMETERS, REFERENCES = "PARAMETER-VALUES", "REFERENCE-VALUES"
_INNER = ("SUB-CONTAINERS", "CONTAINERS")
_VALUE_BLOCKS = (PARAMETERS, REFERENCES)

_TAG = re.compile(
    rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>"
    rb"|<(/?)([A-Za-z_][\w.:-]*)([^<>\"']*(?:(?:\"[^\"]*\"|'[^']*')[^<>\"']*)*)>",
    re.S,
)
_ENTITY = re.compile(r"&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);")
_NAMES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
_UUID = re.compile(rb"(\sUUID\s*=\s*)(\"[^\"]*\"|'[^']*')")
_DEST = re.compile(rb"\sDEST\s*=\s*[\"']([^\"']*)")
_INSIDE = re.compile(rb"<[^>]*>")
_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
SHORT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")

Span = tuple[int, int]


class NotReadable(Exception):
    """The file cannot be read, or not be changed without a risk. The text says why."""


@dataclass(slots=True)
class Value:
    column: str  # the last part of the definition
    text: str
    span: Span
    tag: str
    definition: Span  # the whole element DEFINITION-REF
    dest: str  # the kind of the definition, such as ECUC-BOOLEAN-PARAM-DEF
    reference: bool
    inner: Span | None  # the text itself, if there is one
    opening: Span | None  # the start of the element that has the text
    alone: bool  # <VALUE/>

    @property
    def fixed(self) -> bool:
        """It has parts of its own, so it cannot be changed here."""
        return self.inner is None and not self.alone


@dataclass(slots=True)
class Block:
    """An element around several others, such as PARAMETER-VALUES."""

    span: Span
    end: int  # where its last element ends, or where it is empty
    alone: bool  # <PARAMETER-VALUES/>


@dataclass(slots=True, eq=False)
class Container:
    number: int  # its place in the file
    tag: str
    start: int
    parent: Container | None
    end: int = 0
    name: str = ""
    name_at: Span = (0, 0)
    path: str = ""  # as references name it
    kind: str = ""  # the names of the definitions from the module on
    definition: Span = (0, 0)
    head: int = 0  # where its names end, and a description can follow
    about: str = ""  # its description
    about_at: Span | None = None  # the text of it in its first language
    description: Span | None = None  # the whole element
    values: list[Value] = field(default_factory=list)
    blocks: dict[str, Block] = field(default_factory=dict)
    children: list[Container] = field(default_factory=list)

    def of(self, column: str) -> list[Value]:
        return [v for v in self.values if v.column == column]

    def text(self, column: str) -> str:
        """The first value, or nothing."""
        return next((v.text for v in self.values if v.column == column), "")

    def all(self) -> Iterable[Container]:
        """This one and all inside of it."""
        yield self
        for child in self.children:
            yield from child.all()

    @property
    def last(self) -> str:
        return self.kind.rpartition("/")[2]


def _plain(data: bytes, encoding: str) -> str:
    text = data.decode(encoding, "replace")
    if "&" not in text:
        return text.strip()

    def one(match: re.Match) -> str:
        found = match[1]
        if found[0] != "#":
            return _NAMES[found]
        code = int(found[2:], 16) if found[1] == "x" else int(found[1:])
        return chr(code) if code < 0x110000 else "\ufffd"

    return _ENTITY.sub(one, text).strip()


@dataclass(slots=True)
class _Open:
    tag: str
    start: int
    inner: int
    attributes: bytes
    path: str = ""
    container: Container | None = None
    value: dict | None = None

    def names_end(self, at: int) -> None:
        if self.container:
            self.container.head = at


class Document:
    def __init__(self, data: bytes):
        self.data = data
        self.encoding = _check(data)
        self.newline = b"\r\n" if b"\r\n" in data[:4000] else b"\n"
        self.containers: list[Container] = []  # with the modules, in the order of the file
        if MODULE.encode() in data:
            self._read()

    @cached_property
    def by_path(self) -> dict[str, list[Container]]:
        """Mostly one, but variants of a container can have the same path."""
        found: dict[str, list[Container]] = {}
        for container in self.containers:
            found.setdefault(container.path, []).append(container)
        return found

    @cached_property
    def used(self) -> set[tuple[str, str]]:
        """Which containers have which columns."""
        return {(c.last, v.column) for c in self.containers for v in c.values}

    @property
    def modules(self) -> list[Container]:
        return [c for c in self.containers if c.parent is None]

    def _read(self) -> None:
        stack = [_Open("", 0, 0, b"")]
        for match in _TAG.finditer(self.data):
            name = match[2]
            if name is None:
                continue
            tag = name.decode("ascii", "replace")
            if not match[1]:
                if ":" in tag:
                    raise NotReadable("Its elements have a prefix, which cannot be read here.")
                self._open(stack, tag, match)
                if not match[3].endswith(b"/"):
                    continue
                self._close(stack, match.end(), match.end(), True)
            else:
                self._close(stack, match.start(), match.end(), False)

    def _open(self, stack: list[_Open], tag: str, match: re.Match) -> None:
        outer = stack[-1]
        new = _Open(tag, match.start(), match.end(), match[3], outer.path)
        if tag == MODULE or tag == CONTAINER:
            parent = next((o.container for o in reversed(stack) if o.container), None)
            # A container that is in no module, or in something unknown, is left alone
            if (tag == MODULE) == (parent is None) and (tag == MODULE or outer.tag in _INNER):
                new.container = Container(len(self.containers), tag, match.start(), parent)
                self.containers.append(new.container)
                if parent:
                    parent.children.append(new.container)
        elif outer.tag in _VALUE_BLOCKS:
            new.value = {}
        stack.append(new)

    def _close(self, stack: list[_Open], inner: int, end: int, alone: bool) -> None:
        done, outer = stack.pop(), stack[-1]
        tag, container = done.tag, outer.container
        if tag == "SHORT-NAME":
            text = self._text(done.inner, inner)
            outer.path = f"{outer.path}/{text}"
            if container:
                container.name, container.name_at = text, (done.inner, inner)
                container.path = outer.path
            outer.names_end(end)
        elif tag in ("SHORT-NAME-FRAGMENTS", "LONG-NAME"):
            outer.names_end(end)
        elif tag == "L-2" and outer.tag == "DESC" and (owner := stack[-2].container):
            if owner.about_at is None and not alone:
                owner.about_at = done.inner, inner
                text = _INSIDE.sub(b"", self.data[done.inner : inner])
                owner.about = " ".join(_plain(text, self.encoding).split())
        elif tag == "DESC" and container:
            container.description = done.start, end
        elif tag == "DEFINITION-REF":
            text = self._text(done.inner, inner)
            last = text.rpartition("/")[2]
            if outer.value is not None:
                dest = _DEST.search(done.attributes)
                outer.value |= {
                    "column": last, "definition": (done.start, end),
                    "dest": dest[1].decode("ascii", "replace") if dest else "",
                }  # fmt: skip
            elif container:
                container.definition = (done.start, end)
                container.kind = f"{container.parent.kind}/{last}" if container.parent else last
        elif tag in ("VALUE", "VALUE-REF") and outer.value is not None:
            whole = b"<" not in self.data[done.inner : inner] and not alone
            again = "text" in outer.value
            outer.value |= {
                "text": self._text(done.inner, inner),
                "inner": (done.inner, inner) if whole and not again else None,
                "opening": (done.start, done.inner),
                "alone": alone and not again,
            }
        elif tag == "TARGET-REF" and len(stack) > 1 and stack[-2].value is not None:
            stack[-2].value |= {"text": self._text(done.inner, inner)}
        elif done.value is not None and (owner := stack[-2].container):
            if "column" in done.value:
                owner.values.append(Value(
                    done.value["column"], done.value.get("text", ""), (done.start, end), tag,
                    done.value["definition"], done.value["dest"], outer.tag == REFERENCES,
                    done.value.get("inner"), done.value.get("opening"),
                    done.value.get("alone", False),
                ))  # fmt: skip
        elif container and tag in (*_VALUE_BLOCKS, *_INNER):
            last = inner
            while last > done.inner and self.data[last - 1] in b" \t\r\n":
                last -= 1
            container.blocks[tag] = Block((done.start, end), last, alone)
        elif done.container:
            done.container.end = end

    def _text(self, start: int, end: int) -> str:
        return _plain(self.data[start:end], self.encoding)

    def encode(self, text: str) -> bytes:
        if _FORBIDDEN.search(text):
            raise ToolError("This text has a character that cannot be in an ARXML file.")
        return escape(text).encode(self.encoding, "xmlcharrefreplace")

    def indent(self, at: int) -> bytes | None:
        """The spaces before an element, or None if something else is before it in its line."""
        start = self.data.rfind(b"\n", 0, at) + 1
        before = self.data[start:at]
        return before if start and not before.strip() else None

    def step(self, container: Container) -> bytes:
        """How much further each level begins."""
        outer, inner = self.indent(container.start), self.indent(container.definition[0])
        if outer is None or inner is None or not inner.startswith(outer):
            return b""
        return inner[len(outer) :]

    def around(self, span: Span) -> Span:
        """With the line end and the spaces before it, so that no empty line is left."""
        start = span[0]
        if self.indent(start) is not None:
            start = self.data.rfind(b"\n", 0, start)
            if start and self.data[start - 1 : start] == b"\r":
                start -= 1
        return start, span[1]


def _check(data: bytes) -> str:
    """The encoding of a file that can be read and changed."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise NotReadable("It is in UTF-16. Save it in UTF-8.")
    parser, found = expat.ParserCreate(), ["utf-8"]

    def declaration(_version, encoding, _standalone) -> None:
        found[0] = (encoding or "utf-8").lower()

    def doctype(*_all) -> None:
        raise NotReadable("It has a DOCTYPE, which ARXML files do not have.")

    parser.XmlDeclHandler, parser.StartDoctypeDeclHandler = declaration, doctype
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise NotReadable(f"It is not a complete XML file: {error}.") from None
    if found[0] not in ("utf-8", "us-ascii", "iso-8859-1"):
        raise NotReadable(f"It is in {found[0].upper()}. Save it in UTF-8.")
    return found[0]


@dataclass(slots=True)
class Pattern:
    """How a value of one column is written, taken from one that is there."""

    column: str
    tag: str
    definition: bytes
    opening: bytes  # <VALUE> or <VALUE-REF DEST="...">
    dest: str
    reference: bool
    unused: bool = False  # no file has one yet, so it is written as in AUTOSAR


def pattern_of(document: Document, value: Value) -> Pattern | None:
    if not value.opening:
        return None
    start, end = value.definition
    opening = document.data[slice(*value.opening)]
    if opening.endswith(b"/>"):
        opening = opening[:-2].rstrip() + b">"
    return Pattern(
        value.column, value.tag, document.data[start:end], opening, value.dest, value.reference
    )


@dataclass(slots=True, eq=False)
class Fresh:
    """A new container that is in no file yet, and those that are new in it."""

    file: str
    path: str
    kind: str
    values: dict[str, list[str]]
    children: list[Fresh] = field(default_factory=list)
    about: str = ""

    @property
    def name(self) -> str:
        return self.path.rpartition("/")[2]


class Changes:
    """What to replace in one file. All places are those of the file before the change."""

    def __init__(self, document: Document):
        self.document = document
        self.parts: list[tuple[int, int, bytes]] = []
        self.values: dict[int, dict[str, list[str]]] = {}  # number of a container: column: texts
        self.inside: dict[int, list[bytes | Fresh]] = {}  # new containers
        self.about: dict[int, str] = {}  # descriptions
        self.gone: list[Container] = []

    def replace(self, span: Span, text: bytes) -> None:
        self.parts.append((*span, text))

    def set(self, container: Container, column: str, texts: list[str]) -> None:
        self.values.setdefault(container.number, {})[column] = texts

    def describe(self, container: Container, text: str) -> None:
        self.about[container.number] = text

    def remove(self, container: Container) -> None:
        self.gone.append(container)

    def add(self, parent: Container, element: bytes | Fresh) -> None:
        self.inside.setdefault(parent.number, []).append(element)

    def result(self, patterns: Patterns) -> bytes:
        parts = list(self.parts)
        for number in self.values.keys() | self.inside.keys():
            container = self.document.containers[number]
            inner = self._elements(self.inside.get(number, ()), patterns)
            parts += self.of(container, self.values.get(number, {}), inner, patterns)
        for number, text in self.about.items():
            parts += self._described(self.document.containers[number], text)
        return splice(self.document.data, self._without(parts, self.gone))

    def _described(self, container: Container, text: str) -> list[tuple[int, int, bytes]]:
        """The parts for another description. Those in other languages stay."""
        document, text = self.document, " ".join(text.split())
        if text == container.about:
            return []
        if not text:
            return [(*document.around(container.description), b"")]
        if container.about_at:
            return [(*container.about_at, document.encode(text))]
        level, step = document.indent(container.start), document.step(container)
        one, two = (self._line(level, step, depth) for depth in (1, 2))
        element = b"".join(
            [b"<DESC>", two, b'<L-2 L="EN">', document.encode(text), b"</L-2>", one, b"</DESC>"]
        )
        if container.description:
            return [(*container.description, element)]
        return [(container.head, container.head, one + element)]

    def _elements(self, new: Iterable[bytes | Fresh], patterns: Patterns) -> list[bytes]:
        return [self.element(e, patterns) if isinstance(e, Fresh) else e for e in new]

    def _without(
        self, parts: list[tuple[int, int, bytes]], gone: Iterable[Container]
    ) -> list[tuple[int, int, bytes]]:
        away = [self.document.around((c.start, c.end)) for c in gone]
        away = [a for a in away if not any(b != a and b[0] <= a[0] and a[1] <= b[1] for b in away)]
        # A change inside of what is deleted does not matter any more
        parts = [p for p in parts if not any(a <= p[0] < b for a, b in away)]
        return [*parts, *((a, b, b"") for a, b in dict.fromkeys(away))]

    def of(
        self, container: Container, values: dict[str, list[str]], inner: list[bytes],
        patterns: Patterns,
    ) -> list[tuple[int, int, bytes]]:  # fmt: skip
        """The parts for one container: other texts, more or fewer values, and new ones."""
        document, parts = self.document, []
        new: dict[str, list[bytes]] = {PARAMETERS: [], REFERENCES: []}
        for column, texts in values.items():
            there = container.of(column)
            for value, text in zip(there, texts):
                if value.text != text:
                    if value.fixed:
                        raise ToolError(f"“{column}” of {container.name} cannot be changed here.")
                    if value.inner:
                        parts.append((*value.inner, document.encode(text)))
                    else:
                        parts.append((*value.opening, self._filled(value, text)))
            for value in there[len(texts) :]:
                parts.append((*document.around(value.span), b""))
            if more := texts[len(there) :]:
                own = pattern_of(document, there[0]) if there else None
                pattern = own or patterns.find(container.kind, column)
                block = REFERENCES if pattern.reference else PARAMETERS
                new[block] += [self._value(pattern, text) for text in more]
        level = document.indent(container.start)
        step = document.step(container)
        tag = "CONTAINERS" if container.tag == MODULE else "SUB-CONTAINERS"
        at = container.definition[1]
        for name, elements in ((PARAMETERS, new[PARAMETERS]), (REFERENCES, new[REFERENCES]),
                               (tag, inner)):  # fmt: skip
            block = container.blocks.get(name)
            if elements:
                start = self._line(level, step, 2)
                text = b"".join(start + _indented(e, start, step) for e in elements)
                end = self._line(level, step, 1)
                raw = name.encode()
                if block is None:
                    parts.append(
                        (at, at, end + b"<" + raw + b">" + text + end + b"</" + raw + b">")
                    )
                elif block.alone:
                    parts.append((*block.span, b"<" + raw + b">" + text + end + b"</" + raw + b">"))
                else:
                    parts.append((block.end, block.end, text))
            if block:
                at = block.span[1]
        return parts

    def _line(self, level: bytes | None, step: bytes, depth: int) -> bytes:
        """The start of a new line, or nothing if the file has no lines here."""
        return b"" if level is None else self.document.newline + level + step * depth

    def _filled(self, value: Value, text: str) -> bytes:
        return self._text(pattern_of(self.document, value).opening, text)

    def _text(self, opening: bytes, text: str) -> bytes:
        end = b"</" + opening[1:].split()[0].rstrip(b">") + b">"
        return opening + self.document.encode(text) + end

    def _value(self, pattern: Pattern, text: str) -> bytes:
        tag = pattern.tag.encode()
        parts = [pattern.definition, self._text(pattern.opening, text)]
        return b"\n".join([b"<" + tag + b">", *(b"\t" + p for p in parts), b"</" + tag + b">"])

    def element(self, fresh: Fresh, patterns: Patterns) -> bytes:
        """A new container. Its lines begin with one tab for each level, see _indented."""
        name, values, kind = fresh.name, fresh.values, fresh.kind
        definition = patterns.definitions[kind]
        inner = [self.element(child, patterns) for child in fresh.children]
        lines = [b"<" + CONTAINER.encode() + b">", b"\t<SHORT-NAME>" + self.document.encode(name)
                 + b"</SHORT-NAME>"]  # fmt: skip
        if fresh.about:
            text = self.document.encode(" ".join(fresh.about.split()))
            lines += [b"\t<DESC>", b'\t\t<L-2 L="EN">' + text + b"</L-2>", b"\t</DESC>"]
        lines.append(b"\t" + definition)
        new: dict[bytes, list[bytes]] = {}
        for column, texts in values.items():
            pattern = patterns.find(kind, column) if texts else None
            for text in texts:
                block = REFERENCES if pattern.reference else PARAMETERS
                new.setdefault(block.encode(), []).append(self._value(pattern, text))
        blocks = [(PARAMETERS.encode(), new.get(PARAMETERS.encode(), [])),
                  (REFERENCES.encode(), new.get(REFERENCES.encode(), [])),
                  (b"SUB-CONTAINERS", inner)]  # fmt: skip
        for tag, elements in blocks:
            if elements:
                lines.append(b"\t<" + tag + b">")
                lines += [b"\t\t" + line for e in elements for line in e.split(b"\n")]
                lines.append(b"\t</" + tag + b">")
        return b"\n".join([*lines, b"</" + CONTAINER.encode() + b">"])

    def copy(
        self, container: Container, name: str, moved: dict[str, str],
        values: dict[int, dict[str, list[str]]], patterns: Patterns,
        inner: dict[int, list[bytes | Fresh]] | None = None, without: Iterable[Container] = (),
        names: dict[int, str] | None = None, about: str | None = None,
    ) -> bytes:  # fmt: skip
        """The same container with another name. References to a path in `moved`, or to something
        inside of it, go to the new path. `values` are other values, by the number of the
        container in it, `inner` are more containers for it, `names` other names, and `about`
        another description."""
        document, parts = self.document, [(*container.name_at, document_name(name))]
        if about is not None:
            parts += self._described(container, about)
        for one in container.all():
            if other := (names or {}).get(one.number):
                parts.append((*one.name_at, document_name(other)))
                moved = moved | {one.path: follow(one.path, moved).rpartition("/")[0] + f"/{other}"}
        for one in container.all():
            other = values.get(one.number, {})
            new = self._elements((inner or {}).get(one.number, ()), patterns)
            parts += self.of(one, other, new, patterns)
            for value in one.values:
                if value.reference and value.inner and value.column not in other:
                    if (target := follow(value.text, moved)) != value.text:
                        parts.append((*value.inner, document.encode(target)))
            head = document.data[one.start : one.name_at[0]]
            for match in _UUID.finditer(head):  # no two elements can have the same
                at = one.start + match.start(2)
                parts.append((at, at + len(match[2]), f'"{uuid.uuid4()}"'.encode()))
        start = container.start
        parts = self._without(parts, without)
        inside = [(a - start, b - start, text) for a, b, text in parts]
        text = splice(document.data[start : container.end], inside)
        # The other lines keep their own indentation, which is already right for a sibling
        return _Ready(text)


class _Ready(bytes):
    """Its lines are already indented, as those of the container that it is a copy of."""


def document_name(name: str) -> bytes:
    if not SHORT_NAME.fullmatch(name):
        raise ToolError(
            f"“{name[:60]}” is not a name for AUTOSAR. It has to begin with a letter, and can have "
            "letters, digits and “_”, at most 128 together."
        )
    return name.encode("ascii")


def follow(path: str, moved: dict[str, str]) -> str:
    """Where a path goes when the containers in `moved` have other paths."""
    rest, tail = path, ""
    while rest:
        if rest in moved:
            return moved[rest] + tail
        rest, _, last = rest.rpartition("/")
        tail = f"/{last}{tail}"
    return path


def _indented(element: bytes, start: bytes, step: bytes) -> bytes:
    """Puts an element with tabs into a file with other spaces. `start` is what each of its lines
    begins with, from the line end on. It is empty in a file without lines."""
    if isinstance(element, _Ready):
        return element
    first, *others = element.split(b"\n")
    done = [first]
    for line in others:
        text = line.lstrip(b"\t")
        done.append(start + step * (len(line) - len(text)) + text)
    return b"".join(done)


def splice(data: bytes, parts: list[tuple[int, int, bytes]]) -> bytes:
    """Replaces parts of a text. What goes to the same place stays in its order."""
    done, at = [], 0
    for start, end, text in sorted(parts, key=lambda p: (p[0], p[1])):
        if start < at:
            raise ToolError("Two of these changes are at the same place. Make them one by one.")
        done += [data[at:start], text]
        at = end
    return b"".join([*done, data[at:]])


class Patterns:
    """How the values of all containers of a kind are written, learned from those in the files."""

    def __init__(self, documents: Iterable[Document]):
        self.known: dict[str, dict[str, Pattern]] = {}
        self.definitions: dict[str, bytes] = {}
        self.parents: dict[str, str] = {}
        self.unused: set[str] = set()  # kinds that no file has, but AUTOSAR
        for document in documents:
            for container in document.containers:
                if not container.kind:
                    continue
                columns = self.known.setdefault(container.kind, {})
                self.definitions.setdefault(
                    container.kind, document.data[slice(*container.definition)]
                )
                if container.parent:
                    self.parents[container.kind] = container.parent.kind
                for value in container.values:
                    if value.column not in columns and (new := pattern_of(document, value)):
                        columns[value.column] = new

    def find(self, kind: str, column: str) -> Pattern:
        if found := self.known.get(kind, {}).get(column):
            return found
        raise ToolError(
            f"No {kind.rpartition('/')[2]} in these files has “{column}”, so it is not known how "
            "to write it. Add it once in your AUTOSAR editor."
        )

    def children(self, kind: str) -> list[str]:
        return [child for child, parent in self.parents.items() if parent == kind]
