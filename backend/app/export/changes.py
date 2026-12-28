"""The report of a comparison: what a reviewer keeps, signs or adds to a ticket.

Excel has every difference in a line of its own, with room for the result of the review. Word has
the same to read, with the first ones of each kind.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path

from docx import Document

from app import compare, diff
from app.config import get_settings
from app.export import Selection
from app.export.excel import Sheets, workbook
from app.export.word import grid, page, quiet
from app.reviews import FILES, SETTINGS

WORDS = {"changed": "Changed", "renamed": "Renamed", "new": "New", "gone": "Gone"}
VERDICTS = {"ok": "OK", "bad": "Not OK", "": ""}
_REVIEW = [("Reviewed", 12), ("Comment", 50), ("Reviewed by", 20)]
_LONGEST = 32_000  # characters in a cell of Excel
_MOST_LINES = 1_000_000  # in a sheet of Excel, which allows 1,048,576
_MOST_CHANGES = 12  # of one object in Word


@dataclass
class Changes:
    """From one variant to another one."""

    a: Selection
    b: Selection
    reviews: dict[tuple[str, str], dict] = field(default_factory=dict)  # by kind and print

    def review(self, kind: str, entry: dict) -> list[str]:
        """The result, the comment, and whose it is."""
        found = self.reviews.get((kind, entry["print"]))
        return [VERDICTS[found["state"]], found["comment"], found["by"]] if found else ["", "", ""]

    def reviewed(self) -> list[tuple[str, int, int, int]]:
        """How many are OK, not OK, and open."""
        parts = [(kind["title"], kind["id"], entries) for kind, entries in self.objects]
        parts += [
            ("Settings", SETTINGS, self.summary["macros"]),
            ("Source files", FILES, self.files["files"]),
        ]  # fmt: skip
        found = []
        for title, kind, entries in parts:
            results = [self.review(kind, entry)[0] for entry in entries]
            ok, bad = results.count("OK"), results.count("Not OK")
            if entries:
                found.append((title, ok, bad, len(results) - ok - bad))
        return found

    @cached_property
    def summary(self) -> dict:
        return compare.summary(self.a.result, self.b.result, None)

    @cached_property
    def objects(self) -> list[tuple[dict, list[dict]]]:
        """Each kind of object that has differences, with them."""
        return [
            (kind, compare.differences(self.a.result, self.b.result, kind["id"])[0])
            for kind in self.summary["objects"] if any(kind[state] for state in compare.STATES)
        ]  # fmt: skip

    @cached_property
    def files(self) -> dict:
        """Without the reports, which can be older than the code."""
        found = diff.files(self.a.result, self.b.result)
        return found | {"files": [f for f in found["files"] if not f["report"]]}

    @property
    def tables(self) -> list[dict]:
        return [t for t in self.summary["tables"] if t["a"] != t["b"]]

    @property
    def is_empty(self) -> bool:
        """Changes that are only in comments and spaces do not count."""
        files = any(
            f["state"] != "changed" or any(f["code"].values()) for f in self.files["files"]
        )  # fmt: skip
        return not (self.objects or self.summary["macros"] or self.tables or files)

    def facts(self) -> list[tuple[str, str, str]]:
        sides = [dict(selection.facts()) for selection in (self.a, self.b)]
        return [(n, *(side.get(n, "") for side in sides)) for n in {**sides[0], **sides[1]}]

    def missing(self) -> list[tuple[str, str, str]]:
        """What only one side has. It is not compared, and nobody should think that it was."""
        names = {"a": "Only the first has it", "b": "Only the second has it"}
        return [
            (kind["title"], m["symbol"], names[m["only"]])
            for kind in self.summary["objects"] for m in kind["missing"]
        ]  # fmt: skip


def _place(change: dict) -> str:
    return change["symbol"] or "Summary"


# Excel


def write_excel(changes: Changes, target: Path) -> None:
    with workbook(target) as book:
        sheets = Sheets(book)
        _summary(sheets, changes)
        lines = []
        for kind, entries in changes.objects:
            for entry in entries:
                head = [kind["title"], WORDS[entry["state"]], entry["name"]]
                head += [entry.get("to", ""), entry.get("why", "")]
                review = changes.review(kind["id"], entry)
                lines += [
                    [*head, _place(c), c["name"], c["a"] or "", c["b"] or "", *review]
                    for c in entry["changes"]
                ] or [[*head, "", "", "", "", *review]]  # fmt: skip
        _lines(sheets, "Objects", [
            ("Kind", 24), ("State", 11), ("Name", 44), ("New name", 44), ("Why it is the same", 30),
            ("Array or define", 34), ("Attribute", 34), ("From", 34), ("To", 34),
            *_REVIEW,
        ], lines)  # fmt: skip
        _lines(sheets, "Settings", [
            ("Module", 14), ("Name", 60), ("From", 34), ("To", 34), *_REVIEW,
        ], [
            [m["module"], m["name"], *("not there" if m[s] is None else m[s] for s in "ab"),
             *changes.review(SETTINGS, m)]
            for m in changes.summary["macros"]
        ])  # fmt: skip
        _lines(sheets, "Source files", [
            ("File", 70), ("State", 11), ("Lines added", 14), ("Lines removed", 14),
            ("Added in code", 14), ("Removed in code", 16), *_REVIEW,
        ], [
            [f["name"], WORDS[f["state"]], f["all"]["added"], f["all"]["removed"],
             f["code"]["added"], f["code"]["removed"], *changes.review(FILES, f)]
            for f in changes.files["files"]
        ])  # fmt: skip
        _lines(
            sheets, "Table sizes", [("Table", 60), ("Rows before", 14), ("Rows after", 14)],
            [[t["id"], *("not there" if t[s] is None else t[s] for s in "ab")]
             for t in changes.tables],
        )  # fmt: skip
        if missing := changes.missing():
            _lines(sheets, "Not compared", [("Kind", 28), ("Array or define", 50), ("Why", 30)],
                   missing)  # fmt: skip


def _summary(sheets: Sheets, changes: Changes) -> None:
    sheet = sheets.book.add_worksheet("Summary")
    sheet.set_column(0, 0, 30)
    sheet.set_column(1, 5, 30)
    sheet.write_string(0, 0, "Changes of the basic software configuration", sheets.title)
    for column, head in enumerate(["", "From", "To"]):
        sheet.write_string(2, column, head, sheets.head)
    line = 3
    for name, *values in changes.facts():
        sheet.write_string(line, 0, name, sheets.bold)
        for column, value in enumerate(values, 1):
            sheet.write_string(line, column, value[:_LONGEST])
        line += 1
    line += 1
    for column, head in enumerate(["Objects", *WORDS.values(), "Same"]):
        sheet.write_string(line, column, head, sheets.head)
    for kind in changes.summary["objects"]:
        line += 1
        sheet.write_string(line, 0, kind["title"], sheets.bold)
        for column, state in enumerate([*WORDS, "same"], 1):
            sheet.write_number(line, column, kind[state])
    line += 2
    for name, count in (
        ("Settings with another value", len(changes.summary["macros"])),
        ("Files that differ", len(changes.files["files"])),
        ("Files that are the same", changes.files["same"]),
    ):
        sheet.write_string(line, 0, name, sheets.bold)
        sheet.write_number(line, 1, count)
        line += 1
    line += 1
    for column, head in enumerate(["Review", "OK", "Not OK", "Open"]):
        sheet.write_string(line, column, head, sheets.head)
    for title, *numbers in changes.reviewed():
        line += 1
        sheet.write_string(line, 0, title, sheets.bold)
        for column, number in enumerate(numbers, 1):
            sheet.write_number(line, column, number)


def _lines(sheets: Sheets, name: str, heads: list[tuple[str, int]], lines: list) -> None:
    shown = lines[:_MOST_LINES]
    sheet = sheets.sheet(name, [h for h, _ in heads], [w for _, w in heads], len(shown))
    for number, line in enumerate(shown, 1):
        for column, value in enumerate(line):
            if isinstance(value, int):
                sheet.write_number(number, column, value)
            elif value:
                sheet.write_string(number, column, value[:_LONGEST])
    if len(lines) > len(shown):
        sheet.write_string(len(shown) + 1, 0, f"{len(lines) - len(shown):,} more do not fit here.")


# Word


def write_word(changes: Changes, target: Path) -> None:
    document = Document()
    page(document)
    document.add_heading("Changes of the basic software configuration", 0)
    grid(document, ["", "From", "To"], [list(f) for f in changes.facts()], [2, 5, 5], 300)
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    text = (
        "Objects are found again by their name. “Renamed” is a guess, with its reason next to it."
    )
    quiet(document, f"Made by Doc Parse on {now}. {text}")
    document.add_heading("Summary", 1)
    grid(
        document, ["Objects", *WORDS.values(), "Same"],
        [[k["title"], *(f"{k[state]:,}" for state in [*WORDS, "same"])]
         for k in changes.summary["objects"]],
        [4, 1, 1, 1, 1, 1],
    )  # fmt: skip
    if changes.reviews:
        grid(
            document, ["Review", "OK", "Not OK", "Open"],
            [[title, *(f"{n:,}" for n in numbers)] for title, *numbers in changes.reviewed()],
            [4, 1, 1, 1],
        )  # fmt: skip
    if changes.is_empty:
        document.add_paragraph("Nothing has changed, apart from comments and spaces.")
    more = ["Review"] if changes.reviews else []
    for kind, entries in changes.objects:
        document.add_heading(kind["title"], 1)
        _part(
            document, ["Name", "State", "Differences", *more],
            [[f"{e['name']} → {e['to']} ({e['why']})" if "to" in e else e["name"],
              WORDS[e["state"]],
              _differences(e["changes"]), *_said(changes, kind["id"], e)] for e in entries],
            [6, 2, 10, *(5 for _ in more)],
        )  # fmt: skip
    if macros := changes.summary["macros"]:
        document.add_heading("Settings", 1)
        _part(
            document, ["Module", "Name", "From", "To", *more],
            [[m["module"], m["name"], *("not there" if m[s] is None else m[s] for s in "ab"),
              *_said(changes, SETTINGS, m)] for m in macros],
            [2, 7, 4, 4, *(4 for _ in more)],
        )  # fmt: skip
    if files := changes.files["files"]:
        document.add_heading("Source files", 1)
        _part(
            document, ["File", "State", "Lines in all", "Lines of code", *more],
            [[f["name"], WORDS[f["state"]],
              *(f"+{f[part]['added']:,} −{f[part]['removed']:,}" for part in ("all", "code")),
              *_said(changes, FILES, f)] for f in files],
            [9, 2, 3, 3, *(5 for _ in more)],
        )  # fmt: skip
    if missing := changes.missing():
        document.add_heading("Not compared", 1)
        document.add_paragraph("Only one side has these places, so they say nothing about changes.")
        _part(document, ["Kind", "Array or define", "Why"], [list(m) for m in missing], [4, 7, 4])
    document.save(str(target))


def _said(changes: Changes, kind: str, entry: dict) -> list[str]:
    """One more cell, if the document has a column for it."""
    if not changes.reviews:
        return []
    state, comment, by = changes.review(kind, entry)
    text = ": ".join(part for part in (state, comment) if part)
    return [f"{text} ({by})" if text and by else text]


def _differences(changes: list[dict]) -> str:
    texts = [
        f"{c['name']}: {'nothing' if c['a'] is None else c['a']} → "
        f"{'nothing' if c['b'] is None else c['b']}"
        for c in changes[:_MOST_CHANGES]
    ]  # fmt: skip
    if len(changes) > _MOST_CHANGES:
        texts.append(f"and {len(changes) - _MOST_CHANGES} more")
    return "; ".join(texts)


def _part(document, heads: list[str], rows: list[list[str]], shares: list[int]) -> None:
    most = get_settings().word_rows
    grid(document, heads, rows[:most], shares, 700)
    if len(rows) > most:
        quiet(document, f"{len(rows) - most:,} more are in the Excel file.")
