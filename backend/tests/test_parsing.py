import pytest

from app.parsing.configuration import Reader
from app.parsing.expression import Evaluator, NotConstant
from app.parsing.initialiser import declarations
from app.parsing.scan import find_variants, is_useful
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


def test_nothing_found_in_other_code():
    assert find_variants(["src/main.c", "src/util.h"]) == []


@pytest.mark.parametrize("variant", ["alpha", "beta", "beta-b1"])
def test_example_fits_together(configurations, variant):
    states = {c.id: c.state for c in configurations[variant].checks}
    assert "failed" not in states.values(), states
    assert states["ddl"] == "ok"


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
    assert event["Dem_DDL.csv", "Dem_DDL"]["ComponentRef"]["r"] == "Component_BrakePressure"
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


def test_reports_are_compared_with_the_code(tmp_path):
    files = sample_files()
    path = next(p for p in files if p.endswith("BETA/Dem_Debounce.csv"))
    files[path] = files[path].replace(b"OpenLoad_2;2;", b"OpenLoad_2;7;")
    for name, data in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    variants = find_variants(sorted(files))
    beta = next(v for v in variants if v.id == "beta")
    checks = Reader(tmp_path, sorted(files), beta, variants).read().checks
    failed = [c for c in checks if c.state == "failed"]
    assert [c.id for c in failed] == ["ddl"]
    assert "BrakePressure_OpenLoad_2: EventId 7 in Dem_Debounce.csv" in failed[0].examples[0]
