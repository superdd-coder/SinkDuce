import type { TranscriptSegment } from "../api/meeting"

type FinalCaption = TranscriptSegment & { key: string }

// Wait only for the translation tail, independently of the meeting summary.
// A disconnect or an older server without the acknowledgement keeps the draft.
export function finishTranslation(
  socket: EventTarget & { send: (data: string) => void },
  onFinal: (caption: FinalCaption) => void,
  timeoutMs = 6500,
): Promise<void> {
  return new Promise(resolve => {
    function finish() {
      clearTimeout(timeout)
      socket.removeEventListener("close", finish)
      socket.removeEventListener("message", receive)
      resolve()
    }
    function receive(event: Event) {
      let data
      try { data = JSON.parse((event as MessageEvent).data) } catch { return }
      if (data?.type === "translation_flushed") finish()
      if (data?.type === "transcript" && data.is_final && data.key) onFinal(data)
    }
    const timeout = setTimeout(finish, timeoutMs)
    socket.addEventListener("message", receive)
    socket.addEventListener("close", finish)
    try { socket.send(JSON.stringify({ action: "stop" })) } catch { finish() }
  })
}
