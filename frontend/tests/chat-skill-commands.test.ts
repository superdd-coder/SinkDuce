import { test } from "node:test"
import assert from "node:assert/strict"
import { slashAt, insertSkill, skillOptions, skillPrefixes } from "../src/lib/chat-skill-commands.ts"

test("slash completion uses the caret, leaving paths, ratios and URLs alone", () => {
  assert.deepEqual(slashAt("/", 1), { start: 0, end: 1, query: "" })
  assert.deepEqual(slashAt("绘制 /调色 图", 6), { start: 3, end: 6, query: "调色" })
  for (const text of ["2/3", "https://example.test", "/tmp/test", "//", "x/y", "/sample "]) {
    assert.equal(slashAt(text, text.length), null)
  }
  assert.equal(slashAt("/tmp/test", 4), null)
})

test("selection inserts a leading command, keeps draft text and restores the caret", () => {
  const text = "draw /pa now"
  assert.deepEqual(insertSkill(text, "paint", slashAt(text, 8)), { text: "/paint draw now", caret: 12 })
  assert.deepEqual(insertSkill("/pa", "paint", slashAt("/pa", 3)), { text: "/paint ", caret: 7 })
  assert.deepEqual(insertSkill("/ink /p", "paint", slashAt("/ink /p", 7)), { text: "/ink /paint ", caret: 12 })
  assert.equal(insertSkill("$ink /i", "ink", slashAt("$ink /i", 7)).text, "$ink ")
  assert.equal(insertSkill("draw", "ink", null).text, "/ink draw")
  assert.deepEqual(skillPrefixes(" /ink $paint /ink draw /other"), ["ink", "paint"])
})

test("rank exact names first, search descriptions and block ambiguous and already selected names", () => {
  const skills = ["blue-ink", "ink", "tint", "tint"].map((name, i) => ({name, id: String(i), description:i===2 ? "着色" : "Sample"}))
  assert.equal(skillOptions(skills, "INK", [])[0].name, "ink")
  assert.equal(skillOptions(skills, "着色", [])[0].disabled, true)
  assert.equal(skillOptions(skills, "blue", ["blue-ink"])[0].disabled, true)
  assert.ok(skillOptions(skills, "", ["a","b","c","d","e"]).every(item => item.disabled))
})

test("completed commands become links, partial commands stay editable, and prose keeps its whitespace", async () => {
  const { splitSkillMessage, skillMessage } = await import("../src/lib/chat-skill-commands.ts")
  assert.deepEqual(splitSkillMessage("/ink /pa", true), { names: ["ink"], body: "/pa" })
  assert.deepEqual(splitSkillMessage("/ink /pa"), { names: ["ink", "pa"], body: "" })
  assert.deepEqual(splitSkillMessage(" /ink $blue-ink draw\nnow"), { names:["ink","blue-ink"], body:"draw\nnow" })
  assert.deepEqual(splitSkillMessage("  draw /ink"), { names:[], body:"  draw /ink" })
  assert.equal(skillMessage(["ink"], "draw now"), "/ink draw now")
})
