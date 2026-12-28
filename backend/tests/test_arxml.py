"""Changes of ARXML files: only what changes is another one, and nothing is lost on the way."""

import difflib
import io
import re
import zipfile

import pytest

from app.arxml.document import Changes, Document, Fresh, NotReadable, Patterns
from app.sample import sample_files

CFG = "DemoEcu/bsw/cfg"
COM, CANIF, ECUC, PDUR = (
    f"{CFG}/{m}/{m}_EcucValues.arxml" for m in ("Com", "CanIf", "EcuC", "PduR")
)
SIGNAL, IPDU = "Com/ComConfig/ComSignal", "Com/ComConfig/ComIPdu"


@pytest.fixture
def arxml(client, upload):
    """The example, and what can be done with it."""

    class Arxml:
        def __init__(self, files=None):
            self.project = upload(files or sample_files())
            self.base = f"/api/v1/projects/{self.project}/arxml"

        def get(self, path="", /, **query):
            answer = client.get(self.base + path, params=query)
            assert answer.status_code == 200, answer.text
            return answer.json()

        def rows(self, kind, **query):
            return self.get("/rows", kind=kind, **query)["rows"]

        def row(self, kind, name, **query):
            return next(r for r in self.rows(kind, **query) if r["name"] == name)

        def change(self, action, *rows, status=200, **more):
            targets = [{k: r[k] for k in ("file", "print", "number")} for r in rows]
            body = {"action": action, "targets": targets, **more}
            answer = client.post(self.base, json=body)
            assert answer.status_code == status, answer.text
            return answer.json()

        def post(self, path, /, status=204, **body):
            answer = client.post(self.base + path, json=body)
            assert answer.status_code == status, answer.text
            return answer.json() if answer.content else None

        def file(self, path):
            return client.get(f"{self.base}/file", params={"path": path}).content

        def states(self):
            return {f["path"]: f["state"] for f in self.get()["files"] if f["state"] != "same"}

    return Arxml


def lines(before: bytes, after: bytes) -> tuple[list[str], list[str]]:
    """What is gone and what is new, line by line."""
    found = list(difflib.ndiff(before.decode().split("\n"), after.decode().split("\n")))
    return tuple([d[2:].strip() for d in found if d[0] == sign] for sign in "-+")


def test_a_value_changes_and_no_other_byte(arxml):
    one, before = arxml(), sample_files()[COM]
    row = one.row(SIGNAL, "BrakeActive_CAN1")
    assert row["values"]["ComBitPosition"] == ["16"]
    answer = one.change("set", row, values={"ComBitPosition": ["20"]})
    [change] = answer["changes"]
    assert (change["state"], change["name"]) == ("changed", "BrakeActive_CAN1")
    assert change["values"] == [{"column": "ComBitPosition", "a": ["16"], "b": ["20"]}]
    after = one.file(COM)
    assert len(after) == len(before)
    assert lines(before, after) == (["<VALUE>16</VALUE>"], ["<VALUE>20</VALUE>"])
    assert one.states() == {COM: "changed"}
    now = one.row(SIGNAL, "BrakeActive_CAN1")
    assert (now["state"], now["changed"]) == ("changed", ["ComBitPosition"])


def test_a_dry_change_only_says_what_would_happen(arxml):
    one = arxml()
    row = one.row(SIGNAL, "BrakeActive_CAN1")
    answer = one.change("set", row, values={"ComBitPosition": ["20"]}, dry=True)
    assert answer["total"] == 1 and not answer["done"] and one.states() == {}


def test_several_at_once(arxml):
    one = arxml()
    rows = one.rows(SIGNAL)
    assert one.change("set", *rows, values={"ComSignalInitValue": ["7"]})["total"] == len(rows)
    assert {r["values"]["ComSignalInitValue"][0] for r in one.rows(SIGNAL)} == {"7"}
    assert len(one.get()["steps"]) == 1


