"""The same reader without the page, for scripts and for a build server.

    python -m app.cli check code/                      are the generated files consistent?
    python -m app.cli export code/ --out beta.xlsx     Excel, Word or JSON of one variant
    python -m app.cli compare old.zip new/ --out changes.xlsx

It ends with 0 if all is well, with 1 if a check failed or something changed (only if asked with
--fail-on-change), and with 2 if it could not do its work.
"""

import argparse
import os
import re
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

from xlsxwriter.exceptions import FileCreateError

from app.errors import ToolError
from app.export import Selection, changes, excel, json_file, word
from app.intake import Store, is_archive, unpack
from app.output import Result, save
from app.parsing.configuration import Reader
from app.parsing.scan import SKIPPED_FOLDERS, Variant, is_useful
from app.projects import variants_in

EXPORTS = {".xlsx": excel.write, ".docx": word.write, ".json": json_file.write}
REPORTS = {".xlsx": changes.write_excel, ".docx": changes.write_word}
_WORDS = {"ok": "passed", "failed": "FAILED", "skipped": "not possible"}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # not allowed in XML


@dataclass
class Code:
    """A folder or an archive with one or more variants. A folder is only read, never changed."""

    given: Path
    work: Path
    below: str = ""
    root: Path = field(init=False)
    paths: list[str] = field(init=False)
    variants: list[Variant] = field(init=False)

    def __post_init__(self):
        if self.given.is_dir():
            self.root = self.given.resolve()
        elif self.given.is_file() and is_archive(self.given.name):
            self.root = self.work / "source"
            self.root.mkdir(parents=True)
            unpack(self.given, self.given.name, Store(self.root))
        else:
            raise ToolError(f"{self.given} is no folder and no archive.")
        self.paths = sorted(_useful_files(self.root))
        self.variants = variants_in(self.paths, [self.below] if self.below else [])

    def variant(self, name: str | None) -> Variant:
        """The one with this name. Without a name, there must be only one."""
        plain = [v for v in self.variants if not v.overlay]
        if name is None and len(plain) == 1:
            return plain[0]
        for variant in self.variants:
            if name is not None and name.lower() in (variant.id, variant.name.lower()):
                return variant
        known = ", ".join(v.name for v in self.variants)
        text = f"There is no variant “{name}” in" if name else "Choose a variant of"
        raise ToolError(f"{text} {self.given}. It has: {known}.")

    def read(self, variant: Variant) -> Selection:
        folder = self.work / "results" / variant.id
        found = Reader(self.root, self.paths, variant, self.variants).read()
        save(found, self.root, folder)
        label = self.given.resolve().name
        now = datetime.now(UTC).isoformat(timespec="seconds")
        project = {"name": label, "created": now, "source": {"kind": "files", "label": label}}
        return Selection(project, Result(folder, self.root))


def _useful_files(root: Path) -> Iterator[str]:
    for folder, folders, names in os.walk(root):
        folders[:] = [f for f in folders if f.lower() not in SKIPPED_FOLDERS]
        for name in names:
            path = Path(folder, name)
            inside = path.relative_to(root).as_posix()
            if is_useful(inside) and not path.is_symlink():
                yield inside


def _writer(out: Path, writers: dict):
    if out.suffix.lower() not in writers:
        raise ToolError(f"{out.name} has to end with {' or '.join(writers)}.")
    if not out.absolute().parent.is_dir():  # before the work, which can take minutes
        raise ToolError(f"There is no folder {out.parent}.")
    return writers[out.suffix.lower()]


def check(options: argparse.Namespace, work: Path) -> int:
    code = Code(options.path, work, options.below)
    if options.variant:
        chosen = [code.variant(name) for name in options.variant]
    else:
        chosen = [v for v in code.variants if not v.overlay]
    failed, suites = 0, ElementTree.Element("testsuites", name="Doc Parse")
    for variant in chosen:
        index = code.read(variant).result.index
        counts = index["summary"]["checks"]
        failed += counts["failed"]
        print(f"{variant.name}: {', '.join(f'{counts[s]} {w}' for s, w in _WORDS.items())}")
        for found in index["checks"]:
            if found["state"] == "failed":
                print(f"  {found['title']}: {found['detail']}")
                for example in found["examples"][: options.examples]:
                    print(f"    {example}")
        suites.append(_suite(variant, index["checks"], counts))
    if options.junit:
        options.junit.write_bytes(ElementTree.tostring(suites, "utf-8", xml_declaration=True))
    return 1 if failed else 0


