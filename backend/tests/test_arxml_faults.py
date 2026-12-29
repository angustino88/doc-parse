"""Dem and FiM from one list, and numbers that are there twice."""

import csv
import io

import pytest
from openpyxl import load_workbook
from test_arxml import CFG, arxml  # noqa: F401

from app.arxml import dem
from app.arxml.faults import read_code
from app.errors import ToolError
from app.sample import _box, _values_file, sample_files

SET, FIMS = "/Demo/Dem/DemConfigSet", "/Demo/FiM/FiMConfigSet"
EVENT, DTC_KIND = "Dem/DemConfigSet/DemEventParameter", "Dem/DemConfigSet/DemDTC"
FID, INHIBIT = "FiM/FiMConfigSet/FiMFID", "FiM/FiMConfigSet/FiMInhibitionConfiguration"
DEM, FIM = (f"{CFG}/{m}/{m}_EcucValues.arxml" for m in ("Dem", "FiM"))
FIRST = "EngineSpeed_ShortToGround_1"


@pytest.fixture
def hub(arxml, client):  # noqa: F811
    def start(files=None):
        one = arxml(files)

        def give(rows, status=200, **form):
            """Rows as a CSV file. The first one has the names of the columns."""
            if isinstance(rows, list):
                csv.writer(out := io.StringIO()).writerows(rows)
                rows = out.getvalue().encode()
            name = "a.xlsx" if rows[:2] == b"PK" else "a.csv"
            answer = client.post(
                f"{one.base}/lists/faults", files={"file": (name, rows)}, data=form
            )
            assert answer.status_code == status, answer.text
            return answer.json()

        def excel():
            answer = client.get(f"{one.base}/lists/faults/sheet")
            assert answer.status_code == 200, answer.text
            return answer.content

        one.give, one.excel = give, excel
        return one

    return start


def states(plan):
    return {r["name"]: r["state"] for r in plan["rows"] if r["state"] not in ("same", "gone")}


def blocks(one):
    """Which functions each event blocks, with the mask."""
    return sorted(
        (e.rpartition("/")[2], f.rpartition("/")[2], r["values"]["FiMInhInhibitionMask"][0])
        for r in one.rows(INHIBIT)
        for e in r["values"].get("FiMInhEventRef", [])
        for f in r["values"]["FiMInhFunctionIdRef"]
    )


def test_the_list_as_it_is(hub):
    one = hub()
    about = one.get("/lists/faults")
    counts = {"events": 8, "dtcs": 4, "functions": 4, "inhibitions": 6}
    assert {k: about[k] for k in counts} == counts
    data = one.excel()
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames[0] == "Fault list"
    names, first = [[c.value for c in row] for row in list(book.worksheets[0])[:2]]
    row = dict(zip(names, first))
    assert names[:4] == ["Event", "DTC", "DTC code", "Functions"] and "DemEventId" not in names
    assert row["Event"] == FIRST and row["DTC"] == "DTC_EngineSpeed_1"
    assert row["DTC code"] == "0xC10000"
    assert row["Functions"] == "Fid_EngineSpeed: FIM_LAST_FAILED"
    assert row["DemDebounceCounterBasedClassRef"] == "Debounce_Fast"  # it is deep inside
    assert row["DemDTCAttributesRef"] == "Attributes_High"
    assert row["DemDTCPriority"] == "1" and row["DemDebounceCounterIncrementStepSize"] == "64"
    plan = one.give(data, apply="true")
    assert (plan["total"], plan["errors"], plan["notes"]) == (0, [], [])
    assert {r["state"] for r in plan["rows"]} == {"same"} and one.states() == {}


