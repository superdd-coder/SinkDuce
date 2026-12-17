export const DEFAULT_LIVE_TRANSLATE_MODEL = "qwen3.8-livetranslate-flash-realtime"

export const LIVE_TRANSLATE_MODELS = [
  DEFAULT_LIVE_TRANSLATE_MODEL,
  "qwen3.5-livetranslate-flash-realtime",
  "qwen3-livetranslate-flash-realtime",
].map(value => ({ value, label: value }))
