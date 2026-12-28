"""Loads the source code of a repository from GitHub, or from GitHub Enterprise."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import httpx

from app import tls
from app.config import get_settings
from app.errors import ToolError

_NAME = re.compile(r"[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class Repository:
    host: str
    owner: str
    name: str
    rest: str = ""  # after /tree/: a branch and maybe a folder, both can have slashes

    @property
    def api(self) -> str:
        base = "https://api.github.com" if self.host == "github.com" else (
            f"https://{self.host}/api/v3"
        )  # fmt: skip
        return f"{base}/repos/{self.owner}/{self.name}"


def repository(address: str) -> Repository:
    """From https://github.com/owner/name, with /tree/branch/folder behind it or not."""
    text = address.strip()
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
    rest = "/".join(path[3:]) if len(path) > 3 and path[2] in ("tree", "blob", "commit") else ""
    return Repository(host, owner, name, rest)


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
        # Only GitHub knows where the branch in the address ends. Without its folder, everything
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
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "doc-parse"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(headers=headers, timeout=60, verify=tls.context(), follow_redirects=False)


def _refused(status: int, token: str) -> ToolError:
    if status == 401:
        return ToolError("GitHub does not accept the token. It may have expired.")
    if status in (403, 429):
        return ToolError("GitHub refused this: too many requests, or the token may not do it.")
    if status == 404 and not token:
        return ToolError("There is no such repository, or it is private and needs a token.")
    if status == 404:
        return ToolError("There is no such repository or branch, or the token cannot see it.")
    return ToolError(f"GitHub answered with an error ({status}). Try it again later.")


def resolve(http: httpx.Client, source: Repository, ref: str, token: str) -> tuple[str, str, str]:
    """Branch, commit, and the folder from the address."""
    if ref:
        tries = [(ref, "")]
        if _starts_with(source.rest, ref):
            tries = [(ref, source.rest[len(ref) :].strip("/"))]
    elif source.rest:
        # In /tree/feature/x/gen, only GitHub knows where the name of the branch ends
        parts = source.rest.split("/")
        tries = [("/".join(parts[:i]), "/".join(parts[i:])) for i in range(1, len(parts) + 1)][:8]
    else:
        tries = [("HEAD", "")]
    status = 404
    for name, folder in tries:
        answer = http.get(f"{source.api}/commits/{quote(name, safe='')}")
        if answer.status_code == 200:
            return name, answer.json()["sha"], folder
        status = answer.status_code
        if status in (401, 403, 429) or status >= 500:
            break
    if status == 409:
        raise ToolError("This repository is empty.")
    if status == 422:
        raise ToolError(f"There is no branch, tag or commit “{ref or source.rest}”.")
    raise _refused(status, token)


def download(
    source: Repository, ref: str, token: str, target: Path, progress: Callable[[int], None]
) -> tuple[str, str, str]:
    """Writes the ZIP file with all of the source code, and says which commit it is."""
    allowed = {urlsplit(source.api).hostname, source.host, f"codeload.{source.host}"}
    try:
        with client(token) as http:
            name, commit, folder = resolve(http, source, ref, token)
            address = f"{source.api}/zipball/{commit}"
            for _ in range(5):
                host = urlsplit(address).hostname
                if host not in allowed or urlsplit(address).scheme != "https":
                    raise ToolError("GitHub sent an address that is not its own.")
                request = http.build_request("GET", address)
                if host != urlsplit(source.api).hostname:
                    request.headers.pop("Authorization", None)  # the address has its own key
                answer = http.send(request, stream=True)
                try:
                    if answer.is_redirect:
                        address = str(answer.url.join(answer.headers["location"]))
                        continue
                    if answer.status_code != 200:
                        raise _refused(answer.status_code, token)
                    size = 0
                    with target.open("wb") as out:
                        for block in answer.iter_bytes(1 << 20):
                            size += len(block)
                            if size > get_settings().max_upload_bytes:
                                raise ToolError("This repository is too large.", 413)
                            out.write(block)
                            progress(size)
                    return name, commit, folder
                finally:
                    answer.close()
            raise ToolError("GitHub redirects in a circle.")
    except httpx.TimeoutException:
        raise ToolError(f"{source.host} did not answer in time.") from None
    except httpx.HTTPError as exc:
        raise ToolError(f"{source.host} cannot be reached: {exc}") from None