def test_a_new_fault(hub):
    """Only with what a list from somebody else has: the rest is as in the others."""
    one = hub()
    plan = one.give([
        ["Event name", "DTC", "DTC code", "Blocked functions", "DemDebounceCounterBasedClassRef",
         "Remark"],
        ["Sensor_Lost", "DTC_Sensor", "U0100-11", "Fid_YawRate, Fid_WheelSpeed: FIM_TESTED",
         "Debounce_Fast", "x"],
        ["Sensor_Low", "DTC_Sensor", "", "Fid_New", "", ""],
    ], apply="true")  # fmt: skip
    assert plan["errors"] == []
    assert states(plan) == {"Sensor_Lost": "new", "Sensor_Low": "new"}
    lost, low = one.row(EVENT, "Sensor_Lost"), one.row(EVENT, "Sensor_Low")
    assert [r["values"]["DemEventId"] for r in (lost, low)] == [["9"], ["10"]]
    assert lost["values"]["DemDTCRef"] == low["values"]["DemDTCRef"] == [f"{SET}/DTC_Sensor"]
    assert lost["values"]["DemOperationCycleRef"] == ["/Demo/Dem/DemGeneral/IgnitionCycle"]
    dtc = one.row(DTC_KIND, "DTC_Sensor")["values"]
    assert dtc["DemDtcValue"] == [str(0xC10011)] and "DemDTCSeverity" in dtc
    inner = f"{EVENT}/DemDebounceAlgorithmClass/DemDebounceCounterBased"
    [found] = [r for r in one.rows(inner) if "/Sensor_Lost/" in r["path"]]
    assert found["values"]["DemDebounceCounterBasedClassRef"] == [f"{SET}/Debounce_Fast"]
    assert one.row(FID, "Fid_New")["values"] == {"FiMFunctionId": ["5"]}
    assert one.row(FID, "Fid_YawRate")["values"] == {"FiMFunctionId": ["4"]}
    assert [b for b in blocks(one) if b[0].startswith("Sensor")] == [
        ("Sensor_Lost", "Fid_WheelSpeed", "FIM_TESTED"),
        ("Sensor_Lost", "Fid_YawRate", "FIM_LAST_FAILED"),
        ("Sensor_Low", "Fid_New", "FIM_LAST_FAILED"),
    ]
    assert one.row(INHIBIT, "Inhibit_9")
    notes = "\n".join(plan["notes"])
    assert "Remark" in notes and "Fid_YawRate, Fid_New" in notes and "as most" in notes
    # The same list again changes nothing, and nothing is there twice
    again = [["Event", "DTC code", "Functions"],
             ["Sensor_Lost", "C10011", "Fid_YawRate, Fid_WheelSpeed"],
             ["Sensor_Low", 0xC10011, "Fid_New"]]  # fmt: skip
    assert one.give(again)["total"] == 0
    assert one.get()["twice"] == []


def test_a_fault_changes(hub):
    one, before = hub(), sample_files()
    second = "BrakePressure_OpenLoad_2"
    plan = one.give([
        ["Event", "DTC code", "Functions", "DemEventAvailable", "DemDTCSeverity"],
        [FIRST, "0xC10000", "Fid_EngineSpeed: FIM_TESTED", "FALSE", "DEM_SEVERITY_NO_SEVERITY"],
        [second, "0xC10100", "", "", ""],
    ], apply="true")  # fmt: skip
    assert states(plan) == {FIRST: "changed", second: "changed"}
    assert sum(r["state"] == "gone" for r in plan["rows"]) == 6
    assert one.row(EVENT, FIRST)["values"]["DemEventAvailable"] == ["false"]
    severity = one.row(DTC_KIND, "DTC_EngineSpeed_1")["values"]["DemDTCSeverity"]
    assert severity == ["DEM_SEVERITY_NO_SEVERITY"]
    names = {b[0] for b in blocks(one)}
    assert (FIRST, "Fid_EngineSpeed", "FIM_TESTED") in blocks(one) and second not in names
    assert len(one.rows(EVENT)) == 8 and len(one.rows(INHIBIT)) == 5
    # Three values, and the container of one inhibition
    a, b = before[DEM].splitlines(), one.file(DEM).splitlines()
    assert len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 2


def test_another_dtc(hub):
    """BatteryState and EngineSpeed have the same DTC. The one that is alone gets a new code."""
    one = hub()
    fifth = "BatteryState_ShortToGround_5"
    plan = one.give([["Event", "DTC code"], [fifth, "0xC20000"]], apply="true")
    assert plan["errors"] == plan["notes"] == []
    assert one.row(EVENT, fifth)["values"]["DemDTCRef"] == [f"{SET}/DTC_C20000"]
    assert one.row(EVENT, FIRST)["values"]["DemDTCRef"] == [f"{SET}/DTC_EngineSpeed_1"]
    one.give([["Event", "DTC code"], [FIRST, "0xC30000"]], apply="true")
    assert one.row(DTC_KIND, "DTC_EngineSpeed_1")["values"]["DemDtcValue"] == [str(0xC30000)]
    plan = one.give([["Event", "DTC"], [FIRST, ""]], apply="true")
    assert "DemDTCRef" not in one.row(EVENT, FIRST)["values"]
    assert "DTC_EngineSpeed_1" in plan["notes"][0]


