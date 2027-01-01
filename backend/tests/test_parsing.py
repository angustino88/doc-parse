import pytest

from app import output
from app.parsing.configuration import Reader
from app.parsing.expression import Evaluator, NotConstant
from app.parsing.initialiser import declarations
from app.parsing.scan import find_variants, is_needed, is_useful
from app.sample import sample_files


def table(configuration, id):
    return next(t for t in configuration.tables if t.id == id)


def column(found, name):
    index = [c.name for c in found.columns].index(name)
    return [row.cells[index] for row in found.rows]


def test_finds_variants_and_overlays(configurations):
    assert set(configurations) == {"alpha", "beta", "beta-b1"}


def test_only_useful_files():
    assert is_useful("a/gen/x/CanIf_PBcfg.c") and is_useful("a/Dem_DDL.csv")
    assert not is_useful("a/.git/config.c") and not is_useful("a/tool.exe")


@pytest.mark.parametrize("below, left_out", [
    ([], set()), ([""], set()),
    (["ecu/bsw"], {"x/a.arxml", "ecu/src/a.c", "two/gen/A/Dem_Cfg.h"}),
    (["ecu/bsw/gen/"], {"x/a.arxml", "ecu/src/a.c", "two/gen/A/Dem_Cfg.h"}),
    # The variant of another board needs all of the variant around it
    (["ecu/bsw/gen/A/b1"],
     {"x/a.arxml", "ecu/src/a.c", "two/gen/A/Dem_Cfg.h", "ecu/bsw/gen/B/a.c"}),
    (["ecu/bsw/gen/B", "two/gen/A"],
     {"x/a.arxml", "ecu/src/a.c", "ecu/bsw/gen/A/a.c", "ecu/bsw/gen/A/b1/a.c"}),
])  # fmt: skip
def test_what_a_folder_needs(below, left_out):
    paths = {
        "ecu/bsw/gen/A/a.c", "ecu/bsw/gen/A/b1/a.c", "ecu/bsw/gen/B/a.c", "ecu/bsw/inc/a.h",
        "ecu/bsw/cfg/a.arxml", "ecu/static/a.h", "ecu/src/a.c", "x/a.arxml", "two/gen/A/Dem_Cfg.h",
    }  # fmt: skip
    assert {p for p in paths if not is_needed(p, below)} == left_out


def test_nothing_found_in_other_code():
    assert find_variants(["src/main.c", "src/util.h"]) == []


@pytest.mark.parametrize("variant", ["alpha", "beta", "beta-b1"])
def test_example_fits_together(configurations, variant):
    states = {c.id: c.state for c in configurations[variant].checks}
    assert "failed" not in states.values(), states


def test_values_have_symbols_numbers_and_links(configurations):
    beta = configurations["beta"]
    sent = table(beta, "CanIf.CanIf_TxPduGen_a")
    assert sent.rows[1].name == "BrakePressure_1_Beta_OUT"
    can_id = column(sent, "TxPduCanId")[1]
    assert (can_id["r"], can_id["v"]) == ("0x110", 0x110)
    assert list(column(sent, "CanIf_TxBufferConfigPtr")[1]["to"]) == [
        "CanIf.CanIf_TxBufferGen_a", 1,
    ]  # fmt: skip


def test_fields_inside_if_depend_on_the_variant(configurations):
    def names(variant):
        found = table(configurations[variant], "Com.Com_Prv_xTxSigCfg_acst")
        return [c.name for c in found.columns]

    assert "idxOldValue_uo" in names("beta")
    assert "idxOldValue_uo" not in names("alpha")


def test_dem_bits(configurations):
    found = table(configurations["beta"], "Dem.Dem_EvtParam_32")
    assert column(found, "data2.EventPriority")[2]["v"] == 1
    assert found.rows[0].kind == "dummy"


def test_names_of_bits_from_the_comment_in_the_header(configurations):
    found = table(configurations["alpha"], "Dem.Dem_EvtParam_32")
    names = [c.name for c in found.columns]
    assert "data2.EventUserDefinedDTCOrigin" in names
    assert "data4.DebounceBehavior" in names


