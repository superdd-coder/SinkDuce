import { apiFetch, parseApiErrorBody, request } from "./http"

export type AgentScope = "private" | "global" | "roles"

export interface AgentDraft {
  name: string
  description: string
  provider_id: string
  model: string
  instructions: string
  scope: AgentScope
  role_ids: string[]
  skill_ids: string[]
  tool_ids: string[]
}

export interface AgentPreset extends AgentDraft {
  id: string
  owner_id: string
  revision: number
}

export interface SkillDraft {
  name: string
  description: string
  body: string
  global_visible: boolean
  resources?: Record<string, string>
  package_paths?: string[]
  globally_enabled?: boolean
  requires_scripts?: boolean
  ignored_files?: string[]
}

export interface AccountSkill extends SkillDraft {
  id: string
  owner_id: string
  revision: number
  available: boolean
  enabled: boolean
  joined: boolean
}

export interface SkillPack {
  id: string
  name: string
  skill_ids: string[]
}

export interface ImportedSkills {
  skills: AccountSkill[]
  pack: SkillPack | null
}

export type DiscoverableSkill = Pick<AccountSkill, "id" | "name" | "description">

export interface AgentTool {
  id: string
  feature_id: string | null
  description: string
  enabled: boolean
  available: boolean
}

export interface AgentWorkspace {
  account_id: string
  can_publish: boolean
  can_manage_shared: boolean
  agents: AgentPreset[]
  skills: AccountSkill[]
  skill_packs: SkillPack[]
  ungrouped_skill_ids?: string[]
  roles: { id: string; name: string }[]
  tools: AgentTool[]
}

export type PreviewLine = { role: "user" | "assistant"; content: string }

const endpoint = "/agent-workspace"
const agentPath = (id: string) => `${endpoint}/agents/${encodeURIComponent(id)}`
const skillPath = (id: string) => `${endpoint}/skills/${encodeURIComponent(id)}`
const json = (method: "POST" | "PUT", body: object) => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
})

export const getAgentWorkspace = () => request<AgentWorkspace>(endpoint)
export const listAgentPresets = () => request<AgentPreset[]>(`${endpoint}/agents`)
export const saveAgentPreset = (draft: AgentDraft, existing?: AgentPreset, publishSkills = false) =>
  request<AgentPreset>(existing ? agentPath(existing.id) : `${endpoint}/agents`, json(existing ? "PUT" : "POST", {
    ...draft, publish_skills: publishSkills, expected_revision: existing?.revision,
  }))
export const archiveAgentPreset = (id: string) => request<void>(agentPath(id), { method: "DELETE" })
export const saveWorkspaceSkill = (draft: SkillDraft, id?: string) =>
  request<AccountSkill>(id ? skillPath(id) : `${endpoint}/skills`, json(id ? "PUT" : "POST", draft))
export const importWorkspaceSkill = (markdown: string) =>
  request<AccountSkill>(`${endpoint}/skills/import`, json("POST", { markdown }))
const bundleQuery = (name: string) => new URLSearchParams({ bundle: "true", name: name.slice(0, 100) })

export async function importSkillArchive(file: File): Promise<ImportedSkills> {
  const response = await apiFetch(`${endpoint}/skills/import-archive?${bundleQuery(file.name.replace(/\.zip$/i, ""))}`, {
    method: "POST", headers: { "Content-Type": "application/zip" }, body: file,
  })
  if (!response.ok) throw parseApiErrorBody(response.status, await response.text())
  return response.json()
}

export async function importSkillFolder(files: File[]) {
  const form = new FormData()
  const visible = files.map(file => ({ file, path: file.webkitRelativePath || file.name }))
    .filter(({ path }) => !path.split("/").some(part => part.startsWith(".") || part === "__MACOSX"))
  const manifests = new Set(visible.filter(({ file, path }) => /^skill\.md$/i.test(file.name)
    && !path.split("/").slice(0, -1).some(part => ["scripts", "references", "assets"].includes(part)))
    .map(({ path }) => path.slice(0, path.lastIndexOf("/") + 1)))
  for (const { file, path } of visible) {
    const parts = path.split("/")
    let index = parts.length - 1
    while (index >= 0 && !manifests.has(parts.slice(0, index).join("/") + (index ? "/" : ""))) index--
    if (index < 0) continue
    const section = parts[index]
    if (index === parts.length - 1 && /^skill\.md$/i.test(file.name)) {
      form.append("files", file, path)
    } else if (section === "scripts" || section === "references" || section === "assets") {
      form.append("files", file, path)
    }
  }
  const name = files[0]?.webkitRelativePath.split("/")[0] || "Imported Skills"
  return request<ImportedSkills>(`${endpoint}/skills/import-folder?${bundleQuery(name)}`, { method: "POST", body: form })
}

export interface SkillMove {
  kind: "group" | "skill"
  id: string
  group_id?: string | null
  target_id?: string
  after?: boolean
}
const groupPath = (id: string) => `${endpoint}/skill-packs/${encodeURIComponent(id)}`
export const createSkillGroup = (name: string) =>
  request<SkillPack>(`${endpoint}/skill-packs`, json("POST", { name }))
export const renameSkillGroup = (id: string, name: string) =>
  request<SkillPack>(groupPath(id), json("PUT", { name }))
export const dissolveSkillGroup = (id: string) =>
  request<void>(groupPath(id), { method: "DELETE" })
export const moveSkillItem = (move: SkillMove) =>
  request<void>(`${endpoint}/skill-order`, json("PUT", move))

export const setSkillPackEnabled = (id: string, enabled: boolean) =>
  request<void>(`${groupPath(id)}/account`, json("PUT", { enabled }))

export const discoverChatSkills = (agentId: string | null) =>
  request<DiscoverableSkill[]>(`${endpoint}/skill-discovery${agentId ? `?agent_id=${encodeURIComponent(agentId)}` : ""}`)

export const setGlobalSkillEnabled = (id: string, enabled: boolean) =>
  request<void>(`${skillPath(id)}/global`, json("PUT", { enabled }))
export const setAccountSkill = (id: string, enabled: boolean | null) =>
  request<void>(`${skillPath(id)}/account`, json("PUT", { enabled }))
export const getGlobalAgentTools = () => request<AgentWorkspace["tools"]>("/config/agent-tools")
export const setGlobalAgentTools = (disabled: string[]) =>
  request("/config", json("PUT", { section: "agent_tools", data: { disabled } }))

export const previewAgent = (
  selection: { draft: AgentDraft } | { agent_id: string }, message: string,
  history: PreviewLine[], webSearch: boolean, signal: AbortSignal, previewId: string, attachmentIds: string[],
) => apiFetch(`${endpoint}/preview`, {
  ...json("POST", { ...selection, message, history, web_search_enabled: webSearch, preview_id: previewId, attachment_ids: attachmentIds }), signal,
})

const previewPath = (id: string) => `${endpoint}/previews/${encodeURIComponent(id)}`

export async function uploadPreviewFile(id: string, file: File) {
  const form = new FormData()
  form.append("file", file)
  return request<import("./chat-attachments").ChatAttachment>(`${previewPath(id)}/attachments`, { method: "POST", body: form })
}

export const discardAgentPreview = (id: string) => request<void>(previewPath(id), { method: "DELETE" })

export async function getPreviewFile(id: string, fileId: string): Promise<Blob> {
  const response = await apiFetch(`${previewPath(id)}/files/${encodeURIComponent(fileId)}`)
  if (!response.ok) throw parseApiErrorBody(response.status, await response.text())
  return response.blob()
}
