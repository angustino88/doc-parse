"""New files for a project that is already there."""

import hashlib

import pytest
from test_compare import DEM, changed

from app.sample import sample_files, sample_zip

STATIC = "DemoEcu/static/CanIf/src/CanIf_Prv.h"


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


def states(answer):
    return {v["id"]: v["status"] for v in answer["project"]["variants"]}


def test_a_changed_file_is_read_and_nothing_else(client, upload, refresh, settings):
    files = sample_files()
    project = upload(files)
    results = settings.data_dir / "projects" / project / "results"
    before = {v: (results / v / "index.json").stat().st_mtime_ns for v in ("alpha", "beta")}
    ids = "#define DemConf_DemEventParameter_Brand_New   56u\n"
    more = changed(files, "Dem_Cfg_EventId.h", lambda t: ids + t)
    answer = refresh(project, more, most=1)
    assert answer["changed"] == 1 and answer["project"]["refreshed"]
    # Only the variant with this file, and not the one that nobody has opened
    assert states(answer) == {"alpha": "ready", "beta": "waiting", "beta-b1": "waiting"}
    after = {v: (results / v / "index.json").stat().st_mtime_ns for v in ("alpha", "beta")}
    assert after["alpha"] == before["alpha"] and after["beta"] > before["beta"]
    base = f"/api/v1/projects/{project}"
    events = {"id": "Overview.Events", "q": "brand_new"}
    assert client.get(f"{base}/variants/beta/table", params=events).json()["total"] == 1
    assert client.get(f"{base}/variants/alpha/table", params=events).json()["total"] == 0
    assert client.get(base).json()["status"] == "ready"
    assert not (settings.data_dir / "projects" / project / "update").exists()


def test_nothing_changed(client, upload, refresh):
    files = sample_files()
    project = upload(files)
    answer = refresh(project, files, most=0)
    assert answer["changed"] == 0 and "refreshed" not in answer["project"]
    assert set(states(answer).values()) == {"ready", "waiting"}


def test_the_same_files_sent_again_are_no_change(client, upload):
    """A page without checksums sends all of them."""
    files = sample_files()
    base = f"/api/v1/projects/{upload(files)}"
    update = client.post(f"{base}/update").json()["id"]
    sent = [("files", (name, data)) for name, data in files.items()]
    client.post(f"{base}/update/{update}/files", files=sent)
    answer = client.post(f"{base}/update/{update}/apply", json={"paths": list(files)}).json()
    assert answer["changed"] == 0 and answer["project"]["status"] == "ready"


def test_a_header_of_all_variants(client, upload, refresh):
    files = sample_files()
    project = upload(files)
    answer = refresh(project, {**files, STATIC: files[STATIC] + b"/* new */\n"}, most=1)
    assert states(answer) == {"alpha": "waiting", "beta": "waiting", "beta-b1": "waiting"}
    ready = client.get(f"/api/v1/projects/{project}").json()["variants"]
    assert [v["status"] for v in ready] == ["ready", "ready", "waiting"]


def test_files_and_variants_that_are_gone_or_new(client, upload, refresh, settings):
    files = sample_files()
    project = upload(files)
    less = {p: d for p, d in files.items() if "/ALPHA/" not in p}
    more = less | {p.replace("/ALPHA/", "/GAMMA/"): d for p, d in files.items() if "/ALPHA/" in p}
    refresh(project, more)
    found = client.get(f"/api/v1/projects/{project}").json()
    assert {v["id"]: v["status"] for v in found["variants"]} == {
        "beta": "ready", "beta-b1": "waiting", "gamma": "ready",
    }  # fmt: skip
    assert found["files"] == len(more)
    root = settings.data_dir / "projects" / project
    assert not list(root.rglob("ALPHA")) and not (root / "results" / "alpha").exists()


def test_a_folder_that_cannot_be_used_changes_nothing(client, upload):
    files = sample_files()
    base = f"/api/v1/projects/{upload(files)}"
    there = client.get(f"{base}/source").json()

    def attempt(sent, paths):
        update = client.post(f"{base}/update").json()["id"]
        if sent:
            path = f"{base}/update/{update}/files"
            client.post(path, files=[("files", (n, d)) for n, d in sent.items()])
        return client.post(f"{base}/update/{update}/apply", json={"paths": paths})

    answer = attempt({"main.c": b"int a;"}, ["main.c"])
    assert answer.status_code == 400 and "no generated configuration" in answer.json()["detail"]
    assert attempt({}, [*files, "gen/not_sent.c"]).status_code == 409
    assert attempt({"../up.c": b""}, [*files, "../up.c"]).status_code == 409
    inside = f"{STATIC}/inner.c"
    assert "also a folder" in attempt({inside: b""}, [*files, inside]).json()["detail"]
    assert client.get(f"{base}/source").json() == there
    assert client.get(base).json()["status"] == "ready"


def test_two_at_once_and_other_projects(client, wait, upload):
    base = f"/api/v1/projects/{upload(sample_files())}"
    first, second = (client.post(f"{base}/update").json()["id"] for _ in range(2))
    for name, status in ((first, 409), ("%2e%2e", 409), (second, 204)):
        answer = client.post(f"{base}/update/{name}/files", files=[("files", ("a.c", b""))])
        assert answer.status_code == status
    example = wait(client.post("/api/v1/projects/example").json()["id"])["id"]
    assert client.post(f"/api/v1/projects/{example}/update").status_code == 409


def test_an_upload_that_failed_can_be_corrected(client, wait, refresh):
    project = client.post("/api/v1/projects", json={"name": "Test"}).json()["id"]
    base = f"/api/v1/projects/{project}"
    client.post(f"{base}/files", files=[("files", ("main.c", b"int a;"))])
    client.post(f"{base}/start")
    assert wait(project)["status"] == "failed"
    refresh(project, sample_files())
    found = client.get(base).json()
    assert found["status"] == "ready" and not found["error"]
    assert [v["status"] for v in found["variants"]] == ["ready", "ready", "waiting"]


def test_a_folder_after_an_archive(client, wait, refresh):
    project = client.post("/api/v1/projects", json={"name": "Test"}).json()["id"]
    base = f"/api/v1/projects/{project}"
    client.post(f"{base}/files", files=[("files", ("code.zip", sample_zip()))])
    client.post(f"{base}/start")
    wait(project)
    assert refresh(project, sample_files(), most=0)["changed"] == 0
    # In a folder with another name, all files are new, and the variants are the same ones
    moved = {f"Work/{p}": d for p, d in sample_files().items()}
    refresh(project, moved)
    found = client.get(base).json()
    assert [(v["id"], v["status"]) for v in found["variants"]][:2] == [
        ("alpha", "ready"), ("beta", "ready"),
    ]  # fmt: skip


def test_a_review_mark_is_only_for_what_was_seen(client, upload, refresh):
    files = sample_files()
    one, two = upload(files), upload(changed(files, DEM, lambda t: t + "int a;\n"))
    query = {"a": "beta", "b": "beta", "other": two}

    def prints():
        found = client.get(f"/api/v1/projects/{one}/compare/files", params=query).json()
        return {f["name"]: f["print"] for f in found["files"]}

    first = prints()
    assert prints() == first and list(first) == [DEM]
    refresh(two, changed(files, DEM, lambda t: t + "int b;\n"), most=1)
    assert prints()[DEM] != first[DEM]
