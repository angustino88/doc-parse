"""HTTP side of the login and the workspaces. The rules are in auth.py and workspaces.py."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import auth, store, workspaces
from app.config import get_settings
from app.errors import ToolError

PLEASE = "Please sign in."


def _database() -> Iterator[sqlite3.Connection]:
    with closing(store.connect()) as db:
        yield db


Db = Annotated[sqlite3.Connection, Depends(_database)]


def _current_user(request: Request, db: Db) -> auth.User:
    user = auth.user_for(db, request.cookies.get(auth.COOKIE))
    if user is None:
        raise ToolError(PLEASE, 401)
    return user


CurrentUser = Annotated[auth.User, Depends(_current_user)]


def _administrator(user: CurrentUser) -> auth.User:
    if not user.admin:
        raise ToolError("Only administrators can do this.", 403)
    return user


Admin = Annotated[auth.User, Depends(_administrator)]


def _same_origin(request: Request) -> None:
    """Another web page in the same browser must not upload or delete anything."""
    origin = request.headers.get("origin")
    if request.method in ("GET", "HEAD") or not origin:
        return
    if urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
        raise ToolError("This request comes from another page.", 403)


def _may_view(request: Request, db: Db, user: CurrentUser) -> None:
    """All projects in the address: that of the path, and `other` of a comparison."""
    path = request.path_params.get("project_id")
    for project_id in (path, *request.query_params.getlist("other")):
        if project_id:
            workspaces.need_project(db, user, project_id)


def _may_edit(project_id: str, db: Db, user: CurrentUser) -> None:
    workspaces.need_project(db, user, project_id, "edit")


SAME_ORIGIN = Depends(_same_origin)
SIGNED_IN = [SAME_ORIGIN, Depends(_current_user), Depends(_may_view)]
may_edit = Depends(_may_edit)


class LoginBeforeUpload:
    """FastAPI stores the files of a request before it asks who sends them. Without a login, this
    answers first, so that nobody can fill the disk."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            request = Request(scope)
            if request.headers.get("content-type", "").lower().startswith("multipart/"):
                token = request.cookies.get(auth.COOKIE)
                if not await run_in_threadpool(self._known, token):
                    await JSONResponse({"detail": PLEASE}, 401)(scope, receive, send)
                    return
        await self.app(scope, receive, send)

    @staticmethod
    def _known(token: str | None) -> bool:
        with closing(store.connect()) as db:
            return auth.user_for(db, token) is not None


# Login


login_router = APIRouter(prefix="/auth", tags=["login"])


