"""What was changed here and is not on the PC yet.

    <data>/<id>/draft/draft.json    which files are different, and the steps to take back
    <data>/<id>/draft/files/<sum>   each content once, by its checksum, compressed

The folder source/ always has the files as they are on the PC, so that a refresh can compare them.
The draft lies on top of it. When a refresh brings a file that is the same as the one here, it is
on the PC now, and leaves the draft. If it is another one, somebody changed it in both places, and
a person has to choose.
"""

import hashlib
import logging
import secrets
import threading
import zlib
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import orjson

from app.arxml.document import Document, NotReadable
from app.config import get_settings
from app.errors import ToolError
from app.output import read_json
from app.projects import folder, load

log = logging.getLogger(__name__)
MOST_STEPS = 30  # to take back
MOST_BYTES = 50_000_000  # of a file that can be changed here
_KEPT_BYTES = 80_000_000  # of the files that stay in the memory
_writing = threading.Lock()

_sums: dict[tuple, str] = {}  # of files in source/, which are never written again
_documents: OrderedDict[str, Document | str] = OrderedDict()  # or why it cannot be read
_keeping = threading.Lock()


def _sum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sum_of(path: Path) -> str:
    there = path.stat()
    key = (str(path), there.st_ino, there.st_mtime_ns, there.st_size)
    if key not in _sums:
        if len(_sums) > 20_000:
            _sums.clear()
        with path.open("rb") as file:
            _sums[key] = hashlib.file_digest(file, "sha256").hexdigest()
    return _sums[key]


def _document(sum: str, read: Callable[[], bytes]) -> Document | str:
    with _keeping:
        if found := _documents.get(sum):
            _documents.move_to_end(sum)
            return found
    data = read()
    if _sum(data) != sum:  # a refresh put another one in its place just now
        raise ToolError("The files changed just now. Try it again.", 409)
    try:
        if len(data) > MOST_BYTES:
            raise NotReadable(f"It has more than {MOST_BYTES // 1_000_000} MB.")
        found = Document(data)
    except NotReadable as error:
        found = str(error)
    with _keeping:
        _documents[sum] = found
        while len(_documents) > 1 and _kept() > _KEPT_BYTES:
            _documents.popitem(last=False)
    return found


def _kept() -> int:
    return sum(len(d.data) for d in _documents.values() if isinstance(d, Document))


