import hashlib
import time

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.parsing.configuration import Reader
from app.parsing.scan import find_variants
from app.sample import sample_files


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
    return found


@pytest.fixture
def client(settings):
    from app.main import app

    with TestClient(app, base_url="http://localhost") as http:
        yield http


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
