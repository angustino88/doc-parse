import re

import pytest

from app.sample import sample_files

DEM = "Dem_Cfg_Events_DataStructures.c"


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


def changed(files, end, change):
    """The files, with one of the variant BETA changed."""
    path = next(p for p in files if p.endswith(f"BETA/{end}"))
    text = change(files[path].decode())
    assert text != files[path].decode()
    return {**files, path: text.encode()}


def ask(client, one, two, path="", **params):
    query = {"a": "beta", "b": "beta", "other": two, **params}
    answer = client.get(f"/api/v1/projects/{one}/compare{path}", params=query)
    assert answer.status_code == 200, answer.text
    return answer.json()


def kinds(answer):
    return {o["id"].removeprefix("Overview."): o for o in answer["objects"]}


def counts(kind):
    return [kind[state] for state in ("changed", "new", "gone", "same")]


def test_two_uploads(client, upload):
    files = sample_files()
    # Another priority of the event 3, which is behind its /* name */
    line = re.compile(r".*/\* SteeringAngle_Timeout_3 \*/")
    other = lambda m: m[0].replace("(2&0xFu) << 22", "(9&0xFu) << 22")  # noqa: E731
    more = changed(files, DEM, lambda t: line.sub(other, t))
    one, two = upload(files), upload(more)
    answer = ask(client, one, two)
    assert counts(kinds(answer)["Events"]) == [1, 0, 0, 54]
    assert all(counts(k)[:3] == [0, 0, 0] for name, k in kinds(answer).items() if name != "Events")
    found = ask(client, one, two, "/objects", id="Overview.Events")
    assert found["total"] == 1
    row = found["rows"][0]
    assert (row["name"], row["a"], row["b"]) == ("SteeringAngle_Timeout_3", 2, 2)
    assert row["changes"] == [
        {"symbol": "Dem_EvtParam_32", "name": "data2.EventPriority", "a": "2", "b": "9"}
    ]
    for query, total in (({"q": "priority 9"}, 1), ({"q": "yaw"}, 0), ({"state": "new"}, 0)):
        assert ask(client, one, two, "/objects", id="Overview.Events", **query)["total"] == total


def test_a_report_that_was_not_uploaded_is_no_change(client, upload):
    files = sample_files()
    less = {p: d for p, d in files.items() if not p.endswith("Dem_DDL.csv")}
    events = kinds(ask(client, upload(files), upload(less)))["Events"]
    assert counts(events) == [0, 0, 0, 55]
    assert events["missing"] == [{"symbol": "Dem_DDL", "only": "a"}]


def test_variants_with_other_events(client, wait):
    project = wait(client.post("/api/v1/projects/example").json()["id"])["id"]
    query = {"a": "alpha", "b": "beta"}
    answer = client.get(f"/api/v1/projects/{project}/compare", params=query).json()
    changes, new, gone, same = counts(kinds(answer)["Events"])
    assert (changes + gone + same, changes + new + same) == (40, 55)
    path = f"/api/v1/projects/{project}/compare/objects"
    signals = client.get(path, params={**query, "id": "Overview.Signals", "limit": 1000}).json()
    names = {c["name"] for row in signals["rows"] for c in row["changes"]}
    assert "I-PDU" in names and "Direction" not in names
    wrong = {**query, "id": "Dem.Dem_DDL"}
    assert client.get(path, params=wrong).status_code == 404
    assert client.get(path, params={**query, "id": "x", "other": "none"}).status_code == 404


def test_an_event_that_moves_the_others(client, upload):
    """A new event at the start: all others get another number, and nothing else."""
    # Without the files where this number is written once more for each event
    ends = ("Dem_DDL.csv", "Dem_Debounce.csv", "FiM_Cfg.c")
    files = {p: d.replace(b"\r\n", b"\n") for p, d in sample_files().items()}
    files = {p: d for p, d in files.items() if not p.endswith(ends)}

    def number(text):
        moved = re.sub(
            r"(DemConf_DemEventParameter_\w+ +)(\d+)", lambda m: f"{m[1]}{int(m[2]) + 1}", text
        )
        return f"#define DemConf_DemEventParameter_Brand_New   1u\n{moved}"

    def second_row(text, array, row):
        head = rf"({array}\[[^\]]*\] =[ \\]*\n{{+[ \\]*\n.*\n)"
        return re.sub(head, lambda m: f"{m[1]}{row}\n", text)

    more = changed(files, "Dem_Cfg_EventId.h", number)
    for array, row in (("Dem_EvtParam_16", "{ 1u },"), ("Dem_EvtParam_32", "{ 0, 0 },")):
        more = changed(more, DEM, lambda t, a=array, r=row: second_row(t, a, r))
    row = ",DemConf_DemDTCClass_DTC_BrakePressure_2 \\"
    more = changed(more, "Dem_Cfg_DtcId.h", lambda t: second_row(t, "Dem_MapEventIdToDtcId", row))
    one, two = upload(files), upload(more)
    found = ask(client, one, two, "/objects", id="Overview.Events")["rows"]
    assert [(r["name"], r["state"]) for r in found] == [("Brand_New", "new")]
    # The DTC of the new event has one event more
    dtcs = ask(client, one, two, "/objects", id="Overview.DTCs")["rows"]
    assert [(r["name"], {c["name"] for c in r["changes"]}) for r in dtcs] == [
        ("DTC_BrakePressure_2", {"Events", "Number of events"})
    ]
