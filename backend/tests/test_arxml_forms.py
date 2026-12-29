"""The lists as somebody in a project fills them in, and descriptions."""

import csv
import io
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook
from test_arxml import arxml  # noqa: F401
from test_arxml_lists import DATA, DID, INFO, ROUTINE, old_files

from app.arxml.forms import ORDER

EVENT, DTC = "Dem/DemConfigSet/DemEventParameter", "Dem/DemConfigSet/DemDTC"
BLOCK = "NvM/NvMBlockDescriptor"
READ, WRITE = (f"{INFO}/DcmDspDid{w}" for w in ("Read", "Write"))
TITLES = 4  # the row


@pytest.fixture
def forms(arxml, client):  # noqa: F811
    def start(files=None):
        one = arxml(files)

        def form(what="project"):
            answer = client.get(f"{one.base}/lists/{what}/form")
            assert answer.status_code == 200, answer.text
            return load_workbook(io.BytesIO(answer.content))

        def give(book, what="project", status=200, **more):
            """An Excel file, or rows for a CSV file."""
            out = io.BytesIO()
            if isinstance(book, list):
                csv.writer(text := io.StringIO()).writerows(book)
                name, out = "a.csv", io.BytesIO(text.getvalue().encode())
            else:
                name = "a.xlsx"
                book.save(out)
            answer = client.post(
                f"{one.base}/lists/{what}", files={"file": (name, out.getvalue())}, data=more
            )
            assert answer.status_code == status, answer.text
            return answer.json()

        def take(book, what="project"):
            plan = give(book, what)
            assert not plan["errors"], plan["errors"]
            return give(book, what, apply=True, print=plan["print"])

        def values(kind, name):
            [row] = [r for r in one.get("/rows", kind=kind)["rows"] if r["name"] == name]
            return {k: [v.rpartition("/")[2] for v in vs] for k, vs in row["values"].items()}

        one.form, one.give, one.take, one.values = form, give, take, values
        one.inside = lambda kind, under: one.get("/rows", kind=kind, under=under)["rows"]
        return one

    return start


def titles(sheet):
    return [c.value for c in sheet[TITLES] if c.value]


def rows(sheet):
    names = titles(sheet)
    lines = [dict(zip(names, (c.value for c in line))) for line in sheet.iter_rows(TITLES + 1)]
    return [{k: v for k, v in line.items() if v} for line in lines if line[names[0]]]


def add(sheet, *lines):
    """Fills in the first empty rows."""
    names, at = titles(sheet), TITLES + 1
    while any(sheet.cell(at, n + 1).value for n in range(len(names))):
        at += 1
    for number, line in enumerate(lines, at):
        for title, text in line.items():
            sheet.cell(number, names.index(title) + 1).value = text
    return at


def cell(sheet, name, title):
    names = titles(sheet)
    key = next(i for i, t in enumerate(names) if t.endswith(" name"))
    [row] = [r for r in sheet.iter_rows(TITLES + 1) if r[key].value == name]
    return row[names.index(title)]


def states(plan):
    return {r["name"]: r["state"] for r in plan["rows"] if r["state"] in ("new", "changed")}


@pytest.mark.parametrize("what", [*ORDER, "project"])
@pytest.mark.parametrize("old", [False, True])
def test_a_form_as_it_is_changes_nothing(forms, what, old):
    if old and what == "faults":
        return
    one = forms(old_files() if old else None)
    book = one.form(what)
    assert book.sheetnames[0] == "Guide"
    assert book["Choices"].sheet_state == book["doc-parse"].sheet_state == "hidden"
    plan = one.give(book, what)
    assert (plan["errors"], plan["total"]) == ([], 0)
    assert plan["rows"] and {r["state"] for r in plan["rows"]} == {"same"}


