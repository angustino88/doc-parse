"""One sheet for each table, with links between them."""

import re
from pathlib import Path

import xlsxwriter

from app.export import Selection

_LONGEST = 32_000  # characters in a cell, Excel allows 32,767
_MOST_LINKS = 60_000  # in a sheet, Excel allows 65,530
_SAFE_INTEGER = 1 << 53


class _Names:
    """Names of sheets: at most 31 characters, and each only once."""

    def __init__(self):
        self.used = {"history"}  # Excel keeps this one for itself

    def add(self, name: str) -> str:
        base = re.sub(r"[\[\]:*?/\\']", " ", name).strip() or "Sheet"
        found, count = base[:31], 1
        while found.lower() in self.used:
            count += 1
            end = f"~{count}"
            found = base[: 31 - len(end)] + end
        self.used.add(found.lower())
        return found


def workbook(target: Path) -> xlsxwriter.Workbook:
    # Text is never read as a formula: names in source code are not to be trusted
    options = {
        "constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False,
        "strings_to_numbers": False, "nan_inf_to_errors": True,
    }  # fmt: skip
    return xlsxwriter.Workbook(target, options)


def write(selection: Selection, target: Path) -> None:
    with workbook(target) as book:
        _Writer(selection, book).write()


def write_rows(selection: Selection, table: dict, rows: list[dict], target: Path) -> None:
    """Some rows of one table. Without links, because the rows are not where they were."""
    with workbook(target) as book:
        writer = _Writer(selection, book)
        writer.linked = False
        writer.table(table, rows)


class Sheets:
    """The looks of all Excel files."""

    def __init__(self, book: xlsxwriter.Workbook):
        self.book = book
        self.head = book.add_format(
            {"bold": True, "bg_color": "#1C2630", "font_color": "#FFFFFF", "valign": "top"}
        )
        self.title = book.add_format({"bold": True, "font_size": 16})
        self.bold = book.add_format({"bold": True})
        self.link = book.add_format({"font_color": "#0B6E78", "underline": 1})
        self.quiet = book.add_format({"font_color": "#55616D"})
        self.bad = book.add_format({"font_color": "#B3261E", "bold": True})
        self.good = book.add_format({"font_color": "#12703A"})

    def sheet(
        self, name: str, heads: list[str], widths: list[int], rows: int,
        above: list[str] | None = None, columns: int = 0,
    ):  # fmt: skip
        """`columns` stay in sight when the sheet is moved to the side."""
        sheet = self.book.add_worksheet(name)
        for index, width in enumerate(widths):
            sheet.set_column(index, index, width)
        for index, text in enumerate(above or ()):
            sheet.write_string(0, index, text[:_LONGEST], self.head)
        line = 1 if above else 0
        for index, head in enumerate(heads):
            sheet.write_string(line, index, head[:_LONGEST], self.head)
        sheet.freeze_panes(line + 1, columns)
        if rows:
            sheet.autofilter(line, 0, line + rows, len(heads) - 1)
        return sheet


