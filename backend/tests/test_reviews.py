"""What people say about differences, and how long it holds."""

import io

import openpyxl
import pytest
from docx import Document
from test_compare import DEM, changed

from app.compare import _Side
from app.sample import sample_files

BASE = "/api/v1/projects"
EVENTS = "Overview.Events"


def with_id(files, number):
    return changed(files, DEM, lambda t: t.replace("{ 503u }", f"{{ {number}u }}"))


@pytest.fixture
def compared(client):
    """Asks about the comparison of a version, or another project, with a project."""

    class Compared:
        def __init__(self, one, two):
            self.base = f"{BASE}/{one}/compare"
            self.query = {"a": "beta", "b": "beta", "other": two}

        def get(self, path="", **more):
            answer = client.get(self.base + path, params=self.query | more)
            assert answer.status_code == 200, answer.text
            return answer

        def objects(self, **more):
            return self.get("/objects", id=EVENTS, **more).json()["rows"]

        def files(self):
            return self.get("/files").json()["files"]

        def say(self, kind, entry, **more):
            review = {"kind": kind, "subject": entry.get("subject", ""), "print": entry["print"]}
            path = f"{self.base}/reviews"
            answer = client.put(path, params=self.query, json=[review | more])
            assert answer.status_code == 200, answer.text
            return answer.json()

        def said(self):
            return self.get("/reviews").json()

    return Compared


def test_a_review_holds_as_long_as_the_difference(client, upload, refresh, compared):
    files = sample_files()
    project = upload(files)
    refresh(project, with_id(files, 504))
    now = compared(f"{project}-1", project)
    (event,) = now.objects()
    assert now.objects(review="open") == [event]
    assert now.said() == {"reviews": [], "counts": {}, "may_edit": True}
    answer = now.say(EVENTS, event, state="bad", comment=" Why? ", by="Reviewer")
    assert answer["counts"] == {EVENTS: {"ok": 0, "bad": 1}}
    (review,) = answer["reviews"]
    assert (review["comment"], review["by"], review["variant"]) == ("Why?", "Reviewer", "beta")
    assert now.objects(review="bad") == [event] and now.objects(review="open") == []

    # Another event before it moves its number, and the generator writes another date
    ids = "Dem_Cfg_EventId.h"
    more = changed(
        with_id(files, 504), ids,
        lambda t: "/* Another day */\n#define DemConf_DemEventParameter_Zzz_New   77u\n" + t,
    )  # fmt: skip
    refresh(project, more)
    assert {r["name"]: r["print"] for r in now.objects()}[event["name"]] == event["print"]
    assert len(now.objects(review="bad")) == 1
    # From the second version on it did not change, so nobody has to look at it again
    since = compared(f"{project}-2", project)
    assert event["name"] not in [r["name"] for r in since.objects()]

    # Now it has another value: it is open again, and the page knows what was said before
    refresh(project, with_id(files, 505))
    (event_now,) = now.objects(review="open")
    assert event_now["print"] != event["print"] and event_now["subject"] == event["subject"]
    assert now.said()["counts"] == {EVENTS: {"ok": 0, "bad": 0}}
    assert [r["subject"] for r in now.said()["reviews"]] == [event["subject"]]
    now.say(EVENTS, event_now, state="ok")
    now.say(EVENTS, event_now)  # taken back
    assert len(now.said()["reviews"]) == 1


def test_a_number_that_only_moved_keeps_the_print():
    """As _same sees it: another event before it is no change of an event."""
    side = _Side.__new__(_Side)
    side.target = lambda cell: {3: "NVM_BLOCK", 4: "NVM_BLOCK", 5: "OTHER"}[cell["to"][1]]

    def symbol(text, value):
        return side._stable({"r": text, "s": [text], "v": value, "t": "symbol"})

    def link(row):
        return side._stable({"r": str(row), "v": row, "t": "int", "to": ["NvM.Blocks", row]})

    assert symbol("DemConf_DemEventParameter_A", 3) == symbol("DemConf_DemEventParameter_A", 4)
    assert symbol("DEM_DEBPARAM_IDX_A", 0) == symbol("DEM_DEBPARAM_IDX_A", 1)
    assert symbol("LIMIT", 3) != symbol("LIMIT", 4)
    assert link(3) == link(4) != link(5)
    assert side._stable({"r": "0x10u", "v": 16, "t": "int"}) == 16


