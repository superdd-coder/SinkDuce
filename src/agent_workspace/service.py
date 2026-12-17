"""Resolve model and tool authority for one chat turn."""
from dataclasses import dataclass, field, replace
import json
import re

from src.agent_workspace.models import AgentDraft, AgentRecord, AccountSkill
from src.agent_workspace.store import WorkspaceStore
from src.config import get_config, get_data_dir
from src.identity.actor import Actor
from src.prompts import (
    AGENT_PREVIEW_RULES, BUILTIN_AGENT_SKILLS, CHAT_EXPLICIT_SKILLS, CHAT_SKILL_CATALOG, CUSTOM_AGENT_INSTRUCTIONS, LOAD_AGENT_SKILL_TOOL,
)

LOAD_SKILL = LOAD_AGENT_SKILL_TOOL["function"]["name"]
_SKILL_MENTION = re.compile(r"[$/]([a-z0-9]+(?:-[a-z0-9]+)*)(?=\s|$)")
PREVIEW_WRITES = frozenset({
    "create_note", "update_note", "create_todo", "update_todo", "delete_todo",
    "revise_report",
})
PREVIEW_READS = frozenset({
    LOAD_SKILL, "request_web_search", "search_knowledge_base", "lookup_collection", "list_collections",
    "get_collection", "list_library_tree", "list_folders", "list_files", "get_file",
    "list_file_versions", "get_timeline", "list_chains", "get_chain", "get_node", "list_groups",
    "list_documents", "get_document_text", "get_file_chunks", "get_collection_summary",
    "get_doc_summary", "get_conflicts", "list_todos", "list_notes", "get_note", "get_report",
    "create_report", "update_report", "generate_office_file",
    "list_conversation_files", "run_python_analysis", "publish_analysis_files",
    "list_meeting_catalog", "lookup_meeting_transcript", "read_meeting_summary",
    "list_chat_attachments", "read_chat_attachment", "search_chat_attachment",
})


def workspace_store() -> WorkspaceStore:
    return WorkspaceStore(get_data_dir() / "agent_workspace.db")


def seed_builtin_skills(store: WorkspaceStore) -> None:
    store.seed_skills(BUILTIN_AGENT_SKILLS)


def disabled_tools() -> set[str]:
    return set(get_config().agent_disabled_tool_ids)


def tool_catalog() -> dict[str, str]:
    from src.chatbox.query_tools import tools_for_mode, build_request_web_search_tool
    from src.prompts import CHAT_ANALYSIS_TOOLS, CHAT_ATTACHMENT_TOOLS, CHAT_REPORT_TOOLS, GENERATE_OFFICE_FILE_TOOL
    from src.identity import set_actor, reset_actor, system_actor

    # The catalog describes registered capabilities, independent of the
    # requesting account. Both tool exposure and dispatch enforce actual ACLs.
    token = set_actor(system_actor())
    try:
        tools = [*tools_for_mode("agentic"), *tools_for_mode("direct"),
                 *CHAT_ATTACHMENT_TOOLS, *CHAT_REPORT_TOOLS, GENERATE_OFFICE_FILE_TOOL, *CHAT_ANALYSIS_TOOLS,
                 build_request_web_search_tool(web_search_enabled=True)]
        return {tool["function"]["name"]: tool["function"]["description"] for tool in tools}
    finally:
        reset_actor(token)


# Keep the feature grouping independent of permission checks. A legacy Agent's
# exact tool selection remains in effect until its owner changes a feature.
_FEATURE_TOOLS = {
    "knowledge": {
        "search_knowledge_base", "lookup_collection", "list_collections", "get_collection",
        "list_library_tree", "list_folders", "list_files", "get_file", "list_file_versions",
        "get_timeline", "list_chains", "get_chain", "get_node", "list_groups",
        "list_documents", "get_document_text", "get_file_chunks", "get_collection_summary",
        "get_doc_summary", "get_conflicts",
    },
    "web": {"request_web_search"},
    "attachments": {"list_chat_attachments", "read_chat_attachment", "search_chat_attachment"},
    "documents": {"create_report", "get_report", "update_report", "revise_report", "generate_office_file"},
    "code": {"list_conversation_files", "run_python_analysis", "publish_analysis_files"},
    "meetings": {"list_meeting_catalog", "lookup_meeting_transcript", "read_meeting_summary"},
    "notes": {"create_note", "list_notes", "get_note", "update_note"},
    "tasks": {"list_todos", "create_todo", "update_todo", "delete_todo"},
}
_TOOL_FEATURE = {tool: feature for feature, tools in _FEATURE_TOOLS.items() for tool in tools}


def tool_statuses() -> list[dict]:
    from src.analysis_workspace.service import ANALYSIS_TOOL_NAMES, socket_path

    disabled = disabled_tools()
    analysis = socket_path() is not None
    return [
        {"id": key, "feature_id": _TOOL_FEATURE.get(key), "description": description, "enabled": key not in disabled,
         "available": analysis or key not in ANALYSIS_TOOL_NAMES}
        for key, description in tool_catalog().items()
    ]


def resolve_provider(draft: AgentDraft):
    from src.providers.llm import create_llm_for_provider
    provider = next((item for item in get_config().llm.providers if item.id == draft.provider_id), None)
    if provider is None:
        raise ValueError("The agent's model provider is unavailable")
    models = provider.selected_models or [provider.model]
    if draft.model not in models or (
        provider.function_call_model_ids and draft.model not in provider.function_call_model_ids
    ):
        raise ValueError("Choose an available model with tool calling")
    return create_llm_for_provider(provider, model=draft.model)