def _suite(variant: Variant, checks: list[dict], counts: dict[str, int]) -> ElementTree.Element:
    """The form that GitLab, Jenkins and others show as the results of tests."""
    suite = ElementTree.Element(
        "testsuite", name=_CONTROL.sub("", variant.name), tests=str(len(checks)),
        failures=str(counts["failed"]), skipped=str(counts["skipped"]), errors="0",
    )  # fmt: skip
    for found in checks:
        case = ElementTree.SubElement(
            suite, "testcase", classname=suite.get("name"), name=found["title"]
        )
        if found["state"] == "failed":
            failure = ElementTree.SubElement(case, "failure", message=found["detail"])
            failure.text = _CONTROL.sub("", "\n".join(found["examples"]))
        elif found["state"] == "skipped":
            ElementTree.SubElement(case, "skipped", message=found["detail"])
    return suite


def export(options: argparse.Namespace, work: Path) -> int:
    write = _writer(options.out, EXPORTS)
    code = Code(options.path, work, options.below)
    chosen = code.read(code.variant(options.variant))
    modules = {t["module"] for t in chosen.result.index["tables"]}
    modules |= {m["name"] for m in chosen.result.index["modules"]}
    if unknown := set(options.module or ()) - modules:
        raise ToolError(f"Not in this variant: {', '.join(sorted(unknown))}.")
    chosen.modules = set(options.module or ())
    write(chosen, options.out)
    print(f"{chosen.variant}: {options.out}")
    return 0


def compare(options: argparse.Namespace, work: Path) -> int:
    write = _writer(options.out, REPORTS) if options.out else None
    old = Code(options.old, work / "old", options.below)
    new = Code(options.new, work / "new", options.below)
    first = old.variant(options.variant)
    # If the new code has only one variant, it can have another name
    there = any(v.name.lower() == first.name.lower() for v in new.variants)
    alone = sum(not v.overlay for v in new.variants) == 1
    second = new.variant(options.to or (first.name if there or not alone else None))
    found = changes.Changes(old.read(first), new.read(second))
    print(f"From {options.old} ({first.name}) to {options.new} ({second.name})")
    for kind in found.summary["objects"]:
        counts = [f"{kind[state]} {state}" for state in changes.WORDS if kind[state]]
        print(f"  {kind['title']}: {', '.join(counts) or 'no change'}")
    print(f"  Settings: {len(found.summary['macros'])} with another value")
    print(f"  Files: {len(found.files['files'])} differ, {found.files['same']} are the same")
    if write:
        write(found, options.out)
        print(f"Report: {options.out}")
    return 1 if options.fail_on_change and not found.is_empty else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="Reads generated AUTOSAR BSW configuration."
    )
    commands = parser.add_subparsers(required=True, metavar="check, export or compare")

    def command(run, text: str) -> argparse.ArgumentParser:
        found = commands.add_parser(run.__name__, help=text, description=text)
        found.set_defaults(run=run)
        found.add_argument("--below", default="", help="only look below this folder")
        return found

    one = command(check, "Tests whether the files fit together. Ends with 1 if a check failed.")
    one.add_argument("path", type=Path, help="a folder or an archive")
    one.add_argument("--variant", action="append", help="only this one, can be there several times")
    one.add_argument("--junit", type=Path, help="write the results to this XML file too")
    one.add_argument("--examples", type=int, default=5, help="shown for each check (5)")

    two = command(export, "Writes one variant as Excel, Word or JSON.")
    two.add_argument("path", type=Path, help="a folder or an archive")
    two.add_argument("--out", type=Path, required=True, help="a file .xlsx, .docx or .json")
    two.add_argument("--variant", help="needed if there are several")
    two.add_argument("--module", action="append", help="only this one, can be there several times")

    three = command(compare, "Shows what is different, and writes it as Excel or Word.")
    three.add_argument("old", type=Path, help="a folder or an archive")
    three.add_argument("new", type=Path, help="a folder or an archive")
    three.add_argument("--out", type=Path, help="a file .xlsx or .docx")
    three.add_argument("--variant", help="needed if there are several")
    three.add_argument("--to", help="the variant of the new code, if it has another name")
    three.add_argument("--fail-on-change", action="store_true", help="end with 1 if they differ")
    return parser


def main(arguments: list[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    with tempfile.TemporaryDirectory(prefix="docparse-") as work:
        try:
            return options.run(options, Path(work))
        except (ToolError, OSError, FileCreateError) as error:
            print(error, file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main())
