"""Who can open and change what, and how people get into the workspaces of each other."""

import time

import pytest
from test_compare import DEM, changed

from app import store, workspaces
from app.sample import sample_files

API = "/api/v1"
WS, PROJECTS, ASKED = f"{API}/workspaces", f"{API}/projects", f"{API}/access-requests"


@pytest.fixture
def people(sign_in):
    return sign_in("Ann"), sign_in("Bob"), sign_in("Eve")


def create(b, name="Team", status=201):
    r = b.post(WS, json={"name": name})
    assert r.status_code == status, r.text
    return r.json().get("id")


def add(b, workspace="", name="Code", status=200):
    r = b.post(PROJECTS, params={"workspace": workspace}, json={"name": name})
    assert r.status_code == status, r.text
    return r.json().get("id")


def share(b, workspace, name, can_edit=False, status=200):
    body = {"username": f" {name.upper()}@example.com", "can_edit": can_edit}
    r = b.put(f"{WS}/{workspace}/members", json=body)
    assert r.status_code == status, r.text


def spaces(b, **query):
    return {w["name"]: w for w in b.get(WS, params=query).json()}


def listed(b, **query):
    return {p["id"]: p for p in b.get(PROJECTS, params=query).json()}


def link(b, workspace, access, status=200):
    r = b.put(f"{WS}/{workspace}/link", json={"access": access})
    assert r.status_code == status, r.text
    return r.json().get("link_key")


def join(b, workspace, key, status=200):
    r = b.post(f"{WS}/{workspace}/join", json={"key": key})
    assert r.status_code == status, r.text
    return r.json()


def test_everybody_has_a_first_workspace(people):
    ann, bob, _ = people
    (first,) = ann.get(WS).json()
    assert first["id"] == ann.id and first["first"] and first["mine"] and first["role"] == "owner"
    project = add(ann)
    assert listed(ann)[project]["workspace"] == ann.id and spaces(ann)["My workspace"]["projects"]
    assert listed(bob) == {}
    assert ann.delete(f"{WS}/{ann.id}").status_code == 409


def test_what_viewers_editors_and_owners_can_do(people):
    ann, bob, eve = people
    team = create(ann)
    project = add(ann, team)
    url = f"{PROJECTS}/{project}"
    share(ann, team, "bob")

    def changes(b):
        """What each change answers. None of them does something here if it is allowed."""
        files = [("files", ("README", b"x"))]
        return [
            b.post(PROJECTS, params={"workspace": team}, json={}).status_code,
            b.post(f"{url}/files", files=files).status_code,
            b.post(f"{url}/keep", json={"kept": True}).status_code,
            b.post(f"{url}/update").status_code,
            b.post(f"{url}/update/x/files", files=files).status_code,
            b.post(f"{url}/update/x/apply", json={"paths": []}).status_code,
            b.put(f"{url}/workspace", json={"workspace": "none"}).status_code,
        ]

    assert listed(bob)[project]["role"] == "view" and bob.get(url).status_code == 200
    assert bob.get(f"{url}/source").status_code == 200
    add(bob, team, status=403)
    assert changes(bob) == [422, *[403] * 6]
    for call in (bob.post, bob.delete):
        assert call(f"{url}/start" if call == bob.post else url).status_code == 403
    assert set(changes(eve)[1:]) == {404} and eve.delete(url).status_code == 404
    assert eve.get(url).json() == eve.get(f"{PROJECTS}/{'0' * 16}").json(), "it gives nothing away"
    assert eve.get(f"{url}-1").status_code == 404

    share(ann, team, "bob", True)
    assert not {403} & set(changes(bob)) and listed(bob)[project]["role"] == "edit"
    # Only the owner decides about the people
    assert bob.patch(f"{WS}/{team}", json={"name": "Mine"}).status_code == 403
    share(bob, team, "eve", status=403)
    assert bob.put(f"{url}/shared", json={"shared": True}).status_code == 403
    assert bob.delete(f"{WS}/{team}").status_code == 403
    assert bob.delete(f"{WS}/{team}/members/{ann.id}").status_code == 403
    assert bob.delete(url).status_code == 204 and listed(ann) == {}


def test_a_project_of_others_cannot_be_reached_through_a_comparison(people, upload_as, compared_as):
    ann, bob, _ = people
    files = sample_files()
    more = changed(files, DEM, lambda t: t.replace("{ 503u }", "{ 504u }"))
    team = create(ann)
    hers, his = upload_as(ann, files, team), upload_as(bob, more)
    for pair in ((his, hers), (hers, his)):
        for path in ("", "/reviews", "/files", "/export/xlsx"):
            assert compared_as(bob, *pair, path).status_code == 404
    # The last one counts, but nobody can hide another one behind it
    both = f"{PROJECTS}/{his}/compare?a=beta&b=beta&other={hers}&other={his}"
    assert bob.get(both).status_code == 404

    share(ann, team, "bob")
    assert compared_as(bob, hers, his).status_code == 200
    assert compared_as(bob, hers, his, "/reviews").json()["may_edit"]
    assert not compared_as(bob, his, hers, "/reviews").json()["may_edit"]
    review = {"kind": "settings", "subject": "x", "print": "0" * 16, "state": "ok", "by": "Ann"}

    def say(one, two):
        params = {"a": "beta", "b": "beta", "other": two}
        return bob.put(f"{PROJECTS}/{one}/compare/reviews", params=params, json=[review])

    assert say(his, hers).status_code == 403, "it is kept with the later side"
    (said,) = say(hers, his).json()["reviews"]
    assert said["by"] == "Bob", "the name is that of the login"


