import os
import shutil
import ssl
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import ip_address
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import git, github, projects
from app.errors import ToolError
from app.git import Refs
from app.github import Tokens
from app.sample import sample_files

ADDRESS = "https://github.com/owner/name"
LINK = f"{ADDRESS}/tree/feature/x/DemoEcu/bsw"
OWN = "bitbucket.example.com"  # Bitbucket Data Center, on an own server
LARGE = 3_000_000


@pytest.fixture(scope="session")
def repository(tmp_path_factory):
    """A real one, with the example in the branch feature/x: (its folder, {name: commit})."""
    root = tmp_path_factory.mktemp("repository")

    def run(*words):
        names = [
            f"GIT_{who}_{what}" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")
        ]
        environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        environment |= dict.fromkeys(names, "test") | {"GIT_CONFIG_GLOBAL": os.devnull}
        done = subprocess.run(
            ["git", *words], cwd=root, env=environment, check=True, capture_output=True
        )
        return done.stdout.decode().strip()

    run("init", "--quiet", "--initial-branch=main")
    run("config", "uploadpack.allowFilter", "true")
    run("config", "uploadpack.allowAnySHA1InWant", "true")
    (root / "README.md").write_text("Nothing here")
    run("add", ".")
    run("commit", "--quiet", "-m", "one")
    run("tag", "-a", "v1", "-m", "a tag with a text")
    commits = {"main": run("rev-parse", "HEAD")}
    run("checkout", "--quiet", "-b", "feature/x")
    for name, data in sample_files().items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    (root / "other").mkdir()
    (root / "other/large.arxml").write_bytes(os.urandom(LARGE))  # cannot be packed smaller
    (root / "DemoEcu/bsw/gen/link.h").symlink_to("/etc/passwd")
    run("-c", "core.autocrlf=false", "add", ".")
    run("commit", "--quiet", "-m", "two")
    commits["feature/x"] = run("rev-parse", "HEAD")
    run("checkout", "--quiet", "main")
    return root, commits


@pytest.fixture
def server(monkeypatch, settings, repository):
    """That repository instead of GitHub. Returns what was asked for: (address, user, token)."""
    seen = []

    class Local(git.Git):
        def __init__(self, address, user, token, *more, **options):
            seen.append((address, user, token))
            super().__init__(f"file://{repository[0]}", user, token, *more, **options)

    monkeypatch.setattr(git, "_PROTOCOL", "file")
    monkeypatch.setattr(github, "Git", Local)
    return seen


@pytest.fixture
def own(monkeypatch, settings):
    hosts = ["github.com", "bitbucket.org", OWN, "git.example.com:8443"]
    monkeypatch.setattr(settings, "github_hosts", hosts)


def look(address, ref="", token="", others=()):
    return github.look(address, ref, Tokens(token, tuple(others)))


def load(found, folders=None, token="", others=(), missing=()):
    """What the page does with the answer of `look`. Without folders: those of the link, or all."""
    projects.root().mkdir(parents=True, exist_ok=True)
    if folders is None:
        there = found["configurations"]
        folders = [c["folder"] for c in [c for c in there if c["chosen"]] or there]
    source = {
        "kind": "github", "folders": folders, "missing": list(missing),
        **{key: found[key] for key in ("address", "ref", "commit")},
    }  # fmt: skip
    project = projects.create("name", source, "working")
    projects.run(project["id"], None, Tokens(token, tuple(others)))
    done = projects.load(project["id"])
    path = projects.folder(project["id"])
    assert not list((path / "incoming").iterdir())
    return done, set(projects.files_in(path / "source"))


@pytest.mark.parametrize(
    "text",
    ["https://github.com/owner/name", "github.com/owner/name.git", "owner/name",
     "git@github.com:owner/name.git", "https://www.github.com/owner/name/"],
)  # fmt: skip
def test_addresses(text):
    found = github.repository(text)
    assert (found.host, found.owner, found.name, found.rest) == ("github.com", "owner", "name", "")


