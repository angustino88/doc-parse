"""Numbers that may be there only once, such as the ID of an event or the code of a DTC."""

from collections import defaultdict

from app.arxml.document import Container, Document

# Each is for one container among those of its kind in the same place. The numbers of the first
# ones are only for the code, so any free one will do. The others mean something outside of it.
NUMBERS = {
    "DemEventId", "DemOperationCycleId", "DemEnableConditionId", "DemStorageConditionId",
    "FiMFunctionId", "NvMNvramBlockIdentifier", "FeeBlockNumber",
}  # fmt: skip
CODES = {
    "DemDtcValue", "DemUdsDTC", "DcmDspDidIdentifier", "DcmDspRoutineIdentifier",
    "DcmDspSessionLevel", "DcmDspSecurityLevel", "DcmDsdSidTabId", "DcmDsdSidTabServiceId",
}  # fmt: skip
_ONCE = NUMBERS | CODES


def number(text: str) -> int | None:
    try:
        return int(text, 0)
    except ValueError:
        try:
            return int(text)  # 007
        except ValueError:
            return None


def twice(documents: dict[str, Document]) -> list[dict]:
    """Each number that several containers have, and which ones."""
    places: dict[tuple, list[tuple[str, Container]]] = defaultdict(list)
    highest: dict[tuple, int] = {}
    for file, document in documents.items():
        for container in document.containers:
            for value in container.values:
                if value.column not in _ONCE or (found := number(value.text)) is None:
                    continue
                if b"<IS-AUTO-VALUE>true<" in document.data[slice(*value.span)]:
                    continue  # the build tool gives it a number of its own
                place = (container.kind, container.path.rpartition("/")[0], value.column)
                highest[place] = max(found, highest.get(place, 0))
                places[*place, found].append((file, container))
    result = []
    for (*place, found), users in places.items():
        if len(users) < 2:
            continue
        for group in _together(documents, users):
            if len(group) > 1:
                column = place[2]
                result.append({
                    "column": column, "number": found, "kind": place[0],
                    "free": highest[tuple(place)] + 1 if column in NUMBERS else None,
                    "containers": [{"name": c.name, "path": c.path, "file": f} for f, c in group],
                })  # fmt: skip
    return result


def _together(
    documents: dict[str, Document], users: list[tuple[str, Container]]
) -> list[list[tuple[str, Container]]]:  # fmt: skip
    """Those that are for the same program. Two variants of a configuration can have the same
    numbers, and two fault memories the same DTC."""
    groups: dict[tuple, list[tuple[str, Container]]] = defaultdict(list)
    for file, container in users:
        groups[_memory(documents, file, container)].append((file, container))
    found = []
    for group in groups.values():
        parts: list[list[tuple[str, Container]]] = []
        for user in group:
            for part in parts:
                if not any(_variants(documents, user[0], other[0]) for other in part):
                    part.append(user)
                    break
            else:
                parts.append([user])
        found += parts
    return found


def _memory(documents: dict[str, Document], file: str, container: Container) -> tuple:
    for path in (v.text for v in container.values if v.column == "DemDTCAttributesRef"):
        for one in documents[file].by_path.get(path, ()):
            return tuple(v.text for v in one.of("DemMemoryDestinationRef"))
    return ()


def _variants(documents: dict[str, Document], a: str, b: str) -> bool:
    """Whether both files set the same things. The parts of a split configuration do not."""
    if a == b:
        return False
    one, other = documents[a].by_path, documents[b].by_path
    return any(
        path in other and any(c.values for c in found) and any(c.values for c in other[path])
        for path, found in one.items()
    )


def say(found: list[dict], before: list[dict]) -> list[str]:
    """What is there twice since a change."""
    known = {
        (f["column"], f["number"], c["path"], c["file"]) for f in before for c in f["containers"]
    }
    notes = []
    for one in found:
        new = [
            c for c in one["containers"]
            if (one["column"], one["number"], c["path"], c["file"]) not in known
        ]  # fmt: skip
        if new:
            names = [c["name"] for c in one["containers"]]
            more = f" and {len(names) - 5} more" if len(names) > 5 else ""
            free = f" The next free number is {one['free']}." if one["free"] is not None else ""
            text = f"0x{one['number']:X}" if one["column"] in CODES else str(one["number"])
            notes.append(
                f"{one['column']} {text} is there {len(names)} times: "
                f"{', '.join(names[:5])}{more}.{free}"
            )
    return notes
