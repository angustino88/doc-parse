import httpx
import pytest

from app import github, projects
from app.errors import ToolError
from app.sample import sample_files

COMMIT = "a" * 40


@pytest.fixture
def server(monkeypatch, settings):
    """GitHub, as far as it is needed here."""
    import io
    import zipfile

    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, data in sample_files().items():
            archive.writestr(f"owner-name-aaaaaaa/{name}", data)
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.raw_path.decode()
        if request.url.host == "codeload.github.com":
            return httpx.Response(200, content=packed.getvalue())
        if path.endswith(("/commits/HEAD", "/commits/feature%2Fx")):
            return httpx.Response(200, json={"sha": COMMIT})
        if path.endswith(f"/zipball/{COMMIT}"):
            place = "https://codeload.github.com/owner/name/legacy.zip/x?token=y"
            return httpx.Response(302, headers={"location": place})
        return httpx.Response(404)

    def client(token):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return httpx.Client(transport=httpx.MockTransport(answer), headers=headers)

    monkeypatch.setattr(github, "client", client)
    return seen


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


def test_branch_with_a_slash_and_a_folder(server, tmp_path):
    source = github.repository("https://github.com/owner/name/tree/feature/x/Demo/bsw")
    found = github.download(source, "", "secret", tmp_path / "a.zip", lambda _size: None)
    assert found == ("feature/x", COMMIT, "Demo/bsw")
    assert "authorization" in server[0].headers
    assert "authorization" not in server[-1].headers  # another host


def test_reads_a_repository_and_keeps_no_token(server, settings):
    projects.root().mkdir(parents=True)
    source = {"kind": "github", "address": "https://github.com/owner/name"}
    project = projects.create("name", source, "working")
    projects.run(project["id"], None, "very-secret")
    done = projects.load(project["id"])
    assert done["status"] == "ready", done["error"]
    assert done["source"]["commit"] == COMMIT
    for path in settings.data_dir.rglob("*"):
        assert not path.is_file() or b"very-secret" not in path.read_bytes()


def load(address, folder=""):
    projects.root().mkdir(parents=True)
    source = {"kind": "github", "address": address, "folder": folder}
    project = projects.create("name", source, "working")
    projects.run(project["id"], None, "")
    done = projects.load(project["id"])
    return done, set(projects.files_in(projects.folder(project["id"]) / "source"))


@pytest.mark.parametrize("in_address", [True, False])
def test_only_a_folder_counts(server, settings, monkeypatch, in_address):
    files, folder = sample_files(), "DemoEcu/bsw/gen/BETA"
    needed = {p: len(d) for p, d in files.items() if "/gen/" not in p or p.startswith(folder)}
    assert len(needed) < len(files)
    # The whole repository is too large, but not what this folder needs
    monkeypatch.setattr(settings, "max_unpacked_bytes", sum(needed.values()))
    address = "https://github.com/owner/name"
    if in_address:
        done, there = load(f"{address}/tree/feature/x/{folder}")
    else:
        done, there = load(address, folder)
    assert done["status"] == "ready", done["error"]
    assert [v["name"] for v in done["variants"]] == ["BETA", "BETA + b1"]
    assert there == set(needed)  # with the headers around it
    assert done["size"] == sum(needed.values())


LINK = "https://github.com/owner/name/tree/feature/x/DemoEcu/bsw"


@pytest.mark.parametrize("fields", [
    (LINK, "", ""), (LINK, "feature/x", ""), (f"{LINK}/", " feature/x ", ""),
    ("owner/name", "", LINK), ("owner/name", "feature/x", LINK),
    ("owner/name", "feature/x", "/DemoEcu/bsw/"), (LINK, "feature/x", "DemoEcu/bsw"),
])  # fmt: skip
def test_a_link_to_a_folder_in_any_field(server, tmp_path, fields):
    source, ref, folder = github.chosen(*fields)
    found = github.download(source, ref, "", tmp_path / "a.zip", lambda _size: None)
    assert (found[0], folder or found[2]) == ("feature/x", "DemoEcu/bsw")


def test_links_that_do_not_fit():
    with pytest.raises(ToolError, match="another repository"):
        github.chosen("owner/other", "", LINK)
    for ref in ("main", "feat"):
        with pytest.raises(ToolError, match="Leave the branch empty"):
            github.chosen(LINK, ref, "")
    # Only a branch in the link, or a folder of its own: the field says which branch it is
    assert github.chosen("owner/name/tree/main", "v1", "")[0].rest == ""
    assert github.chosen(LINK, "v1", "a/b")[1:] == ("v1", "a/b")


def test_without_a_folder_all_files_count(server, settings, monkeypatch):
    monkeypatch.setattr(settings, "max_unpacked_bytes", 1000)
    done, _ = load("https://github.com/owner/name")
    assert (done["status"], done["error"]) == ("failed", "The files are too large together.")


def test_unknown_repository(server, tmp_path):
    source = github.repository("owner/name")
    with pytest.raises(ToolError, match="needs a token"):
        github.download(source, "nothing", "", tmp_path / "a.zip", lambda _size: None)