@pytest.mark.parametrize(
    "text",
    ["https://evil.example/owner/name", "http://169.254.169.254/latest/meta", "https://github.com/a",
     "https://github.com@evil.example/a/b", "https://github.com/a/..", ""],
)  # fmt: skip
def test_other_addresses_are_refused(text):
    with pytest.raises(ToolError):
        github.repository(text)


def test_says_what_is_in_a_repository(server, repository):
    found = look(ADDRESS, " feature/x ", "very-secret")
    assert server == [(f"{ADDRESS}.git", "x-access-token", "very-secret")]
    assert (found["address"], found["name"], found["ref"]) == (ADDRESS, "name", "feature/x")
    assert found["commit"] == repository[1]["feature/x"] and not found["tag"]
    configurations = {c["folder"]: c for c in found["configurations"]}
    assert set(configurations) == {"DemoEcu/bsw/gen/ALPHA", "DemoEcu/bsw/gen/BETA"}
    beta = configurations["DemoEcu/bsw/gen/BETA"]
    assert (beta["project"], beta["boards"], beta["chosen"]) == ("DemoEcu/bsw", ["b1"], False)
    for ref in ("", "v1"):  # only a README
        with pytest.raises(ToolError, match="no generated configuration in this repository"):
            look(ADDRESS, ref)


@pytest.mark.parametrize("below, chosen", [
    ("", []), ("DemoEcu/bsw", ["ALPHA", "BETA"]), ("DemoEcu/bsw/gen/BETA/b1", ["BETA"]),
    ("DemoEcu/bsw/gen/BET", []),
])  # fmt: skip
def test_a_link_chooses_its_folder(server, below, chosen):
    found = look(f"{ADDRESS}/tree/feature/x/{below}")
    names = [c["folder"].rpartition("/")[2] for c in found["configurations"] if c["chosen"]]
    assert (names, found["folder"]) == (chosen, below)


def test_a_link_to_a_file_means_its_folder(server):
    name = next(p for p in sample_files() if "/gen/BETA/" in p and "/b1/" not in p)
    found = look(f"{ADDRESS}/blob/feature/x/{name}")
    assert found["folder"] == name.rpartition("/")[0]
    assert [c["chosen"] for c in found["configurations"]] == [False, True]


def test_a_link_to_a_configuration_without_gen():
    paths = ["ecu/gen/A/Dem_Cfg.h", "old/out/Dem_Cfg.h", "old/out/Dem_PBcfg.c"]
    assert [c["folder"] for c in github._configurations(paths, "")] == ["ecu/gen/A"]
    found = github._configurations(paths, "old")
    assert [(c["folder"], c["chosen"]) for c in found] == [("old/out", True), ("ecu/gen/A", False)]
    both = projects.variants_in(paths, [c["folder"] for c in found])
    assert {v.folder for v in both} == {"ecu/gen/A", "old/out"}


def test_reads_a_repository_and_keeps_no_token(server, settings, repository):
    files = sample_files()
    found = look(ADDRESS, "feature/x", "very-secret")
    done, there = load(found, token="very-secret")
    assert done["status"] == "ready", done["error"]
    assert done["source"]["commit"] == repository[1]["feature/x"]
    assert server == [(f"{ADDRESS}.git", "x-access-token", "very-secret")] * 2
    assert there == set(files)  # no link, and nothing without a use
    path = projects.folder(done["id"]) / "source"
    assert all((path / name).read_bytes() == data for name, data in files.items())
    for path in settings.data_dir.rglob("*"):
        assert not path.is_file() or b"very-secret" not in path.read_bytes()
    assert "very-secret" not in repr(Tokens("very-secret", (("x", "very-secret"),)))


