"""NVRAM blocks, DIDs and routines, each kind from one list, and all attributes of Dcm and NvM."""

import csv
import io

import pytest
from openpyxl import load_workbook
from test_arxml import CFG, arxml  # noqa: F401

from app.arxml import standard
from app.arxml.lists import LISTS
from app.sample import _box, _values_file, sample_files

DCM, NVM = (f"{CFG}/{m}/{m}_EcucValues.arxml" for m in ("Dcm", "NvM"))
DSP = "/Demo/Dcm/DcmConfigSet/DcmDsp"
IN_DSP = "Dcm/DcmConfigSet/DcmDsp"
DID, DATA, INFO, ROUTINE = (f"{IN_DSP}/DcmDsp{n}" for n in ("Did", "Data", "DidInfo", "Routine"))
BLOCK = "NvM/NvMBlockDescriptor"
FIRST = {"blocks": "NvM_Demo_EngineSpeed", "dids": "DID_VehicleSpeed", "routines": "RID_SelfTest"}


@pytest.fixture
def lists(arxml, client):  # noqa: F811
    def start(what, files=None):
        one = arxml(files)
        address = f"{one.base}/lists/{what}"

        def give(rows, status=200, **form):
            """Rows as a CSV file. The first one has the names of the columns."""
            if isinstance(rows, list):
                csv.writer(out := io.StringIO()).writerows(rows)
                rows = out.getvalue().encode()
            name = "a.xlsx" if rows[:2] == b"PK" else "a.csv"
            answer = client.post(address, files={"file": (name, rows)}, data=form)
            assert answer.status_code == status, answer.text
            return answer.json()

        def excel(**query):
            answer = client.get(f"{address}/sheet", params=query)
            assert answer.status_code == 200, answer.text
            return answer.content

        def table(**query):
            """The rows of the list as it is now."""
            sheet = load_workbook(io.BytesIO(excel(**query))).worksheets[0]
            names, *lines = [[c.value for c in line] for line in sheet]
            return [{n: v for n, v in zip(names, line) if v} for line in lines]

        one.give, one.excel, one.table = give, excel, table
        one.about = lambda: one.get(f"/lists/{what}")
        return one

    return start


def box(*args, **more):
    return lambda above: _box(above, *args, **more)


def old_files():
    """As in AUTOSAR 4.0: other names, and a routine has its signals somewhere else."""
    dcm = [box("DcmConfigSet", "DcmConfigSet", [], [box("DcmDsp", "DcmDsp", [], [
        box("DcmDspData", "Data_1", [
            ("DcmDspDataSize", "i 8"), ("DcmDspDataInfoRef", f"r {DSP}/DataInfo")]),
        box("DcmDspDataInfo", "DataInfo", [("DcmDspDataFixedLength", "b true")]),
        box("DcmDspDidInfo", "DidInfo", [("DcmDspDidDynamicallyDefined", "b false")], [
            box("DcmDspDidAccess", "Access", [], [
                box("DcmDspDidRead", "Read", [
                    ("DcmDspDidReadSessionRef", f"r {DSP}/DcmDspSession/Default")])])]),
        box("DcmDspDid", "DID_1", [
            ("DcmDspDidIdentifier", "i 0xF101"), ("DcmDspDidInfoRef", f"r {DSP}/DidInfo")], [
            box("DcmDspDidSignal", "Signal", [
                ("DcmDspDidDataPos", "i 0"), ("DcmDspDidDataRef", f"r {DSP}/Data_1")])]),
        box("DcmDspRoutineInfo", "RoutineInfo", [], [box("DcmDspStartRoutineIn", "In", [], [
            box("DcmDspStartRoutineInSignal", "A", [("DcmDspRoutineSignalLength", "i 8")])])]),
        box("DcmDspRoutine", "RID_1", [
            ("DcmDspRoutineIdentifier", "i 512"), ("DcmDspStopRoutineSupported", "b false"),
            ("DcmDspRoutineInfoRef", f"r {DSP}/RoutineInfo")]),
    ])])]  # fmt: skip
    nvm = [box("NvMBlockDescriptor", "Block_1", [
        ("NvMNvramBlockIdentifier", "i 2"), ("NvMBlockUseCrc", "b true")])]  # fmt: skip
    return {
        "P/cfg/Dcm.arxml": _values_file("Dcm", dcm).encode(),
        "P/cfg/NvM.arxml": _values_file("NvM", nvm).encode(),
    }


