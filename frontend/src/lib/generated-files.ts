export interface GeneratedFile {
  id: string
  session_id: string
  filename: string
  size: number
  created_at: string
}

export function mergeGeneratedFiles(existing: GeneratedFile[] = [], incoming: unknown): GeneratedFile[] {
  const merged = new Map(existing.map(file => [file.id, file]))
  if (Array.isArray(incoming)) {
    for (const file of incoming) {
      if (file && typeof file.id === "string" && typeof file.filename === "string" &&
          typeof file.session_id === "string" && typeof file.size === "number") merged.set(file.id, file)
    }
  }
  return [...merged.values()]
}
