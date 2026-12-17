"""Configuration and account-facing records for agents and skills."""
from io import BytesIO
from pathlib import PurePosixPath
from stat import S_ISLNK
from typing import Literal
from zipfile import BadZipFile, ZipFile

import yaml
from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator


class AgentDraft(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=600)
    provider_id: str = Field(min_length=1, max_length=200)
    model: str = Field(min_length=1, max_length=200)
    instructions: str = Field(default="", max_length=16_000)
    scope: Literal["private", "global", "roles"] = "private"
    role_ids: list[str] = Field(default_factory=list, max_length=100)
    skill_ids: list[str] = Field(default_factory=list, max_length=50)
    tool_ids: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("name", "provider_id", "model", mode="before")
    @classmethod
    def strip_required(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_scope(self):
        if self.scope == "roles" and not self.role_ids:
            raise ValueError("Choose at least one role")
        if self.scope != "roles" and self.role_ids:
            raise ValueError("Role IDs are only valid for role-based sharing")
        for ids in (self.role_ids, self.skill_ids, self.tool_ids):
            if len(ids) != len(set(ids)):
                raise ValueError("Choose distinct IDs")
        return self


class AgentRecord(AgentDraft):
    id: str
    owner_id: str
    revision: int
    archived: bool = False


class AgentSave(AgentDraft):
    publish_skills: bool = False
    expected_revision: int | None = Field(default=None, ge=1)


MAX_SKILL_ARCHIVE_BYTES = 16 * 1024**2
_BINARY_RESOURCES = {".xlsx", ".xltx", ".docx", ".dotx", ".pptx", ".potx", ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".gif", ".ttf", ".otf"}
MAX_SKILL_FILES = 256
MAX_PACK_SKILLS = 24
_TEXT_RESOURCES = {".md", ".txt", ".json", ".csv", ".tsv", ".yaml", ".yml"}


def _safe_skill_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (not path.parts or path.is_absolute() or ".." in path.parts or "\\" in value or
            ":" in value or len(value) > 180 or any(ord(char) < 32 for char in value)):
        raise ValueError("Invalid skill resource path")
    return path


class MissingSkillMetadata(ValueError):
    """A plain Markdown document can be used as an editable draft."""


class SkillDraft(BaseModel):
    _files: dict[str, bytes] = PrivateAttr(default_factory=dict)
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: str = Field(min_length=1, max_length=1024)
    body: str = Field(min_length=1, max_length=40_000)
    global_visible: bool = False
    resources: dict[str, str] = Field(default_factory=dict, max_length=30)
    requires_scripts: bool = False
    ignored_files: list[str] = Field(default_factory=list, max_length=MAX_SKILL_FILES)

    @field_validator("resources")
    @classmethod
    def validate_resources(cls, resources):
        if sum(len(value.encode("utf-8")) for value in resources.values()) > 512 * 1024:
            raise ValueError("Skill resources exceed the size limit")
        for name, value in resources.items():
            path = _safe_skill_path(name)
            if (path.as_posix() != name or len(path.parts) < 2 or
                    path.parts[0] not in {"references", "assets"} or path.suffix.lower() not in _TEXT_RESOURCES or
                    len(value.encode("utf-8")) > 48_000):
                raise ValueError("Invalid skill resource path or size")
        return resources

    @classmethod
    def from_markdown(cls, markdown: str):
        if len(markdown) > 44_000:
            raise ValueError("SKILL.md exceeds the character limit")
        lines = markdown.lstrip("\ufeff").lstrip().splitlines()
        if not lines or lines[0].strip() != "---":
            raise MissingSkillMetadata("Choose a SKILL.md with a YAML header containing name and description")
        try:
            end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
            if end == len(lines):
                raise ValueError("Missing YAML closing delimiter")
            # Only scalar fields are needed. BaseLoader avoids expanding typed
            # YAML values, and metadata is never passed to the model verbatim.
            if end > 60 or sum(len(line) for line in lines[1:end]) > 6000:
                raise ValueError("Skill metadata exceeds the limit")
            metadata = yaml.load("\n".join(lines[1:end]), Loader=yaml.BaseLoader)
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError("Invalid SKILL.md metadata") from exc
        if not isinstance(metadata, dict):
            raise ValueError("Invalid SKILL.md metadata")
        return cls(name=metadata.get("name"), description=metadata.get("description"),
                   body="\n".join(lines[end + 1:]).strip())

    @classmethod
    def _from_package(cls, entries, read_bytes, *, root=None):
        if root is None:
            roots = [path for path in entries if path.name.lower() == "skill.md" and len(path.parts) <= 2]
            if len(roots) != 1:
                raise ValueError("Choose one skill folder or ZIP containing SKILL.md at its root")
            root = roots[0]
        manifest = read_bytes(root)
        if len(manifest) > 48_000:
            raise ValueError("SKILL.md exceeds the 48 KB limit")
        draft = cls.from_markdown(manifest.decode("utf-8-sig"))
        files = {}
        resources = {}
        ignored = []
        scripts = False
        text_bytes = 0
        for path in entries:
            if path == root:
                continue
            try:
                relative = path.relative_to(root.parent)
            except ValueError as exc:
                raise ValueError("Skill resource path leaves its package") from exc
            section = relative.parts[0]
            if len(relative.parts) < 2 or section not in {"scripts", "references", "assets"}:
                continue
            name = relative.as_posix()
            suffix = relative.suffix.lower()
            scripts |= section == "scripts"
            supported = _TEXT_RESOURCES | ({".py"} if section == "scripts" else _BINARY_RESOURCES)
            if suffix not in supported:
                ignored.append(name)
                continue
            data = read_bytes(path)
            if not data and section == "scripts":
                continue
            if not data and suffix in _BINARY_RESOURCES:
                ignored.append(name)
                continue
            if (section != "scripts" and suffix in _TEXT_RESOURCES and len(data) <= 48_000
                    and len(resources) < 30 and text_bytes + len(data) <= 512 * 1024):
                resources[name] = data.decode("utf-8-sig")
                text_bytes += len(data)
            else:
                files[name] = data
        result = cls(**{**draft.model_dump(), "resources": resources,
                        "requires_scripts": scripts, "ignored_files": sorted(ignored)})
        result._files = files
        return result

    @classmethod
    def _discover_package(cls, entries, read_bytes):
        roots = sorted(path for path in entries if path.name.lower() == "skill.md" and (
            not any(part in {"references", "assets", "scripts", "__MACOSX"} or part.startswith(".")
                    for part in path.parent.parts)
        ))
        if not roots:
            raise ValueError("No SKILL.md files were found in the selected folder or ZIP")
        if len(roots) > MAX_PACK_SKILLS or len({root.parent for root in roots}) != len(roots):
            raise ValueError("The skill pack contains too many skills or duplicate manifests")
        by_directory = {root.parent: root for root in roots}
        members = {root: [] for root in roots}
        for path in entries:
            for directory in path.parents:
                if directory in by_directory:
                    members[by_directory[directory]].append(path)
                    break
        return [cls._from_package(members[root], read_bytes, root=root) for root in roots]

    @classmethod
    def from_folder(cls, files, *, bundle=False):
        entries = {}
        for name, source in files:
            path = _safe_skill_path(name)
            if path in entries:
                raise ValueError("Duplicate skill resource path")
            entries[path] = source
        if len(entries) > MAX_SKILL_FILES:
            raise ValueError("Skill folder exceeds the file count limit")
        try:
            parse = cls._discover_package if bundle else cls._from_package
            total = 0

            def read_bytes(path):
                nonlocal total
                data = entries[path].read(MAX_SKILL_ARCHIVE_BYTES - total + 1)
                total += len(data)
                if total > MAX_SKILL_ARCHIVE_BYTES:
                    raise ValueError("Skill folder exceeds the upload limit")
                return data

            return parse(entries, read_bytes)
        except UnicodeError as exc:
            raise ValueError("Save SKILL.md and its text resources as UTF-8") from exc

    @classmethod
    def from_archive(cls, data: bytes, *, bundle=False):
        if len(data) > MAX_SKILL_ARCHIVE_BYTES:
            raise ValueError("Skill archive exceeds the upload limit")
        try:
            with ZipFile(BytesIO(data)) as archive:
                files = archive.infolist()
                if len(files) > MAX_SKILL_FILES or sum(info.file_size for info in files) > MAX_SKILL_ARCHIVE_BYTES:
                    raise ValueError("Skill archive exceeds the unpacked size or file count limit")
                entries = {}
                for info in files:
                    path = _safe_skill_path(info.filename)
                    if S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1 or path in entries:
                        raise ValueError("Invalid, duplicate, or encrypted skill archive entry")
                    if not info.is_dir() and not any(part.startswith(".") or part == "__MACOSX" for part in path.parts):
                        entries[path] = info

                def read_bytes(path):
                    with archive.open(entries[path]) as stream:
                        return stream.read()

                parse = cls._discover_package if bundle else cls._from_package
                return parse(entries, read_bytes)
        except (BadZipFile, UnicodeError, NotImplementedError, RuntimeError, OSError) as exc:
            raise ValueError("Invalid skill archive or text encoding") from exc


class SkillGroupName(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class SkillMove(BaseModel):
    kind: Literal["skill", "group"]
    id: str = Field(min_length=1, max_length=100)
    group_id: str | None = Field(default=None, min_length=1, max_length=100)
    target_id: str | None = Field(default=None, min_length=1, max_length=100)
    after: bool = False


class SkillPack(BaseModel):
    id: str
    name: str
    skill_ids: list[str]


class SkillRecord(SkillDraft):
    globally_enabled: bool = True
    package_paths: list[str] = Field(default_factory=list)
    id: str
    owner_id: str
    revision: int


class AccountSkill(SkillRecord):
    available: bool = True
    joined: bool = False
    enabled: bool = False


class PreviewLine(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=16_000)


class PreviewRequest(BaseModel):
    preview_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)
    draft: AgentDraft | None = None
    agent_id: str | None = None
    message: str = Field(min_length=1, max_length=16_000)
    history: list[PreviewLine] = Field(default_factory=list, max_length=12)
    web_search_enabled: bool = False