def value_of(attribute, number):
    """Something that fits, and that nothing else has."""
    if attribute.reference:
        return f"/Other/{attribute.choices[0]}/N{number}"
    return {"b": "true", "f": f"0.{number}", "s": f"Fnc_{number}", "t": f"Text_{number}",
            "i": str(1000 + number)}.get(
        attribute.type, attribute.choices[-1] if attribute.choices else ""
    )  # fmt: skip


def alternatives(about, table, what):
    """The lists of columns, each with only one of those containers that exclude each other."""
    choices = {
        "blocks": ["NvMTargetBlockReference"], "routines": ["DcmDspArgumentScaling"],
        "dids": ["DcmDspDiagnosisScaling", "DcmDspExternalSRDataElementClass"],
    }[what]  # fmt: skip
    some = [table.children.get(name, []) for name in choices]
    own = {a["name"]: a["container"] for a in about["attributes"]}
    for turn in range(max(map(len, some)) or 1):
        out = {name for group in some for at, name in enumerate(group) if at != turn % len(group)}
        out |= {inner for name in out for inner in table.children.get(name, ())}
        yield [name for name, last in own.items() if last not in out]


@pytest.mark.parametrize("what", list(LISTS))
@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("new", [False, True])
def test_every_attribute_of_autosar(lists, what, old, new):
    """Each one that the standard has, for a new one and for one that is there."""
    files = old_files() if old else sample_files()
    about = LISTS[what]
    table = standard.load(about.root[:3], old)
    first = {"blocks": "Block_1", "dids": "DID_1", "routines": "RID_1"}[what] if old else ""
    first = first or FIRST[what]
    name = "Fresh" if new else first
    wanted, got = set(), set()
    known = lists(what, files).about()
    for turn in alternatives(known, table, what):
        if what == "blocks" and not new and not old and "NvMNameOfEaBlock" in turn:
            # It has one of Fee already, and nothing is deleted
            wanted.add(ea := ("NvMEaRef", "NvMNameOfEaBlock"))
            got.add(ea)
            turn.remove("NvMNameOfEaBlock")
        one = lists(what, files)
        row, now = {}, one.table()
        line = next(r for r in now if r["Name"] == first)
        for number, header in enumerate(turn):
            entry = next(a for a in known["attributes"] if a["name"] == header)
            column = header.rpartition("/")[2]
            found = [
                a for a in table.boxes[entry["container"]].attributes if a.column == column
            ]  # fmt: skip
            if entry["is_name"]:
                row[header] = line.get(header, f"N_{number}")
            elif column == about.id:
                row[header] = "0x7ABC" if what != "blocks" else "77"
            elif column not in about.own | about.shared:
                row[header] = value_of(found[0], number)
                wanted.add((entry["container"], column))
        plan = one.give([["Name", *row], [name, *row.values()]], apply="true")
        assert plan["errors"] == []
        assert plan["done"]
        # The list has them all again, so nothing is lost on the way back
        after = next(r for r in one.table(all=True) if r["Name"] == name)
        names = {a["name"] for a in known["attributes"] if a["is_name"]}
        assert {k: after.get(k) for k in row if k not in names} == {
            k: v for k, v in row.items() if k not in names
        }
        assert names & row.keys() <= after.keys()
        # And they are really in the containers
        texts = {
            (k["name"], column, text)
            for k in one.get()["kinds"] for r in one.rows(k["kind"])
            for column, values in r["values"].items() for text in values
        }  # fmt: skip
        for header, text in row.items():
            entry = next(a for a in known["attributes"] if a["name"] == header)
            key = (entry["container"], header.rpartition("/")[2])
            if not entry["is_name"] and key[1] != about.id:
                assert (*key, text) in texts
                got.add(key)
        again = one.give(one.excel(all=True))
        assert (again["total"], again["errors"]) == (0, [])
        # Those that were there are as before, if they do not share it
        if new:
            others = [r for r in one.table() if r["Name"] != name]
            assert [{k: v for k, v in r.items()} for r in others] == now
    assert wanted == got
    # Nothing of the standard is missing, but what the page says
    inside = {a["container"] for a in known["attributes"]}
    apart = set(known["apart"])
    for last in inside - apart:
        for a in table.boxes[last].attributes:
            if a.type == "-":
                assert a.column in known["fixed"]
            elif a.column not in {about.id, *about.own, *about.shared}:
                assert (last, a.column) in got


