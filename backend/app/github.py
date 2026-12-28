"""Loads the source code of a repository from GitHub, GitHub Enterprise or Bitbucket Cloud."""

import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from app import tls
from app.config import get_settings
from app.errors import ToolError
from app.git import Git, GitError, explain
from app.intake import Store

_NAME = re.compile(r"[A-Za-z0-9._-]+$")
_BITBUCKET = "bitbucket.org"


@dataclass(frozen=True)
class Repository:
    host: str
    owner: str
    name: str
    rest: str = ""  # after /tree/: a branch and maybe a folder, both can have slashes

    @property
    def in_bitbucket(self) -> bool:
        return self.host == _BITBUCKET

    @property
    def service(self) -> str:
        return "Bitbucket" if self.in_bitbucket else "GitHub"

    @property
    def user(self) -> str:
        """The name that git has to send with a token, the same for each kind of token."""
        return "x-token-auth" if self.in_bitbucket else "x-access-token"

    @property
    def address(self) -> str:
        """What `repository` reads as the same again."""
        tree = "src" if self.in_bitbucket else "tree"
        rest = f"/{tree}/{self.rest}" if self.rest else ""
        return f"https://{self.host}/{self.owner}/{self.name}{rest}"

    @property
    def api(self) -> str:
        if self.in_bitbucket:
            return f"https://api.bitbucket.org/2.0/repositories/{self.owner}/{self.name}"
        base = "https://api.github.com" if self.host == "github.com" else (
            f"https://{self.host}/api/v3"
        )  # fmt: skip
        return f"{base}/repos/{self.owner}/{self.name}"


def repository(address: str) -> Repository:
    """From https://github.com/owner/name, with /tree/branch/folder behind it or not. In Bitbucket,
    this is /src/branch/folder."""
    text = address.strip().removeprefix("git clone ").strip()  # as Bitbucket copies it
    if match := re.match(r"git@([^:/]+):(.+)$", text):
        text = f"https://{match[1]}/{match[2]}"
    if "://" not in text:
        text = f"https://{text}" if "." in text.split("/")[0] else f"https://github.com/{text}"
    parts = urlsplit(text)
    host = (parts.hostname or "").removeprefix("www.").lower()
    if host not in [h.lower() for h in get_settings().github_hosts]:
        allowed = ", ".join(get_settings().github_hosts)
        raise ToolError(f"Only repositories on {allowed} can be read.")
    path = [unquote(p) for p in parts.path.split("/") if p]
    if len(path) < 2:
        raise ToolError(
            "The address needs an owner and a repository: https://github.com/owner/name"
        )
    owner, name = path[0], path[1].removesuffix(".git")
    if not _NAME.match(owner) or not _NAME.match(name) or name in (".", ".."):
        raise ToolError("This is not the address of a repository.")
    found = Repository(host, owner, name)
    pages = ("src", "branch", "commits") if found.in_bitbucket else ("tree", "blob", "commit")
    if len(path) <= 3 or path[2] not in pages:
        return found
    rest = path[3:]
    if found.in_bitbucket and (branch := parse_qs(parts.query).get("at")):
        rest[0] = branch[0]  # /src/<commit>/folder?at=feature/x is how it shows a branch
    return replace(found, rest="/".join(rest))


def chosen(address: str, ref: str, folder: str) -> tuple[Repository, str, str]:
    """What the three fields of the page mean together: the address can have a branch and a folder,
    and the folder can be a link that was copied from the browser."""
    found, ref, folder = repository(address), ref.strip(), folder.strip()
    if "://" in folder:
        link = repository(folder)
        if replace(link, rest="") != replace(found, rest=""):
            raise ToolError("The folder is a link to another repository than the address.")
        found, folder = link, ""
    folder = folder.strip("/")
    if ref and found.rest and not _starts_with(found.rest, ref):
        # Only the server knows where the branch in the address ends. Without its folder, everything
        # would be loaded, and nobody would know why.
        if "/" in found.rest and not folder:
            raise ToolError(
                f"The link is not to “{ref}”. Leave the branch empty to use the one in the link."
            )
        found = replace(found, rest="")
    return found, ref, folder


def _starts_with(rest: str, ref: str) -> bool:
    return rest == ref or rest.startswith(f"{ref}/")


def client(token: str) -> httpx.Client:
    headers = {"Accept": "application/json", "User-Agent": "doc-parse"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(headers=headers, timeout=60, verify=tls.context(), follow_redirects=False)


def _short(source: Repository, commit: str, token: str) -> str | None:
    """The whole number of a commit. Only the API knows it, git takes no short ones."""
    try:
        with client(token) as http:
            page = "commit" if source.in_bitbucket else "commits"
            answer = http.get(f"{source.api}/{page}/{commit}")
    except httpx.HTTPError as exc:
        raise ToolError(f"{source.host} cannot be reached: {exc}") from None
    if source.in_bitbucket and answer.status_code in (401, 403):
        raise ToolError("Bitbucket does not show this commit. Use the whole commit ID.")
    if answer.status_code in (403, 429):
        raise ToolError(
            f"{source.service} refused this: too many requests. Use the whole commit ID."
        )
    if answer.status_code != 200:
        return None
    return answer.json()["hash" if source.in_bitbucket else "sha"]


def resolve(
    refs: dict[str, str], source: Repository, ref: str, short: Callable[[str], str | None]
) -> tuple[str, str, str]:
    """Branch, commit, and the folder from the address."""
    if not refs:
        raise ToolError("This repository is empty.")
    if ref:
        rest = source.rest[len(ref) :].strip("/") if _starts_with(source.rest, ref) else ""
        tries = [(ref, rest)]
    elif source.rest:
        # In /tree/feature/x/gen, only the names of the branches say where this one ends
        parts = source.rest.split("/")
        tries = [("/".join(parts[:i]), "/".join(parts[i:])) for i in range(1, len(parts) + 1)]
    else:
        tries = [("HEAD", "")]
    for name, folder in tries:
        for full in (f"refs/heads/{name}", f"refs/tags/{name}", name):
            if full in refs:
                return name, refs[full], folder
    name, folder = tries[0]
    if re.fullmatch(r"[0-9a-f]{40}", name):
        return name, name, folder
    if re.fullmatch(r"[0-9a-f]{7,39}", name) and (commit := short(name)):
        return name, commit, folder
    raise ToolError(f"There is no branch, tag or commit “{ref or source.rest or name}”.")


def load(
    source: Repository, ref: str, folder: str, token: str,
    work: Path, target: Path, progress: Callable[[int], None],
) -> tuple[Store, str, str, str]:  # fmt: skip
    """Writes the files that are needed to `target`, and says which branch, commit and folder it is.

    Only these files are loaded, so it does not matter how large the rest of the repository is.
    """
    shutil.rmtree(work, ignore_errors=True)  # from before the server was started again
    work.mkdir()
    try:
        address = f"https://{source.host}/{source.owner}/{source.name}.git"
        git = Git(address, token, work, progress, source.user)
        name, commit, below = resolve(
            git.refs(), source, ref, lambda number: _short(source, number, token)
        )
        store = Store(target, below=folder or below)
        files = [(path, number) for path, number in git.files(commit) if store.takes(path)]
        store.check_count(len(files))
        git.load(number for _, number in files)
        for (path, _), content in zip(files, git.read([number for _, number in files])):
            store.add(path, content)
        return store, name, commit, store.below
    except GitError as error:
        raise explain(str(error), source.host, token) from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
