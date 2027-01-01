import logging
import re
import tempfile
from collections.abc import Callable
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, SecretStr
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import (
    access,
    auth,
    browse,
    compare,
    diff,
    github,
    graph,
    projects,
    refresh,
    related,
    reviews,
    store,
    tls,
    versions,
    workspaces,
)  # fmt: skip
from app.access import CurrentUser, Db, may_edit
from app.config import get_settings
from app.errors import ToolError
from app.export import Selection, changes, excel, json_file, word
from app.output import FORMAT, Result

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

EXPORTS = {
    "xlsx": (excel.write, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "docx": (word.write, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "json": (json_file.write, "application/json"),
}

REPORTS = {"xlsx": changes.write_excel, "docx": changes.write_word}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.check_login()
    local = auth.LOCAL if settings.login == "none" else None
    if local:
        logging.warning("LOGIN=none: everybody who can reach this server can do everything in it.")
    tls.context()  # a company certificate that cannot be used is better noticed now than at a login
    store.prepare()
    projects.root().mkdir(parents=True, exist_ok=True)
    with closing(store.connect()) as db:
        if local:
            auth.add_local(db)
        workspaces.match_folders(db, local)
    app.state.work = projects.Work()
    app.state.work.resume()
    yield
    app.state.work.stop()


app = FastAPI(
    title="Doc Parse API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.add_middleware(access.LoginBeforeUpload)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=get_settings().allowed_hosts)
router = APIRouter()  # all of it needs a login, and the project of the address, see the end


@app.exception_handler(ToolError)
def tool_error(_request: Request, error: ToolError) -> JSONResponse:
    return JSONResponse({"detail": error.message}, error.status)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


class NewProject(BaseModel):
    name: str = Field(max_length=200)
    label: str = Field(default="", max_length=300)  # what was chosen: a folder or a file


class ModuleToken(BaseModel):
    """For a submodule that the other token cannot read."""

    address: str = Field(max_length=2000)
    token: SecretStr = Field(max_length=4000)


class Repository(BaseModel):
    address: str = Field(max_length=2000)
    ref: str = Field(default="", max_length=300)
    token: SecretStr = Field(default=SecretStr(""), max_length=4000)
    tokens: list[ModuleToken] = Field(default=[], max_length=100)

    def secrets(self) -> github.Tokens:
        others = ((t.address, t.token.get_secret_value().strip()) for t in self.tokens)
        return github.Tokens(self.token.get_secret_value().strip(), tuple(others))


class NewFromRepository(Repository):
    """What somebody has chosen from the answer to `look_into_repository`."""

    name: str = Field(default="", max_length=200)
    commit: str = Field(pattern=r"^([0-9a-f]{40}|[0-9a-f]{64})$")
    folders: list[Annotated[str, Field(max_length=1000)]] = Field(min_length=1, max_length=1000)
    # Submodules that cannot be read, and the person goes on without them
    missing: list[Annotated[str, Field(max_length=1000)]] = Field(default=[], max_length=10_000)


class Refreshed(BaseModel):
    paths: list[str] = Field(max_length=100_000)  # of all files that the folder has now


class Kept(BaseModel):
    kept: bool


class Moved(BaseModel):
    workspace: str = Field(max_length=100)


class Shared(BaseModel):
    shared: bool


class Review(BaseModel):
    kind: str = Field(max_length=200)  # the ID of a table, "files" or "settings"
    subject: str = Field(max_length=1000)
    print: str = Field(pattern="^[0-9a-f]{16}$")
    state: Literal["", "ok", "bad"] = ""
    comment: str = Field(default="", max_length=2000)


class Read(BaseModel):
    variants: list[str] = Field(max_length=100)


@router.get("/info")
def info() -> dict:
    settings = get_settings()
    return {"github_hosts": settings.github_hosts, "max_upload_bytes": settings.max_upload_bytes}


@router.get("/projects")
def list_projects(db: Db, user: CurrentUser, versions: bool = False, also: str = "") -> list[dict]:
    """Of all workspaces that the person takes part in. `also`: of this one too, if it is an
    administrator who asks."""
    there = [row["id"] for row in workspaces.Access(db, user).visible(also)]
    return workspaces.describe(db, user, projects.everything(versions, there))


def _seen(db: Db, user: CurrentUser, project: dict) -> dict:
    """With what the person can do."""
    found = workspaces.describe(db, user, [project])
    if not found:
        raise ToolError("This project is not there any more, or is not shared with you.", 404)
    return found[0]


@router.post("/projects")
def new_project(body: NewProject, db: Db, user: CurrentUser, workspace: str = "") -> dict:
    source = {"kind": "upload", "label": body.label}
    return _seen(db, user, workspaces.add_project(db, user, workspace, body.name, source))


@router.post("/repository")
def look_into_repository(body: Repository) -> dict:
    """Which configurations are in it, to choose from."""
    return github.look(body.address, body.ref, body.secrets())


@router.post("/projects/github")
def from_github(
    body: NewFromRepository, request: Request, db: Db, user: CurrentUser, workspace: str = ""
) -> dict:
    found = github.repository(body.address)
    # "github" is every repository, also in Bitbucket: the address says where it is
    source = {
        "kind": "github", "address": found.address, "ref": body.ref, "commit": body.commit,
        "folders": body.folders, "missing": body.missing,
    }  # fmt: skip
    project = workspaces.add_project(db, user, workspace, body.name.strip() or found.name, source)
    return _seen(db, user, request.app.state.work.start(project["id"], tokens=body.secrets()))


@router.post("/projects/example")
def example(request: Request, db: Db, user: CurrentUser, workspace: str = "") -> dict:
    source = {"kind": "example", "label": "Invented files"}
    project = workspaces.add_project(db, user, workspace, "Example", source)
    return _seen(db, user, request.app.state.work.start(project["id"]))


@router.get("/projects/{project_id}")
def get_project(project_id: str, db: Db, user: CurrentUser) -> dict:
    return _seen(db, user, projects.load(project_id))


@router.delete("/projects/{project_id}", status_code=204, dependencies=[may_edit])
def delete_project(project_id: str, db: Db) -> None:
    workspaces.delete_project(db, project_id)


@router.put("/projects/{project_id}/workspace")
def move_project(project_id: str, body: Moved, db: Db, user: CurrentUser) -> dict:
    workspaces.move_project(db, user, project_id, body.workspace)
    return _seen(db, user, projects.load(project_id))


@router.put("/projects/{project_id}/shared")
def share_project(project_id: str, body: Shared, db: Db, user: CurrentUser) -> dict:
    """With everybody who signs in, to view."""
    workspaces.share_project(db, user, project_id, body.shared)
    return _seen(db, user, projects.load(project_id))


@router.post("/projects/{project_id}/files", dependencies=[may_edit])
def add_files(project_id: str, files: list[UploadFile], db: Db, user: CurrentUser) -> dict:
    sent = [(f.filename or "", f.file, f.size or 0) for f in files]
    return _seen(db, user, projects.receive(project_id, sent))


@router.post("/projects/{project_id}/start", dependencies=[may_edit])
def start(project_id: str, request: Request, db: Db, user: CurrentUser) -> dict:
    if projects.load(project_id)["status"] != "uploading":
        raise ToolError("This project was already started.", 409)
    return _seen(db, user, request.app.state.work.start(project_id))


@router.get("/projects/{project_id}/source")
def get_source_files(project_id: str) -> list[dict]:
    return refresh.list_files(project_id)


@router.post("/projects/{project_id}/update", dependencies=[may_edit])
def begin_update(project_id: str) -> dict:
    return refresh.begin(project_id)


@router.post(
    "/projects/{project_id}/update/{update}/files", status_code=204, dependencies=[may_edit]
)
def add_update_files(project_id: str, update: str, files: list[UploadFile]) -> None:
    refresh.receive(project_id, update, [(f.filename or "", f.file) for f in files])


@router.post("/projects/{project_id}/update/{update}/apply", dependencies=[may_edit])
def apply_update(
    project_id: str, update: str, body: Refreshed, request: Request, db: Db, user: CurrentUser
) -> dict:
    project, changed, wanted = refresh.apply(project_id, update, body.paths)
    if wanted:
        request.app.state.work.submit(project_id, wanted)
    before = versions.before(project) if changed else None
    shown = _seen(db, user, project)
    return {"project": shown, "changed": changed, "read": wanted, "before": before}


@router.post("/projects/{project_id}/keep", dependencies=[may_edit])
def keep_version(project_id: str, body: Kept, db: Db, user: CurrentUser) -> dict:
    return _seen(db, user, versions.keep(project_id, body.kept))


@router.post("/projects/{project_id}/read")
def read_variants(project_id: str, body: Read, request: Request, db: Db, user: CurrentUser) -> dict:
    """Changes nothing that somebody has made, so who can only view the project can do it too."""
    known = {v["id"] for v in projects.load(project_id)["variants"]}
    if not body.variants or not set(body.variants) <= known:
        raise ToolError("This variant is not in the project.", 404)
    return _seen(db, user, request.app.state.work.start(project_id, body.variants))


# What was read


def result_of(project_id: str, variant: str) -> Result:
    folder = projects.folder(project_id)
    entry = next((v for v in projects.load(project_id)["variants"] if v["id"] == variant), None)
    path = folder / "results" / variant if entry else None
    # While a variant is read again, its last result does not fit to the source any more
    if path is None or entry["status"] != "ready" or not (path / "index.json").is_file():
        raise ToolError("This variant was not read yet.", 404)
    if entry.get("format") != FORMAT:  # it can have values that this version does not use
        raise ToolError(
            "This was read by an older version. Open the project to read it again.", 404
        )
    return Result(path)


Found = Annotated[Result, Depends(result_of)]
_VARIANT = "/projects/{project_id}/variants/{variant}"
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=1000)]


@router.get(_VARIANT)
def get_variant(result: Found) -> dict:
    return {k: v for k, v in result.index.items() if k != "source_files"}


@router.get(_VARIANT + "/table")
def get_table(
    result: Found,
    id: str,
    q: str = "",
    sort: int | None = None,  # a column, or -1 for the name
    down: bool = False,
    offset: Offset = 0,
    limit: Limit = 200,
) -> dict:
    rows = _chosen(result, id, q, sort, down)
    return {"total": len(rows), "rows": rows[offset : offset + limit]}


def _chosen(result: Result, id: str, q: str, sort: int | None, down: bool) -> list[dict]:
    if id not in result.numbers:
        raise ToolError("This table is not in the variant.", 404)
    rows = [{"p": position, **row} for position, row in enumerate(result.rows(id))]
    if words := q.lower().split():
        rows = [row for row in rows if _has(row, words)]
    if sort is not None:
        rows.sort(key=lambda row: _order(row, sort), reverse=down)
    return rows


@router.get(_VARIANT + "/table/export")
def export_table(
    project_id: str, result: Found, id: str, q: str = "", sort: int | None = None,
    down: bool = False,
) -> FileResponse:  # fmt: skip
    """The rows that the page shows, in the same order."""
    rows = _chosen(result, id, q, sort, down)
    table = result.index["tables"][result.numbers[id]]
    chosen = Selection(projects.load(project_id), result)
    return _document(
        lambda path: excel.write_rows(chosen, table, rows, path), "xlsx",
        f"{result.index['variant']['name']}_{table['symbol']}",
    )  # fmt: skip


def _row_there(result: Result, id: str, row: int) -> None:
    if id not in result.numbers or row >= len(result.rows(id)):
        raise ToolError("This row is not in the variant.", 404)


@router.get(_VARIANT + "/related")
def get_related(result: Found, id: str, row: Annotated[int, Query(ge=0)]) -> dict:
    _row_there(result, id, row)
    return related.related(result, id, row)


@router.get(_VARIANT + "/neighbours")
def get_neighbours(result: Found, id: str, row: Annotated[int, Query(ge=0)]) -> dict:
    """For the graph: what is connected with one object, and how."""
    _row_there(result, id, row)
    return graph.neighbours(result, id, row)


@router.get(_VARIANT + "/way")
def get_way(
    result: Found, id: str, row: Annotated[int, Query(ge=0)], to: str,
    to_row: Annotated[int, Query(ge=0)],
) -> dict:  # fmt: skip
    """How two objects are connected."""
    _row_there(result, id, row)
    _row_there(result, to, to_row)
    return graph.way(result, (id, row), (to, to_row))


@router.get(_VARIANT + "/modules/links")
def get_module_links(result: Found) -> list[dict]:
    return graph.modules(result)


@router.get(_VARIANT + "/places")
def get_places(
    project_id: str, result: Found, id: str, row: Annotated[int, Query(ge=0)]
) -> dict:  # fmt: skip
    _row_there(result, id, row)
    return related.places(result, projects.folder(project_id) / "source", id, row)


def _has(row: dict, words: list[str]) -> bool:
    text = [row["n"], row.get("m", ""), row.get("a", "")]
    for cell in row["c"]:
        if cell:
            text.append(cell["r"])
            value = cell.get("v")
            if isinstance(value, int) and not isinstance(value, bool):
                text += [str(value), hex(value)]
            elif isinstance(value, str):
                text.append(value)
    whole = "\n".join(text).lower()
    return all(word in whole for word in words)


def _order(row: dict, column: int) -> tuple:
    """Numbers before texts, and nothing at the end."""
    if column < 0:
        return (1, 0, row["n"].lower()) if row["n"] else (2, 0, "")
    cell = row["c"][column] if column < len(row["c"]) else None
    if cell is None:
        return 2, 0, ""
    value = cell.get("v")
    if isinstance(value, int | float):
        return 0, value, ""
    return 1, 0, str(value if isinstance(value, str) else cell["r"]).lower()


@router.get(_VARIANT + "/macros")
def get_macros(
    result: Found, module: str = "", q: str = "", kind: str = "", offset: Offset = 0,
    limit: Limit = 200,
) -> dict:  # fmt: skip
    words = q.lower().split()
    found = [
        m for m in result.macros
        if (not module or m["module"] == module) and (not kind or m["kind"] == kind)
        and all(w in f"{m['name']} {m['raw']} {m.get('comment', '')}".lower() for w in words)
    ]  # fmt: skip
    return {"total": len(found), "rows": found[offset : offset + limit]}


@router.get(_VARIANT + "/diagnostics")
def get_diagnostics(result: Found) -> list[dict]:
    return result.diagnostics


@router.get(_VARIANT + "/search")
def search(result: Found, q: Annotated[str, Query(min_length=2, max_length=200)]) -> dict:
    """Names of tables, rows and macros. Within one table, its filter also finds values."""
    words = q.lower().split()

    def fits(text: str) -> bool:
        text = text.lower()
        return all(word in text for word in words)

    tables = result.index["tables"]
    whole = q.strip().lower()

    def order(row: dict) -> tuple:
        """Objects first, and those whose name begins like the text."""
        name = row["name"].lower()
        return tables[result.numbers[row["table"]]]["module"] != "Overview", (
            0 if name == whole else 1 if name.startswith(whole) else 2
        )

    rows = [
        {"table": tables[number]["id"], "row": position, "name": name}
        for number, position, name in result.names
        if fits(name) and tables[number]["kind"] != "report"
    ]
    rows = [*_with_number(result, whole), *sorted(rows, key=order)]
    macros = [m for m in result.macros if fits(m["name"])]
    return {
        "tables": [t["id"] for t in tables if fits(t["symbol"])][:20],
        "rows": rows[:100],
        "rows_total": len(rows),
        "macros": macros[:30],
        "macros_total": len(macros),
    }


def _with_number(result: Result, text: str) -> list[dict]:
    """Objects with this number in their summary, such as the code of a DTC or a CAN ID."""
    try:
        wanted = int(text, 0)
    except ValueError:
        return []
    found = []
    for table in result.index["tables"]:
        columns = [i for i, c in enumerate(table["columns"]) if table["groups"] and c["group"] == 0]
        for position, row in enumerate(result.rows(table["id"]) if columns else ()):
            for i in columns:
                cell = row["c"][i]
                # "Number of events: 3" is not what somebody looks for
                if cell and cell.get("v") == wanted and cell["t"] == "int" and _names(table, i):
                    found.append({
                        "table": table["id"], "row": position, "name": row["n"],
                        "why": f"{table['columns'][i]['name']} {cell['r']}",
                    })  # fmt: skip
                    break
    return found


def _names(table: dict, column: int) -> bool:
    return bool(re.search(r"\bID$|code$", table["columns"][column]["name"]))


@router.get(_VARIANT + "/files")
def get_files(result: Found) -> list[dict]:
    return browse.files(result)


@router.get(_VARIANT + "/source")
def source_lines(
    result: Found, file: str, line: Annotated[int, Query(ge=1)] = 1,
    count: Annotated[int, Query(ge=0, le=2000)] = 0,
) -> dict:  # fmt: skip
    """So many lines from this one on, or without a count some lines around it."""
    first, length = (line, count) if count else (max(1, line - 12), 53)
    return browse.window(result, file, first, length)


@router.get(_VARIANT + "/find")
def find_text(
    result: Found, q: Annotated[str, Query(min_length=2, max_length=200)], file: str = ""
) -> dict:  # fmt: skip
    return browse.find(result, q, file)


def pair(project_id: str, a: str, b: str, other: str = "") -> tuple[Result, Result]:
    """Two variants. The second one can be of another project."""
    return result_of(project_id, a), result_of(other or project_id, b)


Pair = Annotated[tuple[Result, Result], Depends(pair)]


@router.get("/projects/{project_id}/compare")
def get_comparison(results: Pair) -> dict:
    return compare.summary(*results)


@router.get("/projects/{project_id}/compare/objects")
def get_differences(
    project_id: str, results: Pair, id: str, q: str = "",
    state: Literal["", *compare.STATES] = "", review: Literal["", "ok", "bad", "open"] = "",
    offset: Offset = 0, limit: Limit = 100, other: str = "",
) -> dict:  # fmt: skip
    """The objects of one kind that are not the same, with each value that is different."""
    if not any(t["id"] == id and t["groups"] for r in results for t in r.index["tables"]):
        raise ToolError("These objects are not in the variants.", 404)
    words = q.lower().split()
    found = [
        entry for entry in compare.differences(*results, id)[0]
        if state in ("", entry["state"]) and all(w in _searched(entry) for w in words)
    ]  # fmt: skip
    if review:
        known = reviews.by_print(_reviews(project_id, results, other))
        states = [known.get((id, entry["print"]), {}).get("state") or "open" for entry in found]
        found = [entry for entry, is_now in zip(found, states) if is_now == review]
    return {"total": len(found), "rows": found[offset : offset + limit]}


def _reviews(project_id: str, results: tuple[Result, Result], other: str) -> list[dict]:
    """They are kept with the later side."""
    return reviews.of_variant(other or project_id, results[1].index["variant"]["id"])


@router.get("/projects/{project_id}/compare/reviews")
def get_reviews(project_id: str, results: Pair, db: Db, user: CurrentUser, other: str = "") -> dict:
    found = _reviews(project_id, results, other)
    row = workspaces.need_project(db, user, other or project_id)
    may_edit = workspaces.Access(db, user).of_project(row) != "view"
    return {"reviews": found, "counts": reviews.counts(*results, found), "may_edit": may_edit}


@router.put("/projects/{project_id}/compare/reviews")
def save_reviews(
    project_id: str, results: Pair, body: Annotated[list[Review], Field(max_length=1000)],
    db: Db, user: CurrentUser, other: str = "",
) -> dict:  # fmt: skip
    """They belong to the later side, so that is the one to have the right for."""
    workspaces.need_project(db, user, other or project_id, "edit")
    variant = results[1].index["variant"]["id"]
    reviews.save(other or project_id, variant, [r.model_dump() | {"by": user.name} for r in body])
    return get_reviews(project_id, results, db, user, other)


@router.get("/projects/{project_id}/compare/files")
def get_changed_files(results: Pair) -> dict:
    return diff.files(*results)


@router.get("/projects/{project_id}/compare/file")
def get_changed_file(
    results: Pair, id: str, code: bool = False,  # only the code, without comments and spaces
    context: Annotated[int, Query(ge=0, le=1_000_000)] = 3, start: Offset = 0,
) -> dict:  # fmt: skip
    return diff.file(*results, id, code, context, start)


@router.get("/projects/{project_id}/compare/code")
def get_code_of_objects(
    results: Pair, id: str, row: Annotated[int, Query(ge=0)], to: Annotated[int, Query(ge=0)]
) -> list[dict]:  # fmt: skip
    """The code of one object of each variant, next to each other."""
    return diff.objects(*results, id, row, to)


def _searched(entry: dict) -> str:
    texts = (f"{c['symbol']}.{c['name']} {c['a']} {c['b']}" for c in entry["changes"])
    return "\n".join((entry["name"], entry.get("to", ""), *texts)).lower()


@router.get("/projects/{project_id}/compare/export/{kind}")
def export_comparison(
    project_id: str, results: Pair, kind: Literal["xlsx", "docx"], other: str = ""
) -> FileResponse:
    sides = [
        Selection(projects.load(id), result)
        for id, result in zip((project_id, other or project_id), results)
    ]
    found = changes.Changes(*sides, reviews.by_print(_reviews(project_id, results, other)))
    names = "_to_".join(f"{side.project['name']}_{side.variant}" for side in sides)
    return _document(lambda path: REPORTS[kind](found, path), kind, f"Changes_{names}")


@router.get(_VARIANT + "/export/{kind}")
def export(
    project_id: str,
    variant: str,
    result: Found,
    kind: Literal["xlsx", "docx", "json"],
    modules: Annotated[list[str] | None, Query()] = None,
) -> FileResponse:
    chosen = Selection(projects.load(project_id), result, set(modules or ()))
    name = f"{chosen.project['name']}_{chosen.variant}_cfg"
    return _document(lambda path: EXPORTS[kind][0](chosen, path), kind, name)


def _document(write: Callable[[Path], None], kind: str, name: str) -> FileResponse:
    """Written to a file of its own, which is gone as soon as it was sent."""
    with tempfile.NamedTemporaryFile(prefix="docparse-", suffix=f".{kind}", delete=False) as out:
        path = Path(out.name)
    try:
        write(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    name = re.sub(r"[^\w.-]+", "_", name)[:150]
    return FileResponse(
        path, media_type=EXPORTS[kind][1], filename=f"{name}.{kind}",
        background=BackgroundTask(path.unlink),
    )  # fmt: skip


# For every endpoint of these routers, so a new one cannot be public by accident
app.include_router(router, prefix="/api/v1", dependencies=access.SIGNED_IN)
app.include_router(access.router, prefix="/api/v1", dependencies=access.SIGNED_IN)
app.include_router(access.login_router, prefix="/api/v1", dependencies=[access.SAME_ORIGIN])
