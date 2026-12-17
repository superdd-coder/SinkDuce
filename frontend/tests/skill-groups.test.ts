import assert from "node:assert/strict"
import { test } from "node:test"
import { groupSections, dropMove } from "../src/lib/skill-groups.ts"

const skills = ["one", "two", "three", "four"].map(id => ({ id, name:id, available:true, joined:true, description:"" }))
const workspace = {
  skills, ungrouped_skill_ids:["four","two"],
  skill_packs:[{ id:"g", name:"Palette", skill_ids:["three","one"] }, { id:"h", name:"Other", skill_ids:[] }],
}

test("an imported group replaces duplicate rows and follows saved order, including empty groups", () => {
  const rows = groupSections(workspace, "")
  assert.deepEqual(rows.map(r => r.skills.map(s => s.id)), [["three","one"],[],["four","two"]])
  assert.deepEqual(groupSections(workspace, "ONE").map(r => r.skills.map(s => s.id)), [["one"]])
  assert.deepEqual(groupSections(workspace, "palette")[0].skills.map(s => s.id), ["three","one"])
  assert.equal(groupSections(workspace, "missing").length, 0)
})

test("only joined skills appear, including new ones missing from older saved orders", () => {
  const state = { ...workspace, skills: [...skills, {id:"new",joined:true}, {id:"outside",joined:false}] }
  assert.deepEqual(groupSections(state,"").at(-1)?.skills.map(s => s.id), ["four","two","new"])
})

test("move between groups, reorder within a group, return to ungrouped, and reorder whole groups", () => {
  const rows = groupSections(workspace, "")
  assert.deepEqual(dropMove(rows,"s:one","g:h"), {kind:"skill", id:"one", group_id:"h"})
  assert.deepEqual(dropMove(rows,"s:one","loose"), {kind:"skill", id:"one", group_id:null})
  assert.deepEqual(dropMove(rows,"s:three","s:one"), {kind:"skill", id:"three", group_id:"g",target_id:"one",after:true})
  assert.deepEqual(dropMove(rows,"s:two","s:one"), {kind:"skill", id:"two",group_id:"g",target_id:"one",after:false})
  assert.deepEqual(dropMove(rows,"g:g","g:h"), {kind:"group",id:"g",target_id:"h",after:true})
  assert.equal(dropMove(rows,"g:g","s:three"), null)
  assert.equal(dropMove(rows,"s:one","s:one"), null)
  assert.equal(dropMove(rows,"s:two","g:missing"), null)
})