@pytest.mark.parametrize(("column", "text"), [
    ("ComBitPosition", "ten"), ("ComBitPosition", ""), ("ComBitPosition", "1.5"),
    ("ComNothing", "1"),
])  # fmt: skip
def test_wrong_values_are_refused(arxml, column, text):
    one = arxml()
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={column: [text]}, status=400)
    assert one.states() == {}


def test_a_reference_to_nothing_gets_a_note(arxml):
    one = arxml()
    row = one.row(IPDU, "WheelSpeed_CAN1_IPdu")
    to = "/Demo/EcuC/EcucPduCollection/Nothing"
    answer = one.change("set", row, values={"ComPduIdRef": [to]}, dry=True)
    assert to in answer["notes"][0]
    # Of a module that is not here, nobody can say it
    answer = one.change("set", row, values={"ComPduIdRef": ["/Demo/Other/Thing"]}, dry=True)
    assert answer["notes"] == []


def test_more_and_fewer_values(arxml):
    one, before = arxml(), sample_files()[COM]
    row = one.row(IPDU, "WheelSpeed_CAN1_IPdu")
    refs = row["values"]["ComIPduSignalRef"]
    more = [*refs, "/Demo/Com/ComConfig/YawRate_CAN1"]
    one.change("set", row, values={"ComIPduSignalRef": more})
    gone, new = lines(before, one.file(COM))
    assert gone == [] and len(new) == 4 and any("/YawRate_CAN1<" in n for n in new)
    row = one.row(IPDU, "WheelSpeed_CAN1_IPdu")
    assert row["values"]["ComIPduSignalRef"] == more
    one.change("set", row, values={"ComIPduSignalRef": refs})
    assert one.file(COM) == before and one.states() == {}


def test_a_new_name_goes_into_all_files(arxml):
    one = arxml()
    row = one.row("EcuC/EcucPduCollection/Pdu", "WheelSpeed_CAN1_CanIf2PduR")
    answer = one.change("rename", row, name="Wheels")
    assert answer["files"] == [CANIF, ECUC, PDUR]
    assert {c["state"] for c in answer["changes"]} == {"renamed", "changed"}
    for file in (CANIF, ECUC, PDUR):
        assert b"WheelSpeed_CAN1_CanIf2PduR" not in one.file(file)
    path = "/Demo/EcuC/EcucPduCollection/Wheels"
    found = one.get("/container", path=path)
    assert found["uses_total"] == 2 and {u["file"] for u in found["uses"]} == {CANIF, PDUR}
    # A step with three files is taken back at once
    one.post("/undo", step=one.get()["steps"][0]["id"])
    assert one.states() == {} and one.file(PDUR) == sample_files()[PDUR]


def test_a_name_that_begins_the_same_is_another_one(arxml):
    files = sample_files()
    files[COM] = files[COM].replace(b"BrakeActive_CAN1", b"YawRate_CAN1_Valid")
    one = arxml(files)
    one.change("rename", one.row(SIGNAL, "YawRate_CAN1"), name="Yaw")
    refs = one.row(IPDU, "BrakePressure_CAN1_IPdu")["values"]["ComIPduSignalRef"]
    assert [r.rpartition("/")[2] for r in refs] == [
        "BrakePressure_CAN1",
        "YawRate_CAN1_Valid",
        "Yaw",
    ]


@pytest.mark.parametrize(
    "name", ["", "1st", "with space", "a/b", "WheelSpeed_CAN1_IPdu", "x" * 129, "<x>"]
)
def test_names_that_cannot_be(arxml, name):
    one = arxml()
    one.change("rename", one.row(IPDU, "BrakePressure_CAN1_IPdu"), name=name, status=400)
    one.change("copy", one.row(IPDU, "BrakePressure_CAN1_IPdu"), name=name, status=400)
    assert one.states() == {}


