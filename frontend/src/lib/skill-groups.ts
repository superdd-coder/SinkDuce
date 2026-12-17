import type { AccountSkill, AgentWorkspace, SkillMove, SkillPack } from "../api/agent-workspace"

export interface SkillSection {
  group: SkillPack | null
  skills: AccountSkill[]
}

export function groupSections(workspace: AgentWorkspace, search: string): SkillSection[] {
  const query = search.trim().toLowerCase()
  const remaining = new Map(workspace.skills.filter(s => s.joined).map(s => [s.id, s]))
  const take = (ids: string[]) => ids.flatMap(id => {
    const skill = remaining.get(id)
    remaining.delete(id)
    return skill ? [skill] : []
  })
  const sections: SkillSection[] = (workspace.skill_packs ?? []).map(group => ({ group, skills: take(group.skill_ids) }))
  const loose = [...take(workspace.ungrouped_skill_ids ?? []), ...remaining.values()]
  if (loose.length || sections.length) sections.push({ group: null, skills: loose })
  if (!query) return sections
  return sections.flatMap(section => {
    if (section.group?.name.toLowerCase().includes(query)) return [section]
    const skills = section.skills.filter(skill => skill.available &&
      [skill.name, skill.description].some(text => text.toLowerCase().includes(query)))
    return skills.length ? [{ ...section, skills }] : []
  })
}

export function sectionKey(section: SkillSection) {
  return section.group ? "g:" + section.group.id : "loose"
}

// Dropping on a header appends. Dropping on a peer exchanges positions
// relative to the direction of travel, including the first and last row.
export function dropMove(rows: SkillSection[], active: string, over: string): SkillMove | null {
  if (active === over) return null
  const find = (key: string) => rows.findIndex(row =>
    sectionKey(row) === key || row.skills.some(skill => "s:" + skill.id === key))
  const from = find(active), to = find(over)
  if (from < 0 || to < 0) return null
  const id = active.slice(2)
  const group = rows[to].group
  if (active.startsWith("g:")) {
    if (!group || from === to) return null
    return { kind: "group", id, target_id: group.id, after: from < to }
  }
  if (!active.startsWith("s:")) return null
  const move: SkillMove = { kind: "skill", id, group_id: group?.id ?? null }
  if (over.startsWith("s:")) {
    const target_id = over.slice(2)
    const keys = rows[to].skills.map(s => s.id)
    return { ...move, target_id, after: from === to && keys.indexOf(id) < keys.indexOf(target_id) }
  }
  return move
}
