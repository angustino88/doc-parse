"""The source of two variants, line by line.

The generators write the date into each file. A change that is only in comments and spaces is told
apart from a change of the code, so that it does not hide what matters.
"""

import hashlib
from bisect import bisect_left
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from app.browse import LONGEST_LINE, about, lines_of
from app.errors import ToolError
from app.output import Result
from app.parsing.source import COMMENT_RE

MOST_LINES = 1500  # in one answer
_SMALL = 250_000  # lines of the one times lines of the other: more takes too long to compare
_LARGE_HUNK = 500

type Line = tuple[str, int | None, int | None, str]  # sign, line in a, line in b, text


def files(one: Result, two: Result) -> dict:
    """The files that are not the same in both variants."""
    a, b = _by_place(one), _by_place(two)
    found, same = [], 0
    for id in sorted({**a, **b}, key=lambda id: (id.partition(":")[2].lower(), id)):
        paths = [r.source / side[id] if id in side else None for r, side in ((one, a), (two, b))]
        if all(paths) and _equal(*paths):
            same += 1
            continue
        found.append({
            "id": id, "name": id.partition(":")[2], "a": a.get(id), "b": b.get(id),
            "report": id.lower().endswith(".csv"),  # not always written again with the code
            "print": _print(*paths),
            "state": "gone" if id not in b else "new" if id not in a else "changed",
            "all": _count(one, a.get(id), two, b.get(id), False),
            "code": _count(one, a.get(id), two, b.get(id), True),
        })  # fmt: skip
    return {"files": found, "same": same}


def file(one: Result, two: Result, id: str, code: bool, context: int, start: int) -> dict:
    """One file in parts: some parts from `start` on, and the number of the next one."""
    a, b = _by_place(one).get(id), _by_place(two).get(id)
    if a is None and b is None:
        raise ToolError("This file is not in the variants.", 404)
    hunks = _hunks(_lines(one, a, two, b, code), context)
    shown, count, at = [], 0, start
    while at < len(hunks) and count < MOST_LINES:
        shown.append(hunks[at])
        count += len(hunks[at])
        at += 1
    changed = [line for hunk in shown for line in hunk if line[0] in "+-"]
    return {
        "a": a, "b": b, "total": len(hunks), "next": at if at < len(hunks) else None,
        "hunks": [[(s, x, y, text[:LONGEST_LINE]) for s, x, y, text in h] for h in shown],
        "about_a": about(one, a, [x for s, x, _, _ in changed if s == "-"]) if a else {},
        "about_b": about(two, b, [y for s, _, y, _ in changed if s == "+"]) if b else {},
    }  # fmt: skip


def _by_place(result: Result) -> dict[str, str]:
    """Files by their place in the variant or the project, whose folders can have other names."""
    variant, found = result.index["variant"], {}
    folders = [
        ("gen", variant.get("overlay")), ("gen", variant["folder"]),
        ("project", variant.get("project")),
    ]  # fmt: skip
    tops = {path.partition("/")[0] for path in result.paths if "/" in path}
    top = tops.pop() if len(tops) == 1 and all("/" in p for p in result.paths) else ""
    for path in result.paths:
        for kind, folder in (*folders, ("top", top)):
            if folder and path.startswith(f"{folder}/"):
                found.setdefault(f"{kind}:{path[len(folder) + 1 :]}", path)
                break
        else:
            found[f"top:{path}"] = path
    return found


def _equal(a: Path, b: Path) -> bool:
    return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()


def _print(*paths: Path | None) -> str:
    """Another one as soon as one of the two files changes."""
    sums = [hashlib.sha256(p.read_bytes()).hexdigest() if p else "-" for p in paths]
    return hashlib.sha256(" ".join(sums).encode()).hexdigest()[:16]


def _count(one: Result, a: str | None, two: Result, b: str | None, code: bool) -> dict:
    signs = Counter(line[0] for line in _lines(one, a, two, b, code))
    return {"added": signs["+"], "removed": signs["-"]}


def _lines(one: Result, a: str | None, two: Result, b: str | None, code: bool) -> list[Line]:
    sides = [(str(r.source), p, _changed(r.source, p)) for r, p in ((one, a), (two, b))]
    return _compared(*sides, code)


def _changed(root: Path, path: str | None) -> int:
    return (root / path).stat().st_mtime_ns if path else 0