def test_a_copy_with_all_that_is_inside(arxml):
    one, before = arxml(), sample_files()[COM]
    row = one.row(IPDU, "EngineSpeed_CAN1_IPdu")
    answer = one.change("copy", row, name="EngineSpeed_CAN2_IPdu")
    assert [(c["state"], c["name"], c["inside"]) for c in answer["changes"]] == [
        ("new", "EngineSpeed_CAN2_IPdu", 3)
    ]
    after = one.file(COM)
    gone, _new = lines(before, after)
    assert gone == []
    ids = re.findall(rb'UUID="([^"]*)"', after)
    assert len(ids) == len(set(ids))
    new = one.row(IPDU, "EngineSpeed_CAN2_IPdu")
    assert new["values"] == row["values"] and new["state"] == "new"
    # It is indented as the one that it is a copy of
    starts = re.findall(
        rb"\n( *)<ECUC-CONTAINER-VALUE[^>]*>\r\n *<SHORT-NAME>EngineSpeed_CAN[12]_IPdu<", after
    )
    assert len(starts) == 2 and starts[0] == starts[1]


def test_references_inside_of_a_copy_stay_inside(arxml):
    one = arxml()
    row = one.row("CanIf/CanIfInitCfg", "CanIfInitCfg")
    one.change("copy", row, name="Second")
    [buffer] = one.rows("CanIf/CanIfInitCfg/CanIfBufferCfg", under="/Demo/CanIf/Second")
    assert buffer["values"]["CanIfBufferHthRef"] == ["/Demo/CanIf/Second/HohCfg/Hth_CAN1"]


def test_delete_with_and_without_the_references(arxml):
    one, before = arxml(), sample_files()[COM]
    row = one.row(SIGNAL, "YawRate_CAN1")
    kept = one.change("delete", row, dry=True)
    assert [c["state"] for c in kept["changes"]] == ["gone"]
    one.change("delete", row, references=True)
    after = one.file(COM)
    assert b"YawRate" not in after and lines(before, after)[1] == []
    assert b"\r\n\r\n" not in after  # no empty line is left
    assert len(one.row(IPDU, "BrakePressure_CAN1_IPdu")["values"]["ComIPduSignalRef"]) == 2


def test_a_new_container(arxml):
    one = arxml()
    parent = one.row("Com/ComConfig", "ComConfig")
    values = {"ComBitPosition": ["40"], "ComSignalType": ["UINT8"]}
    one.change("new", parent, kind=SIGNAL, name="Fresh", values=values)
    assert one.row(SIGNAL, "Fresh")["values"] == values
    gone, new = lines(sample_files()[COM], one.file(COM))
    assert gone == [] and new[0].startswith("<ECUC-CONTAINER-VALUE>")
    one.change("new", parent, kind="Com/ComConfig/ComNothing", name="A", status=409)
    parent = one.row("Com/ComConfig", "ComConfig")
    one.change("new", parent, kind="Com/ComConfig/ComNothing", name="A", status=404)


def test_somebody_else_was_faster(arxml):
    one = arxml()
    row = one.row(SIGNAL, "YawRate_CAN1")
    one.change("set", row, values={"ComBitSize": ["13"]})
    one.change("set", row, values={"ComBitSize": ["14"]}, status=409)
    assert one.row(SIGNAL, "YawRate_CAN1")["values"]["ComBitSize"] == ["13"]


def test_the_way_over_the_build_tool(arxml, refresh):
    """Change it here, write it to the PC, generate the code, and refresh."""
    one, files = arxml(), sample_files()
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": ["13"]})
    [entry] = [f for f in one.get()["files"] if f["path"] == COM]
    assert len(entry["expected"]) == 1 and not entry["saved"]
    one.post("/saved", files={COM: entry["sum"]})
    first = one.file(COM)
    # Changed again before the refresh: what was saved is no conflict
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": ["14"]})
    answer = refresh(one.project, {**files, COM: first})
    assert answer["changed"] == 1 and one.states() == {COM: "changed"}
    assert one.get("/changes")["changes"][0]["values"][0] == {
        "column": "ComBitSize", "a": ["13"], "b": ["14"],
    }  # fmt: skip
    refresh(one.project, {**files, COM: one.file(COM)})
    assert one.states() == {} and one.get()["steps"] == []