# The lists


def states(plan):
    return {r["name"]: r["state"] for r in plan["rows"] if r["state"] not in ("same", "gone")}


def last(row, column):
    return [text.rpartition("/")[2] for text in row["values"].get(column, [])]


def test_the_lists_as_they_are(lists, client):
    one = lists("dids")
    assert (one.about()["count"], one.about()["possible"]) == (3, True)
    [row, *_others] = one.table()
    assert row == {
        "Name": "DID_VehicleSpeed", "DcmDspDidIdentifier": "0xF40D", "DcmDspDidUsed": "true",
        "DcmDspDidInfoRef": "DidInfo_r", "DcmDspDidSignal": "Signal", "DcmDspDidDataPos": "0",
        "DcmDspDidDataRef": "Data_VehicleSpeed", "DcmDspDataSize": "16",
        "DcmDspDataUsePort": "USE_DATA_SYNCH_FNC", "DcmDspDataReadFnc": "Demo_Read_VehicleSpeed",
        "DcmDspDidDynamicallyDefined": "false", "DcmDspDidRead": "DcmDspDidRead",
        "DcmDspDidReadSessionRef": "Extended",
    }  # fmt: skip
    for what in LISTS:
        one = lists(what)
        for query in ({}, {"all": True}):
            plan = one.give(one.excel(**query))
            assert (plan["total"], plan["errors"], plan["notes"]) == (0, [], [])
    names = {a["name"] for a in one.about()["attributes"]}
    assert "DcmDspStartRoutineOutSignal/DcmDspRoutineSignalType" in names


def test_a_new_did_with_several_signals(lists):
    one = lists("dids")
    plan = one.give([
        ["Name", "DcmDspDidIdentifier", "DcmDspDidSignal", "DcmDspDidDataPos", "DcmDspDataSize",
         "DcmDspDataReadFnc"],
        ["DID_Oil", "F450", "Temperature", "0", "8", "Read_Temperature"],
        ["DID_Oil", "", "Pressure", "8", "16", "Read_Pressure"],
        ["DID_Oil", "", "", "24", "8", ""],
    ], apply="true")  # fmt: skip
    assert states(plan) == {"DID_Oil": "new"}
    # Two with the same function would read the same, so it is not copied
    assert plan["notes"] == [
        "DcmDspDataReadFnc is not copied, because each needs its own. The list has none for "
        "Data_Oil_1."
    ]
    new = one.row(DID, "DID_Oil")
    assert new["values"]["DcmDspDidIdentifier"] == [str(0xF450)]
    assert last(new, "DcmDspDidInfoRef") == ["DidInfo_r"]
    signals = one.rows(f"{DID}/DcmDspDidSignal", under=new["path"])
    assert [(s["name"], *s["values"]["DcmDspDidDataPos"], *last(s, "DcmDspDidDataRef"))
            for s in signals] == [
        ("Temperature", "0", "Data_Oil"), ("Pressure", "8", "Data_Oil_Pressure"),
        ("Signal_2", "24", "Data_Oil_1"),
    ]  # fmt: skip
    assert one.row(DATA, "Data_Oil_Pressure")["values"] == {
        "DcmDspDataSize": ["16"], "DcmDspDataUsePort": ["USE_DATA_SYNCH_FNC"],
        "DcmDspDataReadFnc": ["Read_Pressure"],
    }  # fmt: skip
    assert one.rows(DATA)[0]["values"]["DcmDspDataReadFnc"] == ["Demo_Read_VehicleSpeed"]


def test_one_more_signal(lists):
    one = lists("dids")
    names = ["Name", "DcmDspDidSignal", "DcmDspDidDataPos", "DcmDspDataSize"]
    plan = one.give([names, ["DID_VehicleSpeed", "Signal", "0", "8"],
                     ["DID_VehicleSpeed", "More", "8", "32"]], apply="true")  # fmt: skip
    assert states(plan) == {"DID_VehicleSpeed": "changed"}
    assert next(r["why"] for r in plan["rows"] if r["state"] == "changed") == "New in it: More"
    assert one.row(DATA, "Data_VehicleSpeed")["values"]["DcmDspDataSize"] == ["8"]
    assert one.row(DATA, "Data_VehicleSpeed_More")["values"]["DcmDspDataSize"] == ["32"]
    # By its name, in any order. Without one, the rows are for one after the other
    one.give([names, ["DID_VehicleSpeed", "More", "8", "16"]], apply="true")
    assert one.row(DATA, "Data_VehicleSpeed_More")["values"]["DcmDspDataSize"] == ["16"]
    one.give([["Name", "DcmDspDataSize"], ["DID_VehicleSpeed", "7"], ["DID_VehicleSpeed", "9"]],
             apply="true")  # fmt: skip
    assert one.row(DATA, "Data_VehicleSpeed_More")["values"]["DcmDspDataSize"] == ["9"]
    assert len(one.rows(f"{DID}/DcmDspDidSignal")) == 4


