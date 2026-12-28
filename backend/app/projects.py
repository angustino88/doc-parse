"""Projects on the disk, and the work that reads them in processes of its own.

    <data>/<id>/project.json    name, source, state and variants
    <data>/<id>/incoming/       archives that are not unpacked yet
    <data>/<id>/source/         the useful files
    <data>/<id>/update/         new versions of them that are not complete yet, see refresh.py
    <data>/<id>/results/<v>/    what was read, see output.py
    <data>/<id>/reviews.json    what people say about differences, see reviews.py
    <data>/<id>/draft/          changes of ARXML files that are not on the PC yet, see arxml/
    <data>/<id>/versions/<n>/   the same again, from before a refresh, see versions.py

Whose projects they are is in a database, see workspaces.py.

Only one side writes project.json at a time: the API until the work starts, then the work.
"""

import logging
import os
import re
import secrets
import shutil
import threading
from collections.abc import Iterable
from concurrent.futures import Future, ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

import orjson

from app import github
from app.config import get_settings, use_settings
from app.errors import ToolError
from app.intake import Store, clear, is_archive, safe_path, unpack
from app.output import FORMAT, read_json, save
from app.parsing.configuration import Reader
from app.parsing.scan import Variant, find_variants
from app.sample import sample_files

log = logging.getLogger(__name__)
_ID = re.compile(r"([0-9a-f]{16})(?:-([1-9][0-9]{0,8}))?")  # with the number of a version
MOST_AT_ONCE = 12  # variants that are read without being asked for


def root() -> Path:
    return get_settings().data_dir / "projects"


def folder(project_id: str) -> Path:
    found = _ID.fullmatch(project_id)
    path = root() / (found[1] if found else "")
    if found and found[2]:
        path = path / "versions" / found[2]
    if not found or not (path / "project.json").is_file():
        raise ToolError("This project is not there any more.", 404)
    return path


def load(project_id: str) -> dict:
    return read_json(folder(project_id) / "project.json")


def write(path: Path, project: dict) -> None:
    """In one step, so that nobody reads half of it."""
    temporary = path / f"project.{os.getpid()}.{threading.get_ident()}.tmp"
    temporary.write_bytes(orjson.dumps(project))
    temporary.replace(path / "project.json")


def everything(versions: bool = False, only: Iterable[str] | None = None) -> list[dict]:
    """All projects, or `only` some, the newest one first. If asked for, with the versions of each
    one behind it."""
    paths = (
        root().glob("*/project.json") if only is None
        else (root() / id / "project.json" for id in only)
    )  # fmt: skip
    found = sorted(_read(paths), key=lambda p: p["created"], reverse=True)
    if not versions:
        return found
    return [one for p in found for one in (p, *versions_of(root() / p["id"]))]


def versions_of(path: Path) -> list[dict]:
    """The last one first."""
    found = _read(p for p in path.glob("versions/*/project.json") if p.parent.name.isdecimal())
    return sorted(found, key=lambda v: v["number"], reverse=True)


def _read(paths: Iterable[Path]) -> list[dict]:
    found = []
    for path in paths:
        try:
            found.append(read_json(path))
        except OSError, orjson.JSONDecodeError:  # just deleted
            continue
    return found


def create(name: str, source: dict, status: str = "uploading") -> dict:
    project = {
        "id": secrets.token_hex(8),
        "name": " ".join(name.split())[:120] or "Project",
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": source, "status": status, "step": "", "progress": 0.0, "error": "",
        "files": 0, "size": 0, "received": 0, "variants": [],
    }  # fmt: skip
    path = root() / project["id"]
    (path / "source").mkdir(parents=True)
    (path / "incoming").mkdir()
    write(path, project)
    return project


def delete(project_id: str) -> None:
    path = folder(project_id)
    # The name first: from here on it is gone for everybody, also for work that still runs
    gone = root() / f".deleted-{project_id}"
    path.rename(gone)
    clear(gone)


_receiving = threading.Lock()


