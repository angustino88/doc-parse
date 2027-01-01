"""Takes files from outside: only useful ones, only inside of the folder, and not too many."""

import re
import shutil
import tarfile
import zipfile
import zlib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO

from app.config import get_settings
from app.errors import ToolError
from app.parsing.scan import is_needed, is_useful

ARCHIVES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")
_BLOCK = 1 << 20


def is_archive(name: str) -> bool:
    return name.lower().endswith(ARCHIVES)


def safe_path(name: str) -> str | None:
    """A relative path without tricks, or None."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"[A-Za-z]:", name) or re.search(r"[\x00-\x1f]", name):
        return None
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if not parts or ".." in parts or any(len(part.encode()) > 255 for part in parts):
        return None
    return "/".join(parts)


class Store:
    """Writes files below one folder and counts them.

    With `below`, only those that the configurations below these folders of the source need.
    """

    def __init__(self, root: Path, files: int = 0, size: int = 0, below: Sequence[str] = ()):
        self.root, self.files, self.size, self.below = root, files, size, below

    def takes(self, name: str) -> bool:
        path = safe_path(name)
        return bool(path) and is_useful(path) and is_needed(path, self.below)

    def check_count(self, files: int) -> None:
        if files > (most := get_settings().max_files):
            raise ToolError(f"There are more than {most:,} files.", 413)

    def add(self, name: str, source: IO[bytes]) -> bool:
        """False: the file is of no use, and was left out."""
        if not self.takes(name):
            return False
        path = safe_path(name)
        settings = get_settings()
        self.files += 1
        self.check_count(self.files)
        target = self.root / path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with target.open("wb") as out:
                while block := source.read(_BLOCK):
                    written += len(block)
                    self.size += len(block)
                    # Counted while unpacking: what an archive says about its sizes can be wrong
                    if written > settings.max_file_bytes:
                        raise ToolError(f"{path} is too large.", 413)
                    if self.size > settings.max_unpacked_bytes:
                        raise ToolError("The files are too large together.", 413)
                    out.write(block)
        except FileExistsError, NotADirectoryError, IsADirectoryError:
            raise ToolError(f"{path} is a file and also a folder.") from None
        return True


def unpack(
    archive: Path,
    name: str,
    store: Store,
    progress: Callable[[float], None] = lambda _part: None,
) -> None:
    try:
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(archive) as opened:
                infos = opened.infolist()
                for index, info in enumerate(infos):
                    if index % 200 == 0:
                        progress(index / len(infos))
                    if info.is_dir() or not is_useful(info.filename.replace("\\", "/")):
                        continue
                    if info.flag_bits & 1:
                        raise ToolError(f"{name} needs a password. Upload it without one.")
                    with opened.open(info) as source:
                        store.add(info.filename, source)
        else:
            with tarfile.open(archive) as opened:
                for member in opened:  # only plain files: no links, no devices
                    if member.isfile() and (source := opened.extractfile(member)):
                        with source:
                            store.add(member.name, source)
    except NotImplementedError:
        raise ToolError(
            f"{name} is packed in a way that cannot be read here. Pack it as a normal ZIP file."
        ) from None
    except (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        raise ToolError(f"{name} cannot be unpacked. It may be damaged ({exc}).") from None


def clear(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
