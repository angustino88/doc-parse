"""Documents made from what was read: Excel, Word and JSON.

All three take the same choice of modules. "Overview" stands for the tables across modules.
"""

from dataclasses import dataclass, field

from app.output import Result


@dataclass(slots=True)
class Selection:
    project: dict
    result: Result
    modules: set[str] = field(default_factory=set)  # empty: all

    def has(self, module: str) -> bool:
        return not self.modules or module in self.modules

    @property
    def tables(self) -> list[dict]:
        return [t for t in self.result.index["tables"] if self.has(t["module"])]

    @property
    def module_list(self) -> list[dict]:
        return [m for m in self.result.index["modules"] if self.has(m["name"])]

    @property
    def variant(self) -> str:
        return self.result.index["variant"]["name"]

    @property
    def loaded(self) -> str:
        return self.project.get("refreshed") or self.project["created"]

    def facts(self) -> list[tuple[str, str]]:
        """What the documents were made from."""
        source, summary = self.project["source"], self.result.index["summary"]
        facts = [("Project", self.project["name"]), ("Variant", self.variant)]
        if source["kind"] == "github":
            facts += [("Repository", source["address"]), ("Branch or tag", source.get("ref", ""))]
            facts += [("Commit", source.get("commit", ""))]
        checks = summary["checks"]
        facts += [
            ("Folder", self.result.index["variant"]["folder"]),
            ("Loaded", self.loaded.replace("T", " ").replace("+00:00", " UTC")),
            ("Files read", str(summary["files"])),
            ("Checks", f"{checks['ok']} passed, {checks['failed']} failed, "
                       f"{checks['skipped']} not possible"),
        ]  # fmt: skip
        return [(name, value) for name, value in facts if value]


def shown(cell: dict | None) -> str:
    """A value for a person: its name if it has one, else the number."""
    if cell is None:
        return ""
    value, kind = cell.get("v"), cell["t"]
    if kind == "text":
        return cell["r"] if value is None or "to" in cell else str(value)
    if kind in ("symbol", "null", "address", "call", "unknown", "list"):
        return cell["r"]
    if kind == "expression" and value is not None:
        return str(value)
    return cell["r"].rstrip("uUlL") if kind == "int" else cell["r"]