def test_a_conflict(arxml, refresh):
    one, files = arxml(), sample_files()
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": ["13"]})
    other = files[COM].replace(b"<VALUE>SINT16</VALUE>", b"<VALUE>SINT32</VALUE>")
    refresh(one.project, {**files, COM: other})
    assert one.states() == {COM: "conflict"}
    one.post("/keep", path=COM)
    assert one.states() == {COM: "changed"}
    assert one.get("/changes")["changes"][0]["values"] == [
        {"column": "ComBitSize", "a": ["12"], "b": ["13"]},
        {"column": "ComSignalType", "a": ["SINT32"], "b": ["SINT16"]},
    ]
    one.post("/discard", path=COM)
    assert one.states() == {} and one.file(COM) == other


def test_taken_back_after_it_was_saved(arxml):
    """The PC has the change, so the file from before has to be written again."""
    one = arxml()
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": ["13"]})
    sum = next(f["sum"] for f in one.get()["files"] if f["path"] == COM)
    one.post("/saved", files={COM: sum})
    one.post("/undo", step=one.get()["steps"][0]["id"])
    [entry] = [f for f in one.get()["files"] if f["path"] == COM]
    assert entry["state"] == "changed" and sum in entry["expected"] and not entry["saved"]
    assert one.file(COM) == sample_files()[COM]
    one.post("/saved", files={COM: entry["sum"]})
    assert one.states() == {}


def test_only_the_last_step_is_taken_back(arxml):
    one = arxml()
    for size in ("13", "14"):
        one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": [size]})
    last, first = one.get()["steps"]
    one.post("/undo", step=first["id"], status=409)
    one.post("/undo", step=last["id"])
    assert one.row(SIGNAL, "YawRate_CAN1")["values"]["ComBitSize"] == ["13"]


def test_the_download_has_the_changed_files(arxml, client):
    one = arxml()
    one.change("set", one.row(SIGNAL, "YawRate_CAN1"), values={"ComBitSize": ["13"]})
    data = client.get(f"{one.base}/download").content
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == [COM] and archive.read(COM) == one.file(COM)


def test_variants_with_the_same_names_are_kept_apart(arxml):
    files = sample_files()
    for path in (COM, CANIF, ECUC, PDUR):
        data = files.pop(path)
        for variant in ("A", "B"):
            files[path.replace("/cfg/", f"/cfg/{variant}/")] = data
    one, scope = arxml(files), f"{CFG}/A"
    assert len(one.rows(SIGNAL)) == 2 * len(one.rows(SIGNAL, scope=scope))
    row = one.row(SIGNAL, "YawRate_CAN1", scope=scope)
    one.change("rename", row, name="Yaw", scope=scope)
    assert one.states() == {COM.replace("/cfg/", "/cfg/A/"): "changed"}


def test_only_arxml_and_no_code_yet(client, wait, refresh):
    files = {p: d for p, d in sample_files().items() if p.startswith(CFG)}
    project = client.post("/api/v1/projects", json={"name": "New"}).json()["id"]
    sent = [("files", (name, data)) for name, data in files.items()]
    client.post(f"/api/v1/projects/{project}/files", files=sent)
    client.post(f"/api/v1/projects/{project}/start")
    assert wait(project)["status"] == "ready" and wait(project)["variants"] == []
    assert client.get(f"/api/v1/projects/{project}/arxml").json()["kinds"]
    # Then the build tool makes the code
    refresh(project, sample_files())
    assert [v["status"] for v in wait(project)["variants"]][:2] == ["ready", "ready"]


