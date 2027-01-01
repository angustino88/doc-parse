import io
import json
import tarfile
import zipfile

import openpyxl
import pytest
from docx import Document

from app import github, projects
from app.sample import sample_files, sample_zip


def new(client, name="Test"):
    return client.post("/api/v1/projects", json={"name": name}).json()["id"]


def send(client, project, files):
    return client.post(
        f"/api/v1/projects/{project}/files",
        files=[("files", (name, data)) for name, data in files],
    )


def start(client, wait, project):
    assert client.post(f"/api/v1/projects/{project}/start").status_code == 200
    return wait(project)


@pytest.fixture
def example(client, wait):
    project = wait(client.post("/api/v1/projects/example").json()["id"])
    assert project["status"] == "ready", project
    return project


def test_results_of_an_older_version_are_read_again(client, wait, settings, example):
    file = next(settings.data_dir.rglob("project.json"))
    project = json.loads(file.read_text())
    for variant in project["variants"]:
        variant |= {"format": 1}
    file.write_text(json.dumps(project))
    base = f"/api/v1/projects/{example['id']}"
    answer = client.get(f"{base}/variants/beta")
    assert answer.status_code == 404 and "older version" in answer.json()["detail"]
    assert client.get(f"{base}/compare", params={"a": "beta", "b": "alpha"}).status_code == 404
    client.post(f"{base}/read", json={"variants": ["beta"]})
    wait(example["id"])
    assert client.get(f"{base}/variants/beta").status_code == 200


def test_example_from_start_to_end(client, wait, example):
    states = {v["id"]: v["status"] for v in example["variants"]}
    assert states == {"alpha": "ready", "beta": "ready", "beta-b1": "waiting"}
    base = f"/api/v1/projects/{example['id']}"
    assert client.get(f"{base}/variants/beta-b1").status_code == 404
    client.post(f"{base}/read", json={"variants": ["beta-b1"]})
    assert all(v["status"] == "ready" for v in wait(example["id"])["variants"])

    index = client.get(f"{base}/variants/beta").json()
    assert index["summary"]["checks"]["failed"] == 0
    query = {"id": "CanIf.CanIf_TxPduGen_a", "q": "0x110"}
    found = client.get(f"{base}/variants/beta/table", params=query).json()
    assert [r["n"] for r in found["rows"]] == ["BrakePressure_1_Beta_OUT"]
    down = {"id": "CanIf.CanIf_TxPduGen_a", "sort": 6, "down": True, "limit": 1}
    assert client.get(f"{base}/variants/beta/table", params=down).json()["rows"][0]["p"] == 8
    hits = client.get(f"{base}/variants/beta/search", params={"q": "yawrate"}).json()
    assert hits["rows"] and hits["macros"]
    table = next(t for t in index["tables"] if t["symbol"] == "CanIf_TxPduGen_a")
    place = {"file": table["file"], "line": table["line"]}
    lines = client.get(f"{base}/variants/beta/source", params=place).json()
    assert "CanIf_TxPduGen_a" in lines["lines"][table["line"] - lines["first"]]
    place["file"] = "../project.json"
    assert client.get(f"{base}/variants/beta/source", params=place).status_code == 404
    difference = client.get(f"{base}/compare", params={"a": "alpha", "b": "beta"}).json()
    assert any(t["a"] is None for t in difference["tables"]) and difference["macros"]

    assert client.delete(base).status_code == 204
    assert client.get(base).status_code == 404


def test_an_object_and_what_is_connected_with_it(client, example):
    base = f"/api/v1/projects/{example['id']}/variants/beta"
    event = {"id": "Overview.Events", "row": 2}
    used = client.get(f"{base}/related", params=event).json()["used"]
    assert [(u["table"], u["column"]) for u in used] == [
        ("CanSM.CanSM_Network_Config_acst", "BusOffErrID")
    ]
    row = {"id": "Dem.Dem_EvtParam_32", "row": 3}
    objects = client.get(f"{base}/related", params=row).json()["objects"]
    name = "SteeringAngle_Timeout_3"
    assert objects == [{"table": "Overview.Events", "row": 2, "name": name}]

    places = client.get(f"{base}/places", params=event).json()
    lines = [line["text"] for f in places["files"] for line in f["lines"]]
    assert places["total"] == len(lines) and any("STEERINGANGLE_TIMEOUT_3" in t for t in lines)
    assert not any("Timeout_39" in t for t in lines)
    assert {f["file"].rpartition("/")[2] for f in places["files"]} >= {"Dem_DDL.csv", "FiM_Cfg.c"}
    for path in ("related", "places"):
        for wrong in ({"id": "Overview.Events", "row": 9999}, {"id": "None", "row": 0}):
            assert client.get(f"{base}/{path}", params=wrong).status_code == 404