@pytest.mark.parametrize(("row", "text"), [
    (["", "", "", ""], ""), (["A", "", "", "Fid_X: FIM_NO"], "FIM_NO"),
    (["A", "DTC_New", "", ""], "needs a “DTC code”"), (["A", "", "123456", ""], "two ways"),
    (["A", "", "P0123", ""], "failure type"), (["A", "", "word", ""], "no code"),
    (["1A", "", "", ""], "not a name"), ([FIRST, "", "0xC1FF00", "1 2"], "not a name"),
])  # fmt: skip
def test_mistakes(hub, row, text):
    one = hub()
    plan = one.give(
        [["Event", "DTC", "DTC code", "Functions"], row, ["B", "", "", ""]], apply="true"
    )
    assert bool(plan["errors"]) == bool(text) and text in "".join(plan["errors"])
    assert bool(one.states()) != bool(text)


def test_rows_that_do_not_fit_together(hub):
    one = hub()
    names = ["Event", "DTC", "DTC code", "DemDTCSeverity"]
    plan = one.give(
        [names, ["A", "D", "0xC40000", ""], ["B", "D", "0xC40001", ""], ["A", "", "", ""]]
    )
    assert [e.partition(":")[0] for e in plan["errors"]] == ["Row 3", "Row 4"]
    one.give([["Name", "Event"], ["A", "B"]], status=400)
    one.give([["DTC"], ["B"]], status=400)
    one.give(b"", status=400)


def test_a_model(hub):
    one = hub()
    third = "SteeringAngle_Timeout_3"
    plan = one.give([["Event", "Like"], ["A", third], ["B", "Nobody"]])
    assert plan["rows"][0]["why"] == f"Made like {third}. It has no DTC"
    assert "Nobody" in plan["errors"][0]


def test_an_inhibition_with_several_events(hub):
    """Since AUTOSAR 4.2. New events go into the one of the function, if there is one."""
    files = sample_files()
    second = f"{SET}/BrakePressure_OpenLoad_2".encode()
    mark = b'<VALUE-REF DEST="ECUC-CONTAINER-VALUE">' + f"{SET}/{FIRST}".encode()
    start = files[FIM].index(mark)
    begin = files[FIM].rindex(b"<ECUC-REFERENCE-VALUE>", 0, start)
    end = files[FIM].index(b"</ECUC-REFERENCE-VALUE>", start) + len(b"</ECUC-REFERENCE-VALUE>")
    more = files[FIM][begin:end].replace(f"{SET}/{FIRST}".encode(), second)
    files[FIM] = files[FIM][:end] + b"\r\n" + more + files[FIM][end:]
    one = hub(files)
    one.give([["Event", "Functions"], ["A", "Fid_EngineSpeed"], ["B", "Fid_N"], ["C", "Fid_N"],
              [FIRST, ""]], apply="true")  # fmt: skip
    assert len(one.rows(INHIBIT)) == 7
    refs = one.row(INHIBIT, "Inhibit_1")["values"]["FiMInhEventRef"]
    assert [r.rpartition("/")[2] for r in refs] == ["BrakePressure_OpenLoad_2", "A"]
    assert {("B", "Fid_N"), ("C", "Fid_N")} <= {b[:2] for b in blocks(one)}


