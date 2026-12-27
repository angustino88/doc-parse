import pytest

from app.parsing.expression import Evaluator, NotConstant
from app.parsing.initialiser import declarations
from app.parsing.scan import find_variants, is_useful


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
