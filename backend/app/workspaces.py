"""Workspaces: who can do what with the projects in them, and sharing.

| Role  | Can                                                                          |
|-------|------------------------------------------------------------------------------|
| view  | Open, compare and download everything in the workspace                       |
| edit  | Also upload, refresh, review, move and delete projects                       |
| owner | Also rename, share and delete the workspace, share a project with everyone   |

People get in when the owner adds them, when they open a link that the owner has switched on, or
when they ask for it and the owner agrees. Administrators, named in ADMINS, can do in every
workspace what its owner can do. Without a login, the local user is the owner of everything.

A project that is shared with everyone can be viewed by all who sign in, whatever its workspace is.
"""

import logging
import secrets
import sqlite3
import time
from typing import TYPE_CHECKING, Literal

from app import projects
from app.errors import ToolError
from app.store import transaction

if TYPE_CHECKING:
    from app.auth import User

log = logging.getLogger(__name__)

type Db = sqlite3.Connection
type Role = Literal["view", "edit", "owner"]
_RIGHTS = ("view", "edit", "owner")  # each one can do what those before it can do

FIRST_NAME = "My workspace"
ADOPTED_NAME = "From before the login"
NO_TENANT = ""  # of the local user, whom nobody can share with
MOST = 100  # per person
MOST_MEMBERS = 200
ASKED_FOR = 30 * 86_400  # seconds that a question for access stays


def _new_id() -> str:
    return secrets.token_hex(16)


class Access:
    """What a person may do. Made anew for every request, so a change counts at once."""

    def __init__(self, db: Db, user: User):
        self.db, self.user = db, user
        self.roles: dict[str, Role]
        if user.local:
            self.roles = {row["id"]: "owner" for row in db.execute("select id from workspaces")}
            return
        self.roles = {
            row["id"]: row["role"]
            for row in db.execute(
                """select id, 'owner' as role from workspaces where owner_id = :user union all
                select workspace_id, iif(can_edit, 'edit', 'view') from members
                where user_id = :user""",
                {"user": user.id},
            )
        }

    def role(self, workspace_id: str | None) -> Role | None:
        """The workspace must be there, or null."""
        if self.user.admin and workspace_id:
            return "owner"
        return self.roles.get(workspace_id or "")

    def of_project(self, row: sqlite3.Row) -> Role | None:
        return self.role(row["workspace_id"]) or ("view" if row["shared"] else None)

    def visible(self, also: str = "") -> list[sqlite3.Row]:
        """The projects for lists. Administrators can open all of them, but only see those of the
        workspace `also` besides their own ones and those that are shared with them."""
        shown = self.roles.keys() | ({also} if self.user.admin and also else set())
        rows = self.db.execute("select * from projects").fetchall()
        return [r for r in rows if r["shared"] or r["workspace_id"] in shown]


# Projects


def _base(project_id: str) -> str:
    """A version belongs to its project."""
    return project_id.partition("-")[0]


def need_project(db: Db, user: User, project_id: str, needs: Role = "view") -> sqlite3.Row:
    row = db.execute("select * from projects where id = ?", (_base(project_id),)).fetchone()
    role = Access(db, user).of_project(row) if row else None
    # The same answer for "is not there" and "not shared with you" gives nothing away
    if role is None:
        raise ToolError("This project is not there any more, or is not shared with you.", 404)
    if _RIGHTS.index(role) < _RIGHTS.index(needs):
        raise ToolError(
            "You can only view this project." if role == "view"
            else "Only the owner of the workspace can do this.", 403,
        )  # fmt: skip
    return row


def add_project(db: Db, user: User, workspace: str, name: str, source: dict) -> dict:
    """In the first workspace of the person, if none is said."""
    place = find(db, user, workspace or user.id, "edit")["id"]
    project = projects.create(name, source)
    try:
        db.execute(
            "insert into projects (id, workspace_id, added_by) values (?, ?, ?)",
            (project["id"], place, user.id),
        )
    except sqlite3.IntegrityError as error:
        projects.delete(project["id"])
        raise ToolError("This workspace was deleted just now.", 404) from error
    return project


def delete_project(db: Db, project_id: str) -> None:
    projects.delete(project_id)
    db.execute("delete from projects where id = ?", (project_id,))  # nothing, if it was a version


def move_project(db: Db, user: User, project_id: str, target: str) -> None:
    """With its versions and reviews."""
    with transaction(db):
        row = need_project(db, user, project_id, "edit")
        place = find(db, user, target, "edit")["id"]
        db.execute("update projects set workspace_id = ? where id = ?", (place, row["id"]))


def share_project(db: Db, user: User, project_id: str, shared: bool) -> None:
    row = need_project(db, user, project_id, "owner")
    db.execute("update projects set shared = ? where id = ?", (shared, row["id"]))


