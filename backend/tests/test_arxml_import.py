"""ARXML from Excel, CSV, DBC and KCD."""

import csv
import io

import pytest
from openpyxl import Workbook, load_workbook
from test_arxml import CANIF, COM, ECUC, IPDU, PDUR, SIGNAL, arxml, lines  # noqa: F401

from app.sample import sample_dbc, sample_files

PDU = "EcuC/EcucPduCollection/Pdu"
RX = "CanIf/CanIfInitCfg/CanIfRxPduCfg"
TX = "CanIf/CanIfInitCfg/CanIfTxPduCfg"


@pytest.fixture
def hub(arxml, client):  # noqa: F811
    one = arxml()

    def sheet(kind, **query):
        answer = client.get(f"{one.base}/sheet", params={"kind": kind, **query})
        assert answer.status_code == 200, answer.text
        return answer.content

    def give(path, name, data, status=200, **form):
        answer = client.post(f"{one.base}/{path}", files={"file": (name, data)}, data=form)
        assert answer.status_code == status, answer.text
        return answer.json()

    one.sheet, one.give = sheet, give
    return one


def saved(book) -> bytes:
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_excel_and_back(hub):
    data = hub.sheet(SIGNAL)
    same = hub.give("sheet", "a.xlsx", data, apply="true")
    assert same["total"] == 0 and same["errors"] == [] and hub.states() == {}

    book = load_workbook(io.BytesIO(data))
    sheet = book["ComSignal"]
    names = [c.value for c in sheet[1]]
    at = {name: i + 1 for i, name in enumerate(names)}
    assert names[:3] == ["Name", "Parent", "File"]
    row = {sheet.cell(n, 1).value: n for n in range(2, sheet.max_row + 1)}
    sheet.cell(row["YawRate_CAN1"], at["ComBitSize"]).value = 13  # a number, as Excel makes it
    sheet.cell(row["EngineTemp_CAN1"], at["ComSignalInitValue"]).value = None
    sheet.append(
        ["Fresh_CAN1", None, None] + ["8" if n == "ComBitSize" else None for n in names[3:]]
    )
    book.save(out := io.BytesIO())
    plan = hub.give("sheet", "a.xlsx", out.getvalue())
    assert not plan["done"] and hub.states() == {}
    assert {(c["state"], c["name"]) for c in plan["changes"]} == {
        ("changed", "YawRate_CAN1"), ("changed", "EngineTemp_CAN1"), ("new", "Fresh_CAN1"),
    }  # fmt: skip
    hub.give("sheet", "a.xlsx", out.getvalue(), apply="true", print=plan["print"])
    assert hub.row(SIGNAL, "YawRate_CAN1")["values"]["ComBitSize"] == ["13"]
    assert "ComSignalInitValue" not in hub.row(SIGNAL, "EngineTemp_CAN1")["values"]
    assert hub.row(SIGNAL, "Fresh_CAN1")["values"] == {"ComBitSize": ["8"]}
    # The plan was for the files from before
    hub.give("sheet", "a.xlsx", data, status=409, apply="true", print=plan["print"])


def test_several_values_in_a_cell(hub):
    book = load_workbook(io.BytesIO(hub.sheet(IPDU)))
    sheet = book["ComIPdu"]
    at = [c.value for c in sheet[1]].index("ComIPduSignalRef") + 1
    refs = sheet.cell(2, at).value.split("\n")
    assert len(refs) == 3
    sheet.cell(2, at).value = "\n".join(refs[1:])
    hub.give("sheet", "a.xlsx", saved(book), apply="true")
    assert hub.row(IPDU, "BrakePressure_CAN1_IPdu")["values"]["ComIPduSignalRef"] == refs[1:]


def test_a_whole_module(hub):
    data = hub.sheet(SIGNAL, module=True)
    names = load_workbook(io.BytesIO(data)).sheetnames
    assert {"ComSignal", "ComIPdu", "ComTxMode"} <= set(names)
    assert hub.give("sheet", "a.xlsx", data)["total"] == 0


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_csv(hub, delimiter):
    rows = list(csv.reader(io.StringIO(hub.sheet(PDU, format="csv").decode("utf-8-sig"))))
    rows[1][rows[0].index("PduLength")] = "64"
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter).writerows(rows[:-1])
    plan = hub.give("sheet", "a.csv", out.getvalue().encode(), kind=PDU)
    assert [c["state"] for c in plan["changes"]] == ["changed"]
    # A row that is not there is only deleted when somebody asks for it
    plan = hub.give("sheet", "a.csv", out.getvalue().encode(), kind=PDU, remove="true")
    assert sorted(c["state"] for c in plan["changes"]) == ["changed", "gone"]
    assert "2 references" in plan["notes"][0]


