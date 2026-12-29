"""What the page asks for. The rules are in the other files of this folder."""

import io
import re
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from app.access import CurrentUser, may_edit
from app.arxml import faults, forms, ids, lists, network, rows, sheet, standard, workbook
from app.arxml.document import MODULE, Container, Document
from app.arxml.draft import Draft, changing, check_size
from app.arxml.edits import Edit
from app.errors import ToolError

router = APIRouter(prefix="/projects/{project_id}/arxml", tags=["arxml"])
MOST_SHOWN = 500  # changes in one answer
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=1000)]
Text = Annotated[str, Field(max_length=100_000)]
Name = Annotated[str, Field(max_length=300)]
Address = Annotated[str, Field(max_length=2000)]


class Target(BaseModel):
    file: Address
    print: str = Field(pattern="^[0-9a-f]{16}$")  # of the file, as the page has it
    number: int = Field(ge=0)


class Change(BaseModel):
    action: Literal["set", "rename", "copy", "delete", "new"]
    targets: list[Target] = Field(min_length=1, max_length=5000)
    scope: Address = ""
    dry: bool = False  # only says what would happen
    name: Name = ""  # for rename, copy and new
    kind: Name = ""  # for new
    values: dict[Name, list[Text]] = {}  # for set and new
    references: bool = False  # for delete: the references to it go too


class Step(BaseModel):
    step: str = Field(max_length=40)


class OnePath(BaseModel):
    path: Address


class Saved(BaseModel):
    files: dict[Address, Annotated[str, Field(pattern="^[0-9a-f]{64}$")]]


@router.get("")
def overview(project_id: str, scope: str = "") -> dict:
    draft = Draft(project_id)
    files = []
    for path in draft.paths:
        found, state = draft.find(path), draft.state(path)
        entry = draft.files.get(path, {})
        files.append({
            "path": path, "state": state, "sum": draft.sum(path),
            "problem": found if isinstance(found, str) else "",
            "configuration": isinstance(found, Document) and bool(found.containers),
            # What may be on the PC, so that nothing else is overwritten
            "expected": [s for s in (entry.get("base"), *entry.get("saved", ())) if s],
            "saved": bool(entry) and entry["now"] in entry["saved"][-1:],
        })  # fmt: skip
    steps = [{k: s[k] for k in ("id", "text", "by", "at")} for s in draft.steps]
    documents = draft.documents(scope)
    return {
        "files": files, "steps": steps[::-1], "print": draft.print,
        "kinds": rows.kinds(documents.values()), "old": "of" in draft.project,
        "twice": ids.twice(documents),
    }  # fmt: skip


@router.get("/rows")
def get_rows(
    project_id: str, kind: str, scope: str = "", q: str = "", under: str = "",
    changed: bool = False, offset: Offset = 0, limit: Limit = 200,
) -> dict:  # fmt: skip
    draft = Draft(project_id)
    found, columns = rows.table(draft.documents(scope), kind)
    chosen = rows.filtered(found, q, under=under)
    if changed:
        there = [rows.row(draft, *entry) for entry in chosen if draft.state(entry[0]) != "same"]
        there = [row for row in there if row["state"]]
        total, page = len(there), there[offset : offset + limit]
    else:
        total = len(chosen)
        page = [rows.row(draft, *entry) for entry in chosen[offset : offset + limit]]
    return {"total": total, "all": len(found), "columns": columns, "rows": page}


def _container(edit: Edit, target: Target) -> tuple[str, Container]:
    return target.file, edit.container(target.file, target.print, target.number)


@router.get("/container")
def get_container(project_id: str, path: str, file: str = "", scope: str = "") -> dict:
    """One container with all around it. It can have parts in several files."""
    draft = Draft(project_id)
    edit = Edit(draft, scope)
    found = [(f, c) for f, c in edit.at(path) if not file or f == file]
    if not found:
        raise ToolError("This container is not in these files.", 404)
    place, container = found[0]
    inside: dict[str, int] = {}
    for child in container.children:
        inside[child.kind] = inside.get(child.kind, 0) + 1
    uses = edit.uses(container)
    return {
        **rows.row(draft, place, container),
        "columns": rows.table(edit.documents, container.kind)[1],
        "parent": container.parent.path if container.parent else "",
        "parent_kind": container.parent.kind if container.parent else "",
        "children": [{"kind": k, "count": n} for k, n in inside.items()],
        "possible": standard.possible(edit.documents.values(), edit.patterns, container),
        "others": [f for f, _c in edit.at(path) if f != place],
        "uses": [_user(edit, *use) for use in uses[:200]], "uses_total": len(uses),
    }  # fmt: skip


def _user(edit: Edit, file: str, span: tuple[int, int]) -> dict:
    """Who refers to something."""
    around = list(edit.around(edit.documents[file], span[0]))
    inner = around[-1] if around else None
    value = edit.value_at(file, span[0])
    return {
        "file": file, "path": inner.path if inner else "", "kind": inner.kind if inner else "",
        "column": value.column if value else "",
    }  # fmt: skip