def describe(db: Db, user: User, found: list[dict]) -> list[dict]:
    """The projects, and what the person can do with them."""
    access = Access(db, user)
    rows = {
        r["id"]: r
        for r in db.execute(
            """select projects.*, users.name as adder from projects
            left join users on users.id = added_by"""
        )
    }
    result = []
    for project in found:
        row = rows.get(_base(project["id"]))
        if row is None or (role := access.of_project(row)) is None:  # just deleted or taken away
            continue
        inside = access.role(row["workspace_id"]) is not None
        result.append(project | {
            "workspace": row["workspace_id"] if inside else None,
            "role": role, "shared": bool(row["shared"]), "added_by": row["adder"] or "",
        })  # fmt: skip
    return result


def match_folders(db: Db, local: User | None = None) -> None:
    """Before the server answers: projects from before there was a login belong to nobody yet.
    Without a login, the local user gets them."""
    there = {path.parent.name for path in projects.root().glob("*/project.json")}
    there = {id for id in there if not id.startswith(".")}
    with transaction(db):
        known = {row["id"] for row in db.execute("select id from projects")}
        db.executemany("delete from projects where id = ?", [(id,) for id in known - there])
        db.executemany("insert into projects (id) values (?)", [(id,) for id in there - known])
        if local:
            db.execute(
                "update projects set workspace_id = ? where workspace_id is null", (local.id,)
            )
        (count,) = db.execute("select count(*) from projects where workspace_id is null").fetchone()
    if count:
        log.warning(
            "%s projects are from before the login, and nobody can open them. The first person in "
            "ADMINS who signs in gets them.", count,
        )  # fmt: skip


def adopt(db: Db, user: User) -> None:
    """The administrator gets the projects that belong to nobody, and can share or move them."""
    if not db.execute("select 1 from projects where workspace_id is null").fetchone():
        return
    place = _add(db, user.id, _free_name(db, user.id, ADOPTED_NAME))
    db.execute("update projects set workspace_id = ? where workspace_id is null", (place,))


# Workspaces


def _add(db: Db, owner_id: str, name: str, id: str = "") -> str:
    id = id or _new_id()
    db.execute("insert into workspaces (id, owner_id, name) values (?, ?, ?)", (id, owner_id, name))
    return id


def add_first(db: Db, user: User) -> None:
    """Every person has one from the first login on."""
    if not db.execute("select 1 from workspaces where id = ?", (user.id,)).fetchone():
        _add(db, user.id, FIRST_NAME, user.id)


def find(db: Db, user: User, workspace_id: str, needs: Role = "view") -> sqlite3.Row:
    row = db.execute("select * from workspaces where id = ?", (workspace_id,)).fetchone()
    role = Access(db, user).role(workspace_id) if row else None
    if role is None:
        raise ToolError("This workspace does not exist, or is not shared with you.", 404)
    if _RIGHTS.index(role) < _RIGHTS.index(needs):
        raise ToolError(
            "Only the owner of this workspace can do this." if needs == "owner"
            else "You can only view this workspace.", 403,
        )  # fmt: skip
    return row


def _names(db: Db, owner_id: str, other_than: str = "") -> set[str]:
    rows = db.execute(
        "select name from workspaces where owner_id = ? and id != ?", (owner_id, other_than)
    )
    return {row["name"].casefold() for row in rows}


def _check_count(db: Db, owner_id: str) -> None:
    query = "select count(*) from workspaces where owner_id = ?"
    if db.execute(query, (owner_id,)).fetchone()[0] >= MOST:
        raise ToolError(f"A person can have {MOST} workspaces. Delete one first.", 409)


def _free_name(db: Db, owner_id: str, name: str) -> str:
    """The name, with a number when the owner has another workspace with it."""
    taken, free, number = _names(db, owner_id), name[:80], 2
    while free.casefold() in taken:
        end = f" ({number})"
        free, number = name[: 80 - len(end)] + end, number + 1
    return free


def _clean_name(db: Db, owner_id: str, name: str, other_than: str = "") -> str:
    name = " ".join(name.split())
    if not name:
        raise ToolError("Enter a name.")
    if name.casefold() in _names(db, owner_id, other_than):
        raise ToolError(f"There is already a workspace “{name}”.", 409)
    return name


def create(db: Db, user: User, name: str) -> str:
    with transaction(db):
        _check_count(db, user.id)
        return _add(db, user.id, _clean_name(db, user.id, name))


def rename(db: Db, user: User, workspace_id: str, name: str) -> None:
    with transaction(db):
        w = find(db, user, workspace_id, "owner")
        name = _clean_name(db, w["owner_id"], name, other_than=w["id"])
        db.execute("update workspaces set name = ? where id = ?", (name, w["id"]))