def test_what_dids_share(lists):
    one = lists("dids")
    names = ["Name", "DcmDspDidReadSessionRef"]
    # Only one of two: it gets another one
    plan = one.give([names, ["DID_VehicleSpeed", "Default"]], apply="true")
    assert "DidInfo_r is also for others" in plan["notes"][0]
    assert last(one.row(DID, "DID_VehicleSpeed"), "DcmDspDidInfoRef") == ["DidInfo_r_1"]
    reads = {r["path"].split("/")[-2]: last(r, names[1]) for r in one.rows(f"{INFO}/DcmDspDidRead")}
    assert reads == {"DidInfo_r": ["Extended"], "DidInfo_rw": ["Extended"],
                     "DidInfo_r_1": ["Default"]}  # fmt: skip
    # Both: the container changes
    one = lists("dids")
    one.give([names, ["DID_VehicleSpeed", "Default"], ["DID_BatteryVoltage", "Default"]],
             apply="true")  # fmt: skip
    assert [r["name"] for r in one.rows(INFO)] == ["DidInfo_r", "DidInfo_rw"]
    assert last(one.rows(f"{INFO}/DcmDspDidRead")[0], names[1]) == ["Default"]
    # Another one has it already
    one = lists("dids")
    plan = one.give([["Name", "DcmDspDidWriteSessionRef"], ["DID_VehicleSpeed", "Extended"]],
                    apply="true")  # fmt: skip
    assert last(one.row(DID, "DID_VehicleSpeed"), "DcmDspDidInfoRef") == ["DidInfo_rw"]
    # With a name that nothing has yet
    one = lists("dids")
    rows = [["Name", "DcmDspDidInfoRef", names[1]], ["DID_VehicleSpeed", "Free", "Default"],
            ["DID_CodingData", "Free", "Default"]]  # fmt: skip
    one.give(rows, apply="true")
    assert {last(r, "DcmDspDidInfoRef")[0] for r in one.rows(DID)} == {"Free", "DidInfo_r"}
    rows[1][1] = rows[2][1] = "Other"
    rows[2][2] = "Extended"
    assert "another row has other values" in one.give(rows)["errors"][0]


def test_data_that_somebody_else_names(lists):
    """A range of DIDs has the same DcmDspDidInfo, so it does not change for it."""
    files = sample_files()
    other = _box("/AUTOSAR/EcucDefs/Dcm/DcmConfigSet/DcmDsp", "DcmDspDidRange", "Range", [
        ("DcmDspDidRangeInfoRef", f"r {DSP}/DidInfo_rw")])  # fmt: skip
    at = files[DCM].index(b"<ECUC-CONTAINER-VALUE", files[DCM].index(b"DcmDsp</DEFINITION-REF>"))
    files[DCM] = files[DCM][:at] + other.encode() + files[DCM][at:]
    one = lists("dids", files)
    one.give([["Name", "DcmDspDidWriteSessionRef"], ["DID_CodingData", "Default"]], apply="true")
    assert last(one.row(DID, "DID_CodingData"), "DcmDspDidInfoRef") == ["DidInfo_rw_1"]


