"""The forms as an Excel file: a guide, and a sheet for each list.

    row 1    what the sheet is for
    row 2    groups of columns
    row 3    what to write in a column
    row 4    the titles of the columns
    then     what is there, and empty rows for more

Two hidden sheets have the choices for the cells, and what the file is, see sheet.read.
"""

from pathlib import Path

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

from app.arxml import sheet
from app.arxml.draft import Draft
from app.arxml.edits import Edit
from app.arxml.faults import EVENT, Faults
from app.arxml.forms import FORMS, ORDER, Filled, Shown
from app.arxml.lists import LIKE, LISTS, NAME, Items
from app.errors import ToolError

ALL = "project"  # all lists in one file
_CHOICES = "Choices"
_TITLES = 3  # the row, counted from 0
_EMPTY = 200  # rows to fill in
# Pairs of a strong and a light color, for the groups
_COLORS = (
    ("#1F4E5F", "#DCE9EE"), ("#5B4B8A", "#E7E2F2"), ("#2E6B4F", "#DDEEE4"), ("#8A5A1F", "#F6E9D6"),
    ("#7A3B52", "#F3E0E7"), ("#4A5560", "#E6E9EC"),
)  # fmt: skip
_STRICT = {"yes", "access", "tick", "of"}  # other texts are always wrong
_STEPS = (
    ("1", "Go to the sheet that you need. Each row is one event, DID, routine or block."),
    ("2", "Change a cell, or fill in the first empty row below for a new one. Many cells have a "
          "list: click the cell, and then the arrow."),
    ("3", "Save the file, and load it on the same page where you downloaded it."),
    ("4", "Look at what will change, and take it over. Until then, nothing changes."),
)  # fmt: skip
_RULES = (
    ("Dark title", "A new one is not complete without it. The cell gets red if it is missing."),
    ("Light title", "Can stay empty. A new one then takes the value of the most similar one that "
                    "is there, or of the one in “Same as”."),
    ("Empty cell", "In a row that was there, it changes nothing. Only an event with no “DTC code” "
                   "and no “DTC name” has no DTC, and with no “Function IDs (FID)”, it "
                   "has no inhibition."),
    ("-", "Takes a value away, in DIDs, routines and blocks."),
    ("x", "Put it below each session in which it is possible. Below “All”, no session is checked."),
    ("+", "At the top, above “Same as”: shows all other attributes of AUTOSAR, for those who need "
          "them."),
    ("Several values", "One in each line (Alt+Enter), or with commas."),
    ("Rows", "One that you delete here stays in the configuration. The order does not matter."),
    ("Columns", "You can hide, move or delete them, and add your own, such as the owner. Those are "
                "left out."),
)  # fmt: skip


def engine(edit: Edit, kind: str) -> Faults | Items:
    return Faults(edit) if kind == "faults" else Items(edit, LISTS[kind])


def _possible(one: Faults | Items) -> bool:
    return bool(one.events) if isinstance(one, Faults) else one.root is not None


def about(edit: Edit, what: str) -> dict:
    """What there is for a list, and the columns of its form."""
    if what == ALL:
        found = [(k, engine(edit, k)) for k in ORDER]
        return {"lists": [
            {"list": k, "count": len(one.events if k == "faults" else one.items)}
            for k, one in found if _possible(one)
        ]}  # fmt: skip
    one = engine(edit, what)
    columns = Filled(one, what).columns if _possible(one) else []
    return one.about() | {"columns": [
        {"title": c.title, "group": c.group, "hint": c.hint, "need": c.column.need,
         "example": c.column.example or (c.choices[0] if c.kind == "tick" else ""),
         "autosar": c.autosar, "more": c.column.more, "used": not c.note}
        for c in columns
    ]}  # fmt: skip


def write(draft: Draft, scope: str, path: Path, what: str) -> None:
    edit = Edit(draft, scope)
    kinds = ORDER if what == ALL else (what,)
    forms = [Filled(one, k) for k in kinds if _possible(one := engine(edit, k))]
    if not forms:
        raise ToolError("These files have nothing for this list.", 404)
    # Everything is a text, because Excel would make 1 of 01, and a date of 1-2
    with xlsxwriter.Workbook(path, {"strings_to_numbers": False}) as book:
        _Book(book).write(forms, [("scope", scope), ("print", draft.print)])


