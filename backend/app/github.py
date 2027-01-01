"""Loads the source code of a repository from GitHub, GitHub Enterprise, Bitbucket Cloud or Data
Center.

A repository often has the configurations of many control units. So `look` first says which ones are
in it, and `load` then takes the chosen ones, from the same commit. Nothing is kept in between.
"""

import posixpath
import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from app import tls
from app.config import get_settings
from app.errors import ToolError
from app.git import Git, GitError, NoAccess, Refs, Tree, explain
from app.intake import Store, safe_path
from app.parsing.scan import find_variants, is_useful

AT_ONCE = 3  # repositories that people look into at the same time
LONGEST = 240  # seconds to look into one. Nginx waits for 300
MOST_MODULES = 100  # submodules, also those inside of others
MODULES_AT_ONCE = 6

_NAME = re.compile(r"[A-Za-z0-9._-]+")
_GITHUB, _BITBUCKET = "github.com", "bitbucket.org"
_PAGES = ("tree", "blob", "commit")  # of GitHub, before a branch
_turns = threading.BoundedSemaphore(AT_ONCE)


@dataclass(frozen=True)
class Tokens:
    """Only in the memory, and never written to the disk."""

    main: str = field(default="", repr=False)
    # For submodules that it cannot read: the address of one, and the token
    others: tuple[tuple[str, str], ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class Repository:
    host: str  # with a port, if it is another one than usual
    owner: str
    name: str
    rest: str = ""  # after /tree/: a branch and maybe a folder, both can have slashes
    # Before the owner, only in Bitbucket Data Center: "scm", or "bitbucket/scm" when it does not
    # have the server for itself
    base: str = ""

    @property
    def in_cloud(self) -> bool:
        """Bitbucket Cloud"""
        return self.host == _BITBUCKET

    @property
    def service(self) -> str:
        return "Bitbucket" if self.in_cloud or self.base else "GitHub"

    @property
    def user(self) -> str:
        """The name that git has to send with a token, the same for each kind of token. Bitbucket
        Data Center needs one that depends on the kind, or none as here."""
        if self.base:
            return ""
        return "x-token-auth" if self.in_cloud else "x-access-token"

    @property
    def path(self) -> str:
        return "/".join(filter(None, (self.base, self.owner, self.name)))

    @property
    def address(self) -> str:
        """What `repository` reads as the same again, but for the branch and the folder."""
        return f"https://{self.host}/{self.path}"

    @property
    def api(self) -> str:
        """Not of Bitbucket Data Center"""
        if self.in_cloud:
            return f"https://api.bitbucket.org/2.0/repositories/{self.path}"
        base = "https://api.github.com" if self.host == _GITHUB else f"https://{self.host}/api/v3"
        return f"{base}/repos/{self.path}"


@dataclass
class Module:
    """A folder that is a repository of its own (submodule)."""

    path: str
    commit: str
    source: Repository | None = None
    why: str = ""  # it cannot be read
    needs_token: bool = False  # another token can perhaps read it


@dataclass
class _Part:
    """The repository itself, or one of its submodules."""

    path: str  # "" is the repository itself
    source: Repository
    git: Git
    tree: Tree

    def whole(self, path: str) -> str:
        return f"{self.path}/{path}" if self.path else path

    @property
    def files(self) -> list[tuple[str, str]]:
        return [(self.whole(path), number) for path, number in self.tree.files]


# ---------------------------------------------------------------------- addresses


def repository(address: str, around: Repository | None = None) -> Repository:
    """From https://github.com/owner/name, with /tree/branch/folder behind it or not. In Bitbucket,
    this is /src/branch/folder. `around`: the repository that has this one as a submodule."""
    text = address.strip().removeprefix("git clone ").strip()  # as Bitbucket copies it
    if match := re.match(r"git@([^:/]+):(.+)$", text):
        text = f"ssh://{match[1]}/{match[2]}"
    if "://" not in text:
        text = f"https://{text}" if "." in text.split("/")[0] else f"https://{_GITHUB}/{text}"
    allowed = [h.lower() for h in get_settings().github_hosts]
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").removeprefix("www.").lower(), parts.port
    except ValueError:
        parts, host, port = urlsplit(""), "", None
    if parts.scheme == "ssh":  # its port is not the one of the web pages
        host = next((h for h in allowed if h.partition(":")[0] == host), host)
    elif port not in (None, 443):
        host = f"{host}:{port}"
    if host not in allowed:
        raise ToolError(
            f"Only repositories on {', '.join(allowed)} can be read. Another server has to be in "
            "GITHUB_HOSTS, see README.md."
            if allowed else "This server does not read repositories."
        )  # fmt: skip
    path = [unquote(p) for p in parts.path.split("/") if p]
    if host not in (_GITHUB, _BITBUCKET):
        own_port = parts.scheme == "ssh" and port not in (None, 22)  # 7999, never in GitHub
        if found := _in_data_center(host, path, parse_qs(parts.query), own_port, around):
            return found
    if len(path) < 2:
        raise ToolError(
            f"The address needs an owner and a repository, such as https://{host}/owner/name."
        )
    found = _named(host, path[0], path[1])
    pages = ("src", "branch", "commits") if found.in_cloud else _PAGES
    if len(path) <= 3 or path[2] not in pages:
        return found
    rest = path[3:]
    if found.in_cloud and (branch := parse_qs(parts.query).get("at")):
        rest[0] = branch[0]  # /src/<commit>/folder?at=feature/x is how it shows a branch
    return replace(found, rest="/".join(rest))


def _named(host: str, owner: str, name: str, base: str = "") -> Repository:
    name = name.removesuffix(".git")
    plain = owner.removeprefix("~") if base else owner  # ~ann has the repositories of a person
    words = [plain, name, *filter(None, base.split("/"))]
    if not all(_NAME.fullmatch(word) and word not in (".", "..") for word in words):
        raise ToolError("This is not the address of a repository.")
    return Repository(host, owner, name, base=base)


def _in_data_center(
    host: str, path: list[str], query: dict[str, list[str]], own_port: bool,
    around: Repository | None,
) -> Repository | None:  # fmt: skip
    """If it is an address of Bitbucket Data Center, on an own server:
    /scm/project/name.git to clone it, /projects/project/repos/name/browse/folder?at=branch in the
    browser, and ssh://git@host:7999/project/name.git. All can have a path of the server before."""
    if len(path) > 3 and path[2] in _PAGES:  # GitHub Enterprise, with any folders behind it
        return None
    if path[-3:-2] == ["scm"]:
        return _named(host, *path[-2:], "/".join(path[:-2]))
    for start, kind in enumerate(path[:-3]):
        if kind not in ("projects", "users") or path[start + 2] != "repos":
            continue
        _, owner, _, name, *page = path[start:]
        owner = f"~{owner}" if kind == "users" else owner
        found = _named(host, owner, name, "/".join([*path[:start], "scm"]))
        if page[:1] == ["commits"]:
            return replace(found, rest="/".join(page[1:2]))
        folder = page[1:] if page[:1] == ["browse"] else []
        at = re.sub(r"^refs/(heads|tags)/", "", query.get("at", [""])[0])
        return replace(found, rest="/".join([at or "HEAD", *folder]) if at or folder else "")
    beside = around.base if around and around.host == host else ""
    if len(path) == 2 and (own_port or beside):
        return _named(host, *path, beside or "scm")
    return None


# ---------------------------------------------------------------------- branches and commits


def client(token: str) -> httpx.Client:
    headers = {"Accept": "application/json", "User-Agent": "doc-parse"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(headers=headers, timeout=60, verify=tls.context(), follow_redirects=False)


def _short(source: Repository, commit: str, token: str) -> str | None:
    """The whole number of a commit. Only the API knows it, git takes no short ones."""
    if source.base:
        raise ToolError("Enter the whole commit ID, with 40 characters.")
    try:
        with client(token) as http:
            page = "commit" if source.in_cloud else "commits"
            answer = http.get(f"{source.api}/{page}/{commit}")
    except httpx.HTTPError as exc:
        raise ToolError(f"{source.host} cannot be reached: {exc}") from None
    if source.in_cloud and answer.status_code in (401, 403):
        raise ToolError("Bitbucket does not show this commit. Use the whole commit ID.")
    if answer.status_code in (403, 429):
        raise ToolError(
            f"{source.service} refused this: too many requests. Use the whole commit ID."
        )
    if answer.status_code != 200:
        return None
    return answer.json()["hash" if source.in_cloud else "sha"]


def resolve(
    refs: Refs, source: Repository, ref: str, short: Callable[[str], str | None]
) -> tuple[str, str, str]:
    """The name of the branch, tag or commit, the commit, and the folder of the link. `ref`: what
    somebody has entered. It goes before the one in the link."""
    if not refs.commits:
        raise ToolError("This repository is empty.")
    # In /tree/feature/x/gen, only the names of the branches say where this one ends
    parts = source.rest.split("/") if source.rest else []
    tries = [("/".join(parts[:i]), "/".join(parts[i:])) for i in range(1, len(parts) + 1)]
    if ref:
        below = (below for name, below in tries if name == ref or _commit(refs, name))
        tries = [(ref, next(below, ""))]
    for name, folder in tries or [("HEAD", "")]:
        if commit := _commit(refs, name):
            return (refs.default or name) if name == "HEAD" else name, commit, folder
    name, folder = tries[0] if tries else ("HEAD", "")
    if re.fullmatch(r"[0-9a-f]{7,39}", name) and (commit := short(name)):
        return commit, commit, folder
    raise ToolError(f"There is no branch, tag or commit “{ref or source.rest or name}”.")


def _commit(refs: Refs, name: str) -> str | None:
    for full in (f"refs/heads/{name}", f"refs/tags/{name}"):
        if full in refs.commits:
            return refs.commits[full]
    if name == "HEAD":
        return refs.commits.get(name)
    return name if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", name) else None


# ---------------------------------------------------------------------- submodules


def _with_addresses(main: Repository, tokens: Tokens) -> list[tuple[Repository, str]]:
    return [(main, tokens.main), *((repository(address), t) for address, t in tokens.others)]


def _tokens_for(source: Repository, tokens: list[tuple[Repository, str]]) -> list[str]:
    """Which ones to try, the most likely one first. A token only goes to the server that it was
    entered for. One can often read all repositories of an owner, or of the server."""

    def distance(entered: Repository) -> int:
        if entered.path.lower() == source.path.lower():
            return 0
        same = (entered.base, entered.owner.lower()) == (source.base, source.owner.lower())
        return 1 if same else 2

    there = [x for x in tokens if x[0].host == source.host and x[1]]
    return list(dict.fromkeys(token for _, token in sorted(there, key=lambda x: distance(x[0]))))


def _parts(
    git: Git, source: Repository, commit: str, tokens: list[tuple[Repository, str]]
) -> tuple[list[_Part], list[Module]]:
    """The repository with its submodules, and with those inside of them."""
    parts, modules = [_Part("", source, git, git.tree(commit))], []
    level = parts
    while level:
        there = [module for part in level for module in _modules(part)]
        for module in there[max(MOST_MODULES - len(modules), 0) :]:
            module.why = f"Only {MOST_MODULES} submodules can be read at once."
        with ThreadPoolExecutor(MODULES_AT_ONCE) as pool:
            level = [x for x in pool.map(lambda m: _submodule(git, m, tokens), there) if x]
        parts, modules = [*parts, *level], [*modules, *there]
    return parts, modules


def _modules(part: _Part) -> list[Module]:
    if not part.tree.others:
        return []
    number = next((n for path, n in part.tree.files if path == ".gitmodules"), None)
    addresses = part.git.addresses(number) if number else {}
    found = []
    for path, commit in part.tree.others:
        found.append(module := Module(part.whole(path), commit))
        if not (address := addresses.get(path)):
            module.why = "The file .gitmodules does not have its address."
            continue
        if address.startswith(("./", "../")):  # from the address of the repository around it
            own = part.source
            address = f"https://{own.host}/{posixpath.normpath(f'{own.path}/{address}')}"
        try:
            module.source = replace(repository(address, part.source), rest="")
        except ToolError as error:
            module.why = error.message
    return found


def _submodule(git: Git, module: Module, tokens: list[tuple[Repository, str]]) -> _Part | None:
    """When no token can be used for this repository, everybody can perhaps read it."""
    source = module.source
    if module.why or not source:
        return None
    given = _tokens_for(source, tokens)
    problems: list[ToolError] = []
    for own in (*given, ""):
        work = Path(tempfile.mkdtemp(dir=git.work))
        try:
            there = Git(f"{source.address}.git", source.user, own, work, whole=git)
            return _Part(module.path, source, there, there.tree(module.commit))
        except GitError as error:
            problems.append(explain(str(error), source.host, given[0] if given else ""))
    # One that could open it says more than those that could not
    problem = next((x for x in problems if not isinstance(x, NoAccess)), problems[-1])
    module.why, module.needs_token = problem.message, isinstance(problem, NoAccess)
    return None


# ---------------------------------------------------------------------- what people ask for


@contextmanager
def _explained(source: Repository, token: str) -> Iterator[None]:
    try:
        yield
    except GitError as error:
        raise explain(str(error), source.host, token) from None


def look(address: str, ref: str, tokens: Tokens) -> dict:
    """Which configurations are in a repository, and what of it cannot be read."""
    source, ref = repository(address), ref.strip()
    known = _with_addresses(source, tokens)
    if not _turns.acquire(blocking=False):
        raise ToolError("Other repositories are being read. Try it again in a minute.", 429)
    try:
        with (
            tempfile.TemporaryDirectory(prefix="docparse-", ignore_cleanup_errors=True) as work,
            _explained(source, tokens.main),
        ):
            clone = f"{source.address}.git"
            git = Git(clone, source.user, tokens.main, Path(work), longest=LONGEST)
            refs = git.refs()
            name, commit, link = resolve(
                refs, source, ref, lambda number: _short(source, number, tokens.main)
            )
            parts, modules = _parts(git, source, commit, known)
    finally:
        _turns.release()
    link = link.strip("/")
    if any(path == link for path, _ in parts[0].files):  # a link to a file
        link = link.rpartition("/")[0]
    paths = [p for part in parts for p, _ in part.files if safe_path(p) and is_useful(p)]
    found = _configurations(paths, link)
    if not found and not any(module.needs_token for module in modules):
        raise ToolError(
            "There is no generated configuration in this repository. It needs a folder “gen” with "
            "one folder for each variant, or files such as CanIf_Cfg.h and CanIf_PBcfg.c."
        )
    branch, tag = f"refs/heads/{name}", f"refs/tags/{name}"
    return {
        "address": source.address, "name": source.name, "ref": name, "commit": commit,
        "tag": tag in refs.commits and branch not in refs.commits,
        "folder": link, "configurations": found,
        "modules": [
            {
                "path": m.path, "commit": m.commit, "why": m.why, "needs_token": m.needs_token,
                "address": m.source.address if m.source else "",
            }
            for m in sorted(modules, key=lambda m: m.path)
        ],
    }  # fmt: skip


def _configurations(paths: list[str], link: str) -> list[dict]:
    """`chosen`: the link leads to it, to a folder around it, or to one inside of it."""
    variants = find_variants(paths)

    def chosen(folder: str) -> bool:
        return bool(link) and (
            not folder or f"{folder}/".startswith(f"{link}/") or link.startswith(f"{folder}/")
        )

    if link and not any(chosen(v.folder) for v in variants):
        # Without a folder “gen”, they only count when somebody asks for this place
        variants = [*find_variants(paths, [link]), *variants]
    return [
        {
            "folder": v.folder, "project": v.project, "files": v.files, "chosen": chosen(v.folder),
            "boards": [
                w.overlay.removeprefix(v.folder).strip("/")
                for w in variants if w.overlay and w.folder == v.folder
            ],
        }
        for v in variants if not v.overlay
    ]  # fmt: skip


def load(
    wanted: dict, tokens: Tokens, work: Path, target: Path, progress: Callable[[int], None]
) -> Store:
    """Writes the files that are needed to `target`. `wanted`: the address, the commit, the folders
    of the configurations, and the submodules that are `missing`, as somebody has seen it.

    Only these files are loaded, so it does not matter how large the rest of the repository is.
    """
    if not wanted.get("commit"):
        raise ToolError("An older version of this tool has begun this. Load the repository again.")
    source = repository(wanted["address"])
    known = _with_addresses(source, tokens)
    shutil.rmtree(work, ignore_errors=True)  # from before the server was started again
    work.mkdir()
    try:
        with _explained(source, tokens.main):
            git = Git(f"{source.address}.git", source.user, tokens.main, work, progress)
            parts, modules = _parts(git, source, wanted["commit"], known)
            for module in modules:
                # Without its headers, values would be missing, and nobody would know why
                if module.why and module.path not in wanted["missing"]:
                    raise ToolError(f"The submodule {module.path} cannot be read. {module.why}")
            store = Store(target, below=wanted["folders"])
            use = [(x.git, [(p, n) for p, n in x.files if store.takes(p)]) for x in parts]
            store.check_count(sum(len(files) for _, files in use))
            with ThreadPoolExecutor(MODULES_AT_ONCE) as pool:
                list(pool.map(lambda x: x[0].load(number for _, number in x[1]), use))
            for own, files in use:
                with closing(own.read([number for _, number in files])) as contents:
                    for (path, _), content in zip(files, contents):
                        store.add(path, content)
            return store
    finally:
        shutil.rmtree(work, ignore_errors=True)
