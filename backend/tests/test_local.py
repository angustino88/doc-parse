"""LOGIN=none: one person on the own PC."""

import json

import pytest
from conftest import CLIENT, TENANT
from fastapi.testclient import TestClient

from app import auth
from app.config import Settings

API = "/api/v1"


@pytest.fixture
def local(settings, monkeypatch):
    for name, value in {"login": "none", "aad_tenant_id": "", "aad_client_id": ""}.items():
        monkeypatch.setattr(settings, name, value)
    from app.main import app

    with TestClient(app, base_url="http://localhost") as http:
        yield http


def test_everything_works_without_a_login(local):
    assert local.get(f"{API}/auth/me").json()["local"] is True
    (space,) = local.get(f"{API}/workspaces").json()
    assert (space["name"], space["role"], space["mine"]) == ("My workspace", "owner", True)
    project = local.post(f"{API}/projects", json={"name": "a"}).json()
    assert (project["workspace"], project["role"]) == (space["id"], "owner")
    files = [("files", ("a.c", b"int a;"))]
    assert local.post(f"{API}/projects/{project['id']}/files", files=files).status_code == 200
    other = local.post(f"{API}/workspaces", json={"name": "Old ones"}).json()["id"]
    url = f"{API}/projects/{project['id']}"
    moved = local.put(f"{url}/workspace", json={"workspace": other})
    assert moved.json()["workspace"] == other
    assert local.delete(f"{API}/workspaces/{other}").status_code == 204
    assert local.get(url).status_code == 404


def test_other_pages_and_names_stay_out(local):
    url = f"{API}/projects/example"
    assert local.post(url, headers={"Origin": "http://evil.example"}).status_code == 403
    assert local.get(f"{API}/projects", headers={"Host": "evil.example"}).status_code == 400


def test_nobody_can_sign_in(local):
    body = {"id_token": "x", "nonce_secret": "s" * 43}
    assert local.post(f"{API}/auth/login", json=body).status_code == 409


def test_projects_from_before_are_in_the_first_workspace(settings, request):
    place = settings.data_dir / "projects" / "0123456789abcdef"
    (place / "source").mkdir(parents=True)
    project = {"id": place.name, "name": "Old", "created": "2026-01-01", "variants": []}
    (place / "project.json").write_text(json.dumps(project | {"status": "ready"}))
    local = request.getfixturevalue("local")
    (found,) = local.get(f"{API}/projects").json()
    assert (found["id"], found["workspace"]) == (place.name, auth.LOCAL.id)


def test_from_none_to_microsoft_and_back(local, settings, monkeypatch, request):
    project = local.post(f"{API}/projects", json={"name": "Mine"}).json()["id"]
    monkeypatch.setattr(settings, "login", "microsoft")
    monkeypatch.setattr(settings, "admins", ["ann@example.com"])
    monkeypatch.setattr(settings, "aad_tenant_id", TENANT)
    monkeypatch.setattr(settings, "aad_client_id", CLIENT)
    assert local.get(f"{API}/projects").status_code == 401

    sign_in = request.getfixturevalue("sign_in")
    bob, ann = sign_in("Bob"), sign_in("Ann")
    assert bob.get(f"{API}/projects/{project}").status_code == 404
    assert bob.get(f"{API}/people?q=local").json() == []
    own = bob.id
    share = bob.put(f"{API}/workspaces/{own}/members", json={"username": ""})
    assert share.status_code == 404, "the local user is nobody to share with"
    assert ann.get(f"{API}/projects/{project}").json()["role"] == "owner"
    url = f"{API}/workspaces/{auth.LOCAL.id}/owner"
    given = ann.put(url, json={"username": "bob@example.com"}).json()["id"]
    assert bob.get(f"{API}/projects/{project}").json()["workspace"] == given

    monkeypatch.setattr(settings, "login", "none")
    assert local.get(f"{API}/projects/{project}").json()["role"] == "owner"
    assert {own, given, ann.id} <= {w["id"] for w in local.get(f"{API}/workspaces").json()}


@pytest.mark.parametrize("ids", [{"aad_tenant_id": "x"}, {"aad_client_id": "x"}])
def test_a_forgotten_setting_does_not_open_the_server(ids):
    empty = {"aad_tenant_id": "", "aad_client_id": ""}
    with pytest.raises(RuntimeError, match="LOGIN=microsoft"):
        Settings(login="none", **empty | ids, _env_file=None).check_login()
    Settings(login="none", **empty, _env_file=None).check_login()