@router.get("/targets")
def get_targets(
    project_id: str, kind: str, column: str, scope: str = "", q: str = ""
) -> list[str]:  # fmt: skip
    """What a reference can go to: containers of the kinds that the others of this column name,
    and that AUTOSAR has for it."""
    draft = Draft(project_id)
    documents = draft.documents(scope)
    by_path = {path: c[0] for d in documents.values() for path, c in d.by_path.items()}
    texts = {v.text for _f, c in rows.of_kind(documents, kind) for v in c.of(column)}
    wanted = {by_path[t].kind for t in texts if t in by_path}
    more = standard.attributes(documents.values(), kind)
    last = {name for a in more if a.column == column for name in a.targets}
    words = q.lower().split()
    found = [
        path for path, c in by_path.items()
        if (c.kind in wanted or c.last in last) and c.tag != MODULE
        and all(w in path.lower() for w in words)
    ]  # fmt: skip
    return found[:50]


@router.post("", dependencies=[may_edit])
def change(project_id: str, body: Change, user: CurrentUser) -> dict:
    with changing(project_id) as draft:
        edit = Edit(draft, body.scope)
        targets = [_container(edit, t) for t in body.targets]
        file, first = targets[0]
        if body.action in ("rename", "copy", "new") and len(targets) != 1:
            raise ToolError("This can be done only with one container at a time.")
        if body.action == "set":
            for place, container in targets:
                edit.set(place, container, body.values)
            what = ", ".join(body.values)
            text = f"{what} of {_names(targets)}"
        elif body.action == "rename":
            edit.rename(first, body.name)
            text = f"{first.name} is now {body.name}"
        elif body.action == "copy":
            edit.copy(file, first, body.name)
            text = f"{body.name}, a copy of {first.name}"
        elif body.action == "new":
            edit.new(file, first, body.kind, body.name, body.values)
            text = f"New: {body.name}"
        else:
            for place, container in targets:
                edit.remove(place, container, body.references)
            text = f"Deleted: {_names(targets)}"
        return _finish(draft, edit, text, user.name, body.dry)


def _names(targets: list[tuple[str, Container]]) -> str:
    return targets[0][1].name if len(targets) == 1 else f"{len(targets)} containers"


def _finish(draft: Draft, edit: Edit, text: str, by: str, dry: bool, more: dict | None = None):
    """Says what changes, and writes it if it is not only a question."""
    new, changes, after = rows.preview(edit)
    twice = ids.say(ids.twice(after), ids.twice(edit.documents)) if new else []
    if not dry and new:
        draft.write(new, text[:300], by)
    return {
        "changes": changes[:MOST_SHOWN], "total": len(changes), "files": sorted(new),
        "notes": list(dict.fromkeys([*twice, *edit.notes]))[:200], "print": draft.print,
        "done": not dry,
    } | (more or {})  # fmt: skip


@router.get("/changes")
def get_changes(project_id: str) -> dict:
    found = rows.differences(Draft(project_id))
    return {"changes": found[:MOST_SHOWN], "total": len(found)}


@router.post("/undo", dependencies=[may_edit], status_code=204)
def undo(project_id: str, body: Step) -> None:
    with changing(project_id) as draft:
        draft.undo(body.step)


@router.post("/discard", dependencies=[may_edit], status_code=204)
def discard(project_id: str, body: OnePath) -> None:
    with changing(project_id) as draft:
        draft.discard(body.path)


@router.post("/keep", dependencies=[may_edit], status_code=204)
def keep(project_id: str, body: OnePath) -> None:
    with changing(project_id) as draft:
        draft.keep(body.path)


# To the PC


@router.get("/file")
def get_file(project_id: str, path: str) -> Response:
    draft = Draft(project_id)
    if path not in draft.paths:
        raise ToolError("This file is not in the project any more.", 404)
    # Never shown as a page: it is what somebody uploaded
    headers = {"Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff"}
    return Response(draft.read(path), media_type="application/octet-stream", headers=headers)


@router.get("/download")
def download(project_id: str, every: bool = False) -> Response:
    """The files that were changed here, or all, in their folders."""
    draft = Draft(project_id)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in draft.paths if every else sorted(draft.files):
            archive.writestr(path, draft.read(path))
    name = _safe(f"{draft.project['name']}_arxml")
    headers = {"Content-Disposition": f'attachment; filename="{name}.zip"'}
    return Response(out.getvalue(), media_type="application/zip", headers=headers)


@router.post("/saved", dependencies=[may_edit], status_code=204)
def saved(project_id: str, body: Saved) -> None:
    with changing(project_id) as draft:
        draft.saved(body.files)


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:150]


# Excel, CSV and networks