def test_a_file_has_another_print_only_with_another_change(client, upload, compared):
    files = sample_files()
    one = upload(files)

    def print_of(more):
        found = compared(one, upload(more)).files()
        return next(f["print"] for f in found if f["name"] == DEM)

    first = print_of(with_id(files, 504))
    dated = changed(with_id(files, 504), DEM, lambda t: "/* Another day */\r\n" + t)
    assert print_of(dated) == first
    assert print_of(with_id(files, 505)) != first
    days = [changed(files, DEM, lambda t, d=d: f"/* {d} */\r\n" + t) for d in ("Mon", "Tue")]
    assert len({print_of(day) for day in days} | {first}) == 3  # only comments, so they count


def test_the_reports_have_the_reviews(client, upload, compared):
    files = sample_files()
    more = with_id(files, 504)
    more = changed(more, "Dem_Cfg_Deb.h", lambda t: "#define DEM_CFG_NEWSWITCH 5\n" + t)
    pair = compared(upload(files), upload(more))
    before = Document(io.BytesIO(pair.get("/export/docx").content))
    assert not any(c.text == "Review" for t in before.tables for c in t.rows[0].cells)
    (event,) = pair.objects()
    setting = next(m for m in pair.get().json()["macros"] if m["name"] == "DEM_CFG_NEWSWITCH")
    file = next(f for f in pair.files() if f["name"] == DEM)
    pair.say(EVENTS, event, state="ok", comment="=1+1 agreed", by="Reviewer")
    pair.say("settings", setting, state="bad", comment="Not wanted")
    pair.say("files", file, comment="Only a question")
    book = openpyxl.load_workbook(io.BytesIO(pair.get("/export/xlsx").content))
    objects = list(book["Objects"].iter_rows(values_only=True))
    assert objects[1][-3:] == ("OK", "=1+1 agreed", "Reviewer")
    settings = {r[1]: r[-3:] for r in book["Settings"].iter_rows(values_only=True)}
    assert settings["DEM_CFG_NEWSWITCH"] == ("Not OK", "Not wanted", "Reviewer")
    sources = {r[0]: r[-3:] for r in book["Source files"].iter_rows(values_only=True)}
    assert sources[DEM] == (None, "Only a question", "Reviewer")
    summary = [r[:4] for r in book["Summary"].iter_rows(values_only=True)]
    at = summary.index(("Review", "OK", "Not OK", "Open"))
    assert ("Diagnostic events", 1, 0, 0) in summary[at:]
    assert any(r[0] == "Settings" and r[1:3] == (0, 1) for r in summary[at:])
    document = Document(io.BytesIO(pair.get("/export/docx").content))
    texts = [c.text for t in document.tables for r in t.rows for c in r.cells]
    assert "OK: =1+1 agreed (Reviewer)" in texts and "Not OK: Not wanted (Reviewer)" in texts


def test_wrong_reviews_and_deleted_projects(client, upload, compared, settings):
    files = sample_files()
    one, two = upload(files), upload(with_id(files, 504))
    pair = compared(one, two)
    for wrong in ({"state": "maybe"}, {"comment": "x" * 2001}, {"print": "../x"}):
        review = {"kind": EVENTS, "subject": "x", "print": "0" * 16} | wrong
        answer = client.put(f"{pair.base}/reviews", params=pair.query, json=[review])
        assert answer.status_code == 422
    pair.say(EVENTS, pair.objects()[0], state="ok")
    root = settings.data_dir / "projects"
    assert (root / two / "reviews.json").is_file() and not (root / one / "reviews.json").exists()
    client.delete(f"{BASE}/{two}")
    assert not list(root.rglob("reviews.json"))