def test_an_own_table(hub):
    """Not from here: only names and values, and a column that nothing has."""
    book = Workbook()
    for line in (["Name", "PduLength", "Remark"], ["Diag_Phys", 8, "x"], ["", None, None]):
        book.active.append(line)
    plan = hub.give("sheet", "a.xlsx", saved(book), kind=PDU, apply="true")
    assert plan["errors"] == [] and "Remark" in plan["notes"][0]
    assert hub.row(PDU, "Diag_Phys")["values"] == {"PduLength": ["8"]}


def test_a_table_with_mistakes_changes_nothing(hub):
    table = b"Name,PduLength\nA,8\nB,eight\nA,8\n1st,8\n,5\n"
    plan = hub.give("sheet", "a.csv", table, kind=PDU, apply="true")
    assert [e.partition(":")[0] for e in plan["errors"]] == ["Row 3", "Row 4", "Row 5", "Row 6"]
    assert not plan["done"] and hub.states() == {}


@pytest.mark.parametrize(("name", "data"), [
    ("a.xlsx", b"no"), ("a.csv", b""), ("a.csv", b"PduLength\n8\n"), ("a.pdf", b"x"),
])  # fmt: skip
def test_no_table(hub, name, data):
    hub.give("sheet", name, data, status=400, kind=PDU)


EVENT = "Dem/DemConfigSet/DemEventParameter"
DEBOUNCE = f"{EVENT}/DemDebounceAlgorithmClass/DemDebounceCounterBased"
DID = "Dcm/DcmConfigSet/DcmDsp/DcmDspDid"


def add(sheet, **values):
    """A new row, with the values of the first one where nothing else is said."""
    names = [c.value for c in sheet[1]]
    first = dict(zip(names, (c.value for c in sheet[2]))) | {"Parent": None, "File": None}
    sheet.append([values.get(n, first[n]) for n in names])


def test_a_new_event_with_all_that_belongs_to_it(hub):
    """Its DTC is new too, and its debouncing is in a container that has no values."""
    book = load_workbook(io.BytesIO(hub.sheet(EVENT, module=True)))
    assert "DemDebounceAlgorithmClass" not in book.sheetnames
    own = "/Demo/Dem/DemConfigSet"
    add(book["DemEventParameter"], Name="Fresh_Event", DemEventId=9, DemDTCRef=f"{own}/DTC_Fresh")
    add(book["DemDTC"], Name="DTC_Fresh", DemDtcValue=0xC1FF00)
    inner = f"{own}/Fresh_Event/DemDebounceAlgorithmClass"
    fast = f"{own}/Debounce_Fast"
    add(book["DemDebounceCounterBased"], Parent=inner, DemDebounceCounterBasedClassRef=fast)
    book.move_sheet("DemDebounceCounterBased", -20)  # the order of the sheets does not matter
    plan = hub.give("sheet", "a.xlsx", saved(book), apply="true")
    assert plan["errors"] == plan["notes"] == []
    assert {(c["name"], c["inside"]) for c in plan["changes"]} == {
        ("Fresh_Event", 2), ("DTC_Fresh", 0),
    }  # fmt: skip
    found = next(r for r in hub.rows(DEBOUNCE) if r["path"].startswith(inner))
    assert found["values"]["DemDebounceCounterBasedClassRef"] == [fast]
    # It looks as if the editor had written it, so taking out the rest leaves the file as it was
    gone, _new = lines(sample_files()[found["file"]], hub.file(found["file"]))
    assert gone == []


def test_a_new_event_without_its_debouncing(hub):
    own = "/Demo/Dem/DemConfigSet"
    table = f"Name,DemEventId,DemDTCRef\nA,20,{own}/DTC_No\nB,21,\n".encode()
    notes = hub.give("sheet", "a.csv", table, kind=EVENT)["notes"]
    assert any(n.startswith("A, B: there is no DemDebounceAlgorithmClass inside") for n in notes)
    assert f"DemDTCRef: there is no “{own}/DTC_No” in these files." in notes


