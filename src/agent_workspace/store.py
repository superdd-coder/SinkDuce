"""SQLite persistence for shared presets, skills, and account-level opt-ins."""
from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

from src.agent_workspace.models import AccountSkill, AgentDraft, AgentRecord, SkillDraft, SkillMove, SkillPack, SkillRecord
from src.identity.actor import Actor


class WorkspaceStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS agents(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS skills(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS skill_files(
                    skill_id TEXT, path TEXT, content BLOB NOT NULL,
                    PRIMARY KEY(skill_id, path)
                );
                CREATE TABLE IF NOT EXISTS skill_packs(
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS skill_order(
                    account_id TEXT PRIMARY KEY, group_ids TEXT NOT NULL, ungrouped_ids TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS account_skills(
                    account_id TEXT, skill_id TEXT, enabled INTEGER NOT NULL,
                    PRIMARY KEY(account_id, skill_id)
                );
            """)
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _agent_visible(agent: AgentRecord, actor: Actor) -> bool:
        return not agent.archived and (
            agent.owner_id == actor.id or agent.scope == "global" or
            (agent.scope == "roles" and actor.role_id in agent.role_ids)
        )

    @staticmethod
    def _skills(conn) -> dict[str, SkillRecord]:
        return {row[0]: SkillRecord.model_validate_json(row[1])
                for row in conn.execute("SELECT id, body FROM skills")}

    def list_agents(self, actor: Actor) -> list[AgentRecord]:
        with self.connection() as conn:
            agents = [AgentRecord.model_validate_json(row[0]) for row in conn.execute("SELECT body FROM agents")]
        return sorted((agent for agent in agents if self._agent_visible(agent, actor)),
                      key=lambda agent: agent.name.casefold())

    def get_agent(self, actor: Actor, agent_id: str) -> AgentRecord | None:
        with self.connection() as conn:
            row = conn.execute("SELECT body FROM agents WHERE id=?", (agent_id,)).fetchone()
        agent = AgentRecord.model_validate_json(row[0]) if row else None
        return agent if agent and self._agent_visible(agent, actor) else None

    def save_agent(self, actor: Actor, draft: AgentDraft, *, agent_id: str | None = None,
                   publish_skills: bool = False, expected_revision: int | None = None) -> AgentRecord:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous = None
            if agent_id:
                row = conn.execute("SELECT body FROM agents WHERE id=?", (agent_id,)).fetchone()
                previous = AgentRecord.model_validate_json(row[0]) if row else None
                if not previous or previous.archived or previous.owner_id != actor.id:
                    raise PermissionError("Agent is unavailable for editing")
                if expected_revision is not None and previous.revision != expected_revision:
                    raise ValueError("Agent configuration changed. Reopen it before saving.")
            skills = self._skills(conn)
            for skill_id in draft.skill_ids:
                skill = skills.get(skill_id)
                if not skill or (not skill.global_visible and skill.owner_id != actor.id):
                    raise ValueError("An associated skill is unavailable")
                if draft.scope != "private" and not skill.global_visible:
                    if not publish_skills:
                        raise ValueError("Publish the selected private skills before sharing this agent")
                    published = skill.model_copy(update={"global_visible": True, "revision": skill.revision + 1})
                    conn.execute("UPDATE skills SET body=? WHERE id=?", (published.model_dump_json(), skill_id))
            agent = AgentRecord(**draft.model_dump(), id=agent_id or uuid4().hex,
                                owner_id=actor.id, revision=previous.revision + 1 if previous else 1)
            conn.execute("INSERT OR REPLACE INTO agents VALUES (?, ?)", (agent.id, agent.model_dump_json()))
            return agent

    def archive_agent(self, actor: Actor, agent_id: str, *, can_manage_shared: bool = False) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT body FROM agents WHERE id=?", (agent_id,)).fetchone()
            agent = AgentRecord.model_validate_json(row[0]) if row else None
            if not agent or agent.archived or (
                agent.owner_id != actor.id and not (can_manage_shared and agent.scope != "private")
            ):
                raise PermissionError("Agent is unavailable for editing")
            archived = agent.model_copy(update={"archived": True, "revision": agent.revision + 1})
            conn.execute("UPDATE agents SET body=? WHERE id=?", (archived.model_dump_json(), agent_id))

    def seed_skills(self, definitions: dict[str, tuple[str, str]]) -> None:
        with self.connection() as conn:
            for name, (description, body) in definitions.items():
                skill = SkillRecord(id=f"builtin-{name}", owner_id="system", revision=1,
                                    name=name, description=description, body=body, global_visible=True)
                conn.execute("INSERT OR IGNORE INTO skills VALUES (?, ?)", (skill.id, skill.model_dump_json()))

    @staticmethod
    def _create_skill(conn, actor: Actor, draft: SkillDraft) -> SkillRecord:
        skill = SkillRecord(**draft.model_dump(exclude={"package_paths", "globally_enabled"}), id=uuid4().hex,
                            owner_id=actor.id, revision=1, package_paths=sorted(draft._files))
        conn.executemany("INSERT INTO skill_files VALUES (?, ?, ?)",
                         [(skill.id, path, data) for path, data in draft._files.items()])
        conn.execute("INSERT INTO skills VALUES (?, ?)", (skill.id, skill.model_dump_json()))
        conn.execute("INSERT INTO account_skills VALUES (?, ?, 1)", (actor.id, skill.id))
        return skill

    def package_files(self, skill_id: str) -> dict[str, bytes]:
        with self.connection() as conn:
            return dict(conn.execute("SELECT path, content FROM skill_files WHERE skill_id=?", (skill_id,)))

    def create_skill(self, actor: Actor, draft: SkillDraft) -> SkillRecord:
        with self.connection() as conn:
            return self._create_skill(conn, actor, draft)

    def install_skill_pack(self, actor: Actor, name: str, drafts: list[SkillDraft]):
        with self.connection() as conn:
            skills = [self._create_skill(conn, actor, draft) for draft in drafts]
            pack = None
            if len(skills) > 1:
                pack = SkillPack(id=uuid4().hex, name=name, skill_ids=[skill.id for skill in skills])
                conn.execute("INSERT INTO skill_packs VALUES (?, ?, ?)", (pack.id, actor.id, pack.model_dump_json()))
            return {"skills": skills, "pack": pack}

    @staticmethod
    def _layout(conn, account: str) -> tuple[list[SkillPack], list[str]]:
        # Membership stays in the original pack records. Existing imports need no conversion.
        packs = [SkillPack.model_validate_json(row[0]) for row in conn.execute(
            "SELECT body FROM skill_packs WHERE account_id=? ORDER BY rowid DESC", (account,),
        )]
        grouped = {key for pack in packs for key in pack.skill_ids}
        loose = [row[0] for row in conn.execute(
            "SELECT skill_id FROM account_skills WHERE account_id=? ORDER BY rowid", (account,),
        ) if row[0] not in grouped]
        order = conn.execute("SELECT group_ids, ungrouped_ids FROM skill_order WHERE account_id=?", (account,)).fetchone()
        if order:
            groups, items = ({key: i for i, key in enumerate(json.loads(value))} for value in order)
            packs.sort(key=lambda pack: groups.get(pack.id, -1))
            loose.sort(key=lambda key: items.get(key, len(items)))
        return packs, loose

    def skill_layout(self, actor: Actor) -> tuple[list[SkillPack], list[str]]:
        with self.connection() as conn:
            conn.execute("BEGIN")
            return self._layout(conn, actor.id)

    def list_skill_packs(self, actor: Actor) -> list[SkillPack]:
        return self.skill_layout(actor)[0]

    @staticmethod
    def _save_order(conn, account, packs, loose):
        conn.execute("INSERT OR REPLACE INTO skill_order VALUES (?, ?, ?)",
                     (account, json.dumps([p.id for p in packs]), json.dumps(loose)))

    @staticmethod
    def _save_pack(conn, account, pack):
        conn.execute("UPDATE skill_packs SET body=? WHERE account_id=? AND id=?",
                     (pack.model_dump_json(), account, pack.id))

    def save_group(self, actor: Actor, name: str, pack_id: str | None = None) -> SkillPack:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            packs, _ = self._layout(conn, actor.id)
            pack = next((p for p in packs if p.id == pack_id), None)
            if pack_id is not None and pack is None:
                raise PermissionError("Skill group is unavailable")
            if any(p.id != pack_id and p.name.casefold() == name.casefold() for p in packs):
                raise ValueError("A group with this name already exists")
            if pack:
                pack.name = name
                self._save_pack(conn, actor.id, pack)
            else:
                pack = SkillPack(id=uuid4().hex, name=name, skill_ids=[])
                conn.execute("INSERT INTO skill_packs VALUES (?, ?, ?)", (pack.id, actor.id, pack.model_dump_json()))
            return pack

    def dissolve_group(self, actor: Actor, pack_id: str):
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            packs, loose = self._layout(conn, actor.id)
            pack = next((p for p in packs if p.id == pack_id), None)
            if pack is None:
                raise PermissionError("Skill group is unavailable")
            conn.execute("DELETE FROM skill_packs WHERE account_id=? AND id=?", (actor.id, pack.id))
            packs.remove(pack)
            self._save_order(conn, actor.id, packs, loose + pack.skill_ids)

    def move_skill_item(self, actor: Actor, move: SkillMove):
        # Apply a relative move against current membership, never a browser-supplied replacement list.
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            packs, loose = self._layout(conn, actor.id)
            groups = {pack.id: pack for pack in packs}
            if move.kind == "group":
                if move.id not in groups or move.group_id is not None:
                    raise PermissionError("Skill group is unavailable")
                destination = list(groups)
                destination.remove(move.id)
            else:
                if not conn.execute("SELECT 1 FROM account_skills WHERE account_id=? AND skill_id=?",
                                    (actor.id, move.id)).fetchone():
                    raise PermissionError("Join this Skill before moving it")
                if move.group_id is not None and move.group_id not in groups:
                    raise PermissionError("Skill group is unavailable")
                for pack in packs:
                    if move.id in pack.skill_ids:
                        pack.skill_ids.remove(move.id)
                        self._save_pack(conn, actor.id, pack)
                if move.id in loose:
                    loose.remove(move.id)
                destination = loose if move.group_id is None else groups[move.group_id].skill_ids

            index = len(destination)
            if move.target_id is not None:
                if move.target_id not in destination:
                    raise ValueError("The destination changed. Refresh and try again.")
                index = destination.index(move.target_id) + int(move.after)
            destination.insert(index, move.id)
            if move.kind == "group":
                packs = [groups[key] for key in destination]
            elif move.group_id is not None:
                self._save_pack(conn, actor.id, groups[move.group_id])
            self._save_order(conn, actor.id, packs, loose)

    def set_skill_pack_state(self, actor: Actor, pack_id: str, enabled: bool) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT body FROM skill_packs WHERE id=? AND account_id=?", (pack_id, actor.id)).fetchone()
            if row is None:
                raise PermissionError("Skill pack is unavailable")
            pack = SkillPack.model_validate_json(row[0])
            conn.executemany(
                "UPDATE account_skills SET enabled=? WHERE account_id=? AND skill_id=?",
                [(int(enabled), actor.id, skill_id) for skill_id in pack.skill_ids],
            )

    def edit_skill(self, actor: Actor, skill_id: str, draft: SkillDraft) -> SkillRecord:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._skills(conn).get(skill_id)
            if not current or current.owner_id != actor.id:
                raise PermissionError("Skill is unavailable for editing")
            skill = SkillRecord(**draft.model_dump(exclude={"package_paths", "requires_scripts", "globally_enabled"}),
                                id=skill_id, owner_id=actor.id, revision=current.revision + 1,
                                requires_scripts=current.requires_scripts, package_paths=current.package_paths,
                                globally_enabled=current.globally_enabled)
            conn.execute("UPDATE skills SET body=? WHERE id=?", (skill.model_dump_json(), skill_id))
            return skill

    def list_skills(self, actor: Actor) -> list[AccountSkill]:
        with self.connection() as conn:
            skills = self._skills(conn)
            states = dict(conn.execute("SELECT skill_id, enabled FROM account_skills WHERE account_id=?", (actor.id,)))
        visible = [
            AccountSkill(**skill.model_dump(), joined=skill.id in states, enabled=bool(states.get(skill.id)))
            for skill in skills.values() if skill.owner_id == actor.id or skill.global_visible
        ]
        hidden_ids = states.keys() - {skill.id for skill in visible}
        visible.extend(AccountSkill(
            id=skill_id, owner_id="", revision=0, name="unavailable", description="Unavailable",
            body="Unavailable", available=False, joined=True,
        ) for skill_id in hidden_ids)
        return sorted(visible, key=lambda skill: (not skill.available, skill.name))

    def set_skill_state(self, actor: Actor, skill_id: str, enabled: bool | None) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            skill = self._skills(conn).get(skill_id)
            if enabled is None:
                if skill and skill.owner_id == actor.id:
                    raise ValueError("Use the switch to disable an owned skill")
                packs, loose = self._layout(conn, actor.id)
                for pack in packs:
                    if skill_id in pack.skill_ids:
                        pack.skill_ids.remove(skill_id)
                        self._save_pack(conn, actor.id, pack)
                self._save_order(conn, actor.id, packs, [key for key in loose if key != skill_id])
                conn.execute("DELETE FROM account_skills WHERE account_id=? AND skill_id=?", (actor.id, skill_id))
                return
            if not skill or (not skill.global_visible and skill.owner_id != actor.id):
                raise PermissionError("Skill is unavailable")
            conn.execute("INSERT INTO account_skills VALUES (?, ?, ?) "
                         "ON CONFLICT(account_id, skill_id) DO UPDATE SET enabled=excluded.enabled",
                         (actor.id, skill_id, int(enabled)))

    def set_global_skill_enabled(self, skill_id: str, enabled: bool) -> None:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            skill = self._skills(conn).get(skill_id)
            if not skill or not skill.global_visible:
                raise ValueError("Global Skill is unavailable")
            if enabled != skill.globally_enabled:
                skill = skill.model_copy(update={"globally_enabled": enabled, "revision": skill.revision + 1})
                conn.execute("UPDATE skills SET body=? WHERE id=?", (skill.model_dump_json(), skill_id))

    def active_skills(self, actor: Actor, skill_ids: list[str] | None = None) -> list[AccountSkill]:
        selected = set(skill_ids) if skill_ids is not None else None
        return [skill for skill in self.list_skills(actor)
                if skill.available and skill.globally_enabled and (skill.enabled if selected is None else skill.id in selected)]
