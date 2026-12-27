"""The versions from before each refresh."""

import os

from test_compare import DEM, changed

from app import versions
from app.config import get_settings
from app.projects import Work
from app.sample import sample_files

BASE = "/api/v1/projects"


def with_id(files, number):
    return changed(files, DEM, lambda t: t.replace("{ 503u }", f"{{ {number}u }}"))


def all_of(client, project):
    found = client.get(BASE, params={"versions": True}).json()
    return [p for p in found if p.get("of") == project]


def test_a_refresh_keeps_the_version_before(client, upload, refresh, settings):
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    (version,) = all_of(client, project)
    assert version["id"] == f"{project}-1" and version["name"] == "Test (version 1)"
    now = client.get(f"{BASE}/{project}").json()
    assert (now["number"], now["changed"], now["name"]) == (2, 1, "Test")
    assert [p["id"] for p in client.get(BASE).json()] == [project]  # only when asked for
    # It can be used like a project
    query = {"a": "beta", "b": "beta", "other": project}
    found = client.get(f"{BASE}/{version['id']}/compare/files", params=query).json()["files"]
    assert [f["name"] for f in found] == [DEM]
    query |= {"id": "Overview.Events"}
    rows = client.get(f"{BASE}/{version['id']}/compare/objects", params=query).json()["rows"]
    assert [(c["a"], c["b"]) for r in rows for c in r["changes"]] == [("503", "504")]
    code = client.get(f"{BASE}/{version['id']}/compare/code", params=query | {"row": 1, "to": 1})
    assert any("503u" in line[3] for part in code.json() for line in part["lines"])
    report = client.get(f"{BASE}/{version['id']}/compare/export/xlsx", params=query)
    assert "version_1" in report.headers["content-disposition"]
    # What did not change is there only once
    root = settings.data_dir / "projects" / project
    old = root / "versions" / "1" / "source"
    same = [p for p in files if os.path.samefile(root / "source" / p, old / p)]
    assert len(same) == len(files) - 1


def test_a_version_stays_as_it_was(client, upload, refresh, wait):
    files = sample_files()
    project = upload(files)
    for number in (504, 505):
        refresh(project, with_id(files, number))
    texts = []
    for id in (f"{project}-1", f"{project}-2", project):
        path = next(p for p in files if p.endswith(f"BETA/{DEM}"))
        query = {"file": path, "count": 200}
        lines = client.get(f"{BASE}/{id}/variants/beta/source", params=query).json()["lines"]
        texts.append(next(line for line in lines if "/* BrakePressure_OpenLoad_2 */" in line))
    assert [t.split("u")[0] for t in texts] == ["  { 503", "  { 504", "  { 505"]
    # A variant that nobody had opened can still be read, and new files are refused
    client.post(f"{BASE}/{project}-1/read", json={"variants": ["beta-b1"]})
    assert {v["status"] for v in wait(f"{project}-1")["variants"]} == {"ready"}
    assert client.post(f"{BASE}/{project}-1/update").status_code == 409
    assert client.post(f"{BASE}/{project}-1/start").status_code == 409


def test_nothing_changed_makes_no_version(client, upload, refresh):
    project = upload(sample_files())
    refresh(project, sample_files())
    assert all_of(client, project) == []


def test_old_versions_go_and_kept_ones_stay(client, upload, refresh, settings, monkeypatch):
    monkeypatch.setattr(settings, "keep_versions", 2)
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    answer = client.post(f"{BASE}/{project}-1/keep", json={"kept": True})
    assert answer.json()["kept"] is True
    for number in (505, 506, 507):
        refresh(project, with_id(files, number))
    assert [v["number"] for v in all_of(client, project)] == [4, 3, 1]
    assert client.get(f"{BASE}/{project}-2").status_code == 404
    client.post(f"{BASE}/{project}-1/keep", json={"kept": False})
    monkeypatch.setattr(settings, "keep_versions", 0)
    refresh(project, files)
    assert all_of(client, project) == []
    assert client.post(f"{BASE}/{project}/keep", json={"kept": True}).status_code == 409


def test_no_room_for_the_version_changes_nothing(client, upload, monkeypatch):
    files = sample_files()
    base = f"{BASE}/{upload(files)}"

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(versions, "_link", full)
    before = client.get(f"{base}/source").json()
    update = client.post(f"{base}/update").json()["id"]
    path = next(p for p in files if p.endswith(f"BETA/{DEM}"))
    client.post(f"{base}/update/{update}/files", files=[("files", (path, b"int a;"))])
    answer = client.post(f"{base}/update/{update}/apply", json={"paths": list(files)})
    assert answer.status_code == 507 and "nothing was changed" in answer.json()["detail"]
    assert client.get(f"{base}/source").json() == before
    assert client.get(base).json()["status"] == "ready"


def test_a_disk_without_links(client, upload, refresh, monkeypatch):
    def refused(*_):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(versions.os, "link", refused)
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    query = {"a": "beta", "b": "beta", "other": project}
    found = client.get(f"{BASE}/{project}-1/compare/files", params=query).json()
    assert [f["name"] for f in found["files"]] == [DEM]


def test_versions_are_deleted_with_their_project(client, upload, refresh, settings):
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    for wrong in (f"{project}-0", f"{project}-9", f"{project}-1-1", f"{project}-1.tmp", "..", ""):
        assert client.get(f"{BASE}/{wrong}/source").status_code in (404, 405)
    client.delete(f"{BASE}/{project}")
    assert client.get(f"{BASE}/{project}-1").status_code == 404
    assert not list((settings.data_dir / "projects").iterdir())


def test_a_version_from_an_older_program_is_read_again(client, upload, refresh, monkeypatch):
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    monkeypatch.setattr("app.projects.FORMAT", -1)
    work = Work()
    work.resume()
    work.stop()
    assert {v["status"] for v in all_of(client, project)[0]["variants"]} == {"waiting"}
    assert get_settings().keep_versions == 10
