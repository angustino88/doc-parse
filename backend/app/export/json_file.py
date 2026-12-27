"""Everything as data for other programs."""

from collections import Counter
from pathlib import Path

import orjson

from app.export import Selection


def _value(cell: dict | None) -> dict | None:
    if cell is None:
        return None
    result = {"raw": cell["r"], "value": cell.get("v"), "type": cell["t"]}
    if "s" in cell:
        result["symbols"] = cell["s"]
    if "to" in cell:
        result["target"] = {"table": cell["to"][0], "row": cell["to"][1]}
    if "links" in cell:
        result["targets"] = [{"name": n, "table": t, "row": r} for n, t, r in cell["links"]]
    return result


def write(selection: Selection, target: Path) -> None:
    result = selection.result
    index = result.index
    banners = {
        m["name"]: {"generator": m["generator"], "editors": m["editors"], "version": m["version"]}
        for m in selection.module_list
    }
    links: Counter[tuple[str, str]] = Counter()
    with target.open("wb") as out:
        meta = {
            "format": 1, "project": selection.project["name"], "variant": selection.variant,
            "loaded": selection.project["created"], "source": selection.project["source"],
            "source_files": index["source_files"], "versions": banners,
        }  # fmt: skip
        out.write(b'{"meta":' + orjson.dumps(meta) + b',"modules":{')
        by_module: dict[str, list[dict]] = {}
        for table in selection.tables:
            by_module.setdefault(table["module"], []).append(table)
        macros: dict[str, dict] = {}
        for macro in result.macros:
            if selection.has(macro["module"]):
                entry = {k: macro.get(k) for k in ("raw", "value", "kind", "file", "line")}
                # The same name in two files, such as in a .c file for itself: the header counts
                macros.setdefault(macro["module"], {}).setdefault(macro["name"], entry)
        names = [m["name"] for m in selection.module_list]
        if "Overview" in by_module:
            names.insert(0, "Overview")
        for number, name in enumerate(names):
            out.write(b"," * bool(number) + orjson.dumps(name) + b':{"defines":')
            out.write(orjson.dumps(macros.get(name, {})) + b',"tables":[')
            # One table after the other, so that not all of them are in the memory
            for place, table in enumerate(by_module.get(name, ())):
                columns = [c["name"] for c in table["columns"]]
                rows = []
                for position, row in enumerate(result.rows_once(table["id"])):
                    fields = dict(zip(columns, map(_value, row["c"]), strict=False))
                    for value in fields.values():
                        if value and "target" in value:
                            links[table["id"], value["target"]["table"]] += 1
                    entry = {
                        "position": position, "id": row["i"], "name": row["n"] or None,
                        "line": row["l"] or None, "fields": fields,
                    }  # fmt: skip
                    for key, long in (("m", "second_name"), ("k", "kind"), ("a", "array")):
                        if key in row:
                            entry[long] = row[key]
                    if "o" in row:  # an object: which file says which of its columns
                        entry["sources"] = [
                            {"group": i, "table": o[0], "row": o[1], "file": o[2], "line": o[3]}
                            for i, o in enumerate(row["o"]) if o
                        ]  # fmt: skip
                    rows.append(entry)
                head = {k: table[k] for k in ("id", "symbol", "kind", "type", "file", "line")}
                head |= {"columns": table["columns"], "groups": table["groups"], "rows": rows}
                out.write(b"," * bool(place) + orjson.dumps(head))
            out.write(b"]}")
        connections = [{"from": a, "to": b, "count": n} for (a, b), n in links.items()]
        end = {
            "links": connections, "checks": index["checks"], "diagnostics": result.diagnostics,
        }  # fmt: skip
        out.write(b"}," + orjson.dumps(end)[1:])