def old_files():
    """As in AUTOSAR 4.0: other names, and the event is three containers deep."""

    def box(*args, **more):
        return lambda above: _box(above, *args, **more)

    def deep(event):
        demand = box("FiMInhChoiceDemRef", "ByEvent", [("FiMInhEventRef", f"r {SET}/{event}")])
        choice = box("FiMInhRefChoice", "Choice", [], [demand])
        return box("FiMInhEventId", "Event", [], [choice])

    dem = [box("DemConfigSet", "DemConfigSet", [], [
        *(box("DemDTCClass", f"Dtc_{n}", [("DemUdsDTC", f"i 0x{n}00")]) for n in ("A1", "A2")),
        *(box("DemEventParameter", f"Event_{i}", [
            ("DemEventId", f"i {i}"), ("DemDTCClassRef", f"r {SET}/Dtc_A{i}")], [
            box("DemEventClass", "Class", [("DemEventPriority", f"i {i}")], [
                box("DemDebounceCounterBased", "Counter", [
                    ("DemDebounceCounterFailedThreshold", "i 10")])])])
            for i in (1, 2)),
    ])]  # fmt: skip
    fim = [box("FiMConfigSet", "FiMConfigSet", [], [
        box("FiMFID", "Fid_1", [("FiMFunctionId", "i 0")]),
        box("FiMInhibitionConfiguration", "Event_1_blocks_Fid_1", [
            ("FiMInhInhibitionMask", "e FIM_TESTED"), ("FiMInhFunctionIdRef", f"r {FIMS}/Fid_1")],
            [deep("Event_1")]),
    ])]  # fmt: skip
    return {
        "P/cfg/Dem.arxml": _values_file("Dem", dem).encode(),
        "P/cfg/FiM.arxml": _values_file("FiM", fim).encode(),
    }


def test_an_older_autosar(hub):
    one = hub(old_files())
    plan = one.give([
        ["Event", "DTC code", "Functions", "DemEventPriority", "DemDebounceCounterFailedThreshold"],
        ["Event_3", "0xA300", "Fid_1\nFid_2", "7", "99"], ["Event_1", "0xA100", "", "", ""],
    ], apply="true")  # fmt: skip
    assert plan["errors"] == []
    assert one.row(DTC_KIND + "Class", "DTC_00A300")["values"] == {"DemUdsDTC": ["0xA300"]}
    new = one.row(EVENT, "Event_3")["values"]
    assert new == {"DemEventId": ["3"], "DemDTCClassRef": [f"{SET}/DTC_00A300"]}
    assert {r["name"] for r in one.rows(INHIBIT)} == {
        "Event_3_blocks_Fid_1", "Event_3_blocks_Fid_2",
    }  # fmt: skip
    deep = f"{INHIBIT}/FiMInhEventId/FiMInhRefChoice/FiMInhChoiceDemRef"
    assert [r["values"] for r in one.rows(deep)] == [{"FiMInhEventRef": [f"{SET}/Event_3"]}] * 2
    assert one.get("/lists/faults")["inhibitions"] == 2


# All attributes of an event and of a DTC


def value_of(attribute, number):
    """Something that fits, and that nothing else has."""
    if attribute.type in "rc":
        return f"/Other/{attribute.choices[0]}/N{number}"
    return {"b": "true", "f": f"0.{number}", "s": f"Fnc_{number}", "i": str(1000 + number)}.get(
        attribute.type, attribute.choices[-1] if attribute.choices else ""
    )