def test_only_the_chosen_ones_are_loaded(server, settings, monkeypatch):
    files, folder = sample_files(), "DemoEcu/bsw/gen/BETA"
    needed = {p: len(d) for p, d in files.items() if "/gen/" not in p or p.startswith(folder)}
    assert len(needed) < len(files)
    # The whole repository is too large in both ways, but not what this folder needs
    monkeypatch.setattr(settings, "max_upload_bytes", LARGE // 2)
    monkeypatch.setattr(settings, "max_unpacked_bytes", sum(needed.values()))
    done, there = load(look(ADDRESS, "feature/x"), [folder])
    assert done["status"] == "ready", done["error"]
    assert [v["name"] for v in done["variants"]] == ["BETA", "BETA + b1"]
    assert there == set(needed)  # with the headers around it
    assert done["size"] == sum(needed.values())


def test_the_whole_repository(server):
    done, there = load(look(ADDRESS, "feature/x"), [""])  # as when it has only one, without “gen”
    assert done["status"] == "ready" and "other/large.arxml" in there


def test_limits(server, settings, monkeypatch):
    found = look(ADDRESS, "feature/x")

    def error(**changes):
        done, _ = load(found | changes, [""])
        assert done["status"] == "failed"
        return done["error"]

    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_upload_bytes", LARGE // 2)
        assert "Choose fewer configurations" in error()
    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_unpacked_bytes", 1000)
        assert error() == "The files are too large together."
    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_files", 3)
        assert "more than 3 files" in error()
    assert "commit any more" in error(commit="c" * 40)
    assert "older version" in error(commit="")
    with monkeypatch.context() as patch:
        patch.setattr(github, "_turns", threading.BoundedSemaphore(1))
        with github._turns, pytest.raises(ToolError, match="in a minute"):
            look(ADDRESS, "feature/x")
        look(ADDRESS, "feature/x")


def test_git_is_stopped_when_it_takes_too_long(settings, tmp_path, monkeypatch):
    slow, real, started = git.Git(ADDRESS, "", "", tmp_path, longest=60), subprocess.Popen, []

    def sleep(_words, **options):
        started.append(real(["sleep", "60"], **options))
        return started[-1]

    monkeypatch.setattr(git.subprocess, "Popen", sleep)
    slow.end = 0
    with pytest.raises(git.GitError, match="timed out"):
        slow.refs()
    assert started[0].poll() is not None


def test_a_deleted_project_stops_the_download(server, monkeypatch):
    found = look(LINK)
    projects.root().mkdir(parents=True)
    source = {"kind": "github", "address": ADDRESS, "commit": found["commit"], "missing": []}
    source["folders"] = ["DemoEcu/bsw/gen/BETA"]
    project = projects.create("name", source, "working")
    path = projects.folder(project["id"])
    real = github.Git.tree

    def tree(self, commit):
        projects.clear(path)
        return real(self, commit)

    monkeypatch.setattr(github.Git, "tree", tree)
    projects.run(project["id"], None)
    assert not path.exists()


def test_branches_tags_and_commits():
    full = "c" * 40
    refs = Refs({"HEAD": "1", "refs/heads/main": "1", "refs/heads/a/b": "2", "refs/tags/v1": "3"},
                "main")  # fmt: skip

    def found(rest="", ref=""):
        source = github.Repository("github.com", "owner", "name", rest)
        return github.resolve(refs, source, ref, {"ccccccc": full}.get)

    assert found() == ("main", "1", "") and found("a/b/x/y") == ("a/b", "2", "x/y")
    assert found("main/x", "v1") == ("v1", "3", "x"), "the folder of the link in another version"
    assert found("a/b/x", "a/b") == ("a/b", "2", "x")
    assert found(f"{full}/a/b") == (full, full, "a/b")
    assert found("ccccccc/a") == (full, full, "a") and found(ref="ccccccc") == (full, full, "")
    for rest, ref in (("", "nothing"), ("", "ddddddd"), ("gone/x", "")):
        with pytest.raises(ToolError, match="There is no branch, tag or commit"):
            found(rest, ref)
    with pytest.raises(ToolError, match="empty"):
        github.resolve(Refs(), github.Repository("h", "o", "n"), "", str)


@pytest.mark.parametrize("text, rest", [
    ("https://bitbucket.org/team/name", ""), ("https://bitbucket.org/team/name/src", ""),
    ("git clone https://ann@bitbucket.org/team/name.git", ""),
    ("git@bitbucket.org:team/name.git", ""),
    ("https://bitbucket.org/team/name/src/main/Demo/bsw/", "main/Demo/bsw"),
    ("https://bitbucket.org/team/name/src/feature%2Fx/Demo", "feature/x/Demo"),
    (f"https://bitbucket.org/team/name/src/{'c' * 40}/Demo?at=feature%2Fx", "feature/x/Demo"),
    (f"https://bitbucket.org/team/name/src/{'c' * 40}/Demo/", f"{'c' * 40}/Demo"),
    ("https://bitbucket.org/team/name/branch/feature/x", "feature/x"),
    (f"https://bitbucket.org/team/name/commits/{'c' * 40}", "c" * 40),
    ("https://bitbucket.org/team/name/pull-requests/1", ""),
])  # fmt: skip
def test_addresses_of_bitbucket(text, rest):
    found = github.repository(text)
    assert found == github.Repository("bitbucket.org", "team", "name", rest)
    assert (found.user, found.service) == ("x-token-auth", "Bitbucket")


@pytest.mark.parametrize("text, path, rest", [
    (f"https://{OWN}/scm/ecu_x/brake_1.git", "scm/ecu_x/brake_1", ""),
    (f"git clone https://ann@{OWN}/scm/~ann/brake.git", "scm/~ann/brake", ""),
    (f"https://{OWN}/bitbucket/scm/ecu/brake", "bitbucket/scm/ecu/brake", ""),
    (f"https://{OWN}/projects/ECU/repos/brake", "scm/ECU/brake", ""),
    (f"https://{OWN}/projects/ECU/repos/brake/browse", "scm/ECU/brake", ""),
    (f"https://{OWN}/users/ann/repos/brake/browse/src/x", "scm/~ann/brake", "HEAD/src/x"),
    (f"https://{OWN}/x/projects/ECU/repos/brake/browse/src?at=refs%2Fheads%2Ffeature%2Fy",
     "x/scm/ECU/brake", "feature/y/src"),
    (f"https://{OWN}/projects/ECU/repos/brake/browse?at=v1", "scm/ECU/brake", "v1"),
    (f"https://{OWN}/projects/ECU/repos/brake/commits/{'c' * 40}", "scm/ECU/brake", "c" * 40),
    (f"https://{OWN}/projects/ECU/repos/brake/pull-requests", "scm/ECU/brake", ""),
    (f"ssh://git@{OWN}:7999/ecu/brake.git", "scm/ecu/brake", ""),
])  # fmt: skip
def test_addresses_of_bitbucket_data_center(own, text, path, rest):
    found = github.repository(text)
    assert (found.address, found.rest) == (f"https://{OWN}/{path}", rest)
    assert (found.user, found.service) == ("", "Bitbucket")
    assert github.repository(found.address).address == found.address  # this is what is kept


def test_the_port_of_a_server_counts(own):
    found = github.repository("https://git.example.com:8443/scm/ecu/brake.git")
    assert found.address == "https://git.example.com:8443/scm/ecu/brake"
    assert github.repository("ssh://git@git.example.com:7999/ecu/brake.git") == found
    for text in ("https://git.example.com/scm/a/b.git", "https://github.com:8443/a/b",
                 f"https://{OWN}/../scm/a/b.git", f"https://{OWN}/scm/~../b.git"):  # fmt: skip
        with pytest.raises(ToolError):
            github.repository(text)
    # A name of GitHub Enterprise stays one, also with these words in it
    assert github.repository(f"https://{OWN}/owner/name/tree/main/scm/a/b").owner == "owner"
    assert github.repository(f"https://{OWN}/owner/scm/tree/main").name == "scm"
    assert github.repository("https://github.com/scm/a/tree/x").path == "scm/a"


@pytest.mark.parametrize("link, clone, user", [
    ("https://bitbucket.org/team/name/src/feature/x/", "https://bitbucket.org/team/name.git",
     "x-token-auth"),
    (f"https://{OWN}/projects/ECU/repos/name/browse/?at=refs%2Fheads%2Ffeature%2Fx&to=",
     f"https://{OWN}/scm/ECU/name.git", ""),
])  # fmt: skip
def test_reads_a_folder_from_bitbucket(server, own, repository, link, clone, user):
    folder = "DemoEcu/bsw/gen/BETA"
    start, mark, query = link.partition("?")
    found = look(f"{start}{folder}{mark}{query}", token="very-secret")
    done, _ = load(found, token="very-secret")
    assert done["status"] == "ready", done["error"]
    assert server == [(clone, user, "very-secret")] * 2
    assert [v["name"] for v in done["variants"]] == ["BETA", "BETA + b1"]
    source = done["source"]
    assert (source["ref"], source["folders"]) == ("feature/x", [folder])
    assert source["commit"] == repository[1]["feature/x"]


@pytest.mark.parametrize("address, page, key", [
    ("owner/name", "https://api.github.com/repos/owner/name/commits/ccccccc", "sha"),
    ("https://bitbucket.org/team/name",
     "https://api.bitbucket.org/2.0/repositories/team/name/commit/ccccccc", "hash"),
])  # fmt: skip
def test_short_commits(monkeypatch, address, page, key):
    source, seen, status = github.repository(address), [], 200

    def answer(request):
        seen.append((str(request.url), request.headers.get("Authorization")))
        return httpx.Response(status, json={key: "c" * 40})

    monkeypatch.setattr(
        github, "client",
        lambda token: httpx.Client(
            transport=httpx.MockTransport(answer), headers={"Authorization": f"Bearer {token}"}
        ),
    )  # fmt: skip
    assert github._short(source, "ccccccc", "secret") == "c" * 40
    assert seen == [(page, "Bearer secret")]
    status = 404
    assert github._short(source, "ccccccc", "secret") is None
    status = 429
    with pytest.raises(ToolError, match=f"{source.service} refused this: too many requests"):
        github._short(source, "ccccccc", "secret")
    status = 403
    meaning = "does not show this commit" if source.in_cloud else "too many requests"
    with pytest.raises(ToolError, match=meaning):
        github._short(source, "ccccccc", "secret")


def test_short_commits_of_bitbucket_data_center(own):
    with pytest.raises(ToolError, match="whole commit ID"):
        github._short(github.repository(f"https://{OWN}/scm/ecu/brake"), "ccccccc", "secret")


def test_only_the_servers_of_the_settings(settings, monkeypatch):
    monkeypatch.setattr(settings, "github_hosts", ["github.com"])
    with pytest.raises(ToolError, match="Only repositories on github.com"):
        github.repository("https://bitbucket.org/team/name")
    monkeypatch.setattr(settings, "github_hosts", [])
    with pytest.raises(ToolError, match="does not read repositories"):
        github.repository(ADDRESS)


def test_a_tag_means_its_commit(server, repository, tmp_path):
    refs = github.Git(ADDRESS, "", "", tmp_path).refs()
    assert refs.commits["refs/tags/v1"] == refs.commits["HEAD"] == repository[1]["main"]
    assert refs.default == "main"


def test_a_server_that_cannot_leave_out_files(server, repository, monkeypatch):
    """Old ones of Bitbucket, or when an administrator does not want it."""
    config = repository[0] / ".git" / "config"
    before, commands, real = config.read_text(), [], subprocess.Popen
    monkeypatch.setattr(
        git.subprocess, "Popen", lambda c, **options: (commands.append(c), real(c, **options))[1]
    )
    try:
        config.write_text(before.replace("allowFilter = true", "allowFilter = false"))
        found = look(LINK)
        commands.clear()
        done, _ = load(found)
    finally:
        config.write_text(before)
    assert done["status"] == "ready", done["error"]
    assert sum("fetch" in c for c in commands) == 1  # all is there already


# ---------------------------------------------------------------------- submodules


@pytest.fixture
def modules(monkeypatch, settings, tmp_path_factory):
    """owner/name has the generated files, and the headers are in submodules. Returns what was
    asked for: {address: tokens}."""
    place = tmp_path_factory.mktemp("servers")
    names = [f"GIT_{a}_{b}" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")]
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    kept |= dict.fromkeys(names, "test") | {"GIT_CONFIG_GLOBAL": os.devnull}

    def make(name, files, inside=()):
        root = place / name

        def run(*words):
            done = subprocess.run(
                ["git", "-c", "core.autocrlf=false", *words],
                cwd=root, env=kept, check=True, capture_output=True,
            )  # fmt: skip
            return done.stdout.decode().strip()

        root.mkdir(parents=True)
        run("init", "--quiet", "--initial-branch=main")
        run("config", "uploadpack.allowFilter", "true")
        run("config", "uploadpack.allowAnySHA1InWant", "true")
        about = (f'[submodule "the.{p}"]\n\tpath = {p}\n\turl = {url}\n' for p, url, _ in inside)
        for path, data in (files | {".gitmodules": "".join(about).encode()}).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
        run("add", ".")
        for path, _, commit in inside:
            run("update-index", "--add", "--cacheinfo", f"160000,{commit},{path}")
        run("commit", "--quiet", "-m", "one")
        commit = run("rev-parse", "HEAD")
        (root / "later.h").write_text("#define LATER 1")  # not in the commit that is used
        run("add", "later.h")
        run("commit", "--quiet", "-m", "two")
        return commit

    files = sample_files()
    hub, bucket = "github.com/owner", "bitbucket.org/team"
    deep = make(f"{bucket}/deep.git", {"deep.h": b"#define DEEP 1"})
    common = make(
        f"{hub}/common.git", {"common.h": b"#define COMMON 1", "common.c": b"int common;"},
        [("ext/deep", "git@bitbucket.org:team/deep.git", deep)],
    )  # fmt: skip
    ecu = make("github.com/partner/ecu.git", {"gen/GAMMA/Dem_Cfg.h": b"#define GAMMA 1"})
    make(f"{hub}/name.git", files, [
        ("libs/common", "../common.git", common),
        ("libs/inside", "http://127.0.0.1/a/b.git", common),
        ("libs/old", "../common.git", "c" * 40),
        ("partner", "git@github.com:partner/ecu.git", ecu),
    ])  # fmt: skip
    make(f"{hub}/umbrella.git", {}, [("ecu", "https://github.com/partner/ecu", ecu)])
    seen = {}

    class Local(git.Git):
        def __init__(self, address, user, token, *more, **options):
            seen.setdefault(address.removeprefix("https://"), []).append(token)
            if "partner" in address and token != "partner-token":
                raise git.GitError("Authentication failed")
            if token and "common" in address:  # as with a token for one repository only
                raise git.GitError("Authentication failed")
            there = f"file://{place / address.removeprefix('https://')}"
            super().__init__(there, user, token, *more, **options)

    monkeypatch.setattr(git, "_PROTOCOL", "file")
    monkeypatch.setattr(github, "Git", Local)
    return seen


def test_headers_from_submodules(modules):
    found = look(ADDRESS, token="secret")
    there = {m["path"]: m for m in found["modules"]}
    assert there["libs/common"]["address"] == "https://github.com/owner/common"
    assert there["libs/common"]["why"] == there["libs/common/ext/deep"]["why"] == ""
    assert "Only repositories on" in there["libs/inside"]["why"]
    assert "commit any more" in there["libs/old"]["why"]
    assert [path for path, m in there.items() if m["needs_token"]] == ["partner"]
    assert sorted(modules["github.com/owner/common.git"]) == ["", "", "secret", "secret"]
    assert modules["bitbucket.org/team/deep.git"] == [""], "the token is not for this server"

    missing = [path for path, m in there.items() if m["why"]]
    done, files = load(found, token="secret", missing=missing)
    assert done["status"] == "ready", done["error"]
    assert {"libs/common/common.h", "libs/common/ext/deep/deep.h"} < files
    assert "libs/common/common.c" not in files and "libs/common/later.h" not in files
    done, _ = load(found, token="secret", missing=missing[1:])
    assert f"The submodule {missing[0]} cannot be read" in done["error"]


def test_a_submodule_with_a_token_of_its_own(modules, settings):
    address = "https://github.com/owner/umbrella"  # it has nothing but a private submodule
    found = look(address, token="main")
    [ecu] = found["modules"]
    assert found["configurations"] == [] and (ecu["path"], ecu["needs_token"]) == ("ecu", True)
    assert modules["github.com/partner/ecu.git"] == ["main", ""]
    others = [(ecu["address"], "partner-token")]
    found = look(address, found["commit"], "main", others)
    assert [c["folder"] for c in found["configurations"]] == ["ecu/gen/GAMMA"]
    assert [m["why"] for m in found["modules"]] == [""]
    assert modules["github.com/owner/umbrella.git"] == ["main", "main"]
    _, files = load(found, token="main", others=others)
    assert "ecu/gen/GAMMA/Dem_Cfg.h" in files
    for path in settings.data_dir.rglob("*"):
        assert not path.is_file() or b"partner-token" not in path.read_bytes()
    with pytest.raises(ToolError, match="Only repositories on"):
        look(address, others=[("https://evil.example/a/b", "x")])


def test_too_many_submodules(modules, monkeypatch):
    monkeypatch.setattr(github, "MOST_MODULES", 1)
    why = {m["path"]: m["why"] for m in look(ADDRESS)["modules"]}
    assert why["libs/common"] == "" and "Only 1 submodules" in why["partner"]


@pytest.mark.parametrize("address, there", [
    ("../common.git", "x/scm/ecu/common"), ("../../bsw/common.git", "x/scm/bsw/common"),
    (f"ssh://git@{OWN}:7999/bsw/common.git", "x/scm/bsw/common"),
    (f"ssh://git@{OWN}/bsw/common.git", "x/scm/bsw/common"),
    (f"https://{OWN}/x/scm/bsw/common.git", "x/scm/bsw/common"),
])  # fmt: skip
def test_submodules_in_bitbucket_data_center(own, address, there):
    fake = SimpleNamespace(addresses=lambda _number: {"libs/common": address})
    tree = git.Tree([(".gitmodules", "1")], [("libs/common", "c" * 40)])
    main = github.repository(f"https://{OWN}/x/scm/ecu/brake.git")
    [module] = github._modules(github._Part("", main, fake, tree))
    assert (module.why, module.source.address) == ("", f"https://{OWN}/{there}")


def test_a_token_only_goes_to_its_server():
    at = github.repository
    tokens = [(at("github.com/a/x"), "main"), (at("github.com/b/y"), "b"), (at(ADDRESS), "own"),
              (at("bitbucket.org/b/y"), "bucket"), (at("github.com/c/z"), "")]  # fmt: skip
    assert github._tokens_for(at("github.com/B/other"), tokens) == ["b", "main", "own"]
    assert github._tokens_for(at(ADDRESS), tokens) == ["own", "main", "b"]
    assert github._tokens_for(at("bitbucket.org/c/z"), tokens) == ["bucket"]


# ---------------------------------------------------------------------- git


@pytest.fixture
def web(monkeypatch, settings, tmp_path):
    """A server that refuses everything: its address, what it got, and the answer to give."""
    seen, answer = [], {"status": 401}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(answer["status"])
            self.send_header("Location", f"http://127.0.0.1:{here.server_port}/elsewhere")
            self.send_header("WWW-Authenticate", "Basic")
            self.end_headers()

        def log_message(self, *_words):
            pass

    here = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=here.serve_forever, daemon=True).start()
    monkeypatch.setattr(git, "_PROTOCOL", "http")
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    address = f"http://127.0.0.1:{here.server_port}/owner/name.git"
    yield SimpleNamespace(address=address, seen=seen, answer=answer, server=here)
    here.shutdown()
    here.server_close()


def refused(address, token, work, user="x-access-token"):
    work.mkdir(exist_ok=True)
    with pytest.raises(git.GitError) as error:
        git.Git(address, user, token, work).refs()
    shutil.rmtree(work)
    return git.explain(str(error.value), "github.com", token).message


def test_token_and_refusals(web, tmp_path, monkeypatch):
    address, seen, answer = web.address, web.seen, web.answer
    commands = []
    real = subprocess.Popen

    def start(command, **options):
        commands.append(" ".join(command))
        return real(command, **options)

    monkeypatch.setattr(git.subprocess, "Popen", start)
    work = tmp_path / "work"
    assert "needs a token" in refused(address, "", work)
    assert seen[-1][1] is None
    assert "may not read it" in refused(address, "secret", work)
    assert seen[-1][1] == "Basic eC1hY2Nlc3MtdG9rZW46c2VjcmV0"  # x-access-token:secret
    assert not any("secret" in c or "eC1hY2" in c for c in commands)
    refused(address, "secret", work, "x-token-auth")
    assert seen[-1][1] == "Basic eC10b2tlbi1hdXRoOnNlY3JldA=="  # x-token-auth:secret
    refused(address, "secret", work, "")
    assert seen[-1][1] == "Bearer secret" and not any("secret" in c for c in commands)
    answer["status"] = 404
    assert "needs a token" in refused(address, "", work)
    answer["status"] = 429
    assert "too many requests" in refused(address, "", work)
    answer["status"] = 302
    before = len(seen)
    assert "another address now" in refused(address, "secret", work)
    assert not any(path.startswith("/elsewhere") for path, _ in seen[before:])


def test_other_protocols_and_settings_of_the_pc_do_not_count(web, tmp_path, monkeypatch):
    address, seen = web.address, web.seen
    monkeypatch.setattr(git, "_PROTOCOL", "https")
    assert "cannot be reached" in refused(address, "", tmp_path / "work")
    assert not seen


@pytest.mark.parametrize("text, meaning", [
    ("fatal: unable to access 'x': Could not resolve proxy: wsl-proxy", "proxy, “wsl-proxy”"),
    ("fatal: unable to access 'x': Could not resolve host: github.com", "set HTTPS_PROXY"),
    ("fatal: x: server certificate verification failed. CAfile: none", "COMPANY_CA_FILE"),
    ("fatal: x: Received HTTP code 407 from proxy after CONNECT", "needs a login"),
    ("fatal: x: CONNECT tunnel failed, response 403", "does not allow github.com"),
    ("fatal: x: Operation too slow. Less than 1 bytes/sec", "in time"),
    ("warning: a\nfatal: something new\n", "github.com cannot be reached: something new"),
    ("", "cannot be reached"),
])  # fmt: skip
def test_what_git_says(text, meaning):
    assert meaning in git.explain(text, "github.com", "").message


# Windows exports both
@pytest.mark.parametrize("encoding", [serialization.Encoding.PEM, serialization.Encoding.DER])
def test_only_known_certificates_are_trusted(web, settings, tmp_path, monkeypatch, encoding):
    now, names = datetime.now(UTC), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Company")])
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    here = x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))])
    certificate = (
        x509.CertificateBuilder().subject_name(names).issuer_name(names)
        .public_key(key.public_key()).serial_number(1)
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(here, critical=False)
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    both = tmp_path / "server.pem"
    both.write_bytes(private + certificate.public_bytes(serialization.Encoding.PEM))
    secure = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    secure.load_cert_chain(both)
    web.server.socket = secure.wrap_socket(web.server.socket, server_side=True)
    monkeypatch.setattr(git, "_PROTOCOL", "https")
    for name in ("https_proxy", "HTTPS_PROXY"):
        monkeypatch.delenv(name, raising=False)
    address = web.address.replace("http:", "https:")

    assert "COMPANY_CA_FILE" in refused(address, "secret", tmp_path / "work")
    assert not web.seen
    company = tmp_path / "company.crt"
    company.write_bytes(certificate.public_bytes(encoding))
    monkeypatch.setattr(settings, "ca_file", company)
    assert "may not read it" in refused(address, "secret", tmp_path / "work")
    assert web.seen