def test_what_a_form_shows(forms):
    book = forms().form()
    assert book.sheetnames == [
        "Guide", "Events and DTCs", "DIDs", "Routines", "NvM blocks", "Choices", "doc-parse",
    ]  # fmt: skip
    fault, did = rows(book["Events and DTCs"])[0], rows(book["DIDs"])[2]
    assert fault["Description"] == "Engine speed: short to ground"
    assert (fault["DTC code"], fault["DTC severity"]) == ("0xC10000", "CHECK_AT_NEXT_HALT")
    assert (fault["Aging allowed"], fault["Function IDs (FID)"], fault["Inhibition mask"]) == (
        "Yes", "Fid_EngineSpeed", "LAST_FAILED",
    )  # fmt: skip
    assert (did["DID"], did["Length (byte)"], did["Access"]) == ("0x0100", "4", "Read + write")
    assert did["Read: Extended"] == did["Write: Extended"] == "x" and "Read: All" not in did
    routine, block = rows(book["Routines"])[0], rows(book["NvM blocks"])[0]
    assert (routine["Signal direction"], routine["Length (byte)"]) == ("StartRoutineOut", "1")
    assert (block["Block management type"], block["Block use CRC"]) == ("NATIVE", "No")
    # No names of AUTOSAR in the titles that are not folded, but they can be looked up
    for sheet in book.worksheets[1:5]:
        names = titles(sheet)
        assert not [
            t for t in names[: names.index("Same as")] if re.match("(Dem|Dcm|NvM|FiM)[A-Z]", t)
        ]
    faults = book["Events and DTCs"]
    severity = faults.cell(TITLES, titles(faults).index("DTC severity") + 1)
    assert severity.comment.text == "AUTOSAR: DemDTC/DemDTCSeverity"
    lamp = faults.cell(TITLES, titles(faults).index("Indicator behaviour") + 1)
    assert "Not used in your files yet" in lamp.comment.text


@pytest.mark.parametrize("what", ORDER)
@pytest.mark.parametrize("old", [False, True])
def test_every_attribute_is_in_the_form(forms, what, old):
    if old and what == "faults":
        return
    about = forms(old_files() if old else None).get(f"/lists/{what}")
    there = " ".join(c["autosar"] for c in about["columns"])
    missing = {
        a["name"].rpartition("/")[2] for a in about["attributes"]
        if not a.get("is_name") and a["name"].rpartition("/")[2] not in there
    }  # fmt: skip
    missing.discard("DcmDspDidControlMaskBitPosition")  # several for a DID, but not for a signal
    # Only what several share, and what follows from the other columns
    assert not [
        m for m in missing if not re.search("(Attributes|Info|Data|Authorization|DTC|Class)Ref$", m)
    ]
    assert len({c["title"] for c in about["columns"]}) == len(about["columns"])


def test_a_fault_with_all_attributes(forms):
    """Each column gets a value, and the next form has all of them."""
    one = forms()
    book = one.form("faults")
    sheet, about = book["Events and DTCs"], one.get("/lists/faults")
    folded = [d for d in sheet.column_dimensions.values() if d.hidden and d.outlineLevel == 1]
    assert folded and sum(c["more"] for c in about["columns"]) > 20
    choices = {}
    for rule in sheet.data_validations.dataValidation:
        [cells] = rule.sqref.ranges
        area = rule.formula1.partition("!")[2].replace("$", "")
        listed = book["Choices"][area]
        listed = [c[0].value for c in listed] if isinstance(listed, tuple) else [listed.value]
        choices[titles(sheet)[cells.min_col - 1]] = listed
    line, skip = {}, {"Same as", "Description", "DTC name", "Debounce counter class"}
    own = {"Event name": "Full", "DTC code": "0xC10500", "Function IDs (FID)": "Fid_New"}
    for number, column in enumerate(about["columns"]):
        title, last = column["title"], column["autosar"].rpartition("/")[2]
        if title in own:
            line[title] = own[title]
        elif title in choices and title not in skip:
            line[title] = choices[title][-1]
        elif title not in skip:
            line[title] = (
                f"/Other/{title.replace(' ', '_')}" if last.endswith("Ref")
                else f"Fnc_{number}" if last.endswith("Fnc") else str(number + 1)
            )  # fmt: skip
    line["DTC priority"] = "3"
    add(sheet, line)
    plan = one.take(book, "faults")
    assert states(plan)["Full"] == "new"
    again = one.form("faults")
    [full] = [r for r in rows(again["Events and DTCs"]) if r["Event name"] == "Full"]
    differs = {t: (v, full.get(t)) for t, v in line.items() if full.get(t) != v}
    assert not differs
    assert one.give(again, "faults")["total"] == 0


