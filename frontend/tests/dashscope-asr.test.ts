import assert from "node:assert/strict"
import test from "node:test"
import { asrOptions, dashScopeASR } from "../src/components/llm-provider/dashscope-asr.ts"

test("ASR dropdown falls back to the right protocol and retains an existing selection", () => {
  for (const mode of ["file", "realtime"] as const) {
    const { recommended, fallback } = dashScopeASR[mode]
    const prior = recommended.replace("3.1", "3.0")
    assert.equal(recommended.endsWith(mode === "file" ? "-filetrans" : "-streaming"), true)
    assert.deepEqual(asrOptions(mode, "", []).map(o => o.value), [recommended, fallback])
    assert.deepEqual(asrOptions(mode, prior, [recommended, fallback, "snapshot"]).map(o => o.value),
      [recommended, fallback, "snapshot", prior])
  }
})