def test_documents(client, example):
    base = f"/api/v1/projects/{example['id']}/variants/beta/export"
    book = openpyxl.load_workbook(io.BytesIO(client.get(f"{base}/xlsx").content))
    assert all(len(name) <= 31 for name in book.sheetnames)
    sheet = book["CanIf_TxPduGen_a"]
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[2][:2] == (1, "BrakePressure_1_Beta_OUT")
    assert rows[2][rows[0].index("TxPduCanId")] == 0x110

    events = list(book["Diagnostic events"].iter_rows(values_only=True))
    assert "Dem_Cfg_DtcId.h, Dem_MapEventIdToDtcId (same number)" in events[0]
    assert not any(".csv" in str(text) for text in events[0])
    assert events[3][:3] == (2, "BrakePressure_OpenLoad_2", 2)

    data = json.loads(client.get(f"{base}/json?modules=CanIf").content)
    assert list(data["modules"]) == ["CanIf"]
    assert data["modules"]["CanIf"]["defines"] and data["links"]

    document = Document(io.BytesIO(client.get(f"{base}/docx").content))
    heads = [p.text for p in document.paragraphs if p.style.name.startswith("Heading")]
    assert "CanIf_TxPduGen_a" in heads and "Checks" in heads
    assert len(document.tables) > 20


def test_zip_and_folder_give_the_same(client, wait):
    one, two = new(client), new(client)
    assert send(client, one, [("code.zip", sample_zip())]).status_code == 200
    files = [(f"Top/{name}", data) for name, data in sample_files().items()]
    send(client, two, files[:10])
    send(client, two, files[10:])
    results = [start(client, wait, p)["variants"] for p in (one, two)]
    assert [v["summary"] for v in results[0] if "summary" in v] == [
        v["summary"] for v in results[1] if "summary" in v
    ]


def test_tar_and_bad_names(client, wait, settings):
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name, data in [*sample_files().items(), ("../../outside.c", b"int a;")]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("gen/link.c")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        archive.addfile(link)
    project = new(client)
    send(client, project, [("code.tgz", packed.getvalue()), ("../up.c", b"x")])
    assert start(client, wait, project)["status"] == "ready"
    assert not list(settings.data_dir.rglob("outside.c"))
    assert not list(settings.data_dir.rglob("up.c"))
    assert not list(settings.data_dir.rglob("link.c"))


def test_archive_that_unpacks_to_too_much(client, wait, settings, monkeypatch):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("gen/a/CanIf_PBcfg.c", b" " * 3_000_000)
    monkeypatch.setattr(settings, "max_file_bytes", 1_000_000)
    project = new(client)
    send(client, project, [("code.zip", packed.getvalue())])
    done = start(client, wait, project)
    assert done["status"] == "failed" and "too large" in done["error"]


def test_uploads_without_a_configuration(client, wait):
    project = new(client)
    send(client, project, [("main.c", b"int main(void) { return 0; }")])
    assert "no generated configuration" in start(client, wait, project)["error"]
    project = new(client)
    send(client, project, [("broken.zip", b"PK nothing")])
    assert "cannot be unpacked" in start(client, wait, project)["error"]


def test_other_pages_are_refused(client):
    evil = {"Origin": "http://evil.example"}
    assert client.post("/api/v1/projects", json={"name": "a"}, headers=evil).status_code == 403
    assert client.get("/api/v1/projects", headers={"Host": "evil.example"}).status_code == 400
    own = {"Origin": "http://localhost"}
    assert client.post("/api/v1/projects", json={"name": "a"}, headers=own).status_code == 200


