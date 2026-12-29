"""Containers as tables, one for each kind, and what is different between two files."""

from collections import defaultdict
from collections.abc import Iterable

from app.arxml.document import MODULE, Container, Document
from app.arxml.draft import Draft, within
from app.arxml.standard import Attribute, attributes

MOST_CHOICES = 40
_CHOICES = {"ECUC-ENUMERATION-PARAM-DEF", "ECUC-BOOLEAN-PARAM-DEF"}


def kinds(documents: Iterable[Document]) -> list[dict]:
    """Each kind of container below its module, in the order of the files."""
    found: dict[str, dict] = {}
    for document in documents:
        for c in document.containers:
            if not c.kind:
                continue
            entry = found.setdefault(c.kind, {
                "kind": c.kind, "module": c.kind.partition("/")[0], "name": c.last,
                "parent": c.parent.kind if c.parent else "", "count": 0, "values": False,
            })  # fmt: skip
            entry["count"] += 1
            entry["values"] = entry["values"] or bool(c.values)
    return sorted(found.values(), key=lambda k: k["module"].lower())


def of_kind(documents: dict[str, Document], kind: str) -> list[tuple[str, Container]]:
    return [(f, c) for f, d in documents.items() for c in d.containers if c.kind == kind]


def table(documents: dict[str, Document], kind: str, all: bool = True) -> tuple[list, list[dict]]:
    """The containers of a kind and its columns. With `all`, also those that nothing has yet."""
    rows = of_kind(documents, kind)
    found = columns(rows, attributes(documents.values(), kind))
    return rows, [c for c in found if all or c["used"]]


def columns(
    rows: Iterable[tuple[str, Container]], standard: Iterable[Attribute] = ()
) -> list[dict]:  # fmt: skip
    found: dict[str, dict] = {}
    seen: dict[str, dict[str, None]] = defaultdict(dict)
    for _file, container in rows:
        count: dict[str, int] = defaultdict(int)
        for value in container.values:
            entry = found.setdefault(value.column, {
                "name": value.column, "type": value.dest, "reference": value.reference,
                "many": False, "used": True, "release": "",
            })  # fmt: skip
            count[value.column] += 1
            entry["many"] = entry["many"] or count[value.column] > 1
            if value.dest in _CHOICES and len(seen[value.column]) < MOST_CHOICES:
                seen[value.column][value.text] = None
    for name, entry in found.items():
        entry["choices"] = sorted(seen[name])
        if entry["type"] == "ECUC-BOOLEAN-PARAM-DEF":
            entry["choices"] = ["true", "false"]
    for one in standard:
        entry = found.setdefault(one.column, {
            "name": one.column, "type": one.dest, "reference": one.reference,
            "many": one.many, "used": False, "release": one.release, "choices": [],
        })  # fmt: skip
        entry["many"] = entry["many"] or one.many
        if one.type == "e":
            entry["choices"] = list(dict.fromkeys([*one.choices, *entry["choices"]]))
        elif one.type == "b":
            entry["choices"] = ["true", "false"]
    return list(found.values())


def values_of(container: Container) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for value in container.values:
        found.setdefault(value.column, []).append(value.text)
    return found


def _said(container: Container) -> dict[str, list[str]]:
    """All that somebody reads of a container."""
    about = {"Description": [container.about]} if container.about else {}
    return about | values_of(container)


def row(draft: Draft, file: str, container: Container) -> dict:
    values = values_of(container)
    state, changed = "", []
    if draft.state(file) != "same":
        before = draft.before(file)
        old = before.by_path.get(container.path) if before else None
        if not old:
            state = "new"
        else:
            was, now = _said(old[0]), _said(container)
            changed = [c for c in now | was if now.get(c) != was.get(c)]
            state = "changed" if changed else ""
    return {
        "file": file, "print": draft.sum(file)[:16], "number": container.number,
        "name": container.name, "path": container.path, "kind": container.kind,
        "about": container.about, "values": values,
        "fixed": sorted({v.column for v in container.values if v.fixed}),
        "state": state, "changed": changed, "inside": len(container.children),
        "module": container.tag == MODULE,
    }  # fmt: skip