def receive(project_id: str, files: list[tuple[str, BinaryIO, int]]) -> dict:
    """Some of the files of an upload."""
    path = folder(project_id)
    with _receiving:
        project = load(project_id)
        if project["status"] != "uploading":
            raise ToolError("This upload is already complete.", 409)
        project["received"] += sum(size for _, _, size in files)
        if project["received"] > get_settings().max_upload_bytes:
            limit = get_settings().max_upload_bytes // 1_000_000
            raise ToolError(f"An upload can have at most {limit:,} MB.", 413)
        store = Store(path / "source", project["files"], project["size"])
        for name, source, _size in files:
            if is_archive(name):
                safe = safe_path(name)
                if not safe:
                    raise ToolError(f"“{name}” is not a name for a file.")
                number = sum(1 for _ in (path / "incoming").iterdir())
                target = path / "incoming" / f"{number:04}-{safe.rpartition('/')[2]}"
                with target.open("wb") as out:
                    shutil.copyfileobj(source, out, 1 << 20)
            else:
                store.add(name, source)
        project["files"], project["size"] = store.files, store.size
        write(path, project)
    return project


def _pool() -> ProcessPoolExecutor:
    settings = get_settings()
    return ProcessPoolExecutor(settings.workers, initializer=use_settings, initargs=(settings,))


class Work:
    """Runs in other processes, because reading needs a whole CPU core."""

    def __init__(self):
        self.pool = _pool()

    def start(self, project_id: str, variants: list[str] | None = None, token: str = "") -> dict:
        """The token is only in the memory, and never written to the disk."""
        path = folder(project_id)
        project = load(project_id)
        if project["status"] == "working":
            raise ToolError("This project is being read just now.", 409)
        project |= {"status": "working", "step": "Waiting", "progress": 0.0, "error": ""}
        write(path, project)
        self.submit(project_id, variants, token)
        return project

    def submit(self, project_id: str, variants: list[str] | None, token: str = "") -> None:
        try:
            future = self.pool.submit(run, project_id, variants, token)
        except RuntimeError:  # a process was killed, for example without memory
            self.pool = _pool()
            future = self.pool.submit(run, project_id, variants, token)
        future.add_done_callback(lambda done: _finished(project_id, done))

    def resume(self) -> None:
        """What was not complete when the server stopped, or was written by an older version."""
        for leftover in root().glob(".deleted-*"):
            clear(leftover)
        for project in everything(versions=True):
            old = [
                v for v in project["variants"]
                if v["status"] == "ready" and v.get("format") != FORMAT
            ]  # fmt: skip
            if old:
                for variant in old:
                    variant["status"] = "waiting"
                write(folder(project["id"]), project)
            if project["status"] == "working":
                self.submit(project["id"], None)

    def stop(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def _finished(project_id: str, done: Future) -> None:
    if done.cancelled() or not (error := done.exception()):
        return
    log.error("Project %s failed", project_id, exc_info=error)
    try:
        path = folder(project_id)
        _fail(path, "The server could not finish this. Its log says more.")
    except ToolError, OSError:
        pass  # deleted meanwhile


def _fail(path: Path, message: str) -> None:
    project = read_json(path / "project.json")
    write(path, project | {"status": "failed", "error": message, "step": ""})


# In the other process


class _Gone(Exception):
    """Somebody deleted the project."""


def run(project_id: str, wanted: list[str] | None, token: str) -> None:
    try:
        path = folder(project_id)
    except ToolError:
        return
    project = read_json(path / "project.json")

    def say(part: float, text: str) -> None:
        project["progress"], project["step"] = round(part, 3), text
        if not (path / "project.json").exists():
            raise _Gone
        write(path, project)

    try:
        _work(path, project, wanted, token, say)
    except ToolError as error:
        project |= {"status": "failed", "error": error.message, "step": ""}
        write(path, project)
    except _Gone:
        pass
    except OSError:
        if path.exists():
            raise


def _work(path: Path, project: dict, wanted: list[str] | None, token: str, say) -> None:
    source = path / "source"
    if not project["variants"]:
        _collect(path, project, token, say)
        say(0.15, "Looking for configurations")
        paths = files_in(source)
        project["files"] = len(paths)
        found = variants_in(paths, project["source"].get("folder", ""))
        project["variants"] = [v.as_dict() | {"status": "waiting", "error": ""} for v in found]
        # The variants for single boards are mostly the same again, so they are read when asked for
        wanted = [v.id for v in found if not v.overlay][:MOST_AT_ONCE]
    else:
        paths = files_in(source)
        if wanted is None:  # the server was started again meanwhile
            wanted = [
                v["id"] for v in project["variants"]
                if v["status"] != "ready" and not v["overlay"]
            ][:MOST_AT_ONCE]  # fmt: skip
    variants = [variant_of(v) for v in project["variants"]]
    for index, name in enumerate(wanted):
        entry = next((v for v in project["variants"] if v["id"] == name), None)
        if entry is None:
            continue
        entry |= {"status": "working", "error": ""}

        def progress(part: float, text: str, index=index, entry=entry) -> None:
            say(0.2 + 0.8 * (index + part) / len(wanted), f"{entry['name']}: {text}")

        temporary, final = path / "results" / f"{name}.tmp", path / "results" / name
        clear(temporary)
        try:
            result = Reader(source, paths, variant_of(entry), variants, progress).read()
            progress(0.95, "Writing the tables")
            entry["summary"] = save(result, source, temporary)
        except _Gone, OSError:
            raise
        except Exception as exc:  # the other variants can still be read
            log.exception("Variant %s of %s failed", name, project["id"])
            entry |= {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300]}
            continue
        clear(final)
        temporary.rename(final)
        entry |= {"status": "ready", "format": FORMAT}
    project |= {"status": "ready", "progress": 1.0, "step": ""}
    write(path, project)