def test_a_new_routine(lists):
    one = lists("routines")
    plan = one.give([
        ["Name", "DcmDspRoutineIdentifier", "Like", "DcmDspStartRoutineFnc",
         "DcmDspStartRoutineInSignal", "DcmDspStartRoutineInSignal/DcmDspRoutineSignalPos",
         "DcmDspStartRoutineInSignal/DcmDspRoutineSignalType", "DcmDspStopRoutineFnc",
         "DcmDspCommonAuthorizationRef/DcmDspCommonAuthorizationSessionRef"],
        ["RID_Pump", "0x0204", "RID_SelfTest", "Go", "Time", "0", "UINT16", "Halt", "Default"],
        ["RID_Pump", "", "", "", "Speed", "16", "UINT8", "", ""],
    ], apply="true")  # fmt: skip
    assert plan["errors"] == []
    assert next(r["why"] for r in plan["rows"] if r["state"] == "new") == "Made like RID_SelfTest"
    [unused] = [n for n in plan["notes"] if n.startswith("In none of these files yet")]
    assert "DcmDspStopRoutineFnc" in unused and "DcmDspRoutineUsed" not in unused
    new = one.row(ROUTINE, "RID_Pump")
    assert new["values"]["DcmDspRoutineIdentifier"] == ["516"]
    assert last(new, "DcmDspCommonAuthorizationRef") == ["Authorization_Extended_1"]
    [start] = one.rows(f"{ROUTINE}/DcmDspStartRoutine", under=new["path"])
    assert (start["name"], start["values"]) == ("Start", {"DcmDspStartRoutineFnc": ["Go"]})
    signals = one.rows(f"{ROUTINE}/DcmDspStartRoutine/DcmDspStartRoutineIn/"
                       "DcmDspStartRoutineInSignal")  # fmt: skip
    assert [(s["name"], s["values"]["DcmDspRoutineSignalPos"]) for s in signals] == [
        ("Time", ["0"]), ("Speed", ["16"]),
    ]  # fmt: skip
    [stop] = one.rows(f"{ROUTINE}/DcmDspStopRoutine")
    assert stop["values"] == {"DcmDspStopRoutineFnc": ["Halt"]}


def test_new_blocks(lists):
    one = lists("blocks")
    plan = one.give([
        ["Name", "NvMNvBlockLength", "NvMNameOfFeeBlock", "NvMNameOfEaBlock", "NvMBlockCrcType"],
        ["NvM_Fee", "10", "/Demo/Fee/NvM_Fee", "", "NVM_CRC99"],
        ["NvM_Ea", "20", "", "/Demo/Ea/NvM_Ea", ""], ["NvM_None", "30", "", "", ""],
        ["NvM_Demo_WheelSpeed", "23", "", "", ""],
    ], apply="true")  # fmt: skip
    assert states(plan) == {
        "NvM_Fee": "new", "NvM_Ea": "new", "NvM_None": "new", "NvM_Demo_WheelSpeed": "changed",
    }  # fmt: skip
    notes = "\n".join(plan["notes"])
    # Two blocks in the same place would destroy each other
    assert "NvMNameOfFeeBlock is not copied, because each needs its own. The list has none for " \
        "NvM_None." in notes  # fmt: skip
    assert "“NVM_CRC99” is not a value that AUTOSAR has" in notes
    ids = {r["name"]: r["values"]["NvMNvramBlockIdentifier"][0] for r in one.rows(BLOCK)}
    assert (ids["NvM_Fee"], ids["NvM_Ea"], ids["NvM_None"]) == ("6", "7", "8")
    places = {r["path"].split("/")[3]: r["values"]
              for r in one.rows(f"{BLOCK}/NvMTargetBlockReference/NvMFeeRef")}  # fmt: skip
    assert places["NvM_Fee"] == {"NvMNameOfFeeBlock": ["/Demo/Fee/NvM_Fee"]}
    assert places["NvM_None"] == {} and "NvM_Ea" not in places
    [ea] = one.rows(f"{BLOCK}/NvMTargetBlockReference/NvMEaRef")
    assert ea["values"] == {"NvMNameOfEaBlock": ["/Demo/Ea/NvM_Ea"]}
    # One that is there does not lose what it has
    plan = one.give([["Name", "NvMNameOfEaBlock"], ["NvM_Fee", "/Demo/Ea/A"]])
    assert "can have only one, and has NvMFeeRef already" in plan["errors"][0]