class _Book:
    def __init__(self, book: xlsxwriter.Workbook):
        self.book = book
        self.formats: dict[tuple, object] = {}

    def style(self, **more):
        key = tuple(sorted(more.items()))
        if key not in self.formats:
            own = {"font_name": "Calibri", "font_size": 11, "valign": "top"}
            self.formats[key] = self.book.add_format(own | more)
        return self.formats[key]

    def write(self, forms: list[Filled], about: list[tuple[str, str]]) -> None:
        guide = self.book.add_worksheet("Guide")
        sheets = [self.book.add_worksheet(f.form.title) for f in forms]
        self.choices, self.lists = self.book.add_worksheet(_CHOICES), 0
        for form, one in zip(forms, sheets):
            self._sheet(one, form)
        self._guide(guide, forms)
        self.choices.hide()
        hidden = self.book.add_worksheet(sheet.ABOUT)
        for number, pair in enumerate([*about, *((f.form.title, f.kind) for f in forms)]):
            for at, text in enumerate(pair):
                hidden.write_string(number, at, text)
        hidden.hide()
        if len(sheets) == 1:
            sheets[0].activate()

    def _sheet(self, page, form: Filled) -> None:
        columns, style = form.columns, self.style
        colors = dict(zip(dict.fromkeys(c.group for c in columns), _COLORS * 3))
        line = {"border": 1, "border_color": "#D5DADF"}
        page.set_row(0, 24)
        page.set_row(2, 48)
        page.set_row(_TITLES, 62)
        page.write_string(0, 0, form.form.title, style(bold=True, font_size=16))
        text = form.form.text
        if any(c.column.more for c in columns):
            text += " All other attributes are folded: click the + above “Same as”."
        page.write_string(0, form.form.fixed, text, style(font_color="#5A6570"))
        start = 0
        for at, one in enumerate(columns):
            strong, light = colors[one.group]
            if at + 1 == len(columns) or columns[at + 1].group != one.group:
                band = style(bold=True, font_color="#FFFFFF", bg_color=strong, align="left")
                if at > start:
                    page.merge_range(1, start, 1, at, one.group, band)
                else:
                    page.write_string(1, at, one.group, band)
                start = at + 1
            title = {"font_color": "#FFFFFF", "bg_color": strong} if one.column.need else {
                "bg_color": light}  # fmt: skip
            hint = style(italic=True, font_size=9, font_color="#5A6570", text_wrap=True, **line)
            page.write_string(2, at, one.hint, hint)
            head = style(bold=True, text_wrap=True, valign="vcenter", **title, **line)
            page.write_string(_TITLES, at, one.title, head)
            if one.autosar:
                comment = f"AUTOSAR: {one.autosar}\n{one.note}".strip()[:1000]
                page.write_comment(_TITLES, at, comment, {
                    "x_scale": 2.2, "font_size": 9,
                })  # fmt: skip
        number = _TITLES
        middle = {"align": "center"}
        cells = [
            style(num_format="@", text_wrap=True, **line, **(middle if c.kind == "tick" else {}))
            for c in columns
        ]
        for at, one in enumerate(columns):
            width = one.column.width if one.column.title else 11 if one.kind == "tick" else 16
            words = [len(word) for word in one.title.split()]
            if not one.raw:  # not more than four lines
                width = max(width, *(w + 3 for w in words), len(one.title) / 3 + 3)
            folded = {"level": 1, "hidden": True} if one.column.more else {}
            if one.kind == LIKE and columns[-1].column.more:
                folded = {"collapsed": True}
            page.set_column(at, at, width, style(num_format="@", text_wrap=True), folded)
        page.outline_settings(True, True, False, False)  # the + is at the left of them
        for row in form.lines():
            number += 1
            for at, one in enumerate(columns):
                text = row.get(one.title, "")
                if len(text) > sheet.LONGEST:
                    raise ToolError(f"“{one.title}” of a row is too long for Excel.")
                page.write_string(number, at, text, cells[at]) if text else page.write_blank(
                    number, at, None, cells[at]
                )
        last = number + _EMPTY
        for empty in range(number + 1, last + 1):
            for at, cell in enumerate(cells):
                page.write_blank(empty, at, None, cell)
        for at, one in enumerate(columns):
            self._offer(page, at, last, one)
        self._missing(page, form, last)
        page.ignore_errors(
            {"number_stored_as_text": f"A1:{xl_col_to_name(len(columns))}{last + 1}"}
        )
        page.freeze_panes(_TITLES + 1, form.form.fixed)
        page.autofilter(_TITLES, 0, max(number, _TITLES + 1), len(columns) - 1)
        page.set_landscape()
        page.fit_to_pages(1, 0)
        page.repeat_rows(_TITLES)

    def _offer(self, page, at: int, last: int, one: Shown) -> None:
        """What Excel offers in a column. The texts are in a sheet of their own, because only 255
        letters fit in here."""
        if not one.choices:
            return
        for row, text in enumerate(one.choices):
            self.choices.write_string(row, self.lists, text)
        name = xl_col_to_name(self.lists, True)
        self.lists += 1
        strict = one.kind in _STRICT
        page.data_validation(_TITLES + 1, at, last, at, {
            "validate": "list", "source": f"={_CHOICES}!{name}$1:{name}${len(one.choices)}",
            "show_error": strict, "error_title": one.title[:32],
            "error_message": f"Choose one of: {', '.join(one.choices)}."[:255] if strict else "",
        })  # fmt: skip

    def _missing(self, page, form: Filled, last: int) -> None:
        """Red cells for what a row still needs."""
        key = next(i for i, c in enumerate(form.columns) if c.kind in (NAME, EVENT))
        first, red = _TITLES + 2, self.book.add_format({"bg_color": "#F9D2CE"})
        name = f"${xl_col_to_name(key)}{first}"
        for at, one in enumerate(form.columns):
            if not one.column.need:
                continue
            own = f"{xl_col_to_name(at)}{first}"
            some = f"COUNTA($A{first}:${xl_col_to_name(len(form.columns) - 1)}{first})>0"
            if form.places:  # a row for one more signal can do without a name
                some = f'$A{first}<>""'
            rule = f'AND({name}<>"",{own}="")' if at != key else f'AND({some},{own}="")'
            page.conditional_format(_TITLES + 1, at, last, at, {
                "type": "formula", "criteria": f"={rule}", "format": red,
            })  # fmt: skip

    def _guide(self, page, forms: list[Filled]) -> None:
        style, row = self.style, 0
        text = style(text_wrap=True)
        bold = style(bold=True, text_wrap=True)
        head = style(bold=True, bg_color="#1F4E5F", font_color="#FFFFFF")
        page.hide_gridlines(2)
        for at, width in enumerate((22, 12, 52, 30, 60)):
            page.set_column(at, at, width)
        page.set_row(0, 26)
        page.write_string(row, 0, "How to fill in this file", style(bold=True, font_size=18))
        for title, lines in (("Steps", _STEPS), ("What the cells mean", _RULES)):
            row += 2
            page.write_string(row, 0, title, style(bold=True, font_size=13))
            for name, about in lines:
                row += 1
                page.write_string(row, 0, name, bold)
                page.merge_range(row, 1, row, 3, about, text)
                if len(about) > 95:
                    page.set_row(row, 15 * (1 + len(about) // 95))
        for form in forms:
            row += 2
            page.write_string(row, 0, f"Sheet “{form.form.title}”", style(bold=True, font_size=13))
            page.write_string(row + 1, 0, form.form.text, style(font_color="#5A6570"))
            row += 2
            for at, name in enumerate(("Column", "Needed", "What to write", "Example", "AUTOSAR")):
                page.write_string(row, at, name, head)
            for one in form.columns:
                row += 1
                offered = "Choose from the list" if one.choices and one.kind != "tick" else ""
                about = ". ".join(dict.fromkeys(t for t in (one.hint.rstrip("."), offered) if t))
                page.write_string(row, 0, one.title, bold)
                page.write_string(row, 1, "Yes" if one.column.need else "", text)
                page.write_string(row, 2, about, text)
                example = one.column.example or ("x" if one.kind == "tick" else "")
                page.write_string(row, 3, example, style(text_wrap=True, font_color="#2E6B4F"))
                page.write_string(row, 4, one.autosar, style(text_wrap=True, font_color="#8A949E"))


def take(edit: Edit, about: dict[str, str], sheets: list, what: str) -> tuple[list, list[str]]:
    """What the lists of a file change: the rows of each, and what is wrong. `sheets` is from
    sheet.read."""
    kinds = [kind for _title, kind, _rows in sheets]
    if set(kinds) - FORMS.keys() or not (what in kinds or (what == ALL and kinds)):
        name = "these lists" if what == ALL else FORMS[what].title
        raise ToolError(f"This file has other tables. This page is for {name}.")
    if about.get("print", edit.draft.print) != edit.draft.print:
        edit.notes.append(sheet.OLDER)
    known = {title for title, _kind, _rows in sheets}
    if gone := [t for t, k in about.items() if k in FORMS and t not in known]:
        edit.notes.append(f"Not read, because the sheet is not there any more: {', '.join(gone)}.")
    rows, errors = [], []
    for title, kind, lines in sheets:
        if not lines and len(sheets) > 1:
            continue
        before = f"{title}: " if len(sheets) > 1 else ""
        notes = len(edit.notes)
        form = None
        try:
            one = engine(edit, kind)
            form = Filled(one, kind)
            read, wrong = form.read(lines)
            if not wrong:
                one.run(read)
                wrong = one.errors
            rows += [{"list": kind, **row} for row in one.rows]
        except ToolError as error:
            if not before:
                raise ToolError(form.say(error.message) if form else error.message) from None
            wrong = [error.message]
        errors += [before + (form.say(e) if form else e) for e in wrong]
        if form:
            edit.notes[notes:] = [form.say(note) for note in edit.notes[notes:]]
    return rows, errors
