"""A document to read, to print and to import into Confluence.

It has the start of each table. All rows are in the Excel file: Word needs minutes for a table
with thousands of rows.
"""

import re
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import parse_xml
from docx.shared import Cm, Pt, RGBColor

from app.config import get_settings
from app.export import Selection, shown

_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_WIDTH = 14_800  # of the page without its margins, in twentieths of a point
_MOST_COLUMNS = 8
_LONGEST = 90
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _text(value: str, limit: int = _LONGEST) -> str:
    value = _CONTROL.sub("", value)
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    # Word breaks a line only at spaces, but names in source code have none
    return escape(re.sub(r"(_|\.|(?<=[a-z])(?=[A-Z]))", "\\1\u200b", value))


def _cell(text: str, width: int, head: bool = False, limit: int = _LONGEST) -> str:
    fill = '<w:shd w:val="clear" w:color="auto" w:fill="1C2630"/>' if head else ""
    look = '<w:b/><w:color w:val="FFFFFF"/>' if head else ""
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill}</w:tcPr><w:p><w:pPr>'
        f'<w:spacing w:before="20" w:after="20"/></w:pPr><w:r><w:rPr>{look}<w:sz w:val="15"/>'
        f'</w:rPr><w:t xml:space="preserve">{_text(text, limit)}</w:t></w:r></w:p></w:tc>'
    )


