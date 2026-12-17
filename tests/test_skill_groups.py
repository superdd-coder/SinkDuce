import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.agent_workspace.models import AgentDraft, SkillDraft
from src.agent_workspace.store import WorkspaceStore
from src.api.routes import agent_workspace as route
from src.identity.actor import Actor

OWNER = Actor("owner", "key", "editor")
OTHER = Actor("viewer", "key", "reader")


def draft(name):
    return SkillDraft(name=name, description="Sample", body="Arrange items.", global_visible=True)


@pytest.fixture
def groups(tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "workspace.db")
    monkeypatch.setattr(route, "workspace_store", lambda: store)
    monkeypatch.setattr(route, "get_actor", lambda: OWNER)
    app = FastAPI()
    app.include_router(route.router)
    with TestClient(app, base_url="http://testserver/agent-workspace/") as client:
        yield client, store


def test_import_and_manual_groups_share_order_without_changing_skills(groups):
    client, store = groups
    imported = store.install_skill_pack(OWNER, "Drawing", [draft("ink"), draft("chalk")])
    source = imported["pack"].id
    a, b = imported["pack"].skill_ids
    c = store.create_skill(OWNER, draft("paper")).id
    store.set_skill_state(OWNER, a, False)
    preset = store.save_agent(OWNER, AgentDraft(name="Sketch", provider_id="p", model="m", skill_ids=[a]))
    created = client.post("skill-packs", json={"name": "  Tools  "})
    assert created.status_code == 201
    dest = created.json()["id"]
    assert created.json()["name"] == "Tools"
    assert client.post("skill-packs", json={"name": "   "}).status_code == 422
    assert client.put(f"skill-packs/{dest}", json={"name": "Supplies"}).status_code == 200

    def move(**body):
        assert client.put("skill-order", json=body).status_code == 204

    move(kind="skill", id=a, group_id=dest)
    move(kind="skill", id=c, group_id=dest, target_id=a)
    move(kind="group", id=dest, target_id=source, after=True)
    packs = WorkspaceStore(store.path).list_skill_packs(OWNER)
    assert [(p.name, p.skill_ids) for p in packs] == [("Drawing", [b]), ("Supplies", [c, a])]
    assert [s.id for s in store.active_skills(OWNER, [a])] == [a]
    assert {s.id for s in store.active_skills(OWNER)} == {b, c}
    assert client.put(f"skill-packs/{source}/account", json={"enabled": False}).status_code == 204
    assert {s.id for s in store.active_skills(OWNER)} == {c}
    move(kind="skill", id=b, group_id=None)
    assert client.delete(f"skill-packs/{dest}").status_code == 204
    move(kind="skill", id=a, group_id=None, target_id=c, after=True)
    state = client.get("").json()
    assert state["ungrouped_skill_ids"] == [b, c, a]
    assert state["skill_packs"][0]["skill_ids"] == []
    assert store.get_agent(OWNER, preset.id) == preset
    assert {s.id for s in store.active_skills(OWNER)} == {c}


def test_group_access_and_stale_drop_targets(groups, monkeypatch):
    client, store = groups
    skill = store.create_skill(OWNER, draft("outline"))
    private_group = client.post("skill-packs", json={"name": "Personal"}).json()["id"]
    monkeypatch.setattr(route, "get_actor", lambda: OTHER)
    others = client.post("skill-packs", json={"name": "Personal"}).json()["id"]
    assert client.delete(f"skill-packs/{private_group}").status_code == 403
    assert client.put(f"skill-packs/{private_group}", json={"name":"Changed"}).status_code == 403
    move = {"kind":"skill", "id":skill.id, "group_id":others}
    assert client.put("skill-order", json=move).status_code == 403
    store.set_skill_state(OTHER, skill.id, True)
    assert client.put("skill-order", json={**move, "group_id":private_group}).status_code == 403
    assert client.put("skill-order", json=move).status_code == 204
    assert client.put("skill-order", json={**move, "group_id":None, "target_id":"gone"}).status_code == 409
    assert store.list_skill_packs(OTHER)[0].skill_ids == [skill.id]
    assert store.list_skill_packs(OWNER)[0].skill_ids == []
    store.set_skill_state(OTHER, skill.id, None)
    assert store.list_skill_packs(OTHER)[0].skill_ids == []
    store.set_skill_state(OTHER, skill.id, False)
    assert client.get("").json()["ungrouped_skill_ids"] == [skill.id]