def delete(db: Db, user: User, workspace_id: str) -> None:
    """With all of its projects, for good."""
    w = find(db, user, workspace_id, "owner")
    if w["id"] == w["owner_id"]:
        raise ToolError("The first workspace of a person cannot be deleted.", 409)
    for row in db.execute("select id from projects where workspace_id = ?", (w["id"],)).fetchall():
        try:
            delete_project(db, row["id"])
        except ToolError:  # somebody else has just deleted it
            continue
    try:
        db.execute("delete from workspaces where id = ?", (w["id"],))
    except sqlite3.IntegrityError as error:
        raise ToolError(
            "Somebody has just added a project to this workspace. Look at it first.", 409
        ) from error


def listed(db: Db, user: User, also: str = "", everything: bool = False) -> list[dict]:
    """Own ones and those that others share. For administrators also another one, or all."""
    access = Access(db, user)
    rows = db.execute(
        """select workspaces.*, users.name as owner,
        (select count(*) from projects where workspace_id = workspaces.id) as projects,
        (select count(*) from members where workspace_id = workspaces.id) as members,
        exists (select 1 from members where workspace_id = workspaces.id and user_id = ?
            and seen_at is null) as is_new
        from workspaces join users on users.id = owner_id""",
        (user.id,),
    ).fetchall()
    shown = [
        w for w in rows
        if w["id"] in access.roles or (user.admin and (everything or w["id"] == also))
    ]  # fmt: skip
    # The first one of the person, the other own ones, and those of other people
    shown.sort(key=lambda w: (w["id"] != user.id, w["owner_id"] != user.id, w["name"].casefold()))
    result = []
    for w in shown:
        role = access.role(w["id"])
        owner = role == "owner"
        result.append({
            "id": w["id"], "name": w["name"], "role": role, "owner": w["owner"],
            "mine": w["owner_id"] == user.id, "first": w["id"] == w["owner_id"],
            "projects": w["projects"], "members": w["members"], "is_new": bool(w["is_new"]),
            "link_key": w["link_key"] if owner else None,
            "link_edit": owner and bool(w["link_edit"]),
        })  # fmt: skip
    return result


# People


def members(db: Db, workspace_id: str) -> list[dict]:
    rows = db.execute(
        """select user_id, name, username, can_edit from members join users on users.id = user_id
        where workspace_id = ? order by fold(name), user_id""",
        (workspace_id,),
    )
    return [dict(row) | {"can_edit": bool(row["can_edit"])} for row in rows]


def _person(db: Db, username: str) -> sqlite3.Row:
    username = username.strip()
    # A name can be given to another person later. The last one who signed in with it has it
    person = db.execute(
        """select * from users where fold(username) = ? and tenant_id != ?
        order by last_login_at desc limit 1""",
        (username.casefold(), NO_TENANT),
    ).fetchone()
    if person is None:
        raise ToolError(
            f"“{username}” has not signed in here yet. Ask this person to do that once.", 404
        )
    return person


def _join(db: Db, workspace_id: str, user_id: str) -> None:
    where = (workspace_id, user_id)
    query = "select 1 from members where workspace_id = ? and user_id = ?"
    if not db.execute(query, where).fetchone():
        if len(members(db, workspace_id)) >= MOST_MEMBERS:
            raise ToolError(f"A workspace can be shared with {MOST_MEMBERS} people.", 409)
        db.execute("insert into members (workspace_id, user_id) values (?, ?)", where)
    forget_request(db, *where)


def share(db: Db, user: User, workspace_id: str, username: str, can_edit: bool) -> None:
    """Adds a person, or changes what this person can do."""
    with transaction(db):
        w = find(db, user, workspace_id, "owner")
        person = _person(db, username)
        if person["id"] == w["owner_id"]:
            raise ToolError("The owner can already do everything in this workspace.", 409)
        _join(db, w["id"], person["id"])
        db.execute(
            "update members set can_edit = ? where workspace_id = ? and user_id = ?",
            (can_edit, w["id"], person["id"]),
        )


def remove_member(db: Db, user: User, workspace_id: str, user_id: str) -> None:
    """The owner can remove everyone, and others can leave."""
    w = find(db, user, workspace_id, "view" if user_id == user.id else "owner")
    where = "where workspace_id = ? and user_id = ?"
    if not db.execute(f"delete from members {where}", (w["id"], user_id)).rowcount:
        raise ToolError("The workspace is not shared with this person.", 404)


def find_people(db: Db, user: User, text: str) -> list[dict]:
    """Those who have signed in here, by a part of their name. Only so many that somebody has to
    know whom to look for."""
    text = " ".join(text.split()).casefold()
    if len(text) < 2:
        return []
    rows = db.execute(
        """select name, username from users where id != :user and tenant_id != :none
        and (instr(fold(name), :text) or instr(fold(username), :text))
        order by fold(name), id limit 8""",
        {"user": user.id, "text": text, "none": NO_TENANT},
    )
    return [dict(row) for row in rows]