def _grid(document, heads: list[str], rows: list[list[str]], shares: list[int], limit=_LONGEST):
    """Written as XML: through the library, a table with a few hundred cells takes seconds."""
    widths = [_WIDTH * share // sum(shares) for share in shares]
    edges = "".join(
        f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="CCD3DA"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    body = "".join(
        "<w:tr><w:trPr><w:cantSplit/></w:trPr>"
        + "".join(_cell(t, w, limit=limit) for t, w in zip(row, widths))
        + "</w:tr>"
        for row in rows
    )
    head = "".join(_cell(t, w, True) for t, w in zip(heads, widths))
    columns = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    element = parse_xml(
        f'<w:tbl {_NS}><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{edges}'
        f'</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>{columns}</w:tblGrid>'
        f"<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>{head}</w:tr>{body}</w:tbl>"
    )
    after = document.add_paragraph()
    after._p.addprevious(element)
    after.paragraph_format.space_after = Pt(4)


def write(selection: Selection, target: Path) -> None:
    document = Document()
    _page(document)
    document.add_heading("Basic software configuration", 0)
    document.add_paragraph(f"{selection.project['name']}, variant {selection.variant}")
    _grid(document, ["What", "Value"], [list(f) for f in selection.facts()], [1, 4], 300)
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    _quiet(document, f"Made by Doc Parse on {now} from generated source code. Not for changing by "
                     "hand: a new version of the code needs a new document.")  # fmt: skip
    document.add_heading("Contents", 1)
    _contents(document)

    _modules(document, selection)
    _checks(document, selection)
    tables: dict[str, list[dict]] = {}
    for table in selection.tables:
        tables.setdefault(table["module"], []).append(table)
    if found := tables.get("Overview"):
        document.add_heading("Objects, linked across the files", 1)
        document.add_paragraph(
            "Each row is one object, with what several files say about it. The Excel file has all "
            "of its columns, and says which file each of them is from."
        )
        for table in found:
            _table(document, selection, table)
    for module in selection.module_list:
        document.add_heading(module["name"], 1)
        if module["about"]:
            document.add_paragraph(module["about"] + ".")
        if not module["configured"]:
            document.add_paragraph("This module is not configured in this project.")
            continue
        facts = [
            ("Version", module["version"]), ("Generator", module["generator"]),
            ("Editor", ", ".join(module["editors"])),
            ("Files", ", ".join(f.rpartition("/")[2] for f in module["files"])),
        ]  # fmt: skip
        if facts := [list(f) for f in facts if f[1]]:
            _grid(document, ["What", "Value"], facts, [1, 6], 1500)
        _settings(document, selection, module["name"])
        for table in tables.get(module["name"], ()):
            _table(document, selection, table)
    document.save(str(target))


def _page(document) -> None:
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21)
    section.left_margin = section.right_margin = Cm(1.8)
    section.top_margin = section.bottom_margin = Cm(1.6)
    for name, size in (("Normal", 10), ("Title", 26), ("Heading 1", 17), ("Heading 2", 12)):
        style = document.styles[name]
        style.font.name, style.font.size = "Calibri", Pt(size)
        style.element.rPr.rFonts.set(f"{{{_NS.split('"')[1]}}}asciiTheme", "")
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            style.element.rPr.rFonts.attrib.pop(f"{{{_NS.split('"')[1]}}}{theme}", None)
        if name != "Normal":
            style.font.color.rgb = RGBColor(0x1C, 0x26, 0x30)


def _quiet(document, text: str) -> None:
    run = document.add_paragraph().add_run(text)
    run.font.size, run.font.color.rgb = Pt(8.5), RGBColor(0x55, 0x61, 0x6D)


def _contents(document) -> None:
    """Word fills this in itself, and a program cannot: only Word knows the pages."""
    paragraph = document.add_paragraph()
    for part in (
        '<w:fldChar w:fldCharType="begin" w:dirty="true"/>',
        '<w:instrText xml:space="preserve"> TOC \\o "1-2" \\h \\z \\u </w:instrText>',
        '<w:fldChar w:fldCharType="separate"/>',
        "<w:t>Right-click here and choose Update Field to see the contents.</w:t>",
        '<w:fldChar w:fldCharType="end"/>',
    ):
        paragraph._p.append(parse_xml(f"<w:r {_NS}>{part}</w:r>"))


def _modules(document, selection: Selection) -> None:
    document.add_heading("Modules", 1)
    counts: dict[str, int] = {}
    for table in selection.tables:
        counts[table["module"]] = counts.get(table["module"], 0) + 1
    rows = [
        [m["name"], m["group"], m["about"] if m["configured"] else "Not configured",
         m["version"], m["generator"], str(counts.get(m["name"], 0))]
        for m in selection.module_list
    ]  # fmt: skip
    heads = ["Module", "Group", "What it does", "Version", "Generator", "Tables"]
    _grid(document, heads, rows, [3, 3, 9, 2, 3, 2])


def _checks(document, selection: Selection) -> None:
    document.add_heading("Checks", 1)
    document.add_paragraph(
        "These have to be true when everything was read correctly and all files fit together."
    )
    words = {"ok": "Passed", "failed": "Failed", "skipped": "Not possible"}
    rows = []
    for check in selection.result.index["checks"]:
        detail = "; ".join([check["detail"], *check["examples"][:5]])
        rows.append([words[check["state"]], check["title"], detail])
    _grid(document, ["Result", "Check", "Detail"], rows, [2, 7, 9], 600)


def _settings(document, selection: Selection, module: str) -> None:
    """The switches and counts. Names with numbers are the rows of the tables again."""
    macros = [
        m for m in selection.result.macros
        if m["module"] == module and "value" in m and m["kind"] in ("switch", "value")
        and m["file"].endswith(".h") and not re.search(r"_VERSION$|CustId_|_IDX_", m["name"])
    ]  # fmt: skip
    if not macros:
        return
    document.add_heading(f"Settings of {module}", 2)
    most = get_settings().word_rows
    rows = [[m["name"], m["raw"], m.get("comment", "")] for m in macros[:most]]
    _grid(document, ["Name", "Value", "Comment"], rows, [8, 4, 6])
    if len(macros) > most:
        _quiet(document, f"{len(macros) - most:,} more are in the sheet Defines of the Excel file.")


def _table(document, selection: Selection, table: dict) -> None:
    rows = selection.result.rows_once(table["id"])
    document.add_heading(table["title"] if table["module"] == "Overview" else table["symbol"], 2)
    facts = [f"{len(rows):,} row{'s' if len(rows) != 1 else ''}"]
    if table["type"]:
        facts.append(f"type {table['type']}")
    if table["file"]:
        facts.append(table["file"] + (f", line {table['line']}" if table["line"] else ""))
    _quiet(document, " · ".join(facts))
    for problem in table["problems"][:5]:
        document.add_paragraph(f"Look at this: {problem}.")
    columns = [c["name"] for c in table["columns"]]
    if not columns or not rows:
        return
    if len(rows) == 1 and len(columns) > 3:
        pairs = [
            [name, shown(cell)] for name, cell in zip(columns, rows[0]["c"], strict=False) if cell
        ]
        _grid(document, ["Field", "Value"], pairs, [1, 2], 300)
        return
    most = get_settings().word_rows
    grouped, named = any("a" in r for r in rows), any(r["n"] for r in rows)
    # Columns that are empty, or the same in all rows, say little: they are left out first
    order = list(range(len(columns)))
    room = _MOST_COLUMNS - grouped - named
    same: list[tuple[str, str]] = []
    if len(order) > room and len(rows) > 1:
        useful = [r for r in rows if "k" not in r] or rows
        for index in list(order):
            values = {shown(r["c"][index]) if index < len(r["c"]) else "" for r in useful}
            if len(values) == 1:
                order.remove(index)
                if value := values.pop():
                    same.append((columns[index], value))
    left_out = [columns[i] for i in order[room:]]
    order = order[:room]
    heads = ["No.", *["Array"] * grouped, *["Name"] * named, *[columns[i] for i in order]]
    lines = [
        [str(r["i"]), *[r.get("a", "")] * grouped, *[r["n"]] * named,
         *[shown(r["c"][i]) if i < len(r["c"]) else "" for i in order]]
        for r in rows[:most]
    ]  # fmt: skip
    shares = [2, *[8] * grouped, *[9] * named, *[5] * len(order)]
    _grid(document, heads, lines, shares)
    notes = []
    if len(rows) > most:
        notes.append(f"{len(rows) - most:,} more rows are in the Excel file.")
    if same:
        text = ", ".join(f"{name} = {value[:60]}" for name, value in same[:20])
        notes.append(f"The same in all rows: {text}.")
    if left_out:
        more = f" and {len(left_out) - 12} more" if len(left_out) > 12 else ""
        notes.append(f"Only in the Excel file: {', '.join(left_out[:12])}{more}.")
    if notes:
        _quiet(document, " ".join(notes))
