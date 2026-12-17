import test from "node:test"
import assert from "node:assert/strict"
import { LIVE_TRANSLATE_MODELS, DEFAULT_LIVE_TRANSLATE_MODEL } from "../src/components/llm-provider/live-translate-models.ts"

test("new translation providers use 3.8 and older selections stay available", () => {
  assert.equal(DEFAULT_LIVE_TRANSLATE_MODEL, "qwen3.8-livetranslate-flash-realtime")
  assert.deepEqual(LIVE_TRANSLATE_MODELS.map(m => m.value), [
    DEFAULT_LIVE_TRANSLATE_MODEL, "qwen3.5-livetranslate-flash-realtime", "qwen3-livetranslate-flash-realtime",
  ])
})

import { finishTranslation } from "../src/hooks/finish-translation.ts"

test("stop waits for the paired translation and keeps the last draft on disconnect", async () => {
  for (const end of ["ack", "close", "timeout"]) {
    const socket = new EventTarget()
    const message = (data: unknown) => socket.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(data) }))
    const sent: string[] = []
    const ws = Object.assign(socket, { send: (s: string) => sent.push(s) })
    const saved: string[] = []
    const done = finishTranslation(ws, event => saved.push(event.translation ?? ""), 50)
    assert.equal(JSON.parse(sent[0]).action, "stop")
    message({ type: "transcript", key: "one", is_final: false, translation: "draft" })
    if (end === "ack") {
      message({ type: "transcript", key: "one", is_final: true, translation: "final" })
      message({ type: "translation_flushed" })
    } else if (end === "close") socket.dispatchEvent(new Event("close"))
    await done
    message({ type: "transcript", key: "one", is_final: true, translation: "late" })
    assert.deepEqual(saved, end === "ack" ? ["final"] : [])
  }
})