def test_names_of_workspaces(people):
    ann, bob, _ = people
    team = create(ann, "  My   team ")
    assert "My team" in spaces(ann)
    create(ann, "MY TEAM", 409)
    create(ann, "  ", 400)
    create(bob, "My team")
    assert ann.patch(f"{WS}/{team}", json={"name": "my team"}).json()["name"] == "my team"
    assert ann.patch(f"{WS}/{team}", json={"name": "My workspace"}).status_code == 409


def test_a_workspace_is_deleted_with_its_projects(people, settings):
    ann, bob, _ = people
    team = create(ann)
    project, other = add(ann, team), add(ann)
    share(ann, team, "bob")
    assert ann.delete(f"{WS}/{team}").status_code == 204
    assert list(listed(ann)) == [other] and "Team" not in spaces(bob)
    assert not (settings.data_dir / "projects" / project).exists()


def test_projects_move_between_workspaces(people):
    ann, bob, _ = people
    team, project = create(ann), add(ann)
    url = f"{PROJECTS}/{project}/workspace"
    share(ann, team, "bob", True)
    assert ann.put(url, json={"workspace": team}).json()["workspace"] == team
    assert ann.put(url, json={"workspace": bob.id}).status_code == 404
    assert bob.put(url, json={"workspace": bob.id}).json()["role"] == "owner"
    assert listed(ann) == {}


def test_a_project_for_everyone(people):
    ann, bob, _ = people
    project = add(ann)
    url = f"{PROJECTS}/{project}"
    assert ann.put(f"{url}/shared", json={"shared": True}).json()["shared"]
    found = listed(bob)[project]
    assert (found["role"], found["workspace"], found["shared"]) == ("view", None, True)
    assert bob.delete(url).status_code == 403
    ann.put(f"{url}/shared", json={"shared": False})
    assert bob.get(url).status_code == 404 and listed(bob) == {}


def test_people_are_found_by_their_name(sign_in):
    ann, _ = sign_in("Ann"), sign_in("Özil%Q")

    def find(text):
        return [x["name"] for x in ann.get(f"{API}/people", params={"q": text}).json()]

    assert find("özil") == find("ZIL%") == find("l%q@EX") == ["Özil%Q"]
    assert find("z") == [] and find("  ") == [], "not everybody at once"
    assert find("ann") == [], "nobody shares something with himself or herself"


def test_sharing_leaving_and_removing(people):
    ann, bob, eve = people
    team = create(ann)
    share(ann, team, "nobody", status=404)
    share(ann, team, "ann", status=409)
    share(ann, team, "bob")
    share(ann, team, "eve", True)
    assert [(m["name"], m["can_edit"]) for m in bob.get(f"{WS}/{team}/members").json()] == [
        ("Bob", False), ("Eve", True),
    ]  # fmt: skip
    assert bob.delete(f"{WS}/{team}/members/{bob.id}").status_code == 204
    assert "Team" not in spaces(bob) and bob.get(f"{WS}/{team}/members").status_code == 404
    assert ann.delete(f"{WS}/{team}/members/{eve.id}").status_code == 204
    assert ann.delete(f"{WS}/{team}/members/{eve.id}").status_code == 404


def test_a_shared_workspace_is_new_until_it_is_opened(people):
    ann, bob, _ = people
    team = create(ann)
    share(ann, team, "bob")
    assert spaces(bob)["Team"]["is_new"] and not spaces(ann)["Team"]["is_new"]
    assert bob.put(f"{WS}/{team}/seen").status_code == 204
    share(ann, team, "bob", True)
    assert not spaces(bob)["Team"]["is_new"], "other rights do not make it new"


