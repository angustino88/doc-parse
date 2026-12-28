import json
import time
import uuid

import jwt
import pytest
from conftest import SECRET, id_token
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import auth, store
from app.config import Settings

API = "/api/v1"
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def login(browser, token, secret=SECRET):
    return browser.post(f"{API}/auth/login", json={"id_token": token, "nonce_secret": secret})


def test_every_endpoint_needs_a_login(server):
    public = {"/api/health", f"{API}/auth/config", f"{API}/auth/login", f"{API}/auth/logout"}
    checked = 0
    for path, methods in server.get("/api/openapi.json").json()["paths"].items():
        for method in methods if path not in public else ():
            r = server.request(method, path, json={})
            assert r.status_code == 401, f"{method} {path} answered {r.status_code}"
            checked += 1
    assert checked > 40


def test_files_of_strangers_are_not_even_read(server, client):
    project = client.post(f"{API}/projects", json={"name": "a"}).json()["id"]
    url, files = f"{API}/projects/{project}/files", [("files", ("a.c", b"int a;"))]
    r = server.post(url, files=files)
    assert (r.status_code, r.json()) == (401, {"detail": "Please sign in."})
    assert client.post(url, files=files).status_code == 200


def test_login_session_and_logout(server, sign_in, settings):
    ann = sign_in("Ann")
    me = ann.get(f"{API}/auth/me").json()
    assert (me["name"], me["username"], me["admin"]) == ("Ann", "ann@example.com", False)
    cookie = next(c for c in ann.cookies.jar if c.name == auth.COOKIE)
    assert cookie.secure and cookie.has_nonstandard_attr("HttpOnly")
    for file in settings.data_dir.glob("doc-parse.db*"):
        assert cookie.value.encode() not in file.read_bytes(), "only a hash of it"
    assert ann.post(f"{API}/auth/logout").status_code == 204
    ann.cookies.set(auth.COOKIE, cookie.value)  # an old copy of the cookie is useless
    assert ann.get(f"{API}/auth/me").status_code == 401


def test_a_session_ends(sign_in):
    ann = sign_in("Ann")
    db = store.connect()
    db.execute("update sessions set expires_at = ?", (int(time.time()) - 1,))
    assert ann.get(f"{API}/projects").status_code == 401
    sign_in("Bob")
    assert db.execute("select count(*) from sessions").fetchone()[0] == 1, "old ones are removed"
    db.close()


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": str(uuid.uuid4())},
        {"iss": f"https://login.microsoftonline.com/{uuid.uuid4()}/v2.0"},
        {"tid": str(uuid.uuid4())},
        {"exp": int(time.time()) - 600},
        {"iat": int(time.time()) - 3600},
        {"nonce": auth.nonce_for("x" * 43)},
        {"nonce": SECRET},
        {"nonce": "é"},
        {"nonce": None},
        {"oid": None},
        {"oid": "not-an-id"},
        {"acct": 1},
        {"preferred_username": "guest_other.com#EXT#@example.com"},
        {"key": OTHER_KEY},
    ],
)
def test_bad_tokens_are_refused(server, bad):
    r = login(server, id_token(**bad))
    assert r.status_code == 401 and auth.COOKIE not in r.cookies


def test_unsigned_and_symmetric_tokens_are_refused(server):
    claims = jwt.decode(id_token(), options={"verify_signature": False})
    for token in (jwt.encode(claims, None, "none"), jwt.encode(claims, "k" * 32, "HS256"), "x.y.z"):
        assert login(server, token).status_code == 401


def test_a_token_works_once(server):
    token = id_token()
    assert login(server, token).status_code == 200
    r = login(TestClient(server.app, base_url="https://localhost"), token)
    assert r.status_code == 401 and "already used" in r.json()["detail"]


def test_the_same_person_keeps_the_account_after_a_rename(sign_in):
    oid = str(uuid.uuid4())
    first, second = sign_in("Old", oid=oid), sign_in("New", oid=oid.upper())
    assert first.id == second.id
    assert first.get(f"{API}/auth/me").json()["name"] == "New"


def test_only_some_domains(server, settings, monkeypatch, sign_in):
    monkeypatch.setattr(settings, "aad_allowed_domains", ["Example.com"])
    sign_in("Ann")
    r = login(server, id_token(preferred_username="x@other.com"))
    assert r.status_code == 401 and "not allowed" in r.json()["detail"]


def test_microsoft_cannot_be_reached(server, monkeypatch):
    def fail(_url):
        raise jwt.PyJWKClientConnectionError("no way")

    monkeypatch.setattr(auth, "_keys", fail)
    assert login(server, id_token()).status_code == 503


def test_the_server_does_not_start_without_the_settings():
    with pytest.raises(RuntimeError, match="AAD_TENANT_ID"):
        Settings(aad_tenant_id="", aad_client_id="x", _env_file=None).check_login()


def test_projects_from_before_the_login(settings, monkeypatch, caplog):
    """They belong to nobody, until the first administrator signs in."""
    from app.main import app

    old = "0123456789abcdef"
    place = settings.data_dir / "projects" / old
    (place / "source").mkdir(parents=True)
    project = {"id": old, "name": "Old", "created": "2026-01-01", "variants": [], "status": "ready"}
    (place / "project.json").write_text(json.dumps(project))
    monkeypatch.setattr(settings, "admins", ["ann@example.com"])

    def sign_in(name):
        browser = TestClient(app, base_url="https://localhost")
        token = id_token(name * 43, preferred_username=f"{name}nn@example.com", name=name)
        assert login(browser, token, name * 43).status_code == 200
        return browser

    with TestClient(app, base_url="https://localhost"):
        assert "nobody can open them" in caplog.text
        bob, ann = sign_in("b"), sign_in("a")
        assert bob.get(f"{API}/projects").json() == []
        assert bob.get(f"{API}/projects/{old}").status_code == 404
        (found,) = ann.get(f"{API}/projects").json()
        spaces = {w["id"]: w["name"] for w in ann.get(f"{API}/workspaces").json()}
        assert spaces[found["workspace"]] == "From before the login" and found["role"] == "owner"
    with TestClient(app, base_url="https://localhost"):  # another start changes nothing
        assert [p["id"] for p in ann.get(f"{API}/projects").json()] == [old]