def test_who_can_only_view_changes_nothing(arxml, client, sign_in):
    one, bob = arxml(), sign_in("Bob")
    assert bob.get(one.base).status_code == 404
    client.put(f"/api/v1/projects/{one.project}/shared", json={"shared": True})
    assert bob.get(one.base).status_code == 200
    row = one.row(SIGNAL, "YawRate_CAN1")
    target = {k: row[k] for k in ("file", "print", "number")}
    body = {"action": "set", "targets": [target], "values": {"ComBitSize": ["1"]}}
    assert bob.post(one.base, json=body).status_code == 403
    for path, more in (("undo", {"step": "a"}), ("discard", {"path": ""}), ("keep", {"path": COM}),
                       ("saved", {"files": {}})):  # fmt: skip
        assert bob.post(f"{one.base}/{path}", json=more).status_code == 403
    for path in ("sheet", "network"):
        sent = {"file": ("a.csv", b"Name")}
        assert bob.post(f"{one.base}/{path}", files=sent).status_code == 403


def test_earlier_versions_stay_as_they_are(arxml, refresh, client):
    one, files = arxml(), sample_files()
    before = refresh(one.project, {**files, COM: files[COM].replace(b"SINT16", b"SINT32")})[
        "before"
    ]
    base = f"/api/v1/projects/{before}/arxml"
    found = client.get(base).json()
    assert found["old"] and all(f["state"] == "same" for f in found["files"])
    row = client.get(f"{base}/rows", params={"kind": SIGNAL}).json()["rows"][0]
    target = {k: row[k] for k in ("file", "print", "number")}
    body = {"action": "delete", "targets": [target]}
    assert client.post(base, json=body).status_code == 409


# One file, without the server


def change(data: bytes, work) -> bytes:
    document = Document(data)
    changes = Changes(document)
    work(document, changes)
    return changes.result(Patterns([document]))


SMALL = (
    b'<?xml version="1.0"?><AUTOSAR><AR-PACKAGE><SHORT-NAME>P</SHORT-NAME><ELEMENTS>'
    b"<ECUC-MODULE-CONFIGURATION-VALUES><SHORT-NAME>M</SHORT-NAME>"
    b"<DEFINITION-REF>/D/M</DEFINITION-REF><CONTAINERS>"
    b"<ECUC-CONTAINER-VALUE><SHORT-NAME>A</SHORT-NAME><DEFINITION-REF>/D/M/K</DEFINITION-REF>"
    b"PARTS</ECUC-CONTAINER-VALUE>"
    b"<ECUC-CONTAINER-VALUE><SHORT-NAME>B</SHORT-NAME><DEFINITION-REF>/D/M/K</DEFINITION-REF>"
    b"<PARAMETER-VALUES><ECUC-TEXTUAL-PARAM-VALUE><DEFINITION-REF>/D/M/K/T</DEFINITION-REF>"
    b"<VALUE>a &amp; b &#65;</VALUE></ECUC-TEXTUAL-PARAM-VALUE></PARAMETER-VALUES>"
    b"</ECUC-CONTAINER-VALUE></CONTAINERS></ECUC-MODULE-CONFIGURATION-VALUES></ELEMENTS>"
    b"</AR-PACKAGE></AUTOSAR>"
)


@pytest.mark.parametrize("parts", [
    b"", b"<PARAMETER-VALUES/>", b"<PARAMETER-VALUES></PARAMETER-VALUES>",
    b"<!-- <PARAMETER-VALUES> --><PARAMETER-VALUES><ECUC-TEXTUAL-PARAM-VALUE>"
    b"<DEFINITION-REF>/D/M/K/T</DEFINITION-REF><VALUE/></ECUC-TEXTUAL-PARAM-VALUE></PARAMETER-VALUES>",
])  # fmt: skip
def test_a_file_without_lines(parts):
    data = SMALL.replace(b"PARTS", parts)
    after = change(data, lambda d, c: c.set(d.containers[1], "T", ["x < y"]))
    document = Document(after)
    assert [c.text("T") for c in document.containers[1:]] == ["x < y", "a & b A"]
    assert b"\n" not in after and b"<VALUE>x &lt; y</VALUE>" in after