_OTHER_LAYOUT = {
    "p/gen/A/Dem_Cfg_Events.h": """
typedef struct
{
\tuint8 data1;  // EnableConditions
\tuint8 data2;  // EventPriority
\tuint8 data3;  // AgingThreshold
\tuint8 data4;  // DebounceParamSettingIndex
} Dem_EvtParam_8Type;

typedef struct
{
\tuint32 data5;  // DebounceBehavior, IsRecoverable,
\t               // DebounceMethodIndex
\tuint32 data6;  /* Category,
\t                * Significance */
\tuint32 data7;  // First, Second, Third
} Dem_EvtParam_32Type;

#define DemConf_DemEventParameter_Open  1u
#define DemConf_DemEnableCondition_IgnitionOn  0u
#define DEM_ENCOGRPIDX_Running  1u
#define DEM_ENCOGROUP_Running  { 1u }
#define DEM_ENCO_OPEN  (DEM_ENCOGRPIDX_Running)
#define DEM_DEBPARAM_IDX_OPEN  1u
#define DEM_DEBMETH_IDX_ARTIME  1u
#define DEM_CFG_DEBARTIME_PARAMSET1 \\
{ \\
   /* TimeFailedThreshold, TimePassedThreshold */ \\
   { 100, 200 } \\
   ,{ 500, 1000 } \\
}
""",
    "p/gen/A/Dem_Cfg_Events.c": """
#include "Dem_Cfg_Events.h"
const Dem_EvtParam_8Type Dem_EvtParam_8[2] =
{
  { 0, 0, 0, 0 },
  { DEM_ENCO_OPEN, 2u, 40u, DEM_DEBPARAM_IDX_OPEN }, /* Open */
};
const Dem_EvtParam_32Type Dem_EvtParam_32[2] =
{
  { 0, 0, 0 },
  { ((uint32)(0u&0x1u) << 0) + ((uint32)(1u&0x1u) << 1)
      + ((uint32)(DEM_DEBMETH_IDX_ARTIME&0x3u) << 2),
    ((uint32)(2u&0x3u) << 0) + ((uint32)(1u&0x1u) << 2), 7 }, /* Open */
};
""",
}


def test_another_layout_of_the_event_parameters(tmp_path):
    for name, text in _OTHER_LAYOUT.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    paths = sorted(_OTHER_LAYOUT)
    variants = find_variants(paths)
    read = Reader(tmp_path, paths, variants[0], variants).read()

    wide = table(read, "Dem.Dem_EvtParam_32")
    assert column(wide, "data5.DebounceMethodIndex")[1]["v"] == 1
    assert column(wide, "data6.Significance")[1]["v"] == 1
    assert any(p.startswith("data7: the header names 3 values") for p in wide.problems)

    event = object_of(table(read, "Overview.Events"), "Open")
    assert event["Summary", ""]["Enable conditions"]["v"] == "IgnitionOn"
    assert event["Dem_Cfg_Events.h", "DEM_ENCO_…"]["DEM_ENCO"]["r"] == "(DEM_ENCOGRPIDX_Running)"
    debouncing = event["Dem_Cfg_Events.h", "DEM_CFG_DEBARTIME_PARAMSET1"]
    assert debouncing["TimeFailedThreshold"]["v"] == 500


def test_array_declared_in_a_macro(configurations):
    found = table(configurations["alpha"], "Dem.Dem_MapEventIdToDtcId")
    assert len(found.rows) > 1


def test_overlay_changes_only_its_own_files(configurations):
    base, overlay = configurations["beta"], configurations["beta-b1"]
    changed = {t.file for t in overlay.tables if t.file and "b1" in t.file.split("/")}
    assert changed
    assert {t.id for t in base.tables} == {t.id for t in overlay.tables}
    pins = [table(c, "CanTrcv.CanTrcv_Pins_acst") for c in (base, overlay)]
    assert [[c["v"] for r in t.rows for c in r.cells] for t in pins] == [
        [1, 2, 3, 4], [11, 12, 13, 14],
    ]  # fmt: skip


