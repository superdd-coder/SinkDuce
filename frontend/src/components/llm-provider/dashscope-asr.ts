export const dashScopeASR = {
  file: { recommended: "qwen-audio-3.1-asr-flash-filetrans", fallback: "fun-asr" },
  realtime: { recommended: "qwen-audio-3.1-asr-flash-streaming", fallback: "fun-asr-realtime" },
}

export function asrOptions(mode: keyof typeof dashScopeASR, current: string, ids: string[]) {
  const { recommended, fallback } = dashScopeASR[mode]
  return [...new Set([recommended, fallback, ...ids, current].filter(Boolean))]
    .map(value => ({ value, label: value }))
}