def test_other_encodings_and_signs():
    data = SMALL.replace(b"PARTS", b"").replace(b'"1.0"?', b'"1.0" encoding="ISO-8859-1"?')
    data = data.replace(b"a &amp; b", b"\xfc")
    after = change(data, lambda d, c: c.set(d.containers[1], "T", ["\xe4 \u20ac"]))
    assert b"<VALUE>\xe4 &#8364;</VALUE>" in after
    assert [c.text("T") for c in Document(after).containers[1:]] == ["\xe4 \u20ac", "\xfc A"]


@pytest.mark.parametrize("data", [
    b"", b"<a>", b"\xff\xfe<\x00a\x00", b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>',
    b'<x:AUTOSAR xmlns:x="u"><x:ECUC-MODULE-CONFIGURATION-VALUES/></x:AUTOSAR>',
])  # fmt: skip
def test_files_that_cannot_be_read(data):
    with pytest.raises(NotReadable):
        Document(data)


def test_one_broken_file_does_not_hide_the_others(arxml):
    files = sample_files()
    files[f"{CFG}/broken.arxml"] = b"<AUTOSAR>"
    one = arxml(files)
    assert [f["path"] for f in one.get()["files"] if f["problem"]] == [f"{CFG}/broken.arxml"]
    assert one.rows(SIGNAL)


def test_deleting_and_adding_in_the_same_place():
    def work(document, changes):
        module, _a, b = document.containers
        changes.remove(b)
        changes.add(module, Fresh("", "/P/M/C", "M/K", {"T": ["1"]}))

    document = Document(change(SMALL.replace(b"PARTS", b""), work))
    assert [c.name for c in document.containers] == ["M", "A", "C"]


# Diagnostics and memory: containers in containers, and references from one module to another


EVENT, INHIBIT = "Dem/DemConfigSet/DemEventParameter", "FiM/FiMConfigSet/FiMInhibitionConfiguration"


def test_an_event_has_its_new_name_in_fim_too(arxml):
    one = arxml()
    row = one.rows(EVENT)[0]
    plan = one.change("rename", row, name="Other_Event")
    assert {(c["state"], c["kind"]) for c in plan["changes"]} == {
        ("renamed", EVENT), ("changed", INHIBIT),
    }  # fmt: skip
    assert one.rows(INHIBIT)[0]["values"]["FiMInhEventRef"] == [
        "/Demo/Dem/DemConfigSet/Other_Event"
    ]
    assert set(one.states()) == {f"{CFG}/{m}/{m}_EcucValues.arxml" for m in ("Dem", "FiM")}


@pytest.mark.parametrize(("kind", "inside"), [
    (EVENT, 2), ("NvM/NvMBlockDescriptor", 2), ("Dcm/DcmConfigSet/DcmDsp/DcmDspDid", 1),
    ("Dcm/DcmConfigSet/DcmDsp/DcmDspDidInfo", 1), ("FiM/FiMConfigSet/FiMFID", 0),
])  # fmt: skip
def test_a_copy_has_all_that_is_inside(arxml, kind, inside):
    one = arxml()
    row = one.rows(kind)[0]
    [change] = one.change("copy", row, name="A_Copy")["changes"]
    assert (change["state"], change["inside"]) == ("new", inside)
    assert one.row(kind, "A_Copy")["values"] == row["values"]


def test_an_address_with_an_ampersand(arxml):
    one = arxml()
    row = one.rows("NvM/NvMBlockDescriptor")[0]
    assert row["values"]["NvMRamBlockDataAddress"] == ["&Demo_Ram_1"]
    one.change("set", row, values={"NvMRamBlockDataAddress": ["&Other_Ram"]})
    assert b"<VALUE>&amp;Other_Ram</VALUE>" in one.file(row["file"])