@lru_cache(maxsize=8)  # a long file takes some MB
def _compared(one: tuple, two: tuple, code: bool) -> list[Line]:
    texts = [lines_of(Path(root), path) if path else [] for root, path, _ in (one, two)]
    keys = [_meaning(t, path or "") if code else t for t, (_, path, _) in zip(texts, (one, two))]
    a, b = texts
    found: list[Line] = []
    i = j = 0
    for at_a, at_b, length in [*matches(*keys), (len(a), len(b), 0)]:
        # Without comments, a line that has nothing else is no change
        found += [("-" if keys[0][x] or not code else " ", x + 1, None, a[x])
                  for x in range(i, at_a)]  # fmt: skip
        found += [("+" if keys[1][y] or not code else " ", None, y + 1, b[y])
                  for y in range(j, at_b)]  # fmt: skip
        found += [(" ", at_a + n + 1, at_b + n + 1, b[at_b + n]) for n in range(length)]
        i, j = at_a + length, at_b + length
    return found


def _meaning(lines: list[str], path: str) -> list[str]:
    """The lines without the spaces that mean nothing, and without comments if it is C."""
    if path.lower().endswith((".c", ".h")):
        text = COMMENT_RE.sub(
            lambda m: m[0] if m["literal"] is not None else "\n" * m[0].count("\n"),
            "\n".join(lines),
        )
        lines = text.split("\n")
    # In a text, each space counts
    return [line.strip() if '"' in line else " ".join(line.split()) for line in lines]


def matches(a: list[str], b: list[str]) -> list[tuple[int, int, int]]:
    """Equal parts: start in a, start in b, length.

    Lines that are there once in both are found first. Between them only short parts are left, so
    this is fast for the long files of a generator too, where most lines are there once.
    """
    found: list[tuple[int, int, int]] = []
    todo = [(0, len(a), 0, len(b))]
    while todo:
        a1, a2, b1, b2 = todo.pop()
        head = 0
        while a1 + head < a2 and b1 + head < b2 and a[a1 + head] == b[b1 + head]:
            head += 1
        if head:
            found.append((a1, b1, head))
            a1, b1 = a1 + head, b1 + head
        tail = 0
        while a1 < a2 - tail and b1 < b2 - tail and a[a2 - tail - 1] == b[b2 - tail - 1]:
            tail += 1
        if tail:
            a2, b2 = a2 - tail, b2 - tail
            found.append((a2, b2, tail))
        if a1 == a2 or b1 == b2:
            continue
        if (a2 - a1) * (b2 - b1) <= _SMALL:
            blocks = SequenceMatcher(None, a[a1:a2], b[b1:b2], autojunk=False)
            found += [(a1 + m.a, b1 + m.b, m.size) for m in blocks.get_matching_blocks() if m.size]
            continue
        anchors = _anchors(a, a1, a2, b, b1, b2)
        if not anchors:
            continue  # nothing in common that is worth the time
        for x, y in anchors:
            todo.append((a1, x, b1, y))
            found.append((x, y, 1))
            a1, b1 = x + 1, y + 1
        todo.append((a1, a2, b1, b2))
    return sorted(found)


def _anchors(a, a1, a2, b, b1, b2) -> list[tuple[int, int]]:
    """Lines that are there once in both, as many as there are in the same order."""
    counts = Counter(a[a1:a2]), Counter(b[b1:b2])
    place = {b[y]: y for y in range(b1, b2) if counts[1][b[y]] == 1}
    pairs = [(x, place[a[x]]) for x in range(a1, a2) if counts[0][a[x]] == 1 and a[x] in place]
    ends: list[int] = []  # of the longest rising sequence: its last line in b, for each length
    last: list[int] = []
    before: list[int] = []
    for i, (_, y) in enumerate(pairs):
        at = bisect_left(ends, y)
        before.append(last[at - 1] if at else -1)
        ends[at : at + 1], last[at : at + 1] = [y], [i]
    found, i = [], last[-1] if last else -1
    while i >= 0:
        found.append(pairs[i])
        i = before[i]
    return found[::-1]


def _hunks(lines: list[Line], context: int) -> list[list[Line]]:
    """The changes with some lines around them. A long one is cut into parts."""
    found: list[list[Line]] = []
    end = 0
    for i, line in enumerate(lines):
        if line[0] == " ":
            continue
        first, after = max(i - context, 0), min(i + context + 1, len(lines))
        if found and first <= end:
            found[-1] += lines[end:after]
        else:
            found.append(lines[first:after])
        end = max(end, after)
    return [h[i : i + _LARGE_HUNK] for h in found for i in range(0, len(h), _LARGE_HUNK)]