def test_another_debounce_profile(forms):
    one = forms()

    def change(**cells):
        book = one.form("faults")
        for title, text in cells.items():
            cell(
                book["Events and DTCs"], "EngineSpeed_ShortToGround_1", title.replace("_", " ")
            ).value = text
        plan = one.take(book, "faults")
        [row] = [r for r in rows(one.form("faults")["Events and DTCs"])
                 if r["Event name"] == "EngineSpeed_ShortToGround_1"]  # fmt: skip
        return plan["total"], row["Debounce counter class"], row["Counter increment step size"]

    # Its limits come with it, and nothing else changes
    assert change(Debounce_counter_class="Debounce_Slow") == (1, "Debounce_Slow", "8")
    total, profile, step = change(
        Debounce_counter_class="Debounce_Fast", Counter_increment_step_size="32"
    )
    assert step == "32" and profile not in ("Debounce_Slow", "Debounce_Fast")


def test_new_ones_in_all_sheets(forms):
    one = forms()
    book = one.form()
    add(book["Events and DTCs"], {
        "Event name": "Oil_Low", "Description": "No oil", "DTC code": "0xC10500",
        "DTC severity": "CHECK_IMMEDIATELY",
        "Function IDs (FID)": "Fid_EngineSpeed, Fid_WheelSpeed",
        "Inhibition mask": "TESTED",
    })  # fmt: skip
    add(book["DIDs"], {
        "DID": "0xF450", "DID name": "DID_Oil", "Signal": "Level", "Byte position": "0",
        "Length (byte)": "12 bit", "Access": "Read", "Read: All": "x",
    }, {"Signal": "Heat", "Byte position": "2", "Length (byte)": "2"})  # fmt: skip
    add(book["Routines"], {
        "RID": "0x0204", "Routine name": "RID_Pump", "Start routine function": "App_Start",
        "Signal direction": "StartRoutineIn", "Signal": "Time", "Byte position": "0",
        "Length (byte)": "2", "Data type": "UINT16", "Allowed: Extended": "x",
    }, {"RID": "0x0204", "Routine name": "RID_Pump", "Signal direction": "stoproutineout",
        "Signal": "State", "Byte position": "1", "Length (byte)": "1"})  # fmt: skip
    add(book["NvM blocks"], {
        "Block name": "NvM_Oil", "NV block length (byte)": "12",
        "Block management type": "REDUNDANT", "Block use CRC": "yes",
        "Block CRC type": "CRC16", "Fee block": "/Demo/Fee/NvM_Oil",
    })  # fmt: skip
    plan = one.take(book)
    assert states(plan) == dict.fromkeys(("Oil_Low", "DID_Oil", "RID_Pump", "NvM_Oil"), "new")
    assert {r["name"]: r["list"] for r in plan["rows"]}["RID_Pump"] == "routines"
    assert one.values(DTC, "DTC_C10500")["DemDTCSeverity"] == ["DEM_SEVERITY_CHECK_IMMEDIATELY"]
    found = {r["name"]: r["about"] for r in one.get("/rows", kind=EVENT)["rows"]}
    assert found["Oil_Low"] == "No oil"
    [did] = [r for r in one.get("/rows", kind=DID)["rows"] if r["name"] == "DID_Oil"]
    signals = {r["name"]: r["values"] for r in one.inside(f"{DID}/DcmDspDidSignal", did["path"])}
    assert {n: v["DcmDspDidDataPos"] for n, v in signals.items()} == {
        "Level": ["0"],
        "Heat": ["16"],
    }
    sizes = [one.values(DATA, v["DcmDspDidDataRef"][0].rpartition("/")[2])["DcmDspDataSize"]
             for v in signals.values()]  # fmt: skip
    assert sizes == [["12"], ["16"]]
    # Read in all sessions means that none is named
    [read] = one.inside(READ, did["values"]["DcmDspDidInfoRef"][0])
    assert "DcmDspDidReadSessionRef" not in read["values"]
    block = one.values(BLOCK, "NvM_Oil")
    assert block["NvMBlockManagementType"] == ["NVM_BLOCK_REDUNDANT"]
    assert (block["NvMBlockUseCrc"], block["NvMBlockCrcType"]) == (["true"], ["NVM_CRC16"])
    [routine] = [r for r in one.get("/rows", kind=ROUTINE)["rows"] if r["name"] == "RID_Pump"]
    [stop] = one.inside(f"{ROUTINE}/DcmDspStopRoutine/DcmDspStopRoutineOut/"
                        "DcmDspStopRoutineOutSignal", routine["path"])  # fmt: skip
    assert (stop["name"], stop["values"]["DcmDspRoutineSignalPos"]) == ("State", ["8"])
    # And the next form has all of it, so that it changes nothing
    again = one.form()
    assert rows(again["DIDs"])[3]["Length (byte)"] == "12 bit"
    assert rows(again["DIDs"])[3]["Read: All"] == "x"
    assert one.give(again)["total"] == 0


