"""Renamed objects, and the documents about changes."""

import io
import re

import openpyxl
import pytest
from docx import Document
from test_compare import DEM, ask, changed, counts, kinds

from app.sample import sample_files


def renamed(files, old, new):
    """The files, with another name for one thing in all of the variant BETA."""
    names = [(old, new), (old.upper(), new.upper())]
    result = dict(files)
    for path, data in files.items():
        if "/BETA/" in path:
            text = data.decode()
            for before, after in names:
                text = re.sub(rf"{before}(?![0-9A-Za-z])", after, text)
            result[path] = text.encode()
    assert result != files
    return result


@pytest.fixture
def uploads(client, upload):
    """An upload, and one with a renamed DTC, a renamed event and another priority."""
    files = sample_files()
    more = renamed(files, "DTC_YawRate_9", "DTC_Rotation_9")
    more = renamed(more, "WheelSpeed_Implausible_4", "WheelSpeed_NotPlausible_4")
    line = re.compile(r".*/\* SteeringAngle_Timeout_3 \*/")
    more = changed(
        more, DEM, lambda t: line.sub(lambda m: m[0].replace("(2&0xFu) << 22", "(9&0xFu) << 22"), t)
    )
    return upload(files), upload(more)


def test_a_renamed_object_is_not_gone_and_new(client, uploads):
    found = kinds(ask(client, *uploads))
    for name in ("DTCs", "Events"):
        assert [found[name][s] for s in ("renamed", "new", "gone")] == [1, 0, 0], name
    dtcs = ask(client, *uploads, "/objects", id="Overview.DTCs", state="renamed")["rows"]
    # The names have little in common, but nothing else has this code
    assert [(r["name"], r["to"], r["why"]) for r in dtcs] == [
        ("DTC_YawRate_9", "DTC_Rotation_9", "same DTC code")
    ]
    events = ask(client, *uploads, "/objects", id="Overview.Events", q="notplausible")["rows"]
    assert [(r["name"], r["to"], r["state"]) for r in events] == [
        ("WheelSpeed_Implausible_4", "WheelSpeed_NotPlausible_4", "renamed")
    ]
    assert events[0]["a"] == events[0]["b"] == 3 and "close name" in events[0]["why"]


def test_another_number_in_the_name_is_another_object(client, upload):
    files = sample_files()
    more = renamed(files, "WheelSpeed_Implausible_4", "WheelSpeed_Implausible_99")
    events = kinds(ask(client, upload(files), upload(more)))["Events"]
    assert (events["renamed"], events["new"], events["gone"]) == (0, 1, 1)


def test_a_number_that_two_objects_have_proves_nothing(client, upload):
    files = sample_files()
    more = renamed(files, "DTC_YawRate_9", "DTC_Rotation_9")
    # Now DTC_LightRequest_10 has the same code
    more = changed(more, DEM, lambda t: t.replace("0x519999u", "0x518888u"))
    dtcs = kinds(ask(client, upload(files), upload(more)))["DTCs"]
    assert (dtcs["renamed"], dtcs["new"], dtcs["gone"]) == (0, 1, 1)


def test_the_report_has_all_changes(client, uploads):
    one, two = uploads
    base = f"/api/v1/projects/{one}/compare/export"
    query = {"a": "beta", "b": "beta", "other": two}
    answer = client.get(f"{base}/xlsx", params=query)
    assert "Changes_Test_BETA_to_Test_BETA.xlsx" in answer.headers["content-disposition"]
    book = openpyxl.load_workbook(io.BytesIO(answer.content))
    rows = list(book["Objects"].iter_rows(values_only=True))
    assert rows[0][-3:] == ("Reviewed", "Comment", "Reviewed by")
    assert (
        "Diagnostic events", "Changed", "SteeringAngle_Timeout_3", None, None, "Dem_EvtParam_32",
        "data2.EventPriority", "2", "9", None, None, None,
    ) in rows  # fmt: skip
    assert any(r[1:5] == ("Renamed", "DTC_YawRate_9", "DTC_Rotation_9", "same DTC code")
               for r in rows)  # fmt: skip
    files = {r[0]: r for r in book["Source files"].iter_rows(values_only=True)}
    assert files[DEM][1] == "Changed" and "Dem_DDL.csv" not in files
    summary = {r[0]: r[1:] for r in reversed(list(book["Summary"].iter_rows(values_only=True)))}
    assert summary["DTCs"][1] == 1

    document = Document(io.BytesIO(client.get(f"{base}/docx", params=query).content))
    heads = [p.text for p in document.paragraphs if p.style.name.startswith("Heading")]
    assert heads[:1] == ["Summary"] and "Diagnostic events" in heads and "Source files" in heads
    text = "\n".join(c.text for t in document.tables for row in t.rows for c in row.cells)
    assert "EventPriority: 2 → 9" in text.replace("\u200b", "")


def test_a_report_without_changes(client, upload):
    files = sample_files()
    one, two = upload(files), upload(files)
    assert counts(kinds(ask(client, one, two))["Events"]) == [0, 0, 0, 55]
    query = {"a": "beta", "b": "beta", "other": two}
    base = f"/api/v1/projects/{one}/compare/export"
    document = Document(io.BytesIO(client.get(f"{base}/docx", params=query).content))
    assert any(p.text.startswith("Nothing has changed") for p in document.paragraphs)
    book = openpyxl.load_workbook(io.BytesIO(client.get(f"{base}/xlsx", params=query).content))
    assert len(list(book["Objects"].iter_rows())) == 1
    assert client.get(f"{base}/json", params=query).status_code == 422
    assert client.get(f"{base}/xlsx", params={**query, "b": "none"}).status_code == 404


def test_the_report_says_what_was_not_compared(client, upload):
    files = sample_files()
    less = {p: d for p, d in files.items() if not p.endswith("BETA/Dem_Cfg_Deb.h")}
    query = {"a": "beta", "b": "beta", "other": upload(less)}
    path = f"/api/v1/projects/{upload(files)}/compare/export"
    book = openpyxl.load_workbook(io.BytesIO(client.get(f"{path}/xlsx", params=query).content))
    rows = list(book["Not compared"].iter_rows(values_only=True))
    place = ("Diagnostic events", "DEM_CFG_DEBARTIME_PARAMSET1", "Only the first has it")
    assert place in rows
    document = Document(io.BytesIO(client.get(f"{path}/docx", params=query).content))
    assert any(p.text == "Not compared" for p in document.paragraphs)


def test_the_rows_of_a_table_as_they_are_shown(client, upload):
    project = upload(sample_files())
    path = f"/api/v1/projects/{project}/variants/beta/table/export"
    query = {"id": "Overview.Events", "q": "timeout", "sort": 0, "down": True}
    assert client.get(path, params={**query, "id": "none"}).status_code == 404
    answer = client.get(path, params=query)
    book = openpyxl.load_workbook(io.BytesIO(answer.content))
    rows = list(book.active.iter_rows(values_only=True))[2:]  # under the files and the names
    assert rows and all("Timeout" in row[1] for row in rows)
    assert [row[0] for row in rows] == sorted((row[0] for row in rows), reverse=True)
