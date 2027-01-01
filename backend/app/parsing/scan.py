"""Which files are useful, and which configurations are in them."""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import PurePosixPath

EXTENSIONS = {".c", ".h", ".csv", ".txt", ".arxml"}
# Version control, build results and dependencies are never uploaded or unpacked.
SKIPPED_FOLDERS = {".git", ".svn", ".github", "node_modules", "__pycache__", "__macosx"}
_GENERATED = re.compile(r"_(pb|pc|l)?cfg(_\w+)?\.[ch]$", re.I)


def is_useful(path: str) -> bool:
    """The same rule is in frontend/src/files.ts, which does not upload the rest."""
    pure = PurePosixPath(path)
    return pure.suffix.lower() in EXTENSIONS and not any(
        part.lower() in SKIPPED_FOLDERS for part in pure.parts[:-1]
    )


def is_needed(path: str, below: Sequence[str]) -> bool:
    """Whether a file is of use when only the configurations below some folders are read.

    Next to the folders themselves, these are the headers that the generated files include: "inc"
    and "cfg" next to "gen", and those of the static code. Other variants are not, and no other
    files.
    """
    folder, _, name = path.rpartition("/")
    if not below or (name.lower().endswith(".h") and _gen(folder)[0] is None):
        return True
    return any(_belongs(path, folder, chosen.strip("/")) for chosen in below)


def _belongs(path: str, folder: str, chosen: str) -> bool:
    variant, project = _gen(chosen)
    if _within(folder, variant or chosen):
        return True
    around = f"{project}/" if project else ""
    return project is not None and path.startswith((f"{around}inc/", f"{around}cfg/"))


@lru_cache(10_000)
def _gen(folder: str) -> tuple[str | None, str | None]:
    """The variant that a folder is in, and the folder around "gen". None: there is none."""
    parts = folder.split("/")
    for index, part in enumerate(parts):
        if part.lower() == "gen":
            inside = index + 1 < len(parts)
            return "/".join(parts[: index + 2]) if inside else None, "/".join(parts[:index])
    return None, None


@dataclass(slots=True)
class Variant:
    id: str
    name: str
    folder: str  # with the generated files
    project: str  # the folder around "gen", with "inc" and "cfg"
    overlay: str | None = None  # a folder whose files replace those with the same names
    files: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def find_variants(paths: Iterable[str], below: Sequence[str] = ()) -> list[Variant]:
    """Each folder in "gen" is one. Without "gen", it is each outermost folder with generated files.

    A folder inside a variant that has files with the same names, such as one for another board, is
    a variant of its own: the files of the outer one, with some of them replaced.

    With `below`, only those in these folders.
    """
    below = [folder.strip("/") for folder in below] or [""]
    in_folder: dict[str, set[str]] = defaultdict(set)
    for path in paths:
        pure = PurePosixPath(path)
        folder = "" if str(pure.parent) == "." else str(pure.parent)
        if pure.suffix.lower() in (".c", ".h") and any(_within(folder, chosen) for chosen in below):
            in_folder[folder].add(pure.name.lower())

    roots: dict[str, str] = {}  # folder: project
    for folder in in_folder:
        variant, project = _gen(folder)
        if variant is not None:
            roots[variant] = project
    for chosen in below:
        if any(_within(folder, chosen) or _within(chosen, folder) for folder in roots):
            continue
        generated = {
            f for f, names in in_folder.items()
            if _within(f, chosen) and any(map(_GENERATED.search, names))
        }  # fmt: skip
        for folder in generated:
            # "gen" itself was uploaded without folders in it, or only one variant
            if not any(folder != other and _within(folder, other) for other in generated):
                parent = folder.rpartition("/")[0]
                gen = folder.rpartition("/")[2].lower() == "gen"
                roots[folder] = parent if gen or not folder else ""

    short = defaultdict(int)
    for folder in roots:
        short[folder.rpartition("/")[2]] += 1
    variants, used = [], set()
    for folder in sorted(roots):
        own = folder.rpartition("/")[2]
        # The same name in two projects needs the name of the project too
        name = own if short[own] == 1 else folder.replace("/gen/", "/")
        name = name or "Configuration"
        inner = {f: n for f, n in in_folder.items() if _within(f, folder)}
        outer = in_folder.get(folder, set())
        overlays = [f for f, n in sorted(inner.items()) if f != folder and len(n & outer) > 0]
        plain = sum(len(n) for f, n in inner.items() if f not in overlays)
        if not plain:
            continue
        variants.append(Variant(_id(name, used), name, folder, roots[folder], None, plain))
        for overlay in overlays:
            title = f"{name} + {overlay.removeprefix(folder).strip('/')}"
            count = plain + len(inner[overlay] - outer)
            variants.append(Variant(_id(title, used), title, folder, roots[folder], overlay, count))
    return variants


def _within(folder: str, outer: str) -> bool:
    return not outer or folder == outer or folder.startswith(outer + "/")


def _id(name: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:60] or "variant"
    found, count = base, 1
    while found in used:
        count += 1
        found = f"{base}-{count}"
    used.add(found)
    return found