@router.get("/sheet")
def get_sheet(
    project_id: str, kind: str, format: Literal["xlsx", "csv"] = "xlsx", scope: str = "",
    module: bool = False, all: bool = False,
) -> FileResponse:  # fmt: skip
    """One kind of container, or with `module` all kinds of its module that have values. With
    `all`, there is a column for each attribute of AUTOSAR, also if nothing has it yet."""
    draft = Draft(project_id)
    known = rows.kinds(draft.documents(scope).values())
    chosen = [k["kind"] for k in known if k["kind"] == kind]
    if module:
        chosen = [
            k["kind"] for k in known if k["module"] == kind.partition("/")[0] and k["values"]
        ]  # fmt: skip
    if not chosen:
        raise ToolError("There are no such containers in these files.", 404)
    name = kind.partition("/")[0] if module else kind.rpartition("/")[2]
    if format == "xlsx":
        return _table(
            draft, f"{name}.xlsx", lambda p: sheet.write_excel(draft, scope, chosen, p, all)
        )
    return _table(draft, f"{name}.csv", lambda p: sheet.write_csv(draft, scope, chosen[0], p, all))


def _table(draft: Draft, name: str, write: Callable[[Path], None]) -> FileResponse:
    with tempfile.NamedTemporaryFile(prefix="docparse-", delete=False) as out:
        path = Path(out.name)
    try:
        write(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(
        path, media_type="application/octet-stream", background=BackgroundTask(path.unlink),
        filename=_safe(f"{draft.project['name']}_{name}"),
    )  # fmt: skip


def _same(draft: Draft, print: str) -> None:
    """What is written is what the page has shown."""
    if print and print != draft.print:
        raise ToolError("The files changed meanwhile. Look at the changes again.", 409)


FormText = Annotated[str, Form(max_length=2000)]


@router.post("/sheet", dependencies=[may_edit])
def take_sheet(
    project_id: str, file: UploadFile, user: CurrentUser, kind: FormText = "", scope: FormText = "",
    remove: Annotated[bool, Form()] = False, apply: Annotated[bool, Form()] = False,
    print: FormText = "",
) -> dict:  # fmt: skip
    data = file.file.read()
    check_size(data)
    about, sheets = sheet.read(file.filename or "", data, kind)
    with changing(project_id) as draft:
        _same(draft, print)
        edit = Edit(draft, about.get("scope", scope))
        errors = sheet.take(edit, about, sheets, remove)
        name = f"From {(file.filename or 'a file')[-80:]}"
        return _finish(draft, edit, name, user.name, bool(errors) or not apply, {"errors": errors})


@router.post("/network", dependencies=[may_edit])
def take_network(
    project_id: str, file: UploadFile, user: CurrentUser, scope: FormText = "", node: FormText = "",
    controller: FormText = "", like_rx: FormText = "", like_tx: FormText = "",
    order: Annotated[Literal["", "msb", "lsb"], Form()] = "",
    apply: Annotated[bool, Form()] = False, print: FormText = "",
) -> dict:  # fmt: skip
    """Without a node, it only says what there is to choose from."""
    data = file.file.read()
    check_size(data)
    database = network.read(file.filename or "", data)
    with changing(project_id) as draft:
        _same(draft, print)
        edit = Edit(draft, scope)
        found = network.Import(edit, database, order)
        if node:
            found.run(node, controller, {"rx": like_rx, "tx": like_tx})
        more = {
            "errors": found.errors,
            "messages": found.messages,
            "options": found.options(controller),
        }
        name = f"From {(file.filename or 'a file')[-80:]}, {node}"
        dry = bool(found.errors) or not apply or not node
        return _finish(draft, edit, name, user.name, dry, more)


# Lists with a row for each event, NVRAM block, DID or routine

Kind = Literal["faults", "blocks", "dids", "routines"]
What = Kind | Literal["project"]


@router.get("/lists/{what}")
def get_list(project_id: str, what: What, scope: str = "") -> dict:
    """What there is, and which columns the list can have."""
    return workbook.about(Edit(Draft(project_id), scope), what)


@router.get("/lists/{what}/form")
def get_form(project_id: str, what: What, scope: str = "") -> FileResponse:
    """An Excel file to fill in, with plain words and what a project decides about."""
    draft = Draft(project_id)
    return _table(draft, f"{what}.xlsx", lambda path: workbook.write(draft, scope, path, what))


@router.get("/lists/{what}/sheet")
def get_list_sheet(
    project_id: str, what: Kind, scope: str = "", all: bool = False
) -> FileResponse:  # fmt: skip
    """The same with the names of AUTOSAR, and with all attributes."""
    draft = Draft(project_id)

    def write(path: Path) -> None:
        if what == faults.KIND:
            faults.write(draft, scope, path, all)
        else:
            lists.write(draft, scope, path, what, all)

    return _table(draft, f"{what}_attributes.xlsx", write)


@router.post("/lists/{what}", dependencies=[may_edit])
def take_list(
    project_id: str, what: What, file: UploadFile, user: CurrentUser, scope: FormText = "",
    apply: Annotated[bool, Form()] = False, print: FormText = "",
) -> dict:  # fmt: skip
    data = file.file.read()
    check_size(data)
    about, sheets = sheet.read(file.filename or "", data, what, "", forms.titles)
    with changing(project_id) as draft:
        _same(draft, print)
        edit = Edit(draft, about.get("scope", scope))
        found, errors = workbook.take(edit, about, sheets, what)
        name = f"From {(file.filename or 'a file')[-80:]}"
        more = {"errors": errors[:50], "rows": found}
        return _finish(draft, edit, name, user.name, bool(errors) or not apply, more)