def variants_in(paths: list[str], below: str = "") -> list[Variant]:
    found = find_variants(paths, below)
    # Before the first code is generated, there are only the ARXML files to make it from
    if found or any(path.lower().endswith(".arxml") for path in paths):
        return found
    place = f" below “{below}”" if below else ""
    raise ToolError(
        f"There is no generated configuration{place}. It needs a folder “gen” with one "
        "folder for each variant, or files such as CanIf_Cfg.h and CanIf_PBcfg.c."
    )


def variant_of(entry: dict) -> Variant:
    return Variant(**{k: entry[k] for k in Variant.__dataclass_fields__})


def _collect(path: Path, project: dict, token: str, say) -> None:
    """All files into the folder "source"."""
    store = Store(path / "source", project["files"], project["size"])
    kind = project["source"]["kind"]
    if kind == "example":
        for name, data in sample_files().items():
            target = path / "source" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return
    if kind == "github":
        clear(path / "source")
        (path / "source").mkdir()
        repository = github.repository(project["source"]["address"])
        say(0.02, f"Loading from {repository.service}")
        last = 0

        def loaded(size: int) -> None:
            nonlocal last
            if size - last > 5_000_000:
                last = size
                say(0.05, f"Loading from {repository.service}: {size // 1_000_000} MB")
            elif not (path / "project.json").exists():
                raise _Gone  # so that git does not go on

        store, ref, commit, below = github.load(
            repository, project["source"].get("ref", ""), project["source"].get("folder", ""),
            token, path / "incoming" / "git", path / "source", loaded,
        )  # fmt: skip
        project["source"] |= {"ref": ref, "commit": commit, "folder": below}
    else:
        for archive in sorted((path / "incoming").iterdir()):
            name = archive.name[5:]
            say(0.05, f"Unpacking {name}")
            unpack(
                archive, name, store, lambda p, name=name: say(0.05 + 0.09 * p, f"Unpacking {name}")
            )
            archive.unlink()
    project["files"], project["size"] = store.files, store.size


def files_in(source: Path) -> list[str]:
    return sorted(
        str(p.relative_to(source)) for p in source.rglob("*") if p.is_file() and not p.is_symlink()
    )