def test_nothing_that_a_new_one_could_be_like(lists):
    """The first one of all is made from what AUTOSAR says."""
    dcm = [box("DcmConfigSet", "DcmConfigSet", [], [box("DcmDsp", "DcmDsp", [])])]
    one = lists("dids", {"P/Dcm.arxml": _values_file("Dcm", dcm).encode()})
    assert one.about()["count"] == 0
    assert one.excel()
    plan = one.give([
        ["Name", "DcmDspDidIdentifier", "DcmDspDidDataPos", "DcmDspDataSize", "DcmDspDidRead"],
        ["DID_A", "0xF190", "0", "8", "Read"], ["DID_A", "", "8", "8", ""],
    ], apply="true")  # fmt: skip
    assert states(plan) == {"DID_A": "new"}
    assert any("AUTOSAR wants DcmDspDidUsed in each DcmDspDid" in n for n in plan["notes"])
    did = one.row(DID, "DID_A")
    [info], [read] = one.rows(INFO), one.rows(f"{INFO}/DcmDspDidRead")
    assert did["values"]["DcmDspDidInfoRef"] == [info["path"]]
    assert read["path"] == f"{info['path']}/Read"
    data = [r["values"]["DcmDspDidDataRef"][0] for r in one.rows(f"{DID}/DcmDspDidSignal")]
    assert data == [r["path"] for r in one.rows(DATA)] and len(set(data)) == 2


@pytest.mark.parametrize(
    ("row", "text"),
    [
        ({"Name": "DID_X"}, "needs a “DcmDspDidIdentifier”"),
        ({"Name": "DID_X", "DcmDspDidIdentifier": "0100"}, "can be read in two ways"),
        ({"Name": "DID_X", "DcmDspDidIdentifier": "0x1F190"}, "is no DcmDspDidIdentifier"),
        ({"Name": "DID_X", "DcmDspDidIdentifier": "F190", "Like": "No"}, "There is no “No”"),
        ({"Name": "DID X", "DcmDspDidIdentifier": "F190"}, "is not a name for AUTOSAR"),
        ({"Name": "DID_CodingData", "DcmDspDidReadSessionRef": "No"}, "There is no “No”"),
        ({"Name": "DID_CodingData", "DcmDspDidUsed": "maybe"}, "needs true or false"),
        ({"Name": "DID_CodingData", "DcmDspDidRead": "Other"}, "gives no other names"),
        ({"Name": "DID_CodingData", "DcmDspDidSignal": "New"}, "needs a “DcmDspDidDataPos”"),
        ({"Name": "", "DcmDspDidUsed": "true"}, "It has no name"),
    ],
)
def test_mistakes(lists, row, text):
    one = lists("dids")
    plan = one.give([list(row), list(row.values())], apply="true")
    assert text in plan["errors"][0] and plan["errors"][0].startswith("Row 2: ")
    assert not plan["done"] and one.states() == {}


def test_rows_that_do_not_fit_together(lists):
    one = lists("dids")
    rows = [["Name", "DcmDspDidUsed", "DcmDspDidSignal"], ["DID_CodingData", "true", "Signal"],
            ["DID_CodingData", "false", ""]]  # fmt: skip
    assert "has another “DcmDspDidUsed” in row 2" in one.give(rows)["errors"][0]
    rows[2] = ["DID_CodingData", "", "Signal"]
    assert "“Signal” in several rows" in one.give(rows)["errors"][0]
    plan = one.give([["Name", "Color"], ["DID_CodingData", "red"]])
    assert plan["notes"] == ["Left out, because no DID can have it: Color."]
    one = lists("routines")
    answer = one.give([["Name", "DcmDspRoutineSignalPos"], ["RID_SelfTest", "0"]], 400)
    assert "Several containers have “DcmDspRoutineSignalPos”" in answer["detail"]


def test_without_these_modules(lists, client):
    one = lists("dids", {"P/a.arxml": sample_files()[NVM]})
    assert one.about()["possible"] is False
    assert client.get(f"{one.base}/lists/dids/sheet").status_code == 404
    assert "no Dcm in these files" in one.give([["Name"], ["A"]], 400)["detail"]
    assert "This page is for DIDs" in one.give(lists("blocks").excel(), 400)["detail"]


# All other containers, in their tables


