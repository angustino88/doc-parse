"""New versions of the files of a project, without a new upload.

The page compares a folder with what is here, and sends only what is different:

    list_files   what the project has, with a checksum of each file
    begin        an empty folder <project>/update/<id> for what will be sent
    receive      some of the files, which change nothing yet
    apply        all at once: takes them over, deletes what the folder does not have any more, and
                 says which variants have to be read again
"""

import hashlib
import secrets
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from app import versions
from app.config import get_settings
from app.errors import ToolError
from app.intake import Store, clear, safe_path
from app.parsing.configuration import files_of
from app.parsing.scan import Variant
from app.projects import (
    MOST_AT_ONCE,
    files_in,
    folder,
    load,
    variant_of,
    variants_in,
    write,
)

_changing = threading.Lock()


def list_files(project_id: str) -> list[dict]:
    source = folder(project_id) / "source"
    return [
        {"path": path, "size": (source / path).stat().st_size, "sha256": _checksum(source / path)}
        for path in files_in(source)
    ]


def _checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _open(project_id: str) -> dict:
    project = load(project_id)
    if project["source"]["kind"] != "upload" or "of" in project:
        raise ToolError("Only a project that was uploaded can get new files.", 409)
    if project["status"] in ("uploading", "working"):
        raise ToolError("This project is being read just now.", 409)
    return project


def _staged(project_id: str, update: str) -> Path:
    place = folder(project_id) / "update"
    if update not in {p.name for p in place.glob("*")}:
        raise ToolError("Another refresh was started meanwhile. Refresh again.", 409)
    return place / update


def begin(project_id: str) -> dict:
    with _changing:
        _open(project_id)
        place = folder(project_id) / "update"
        clear(place)  # of one that was never completed
        update = secrets.token_hex(8)
        (place / update).mkdir(parents=True)
    return {"id": update}


def receive(project_id: str, update: str, files: list[tuple[str, BinaryIO]]) -> None:
    with _changing:
        staged = _staged(project_id, update)
        there = files_in(staged)
        store = Store(staged, len(there), sum((staged / p).stat().st_size for p in there))
        for name, source in files:
            store.add(name, source)


def apply(project_id: str, update: str, paths: list[str]) -> tuple[dict, int, list[str]]:
    """`paths` are all files that the folder has now.

    Returns the project, how many files are different, and the variants to read. If there are some,
    the project already says that it is being read.
    """
    with _changing:
        project, path = _open(project_id), folder(project_id)
        staged, source = _staged(project_id, update), path / "source"
        before, sent = set(files_in(source)), set(files_in(staged))
        after = {safe for p in paths if (safe := safe_path(p))} & (before | sent)
        if len(after) < len(set(paths)) or not sent <= after:
            raise ToolError("The folder changed while it was read. Refresh again.", 409)
        changed = {p for p in sent if p not in before or not _equal(staged / p, source / p)}
        gone = before - after
        if not changed and not gone:
            clear(staged.parent)
            return project, 0, []
        size = _check(after, changed, staged, source)
        # Until here nothing has changed, so a folder without a configuration costs nothing
        found = variants_in(sorted(after), project["source"].get("folder", ""))
        entries, wanted = _entries(project, found, before, after, changed)
        left = {v["id"] for v in project["variants"]} - {v["id"] for v in entries}
        if project["status"] == "ready":  # else it is not a version that somebody has seen
            versions.add(path, project)
            project["number"] = project.get("number", 1) + 1
        project |= {
            "changed": len(changed) + len(gone),
            "variants": entries, "files": len(after), "size": size, "error": "",
            "refreshed": datetime.now(UTC).isoformat(timespec="seconds"),
            # If the server stops from here on, it reads them when it starts again
            "status": "working" if wanted else "ready", "step": "Waiting" if wanted else "",
            "progress": 0.0 if wanted else 1.0,
        }  # fmt: skip
        write(path, project)
        try:
            _take_over(source, staged, gone, changed)
        except OSError:
            write(path, project | {
                "status": "failed", "step": "",
                "error": "The new files could not be stored. Refresh again.",
            })  # fmt: skip
            raise
        for variant in left:
            clear(path / "results" / variant)
        clear(staged.parent)
        versions.prune(project_id)
    return project, len(changed) + len(gone), wanted


def _equal(a: Path, b: Path) -> bool:
    return a.stat().st_size == b.stat().st_size and _checksum(a) == _checksum(b)


def _check(after: set[str], changed: set[str], staged: Path, source: Path) -> int:
    """The size of all files together, if they are not too many and fit next to each other."""
    settings = get_settings()
    if len(after) > settings.max_files:
        raise ToolError(f"There are more than {settings.max_files:,} files.", 413)
    size = sum(((staged if p in changed else source) / p).stat().st_size for p in after)
    if size > settings.max_unpacked_bytes:
        raise ToolError("The files are too large together.", 413)
    folders = {str(parent) for p in after for parent in Path(p).parents}
    if both := folders & after:
        raise ToolError(f"{min(both)} is a file and also a folder.")
    return size


def _entries(
    project: dict, found: list[Variant], before: set[str], after: set[str], changed: set[str]
) -> tuple[list[dict], list[str]]:  # fmt: skip
    """The variants as they are now, and those to read: not one whose files are the same."""
    known = {v["id"]: v for v in project["variants"]}
    old = [variant_of(v) for v in project["variants"]]
    # Each one knows the others: files in their folders do not belong to it
    same_places = [_place(v) for v in old] == [_place(v) for v in found]
    entries, again, new = [], [], []
    for variant in found:
        entry = known.get(variant.id)
        files = set(files_of(after, variant, found))
        if entry and same_places:
            was = set(files_of(before, variant_of(entry), old))
            if files == was and not files & changed:
                entries.append(entry)
                if project["status"] == "failed" and entry["status"] != "ready":
                    again.append(variant.id)
                continue
        entries.append(variant.as_dict() | {"status": "waiting", "error": ""})
        if entry and entry["status"] != "waiting":
            again.append(variant.id)
        elif not entry and not variant.overlay:
            new.append(variant.id)
    return entries, again + new[:MOST_AT_ONCE]


def _place(variant: Variant) -> tuple:
    return variant.id, variant.folder, variant.project, variant.overlay


def _take_over(source: Path, staged: Path, gone: set[str], changed: set[str]) -> None:
    for path in gone:
        (source / path).unlink()
        for parent in (source / path).parents:  # a file can now have the name of this folder
            if parent == source or any(parent.iterdir()):
                break
            parent.rmdir()
    for path in changed:
        target = source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        (staged / path).replace(target)
