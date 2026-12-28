"""Runs git to load files of a repository: only the ones that are asked for, and never a checkout.

First come the commit and its folders, without what is in the files ("blob:none"). Then git asks for
the files by their numbers, many at once.
"""

import base64
import math
import os
import re
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import IO

from app import tls
from app.config import get_settings
from app.errors import ToolError

_AT_ONCE = 10_000  # files in one question to the server
_PROTOCOL = "https"


class GitError(Exception):
    """What git wrote before it gave up."""


class Git:
    """One bare repository in the folder `work`, which has to be deleted afterwards."""

    def __init__(
        self, address: str, token: str, work: Path, progress: Callable[[int], None], user: str
    ):
        self.address, self.work, self.progress = address, work, progress
        self.repository = work / "repository"
        self.environment = _environment(user, token, work)
        self._run("init", "--quiet", "--bare", str(self.repository), there=False)
        self._run("remote", "add", "origin", address)

    def refs(self) -> dict[str, str]:
        """{HEAD, refs/heads/main, refs/tags/v1, ...: commit}"""
        found = {}
        names = ("HEAD", "refs/heads/*", "refs/tags/*")
        # The first question. If a firewall swallows it, git itself would wait for minutes
        with self._output("ls-remote", "origin", *names, seconds=90) as out:
            for line in out.read().decode("utf-8", "replace").splitlines():
                commit, _, name = line.partition("\t")
                # A tag with a text of its own has a second line, with the commit that it means
                found[name.removesuffix("^{}")] = commit
        return found

    def files(self, commit: str) -> list[tuple[str, str]]:
        """(path, number) of all files, without what is in them."""
        self._run(
            "fetch", "--quiet", "--no-tags", "--depth=1", "--filter=blob:none", "origin", commit
        )
        found = []
        with self._output("ls-tree", "-r", "-z", commit) as out:
            for entry in out.read().split(b"\0"):
                about, _, path = entry.partition(b"\t")
                if about.startswith(b"100"):  # no links, and no other repositories
                    found.append((path.decode("utf-8", "replace"), about.split()[2].decode()))
        return found

    def load(self, numbers: Iterable[str]) -> None:
        """What is in these files, from the server."""
        numbers = list(dict.fromkeys(numbers))
        for start in range(0, len(numbers), _AT_ONCE):
            with tempfile.TemporaryFile(dir=self.work) as asked:
                asked.write("".join(f"{n}\n" for n in numbers[start : start + _AT_ONCE]).encode())
                asked.seek(0)
                self._run(
                    "-c", "fetch.negotiationAlgorithm=noop", "fetch", "--quiet", "--no-tags",
                    "--no-write-fetch-head", "--filter=blob:none", "--stdin", "origin", given=asked,
                )  # fmt: skip

    def read(self, numbers: list[str]) -> Iterator[IO[bytes]]:
        """Each file, in the same order. It is only there until the next one."""
        with tempfile.TemporaryFile(dir=self.work) as asked:
            asked.write("".join(f"{n}\n" for n in numbers).encode())
            asked.seek(0)
            process = self._start("cat-file", "--batch", given=asked, out=subprocess.PIPE)
            try:
                for number in numbers:
                    about = process.stdout.readline().split()
                    if len(about) != 3 or about[1] != b"blob":
                        raise GitError(f"The file {number} is missing.")
                    part = _Part(process.stdout, int(about[2]))
                    yield part
                    while part.read(1 << 20):  # what nobody wanted to read
                        pass
                    process.stdout.read(1)
            finally:
                _stop(process)
                process.stdout.close()

    def _start(self, *words: str, there: bool = True, given=None, out=None, errors=None):
        place = ["--git-dir", str(self.repository)] if there else []
        return subprocess.Popen(
            ["git", *place, *words], env=self.environment, cwd=self.work, start_new_session=True,
            stdin=given or subprocess.DEVNULL, stdout=out or subprocess.DEVNULL,
            stderr=errors or subprocess.DEVNULL,
        )  # fmt: skip

    def _run(
        self, *words: str, there: bool = True, given=None, out=None, seconds: float = math.inf
    ) -> None:
        """Waits for git, says how much is there, and stops it when it becomes too much."""
        most, end = get_settings().max_upload_bytes, time.monotonic() + seconds
        with tempfile.TemporaryFile(dir=self.work) as errors:
            process = self._start(*words, there=there, given=given, out=out, errors=errors)
            try:
                while True:
                    try:
                        code = process.wait(0.5)
                        break
                    except subprocess.TimeoutExpired:
                        self._measure(most)
                        if time.monotonic() > end:
                            raise GitError("timed out") from None
            finally:
                _stop(process)
            self._measure(most)
            if code:
                errors.seek(0)
                raise GitError(errors.read().decode("utf-8", "replace"))

    def _output(self, *words: str, seconds: float = math.inf) -> IO[bytes]:
        out = tempfile.TemporaryFile(dir=self.work)
        try:
            self._run(*words, out=out, seconds=seconds)
        except BaseException:
            out.close()
            raise
        out.seek(0)
        return out

    def _measure(self, most: int) -> None:
        size = 0
        for folder, _, names in os.walk(self.repository):
            for name in names:
                try:
                    size += os.stat(os.path.join(folder, name)).st_size
                except FileNotFoundError:  # git has just renamed it
                    pass
        if size > most:
            raise ToolError("This is too large. Choose a folder of the repository.", 413)
        self.progress(size)


