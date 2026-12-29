"""Containers as Excel or CSV, to change them there, and back.

One sheet for each kind of container, one row for each container, one column for each parameter.
Several values are in one cell, each in a line of its own. When it comes back:

    a cell with another text    the value changes
    an empty cell               the value is deleted
    a row with a new name       a new container
    a row that is not there     nothing, or the container is deleted if somebody asks for it
"""

import csv
import io
import zipfile
from collections.abc import Callable, Iterable
from itertools import chain, islice
from pathlib import Path

import xlsxwriter
from openpyxl import load_workbook

from app.arxml.document import Container, Fresh
from app.arxml.draft import Draft
from app.arxml.edits import Edit
from app.arxml.rows import of_kind, table, values_of
from app.errors import ToolError

FIXED = ("Name", "Parent", "File")
ABOUT = "doc-parse"  # a hidden sheet that says what the others are
LONGEST = 32_767  # that a cell of Excel can have
_CUT = "(too long for Excel, and not changed by an import)"
_MOST_ROWS = 200_000
_MOST_UNPACKED = 500_000_000
_MOST_ERRORS = 50
OLDER = (
    "The ARXML files changed after this file was made. Values that changed since then "
    "are set back to those of this file, so look at the list."
)

_MOST_ABOVE = 20  # rows before the names of the columns

Titles = Callable[[str], Callable[[str], bool]]
Rows = Iterable[tuple[int, dict[str, str]]]  # the number of the row, and its texts by column


def write_excel(draft: Draft, scope: str, kinds: list[str], path: Path, all: bool) -> None:
    documents = draft.documents(scope)
    # Everything is a text, because Excel would make 1 of 01, and TRUE of true
    with xlsxwriter.Workbook(path, {"strings_to_numbers": False}) as book:
        head = book.add_format(
            {"bold": True, "bg_color": "#EEF1F4", "bottom": 1, "num_format": "@"}
        )
        cell = book.add_format({"num_format": "@", "valign": "top", "text_wrap": True})
        about, used = [("scope", scope), ("print", draft.print)], {ABOUT}
        for kind in kinds:
            rows, columns = table(documents, kind, all)
            names = [*FIXED, *(c["name"] for c in columns)]
            title = _title(kind.rpartition("/")[2], used)
            about.append((title, kind))
            sheet = book.add_worksheet(title)
            sheet.freeze_panes(1, 1)
            sheet.ignore_errors({"number_stored_as_text": "A1:XFD1048576"})
            for at, name in enumerate(names):
                width = {"Name": 40, "Parent": 40, "File": 30}.get(name, min(40, len(name) + 4))
                sheet.set_column(at, at, width, cell)
                sheet.write_string(0, at, name, head)
            for number, (file, container) in enumerate(rows, 1):
                for at, text in enumerate(_texts(file, container, names)):
                    if text:
                        text = text if len(text) <= LONGEST else _CUT
                        sheet.write_string(number, at, text, cell)
            sheet.autofilter(0, 0, max(1, len(rows)), len(names) - 1)
        sheet = book.add_worksheet(ABOUT)
        for number, pair in enumerate(about):
            for at, text in enumerate(pair):
                sheet.write_string(number, at, text)
        sheet.hide()


def write_csv(draft: Draft, scope: str, kind: str, path: Path, all: bool) -> None:
    rows, columns = table(draft.documents(scope), kind, all)
    names = [*FIXED, *(c["name"] for c in columns)]
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        out = csv.writer(file)
        out.writerow(names)
        out.writerows(_texts(f, c, names) for f, c in rows)


def write_table(
    path: Path, title: str, kind: str, names: list[str], rows: Iterable[dict[str, str]],
    about: list[tuple[str, str]], choices: dict[str, list[str]],
) -> None:  # fmt: skip
    """One table that is no kind of container. In some columns, Excel offers what there is."""
    with xlsxwriter.Workbook(path, {"strings_to_numbers": False}) as book:
        head = book.add_format({"bold": True, "bg_color": "#EEF1F4", "bottom": 1})
        cell = book.add_format({"num_format": "@", "valign": "top", "text_wrap": True})
        sheet = book.add_worksheet(title)
        sheet.freeze_panes(1, 1)
        sheet.ignore_errors({"number_stored_as_text": "A1:XFD1048576"})
        number, longest = 0, [len(name) + 4 for name in names]
        for number, row in enumerate(rows, 1):
            for at, name in enumerate(names):
                if text := row.get(name, ""):
                    longest[at] = max(longest[at], *(len(t) + 2 for t in text.split("\n")))
                    text = text if len(text) <= LONGEST else _CUT
                    sheet.write_string(number, at, text, cell)
        for at, name in enumerate(names):
            sheet.set_column(at, at, min(50, longest[at]), cell)
            sheet.write_string(0, at, name, head)
            offered = choices.get(name, [])
            if offered and len(",".join(offered)) <= 255:  # more does not fit
                sheet.data_validation(1, at, number + 1000, at, {
                    "validate": "list", "source": offered, "error_type": "information",
                })  # fmt: skip
        sheet.autofilter(0, 0, max(1, number), len(names) - 1)
        hidden = book.add_worksheet(ABOUT)
        for line, pair in enumerate([*about, (title, kind)]):
            for at, text in enumerate(pair):
                hidden.write_string(line, at, text)
        hidden.hide()