def test_who_can_read_and_write(forms):
    one = forms()

    def change(name, **cells):
        book = one.form("dids")
        for title, text in cells.items():
            cell(book["DIDs"], name, title.replace("_", ": ")).value = text
        plan = one.give(book, "dids")
        if plan["errors"]:
            return plan["errors"]
        one.take(book, "dids")
        [row] = [r for r in rows(one.form("dids")["DIDs"]) if r["DID name"] == name]
        assert one.give(one.form("dids"), "dids")["total"] == 0
        return {k: v for k, v in row.items() if k == "Access" or ": " in k}

    # Not to write any more. The ticks for it do not matter then
    assert change("DID_CodingData", Access="Read") == {"Access": "Read", "Read: Extended": "x"}
    # The others share DidInfo_r, and stay as they are
    assert change("DID_VehicleSpeed", Access="Read + write", Write_Default="x") == {
        "Access": "Read + write", "Read: Extended": "x", "Write: Default": "x",
    }  # fmt: skip
    battery = rows(one.form("dids")["DIDs"])[1]
    assert battery["Access"] == "Read"
    assert change("DID_VehicleSpeed", Read_All="x", Read_Extended=None, Write_Extended="x") == {
        "Access": "Read + write", "Read: All": "x", "Write: Default": "x", "Write: Extended": "x",
    }  # fmt: skip
    assert "both ticked" in change("DID_VehicleSpeed", Read_Extended="x")[0]


def test_a_list_of_the_company(forms):
    """With some rows above the titles, other titles, and columns that only the company knows."""
    one = forms()
    plan = one.take([
        ["Fault list", "", ""], ["Project X", "Version 3", ""], [],
        ["Fault", "Owner", "DTC code", "Severity", "Fault text"],
        ["Oil_Low", "Team 1", "0xC10500", "NO_SEVERITY", "No oil"],
    ], "faults")  # fmt: skip
    assert states(plan) == {"Oil_Low": "new"}
    assert any("Owner" in note for note in plan["notes"])
    # And with the row as it is in Excel, if something is wrong
    plan = one.give([[], [], ["Event name", "DTC code"], ["Other", "0xZZ"]], "faults")
    assert plan["errors"][0].startswith("Row 4: ")
    plan = one.give([["DTC code", "DTC severity"], ["0xC1", ""]], "faults", 400)
    assert "no column “Event name”" in plan["detail"]


@pytest.mark.parametrize(
    "sheet, line, text",
    [
        ("Events and DTCs", {"DTC code": "0xC1"}, "has no"),
        ("Events and DTCs", {"Event name": "New", "DTC code": "0xC1", "DTC severity": "Bad"},
         "for DTC severity"),
        ("DIDs", {"DID name": "New"}, "needs a “DID”"),
        ("DIDs", {"DID": "0xF1", "DID name": "New", "Signal": "A", "Byte position": "0",
                  "Length (byte)": "two"}, "no number of bytes"),
        ("DIDs", {"DID": "0xF1", "DID name": "New", "Access": "Maybe"}, "is not one of: Read"),
        ("DIDs", {"Signal": "A", "Byte position": "1"}, None),  # one more of the row above
        ("Routines", {"RID": "0x1", "Routine name": "New", "Signal": "A"}, "“Signal direction”"),
        ("Routines", {"RID": "0x1", "Routine name": "New", "Signal": "A",
                      "Signal direction": "Pause"}, "is not one of: StartRoutineIn"),
        ("NvM blocks", {"Block name": "New", "Block management type": "Paper"},
         "for Block management type"),
    ],
)  # fmt: skip
def test_mistakes(forms, sheet, line, text):
    one = forms()
    book = one.form()
    row = add(book[sheet], line)
    plan = one.give(book)
    said = [*plan["errors"], *plan["notes"]]
    if text is None:
        assert states(plan) == {"DID_CodingData": "changed"} and not plan["errors"]
        return
    assert any(text in one for one in said), said
    assert not plan["errors"] or plan["errors"][0].startswith(f"{sheet}: Row {row}: ")
    assert not any("DcmDsp" in one or "DemDTC" in one for one in plan["errors"])