def everything(one, event):
    """All values of an event, of what is inside, of its DTC and of what these share."""
    found, todo = {}, [f"{SET}/{event}"]
    kinds = [k["kind"] for k in one.get()["kinds"] if k["kind"].startswith("Dem/DemConfigSet/")]
    rows = [(k.rpartition("/")[2], r) for k in kinds for r in one.rows(k)]
    done = set()
    while todo:
        path = todo.pop()
        for last, row in rows:
            if row["path"] in done or not f"{row['path']}/".startswith(f"{path}/"):
                continue
            done.add(row["path"])
            for column, texts in row["values"].items():
                found.setdefault((last, column), []).extend(texts)
                shared = ("DTCAttributes", "ObdDTC", "Class", "Base", "Based", "DTC", "DTCClass")
                if column.startswith("Dem") and column.removesuffix("Ref").endswith(shared):
                    todo += [t for t in texts if t.startswith(SET)]
    return found


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("event", ["Fresh_Event", None])
def test_every_attribute_of_autosar(hub, old, event):
    """Each one that the standard has, for a new event and for one that is there."""
    if not old:
        files = sample_files()
        above = "/AUTOSAR/EcucDefs/Dem/DemConfigSet"
        obd = _box(above, "DemObdDTC", "Obd_1", [("DemDtcValue", "i 1")])
        mark = b"<SUB-CONTAINERS>"
        at = files[DEM].index(mark, files[DEM].index(b"DemConfigSet</DEFINITION-REF>")) + len(mark)
        files[DEM] = files[DEM][:at] + obd.encode() + files[DEM][at:]
    one = hub(old_files() if old else files)
    event = event or ("Event_1" if old else FIRST)
    known = {a["name"]: a for a in one.get("/lists/faults")["attributes"]}
    table, row, expected = dem.OLD if old else dem.NEW, {}, {}
    for number, name in enumerate(known):
        container, column = known[name]["container"], name.rpartition("/")[2]
        attribute = next(a for a in table[container] if a.column == column)
        if column not in dem.SHARED:
            row[name] = expected[container, column] = value_of(attribute, number)
    if not old:
        row["DemObdDTCRef"] = "Obd_1"
    # Only what is for another way of debouncing is not possible for this event
    missing = {a.container for c in one.get("/lists/faults")["missing"] for a in table[c]}
    assert missing <= {
        "DemDebounceTimeBase", "DemDebounceTimeBased", "DemDebounceTimeBaseClass",
        "DemDebounceTimeBasedClass", "DemCallbackGetFDC",
    }  # fmt: skip
    for container, attributes in table.items():
        if container not in missing:
            for a in attributes:
                assert a.column in dem.SHARED or (container, a.column) in expected
    names = ["Event", "DTC", "DTC code", *row]
    plan = one.give([names, [event, "DTC_All", "0xC4AA00", *row.values()]], apply="true")
    assert plan["errors"] == []
    got = everything(one, event)
    lost = {k: v for k, v in expected.items() if v not in got.get(k, [])}
    assert not lost and len(expected) == (42 if old else 69)
    # And the list has them all too, so nothing is lost on the way back
    data = one.excel()
    names, *lines = [[c.value for c in r] for r in load_workbook(io.BytesIO(data)).worksheets[0]]
    line = next(dict(zip(names, r)) for r in lines if r[0] == event)
    assert {k: line[k] for k in row if not k.endswith("Ref")} == {
        k: v for k, v in row.items() if not k.endswith("Ref")
    }
    again = one.give(data)
    assert (again["total"], again["errors"]) == (0, [])


def test_a_column_for_each_attribute(hub, client):
    one = hub()
    few = load_workbook(io.BytesIO(one.excel())).worksheets[0][1]
    many = client.get(f"{one.base}/lists/faults/sheet", params={"all": "true"}).content
    names = [c.value for c in load_workbook(io.BytesIO(many)).worksheets[0][1]]
    assert {c.value for c in few} < set(names)
    assert {"DemIndicatorRef", "DemAgingCycleRef", "DemStorageConditionGroupRef"} <= set(names)
    assert one.give(many)["total"] == 0


def test_values_that_others_share(hub):
    """DemDTCAttributes is for several DTCs. The others keep what they have."""
    one = hub()
    names = ["Event", "DTC", "DemDTCPriority"]
    attributes = "Dem/DemConfigSet/DemDTCAttributes"
    second, third = "BrakePressure_OpenLoad_2", "SteeringAngle_Timeout_3"
    plan = one.give([names, [second, "DTC_BrakePressure_2", "5"]], apply="true")
    assert "new Attributes_Low_1 like it with DemDTCPriority 5" in plan["notes"][0]
    new = one.row(attributes, "Attributes_Low_1")["values"]
    assert new == one.row(attributes, "Attributes_Low")["values"] | {"DemDTCPriority": ["5"]}
    ref = one.row(DTC_KIND, "DTC_BrakePressure_2")["values"]["DemDTCAttributesRef"]
    assert ref == [f"{SET}/Attributes_Low_1"]
    # The next one with these values takes the same container
    plan = one.give([names, [third, "DTC_SteeringAngle_3", "5"]], apply="true")
    assert plan["notes"] == [] and len(one.rows(attributes)) == 3
    # If all that have it want the same, it is changed itself. It is alone here
    plan = one.give([names, [FIRST, "DTC_EngineSpeed_1", "3"], ["New", "DTC_N", "3"]])
    assert "needs a “DTC code”" in plan["errors"][0]
    plan = one.give([names, [FIRST, "DTC_EngineSpeed_1", "3"]], apply="true")
    assert one.row(attributes, "Attributes_High")["values"]["DemDTCPriority"] == ["3"]
    assert plan["total"] == 1 and plan["notes"] == []