def test_a_parent_that_is_not_there(hub):
    """A container with values of its own is never made on the way: its name can be a mistake."""
    for parent in ("/Demo/Dem/DemConfigSet/No_Event/DemDebounceAlgorithmClass", "/Demo/No/X"):
        table = f"Name,Parent\nDemDebounceCounterBased,{parent}\n".encode()
        [error] = hub.give("sheet", "a.csv", table, kind=DEBOUNCE)["errors"]
        assert "There is no" in error


def test_a_new_did(hub):
    """With its signal, its data and the function that reads it."""
    book = load_workbook(io.BytesIO(hub.sheet(DID, module=True)))
    dsp = "/Demo/Dcm/DcmConfigSet/DcmDsp"
    add(book["DcmDspDid"], Name="DID_Fresh", DcmDspDidIdentifier=0xF190)
    add(book["DcmDspDidSignal"], Parent=f"{dsp}/DID_Fresh", DcmDspDidDataRef=f"{dsp}/Data_Fresh")
    add(book["DcmDspData"], Name="Data_Fresh", DcmDspDataReadFnc="Demo_Read_Fresh")
    plan = hub.give("sheet", "a.xlsx", saved(book), apply="true")
    assert plan["errors"] == plan["notes"] == []
    [row] = [r for r in hub.rows(f"{DID}/DcmDspDidSignal") if "DID_Fresh" in r["path"]]
    assert row["values"]["DcmDspDidDataRef"] == [f"{dsp}/Data_Fresh"]


# Networks


def test_a_dbc_file(hub):
    data, before = sample_dbc().encode(), {f: hub.file(f) for f in (COM, CANIF, ECUC, PDUR)}
    first = hub.give("network", "bus.dbc", data)
    options = first["options"]
    assert options["nodes"][0] == {"name": "DemoEcu", "rx": 3, "tx": 3}
    assert options["controllers"] == ["CAN1"] and options["order"] == "msb"
    assert options["models"]["rx"] == ["BrakePressure_CAN1_RX", "WheelSpeed_CAN1_RX"]
    assert first["total"] == 0

    plan = hub.give("network", "bus.dbc", data, node="DemoEcu")
    assert plan["errors"] == [] and hub.states() == {}
    assert {m["name"]: m["state"] for m in plan["messages"]} == {
        "BrakePressure": "changed", "WheelSpeed": "same", "SteeringAngle": "new",
        "EngineSpeed": "same", "BatteryState": "changed", "GearState": "new",
    }  # fmt: skip
    hub.give("network", "bus.dbc", data, node="DemoEcu", apply="true", print=plan["print"])

    # One signal moved, one is new
    assert hub.row(SIGNAL, "BrakeActive_CAN1")["values"]["ComBitPosition"] == ["20"]
    refs = hub.row(IPDU, "BrakePressure_CAN1_IPdu")["values"]["ComIPduSignalRef"]
    assert refs[-1] == "/Demo/Com/ComConfig/BrakeTemp_CAN1" and len(refs) == 4
    # Longer and faster
    for name in ("BatteryState_CAN1_CanIf2PduR", "BatteryState_CAN1_PduR2Com"):
        assert hub.row(PDU, name)["values"]["PduLength"] == ["6"]
    [mode] = hub.rows("Com/ComConfig/ComIPdu/ComTxIPdu/ComTxModeTrue/ComTxMode", q="BatteryState")
    assert mode["values"]["ComTxModeTimePeriod"] == ["0.05"]
    # Only values and new parts: nothing that was there is gone
    for file, old in before.items():
        gone, _new = lines(old, hub.file(file))
        assert all(line.startswith("<VALUE>") for line in gone), file