def test_sheets_that_are_not_there(forms, client):
    one = forms()
    book = one.form()
    book["DIDs"].title = "My DIDs"
    del book["Routines"]
    plan = one.give(book)
    assert plan["total"] == 0 and {r["list"] for r in plan["rows"]} == {"faults", "blocks"}
    assert "Not read, because the sheet is not there any more: DIDs, Routines." in plan["notes"]
    # The page for one list reads that one of the whole file, or says that it is not in it
    assert "other tables" in one.give(one.form("blocks"), "dids", 400)["detail"]
    # Files without Dem have no sheet for it
    old = forms(old_files())
    assert "Events and DTCs" not in old.form().sheetnames
    assert [x["list"] for x in old.get("/lists/project")["lists"]] == ["dids", "routines", "blocks"]
    assert client.get(f"{old.base}/lists/faults/form").status_code == 404


def test_the_example_in_the_repository(forms):
    """It has to fit to the example project, and to the columns that a form has now."""
    file = Path(__file__).parents[2] / "examples/project-lists.xlsx"
    one, book = forms(), load_workbook(file)
    now = one.form()
    for sheet in now.worksheets[1:5]:
        assert titles(book[sheet.title]) == titles(sheet)
    plan = one.take(book)
    assert states(plan) == dict.fromkeys((
        "OilPressure_Low", "OilTemp_SensorLost", "DID_OilState", "DID_OilLimit",
        "RID_OilPumpTest", "NvM_OilLimit",
    ), "new")  # fmt: skip
    assert not [note for note in plan["notes"] if "changed after" in note or "Left out" in note]


def test_titles_and_values_from_before(forms):
    """Files of the first version had everyday words, and somebody can still have one."""
    one = forms()
    plan = one.take([
        ["RID", "Routine name", "Parameter of", "Parameter", "Start byte", "Length (byte)"],
        ["0x0204", "RID_Pump", "Start request", "Time", "0", "2"],
        ["", "", "Results response", "State", "0", "1"],
    ], "routines")  # fmt: skip
    assert states(plan) == {"RID_Pump": "new"}
    found = [r["Signal direction"] for r in rows(one.form("routines")["Routines"])[2:]]
    assert found == ["StartRoutineIn", "RequestRoutineResultsOut"]
    # And no signal for the response of the start, which the one that it is made like has
    out = f"{ROUTINE}/DcmDspStartRoutine/DcmDspStartRoutineOut"
    assert "RID_Pump" not in str([r["path"] for r in one.get("/rows", kind=out)["rows"]])
    plan = one.take([
        ["Fault name", "DTC code", "Severity", "Debounce profile", "If conditions are off"],
        ["Oil_Low", "0xC10500", "Check immediately", "Debounce_Slow", "Freeze"],
    ], "faults")  # fmt: skip
    assert states(plan) == {"Oil_Low": "new"}


def test_the_columns_for_the_page(forms):
    about = forms().get("/lists/dids")
    columns = {c["title"]: c for c in about["columns"]}
    assert columns["DID"]["need"] and not columns["Description"]["need"]
    assert columns["Length (byte)"]["autosar"] == "DcmDspData/DcmDspDataSize"
    assert columns["Read: Extended"]["example"] == "x"


def test_descriptions(forms):
    one = forms()

    def about(name="DID_CodingData"):
        return {r["name"]: r["about"] for r in one.get("/rows", kind=DID)["rows"]}[name]

    def set_to(text):
        return one.take([["Name", "Description"], ["DID_CodingData", text]], "dids")

    assert about() == "Coding data"
    plan = set_to("What <this> & that is")
    assert about() == "What <this> & that is"
    [change] = plan["changes"]
    assert change["values"] == [
        {"column": "Description", "a": ["Coding data"], "b": ["What <this> & that is"]}
    ]
    assert set_to("")["total"] == 0  # empty is as it was
    set_to("-")
    assert about() == ""
    set_to("Again")
    assert about() == "Again"
    # A new one is not described like the one that it is made like
    one.take([["DID", "DID name", "Same as"], ["0x0102", "DID_New", "DID_CodingData"]], "dids")
    assert about("DID_New") == ""


def test_taking_a_value_away(forms):
    one = forms()
    assert one.values(BLOCK, "NvM_Demo_EngineSpeed")["NvMRamBlockDataAddress"]
    one.take([["Block name", "RAM block data address"], ["NvM_Demo_EngineSpeed", "-"]], "blocks")
    assert "NvMRamBlockDataAddress" not in one.values(BLOCK, "NvM_Demo_EngineSpeed")
