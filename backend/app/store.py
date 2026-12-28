"""The database <data>/doc-parse.db: people, their sessions, workspaces, and which project is in
which workspace. The projects themselves are folders, see projects.py.

Each request has a connection of its own. Outside of `transaction`, each statement counts at once.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager

from app.config import get_settings

# Each entry brings the database to the next version. Never change one, add another one.
_VERSIONS = [
    """
    create table users (
        id text primary key,
        -- These two never change. The user name can, and is only shown and searched
        tenant_id text not null, object_id text not null,
        username text not null, name text not null,
        last_login_at integer not null,
        unique (tenant_id, object_id)
    );
    create table sessions (
        token_hash text primary key,
        user_id text not null references users on delete cascade,
        expires_at integer not null
    );
    -- Tokens of Microsoft that were used. The primary key makes a second use impossible
    create table nonces (digest text primary key, expires_at integer not null);

    create table workspaces (
        id text primary key, -- the first one of a person has the ID of the person
        owner_id text not null references users,
        name text not null,
        -- Who opens a link with this key takes part. Null: only chosen people
        link_key text, link_edit integer not null default 0
    );
    create index workspaces_owner on workspaces (owner_id);
    create table members (
        workspace_id text not null references workspaces on delete cascade,
        user_id text not null references users on delete cascade,
        can_edit integer not null default 0,
        seen_at integer, -- when this person opened it for the first time. Null: it is new
        primary key (workspace_id, user_id)
    );
    create index members_user on members (user_id);
    -- Somebody has a link, and asks the owner to open what it leads to
    create table requests (
        workspace_id text not null references workspaces on delete cascade,
        user_id text not null references users on delete cascade,
        project text, -- the name of the project in the link
        asked_at integer not null,
        primary key (workspace_id, user_id)
    );
    create table projects (
        id text primary key, -- without the number of a version
        workspace_id text references workspaces, -- null: from before there was a login
        shared integer not null default 0, -- everybody who signs in can view it
        added_by text references users on delete set null
    );
    create index projects_workspace on projects (workspace_id);
    """,
]


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(
        get_settings().data_dir / "doc-parse.db",
        timeout=30, isolation_level=None,
        check_same_thread=False,  # one request can go through several threads, one after the other
    )  # fmt: skip
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys = on")
    # The own lower() of SQLite only knows the letters A to Z
    db.create_function("fold", 1, str.casefold, deterministic=True)
    return db


@contextmanager
def transaction(db: sqlite3.Connection) -> Iterator[None]:
    """All or nothing, and one after the other."""
    db.execute("begin immediate")
    try:
        yield
    except BaseException:
        db.execute("rollback")
        raise
    db.execute("commit")


def prepare() -> None:
    get_settings().data_dir.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db:
        db.execute("pragma journal_mode = wal")
        (there,) = db.execute("pragma user_version").fetchone()
        for number, script in enumerate(_VERSIONS[there:], there + 1):
            db.executescript(f"begin; {script} pragma user_version = {number}; commit;")