def test_a_new_message_hangs_together(hub):
    hub.give("network", "bus.dbc", sample_dbc().encode(), node="DemoEcu", apply="true")
    rx = hub.row(RX, "SteeringAngle_CAN1_RX")["values"]
    assert rx["CanIfRxPduCanId"] == ["290"] and rx["CanIfRxPduDataLength"] == ["6"]
    lower = rx["CanIfRxPduRef"][0]
    assert lower.endswith("/SteeringAngle_CAN1_CanIf2PduR")
    route = "/Demo/PduR/PduRRoutingTables/PduRRoutingTable/SteeringAngle_CAN1"
    source, target = (
        hub.get("/container", path=f"{route}/{n}")["values"] for n in ("Source", "Target")
    )
    assert source["PduRSrcPduRef"] == [lower]
    ipdu = hub.row(IPDU, "SteeringAngle_CAN1_IPdu")["values"]
    assert target["PduRDestPduRef"] == ipdu["ComPduIdRef"]
    # Only the signals for this node, with the highest bit of a big-endian signal, as the others
    assert [r.rpartition("/")[2] for r in ipdu["ComIPduSignalRef"]] == [
        "SteeringAngle_CAN1", "SteeringValid_CAN1",
    ]  # fmt: skip
    angle = hub.row(SIGNAL, "SteeringAngle_CAN1")["values"]
    assert (angle["ComBitPosition"], angle["ComSignalEndianness"]) == (["7"], ["BIG_ENDIAN"])
    assert angle["ComSignalType"] == ["SINT16"]
    # Sent, with a long CAN ID and a cycle
    tx = hub.row(TX, "GearState_CAN1_TX")["values"]
    assert tx["CanIfTxPduCanId"] == [str(2566852096 & 0x1FFFFFFF)]
    assert tx["CanIfTxPduCanIdType"] == ["EXTENDED_CAN"]
    [mode] = hub.rows("Com/ComConfig/ComIPdu/ComTxIPdu/ComTxModeTrue/ComTxMode", q="GearState")
    assert mode["values"]["ComTxModeTimePeriod"] == ["0.02"]
    assert hub.row(SIGNAL, "GearRatio_CAN1")["values"]["ComSignalType"] == ["SINT16"]
    # No number is there twice
    for kind, column in ((SIGNAL, "ComHandleId"), (IPDU, "ComIPduHandleId")):
        ids = [r["values"][column][0] for r in hub.rows(kind)]
        assert len(ids) == len(set(ids))
    # And all references go somewhere
    known = {c["path"] for k in hub.get()["kinds"] for c in hub.rows(k["kind"])}
    for kind in (k["kind"] for k in hub.get()["kinds"]):
        for row in hub.rows(kind):
            for column, texts in row["values"].items():
                assert not column.endswith("Ref") or kind.startswith("BswM") or set(texts) <= known


def test_the_same_file_twice_changes_nothing_more(hub):
    data = sample_dbc().encode()
    hub.give("network", "bus.dbc", data, node="DemoEcu", apply="true")
    again = hub.give("network", "bus.dbc", data, node="DemoEcu", apply="true")
    assert again["total"] == 0 and {m["state"] for m in again["messages"]} == {"same"}


def test_the_other_end_of_a_big_endian_signal(arxml, client):  # noqa: F811
    """The tool that wrote these files names the lowest bit."""
    files = sample_files()
    files[COM] = files[COM].replace(b"<VALUE>31</VALUE>", b"<VALUE>36</VALUE>")
    one = arxml(files)
    sent = {"file": ("bus.dbc", sample_dbc().encode())}
    form = {"node": "DemoEcu", "apply": "true"}
    answer = client.post(f"{one.base}/network", files=sent, data=form).json()
    assert answer["options"]["order"] == "lsb"
    assert one.row(SIGNAL, "YawRate_CAN1")["values"]["ComBitPosition"] == ["36"]
    assert one.row(SIGNAL, "SteeringAngle_CAN1")["values"]["ComBitPosition"] == ["8"]


def test_it_asks_when_the_files_do_not_say_it(arxml, client):  # noqa: F811
    files = sample_files()
    files[COM] = files[COM].replace(b"<VALUE>31</VALUE>", b"<VALUE>2</VALUE>")
    one = arxml(files)

    def give(**form):
        sent = {"file": ("bus.dbc", sample_dbc().encode())}
        form = {"node": "DemoEcu", "apply": "true", **form}
        return client.post(f"{one.base}/network", files=sent, data=form).json()

    answer = give()
    assert "big-endian" in answer["errors"][0] and not answer["done"] and one.states() == {}
    assert give(order="lsb")["done"]


def test_no_message_to_copy(arxml, client):  # noqa: F811
    files = sample_files()
    del files[PDUR]
    one = arxml(files)
    sent = {"file": ("bus.dbc", sample_dbc().encode())}
    answer = client.post(f"{one.base}/network", files=sent, data={"node": "DemoEcu"}).json()
    state = {m["name"]: (m["state"], m["why"]) for m in answer["messages"]}
    assert state["GearState"][0] == "skipped" and "AUTOSAR editor" in state["GearState"][1]


