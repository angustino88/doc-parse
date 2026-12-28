"""Login with Microsoft Entra ID (Azure AD), as in Meadas (meas-viewer).

The browser signs in at Microsoft (authorization code + PKCE) and sends the ID token here. It is
checked, accepted once, and exchanged for a session cookie. Tokens of Microsoft are not stored.

With LOGIN=none there is only the user LOCAL, who owns everything. All the checks stay the same.
"""

import base64
import hashlib
import logging
import secrets
import sqlite3
import time
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

import jwt

from app import tls, workspaces
from app.config import get_settings
from app.errors import ToolError
from app.store import transaction

log = logging.getLogger(__name__)

COOKIE = "dp_session"  # not the one of Meadas: the browser sends cookies to all ports of a server
MAX_TOKEN_AGE = 10 * 60  # seconds
CLOCK_SKEW = 2 * 60


@dataclass(frozen=True)
class User:
    id: str
    name: str
    username: str
    admin: bool  # can do in every workspace what its owner can do
    local: bool = False  # there is no login


# Reviews have no name then: it would always be the same one
LOCAL = User("0" * 32, "", "", admin=False, local=True)


def add_local(db: sqlite3.Connection) -> None:
    db.execute(
        "insert or ignore into users values (?, ?, 'local', '', 'Local user', 0)",
        (LOCAL.id, workspaces.NO_TENANT),
    )
    workspaces.add_first(db, LOCAL)


@lru_cache(maxsize=4)
def _keys(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, timeout=5, lifespan=3600, ssl_context=tls.context())


def nonce_for(secret: str) -> str:
    """What the browser sends to Microsoft. Only the browser knows the secret itself."""
    digest = hashlib.sha256(secret.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _verify(id_token: str, nonce_secret: str) -> dict:
    settings = get_settings()
    base = f"{settings.aad_authority}/{settings.aad_tenant_id}"
    try:
        key = _keys(f"{base}/discovery/v2.0/keys").get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=["RS256"],
            audience=settings.aad_client_id,
            issuer=f"{base}/v2.0",
            leeway=CLOCK_SKEW,
            options={"require": ["exp", "iat", "iss", "aud", "tid", "oid", "nonce"]},
        )
        if UUID(claims["tid"]) != UUID(settings.aad_tenant_id):
            raise ValueError("wrong tenant")
        claims["oid"] = str(UUID(claims["oid"]))
        if not secrets.compare_digest(
            str(claims["nonce"]).encode(), nonce_for(nonce_secret).encode()
        ):
            raise ValueError("wrong nonce")
        if claims["iat"] < time.time() - MAX_TOKEN_AGE - CLOCK_SKEW:
            raise ValueError("token too old")
        return claims
    except jwt.PyJWKClientConnectionError as error:
        log.error("The signing keys of Microsoft cannot be loaded: %s", error)
        raise ToolError("The server cannot reach Microsoft to check the login.", 503) from error
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError) as error:
        log.info("Login refused: %s", error)
        raise ToolError(
            "The Microsoft login is not valid or has expired. Sign in again.", 401
        ) from error


def _check_account(claims: dict) -> str:
    username = str(claims.get("preferred_username") or "").strip()
    if "#ext#" in username.lower() or claims.get("acct") == 1:
        raise ToolError("Guest accounts cannot use this server.", 401)
    allowed = {d.lower() for d in get_settings().aad_allowed_domains}
    if allowed and username.rpartition("@")[2].lower() not in allowed:
        raise ToolError("Your account is not allowed to use this server.", 401)
    return username[:255]


def login(db: sqlite3.Connection, id_token: str, nonce_secret: str) -> tuple[User, str]:
    """Returns the user and the session token for the cookie."""
    if get_settings().login == "none":
        raise ToolError("This server has no login.", 409)
    claims = _verify(id_token, nonce_secret)
    username = _check_account(claims)
    name = (str(claims.get("name") or "").strip() or username or "Unknown")[:255]
    now, token = int(time.time()), secrets.token_urlsafe(32)
    used = hashlib.sha256(str(claims["nonce"]).encode()).hexdigest()
    with transaction(db):
        for table in ("nonces", "sessions"):
            db.execute(f"delete from {table} where expires_at < ?", (now,))
        try:
            db.execute(
                "insert into nonces values (?, ?)", (used, now + MAX_TOKEN_AGE + 2 * CLOCK_SKEW)
            )
        except sqlite3.IntegrityError as error:
            raise ToolError("This login was already used. Sign in again.", 401) from error
        (id,) = db.execute(
            """insert into users (id, tenant_id, object_id, username, name, last_login_at)
            values (?, ?, ?, ?, ?, ?) on conflict (tenant_id, object_id) do update set
            username = excluded.username, name = excluded.name,
            last_login_at = excluded.last_login_at returning id""",
            (secrets.token_hex(16), str(UUID(claims["tid"])), claims["oid"], username, name, now),
        ).fetchone()
        user = _user(db.execute("select * from users where id = ?", (id,)).fetchone())
        workspaces.add_first(db, user)
        if user.admin:
            workspaces.adopt(db, user)
        db.execute(
            "insert into sessions values (?, ?, ?)",
            (_hash(token), id, now + get_settings().session_hours * 3600),
        )
    return user, token


def _user(row: sqlite3.Row) -> User:
    names = {x.strip().lower() for x in get_settings().admins if x.strip()}
    admin = row["username"].lower() in names or row["object_id"] in names
    return User(row["id"], row["name"], row["username"], admin)


def _hash(token: str) -> str:
    # The database only has hashes, so a copy of it contains no usable session
    return hashlib.sha256(token.encode()).hexdigest()


def user_for(db: sqlite3.Connection, token: str | None) -> User | None:
    if get_settings().login == "none":
        return LOCAL
    if not token:
        return None
    row = db.execute(
        """select users.* from sessions join users on users.id = user_id
        where token_hash = ? and expires_at > ?""",
        (_hash(token), int(time.time())),
    ).fetchone()
    return _user(row) if row else None


def logout(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("delete from sessions where token_hash = ?", (_hash(token),))
