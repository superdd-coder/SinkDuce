import type { LLMProvider } from "../api/config"
import type { AccountSkill, AgentWorkspace } from "../api/agent-workspace"

export type Shelf = "all" | "mine" | "shared" | "skills" | "global"

export function catalogRows(workspace: AgentWorkspace, shelf: Shelf, search: string) {
  const query = search.trim().toLowerCase()
  const matches = (...fields: string[]) => !query || fields.some(field => field?.toLowerCase().includes(query))
  const isSkills = shelf === "skills" || shelf === "global"
  const agents = isSkills ? [] : workspace.agents.filter(agent =>
    (shelf === "all" || (shelf === "mine") === (agent.owner_id === workspace.account_id)) &&
    matches(agent.name, agent.description, agent.model))
  const skills = !isSkills ? [] : workspace.skills.filter(skill =>
    (shelf === "skills" ? skill.joined : skill.global_visible) &&
    (!query || (skill.available && matches(skill.name, skill.description))))
  return { agents, skills, isSkills }
}

// Keep the configured provider as part of the identity when names overlap.
export function agentModels(providers: readonly LLMProvider[]) {
  return providers.flatMap(provider =>
    (provider.selected_models?.length ? provider.selected_models : [provider.model])
      .filter(model => model && (!provider.function_call_model_ids?.length || provider.function_call_model_ids.includes(model)))
      .map(model => ({
        provider_id: provider.id, model, label: model,
        detail: provider.name || provider.id, value: JSON.stringify([provider.id, model]),
      })))
}

export function skillChoices(skills: AccountSkill[], selected: string[], search: string) {
  const query = search.trim().toLowerCase()
  const selectable = (skill: AccountSkill) => skill.available && skill.globally_enabled !== false
  const listed = skills.filter(skill =>
    (selectable(skill) || selected.includes(skill.id)) &&
    (!query || (skill.available && [skill.name, skill.description].some(field => field.toLowerCase().includes(query)))))
  const ids = new Set(listed.map(skill => skill.id))
  return {
    listed,
    all: [...new Set([...selected, ...listed.filter(selectable).map(skill => skill.id)])],
    cleared: query ? selected.filter(id => !ids.has(id)) : [],
  }
}