def test_who_opens_the_link_takes_part(people):
    ann, bob, eve = people
    team = create(ann)
    assert spaces(ann)["Team"]["link_key"] is None
    join(bob, team, "", 404)
    join(bob, team, "guessed", 404)

    key = link(ann, team, "view")
    assert link(ann, team, "view") == key, "the same link as long as it is on"
    w = join(bob, team, key)
    assert w["role"] == "view" and not w["is_new"] and w["link_key"] is None
    link(bob, team, "edit", 403)
    # It gives more, but it never takes something away
    assert link(ann, team, "edit") == key
    assert join(bob, team, key)["role"] == "edit"
    link(ann, team, "view")
    assert join(bob, team, key)["role"] == "edit"
    assert join(ann, team, key)["role"] == "owner" and spaces(ann)["Team"]["members"] == 1

    # After it was switched off, it never works again. Who is in stays in
    assert link(ann, team, "off") is None
    assert join(bob, team, key)["role"] == "edit"
    assert link(ann, team, "view") != key
    join(eve, team, key, 404)


def test_the_most_people_and_workspaces(people, monkeypatch):
    ann, bob, eve = people
    team = create(ann)
    key = link(ann, team, "view")
    monkeypatch.setattr(workspaces, "MOST_MEMBERS", 1)
    join(bob, team, key)
    join(eve, team, key, 409)
    join(bob, team, key)
    monkeypatch.setattr(workspaces, "MOST", 2)
    create(ann, "One more", 409)


def test_asking_for_access(people):
    ann, bob, eve = people
    team = create(ann)
    project = add(ann, team)

    def ask(b, **body):
        r = b.post(ASKED, json=body)
        assert r.status_code == 202 and r.json() is None

    def asked(b=ann):
        return [(x["name"], x["workspace"], x["project"]) for x in b.get(ASKED).json()]

    # Everybody gets the same answer, also when there is nothing to ask for
    for body in ({}, {"workspace_id": "nothing"}, {"project_id": "nothing"}):
        ask(bob, **body)
    ask(ann, workspace_id=team)
    assert asked() == []
    ask(bob, project_id=f"{project}-1")
    ask(bob, project_id=project)
    ask(eve, workspace_id=team)
    assert sorted(asked()) == [("Bob", "Team", "Code"), ("Eve", "Team", None)]
    assert asked(bob) == [], "only the owner is asked"

    assert bob.delete(f"{WS}/{team}/requests/{bob.id}").status_code == 404
    assert ann.delete(f"{WS}/{team}/requests/{eve.id}").status_code == 204
    share(ann, team, "bob")
    ask(bob, workspace_id=team)
    assert asked() == [], "Bob has access now"

    ask(eve, workspace_id=team)
    db = store.connect()
    db.execute("update requests set asked_at = ?", (int(time.time()) - workspaces.ASKED_FOR - 1,))
    db.close()
    assert asked() == []


def test_administrators(sign_in, people, settings, monkeypatch):
    ann, bob, _ = people
    team = create(ann)
    project, first = add(ann, team), add(ann)
    assert bob.put(f"{WS}/{team}/owner", json={"username": "bob@example.com"}).status_code == 403
    assert len(bob.get(WS, params={"everything": True}).json()) == 1
    monkeypatch.setattr(settings, "admins", ["Root@Example.com"])
    root = sign_in("Root")
    assert root.get(f"{API}/auth/me").json()["admin"]
    # They only see the others when they ask for them
    assert list(spaces(root)) == ["My workspace"] and listed(root) == {}
    assert spaces(root, also=team)["Team"]["role"] == "owner"
    assert len(root.get(WS, params={"everything": True}).json()) == 5
    assert list(listed(root, also=team)) == [project]
    assert root.get(f"{PROJECTS}/{first}").json()["role"] == "owner"

    def pass_on(workspace, name, status=200):
        body = {"username": f"{name}@example.com"}
        r = root.put(f"{WS}/{workspace}/owner", json=body)
        assert r.status_code == status, r.text
        return r.json()

    share(ann, team, "bob")
    assert pass_on(team, "bob")["id"] == team
    pass_on(team, "bob", 409)
    assert spaces(ann)["Team"]["role"] == "edit" and spaces(bob)["Team"]["mine"]
    assert spaces(bob)["Team"]["members"] == 1
    # What is in a first workspace goes to a new one
    link(ann, ann.id, "view")
    new = pass_on(ann.id, "bob")
    assert new["name"] == "My workspace of Ann" and new["projects"] == 1
    mine = spaces(ann)["My workspace"]
    assert (mine["projects"], mine["link_key"]) == (0, None)
    assert listed(ann)[first]["role"] == "edit"


@pytest.fixture
def upload_as():
    def make(b, files, workspace=""):
        project = add(b, workspace)
        sent = [("files", (name, data)) for name, data in files.items()]
        b.post(f"{PROJECTS}/{project}/files", files=sent)
        b.post(f"{PROJECTS}/{project}/start")
        for _ in range(600):
            if b.get(f"{PROJECTS}/{project}").json()["status"] == "ready":
                return project
            time.sleep(0.05)
        raise AssertionError("This takes too long")

    return make


@pytest.fixture
def compared_as():
    def get(b, one, two, path=""):
        params = {"a": "beta", "b": "beta", "other": two}
        return b.get(f"{PROJECTS}/{one}/compare{path}", params=params)

    return get
