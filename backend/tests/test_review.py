"""Reading the source, and what is different in the source of two uploads."""

import random

from app.diff import _meaning, matches
from app.sample import sample_files
from tests.test_compare import DEM, ask, changed

GEN = "DemoEcu/bsw/gen/BETA"


def test_matches_give_both_files_again():
    random.seed(1)
    for _ in range(300):
        a = [random.choice("abcdefgh") for _ in range(random.randrange(12))]
        b = [random.choice("abcdefgh") for _ in range(random.randrange(12))]
        found = matches(a, b)
        for (x, y, n), (x2, y2, _) in zip(found, found[1:]):
            assert x + n <= x2 and y + n <= y2
        assert all(a[x : x + n] == b[y : y + n] for x, y, n in found)


def test_a_long_file_is_fast_and_exact():
    a = [f"  {{ {i}u }}, /* Event_{i} */" if i % 3 else "  }," for i in range(60_000)]
    b = [line for i, line in enumerate(a) if i % 1000 != 1]
    b[30_000:30_000] = ["new"] * 5
    assert sum(n for _, _, n in matches(a, b)) == len(a) - 60


def test_source_of_a_variant(client, wait):
    project = wait(client.post("/api/v1/projects/example").json()["id"])["id"]
    base = f"/api/v1/projects/{project}/variants/beta"
    files = {f["path"]: f for f in client.get(f"{base}/files").json()}
    path = f"{GEN}/{DEM}"
    assert files[path]["module"] == "Dem" and files[path]["bytes"] > 1000
    page = client.get(f"{base}/source", params={"file": path, "line": 1, "count": 1000}).json()
    assert page["total"] == len(page["lines"])
    line = next(i for i, t in enumerate(page["lines"], 1) if "/* YawRate_ShortToGround_9 */" in t)
    assert page["about"][str(line)] == [
        {"table": "Overview.Events", "row": 8, "name": "YawRate_ShortToGround_9"}
    ]
    page = client.get(f"{base}/source", params={"file": f"{GEN}/Dem_Cfg_EventId.h", "count": 99})
    line = next(i for i, t in enumerate(page.json()["lines"], 1) if "YawRate_ShortToGround_9 " in t)
    assert [t["name"] for t in page.json()["about"][str(line)]] == ["YawRate_ShortToGround_9"]
    page = client.get(f"{base}/source", params={"file": path, "count": 1000}).json()
    line = next(i for i, t in enumerate(page["lines"], 1) if "/* YawRate_ShortToGround_9 */" in t)
    found = client.get(f"{base}/find", params={"q": "yawrate_shorttoground_9"}).json()
    assert found["total"] == sum(len(f["lines"]) for f in found["files"]) > 5
    here = client.get(f"{base}/find", params={"q": "yawrate_shorttoground_9", "file": path}).json()
    assert [f["file"] for f in here["files"]] == [path]
    assert line in [entry["line"] for entry in here["files"][0]["lines"]]
    for wrong in ("../project.json", "/etc/passwd"):
        assert client.get(f"{base}/source", params={"file": wrong}).status_code == 404
        assert client.get(f"{base}/find", params={"q": "aa", "file": wrong}).status_code == 404


def test_search_finds_the_code_of_a_dtc(client, wait):
    project = wait(client.post("/api/v1/projects/example").json()["id"])["id"]
    path = f"/api/v1/projects/{project}/variants/beta/search"
    rows = client.get(path, params={"q": "0x511111"}).json()["rows"]
    assert {(r["name"], r["why"]) for r in rows} >= {
        ("DTC_BrakePressure_2", "DTC code 0x511111"),
        ("BrakePressure_OpenLoad_2", "DTC code 0x511111"),
    }
    rows = client.get(path, params={"q": "yawrate_short"}).json()["rows"]
    assert rows[0]["table"] == "Overview.Events"
    assert not any(r["table"] in ("Dem.Dem_DDL", "Dem.Dem_Debounce") for r in rows)


def test_changed_source(client, upload):
    files = sample_files()
    more = changed(
        files, DEM, lambda t: t.replace("(0x511111u&0xFFFFFFu)", "(0x5A1111u&0xFFFFFFu)")
    )
    more = changed(more, "Dem_Cfg_Deb.h", lambda t: "/* Generated on another day */\r\n" + t)
    # The folder on top has another name, as in another download
    more = {p.replace("DemoEcu/", "DemoEcu-2/", 1): d for p, d in more.items()}
    del more["DemoEcu-2/bsw/gen/BETA/Dem_DDL.csv"]
    one, two = upload(files), upload(more)
    answer = ask(client, one, two, "/files")
    entries = {f["name"]: f for f in answer["files"]}
    assert {n: f["state"] for n, f in entries.items()} == {
        DEM: "changed", "Dem_Cfg_Deb.h": "changed", "Dem_DDL.csv": "gone",
    }  # fmt: skip
    assert answer["same"] == 36
    assert [n for n, f in entries.items() if f["report"]] == ["Dem_DDL.csv"]
    assert entries[DEM]["code"] == {"added": 1, "removed": 1}
    assert entries["Dem_Cfg_Deb.h"]["all"] == {"added": 1, "removed": 0}
    assert entries["Dem_Cfg_Deb.h"]["code"] == {"added": 0, "removed": 0}

    found = ask(client, one, two, "/file", id=entries[DEM]["id"])
    assert (found["total"], found["next"]) == (1, None)
    signs = [line[0] for line in found["hunks"][0]]
    assert signs == [" "] * 3 + ["-", "+"] + [" "] * 3
    minus, plus = found["hunks"][0][3:5]
    assert "0x511111" in minus[3] and "0x5A1111" in plus[3] and minus[1] == plus[2]
    names = {t["name"] for t in found["about_b"][str(plus[2])]}
    assert names == {"DTC_BrakePressure_2"}
    query = {"id": entries["Dem_Cfg_Deb.h"]["id"]}
    assert ask(client, one, two, "/file", **query, code=True)["hunks"] == []
    # The spaces in a text are a part of it
    assert _meaning(["a  = b; // c", 'x = "p  q";'], "x.c") == ["a = b;", 'x = "p  q";']
    whole = ask(client, one, two, "/file", id=entries[DEM]["id"], context=1_000_000)
    lines = files[f"{GEN}/{DEM}"].decode().count("\n") + 1
    assert sum(len(h) for h in whole["hunks"]) == lines + 1


def test_a_long_change_comes_in_parts(client, upload):
    files = sample_files()
    more = {
        **files,
        f"{GEN}/Dem_Long_Cfg.h": b"".join(b"#define X_%d 1\n" % i for i in range(5000)),
    }
    one, two = upload(files), upload(more)
    lines, start, parts = [], 0, 0
    while start is not None:
        part = ask(client, one, two, "/file", id="gen:Dem_Long_Cfg.h", start=start)
        lines += [line[2] for hunk in part["hunks"] for line in hunk]
        start, parts = part["next"], parts + 1
    assert lines == list(range(1, 5002)) and parts == 4
