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
from app.sample import sample_files

LINK = "https://github.com/owner/name/tree/feature/x/DemoEcu/bsw"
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
        def __init__(self, address, token, work, progress, user):
            seen.append((address, user, token))
            super().__init__(f"file://{repository[0]}", token, work, progress, user)

    monkeypatch.setattr(git, "_PROTOCOL", "file")
    monkeypatch.setattr(github, "Git", Local)
    return seen


def load(address, folder="", ref="", token=""):
    projects.root().mkdir(parents=True, exist_ok=True)
    source = {"kind": "github", "address": address, "folder": folder, "ref": ref}
    project = projects.create("name", source, "working")
    projects.run(project["id"], None, token)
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


def test_reads_a_repository_and_keeps_no_token(server, settings, repository):
    files = sample_files()
    done, there = load("https://github.com/owner/name", ref="feature/x", token="very-secret")
    assert done["status"] == "ready", done["error"]
    assert done["source"]["commit"] == repository[1]["feature/x"]
    assert server == [("https://github.com/owner/name.git", "x-access-token", "very-secret")]
    assert there == {*files, "other/large.arxml"}  # no link, and nothing without a use
    path = projects.folder(done["id"]) / "source"
    assert all((path / name).read_bytes() == data for name, data in files.items())
    for path in settings.data_dir.rglob("*"):
        assert not path.is_file() or b"very-secret" not in path.read_bytes()


@pytest.mark.parametrize("in_address", [True, False])
def test_only_the_folder_is_loaded(server, settings, monkeypatch, in_address):
    files, folder = sample_files(), "DemoEcu/bsw/gen/BETA"
    needed = {p: len(d) for p, d in files.items() if "/gen/" not in p or p.startswith(folder)}
    assert len(needed) < len(files)
    # The whole repository is too large in both ways, but not what this folder needs
    monkeypatch.setattr(settings, "max_upload_bytes", LARGE // 2)
    monkeypatch.setattr(settings, "max_unpacked_bytes", sum(needed.values()))
    address = "https://github.com/owner/name"
    if in_address:
        done, there = load(f"{address}/tree/feature/x/{folder}")
    else:
        done, there = load(address, folder, "feature/x")
    assert done["status"] == "ready", done["error"]
    assert [v["name"] for v in done["variants"]] == ["BETA", "BETA + b1"]
    assert there == set(needed)  # with the headers around it
    assert done["size"] == sum(needed.values())
    assert (done["source"]["ref"], done["source"]["folder"]) == ("feature/x", folder)


def test_limits(server, settings, monkeypatch):
    def error():
        done, _ = load("https://github.com/owner/name", ref="feature/x")
        assert done["status"] == "failed"
        return done["error"]

    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_upload_bytes", LARGE // 2)
        assert "Choose a folder" in error()
    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_unpacked_bytes", 1000)
        assert error() == "The files are too large together."
    monkeypatch.setattr(settings, "max_files", 3)
    assert "more than 3 files" in error()


def test_a_deleted_project_stops_the_download(server):
    projects.root().mkdir(parents=True)
    source = {"kind": "github", "address": LINK}
    project = projects.create("name", source, "working")
    path = projects.folder(project["id"])
    real = github.Git.files

    def files(self, commit):
        projects.clear(path)
        return real(self, commit)

    github.Git.files = files
    projects.run(project["id"], None, "")
    assert not path.exists()


@pytest.mark.parametrize("fields", [
    (LINK, "", ""), (LINK, "feature/x", ""), (f"{LINK}/", " feature/x ", ""),
    ("owner/name", "", LINK), ("owner/name", "feature/x", LINK),
    ("owner/name", "feature/x", "/DemoEcu/bsw/"), (LINK, "feature/x", "DemoEcu/bsw"),
])  # fmt: skip
def test_a_link_to_a_folder_in_any_field(server, fields):
    source, ref, folder = github.chosen(*fields)
    refs = {"HEAD": "1", "refs/heads/main": "1", "refs/heads/feature/x": "2"}
    found = github.resolve(refs, source, ref, lambda _number: None)
    assert (found[0], found[1], folder or found[2]) == ("feature/x", "2", "DemoEcu/bsw")


def test_branches_tags_and_commits(server, repository):
    full = "c" * 40
    refs = {"HEAD": "1", "refs/heads/main": "1", "refs/tags/v1": "2"}

    def found(address, ref=""):
        source = github.repository(address)
        return github.resolve(refs, source, ref, {"ccccccc": full}.get)

    assert found("owner/name") == ("HEAD", "1", "")
    assert found("owner/name", "v1") == ("v1", "2", "")
    assert found(f"owner/name/tree/{full}/a/b") == (full, full, "a/b")
    assert found("owner/name", "ccccccc") == ("ccccccc", full, "")
    for ref in ("nothing", "ddddddd"):
        with pytest.raises(ToolError, match="There is no branch, tag or commit"):
            found("owner/name", ref)
    with pytest.raises(ToolError, match="empty"):
        github.resolve({}, github.repository("owner/name"), "", refs.get)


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
    assert github.repository(found.address) == found  # this is what the project keeps


def test_reads_a_folder_from_bitbucket(server, repository):
    folder = "DemoEcu/bsw/gen/BETA"
    link = f"https://bitbucket.org/team/name/src/feature/x/{folder}"
    done, _ = load(link, token="very-secret")
    assert done["status"] == "ready", done["error"]
    assert server == [("https://bitbucket.org/team/name.git", "x-token-auth", "very-secret")]
    assert [v["name"] for v in done["variants"]] == ["BETA", "BETA + b1"]
    source = done["source"]
    assert (source["ref"], source["folder"]) == ("feature/x", folder)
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
    meaning = "does not show this commit" if source.in_bitbucket else "too many requests"
    with pytest.raises(ToolError, match=meaning):
        github._short(source, "ccccccc", "secret")


def test_only_the_servers_of_the_settings(settings, monkeypatch):
    monkeypatch.setattr(settings, "github_hosts", ["github.com"])
    with pytest.raises(ToolError, match="Only repositories on github.com"):
        github.repository("https://bitbucket.org/team/name")


def test_a_tag_means_its_commit(server, repository, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    refs = github.Git("https://github.com/owner/name", "", work, lambda _size: None, "").refs()
    assert refs["refs/tags/v1"] == refs["HEAD"] == repository[1]["main"]


def test_links_that_do_not_fit():
    with pytest.raises(ToolError, match="another repository"):
        github.chosen("owner/other", "", LINK)
    for ref in ("main", "feat"):
        with pytest.raises(ToolError, match="Leave the branch empty"):
            github.chosen(LINK, ref, "")
    # Only a branch in the link, or a folder of its own: the field says which branch it is
    assert github.chosen("owner/name/tree/main", "v1", "")[0].rest == ""
    assert github.chosen(LINK, "v1", "a/b")[1:] == ("v1", "a/b")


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
        git.Git(address, token, work, lambda _size: None, user).refs()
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
    answer["status"] = 404
    assert "needs a token" in refused(address, "", work)
    answer["status"] = 429
    assert "too many requests" in refused(address, "", work)
    answer["status"] = 302
    before = len(seen)
    refused(address, "secret", work)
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
