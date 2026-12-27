"""Reads one whole configuration: all files of a variant, together with the headers around it."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.parsing.checks import Check, checks
from app.parsing.expression import Evaluator, NotConstant
from app.parsing.initialiser import Declaration, declarations
from app.parsing.links import link
from app.parsing.modules import about, module_of, order
from app.parsing.objects import Names, objects
from app.parsing.preprocess import Definitions, Files, Notes, Unit, skipped_header
from app.parsing.reports import arxml_tables, csv_table
from app.parsing.scan import Variant
from app.parsing.source import Macro, SourceFile
from app.parsing.structs import Types, numbers, types_in
from app.parsing.tables import Builder, Column, Row, Table, grouped, macro_table
from app.parsing.values import Values
from app.parsing.views import OVERVIEW, inhibitions

_GETTER = re.compile(
    r"\b(\w+)\s*\([^()]*\)\s*\{[^{}]*?GETBITS(?:8|16|32)?\s*\(\s*\(*\s*(\w+)\s*\[[^\]]*\]\s*\)?"
    r"\s*\.\s*(\w+)\s*\)?\s*,\s*(\w+)\s*,\s*(\w+)\s*\)",
)
_BANNER = re.compile(r"\$(Generator__|Editor_____)\s*:[ \t]*(\S[^\n]*)")
_GENERATOR = re.compile(r"(\w+)\s*/\s*(AR\d+(?:\.\d+)+)")
_DECLARES = re.compile(r"\w+\s*(?:\[[^\]]*\]\s*)+=\s*\{")
_NOT_CONFIGURED = re.compile(r"not configured in (the|this) project|No configuration present", re.I)
_SWITCHES = {"STD_ON", "STD_OFF", "TRUE", "FALSE"}

# In data2 and data4 of Dem, for uploads without the functions that read them: position and name
_DEM_BITS = {
    ("Dem_EvtParam_32", "data2"): [
        (0, "Category"), (4, "UserDefinedDTCOrigin"), (13, "DebounceParamSettingIndex"),
        (22, "EventPriority"), (26, "MaxNumberFreezeFrameRecords"),
        (28, "EnableConditionGroupIndex"),
    ],
    ("Dem_EvtParam_32", "data4"): [
        (0, "DebounceBehavior"), (1, "IsRecoverable"), (2, "StoreTestFailedToNextOC"),
        (3, "IsEventDestPrimary"), (4, "IsEventDestUserDefined"), (5, "IsEventDestMirror"),
        (6, "AgingAllowed"), (7, "Significance"), (8, "OperationCycleID"), (10, "AgingCycleID"),
        (12, "InitialNotAvailabilityStatus"), (13, "DebounceMethodIndex"),
        (15, "AgingThresholdForTFSLC"), (16, "FailureConfirmationThreshold"),
        (17, "StorageConditionGroupIndex"), (18, "IsFFPrestorageSupported"), (19, "IsKindBSW"),
        (20, "IsEventAvailableInVariant"),
    ],
}  # fmt: skip

_EXPLAINED = {
    "MISSING_HEADER": ("info", "Header that is not in the upload"),
    "UNDEFINED_IN_IF": ("info", "Name in an #if that is defined nowhere, so it counts as 0"),
    "UNREADABLE_IF": ("warning", "#if that could not be evaluated, so its branch was left out"),
    "UNBALANCED_IF": ("warning", "#if and #endif do not fit together"),
    "ERROR_DIRECTIVE": ("warning", "#error in a part that is read"),
    "UNKNOWN_NAME": ("info", "Function, or a constant whose header is not in the upload"),
    "FAILED_FILE": ("error", "File that could not be read"),
}


@dataclass(slots=True)
class Module:
    name: str
    group: str
    about: str
    files: list[str] = field(default_factory=list)
    version: str = ""
    generator: str = ""
    editors: list[str] = field(default_factory=list)
    configured: bool = True


@dataclass(slots=True)
class Configuration:
    variant: Variant
    modules: list[Module]
    tables: list[Table]
    macros: list[dict]
    checks: list[Check]
    diagnostics: list[dict]
    files: int
    paths: list[str]  # of all files that belong to it, also those of the static code


def files_of(paths: Iterable[str], variant: Variant, variants: list[Variant]) -> list[str]:
    """The files of this variant, and all headers that belong to no variant."""
    folders = {v.folder for v in variants}
    overlays = {v.overlay for v in variants if v.overlay}
    paths = list(paths)
    replaced = {
        PurePosixPath(p).name.lower() for p in paths if variant.overlay and _in(p, variant.overlay)
    }
    result = []
    for path in paths:
        if _in(path, variant.folder):
            overlay = next((o for o in overlays if _in(path, o)), None)
            if overlay and overlay != variant.overlay:
                continue
            if not overlay and PurePosixPath(path).name.lower() in replaced:
                continue
        elif any(_in(path, folder) for folder in folders):
            continue
        result.append(path)
    return result


def _in(path: str, folder: str) -> bool:
    return not folder or path.startswith(folder + "/")


class Reader:
    def __init__(
        self,
        root: Path,
        paths: list[str],
        variant: Variant,
        variants: list[Variant],
        progress: Callable[[float, str], None] = lambda _part, _text: None,
    ):
        self.root, self.variant, self.progress = root, variant, progress
        self.other_names = {
            v.name.rpartition("/")[2].lower() for v in variants if v.folder != variant.folder
        }
        self.paths = files_of(paths, variant, variants)
        self.notes = Notes()
        code = [SourceFile(root, p) for p in self.paths if p.lower().endswith((".c", ".h"))]
        self.files = Files(code)
        self.own = [f for f in code if _in(f.path, variant.folder)]
        project = f"{variant.project}/" if variant.project else ""
        around = (f"{project}inc/", f"{project}cfg/")
        self.shared = [f for f in code if f not in self.own and f.path.startswith(around)]
        self._types: dict[tuple[str, int], tuple[Types, dict[str, int]]] = {}
        self.tables: list[Table] = []
        self.singles: dict[str, list[tuple[Declaration, Values, str]]] = {}
        self.local_macros: dict[tuple[str, str], Macro] = {}
        self.used: set[str] = set()

    def read(self) -> Configuration:
        self.progress(0.02, "Reading the headers")
        headers = [
            f for f in [*self.own, *self.shared]
            if f.name.lower().endswith(".h") and not skipped_header(f.name)
        ]  # fmt: skip
        self.definitions = Definitions(self.files, headers, self.variant.folder, self.notes)
        everything = self.definitions.unit
        self.types, self.constants = self._types_of(everything)
        self.bits = self._bits(everything)
        self.evaluator = Evaluator(everything.macros.get, self.constants.get)

        sources = [f for f in self.own if f.name.lower().endswith(".c") and module_of(f.path)]
        size = sum((self.root / f.path).stat().st_size for f in sources) or 1
        done = 0
        for file in sources:
            self.progress(0.1 + 0.65 * done / size, f"Reading {file.name}")
            done += (self.root / file.path).stat().st_size
            self._guarded(file, self._read_source)
            file.forget()
        self.progress(0.76, "Reading tables in macros")
        for file in headers:
            if module_of(file.path) and "{" in (text := everything.active.get(file.path, "")):
                values = self._values(self.evaluator, file.path)
                self._declared(file, text, Builder(values, self.types, self.bits, self.used))
        self._macro_tables()
        self._single_values()

        self.progress(0.8, "Reading reports and ARXML files")
        for path in self.paths:
            if path.lower().endswith(".csv") and _in(path, self.variant.folder):
                self._guarded(SourceFile(self.root, path), self._read_csv)
        self._read_arxml()

        self.progress(0.88, "Connecting the modules")
        tables = grouped(self.tables)
        links = link(tables, self.number, self._unknown)
        names = Names(self.numbers, self.number, list(self.definitions.macros()))
        made = [*objects(links, names), inhibitions(links, self.numbers)]
        for table in filter(None, made):
            links.tables[table.id] = table
        found = checks(links, self.number, self.numbers)
        modules = self._modules(links.tables.values())
        names = [m.name for m in modules]
        kinds = {"view": 0, "array": 1, "struct": 1, "macro": 2, "report": 3, "arxml": 3}
        ordered = sorted(
            links.tables.values(),
            key=lambda t: (
                -1 if t.module == OVERVIEW else names.index(t.module),
                kinds.get(t.kind, 4),
                -len(t.rows) if t.module != OVERVIEW else 0,
                t.symbol,
            ),
        )
        return Configuration(
            self.variant, modules, ordered, self._macro_list(), found, self._diagnostics(),
            len(self.own), self.paths,
        )  # fmt: skip

    def _guarded(self, file: SourceFile, step: Callable[[SourceFile], None]) -> None:
        """One file that nobody expected must not cost all others."""
        try:
            step(file)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError) as exc:
            self.notes.add("FAILED_FILE", f"{type(exc).__name__}: {exc}"[:200], file.path)
        except RecursionError:
            self.notes.add("FAILED_FILE", "Lists are nested too deeply", file.path)

    def _read_source(self, file: SourceFile) -> None:
        unit = Unit(self.files, self.variant.folder, self.notes, self.definitions)
        unit.read(file)
        types, constants = self._types_of(unit)
        types = Types(self.types.structs | types.structs, self.types.aliases | types.aliases, [])
        known = self.constants | constants
        values = self._values(Evaluator(unit.find, known.get), file.path)
        builder = Builder(values, types, self.bits, self.used)
        self._declared(file, unit.active[file.path], builder)
        for name, macro in unit.macros.items():
            if macro.file == file.path:
                self.local_macros[file.path, name] = macro

    def _values(self, evaluator: Evaluator, path: str) -> Values:
        return Values(evaluator, lambda name, line: self._unknown(name, path, line))

    def _unknown(self, name: str, path: str, line: int) -> None:
        if name:
            self.notes.add("UNKNOWN_NAME", name, f"{path}:{line}")

    def _declared(self, file: SourceFile, text: str, builder: Builder, first: int = 1) -> None:
        module = module_of(file.path)
        if not module or "=" not in text:
            return
        for found in declarations(text, first):
            table = builder.table(
                module, found.name, found.ctype, found.dims, found.value, found.above,
                file.path, found.line,
            )  # fmt: skip
            if table:
                self.tables.append(table)
            elif found.value.items is None:
                self.singles.setdefault(module, []).append((found, builder.values, file.path))

    def _types_of(self, unit: Unit) -> tuple[Types, dict[str, int]]:
        structs, aliases, constants = {}, {}, {}
        for path, text in unit.active.items():
            key = (path, hash(text))
            if key not in self._types:
                types = types_in(text)
                evaluator = Evaluator(unit.find, constants.get)
                self._types[key] = types, numbers(types.enums, evaluator.evaluate)
            types, own = self._types[key]
            structs |= types.structs
            aliases |= types.aliases
            constants |= own
        return Types(structs, aliases, []), constants

    def _bits(self, unit: Unit) -> dict[tuple[str, str], list[tuple[int, int, str]]]:
        """The names of the bits are in the functions that read them."""
        read: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
        evaluator = Evaluator(unit.macros.get)
        for path, text in unit.active.items():
            if "GETBITS" not in text or not _in(path, self.variant.folder):
                continue
            for name, array, member, position, width in _GETTER.findall(text):
                try:
                    place = int(evaluator.evaluate(position)), int(evaluator.evaluate(width))
                except NotConstant:
                    continue
                short = re.sub(r"^Dem_(Cfg_)?(Evt|Event|Dtc|DTC)?(Param)?_?(Get)?", "", name)
                read.setdefault((array, member), []).append((*place, short or name))
        for key, known in _DEM_BITS.items():
            # What the functions say counts more, and comes later in the list
            read[key] = [(position, 0, name) for position, name in known] + read.get(key, [])
        return read

    def _macro_tables(self) -> None:
        values: dict[str, Values] = {}
        for macro in list(self.definitions.macros()):
            module = module_of(macro.file)
            if not module or not macro.is_table or macro.name in self.used:
                continue
            if macro.file not in values:
                values[macro.file] = self._values(self.evaluator, macro.file)
            builder = Builder(values[macro.file], self.types, self.bits, self.used)
            if _DECLARES.search(macro.body):
                file = self.files.by_path[macro.file]
                self._declared(file, macro.raw, builder, macro.line)
            elif macro.body.startswith("{") and macro.body.endswith("}"):
                if table := macro_table(builder, macro, module):
                    self.tables.append(table)

    def _single_values(self) -> None:
        for module, found in self.singles.items():
            rows = [
                Row(i, d.name, d.line, [{"r": d.ctype, "v": d.ctype, "t": "text"},
                                        values.cell(d.value)])
                for i, (d, values, _path) in enumerate(found)
            ]  # fmt: skip
            columns = [Column("type", "struct"), Column("value", "struct")]
            self.tables.append(
                Table(
                    f"{module}.single_values", module, "single_values", "struct", "", found[0][2],
                    found[0][0].line, columns, rows, title="Constants that are not in an array",
                )
            )  # fmt: skip

    def _read_csv(self, file: SourceFile) -> None:
        if table := csv_table(file):
            self.tables.append(table)

    def _read_arxml(self) -> None:
        """Only for modules that have no C code: the same values twice would help nobody."""
        known = {t.module for t in self.tables}
        project = f"{self.variant.project}/" if self.variant.project else ""
        for path in self.paths:
            name = PurePosixPath(path).name.lower()
            if not name.endswith(".arxml") or "ecucvalues" not in name:
                continue
            if not (_in(path, self.variant.folder) or path.startswith(project)):
                continue
            words = set(re.split(r"[/_.\-]", path[len(project) :].lower()))
            other = any(set(re.split(r"[/_.\-]", n)) <= words for n in self.other_names if n)
            if module_of(path) in known or (other and not _in(path, self.variant.folder)):
                continue
            found = arxml_tables(self.root / path, path)
            self.tables += [t for t in found if t.module not in known]

    # What other parts ask for

    def number(self, name: str) -> object | None:
        try:
            return self.evaluator.evaluate(name)
        except NotConstant, RecursionError:
            return None

    def numbers(self, prefix: str) -> dict[int, str]:
        """All names of a kind by their number, without the prefix."""
        result = {}
        for macro in self.definitions.macros():
            if macro.name.startswith(prefix):
                value = self.number(macro.name)
                if isinstance(value, int):
                    result.setdefault(value, macro.name.removeprefix(prefix))
        return result

    def _modules(self, tables: Iterable[Table]) -> list[Module]:
        found: dict[str, Module] = {}
        empty: dict[str, bool] = {}
        for file in [*self.own, *self.shared]:
            module = module_of(file.path)
            if not module or not re.search(r"cfg|report|export", file.name, re.I):
                if not module or file in self.shared:
                    continue
            entry = found.setdefault(module, Module(module, *about(module)))
            entry.files.append(file.path)
            head = file.text[:6000]
            for kind, value in _BANNER.findall(head):
                value = value.strip(" */")
                if kind == "Generator__" and (match := _GENERATOR.search(value)):
                    if match[1].lower() == module.lower():
                        entry.generator = match[2]
                elif kind == "Editor_____" and value and (word := value.split()[0]):
                    if word not in entry.editors:
                        entry.editors.append(word)
            empty[module] = empty.get(module, True) and bool(_NOT_CONFIGURED.search(head))
            file.forget()
        with_tables = set()
        for table in tables:
            if table.module != OVERVIEW:
                with_tables.add(table.module)
                found.setdefault(table.module, Module(table.module, *about(table.module)))
        for name, entry in found.items():
            prefix = name.upper()
            digits = [
                self.number(f"{prefix}_SW_{part}_VERSION") for part in ("MAJOR", "MINOR", "PATCH")
            ]
            if digits[0] is not None:
                entry.version = ".".join(str(d) for d in digits if d is not None)
            entry.configured = name in with_tables or not empty.get(name, False)
        return sorted(found.values(), key=lambda m: order(m.name))

    def _macro_list(self) -> list[dict]:
        result = []
        everywhere = [(m, self.evaluator) for m in self.definitions.macros()]
        local = [(m, None) for m in self.local_macros.values()]
        guards = self.definitions.guards
        for macro, evaluator in [*everywhere, *local]:
            module = module_of(macro.file)
            if (
                not module
                or macro.name in guards
                or not (_in(macro.file, self.variant.folder) or "cfg" in macro.file.lower())
            ):
                continue
            entry = {
                "name": macro.name, "module": module, "raw": macro.body[:2000],
                "file": macro.file, "line": macro.line, "kind": _kind(macro),
            }  # fmt: skip
            if macro.params is not None:
                entry["name_shown"] = f"{macro.name}({', '.join(macro.params)})"
            elif macro.body and not macro.is_table:
                try:
                    source = evaluator or self.evaluator
                    entry["value"] = source.evaluate(macro.body, frozenset({macro.name}))
                except NotConstant, RecursionError:
                    pass
                if isinstance(entry.get("value"), int) and abs(entry["value"]) >= 1 << 63:
                    entry["value"] = str(entry["value"])
            if macro.comment:
                entry["comment"] = macro.comment[:300]
            result.append(entry)
        result.sort(key=lambda m: (order(m["module"]), m["file"], m["line"]))
        return result

    def _diagnostics(self) -> list[dict]:
        result = []
        for (code, text), places in self.notes.found.items():
            level, about_it = _EXPLAINED[code]
            result.append({
                "code": code, "level": level, "about": about_it, "text": text,
                "count": sum(places.values()), "places": [p for p, _ in places.most_common(20)],
            })  # fmt: skip
        levels = {"error": 0, "warning": 1, "info": 2}
        result.sort(key=lambda d: (levels[d["level"]], d["code"], -d["count"], d["text"]))
        return result


def _kind(macro: Macro) -> str:
    if macro.params is not None:
        return "function"
    if not macro.body:
        return "empty"
    if macro.is_table:
        return "table"
    if macro.body.strip("() ") in _SWITCHES or re.search(r"(_ON|_OFF)\)?$", macro.body):
        return "switch"
    if re.match(r"\w+Conf_", macro.name):
        return "id"
    return "value"