def test_comments_belong_to_the_right_value():
    text = (
        'const T a[2] = {\n /* one */ {1, 2} // first\n , /* two */ {3, "x,}"} /* second */\n};\n'
    )
    found = list(declarations(text))
    items = found[0].value.items
    assert len(items) == 2
    assert [len(item.items) for item in items] == [2, 2]
    assert items[1].items[1].text.strip() == '"x,}"'


@pytest.mark.parametrize(
    "text, value",
    [("(1u << 3) | 0x2UL", 10), ("5 > 3 && !0", 1), ("(uint8)300", 44), ("-7 / 2", -3)],
)
def test_expressions(text, value):
    assert Evaluator(lambda _name: None).evaluate(text) == value


def test_an_expression_cannot_run_away():
    for text in ("1 << 100000000", "a", "1 / 0", "(" * 50_000, "99999999999 * 99999999999"):
        with pytest.raises(NotConstant):
            Evaluator(lambda _name: None).evaluate(text)


def object_of(found, name):
    """What each place says about one object: {(file, array): {column: text}}."""
    row = next(r for r in found.rows if r.name == name)
    result = {}
    for column, cell in zip(found.columns, row.cells, strict=True):
        if cell:
            group = found.groups[column.group]
            result.setdefault((group.title, group.symbol), {})[column.name] = cell
    return result


def test_an_event_has_its_attributes_from_all_files(configurations):
    events = table(configurations["beta"], "Overview.Events")
    event = object_of(events, "BrakePressure_OpenLoad_2")
    summary = event["Summary", ""]
    assert summary["DTC"]["to"] == ["Overview.DTCs", 1] and summary["DTC code"]["v"] == 0x511111
    assert summary["Blocks"]["v"] == ["Fid_WheelSpeed"]
    assert summary["Enable conditions"]["v"] == "IgnitionOn, VoltageOk"
    code = "Dem_Cfg_Events_DataStructures.c"
    assert event[code, "Dem_EvtParam_32"]["data4.IsRecoverable"]["v"] == 1
    assert event[code, "Dem_EvtParam_16"]["data1.RbaDemBfmUniqueId"]["v"] == 503
    # The reports can be older than the code
    assert not any(file.endswith(".csv") for file, _ in event)
    assert event[code, "Dem_Cfg_CalibDtc_32"]["data1"]["v"] == summary["DTC code"]["v"]
    # The define has the name in capital letters
    assert event["Dem_Cfg_Deb.h", "DEM_DEBPARAM_IDX_…"]["DEM_DEBPARAM_IDX"]["v"] == 0
    assert event[code, "Dem_Cfg_Dtc_8"]["data1.Kind"]["v"] == 2


@pytest.mark.parametrize(
    ("event", "name", "value"),
    [
        ("BatteryState_ShortToGround_5", "TimeFailedThreshold", 500),
        ("WheelSpeed_Implausible_4", "SUSPICIOUS_THRESHOLD", 32),
        ("SteeringAngle_Timeout_3", "FAIL", 200),
    ],
)
def test_debouncing_is_from_the_table_of_the_method(configurations, event, name, value):
    events = table(configurations["beta"], "Overview.Events")
    groups = object_of(events, event)
    debouncing = [cells for (_, symbol), cells in groups.items() if "PARAMSET" in symbol]
    assert len(debouncing) == 1 and debouncing[0][name]["v"] == value


def test_every_value_of_an_object_says_where_it_is_from(configurations):
    for configuration in configurations.values():
        tables = {t.id: t for t in configuration.tables}
        for found in (t for t in configuration.tables if t.groups):
            assert len({c.name for c in found.columns}) == len(found.columns)
            for row in found.rows:
                assert len(row.cells) == len(found.columns)
                assert len(row.origins) == len(found.groups)
                for column, cell in zip(found.columns, row.cells, strict=True):
                    assert not cell or column.group == 0 or row.origins[column.group]
                    for id, place in [cell["to"]] if cell and "to" in cell else []:
                        assert place < len(tables[id].rows)