class Draft:
    """The ARXML files of a project, with what was changed here."""

    def __init__(self, project_id: str):
        self.project = load(project_id)
        if self.project["status"] == "uploading":
            raise ToolError("This upload is not complete.", 409)
        self.path = folder(project_id)
        self.place = self.path / "draft"
        self.source = {
            str(p.relative_to(self.path / "source")): _sum_of(p)
            for p in sorted((self.path / "source").rglob("*"))
            if p.suffix.lower() == ".arxml" and p.is_file() and not p.is_symlink()
        }
        # base: what the PC had when the change began. saved: what was written to the PC since then
        self.files: dict[str, dict] = {}
        self.steps: list[dict] = []
        if (self.place / "draft.json").is_file():
            stored = read_json(self.place / "draft.json")
            self.files, self.steps = stored["files"], stored["steps"]
        self._match()

    def _match(self) -> None:
        """Forgets what is on the PC now."""
        done = set()
        for path, entry in list(self.files.items()):
            there = self.source.get(path)
            if self._is_there(path, entry):
                del self.files[path]
                done.add(path)
            elif there and there in entry["saved"]:
                entry["base"] = there  # an earlier state was saved, and more was changed since
        if done:
            # To take back a step with only some of its files would leave names that nobody knows
            last = max(
                (i for i, s in enumerate(self.steps) if done & s["before"].keys()), default=-1
            )
            self.steps = self.steps[last + 1 :]

    def _is_there(self, path: str, entry: dict) -> bool:
        """Whether the PC has it. If a change was saved and then taken back here, source/ is as
        before, but the PC is not."""
        now, saved = entry["now"], entry["saved"]
        refreshed = entry["base"] != now
        return self.source.get(path) == now and (refreshed or not saved or saved[-1] == now)

    @property
    def paths(self) -> list[str]:
        return sorted(self.source.keys() | self.files.keys())

    def state(self, path: str) -> str:
        entry = self.files.get(path)
        if entry is None:
            return "same"
        if self.source.get(path) != entry["base"]:
            return "conflict"
        return "changed" if entry["base"] else "new"

    def sum(self, path: str) -> str:
        entry = self.files.get(path)
        found = entry["now"] if entry else self.source.get(path)
        if not found:
            raise ToolError("This file is not in the project any more.", 404)
        return found

    @property
    def print(self) -> str:
        """Another one as soon as any file is."""
        return _sum("\n".join(f"{p} {self.sum(p)}" for p in self.paths).encode())[:16]

    def read(self, path: str) -> bytes:
        return self._read(path, self.sum(path))

    def _read(self, path: str, sum: str) -> bytes:
        if self.source.get(path) == sum:
            return (self.path / "source" / path).read_bytes()
        try:
            return zlib.decompress((self.place / "files" / sum).read_bytes())
        except FileNotFoundError:
            raise ToolError("The files changed just now. Try it again.", 409) from None

    def find(self, path: str) -> Document | str:
        """The file with its containers, or why it cannot be read."""
        return _document(self.sum(path), lambda: self.read(path))

    def before(self, path: str) -> Document | None:
        """As it is on the PC."""
        sum = self.source.get(path)
        found = sum and _document(sum, lambda: self._read(path, sum))
        return found if isinstance(found, Document) else None

    def documents(self, scope: str = "") -> dict[str, Document]:
        """All that can be read, or only those in one folder, or one file."""
        found = {p: self.find(p) for p in self.paths if within(p, scope)}
        return {p: d for p, d in found.items() if isinstance(d, Document)}

    # What changes it. Each needs `changing` around it

    def write(self, new: dict[str, bytes], text: str, by: str) -> None:
        """One step."""
        before = {}
        for path, data in new.items():
            sum = _sum(data)
            if path in self.paths and self.sum(path) == sum:
                continue
            before[path] = self.files.get(path)
            self._keep(sum, data)
            old = self.files.get(path) or {"base": self.source.get(path), "saved": []}
            self.files[path] = {**old, "now": sum}
            if self._is_there(path, self.files[path]):  # it is as before again
                del self.files[path]
        if before:
            self.steps.append({
                "id": secrets.token_hex(6), "text": text, "by": by, "before": before,
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
            })  # fmt: skip
            self.steps = self.steps[-MOST_STEPS:]
        self._save()

    def undo(self, step: str) -> None:
        if not self.steps or self.steps[-1]["id"] != step:
            raise ToolError("There is a newer change. Take that one back first.", 409)
        for path, entry in self.steps.pop()["before"].items():
            saved = self.files.get(path, {}).get("saved", [])
            if entry is None:
                self.files.pop(path, None)
                if saved and self.source.get(path):
                    # It was written to the PC with the change, so it has to be written again
                    self._keep(self.source[path], self._read(path, self.source[path]))
                    self.files[path] = {
                        "base": self.source[path], "now": self.source[path], "saved": saved,
                    }  # fmt: skip
            else:
                self.files[path] = {**entry, "saved": saved or entry["saved"]}
        self._save()

    def discard(self, path: str = "") -> None:
        """All files, or one, are again as on the PC."""
        for one in [path] if path else list(self.files):
            self.files.pop(one, None)
        self.steps = []
        self._save()

    def keep(self, path: str) -> None:
        """After a conflict: the file here counts, and not the one of the PC."""
        if self.state(path) != "conflict":
            raise ToolError("This file has no conflict.", 409)
        self.files[path] |= {"base": self.source.get(path), "saved": []}
        self._save()

    def saved(self, files: dict[str, str]) -> None:
        """They were written to the folder on the PC."""
        for path, sum in files.items():
            entry = self.files.get(path)
            if entry and entry["now"] == sum and sum not in entry["saved"]:
                entry["saved"] = [*entry["saved"], sum][-20:]
        self._save()

    def _keep(self, sum: str, data: bytes) -> None:
        target = self.place / "files" / sum
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".tmp")
            temporary.write_bytes(zlib.compress(data, 1))
            temporary.replace(target)

    def _save(self) -> None:
        self.place.mkdir(exist_ok=True)
        temporary = self.place / "draft.tmp"
        temporary.write_bytes(orjson.dumps({"files": self.files, "steps": self.steps}))
        temporary.replace(self.place / "draft.json")
        used = {e["now"] for e in self.files.values()}
        used |= {e["now"] for s in self.steps for e in s["before"].values() if e}
        for file in (self.place / "files").glob("*"):
            if file.name not in used:
                file.unlink(missing_ok=True)


class changing:
    """The draft, while nobody else can change it."""

    def __init__(self, project_id: str):
        self.id = project_id

    def __enter__(self) -> Draft:
        _writing.acquire()
        try:
            draft = Draft(self.id)
            if "of" in draft.project:
                raise ToolError("This is an earlier version. Only the current one can change.", 409)
            return draft
        except BaseException:
            _writing.release()
            raise

    def __exit__(self, *_all) -> None:
        _writing.release()


def within(path: str, scope: str) -> bool:
    return not scope or path == scope or path.startswith(f"{scope}/")


def check_size(data: bytes) -> None:
    if len(data) > min(MOST_BYTES, get_settings().max_file_bytes):
        raise ToolError("This file is too large.", 413)