def filtered(
    rows: list[tuple[str, Container]], q: str, file: str = "", under: str = ""
) -> list[tuple[str, Container]]:
    words = q.lower().split()

    def fits(path: str, container: Container) -> bool:
        if not within(path, file) or (under and not container.path.startswith(f"{under}/")):
            return False
        if not words:
            return True
        text = "\n".join([container.path, *(v.text for v in container.values)]).lower()
        return all(word in text for word in words)

    return [entry for entry in rows if fits(*entry)]


def _keys(document: Document | None) -> dict[tuple[str, int], Container]:
    if document is None:
        return {}
    return {(p, i): c for p, found in document.by_path.items() for i, c in enumerate(found)}


def _alike(container: Container) -> tuple:
    """The same for a container that only has another name."""
    values = tuple((v.column, v.text) for v in container.values if not v.reference)
    return container.kind, values, tuple((c.name, _alike(c)) for c in container.children)


def difference(file: str, before: Document | None, after: Document | None) -> list[dict]:
    """The containers that are new, gone, renamed, or have other values."""
    old, new = _keys(before), _keys(after)
    gone = [c for key, c in old.items() if key not in new]
    come = [c for key, c in new.items() if key not in old]
    # Only the outermost ones: what is inside comes and goes with them
    lost, there = set(gone), set(come)
    gone = [c for c in gone if c.parent not in lost]
    come = {c for c in come if c.parent not in there}
    renamed = _renamed(gone, [c for c in new.values() if c in come])
    names = {b.path: a.path for a, b in renamed}
    found = []
    for (path, at), container in new.items():
        was = names.get(path)
        if container in come and was is None:
            found.append(_entry(file, "new", container, {}, _said(container)))
        outer = next((p for p in names if path == p or path.startswith(f"{p}/")), None)
        same = old.get((names[outer] + path[len(outer) :] if outer else path, at))
        if same is None:
            continue
        a, b = _said(same), _said(container)
        if was or a != b:
            entry = _entry(file, "renamed" if was else "changed", same, a, b)
            found.append(entry | ({"to": container.name} if was else {}))
    ended = {a for a, _b in renamed}
    return found + [_entry(file, "gone", c, _said(c), {}) for c in gone if c not in ended]


def _entry(file: str, state: str, container: Container, a: dict, b: dict) -> dict:
    values = [
        {"column": column, "a": a.get(column, []), "b": b.get(column, [])}
        for column in a | b
        if a.get(column) != b.get(column)
    ]
    return {
        "file": file, "state": state, "kind": container.kind, "name": container.name,
        "path": container.path, "inside": sum(1 for _ in container.all()) - 1, "values": values,
    }  # fmt: skip


def _renamed(
    gone: list[Container], come: list[Container]
) -> list[tuple[Container, Container]]:  # fmt: skip
    """If one is gone and exactly one with the same values has come in the same place."""
    places: dict[tuple, tuple[list, list]] = defaultdict(lambda: ([], []))
    for side, containers in enumerate((gone, come)):
        for c in containers:
            places[(c.path.rpartition("/")[0], _alike(c))][side].append(c)
    return [(a[0], b[0]) for a, b in places.values() if len(a) == len(b) == 1]


def differences(draft: Draft) -> list[dict]:
    """All that was changed here, against the files on the PC."""
    found = []
    for path in sorted(draft.files):
        after = draft.find(path)
        after = after if isinstance(after, Document) else None
        found += difference(path, draft.before(path), after)
    return found


def preview(edit) -> tuple[dict[str, bytes], list[dict], dict[str, Document]]:
    """What an edit would do: the new files, the differences, and all files after it."""
    new, found, after = edit.result(), [], dict(edit.documents)
    for file, data in new.items():
        after[file] = Document(data)
        found += difference(file, edit.documents[file], after[file])
    return new, found, after