def test_objects_know_each_other(configurations):
    beta = configurations["beta"]
    dtc = object_of(table(beta, "Overview.DTCs"), "DTC_BrakePressure_2")["Summary", ""]
    assert "BrakePressure_OpenLoad_2" in dtc["Events"]["v"]
    function = object_of(table(beta, "Overview.Functions"), "Fid_WheelSpeed")["Summary", ""]
    assert "BrakePressure_OpenLoad_2" in function["Blocked by"]["v"]


def test_an_old_report_changes_nothing(tmp_path):
    def read(folder, files):
        for name, data in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
        variants = find_variants(sorted(files))
        beta = next(v for v in variants if v.id == "beta")
        return Reader(folder, sorted(files), beta, variants).read()

    files = sample_files()
    old = {
        p: d.replace(b"OpenLoad_2;", b"OpenLoad_Old;").replace(b"0x51", b"0x99")
        if p.endswith(".csv") else d for p, d in files.items()
    }  # fmt: skip
    assert old != files
    one, two = read(tmp_path / "1", files), read(tmp_path / "2", old)
    for name in ("Overview.Events", "Overview.DTCs"):
        rows = [[(r.name, r.cells) for r in table(c, name).rows] for c in (one, two)]
        assert rows[0] == rows[1]
    assert one.checks == two.checks
    assert table(two, "Dem.Dem_DDL").rows  # still there to look at


@pytest.mark.parametrize("text, value", [
    ("~0xFFFFFFFFFFFFFFFFull", 0), ("-18446744073709551615", 1), ("-9223372036854775808", -(2**63)),
    ("~0u", -1), ("-5", -5), ("!7", 0), ("-1.5", -1.5), ("0xFFFFFFFFFFFFFFFF", 2**64 - 1),
])  # fmt: skip
def test_signs_of_64_bits(text, value):
    assert Evaluator(lambda _name: None).evaluate(text) == value


@pytest.mark.parametrize("text", ["(uint32)1e999", "0xFFFFFFFFFFFFFFFF + 1"])
def test_no_value_for_what_fits_nowhere(text):
    with pytest.raises(NotConstant):
        Evaluator(lambda _name: None).evaluate(text)


def test_numbers_that_are_too_large_cost_no_variant(tmp_path):
    folder, digits = "DemoEcu/bsw/gen/BETA", "9" * 30
    files = sample_files() | {
        f"{folder}/Dem_Large_Cfg.h": b"typedef enum { L_A = 0xFFFFFFFFFFFFFFFF, L_B, L_C = 1e30 } "
        b"Dem_LargeType;\n",
        f"{folder}/Dem_Large_Cfg.c": b'#include "Dem_Large_Cfg.h"\n'
        b"const uint64 Dem_Large[4] = { L_A, L_B, L_C, ~0xFFFFFFFFFFFFFFFFull };\n",
        f"{folder}/Dem_Serials.csv": f"Name;Serial;Count\nA;{digits};1\nB;-{digits};2\n".encode(),
    }
    for name, data in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    variants = find_variants(sorted(files))
    beta = next(v for v in variants if v.id == "beta")
    read = Reader(tmp_path, sorted(files), beta, variants).read()
    values = [r.cells[0].get("v") for r in table(read, "Dem.Dem_Large").rows]
    assert values == [2**64 - 1, None, None, 0]
    serials = column(table(read, "Dem.Dem_Serials"), "Serial")
    assert [c["v"] for c in serials] == [digits, f"-{digits}"]
    output.save(read, tmp_path, tmp_path / "result")


def test_a_value_that_is_too_large_is_written_as_unknown(tmp_path):
    output._write(tmp_path / "a.json", [{"r": "x", "v": 1 << 70}, (1 << 64) - 1, True, "text"])
    assert output.read_json(tmp_path / "a.json") == [
        {"r": "x", "v": None}, (1 << 64) - 1, True, "text",
    ]  # fmt: skip