@dataclass
class AgentRuntime:
    store: WorkspaceStore
    actor: Actor
    preset: AgentDraft | None = None
    preview: bool = False
    skills: dict[str, AccountSkill] = field(init=False)
    loaded: set[str] = field(default_factory=set, init=False)

    def __post_init__(self):
        selected = self.preset.skill_ids if self.preset is not None else None
        self.skills = {skill.id: skill for skill in self.store.active_skills(self.actor, selected)} \
            if self.store.path.is_file() else {}

    def accessible(self) -> bool:
        if not isinstance(self.preset, AgentRecord):
            return True
        current = self.store.get_agent(self.actor, self.preset.id)
        return current is not None and (
            current.revision == self.preset.revision
        )

    def _selected(self, name: str, disabled: set[str]) -> bool:
        if name in disabled or (self.preview and name not in PREVIEW_READS and name not in PREVIEW_WRITES):
            return False
        if name == LOAD_SKILL:
            return bool(self.skills)
        return self.preset is None or name in self.preset.tool_ids

    def allows(self, name: str) -> bool:
        return self.accessible() and self._selected(name, disabled_tools())

    def filter_tools(self, tools: list[dict]) -> list[dict]:
        if not self.accessible():
            return []
        disabled = disabled_tools()
        return [tool for tool in tools if self._selected(tool["function"]["name"], disabled)]

    def filter_history(self, history: list) -> list:
        disabled = disabled_tools()
        result = []
        allowed = set()
        for message in history:
            metadata = message.metadata or {}
            if message.role == "assistant" and isinstance(metadata.get("tool_calls"), list):
                calls = [call for call in metadata["tool_calls"]
                         if (name := call.get("function", {}).get("name")) != LOAD_SKILL
                         and self._selected(name, disabled)]
                allowed.update(call.get("id") for call in calls)
                if calls:
                    result.append(replace(message, metadata={**metadata, "tool_calls": calls}))
            elif message.role != "tool" or metadata.get("tool_call_id") in allowed:
                result.append(message)
        return result

    def prompt(self) -> str:
        parts = []
        if self.preset and self.preset.instructions:
            parts.append(CUSTOM_AGENT_INSTRUCTIONS.format(instructions=self.preset.instructions))
        if self.skills and self.allows(LOAD_SKILL):
            catalog = self.skill_catalog()
            parts.append(CHAT_SKILL_CATALOG.format(skills=json.dumps(catalog, ensure_ascii=False)))
        if self.preview:
            parts.append(AGENT_PREVIEW_RULES)
        return "\n\n".join(parts)

    def skill_catalog(self) -> list[dict[str, str]]:
        if not self.allows(LOAD_SKILL):
            return []
        return [{"id": skill.id, "name": skill.name, "description": skill.description}
                for skill in self.skills.values()]

    def resolve_requested(self, message: str) -> list[str]:
        requested = []
        remaining = message.lstrip()
        while match := _SKILL_MENTION.match(remaining):
            name = match.group(1)
            candidates = [skill.id for skill in self.skills.values() if skill.name == name]
            if len(candidates) != 1 or not self.allows(LOAD_SKILL):
                if len(candidates) > 1:
                    raise ValueError(f"More than one enabled Skill is named {match.group(0)}. Choose a unique name.")
                raise ValueError(f"Skill {match.group(0)} is unavailable. Check the current model or Agent’s skills.")
            if candidates[0] not in requested:
                requested.append(candidates[0])
            if len(requested) > 5:
                raise ValueError("Choose up to five explicit Skills in a message.")
            remaining = remaining[match.end():].lstrip()
        return requested

    def explicit_context(self, requested: list[str]) -> str:
        if not requested:
            return ""
        loaded = [json.loads(self.read_skill({"skill_id": skill_id})) for skill_id in requested]
        if any("error" in data for data in loaded):
            raise ValueError("A requested Skill has become unavailable.")
        return CHAT_EXPLICIT_SKILLS.format(skills=json.dumps(loaded, ensure_ascii=False))

    def current_skills(self):
        if not self.skills or not self.allows(LOAD_SKILL):
            return {}
        selected = self.preset.skill_ids if self.preset is not None else None
        return {skill.id: skill for skill in self.store.active_skills(self.actor, selected)
                if skill.id in self.skills and skill.revision == self.skills[skill.id].revision}

    def check_loaded(self):
        if self.loaded and not self.loaded.issubset(self.current_skills()):
            raise PermissionError("A loaded Skill changed or access was revoked. Start a new turn.")

    def read_skill(self, args: dict) -> str:
        from src.analysis_workspace.service import RUN_PYTHON, socket_path

        skill_id = args.get("skill_id") if isinstance(args, dict) else None
        if not isinstance(skill_id, str) or skill_id not in self.current_skills():
            return json.dumps({"error": "Skill is unavailable in this turn"})
        skill = self.skills[skill_id]
        resource = args.get("resource")
        if resource is not None:
            if not isinstance(resource, str) or resource not in skill.resources:
                return json.dumps({"error": "Only listed text resources can be read directly"})
            self.loaded.add(skill_id)
            return json.dumps({"path": resource, "content": skill.resources[resource]}, ensure_ascii=False)
        self.loaded.add(skill_id)
        executable = self.allows(RUN_PYTHON) and socket_path() is not None
        return json.dumps({
            "name": skill.name, "revision": skill.revision, "instructions": skill.body,
            "resources": sorted(skill.resources), "workspace_files": skill.package_paths,
            "workspace_root": f"/inputs/skills/{skill.id}" if executable else None,
            "scripts_available": executable and any(path.startswith("scripts/") and path.endswith(".py")
                                                     for path in skill.package_paths),
        }, ensure_ascii=False)