def test_debouncing_of_one_event(hub):
    one = hub()
    step, ref = "DemDebounceCounterIncrementStepSize", "DemDebounceCounterBasedClassRef"
    one.give([["Event", step], [FIRST, "32"]], apply="true")
    classes = "Dem/DemConfigSet/DemDebounceCounterBasedClass"
    assert one.row(classes, "Debounce_Fast_1")["values"][step] == ["32"]
    assert one.row(classes, "Debounce_Fast")["values"][step] == ["64"]
    # Another class, but the other cells of the row are still those from before
    one.give([["Event", ref, step], [FIRST, "Debounce_Slow", "32"]], apply="true")
    inner = f"{EVENT}/DemDebounceAlgorithmClass/DemDebounceCounterBased"
    [found] = [r for r in one.rows(inner) if f"/{FIRST}/" in r["path"]]
    assert found["values"][ref] == [f"{SET}/Debounce_Slow"]
    assert len(one.rows(classes)) == 3


def test_warning_lamps(hub):
    """An event can have several, and at first no event here has one."""
    one, kind = hub(), f"{EVENT}/DemIndicatorAttribute"
    names = ["Event", "DemIndicatorRef", "DemIndicatorBehaviour", "DemIndicatorRef 2"]
    plan = one.give([
        names, [FIRST, "/L/Mil", "DEM_INDICATOR_CONTINUOUS", "/L/Red"],
        ["New", "/L/Mil", "BLINK", ""],
    ], apply="true")  # fmt: skip
    assert plan["errors"] == []
    refs = [(r["name"], r["values"]["DemIndicatorRef"]) for r in one.rows(kind)]
    assert sorted(refs) == [
        ("DemIndicatorAttribute", ["/L/Mil"]), ("DemIndicatorAttribute", ["/L/Mil"]),
        ("DemIndicatorAttribute_2", ["/L/Red"]),
    ]  # fmt: skip
    notes = "\n".join(plan["notes"])
    assert "“BLINK” is not a value that AUTOSAR has" in notes
    assert f"wants DemIndicatorBehaviour in each DemIndicatorAttribute, but the list has no value for it: {FIRST}" in notes  # fmt: skip # noqa: E501
    [healing] = [n for n in plan["notes"] if "DemIndicatorHealingCycleCounterThreshold" in n]
    assert healing.endswith(f": New, {FIRST}, {FIRST}.")
    header = [c.value for c in load_workbook(io.BytesIO(one.excel())).worksheets[0][1]]
    assert "DemIndicatorRef 2" in header
    assert one.give(one.excel())["total"] == 0
    plan = one.give([["Event", "DemIndicatorRef 3"], ["GearState_Implausible_8", "/L/Mil"]])
    assert "not for DemIndicatorAttribute 2" in plan["errors"][0]


def test_values_of_a_dtc_without_its_name(hub):
    one = hub()
    names = ["Event", "DemDTCSeverity", "DemEventId"]
    plan = one.give([names, [FIRST, "DEM_SEVERITY_NO_SEVERITY", "99"]], apply="true")
    severity = one.row(DTC_KIND, "DTC_EngineSpeed_1")["values"]["DemDTCSeverity"]
    assert severity == ["DEM_SEVERITY_NO_SEVERITY"]
    assert one.row(EVENT, FIRST)["values"]["DemEventId"] == ["1"]
    assert plan["notes"] == [
        "DemEventId is not taken from the list. A new event gets the next free one."
    ]
    plan = one.give([names, ["New", "DEM_SEVERITY_NO_SEVERITY", ""]])
    assert "no DTC" in plan["errors"][0]


def test_another_dtc_in_a_list_from_here(hub):
    """Only the name of the DTC is another one, and the cells next to it are those of the old."""
    one = hub()
    book = load_workbook(io.BytesIO(one.excel()))
    sheet = book.worksheets[0]
    column = [c.value for c in sheet[1]].index("DTC") + 1
    assert sheet.cell(2, 1).value == FIRST
    sheet.cell(2, column).value = "DTC_BrakePressure_2"
    book.save(out := io.BytesIO())
    plan = one.give(out.getvalue(), apply="true")
    assert (plan["errors"], plan["total"]) == ([], 1)
    assert one.row(EVENT, FIRST)["values"]["DemDTCRef"] == [f"{SET}/DTC_BrakePressure_2"]
    before = {"DemDtcValue": [str(0xC10100)], "DemDTCAttributesRef": [f"{SET}/Attributes_Low"]}
    assert before.items() <= one.row(DTC_KIND, "DTC_BrakePressure_2")["values"].items()


