"""The versions of a project from before each refresh.

    <data>/<id>/versions/<n>/    the same as a project: project.json, source/ and results/

So everything that can be done with a project, such as comparing it, can be done with a version too.
Its ID is <id>-<n>. A file that did not change is the same file on the disk, not a copy. That is
safe because no file in source/ or results/ is ever written again: another one takes its place.
"""

import logging
import os
import shutil
from pathlib import Path

from app.config import get_settings
from app.errors import ToolError
from app.intake import clear
from app.projects import delete, files_in, folder, load, versions_of, write

log = logging.getLogger(__name__)


def add(path: Path, project: dict) -> None:
    """Keeps the project as it is now. The files must not have changed yet."""
    if not get_settings().keep_versions:
        return
    number = project.get("number", 1)
    place = path / "versions"
    temporary, final = place / f"{number}.tmp", place / str(number)
    ready = [v["id"] for v in project["variants"] if v["status"] == "ready"]
    try:
        clear(temporary)
        for part in ("source", *(f"results/{id}" for id in ready)):
            _link(path / part, temporary / part)
        write(temporary, project | {
            "id": f"{project['id']}-{number}", "of": project["id"], "number": number,
            "name": f"{project['name']} (version {number})", "kept": False,
        })  # fmt: skip
        clear(final)  # if the server stopped in the middle of the last refresh
        temporary.rename(final)
    except OSError as error:
        clear(temporary)
        log.exception("Version %s of %s could not be kept", number, project["id"])
        raise ToolError(
            "There is no room to keep the version before, so nothing was changed. Delete projects "
            "that nobody needs, or set KEEP_VERSIONS=0.", 507,
        ) from error  # fmt: skip


def _link(source: Path, target: Path) -> None:
    target.mkdir(parents=True)
    made = {target}
    for name in files_in(source):
        new = target / name
        if new.parent not in made:
            new.parent.mkdir(parents=True, exist_ok=True)
            made.add(new.parent)
        try:
            os.link(source / name, new)
        except OSError:  # some disks cannot do this
            shutil.copy2(source / name, new)


def before(project: dict) -> str | None:
    """The ID of the last version, if it is there."""
    found = versions_of(folder(project["id"]))
    last = project.get("number", 1) - 1
    return next((v["id"] for v in found if v["number"] == last), None)


def prune(project_id: str) -> None:
    """The oldest ones go. Those that somebody wants to keep stay, and do not count."""
    others = [v for v in versions_of(folder(project_id)) if not v["kept"]]
    for version in others[get_settings().keep_versions :]:
        delete(version["id"])


def keep(version_id: str, kept: bool) -> dict:
    version = load(version_id)
    if "of" not in version:
        raise ToolError("This is not an earlier version.", 409)
    if version["status"] == "working":
        raise ToolError("This version is being read just now.", 409)
    version["kept"] = kept
    write(folder(version_id), version)
    return version
