import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"

test("the agent workspace uses the shared navigation and settings controls", async () => {
  const source = await readFile(new URL("../src/components/agent-workspace/agent-workspace-view.tsx", import.meta.url), "utf8")
  for (const control of ["TabsList", "TabsTrigger", "DropdownSelect", "Input", "Textarea", "FieldLabel", "SettingsSwitch", "DialogContent"]) {
    assert.match(source, new RegExp(`<${control}\\b`))
  }
  assert.doesNotMatch(source, /<select\b|window\.confirm\(/)
  assert.match(source, /pm-stage pm-float-surface/)
  assert.match(source, /pm-chat-stage-title/)
})

test("the Agent preview uses the shared chat bubble and attachment button", async () => {
  const source = await readFile(new URL("../src/components/agent-workspace/agent-preview.tsx", import.meta.url), "utf8")
  assert.match(source, /pm-chat-msg-user-body/)
  assert.match(source, /<FilePickerButton\b/)
  assert.match(source, /<Textarea\b/)
})

test("skill imports use compact controls with descriptive labels", async () => {
  const source = await readFile(new URL("../src/components/agent-workspace/agent-workspace-view.tsx", import.meta.url), "utf8")
  const picker = await readFile(new URL("../src/components/agent-workspace/file-picker-button.tsx", import.meta.url), "utf8")
  for (const action of ["importSkill", "importFolder"]) {
    const button = source.split(`<FilePickerButton label={t("agentWorkspace.${action}")}`)[1]?.split("onSelect=")[0]
    assert.match(button ?? "", /iconOnly/)
  }
  assert.match(picker, /aria-label=\{iconOnly \? label/)
})

test("preview updates scroll the log without moving the Agent form", async () => {
  const preview = await readFile(new URL("../src/components/agent-workspace/agent-preview.tsx", import.meta.url), "utf8")
  assert.match(preview, /log\.scrollTop = log\.scrollHeight/)
  assert.doesNotMatch(preview, /scrollIntoView/)
})

test("Agent permissions use the same selection rows and marks as SinkDuce menus", async () => {
  const source = await readFile(new URL("../src/components/agent-workspace/agent-workspace-view.tsx", import.meta.url), "utf8")
  const menu = await readFile(new URL("../src/components/ui/menu.tsx", import.meta.url), "utf8")
  const editor = source.split("function AgentEditor")[1].split("function SkillEditor")[0]
  assert.doesNotMatch(editor, /type="checkbox"|pm-settings-check/)
  assert.equal([...editor.matchAll(/<AgentOption\b/g)].length, 3)
  assert.match(source, /<MenuItem[^>]+role="checkbox"[^>]+aria-checked=/)
  assert.match(source, /<MenuCheck checked=\{checked\} mixed=\{mixed\}/)
  assert.match(menu, /mixed \? <Minus/)
})

test("Agent Skill options show their name and description in separate single-line columns", async () => {
  const directory = new URL("../src/components/agent-workspace/", import.meta.url)
  const source = await readFile(new URL("agent-workspace-view.tsx", directory), "utf8")
  const styles = await readFile(new URL("agent-workspace.css", directory), "utf8")
  const options = source.split("listedSkills.map")[1].split("!listedSkills.length")[0]
  assert.match(options, /sd-agent-skill-option-name/)
  assert.match(options, /sd-agent-skill-option-description/)
  assert.match(options, /skill\.description/)
  assert.match(styles, /\.sd-agent-skill-options\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/)
  assert.match(styles, /\.sd-agent-skill-option-text\s*\{[^}]*grid-template-columns:\s*min\(10rem, 40%\) minmax\(0, 1fr\)/)
  assert.match(styles, /\.sd-agent-skill-option-text > span\s*\{[^}]*text-overflow:\s*ellipsis;[^}]*white-space:\s*nowrap/)
})

test("the catalog separates personal membership from public visibility and searches only visible fields", async () => {
  const { catalogRows } = await import("../src/lib/agent-catalog.ts")
  const workspace = {
    account_id: "a",
    agents: [{ name: "Atlas", model: "small", owner_id: "a" }, { name: "Beta", model: "large", owner_id: "b" }],
    skills: [
      { available: true, joined: true, global_visible: true, name: "colors", description: "Palette" },
      { available: true, joined: true, global_visible: false, name: "ink" },
      { available: true, joined: false, global_visible: true, name: "mix" },
      { available: false, joined: true, global_visible: false, name: "hidden" },
    ],
  }
  assert.deepEqual(catalogRows(workspace, "mine", "  SMALL ").agents, workspace.agents.slice(0, 1))
  assert.deepEqual(catalogRows(workspace, "shared", "").agents, workspace.agents.slice(1))
  assert.equal(catalogRows(workspace, "skills", "").skills.length, 3)
  assert.deepEqual(catalogRows(workspace, "global", "").skills.map(s => s.name), ["colors", "mix"])
  assert.equal(catalogRows(workspace, "global", "palette").skills.length, 1)
  assert.equal(catalogRows(workspace, "skills", "hidden").skills.length, 0)
})

test("global features use the settings rows and an explicit save without an inner scroller", async () => {
  const source = await readFile(new URL("../src/components/llm-provider/global-agent-tools-settings.tsx", import.meta.url), "utf8")
  assert.match(source, /pm-settings-adv-row-text/)
  assert.match(source, /<HelpHint/)
  assert.match(source, /setGlobalAgentTools\(disabled\)/)
  assert.doesNotMatch(source, /<details|max-h-72|overflow-auto/)
})

test("opening an agent in chat starts a fresh session before selecting its saved configuration", async () => {
  const source = await readFile(new URL("../src/components/agent-workspace/agent-workspace-view.tsx", import.meta.url), "utf8")
  assert.match(source, /await .*initSession\(\)[\s\S]*setActiveAgentId\(id\)[\s\S]*setSidebarView\("chat"\)/)
})

test("bulk selection respects search, retains hidden choices and never enables a disabled skill", async () => {
  const { skillChoices } = await import("../src/lib/agent-catalog.ts")
  const rows = [
    { id: "a", available: true, name: "brush", description: "Paint" },
    { id: "b", available: true, name: "ink", description: "Draw" },
    { id: "c", available: true, name: "paint", description: "", globally_enabled: false },
    { id: "d", available: false, name: "paint", description: "" },
  ]
  const filtered = skillChoices(rows, ["b"], "paint")
  assert.deepEqual(filtered.all, ["b", "a"])
  assert.deepEqual(filtered.listed.map(s => s.id), ["a"])
  assert.deepEqual(skillChoices(rows, ["a", "b"], "paint").cleared, ["b"])
  assert.deepEqual(skillChoices(rows, ["a", "missing"], "").cleared, [])
})

test("models with matching names remain distinct, filtered by tool support", async () => {
  const { agentModels } = await import("../src/lib/agent-catalog.ts")
  const choices = agentModels([
    { id: "one", model: "alpha" },
    { id: "two", selected_models: ["alpha", "beta"], function_call_model_ids: ["alpha"] },
  ])
  assert.deepEqual(choices.map(item => item.model), ["alpha", "alpha"])
  assert.notEqual(choices[0].value, choices[1].value)
})