def test_without_dem(hub, client):
    files = {k: v for k, v in sample_files().items() if k not in (DEM, FIM)}
    one = hub(files)
    assert one.get("/lists/faults")["events"] == 0
    one.give([["Event"], ["A"]], status=400)
    assert client.get(f"{one.base}/lists/faults/sheet").status_code == 404


@pytest.mark.parametrize(("text", "code"), [
    ("0xC10011", 0xC10011), ("C10011", 0xC10011), ("c1-00-11", 0xC10011), ("U0100-11", 0xC10011),
    ("P0123 45", 0x012345), ("C1234-56", 0x523456), ("B1234-56", 0x923456), ("12648465", 0xC10011),
    ("0x1", 1),
])  # fmt: skip
def test_codes(text, code):
    assert read_code(text) == code


@pytest.mark.parametrize("text", ["0", "0xFFFFFF", "99999999", "0x1234567", "U0100", "-5"])
def test_no_codes(text):
    with pytest.raises(ToolError):
        read_code(text)


# Numbers that are there twice


def test_a_copy_has_the_same_id(hub):
    one = hub()
    assert one.get()["twice"] == []
    plan = one.change("copy", one.row(EVENT, FIRST), name="A_Copy")
    assert plan["notes"] == [
        f"DemEventId 1 is there 2 times: {FIRST}, A_Copy. The next free number is 9."
    ]
    [found] = one.get()["twice"]
    assert (found["column"], found["number"], found["free"]) == ("DemEventId", 1, 9)
    assert [c["name"] for c in found["containers"]] == [FIRST, "A_Copy"]
    # It is only said once, and not with every other change
    row = one.row(EVENT, "BrakePressure_OpenLoad_2")
    assert one.change("set", row, values={"DemEventAvailable": ["false"]})["notes"] == []
    plan = one.change("set", one.row(EVENT, "A_Copy"), values={"DemEventId": ["9"]})
    assert plan["notes"] == [] and one.get()["twice"] == []


def test_the_same_code(hub):
    one = hub()
    row = one.row(DTC_KIND, "DTC_BrakePressure_2")
    [note] = one.change("set", row, values={"DemDtcValue": ["0xC10000"]})["notes"]
    assert note.startswith("DemDtcValue 0xC10000 is there 2 times") and "free" not in note
    row = one.row("Dcm/DcmConfigSet/DcmDsp/DcmDspDid", "DID_CodingData")
    [note] = one.change("set", row, values={"DcmDspDidIdentifier": ["62477"]})["notes"]
    assert "0xF40D" in note


def test_the_same_ids_that_are_right(hub):
    """Two variants, two fault memories, and numbers that the build tool gives."""
    files = sample_files()
    files["DemoEcu/other/Dem.arxml"] = files[DEM].replace(FIRST.encode(), b"Another_Event")
    assert hub(files).get()["twice"] == []
    files = sample_files()
    files[DEM] = files[DEM].replace(b"<VALUE>2</VALUE>", b"<VALUE>1</VALUE>", 1)
    assert [t["column"] for t in hub(files).get()["twice"]] == ["DemEventId"]
    files[DEM] = files[DEM].replace(
        b"<VALUE>1</VALUE>", b"<IS-AUTO-VALUE>true</IS-AUTO-VALUE><VALUE>1</VALUE>"
    )
    assert hub(files).get()["twice"] == []
    one = hub()
    memory = "Dem/DemGeneral/DemPrimaryMemory"
    one.change("copy", one.row(memory, "DemPrimaryMemory"), name="Second")
    row = one.row("Dem/DemConfigSet/DemDTCAttributes", "Attributes_Low")
    one.change("set", row, values={"DemMemoryDestinationRef": ["/Demo/Dem/DemGeneral/Second"]})
    row = one.row(DTC_KIND, "DTC_BrakePressure_2")
    assert one.change("set", row, values={"DemDtcValue": ["0xC10000"]})["notes"] == []