@pytest.mark.parametrize("old", [False, True])
def test_every_container_of_autosar(old):
    """All that the standard has for Dcm and NvM can be made and set in one go."""
    from app.arxml.document import Document
    from app.arxml.edits import Edit

    class Files:
        def __init__(self, files):
            self.found = {path: Document(data) for path, data in files.items()}

        def documents(self, _scope=""):
            return self.found

    start = old_files() if old else {p: sample_files()[p] for p in (DCM, NVM)}
    edit, expected, count = Edit(Files(start)), {}, 0
    for module in standard.MODULES:
        table = standard.load(module, old)
        [(file, root)] = [(f, c) for f, c in edit.everything() if c.kind == module]

        def add(parent, last, file=file, table=table):
            nonlocal count
            for name in table.children.get(last, ()):
                values = {}
                for one in table.boxes[name].attributes:
                    if one.type != "-":
                        count += 1
                        values[one.column] = [value_of(one, count)] * (2 if one.many else 1)
                fresh = edit.new(file, parent, f"{parent.kind}/{name}", f"New_{name}", values)
                expected[fresh.path] = values
                add(fresh, name)

        add(root, module)
    after = {c.path: c for d in map(Document, edit.result().values()) for c in d.containers}
    for path, values in expected.items():
        found = {}
        for value in after[path].values:
            found.setdefault(value.column, []).append(value.text)
        assert found == values
    names = {(b.name, a.column) for m in standard.MODULES
             for b in standard.load(m, old).boxes.values() for a in b.attributes}  # fmt: skip
    assert len(names) == (250 if old else 463)


def test_attributes_in_the_tables(lists, client):
    one = lists("blocks")
    columns = {c["name"]: c for c in one.get("/rows", kind=BLOCK)["columns"]}
    assert columns["NvMNvBlockLength"]["used"]
    crc = columns["NvMBlockCrcType"]
    assert crc == {
        "name": "NvMBlockCrcType", "type": "ECUC-ENUMERATION-PARAM-DEF", "reference": False,
        "many": False, "used": False, "release": "",
        "choices": ["NVM_CRC16", "NVM_CRC32", "NVM_CRC8"],
    }  # fmt: skip
    row = one.row(BLOCK, "NvM_Demo_EngineSpeed")
    plan = one.change("set", row, values={"NvMBlockCrcType": ["NVM_CRC16"]})
    assert "Look if your build tool knows it: NvMBlockCrcType." in plan["notes"][0]
    data = one.file(NVM).decode().replace("\r\n", "\n")
    assert (
        '<ECUC-TEXTUAL-PARAM-VALUE>\n                  <DEFINITION-REF DEST="ECUC-ENUMERATION-'
        'PARAM-DEF">/AUTOSAR/EcucDefs/NvM/NvMBlockDescriptor/NvMBlockCrcType</DEFINITION-REF>'
    ) in data
    # Now one has it, so it is nothing special for the next one
    row = one.row(BLOCK, "NvM_Demo_WheelSpeed")
    assert one.change("set", row, values={"NvMBlockCrcType": ["NVM_CRC32"]})["notes"] == []
    # In Excel too, if somebody asks for it
    few, many = (
        load_workbook(io.BytesIO(client.get(
            f"{one.base}/sheet", params={"kind": BLOCK, "all": all}).content)).worksheets[0][1]
        for all in (False, True)
    )  # fmt: skip
    assert "NvMWriteVerification" in {c.value for c in many} - {c.value for c in few}


def test_containers_that_are_possible(lists):
    one = lists("dids")

    def inside(path):
        found = one.get("/container", path=path)["possible"]
        return {kind.rpartition("/")[2] for kind in found}

    assert {"DcmDspSecurity", "DcmDspPid", "DcmDspDid"} <= inside(DSP)
    assert "DcmDspSession" not in inside(DSP)  # only one can be there
    assert inside(f"{DSP}/DidInfo_r") == {"DcmDspDidWrite", "DcmDspDidControl"}
    block = "/Demo/NvM/NvM_Demo_EngineSpeed"
    assert inside(f"{block}/NvMTargetBlockReference") == set()  # Fee, or Ea
    # What a reference can go to is known too
    kind = f"{INFO}/DcmDspDidRead"
    assert one.get("/targets", kind=f"{INFO}/DcmDspDidWrite", column="DcmDspDidWriteSessionRef")
    assert one.get("/targets", kind=kind, column="DcmDspDidReadSecurityLevelRef") == []
    security = one.get("/container", path=DSP)
    one.change("new", security, kind=f"{IN_DSP}/DcmDspSecurity", name="Security")
    security = one.get("/container", path=f"{DSP}/Security")
    one.change("new", security, kind=f"{IN_DSP}/DcmDspSecurity/DcmDspSecurityRow", name="Level1",
               values={"DcmDspSecurityLevel": ["1"]})  # fmt: skip
    found = one.get("/targets", kind=kind, column="DcmDspDidReadSecurityLevelRef")
    assert found == [f"{DSP}/Security/Level1"]
