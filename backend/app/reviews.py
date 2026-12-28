"""What people say about the differences: OK or not, and a comment.

    <data>/<id>/reviews.json    of the project that is the later side of a comparison

A review belongs to the difference itself, not to a pair of versions. So it is still there after a
refresh, and in a comparison with another version, as long as the object, file or setting has the
same difference. If it has another one, the old review stays too, so that the page can show what
somebody said before.
"""

import threading
from datetime import UTC, datetime
from pathlib import Path

import orjson

from app import compare
from app.errors import ToolError
from app.output import Result, read_json
from app.projects import folder, load

FILES, SETTINGS = "files", "settings"  # the other kinds are the IDs of tables
MOST = 100_000
_writing = threading.Lock()


def _place(project_id: str) -> Path:
    """All versions of a project have one list."""
    return folder(load(project_id).get("of", project_id)) / "reviews.json"


def _load(path: Path) -> list[dict]:
    return read_json(path) if path.is_file() else []


def of_variant(project_id: str, variant: str) -> list[dict]:
    return [r for r in _load(_place(project_id)) if r["variant"] == variant]


def save(project_id: str, variant: str, new: list[dict]) -> None:
    """Each one takes the place of the one before. Without a state and a comment, it is deleted."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with _writing:
        path = _place(project_id)
        found = {_key(r): r for r in _load(path)}
        for review in new:
            review = review | {"variant": variant, "comment": review["comment"].strip(), "at": now}
            found.pop(_key(review), None)
            if review["state"] or review["comment"]:
                found[_key(review)] = review
        if len(found) > MOST:
            raise ToolError(f"A project can have at most {MOST:,} reviews.", 413)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(orjson.dumps(list(found.values())))
        temporary.replace(path)


def _key(review: dict) -> tuple[str, str, str]:
    return review["variant"], review["kind"], review["print"]


def by_print(reviews: list[dict]) -> dict[tuple[str, str], dict]:
    return {(r["kind"], r["print"]): r for r in reviews}


def counts(one: Result, two: Result, reviews: list[dict]) -> dict[str, dict[str, int]]:
    """For each kind of object, how many of its differences are OK, and how many are not."""
    known, found = by_print(reviews), {}
    for id in {r["kind"] for r in reviews} - {FILES, SETTINGS}:
        states = [
            known.get((id, entry["print"]), {}).get("state")
            for entry in compare.differences(one, two, id)[0]
        ]  # fmt: skip
        found[id] = {state: states.count(state) for state in ("ok", "bad")}
    return found