def test_a_repository_is_read_in_two_steps(client, monkeypatch):
    asked, kept = [], []
    monkeypatch.setattr(github, "look", lambda *given: asked.append(given) or {"name": "x"})
    monkeypatch.setattr(
        client.app.state.work, "start",
        lambda id, **given: kept.append((id, given["tokens"])) or projects.load(id),
    )  # fmt: skip
    secrets = {"token": " a ", "tokens": [{"address": "github.com/b/c", "token": "b "}]}
    tokens = github.Tokens("a", (("github.com/b/c", "b"),))
    link = "https://bitbucket.org/owner/name/src/feature/x/DemoEcu/bsw"
    answer = client.post("/api/v1/repository", json={"address": link, "ref": "v1", **secrets})
    assert answer.json() == {"name": "x"} and asked == [(link, "v1", tokens)]

    body = {"address": link, "ref": "v1", "commit": "c" * 40, "folders": ["a/gen/B"], **secrets}
    answer = client.post("/api/v1/projects/github", json=body | {"missing": ["libs"]})
    assert answer.status_code == 200, answer.text
    assert kept == [(answer.json()["id"], tokens)] and answer.json()["name"] == "name"
    assert projects.load(kept[0][0])["source"] == {
        "kind": "github", "address": "https://bitbucket.org/owner/name", "ref": "v1",
        "commit": "c" * 40, "folders": ["a/gen/B"], "missing": ["libs"],
    }  # fmt: skip
    answer = client.post("/api/v1/projects/github", json=body | {"name": " Brake "})
    assert answer.json()["name"] == "Brake"
    for wrong in ({"commit": "--help"}, {"folders": []}):
        assert client.post("/api/v1/projects/github", json=body | wrong).status_code == 422


def test_looking_into_a_repository_needs_a_login(server):
    answer = server.post("/api/v1/repository", json={"address": "owner/name"})
    assert answer.status_code == 401


def test_the_neighbours_of_an_object_for_the_graph(client, example):
    base = f"/api/v1/projects/{example['id']}/variants/beta"

    def neighbours(id, row):
        found = client.get(f"{base}/neighbours", params={"id": id, "row": row}).json()
        assert found["total"] == len(found["links"])
        return {(n["table"], n["name"] or n["index"]): n for n in found["links"]}

    event = neighbours("Overview.Events", 2)
    dtc, function = "Overview.DTCs", "Overview.Functions"
    assert {(key[0], n["label"], n["away"]) for key, n in event.items()} == {
        (dtc, "sets", True),
        (function, "blocks", True),
        ("CanSM.CanSM_Network_Config_acst", "BusOffErrID", False),
    }
    # From the other end, it is the same arrow
    row = event[function, "Fid_GearState"]["row"]
    blocked = neighbours(function, row)
    assert len(blocked) == event[function, "Fid_GearState"]["others"] + 1
    back = blocked["Overview.Events", "SteeringAngle_Timeout_3"]
    assert (back["label"], back["away"]) == ("blocks", False)

    # The PDU between a message and its signals is left out, and the controller knows its messages
    message = neighbours("Overview.CAN_receive", 0)
    kinds = {"CanIf.CanIf_CtrlGen_a", "Overview.Signals"}
    assert {table for table, _ in message} == kinds
    controller = next(n for n in message.values() if n["table"] != "Overview.Signals")
    assert ("Overview.CAN_receive", "EngineSpeed_1_Beta_IN") in neighbours(
        controller["table"], controller["row"]
    )
    wrong = {"id": "Overview.Events", "row": 9999}
    assert client.get(f"{base}/neighbours", params=wrong).status_code == 404

    links = client.get(f"{base}/modules/links").json()
    assert {(n["from"], n["to"]) for n in links} >= {("CanIf", "PduR"), ("FiM", "Dem")}
    assert all(n["count"] > 0 and n["from"] != n["to"] for n in links)
    assert all(n["count"] == sum(t["count"] for t in n["tables"]) for n in links)


def test_the_way_between_two_objects(client, example):
    base = f"/api/v1/projects/{example['id']}/variants/beta"

    def way(start, end):
        query = {"id": start[0], "row": start[1], "to": end[0], "to_row": end[1]}
        return client.get(f"{base}/way", params=query)

    event, function = ("Overview.Events", 2), ("Overview.Functions", 7)
    (step,) = way(event, function).json()["steps"]
    assert (step["name"], step["label"], step["away"]) == ("Fid_GearState", "blocks", True)
    # Two events of one DTC: the second arrow is the other way round
    steps = way(("Overview.DTCs", 0), function).json()["steps"]
    assert steps[0]["table"] == "Overview.Events" and steps[-1]["name"] == "Fid_GearState"
    assert (steps[0]["label"], steps[0]["away"]) == ("sets", False)
    assert way(event, event).json()["steps"] == []
    none = way(event, ("Overview.NVRAM_blocks", 0)).json()
    assert (none["steps"], none["stopped"], none["to"]["row"]) == ([], False, 0)
    assert way(event, ("Overview.Functions", 9999)).status_code == 404