def test_a_message_with_several_layouts(hub):
    text = sample_dbc().replace("SG_ GearState :", "SG_ GearState M :")
    text = text.replace("SG_ GearRatio :", "SG_ GearRatio m1 :")
    answer = hub.give("network", "bus.dbc", text.encode(), node="DemoEcu")
    [gear] = [m for m in answer["messages"] if m["name"] == "GearState"]
    assert gear["state"] == "skipped" and "IpduM" in gear["why"]


def test_what_the_file_does_not_have_stays(hub):
    text = sample_dbc()
    start, end = text.index("BO_ 289"), text.index("BO_ 290")
    answer = hub.give("network", "a.dbc", (text[:start] + text[end:]).encode(), node="DemoEcu")
    assert [m["name"] for m in answer["messages"] if m["state"] == "gone"] == ["WheelSpeed_CAN1_RX"]
    assert "gone" not in {c["state"] for c in answer["changes"]}


def test_kcd(hub):
    data = b"""<NetworkDefinition xmlns="http://kayak.2codeornot2code.org/1.0"><Document/>
      <Node id="1" name="DemoEcu"/><Node id="2" name="Gateway"/>
      <Bus name="CAN1"><Message id="0x201" name="BatteryState" length="4" interval="200">
        <Producer><NodeRef id="1"/></Producer>
        <Signal name="BatteryVoltage" offset="0" length="14">
          <Consumer><NodeRef id="2"/></Consumer></Signal>
      </Message></Bus></NetworkDefinition>"""
    hub.give("network", "a.kcd", data, node="DemoEcu", apply="true")
    assert hub.row(SIGNAL, "BatteryVoltage_CAN1")["values"]["ComBitSize"] == ["14"]


@pytest.mark.parametrize(("name", "data"), [
    ("a.dbc", b"no"), ("a.kcd", b"<a/>"), ("a.ldf", b""), ("a.dbc", b"\xff\x00"),
])  # fmt: skip
def test_no_network(hub, name, data):
    assert hub.give("network", name, data, status=400)["detail"]


def test_two_controllers(arxml, client):  # noqa: F811
    """The same CAN ID can be on both, so somebody has to say which one the file is for."""
    files = sample_files()
    files[CANIF] = files[CANIF].replace(b"BrakePressure_CAN1_RX", b"BrakePressure_CAN2_RX")
    one = arxml(files)
    parent = one.row("CanIf/CanIfCtrlDrvCfg/CanIfCtrlCfg", "CAN1")
    one.change("copy", parent, name="CAN2")
    hoh = "CanIf/CanIfInitCfg/CanIfHohCfg/CanIfHrhCfg"
    one.change("copy", one.row(hoh, "Hrh_CAN1"), name="Hrh_CAN2")
    to = {"CanIfHrhCanCtrlIdRef": ["/Demo/CanIf/CanIfCtrlDrvCfg/CAN2"]}
    one.change("set", one.row(hoh, "Hrh_CAN2"), values=to)
    to = {"CanIfRxPduHrhIdRef": ["/Demo/CanIf/CanIfInitCfg/HohCfg/Hrh_CAN2"]}
    one.change("set", one.row(RX, "BrakePressure_CAN2_RX"), values=to)

    def give(**form):
        sent = {"file": ("bus.dbc", sample_dbc().encode())}
        form = {"node": "DemoEcu", **form}
        return client.post(f"{one.base}/network", files=sent, data=form).json()

    asked = give()
    assert asked["options"]["controllers"] == ["CAN1", "CAN2"] and "several" in asked["errors"][0]
    states = {m["name"]: m["state"] for m in give(controller="CAN1")["messages"]}
    assert states["BrakePressure"] == "new" and states["WheelSpeed"] == "same"
    answer = give(controller="CAN2")
    assert answer["options"]["models"]["rx"] == ["BrakePressure_CAN2_RX"]
    states = {m["name"]: m["state"] for m in answer["messages"]}
    assert states["BrakePressure"] == "changed" and states["WheelSpeed"] == "new"


def test_a_controller_that_cannot_be_found_is_no_second_one(arxml, client):  # noqa: F811
    files = sample_files()
    files[CANIF] = files[CANIF].replace(b"HohCfg/Hth_CAN1<", b"HohCfg/Gone<")
    one = arxml(files)
    sent = {"file": ("bus.dbc", sample_dbc().encode())}
    answer = client.post(f"{one.base}/network", files=sent, data={"node": "DemoEcu"}).json()
    assert answer["errors"] == [] and answer["options"]["controllers"] == ["CAN1"]
