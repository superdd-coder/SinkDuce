import type { DiscoverableSkill } from "../api/agent-workspace"

export interface SlashToken {
  start: number
  end: number
  query: string
}

// Only complete a standalone token ending at the caret. Ignore URLs and paths.
export function slashAt(input: string, caret: number): SlashToken | null {
  if (caret < input.length && !/\s/.test(input[caret])) return null
  const match = /(?:^|\s)\/([\p{L}\p{M}\p{N}-]{0,64})$/u.exec(input.slice(0, caret))
  if (!match) return null
  return { start: caret - match[1].length - 1, end: caret, query: match[1] }
}

const prefix = /^\s*(?:[$/][a-z0-9]+(?:-[a-z0-9]+)*(?:\s+|$))*/

export function skillPrefixes(input: string) {
  const commands = input.match(prefix)![0].trim()
  return commands ? [...new Set(commands.split(/\s+/).map(token => token.slice(1)))] : []
}

// The server reads explicit commands at the start of the message. A slash
// typed later is a shortcut: remove that token and keep editing at its position.
export function insertSkill(input: string, name: string, token: SlashToken | null) {
  const before = token ? input.slice(0, token.start) : input
  const after = token ? input.slice(token.end) : ""
  const rest = before + (before.endsWith(" ") && after.startsWith(" ") ? after.slice(1) : after)
  const leading = rest.match(prefix)![0]
  const commands = leading.trim().split(/\s+/).filter(Boolean)
  if (!skillPrefixes(rest).includes(name)) commands.push("/" + name)
  const head = commands.join(" ") + " "
  const text = head + rest.slice(leading.length)
  return { text, caret: token ? head.length + Math.max(0, before.length - leading.length) : text.length }
}

export function skillOptions(skills: DiscoverableSkill[], query: string, selected: string[]) {
  const needle = query.toLowerCase()
  const counts = new Map<string, number>()
  for (const { name } of skills) counts.set(name, (counts.get(name) ?? 0) + 1)
  return skills
    .filter(skill => skill.name.includes(needle) || skill.description.toLowerCase().includes(needle))
    .map(skill => ({
      ...skill,
      rank: skill.name === needle ? 0 : skill.name.startsWith(needle) ? 1 : skill.name.includes(needle) ? 2 : 3,
      ambiguous: counts.get(skill.name)! > 1,
      selected: selected.includes(skill.name),
      disabled: selected.length >= 5 || selected.includes(skill.name) || counts.get(skill.name)! > 1,
    }))
    .sort((a, b) => a.rank - b.rank)
}

// A trailing space commits the last command in an editable draft. In a sent
// message the end of the string is also a valid boundary.
export function splitSkillMessage(text: string, editing = false) {
  const leading = text.match(editing ? /^\s*(?:[$/][a-z0-9]+(?:-[a-z0-9]+)*\s+)+/ : prefix)?.[0] ?? ""
  const names = skillPrefixes(leading)
  return { names, body: names.length ? text.slice(leading.length) : text }
}

export function skillMessage(names: string[], body: string) {
  return names.map(name => "/" + name + " ").join("") + body
}