class _Part:
    """The next bytes of a stream, as if they were a file."""

    def __init__(self, stream: IO[bytes], left: int):
        self.stream, self.left = stream, left

    def read(self, most: int = -1) -> bytes:
        block = self.stream.read(self.left if most < 0 else min(most, self.left))
        if not block and self.left and most:
            raise GitError("A file ended too early.")
        self.left -= len(block)
        return block


def _stop(process: subprocess.Popen) -> None:
    """If it still runs, with all that it has started."""
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _environment(user: str, token: str, work: Path) -> dict[str, str]:
    """Only these settings count, not those of the PC. The token is in no file and no command."""
    settings = {
        "protocol.allow": "never", f"protocol.{_PROTOCOL}.allow": "always",
        "http.followRedirects": "false",  # the token would go to the other address too
        "http.lowSpeedLimit": "1", "http.lowSpeedTime": "60",
        "credential.helper": "", "core.askPass": "", "core.hooksPath": os.devnull,
        "gc.auto": "0", "maintenance.auto": "false",
    }  # fmt: skip
    if token:
        login = base64.b64encode(f"{user}:{token}".encode()).decode()
        settings["http.extraHeader"] = f"Authorization: Basic {login}"
    if certificates := tls.bundle(work / "certificates.pem"):
        settings["http.sslCAInfo"] = str(certificates)
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    kept |= {
        "HOME": str(work), "XDG_CONFIG_HOME": str(work), "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": str(len(settings)),
    }  # fmt: skip
    for index, (key, value) in enumerate(settings.items()):
        kept |= {f"GIT_CONFIG_KEY_{index}": key, f"GIT_CONFIG_VALUE_{index}": value}
    return kept


def explain(text: str, host: str, token: str) -> ToolError:
    """What the messages of git mean here."""
    if found := re.search(r"Could not resolve (proxy|host): ([^\s;]+)", text):
        kind, name = found.groups()
        if kind == "proxy":
            return ToolError(
                f"The name of the proxy, “{name}”, cannot be found. It is from HTTPS_PROXY. "
                "Use its IP address, or make the name known to the container with extra_hosts."
            )
        return ToolError(
            f"“{name}” cannot be found. Behind a company proxy, set HTTPS_PROXY in .env."
        )
    if "certificate" in text.lower():
        return ToolError(
            f"The certificate of {host} is not trusted. Behind a company proxy that inspects "
            "HTTPS, set COMPANY_CA_FILE in .env."
        )
    if found := re.search(r"(?:response |code )(407|403) from proxy|CONNECT.*?(407|403)", text):
        if "407" in found.groups():
            return ToolError("The proxy needs a login: http://user:password@proxy:port")
        return ToolError(f"The proxy does not allow {host}.")
    if re.search(r"too slow|timed out|timeout", text, re.I):
        return ToolError(f"{host} did not answer in time.")
    if re.search(r"error: 429|rate limit", text, re.I):
        return ToolError(f"{host} refused this: too many requests. Try it again later.")
    if re.search(r"could not read Username|Authentication failed|not found|error: 40[134]", text):
        if token:
            return ToolError(
                "There is no such repository, or the token may not read it, or has expired."
            )
        return ToolError("There is no such repository, or it is private and needs a token.")
    lines = [line for line in text.splitlines() if line.strip()]
    last = next((x for x in reversed(lines) if x.startswith("fatal:")), lines[-1] if lines else "")
    return ToolError(f"{host} cannot be reached: {last.removeprefix('fatal:').strip()[:300]}")