def set_link(db: Db, user: User, workspace_id: str, access: Literal["off", "view", "edit"]) -> None:
    """A link that was switched off never works again, also when there is a new one."""
    with transaction(db):
        w = find(db, user, workspace_id, "owner")
        key = None if access == "off" else w["link_key"] or _new_id()
        db.execute(
            "update workspaces set link_key = ?, link_edit = ? where id = ?",
            (key, access == "edit", w["id"]),
        )


def join(db: Db, user: User, workspace_id: str, key: str) -> None:
    """Somebody has opened the link of a workspace. It never takes a right away."""
    with transaction(db):
        w = db.execute("select * from workspaces where id = ?", (workspace_id,)).fetchone()
        fits = bool(w and w["link_key"]) and secrets.compare_digest(
            w["link_key"].encode(), key.encode()
        )
        if not fits:
            if w and Access(db, user).role(workspace_id):
                return
            raise ToolError("This link does not work any more. Ask the owner for access.", 404)
        if w["owner_id"] != user.id:
            _join(db, w["id"], user.id)
            db.execute(
                """update members set can_edit = max(can_edit, ?), seen_at = coalesce(seen_at, ?)
                where workspace_id = ? and user_id = ?""",
                (w["link_edit"], int(time.time()), w["id"], user.id),
            )


def seen(db: Db, user: User, workspace_id: str) -> None:
    db.execute(
        """update members set seen_at = ?
        where workspace_id = ? and user_id = ? and seen_at is null""",
        (int(time.time()), workspace_id, user.id),
    )


def hand_over(db: Db, admin: User, workspace_id: str, username: str) -> str:
    """Makes somebody else the owner, for example when a person leaves the team. The owner until now
    can still edit it. Returns the ID of the workspace with the projects.

    The first workspace of a person cannot change its owner. Everything in it goes to a new one of
    the other person instead, and the first one stays, empty.
    """
    with transaction(db):
        w, person = find(db, admin, workspace_id, "owner"), _person(db, username)
        before = db.execute("select * from users where id = ?", (w["owner_id"],)).fetchone()
        if person["id"] == before["id"]:
            raise ToolError(f"{person['name']} is already the owner.", 409)
        _check_count(db, person["id"])
        if w["id"] == before["id"]:
            name = _free_name(db, person["id"], f"{w['name']} of {before['name']}")
            id = _add(db, person["id"], name)
            for table in ("projects", "members", "requests"):
                db.execute(
                    f"update {table} set workspace_id = ? where workspace_id = ?", (id, w["id"])
                )
            # The ID of the workspace is in the link
            db.execute(
                "update workspaces set link_key = null, link_edit = 0 where id = ?", (w["id"],)
            )
        else:
            id, name = w["id"], _free_name(db, person["id"], w["name"])
            db.execute(
                "update workspaces set owner_id = ?, name = ? where id = ?",
                (person["id"], name, id),
            )
        db.execute("delete from members where workspace_id = ? and user_id = ?", (id, person["id"]))
        forget_request(db, id, person["id"])
        db.execute("insert into members values (?, ?, 1, ?)", (id, before["id"], int(time.time())))
    log.warning("User %s made user %s the owner of workspace %s", admin.id, person["id"], id)
    return id


# Asking for access


def ask(db: Db, user: User, workspace_id: str, project_id: str) -> None:
    """The one who asks learns nothing from it, not even whether there is such a workspace."""
    name = None
    if project_id:
        row = db.execute(
            "select workspace_id from projects where id = ?", (_base(project_id),)
        ).fetchone()
        if row is None or row["workspace_id"] is None:
            return
        workspace_id = row["workspace_id"]
        try:
            name = projects.load(_base(project_id))["name"]
        except ToolError, OSError:
            return
    with transaction(db):
        there = db.execute("select 1 from workspaces where id = ?", (workspace_id,)).fetchone()
        if not there or Access(db, user).role(workspace_id):
            return
        db.execute(
            "insert or replace into requests values (?, ?, ?, ?)",
            (workspace_id, user.id, name, int(time.time())),
        )


def requests(db: Db, user: User) -> list[dict]:
    """What others ask the owner."""
    rows = db.execute(
        """select requests.workspace_id, workspaces.name as workspace, requests.user_id, users.name,
        users.username, requests.project from requests
        join workspaces on workspaces.id = workspace_id join users on users.id = user_id
        where owner_id = ? and asked_at > ? order by asked_at""",
        (user.id, int(time.time()) - ASKED_FOR),
    )
    return [dict(row) for row in rows]


def forget_request(db: Db, workspace_id: str, user_id: str) -> None:
    db.execute(
        "delete from requests where workspace_id = ? and user_id = ?", (workspace_id, user_id)
    )
