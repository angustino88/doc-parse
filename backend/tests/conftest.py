import hashlib
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import auth
from app.config import get_settings
from app.parsing.configuration import Reader
from app.parsing.scan import find_variants
from app.sample import sample_files

TENANT, CLIENT = str(uuid.uuid4()), str(uuid.uuid4())
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SECRET = "s" * 43


def id_token(secret=SECRET, key=KEY, **changes):
    """As Microsoft signs it. With None, a claim is missing."""
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": CLIENT, "tid": TENANT,
        "oid": str(uuid.uuid4()), "iat": now, "exp": now + 3600, "nonce": auth.nonce_for(secret),
        "preferred_username": "ann@example.com", "name": "Ann", **changes,
    }  # fmt: skip
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, "RS256")


@pytest.fixture(scope="session")
def configurations(tmp_path_factory):
    """The example, read: {name of the variant: Configuration}."""
    root = tmp_path_factory.mktemp("example")
    files = sample_files()
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    paths = sorted(files)
    variants = find_variants(paths)
    return {v.id: Reader(root, paths, v, variants).read() for v in variants}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    found = get_settings()
    monkeypatch.setattr(found, "data_dir", tmp_path)
    monkeypatch.setattr(found, "workers", 1)
    monkeypatch.setattr(found, "login", "microsoft")
    monkeypatch.setattr(found, "aad_tenant_id", TENANT)
    monkeypatch.setattr(found, "aad_client_id", CLIENT)
    # Only the download of the signing keys of Microsoft is replaced
    keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=KEY.public_key())
    )
    monkeypatch.setattr(auth, "_keys", lambda _url: keys)
    return found


@pytest.fixture
def server(settings):
    """Somebody who has not signed in."""
    from app.main import app

    with TestClient(app, base_url="https://localhost") as http:
        yield http


@pytest.fixture
def sign_in(server):
    """The browser of another person, who has the user name <name>@example.com."""

    def make(name, **claims):
        secret = uuid.uuid4().hex * 2
        claims = {"name": name, "preferred_username": f"{name.lower()}@example.com"} | claims
        browser = TestClient(server.app, base_url="https://localhost")
        body = {"id_token": id_token(secret, **claims), "nonce_secret": secret}
        answer = browser.post("/api/v1/auth/login", json=body)
        assert answer.status_code == 200, answer.text
        browser.id = answer.json()["id"]
        return browser

    return make


@pytest.fixture
def client(sign_in):
    return sign_in("Reviewer")


@pytest.fixture
def wait(client):
    def until_done(project_id: str) -> dict:
        for _ in range(600):
            project = client.get(f"/api/v1/projects/{project_id}").json()
            if project["status"] != "working":
                return project
            time.sleep(0.05)
        raise AssertionError("This takes too long")

    return until_done


@pytest.fixture
def upload(client, wait):
    """Reads files as a new project, and returns its ID."""

    def make(files: dict[str, bytes]) -> str:
        project = client.post("/api/v1/projects", json={"name": "Test"}).json()["id"]
        sent = [("files", (name, data)) for name, data in files.items()]
        client.post(f"/api/v1/projects/{project}/files", files=sent)
        client.post(f"/api/v1/projects/{project}/start")
        assert wait(project)["status"] == "ready"
        return project

    return make


@pytest.fixture
def refresh(client, wait):
    """Does what the page does: sends what is different, and returns the answer."""

    def make(project, files, most=None):
        base = f"/api/v1/projects/{project}"
        there = {f["path"]: f["sha256"] for f in client.get(f"{base}/source").json()}
        new = {p: d for p, d in files.items() if there.get(p) != hashlib.sha256(d).hexdigest()}
        assert most is None or len(new) <= most
        update = client.post(f"{base}/update").json()["id"]
        if new:
            sent = [("files", (name, data)) for name, data in new.items()]
            assert client.post(f"{base}/update/{update}/files", files=sent).status_code == 204
        answer = client.post(f"{base}/update/{update}/apply", json={"paths": list(files)})
        assert answer.status_code == 200, answer.text
        wait(project)
        return answer.json()

    return make