class Login(BaseModel):
    id_token: str = Field(max_length=16_384)
    nonce_secret: str = Field(min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


@login_router.get("/config")
def login_config() -> dict:
    """What the browser needs to start a login. None of this is secret."""
    settings = get_settings()
    return {
        "authority": f"{settings.aad_authority}/{settings.aad_tenant_id}",
        "client_id": settings.aad_client_id,
    }


def _user(user: auth.User) -> dict:
    return {
        "id": user.id, "name": user.name, "username": user.username, "admin": user.admin,
        "local": user.local,
    }  # fmt: skip


@login_router.get("/me")
def me(user: CurrentUser) -> dict:
    return _user(user)


@login_router.post("/login")
def login(body: Login, response: Response, db: Db) -> dict:
    settings = get_settings()
    user, token = auth.login(db, body.id_token, body.nonce_secret)
    response.set_cookie(
        auth.COOKIE, token, max_age=settings.session_hours * 3600, path="/api",
        secure=settings.cookie_secure, httponly=True, samesite="strict",
    )  # fmt: skip
    return _user(user)


@login_router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db) -> None:
    auth.logout(db, request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/api")


# Workspaces


router = APIRouter(tags=["workspaces"])


class Named(BaseModel):
    name: str = Field(max_length=80)


class Member(BaseModel):
    username: str = Field(max_length=255)
    can_edit: bool = False


class LinkAccess(BaseModel):
    access: Literal["off", "view", "edit"]


class Key(BaseModel):
    key: str = Field(max_length=100)


class NewOwner(BaseModel):
    username: str = Field(max_length=255)


class Asked(BaseModel):
    workspace_id: str = Field(default="", max_length=100)
    project_id: str = Field(default="", max_length=100)


def _one(db: Db, user: auth.User, workspace_id: str) -> dict:
    found = workspaces.listed(db, user, also=workspace_id)
    w = next((w for w in found if w["id"] == workspace_id), None)
    if w is None:
        raise ToolError("This workspace does not exist, or is not shared with you.", 404)
    return w


@router.get("/workspaces")
def list_workspaces(
    db: Db, user: CurrentUser, also: str = "", everything: bool = False
) -> list[dict]:
    """`also` and `everything` only count for administrators."""
    return workspaces.listed(db, user, also, everything)


@router.post("/workspaces", status_code=201)
def create_workspace(body: Named, db: Db, user: CurrentUser) -> dict:
    return _one(db, user, workspaces.create(db, user, body.name))


@router.patch("/workspaces/{workspace_id}")
def rename_workspace(workspace_id: str, body: Named, db: Db, user: CurrentUser) -> dict:
    workspaces.rename(db, user, workspace_id, body.name)
    return _one(db, user, workspace_id)


@router.delete("/workspaces/{workspace_id}", status_code=204)
def delete_workspace(workspace_id: str, db: Db, user: CurrentUser) -> None:
    workspaces.delete(db, user, workspace_id)


@router.get("/workspaces/{workspace_id}/members")
def list_members(workspace_id: str, db: Db, user: CurrentUser) -> list[dict]:
    return workspaces.members(db, workspaces.find(db, user, workspace_id)["id"])


@router.put("/workspaces/{workspace_id}/members")
def share_workspace(workspace_id: str, body: Member, db: Db, user: CurrentUser) -> list[dict]:
    workspaces.share(db, user, workspace_id, body.username, body.can_edit)
    return workspaces.members(db, workspace_id)


@router.delete("/workspaces/{workspace_id}/members/{user_id}", status_code=204)
def remove_member(workspace_id: str, user_id: str, db: Db, user: CurrentUser) -> None:
    workspaces.remove_member(db, user, workspace_id, user_id)


@router.put("/workspaces/{workspace_id}/link")
def set_link(workspace_id: str, body: LinkAccess, db: Db, user: CurrentUser) -> dict:
    """Whether people get in by opening a link, and what they can do then."""
    workspaces.set_link(db, user, workspace_id, body.access)
    return _one(db, user, workspace_id)


@router.post("/workspaces/{workspace_id}/join")
def join_workspace(workspace_id: str, body: Key, db: Db, user: CurrentUser) -> dict:
    workspaces.join(db, user, workspace_id, body.key)
    return _one(db, user, workspace_id)


@router.put("/workspaces/{workspace_id}/seen", status_code=204)
def seen(workspace_id: str, db: Db, user: CurrentUser) -> None:
    """The person has opened it, so it is not new any more."""
    workspaces.seen(db, user, workspace_id)


@router.put("/workspaces/{workspace_id}/owner")
def change_owner(workspace_id: str, body: NewOwner, db: Db, admin: Admin) -> dict:
    """Returns the workspace that has the projects now, see workspaces.hand_over."""
    return _one(db, admin, workspaces.hand_over(db, admin, workspace_id, body.username))


@router.delete("/workspaces/{workspace_id}/requests/{user_id}", status_code=204)
def refuse(workspace_id: str, user_id: str, db: Db, user: CurrentUser) -> None:
    w = workspaces.find(db, user, workspace_id, "owner")
    workspaces.forget_request(db, w["id"], user_id)


@router.get("/people")
def find_people(q: Annotated[str, Field(max_length=255)], db: Db, user: CurrentUser) -> list[dict]:
    """For the field in which the owner enters with whom to share."""
    return workspaces.find_people(db, user, q)


@router.post("/access-requests", status_code=202)
def ask_for_access(body: Asked, db: Db, user: CurrentUser) -> None:
    """The answer is always the same, so that nobody can find out what there is."""
    workspaces.ask(db, user, body.workspace_id, body.project_id)


@router.get("/access-requests")
def list_requests(db: Db, user: CurrentUser) -> list[dict]:
    """The answer is to share the workspace, or to delete the request."""
    return workspaces.requests(db, user)