class _Writer(Sheets):
    def __init__(self, selection: Selection, book: xlsxwriter.Workbook):
        super().__init__(book)
        self.selection, self.linked = selection, True
        names = _Names()
        self.fixed = {n: names.add(n) for n in ("Summary", "Tables", "Checks", "Defines", "Notes")}
        self.sheets = {}
        # Above the names of the columns, objects have a line with the files
        self.heads = {t["id"]: 2 if t["groups"] else 1 for t in selection.tables}
        for table in selection.tables:
            symbol = table["symbol"]
            prefix = f"{table['module']}_"
            if table["title"] and table["module"] == "Overview":
                symbol, prefix = table["title"], ""
            short = symbol if symbol.lower().startswith(prefix.lower()) else prefix + symbol
            self.sheets[table["id"]] = names.add(short)

    def write(self) -> None:
        self._summary()
        self._list()
        self._checks()
        for table in self.selection.tables:
            self.table(table, self.selection.result.rows_once(table["id"]))
        self._defines()
        self._notes()

    def _summary(self) -> None:
        sheet = self.book.add_worksheet(self.fixed["Summary"])
        sheet.set_column(0, 0, 18)
        sheet.set_column(1, 1, 16)
        sheet.set_column(2, 2, 62)
        sheet.set_column(3, 5, 18)
        sheet.write_string(0, 0, "Basic software configuration", self.title)
        line = 2
        for name, value in self.selection.facts():
            sheet.write_string(line, 0, name, self.bold)
            sheet.write_string(line, 1, value[:_LONGEST])
            line += 1
        line += 1
        for index, head in enumerate(["Module", "Group", "", "Version", "Generator", "Tables"]):
            sheet.write_string(line, index, head, self.head)
        counts: dict[str, int] = {}
        for table in self.selection.tables:
            counts[table["module"]] = counts.get(table["module"], 0) + 1
        for module in self.selection.module_list:
            line += 1
            sheet.write_string(line, 0, module["name"], self.bold)
            sheet.write_string(line, 1, module["group"])
            text = module["about"] if module["configured"] else "Not configured in this project"
            sheet.write_string(line, 2, text)
            sheet.write_string(line, 3, module["version"])
            sheet.write_string(line, 4, module["generator"])
            sheet.write_number(line, 5, counts.get(module["name"], 0))

    def _list(self) -> None:
        tables = self.selection.tables
        heads = ["Sheet", "Module", "Name in the code", "Rows", "Type", "File", "Line"]
        sheet = self.sheet(
            self.fixed["Tables"], heads, [34, 16, 44, 8, 34, 60, 8], len(tables)
        )  # fmt: skip
        for line, table in enumerate(tables, 1):
            name = self.sheets[table["id"]]
            sheet.write_url(line, 0, f"internal:'{name}'!A1", self.link, name)
            sheet.write_string(line, 1, table["module"])
            sheet.write_string(line, 2, table["symbol"])
            sheet.write_number(line, 3, table["rows"])
            sheet.write_string(line, 4, table["type"])
            sheet.write_string(line, 5, table["file"])
            if table["line"]:
                sheet.write_number(line, 6, table["line"])

    def _checks(self) -> None:
        checks = self.selection.result.index["checks"]
        sheet = self.sheet(
            self.fixed["Checks"], ["Result", "Check", "Detail", "Examples"], [12, 60, 40, 100],
            len(checks),
        )  # fmt: skip
        words = {
            "ok": ("Passed", self.good), "failed": ("Failed", self.bad),
            "skipped": ("Not possible", self.quiet),
        }  # fmt: skip
        for line, check in enumerate(checks, 1):
            sheet.write_string(line, 0, *words[check["state"]])
            sheet.write_string(line, 1, check["title"])
            sheet.write_string(line, 2, check["detail"])
            sheet.write_string(line, 3, "\n".join(check["examples"][:10])[:_LONGEST])

    def table(self, table: dict, rows: list[dict]) -> None:
        grouped = any("a" in row for row in rows)
        more = any("m" in row for row in rows)
        heads = ["Index", *["Array"] * grouped, "Name", *["Second name"] * more]
        widths = [8, *[40] * grouped, 42, *[42] * more]
        # A column with names or pointers gets a second one, as written in the code
        spread: list[tuple[int, bool]] = []
        for index, column in enumerate(table["columns"]):
            cells = [row["c"][index] for row in rows if index < len(row["c"])]
            named = any(_has_name(cell) for cell in cells) and any(
                cell and isinstance(cell.get("v"), int) for cell in cells
            )
            for written in (False, True) if named else (False,):
                spread.append((index, written))
                heads.append(column["name"] + (" (written)" if written else ""))
                widths.append(min(max(len(heads[-1]) + 3, 34 if written else 14), 60))
        above, columns = None, 0
        if table["groups"]:
            columns = len(heads) - len(spread)
            above, before = [""] * columns, None
            for index, _written in spread:
                group = table["groups"][table["columns"][index]["group"]]
                above.append("" if group is before else _place(group))
                before = group
        sheet = self.sheet(self.sheets[table["id"]], heads, widths, len(rows), above, columns)
        links = 0
        for line, row in enumerate(rows, self.heads[table["id"]]):
            quiet = self.quiet if "k" in row else None
            sheet.write_number(line, 0, row["i"], quiet)
            texts = [row.get("a", "")] * grouped + [row["n"]] + [row.get("m", "")] * more
            for column, text in enumerate(texts, 1):
                sheet.write_string(line, column, text[:_LONGEST], quiet)
            first = 1 + len(texts)
            twice = {index for index, written in spread if written}
            for column, (index, written) in enumerate(spread, first):
                cell = row["c"][index] if index < len(row["c"]) else None
                if cell is None:
                    continue
                target = cell.get("to")
                # The link is only on one of the two
                carries = self.linked and (written or index not in twice)
                if target and carries and target[0] in self.sheets and links < _MOST_LINKS:
                    links += 1
                    there = target[1] + self.heads[target[0]] + 1
                    place = f"internal:'{self.sheets[target[0]]}'!A{there}"
                    sheet.write_url(line, column, place, self.link, cell["r"][:_LONGEST])
                elif written:
                    sheet.write_string(line, column, cell["r"][:_LONGEST], quiet)
                else:
                    self._value(sheet, line, column, cell, quiet)

    @staticmethod
    def _value(sheet, line: int, column: int, cell: dict, form) -> None:
        value = cell.get("v")
        if isinstance(value, bool):
            sheet.write_boolean(line, column, value, form)
        elif isinstance(value, float) or (isinstance(value, int) and abs(value) < _SAFE_INTEGER):
            sheet.write_number(line, column, value, form)
        elif isinstance(value, str):
            sheet.write_string(line, column, value[:_LONGEST], form)
        else:
            sheet.write_string(line, column, cell["r"][:_LONGEST], form)

    def _defines(self) -> None:
        macros = [m for m in self.selection.result.macros if self.selection.has(m["module"])]
        heads = ["Module", "Name", "Value", "Written", "Kind", "File", "Line", "Comment"]
        sheet = self.sheet(
            self.fixed["Defines"], heads, [14, 60, 16, 50, 10, 60, 8, 50], len(macros)
        )
        for line, macro in enumerate(macros, 1):
            sheet.write_string(line, 0, macro["module"])
            sheet.write_string(line, 1, macro.get("name_shown", macro["name"])[:_LONGEST])
            if "value" in macro:
                self._value(sheet, line, 2, {"v": macro["value"], "r": macro["raw"]}, None)
            sheet.write_string(line, 3, macro["raw"][:_LONGEST])
            sheet.write_string(line, 4, macro["kind"])
            sheet.write_string(line, 5, macro["file"])
            sheet.write_number(line, 6, macro["line"])
            sheet.write_string(line, 7, macro.get("comment", ""))

    def _notes(self) -> None:
        notes = self.selection.result.diagnostics
        heads = ["Level", "What", "Name or text", "How often", "Where"]
        sheet = self.sheet(self.fixed["Notes"], heads, [10, 62, 60, 10, 100], len(notes))
        for line, note in enumerate(notes, 1):
            sheet.write_string(line, 0, note["level"])
            sheet.write_string(line, 1, note["about"])
            sheet.write_string(line, 2, note["text"][:_LONGEST])
            sheet.write_number(line, 3, note["count"])
            sheet.write_string(line, 4, "\n".join(note["places"][:5]))


def _place(group: dict) -> str:
    text = ", ".join(x for x in (group["title"], group["symbol"]) if x)
    return f"{text} ({group['how']})" if group["how"] else text


def _has_name(cell: dict | None) -> bool:
    return cell is not None and cell["t"] in ("symbol", "expression", "address")
