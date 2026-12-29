"""Changes over all files: a container that gets another name is also named by others."""

import re
from collections import defaultdict
from collections.abc import Iterable

from app.arxml import standard
from app.arxml.document import (
    CONTAINER,
    MODULE,
    Changes,
    Container,
    Document,
    Fresh,
    NotReadable,
    Patterns,
    Value,
    document_name,
    follow,
)
from app.arxml.draft import Draft
from app.errors import ToolError

_INTEGER = re.compile(r"[+-]?(0[xX][0-9a-fA-F]+|0[bB][01]+|\d+)")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?([eE][+-]?\d+)?|\.\d+([eE][+-]?\d+)?|INF)|NaN")
_BOOLEAN = {"true", "false", "0", "1"}
_REFERENCE = re.compile(
    rb"<((?:[A-Z0-9]+-)*(?:REF|TREF|IREF))\b(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>\s*(/[^<\s]*)\s*</\1>"
)

Where = tuple[str, Container]  # a file and a container in it


class Edit:
    """Some changes that are made together. Nothing is written before `result`."""

    def __init__(self, draft: Draft, scope: str = ""):
        self.draft = draft
        self.documents = draft.documents(scope)
        # What is learned from the other files too, but those of this folder come first
        others = draft.documents() if scope else {}
        self.patterns = Patterns([*self.documents.values(), *others.values()])
        standard.teach(self.patterns, self.documents.values())
        self.changes: dict[str, Changes] = {}
        self.notes: list[str] = []
        self.taken: set[str] = set()  # paths of new containers
        self.fresh: dict[str, Fresh] = {}  # those of them that are no copies
        self.missing: dict[tuple[str, str], None] = {}  # columns, and what they refer to
        self.unused: dict[str, None] = {}  # what no file had before, but AUTOSAR has it
        self.numbers: dict[str, int] = {}  # for names with a number
        self._references: dict[str, list[tuple[str, tuple[int, int]]]] | None = None

    def of(self, file: str) -> Changes:
        if file not in self.changes:
            self.changes[file] = Changes(self.documents[file])
        return self.changes[file]

    def container(self, file: str, print: str, number: int) -> Container:
        """The one that somebody sees on the page, if the file is still the same one."""
        document = self.documents.get(file)
        if document is None:
            raise ToolError("This file cannot be read, or is not in this folder.", 404)
        if self.draft.sum(file)[:16] != print:
            raise ToolError(
                "This file changed meanwhile. The page shows the new values now. Try it again.", 409
            )
        if number >= len(document.containers):
            raise ToolError("This container is not in the file.", 404)
        return document.containers[number]

    def at(self, path: str) -> list[Where]:
        return [(f, c) for f, d in self.documents.items() for c in d.by_path.get(path, ())]

    def everything(self) -> Iterable[Where]:
        for file, document in self.documents.items():
            for container in document.containers:
                yield file, container

    # What can be done

    def set(self, file: str, container: Container, values: dict[str, list[str]]) -> None:
        for column, texts in values.items():
            if texts != [v.text for v in container.of(column)]:
                self.check(container.kind, column, texts)
                self.of(file).set(container, column, texts)

    def describe(self, file: str, container: Container, text: str) -> bool:
        """Another description. Returns whether it is not the same as before."""
        if (text := " ".join(text.split())) == container.about:
            return False
        self.of(file).describe(container, text)
        return True

    def check(self, kind: str, column: str, texts: list[str]) -> None:
        """What is surely wrong is refused. What is only unusual gets a note."""
        pattern = self.patterns.find(kind, column)
        if pattern.unused and texts:
            self.unused[column] = None
        for text in texts:
            wrong = ""
            if pattern.reference:
                if not text.startswith("/") or re.search(r"\s", text):
                    wrong = "a path such as /Package/Module/Container"
                elif not self.at(text) and self._module_of(text):
                    self.missing[column, text] = None  # it can still come, see result
            elif pattern.dest == "ECUC-BOOLEAN-PARAM-DEF":
                if text not in _BOOLEAN:
                    wrong = "true or false"
            elif pattern.dest == "ECUC-INTEGER-PARAM-DEF":
                if not _INTEGER.fullmatch(text):
                    wrong = "a whole number"
            elif pattern.tag == "ECUC-NUMERICAL-PARAM-VALUE":
                if text not in _BOOLEAN and not (
                    _NUMBER.fullmatch(text) or _INTEGER.fullmatch(text)
                ):
                    wrong = "a number"
            if wrong:
                raise ToolError(f"“{column}” needs {wrong}, and not “{text[:80]}”.")

    def _module_of(self, path: str) -> bool:
        """Whether the module of a path is here. If not, nobody can say if the path is right."""
        parts = path.split("/")
        return any(
            c.tag == MODULE for n in range(2, len(parts)) for _f, c in self.at("/".join(parts[:n]))
        )

    def rename(self, container: Container, name: str) -> None:
        """Also in all references to it and to what is inside of it."""
        if name == container.name:
            return
        new = self.free(container.path.rpartition("/")[0], name)
        # A container can be in several files, each with a part of it
        for file, one in self.at(container.path):
            self.of(file).replace(one.name_at, document_name(name))
        moved = {container.path: new}
        for path, places in self.references().items():
            if (target := follow(path, moved)) != path:
                for file, span in places:
                    self.of(file).replace(span, self.documents[file].encode(target))

    def free(self, parent: str, name: str) -> str:
        """The path of a new name, if nothing else has it."""
        document_name(name)
        path = f"{parent}/{name}"
        if self._taken(path):
            raise ToolError(f"There already is a “{name}” in {parent}.")
        self.taken.add(path)
        return path

    def numbered(self, parent: str, name: str, old: str = "") -> str:
        """The path of a new one with this name, or with a number too if it is taken already.
        `old` is the name of the one that it is like."""
        if name != old and not self._taken(f"{parent}/{name}"):
            return self.free(parent, name)
        stem, line = name, "_"
        if name == old and (match := re.fullmatch(r"(.*?)(_?)\d+", name)):
            stem, line = match.groups()
        key = f"{parent}/{stem}{line}"
        count = self.numbers.get(key, 1)
        while self._taken(f"{key}{count}"):
            count += 1
        self.numbers[key] = count + 1
        return self.free(parent, f"{stem}{line}{count}")

    def _taken(self, path: str) -> bool:
        return path in self.taken or bool(self.at(path))

    def references(self) -> dict[str, list[tuple[str, tuple[int, int]]]]:
        """All paths that something in the files refers to, also outside of the ECUC values."""
        if self._references is None:
            found = defaultdict(list)
            for file, document in self.documents.items():
                for match in _REFERENCE.finditer(document.data):
                    path = match[2].decode(document.encoding, "replace")
                    found[path].append((file, match.span(2)))
            self._references = found
        return self._references

    def uses(self, container: Container) -> list[tuple[str, tuple[int, int]]]:
        """Where something else refers to this container, or to something in it."""
        own = [(f, c.start, c.end) for f, c in self.at(container.path)]
        return [
            (file, span)
            for path, places in self.references().items()
            if path == container.path or path.startswith(f"{container.path}/")
            for file, span in places
            if not any(f == file and start <= span[0] < end for f, start, end in own)
        ]

    def copy(self, file: str, container: Container, name: str) -> None:
        if container.tag != CONTAINER:
            raise ToolError("A whole module cannot be copied.")
        path = self.free(container.path.rpartition("/")[0], name)
        changes = self.of(file)
        moved = {container.path: path}
        changes.add(
            container.parent, changes.copy(container, name, moved, {}, self.patterns)
        )  # fmt: skip

    def remove(self, file: str, container: Container, references: bool) -> None:
        """With `references`, the values that refer to it go too."""
        if container.tag != CONTAINER:
            raise ToolError("A whole module cannot be deleted.")
        self.of(file).remove(container)
        # Another file can have the other part of it
        if not references or len(self.at(container.path)) > 1:
            return
        for other, (start, _end) in self.uses(container):
            if value := self.value_at(other, start):
                changes = self.of(other)
                part = (*changes.document.around(value.span), b"")
                if part not in changes.parts:
                    changes.parts.append(part)

    def value_at(self, file: str, at: int) -> Value | None:
        """The value of a container that has this place of the file."""
        for container in self.around(self.documents[file], at):
            for value in container.values:
                if value.span[0] <= at < value.span[1]:
                    return value
        return None

    def around(self, document: Document, at: int) -> Iterable[Container]:
        level = document.modules
        while inner := next((c for c in level if c.start <= at < c.end), None):
            yield inner
            level = inner.children

    def new(
        self, file: str, parent: Container | Fresh, kind: str, name: str,
        values: dict[str, list[str]],
    ) -> Fresh:  # fmt: skip
        """The parent can be a new one too, such as an event for its debouncing."""
        if kind not in self.patterns.children(parent.kind):
            raise ToolError("Such a container is not known here.", 404)
        path = self.free(parent.path, name)
        if kind in self.patterns.unused:
            self.unused[kind.rpartition("/")[2]] = None
        for column, texts in values.items():
            self.check(kind, column, texts)
        fresh = self.fresh[path] = Fresh(file, path, kind, values)
        if isinstance(parent, Fresh):
            parent.children.append(fresh)
        else:
            self.of(file).add(parent, fresh)
        return fresh

    def incomplete(self) -> None:
        """Says what is not in the new ones, but in all others of their kind."""
        always: dict[str, set[str]] = {}
        for _file, container in self.everything():
            inside = {c.kind for c in container.children}
            always[container.kind] = always.get(container.kind, inside) & inside
        without: dict[tuple[str, str], list[str]] = {}
        for fresh in self.fresh.values():
            for kind in sorted(always.get(fresh.kind, set()) - {c.kind for c in fresh.children}):
                without.setdefault((fresh.kind, kind), []).append(fresh.name)
        for (of, kind), names in without.items():
            more = f" and {len(names) - 5} more" if len(names) > 5 else ""
            self.notes.append(
                f"{', '.join(names[:5])}{more}: there is no {kind.rpartition('/')[2]} inside, "
                f"which every other {of.rpartition('/')[2]} has."
            )

    # What comes out

    def result(self) -> dict[str, bytes]:
        """The new files. Each is read again, so that no mistake of this tool can go on."""
        for column, path in self.missing:
            if path not in self.taken:
                self.notes.append(f"{column}: there is no “{path}” in these files.")
        self.missing.clear()
        if self.unused:
            self.notes.append(
                "In none of these files yet, so it is written as in AUTOSAR. Look if your build "
                f"tool knows it: {', '.join(self.unused)}."
            )
        self.unused.clear()
        found = {}
        for file, changes in self.changes.items():
            data = changes.result(self.patterns)
            if data == changes.document.data:
                continue
            try:
                Document(data)
            except NotReadable as error:
                raise ToolError(
                    f"{file} would not be right after this change. {error}", 500
                ) from None
            found[file] = data
        return found