def _texts(file: str, container: Container, names: list[str]) -> list[str]:
    values = values_of(container)
    first = [container.name, container.path.rpartition("/")[0], file]
    return first + ["\n".join(values.get(name, ())) for name in names[len(FIXED) :]]


def _title(name: str, used: set[str]) -> str:
    """Excel allows 31 characters, and no two names that only differ in capital letters."""
    title, count = name[:31], 1
    while title.lower() in used:
        count += 1
        title = f"{name[: 30 - len(str(count))]}_{count}"
    used.add(title.lower())
    return title


# Back


def read(
    name: str, data: bytes, kind: str, key: str = "Name", titles: Titles | None = None
) -> tuple[dict[str, str], list[tuple[str, str, Rows]]]:
    """What the file says about itself, and its sheets: title, kind and rows. Each needs the
    column `key`, if there is one. With `titles`, the names of the columns do not have to be in
    the first row, because it says for a kind if a text is one of them."""
    if name.lower().endswith((".xlsx", ".xlsm")):
        return _read_excel(data, kind, key, titles)
    if name.lower().endswith((".csv", ".txt")):
        return {}, [("", kind, _read_csv(data, key, titles and titles(kind)))]
    raise ToolError("Choose an Excel file (.xlsx) or a CSV file.")


def _read_excel(
    data: bytes, kind: str, key: str, titles: Titles | None
) -> tuple[dict[str, str], list[tuple[str, str, Rows]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > _MOST_UNPACKED:
                raise ToolError("This Excel file is too large.", 413)
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        about = {}
        if ABOUT in book.sheetnames:
            for line in book[ABOUT].iter_rows(values_only=True, max_col=2):
                if line and line[0]:
                    about[str(line[0])] = str(line[1] or "") if len(line) > 1 else ""
        sheets = [s for s in book.worksheets if s.title != ABOUT]
        if about:
            chosen = [(s, about[s.title]) for s in sheets if s.title in about]
        else:  # not from here: the first one is for what the page shows
            chosen = [(s, kind) for s in sheets[:1]]
        found = []
        for sheet, of in chosen:
            lines = ([_as_text(v) for v in row] for row in sheet.iter_rows(values_only=True))
            found.append((sheet.title, of, _named(lines, key, titles and titles(of))))
        return about, found
    except ToolError:
        raise
    except Exception as error:  # openpyxl has many, one for each way to be broken
        raise ToolError(f"This Excel file cannot be read ({type(error).__name__}).") from error


def _as_text(value: object) -> str:
    """Somebody who types into Excel makes numbers and TRUE of texts."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _read_csv(data: bytes, key: str, is_title: Callable[[str], bool] | None) -> Rows:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    # In more than one row, because the first ones can be a heading without any
    first = "".join(islice(io.StringIO(text), _MOST_ABOVE if is_title else 1))
    delimiter = max(";,\t", key=first.count)  # Excel uses the one of the country
    try:
        lines = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        return _named(lines, key, is_title)
    except csv.Error as error:
        raise ToolError(f"This CSV file cannot be read: {error}.") from None


def _named(
    lines: Iterable[list[str]], key: str, is_title: Callable[[str], bool] | None = None
) -> list[tuple[int, dict[str, str]]]:  # fmt: skip
    lines, before = iter(lines), 0
    if is_title:  # above them can be a heading, or what somebody has to know
        first = list(islice(lines, _MOST_ABOVE))
        count = [sum(map(is_title, line)) for line in first]
        before = count.index(max(count)) if count else 0
        lines = chain(first[before:], lines)
    names = [" ".join(name.split()) for name in next(lines, [])]
    if key and key not in names:
        raise ToolError(f"The first row needs the names of the columns, one of them “{key}”.")
    twice = {n for n in names if n and names.count(n) > 1 and (not is_title or is_title(n))}
    if twice:
        raise ToolError(f"The column “{min(twice)}” is there twice.")
    found = []
    for number, line in enumerate(lines, before + 2):
        if number > _MOST_ROWS:
            raise ToolError(f"There are more than {_MOST_ROWS:,} rows.", 413)
        if any(text.strip() for text in line):
            line = [*line, *[""] * (len(names) - len(line))]
            found.append((number, {n: t for n, t in zip(names, line) if n}))
    return found


def take(
    edit: Edit, about: dict[str, str], sheets: list[tuple[str, str, Rows]], remove: bool
) -> list[str]:  # fmt: skip
    """Puts the rows into an edit. Returns what is wrong, and then nothing must be written."""
    errors: list[str] = []
    if about.get("print", edit.draft.print) != edit.draft.print:
        edit.notes.append(OLDER)
    # What is outside comes first, because a new container can have others that are new too
    for title, kind, rows in sorted(sheets, key=lambda s: s[1].count("/")):
        place = f"{title}, row" if title else "Row"
        there = of_kind(edit.documents, kind)
        if not there:
            errors.append(f"There is no {kind.rpartition('/')[2] or 'kind'} in these files.")
            continue
        known = edit.patterns.known.get(kind, {}).keys()
        others = [n for n in (rows[0][1] if rows else ()) if n not in FIXED and n not in known]
        if others:
            edit.notes.append(
                f"Left out, because no {kind.rpartition('/')[2]} has it: {', '.join(others[:20])}."
            )
        seen = set()
        for number, row in rows:
            try:
                if found := _find(there, row):
                    if found in seen:
                        raise ToolError(f"“{found[1].name}” is there twice.")
                    seen.add(found)
                    edit.set(*found, _changed(found[1], row, known))
                else:
                    _add(edit, there, kind, row, known)
            except ToolError as error:
                errors.append(f"{place} {number}: {error.message}")
                if len(errors) >= _MOST_ERRORS:
                    return errors
        if remove:
            for file, container in there:
                if (file, container) not in seen:
                    if uses := len(edit.uses(container)):
                        edit.notes.append(
                            f"“{container.name}” goes, but {uses} references to it stay."
                        )
                    edit.remove(file, container, False)
    edit.incomplete()
    return errors


def _find(there: list, row: dict[str, str]) -> tuple[str, Container] | None:
    """By name, and by the other two if the file has them."""
    name, parent, file = (row.get(n, "").strip() for n in FIXED)
    if not name:
        raise ToolError("It has no name.")
    found = [
        (f, c) for f, c in there
        if c.name == name and (not parent or c.path == f"{parent}/{name}")
        and (not file or f == file)
    ]  # fmt: skip
    if len(found) > 1:
        raise ToolError(f"Several are named “{name}”. Say which one with “Parent” and “File”.")
    return found[0] if found else None


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _changed(container: Container, row: dict[str, str], known: Iterable[str]) -> dict:
    found, now = {}, values_of(container)
    for column in known:
        text = row.get(column)
        old = now.get(column, [])
        if text is None or text == _CUT or _lines(text) == _lines("\n".join(old)):
            continue
        if any("\n" in one for one in old):
            raise ToolError(f"“{column}” has a line break in its value. Change it in the page.")
        found[column] = _lines(text)
    return found


def _add(edit: Edit, there: list, kind: str, row: dict[str, str], known: Iterable[str]) -> None:
    name, parent, file = (row.get(n, "").strip() for n in FIXED)
    if not parent:
        parents = {c.path.rpartition("/")[0] for _f, c in there}
        if len(parents) > 1:
            raise ToolError(f"“{name}” is new, so it needs a “Parent”.")
        parent = parents.pop()
    file, outer = _outer(edit, there, kind, parent, file)
    values = {c: _lines(row[c]) for c in known if _lines(row.get(c, "")) and row[c] != _CUT}
    edit.new(file, outer, kind, name, values)


def _outer(
    edit: Edit, there: list, kind: str, path: str, file: str
) -> tuple[str, Container | Fresh]:  # fmt: skip
    """Where a new container goes: into one of the files, or into another new one."""
    if fresh := edit.fresh.get(path):
        if file and file != fresh.file:
            raise ToolError(f"“{path}” is new too, and goes into {fresh.file}.")
        return fresh.file, fresh
    if places := [(f, c) for f, c in edit.at(path) if not file or f == file]:
        # A container in several files: where most others of this kind are
        count = [sum(1 for f, c in there if f == place[0]) for place in places]
        return places[count.index(max(count))]
    # One without values has nothing to fill in, so it is made on the way. The page shows it first
    above, _, name = path.rpartition("/")
    own = edit.patterns.parents.get(kind, "")
    if own in edit.patterns.parents and not edit.patterns.known.get(own):
        file, outer = _outer(edit, of_kind(edit.documents, own), own, above, file)
        return file, edit.new(file, outer, own, name, {})
    raise ToolError(f"There is no “{path}”{f' in {file}' if file else ''}.")
