import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUp, Bot, Globe, Paperclip, RotateCcw, Square } from "lucide-react"
import { confirmWebSearch, discardAgentPreview, getPreviewFile, iterateSessionSse, previewAgent, uploadPreviewFile,
  type AgentDraft, type ChatAttachment, type PreviewLine } from "@/api/client"
import { GeneratedFileCards } from "@/components/chat/generated-file-cards"
import { newId } from "@/lib/uuid"
import { mergeGeneratedFiles, type GeneratedFile } from "@/lib/generated-files"
import { Button } from "@/components/ui/button"
import { HelpHint } from "@/components/shared/help-hint"
import { Textarea } from "@/components/ui/textarea"
import { FilePickerButton } from "./file-picker-button"
import { useT } from "@/i18n/use-t"

export function AgentPreview({ draft, agentId, disabled, canSearch }: { canSearch: boolean; draft: AgentDraft; agentId?: string; disabled: boolean }) {
  const t = useT()
  const [lines, setLines] = useState<PreviewLine[]>([])
  const [input, setInput] = useState("")
  const [running, setRunning] = useState(false)
  const [web, setWeb] = useState(false)
  const [tools, setTools] = useState<string[]>([])
  const [files, setFiles] = useState<GeneratedFile[]>([])
  const [attachments, setAttachments] = useState<ChatAttachment[]>([])
  const [uploading, setUploading] = useState(false)
  const previewId = useRef<string | null>(null)
  const [error, setError] = useState("")
  const [confirmation, setConfirmation] = useState<{ id: string; query: string }>()
  const controller = useRef<AbortController | null>(null)
  const logRef = useRef<HTMLDivElement>(null)
  const followLog = useRef(true)

  useEffect(() => () => {
    controller.current?.abort()
    if (previewId.current) void discardAgentPreview(previewId.current).catch(() => {})
  }, [])
  useEffect(() => {
    const log = logRef.current
    if (log && followLog.current) log.scrollTop = log.scrollHeight
  }, [lines, confirmation, files, tools, error])

  function sessionId() {
    previewId.current ??= newId().replaceAll("-", "")
    return previewId.current
  }

  async function upload(file: File) {
    const id = sessionId()
    setUploading(true)
    setError("")
    try {
      const attachment = await uploadPreviewFile(id, file)
      if (previewId.current !== id) return
      if (attachment.status !== "ready") throw new Error(attachment.error || t("agentWorkspace.previewFailed"))
      setAttachments(previous => [...previous, attachment])
    } catch (problem) {
      if (previewId.current === id) setError(problem instanceof Error ? problem.message : t("agentWorkspace.previewFailed"))
    } finally {
      if (previewId.current === id) setUploading(false)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const message = input.trim()
    if (disabled || running || uploading || !message) return
    followLog.current = true
    const stream = new AbortController()
    controller.current = stream
    setRunning(true)
    setError("")
    setTools([])
    setInput("")
    const user: PreviewLine = { role: "user", content: message }
    const history = lines.filter(line => line.content.trim()).slice(-12)
    const thread = [...lines, user]
    setLines(thread)
    let answer = ""
    let turnFiles: GeneratedFile[] = []
    try {
      const response = await previewAgent(agentId ? { agent_id: agentId } : { draft },
        message, history, canSearch && web, stream.signal, sessionId(), attachments.map(file => file.id))
      if (!response.ok || !response.body) {
        const payload = await response.json().catch(() => null)
        throw new Error(typeof payload?.detail === "string" ? payload.detail : t("agentWorkspace.previewFailed"))
      }
      setAttachments([])
      for await (const { event: name, data } of iterateSessionSse(response.body)) {
        if (stream.signal.aborted) break
        if (name === "token" && typeof data.content === "string") {
          answer += data.content
          setLines([...thread, { role: "assistant", content: answer }])
        }
        if (name === "file_output" || name === "done") {
          turnFiles = mergeGeneratedFiles(turnFiles, data.file_changes)
        }
        if (name === "tool_result" && typeof data.tool === "string") {
          const label = data.tool === "run_python_analysis" ? t("agentWorkspace.feature.code") : data.tool.replaceAll("_", " ")
          setTools(current => current.includes(label) ? current : [...current, label])
        }
        if (name === "web_search_confirm" && typeof data.confirm_id === "string") {
          setConfirmation({ id: data.confirm_id, query: String(data.query ?? "") })
        }
        if (name === "error") throw new Error(String(data.content ?? t("agentWorkspace.previewFailed")))
      }
    } catch (problem) {
      if (!stream.signal.aborted) setError(problem instanceof Error ? problem.message : t("agentWorkspace.previewFailed"))
    } finally {
      if (controller.current === stream) {
        if (turnFiles.length) setFiles(current => mergeGeneratedFiles(current, turnFiles))
        setRunning(false)
        setConfirmation(undefined)
      }
    }
  }

  async function decide(approved: boolean) {
    if (!confirmation) return
    try {
      await confirmWebSearch(confirmation.id, approved)
      setConfirmation(undefined)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("agentWorkspace.previewFailed"))
    }
  }

  function reset() {
    controller.current?.abort()
    controller.current = null
    const previous = previewId.current
    previewId.current = null
    if (previous) void discardAgentPreview(previous).catch(() => {})
    setInput("")
    setWeb(false)
    setFiles([])
    setAttachments([])
    setUploading(false)
    setRunning(false)
    setLines([])
    setTools([])
    setError("")
    setConfirmation(undefined)
  }

  return <section className="sd-agent-preview" aria-label={t("agentWorkspace.preview")}>
    <header className="pm-settings-card-head sd-agent-preview-head">
      <h2 className="pm-settings-subhead">{t("agentWorkspace.preview")}
        <HelpHint label={t("agentWorkspace.preview")}>{t(agentId ? "agentWorkspace.previewSaved" : "agentWorkspace.previewDraft")}</HelpHint>
      </h2>
      <Button variant="ghost" size="icon" onClick={reset} title={t("agentWorkspace.reset")} aria-label={t("agentWorkspace.reset")}>
        <RotateCcw size={16} />
      </Button>
    </header>
    <div ref={logRef} className="sd-agent-preview-log" role="log" tabIndex={0} aria-live="polite"
      onScroll={({ currentTarget: log }) => {
        followLog.current = log.scrollHeight - log.scrollTop - log.clientHeight < 32
      }}>
      {!lines.length && !error && <div className="sd-agent-empty">
        <Bot size={26}/>
        {draft.name.trim() && <strong>{draft.name}</strong>}
        <p>{disabled ? t("agentWorkspace.needsSetup") : draft.description || t("agentWorkspace.tryPrompt")}</p>
      </div>}
      {lines.map((line, index) => line.role === "user"
        ? <div className="pm-chat-msg pm-chat-msg--user sd-agent-preview-line" key={index}>
            <div className="pm-chat-msg-user-body"><p>{line.content}</p></div>
          </div>
        : <div className="pm-chat-msg pm-chat-msg--assistant sd-agent-preview-line" key={index}>{line.content}</div>)}
      <GeneratedFileCards files={files} download={getPreviewFile} />
      {!!tools.length && <p className="sd-agent-preview-tools">{t("agentWorkspace.toolsUsed")} {tools.join(" · ")}</p>}
      {confirmation && <div className="sd-agent-preview-confirm">
        <p>{t("agentWorkspace.confirmSearch")} {confirmation.query}</p>
        <Button variant="outline" size="sm" onClick={() => void decide(false)}>{t("agentWorkspace.decline")}</Button>
        <Button size="sm" onClick={() => void decide(true)}>{t("agentWorkspace.allow")}</Button>
      </div>}
      {error && <p role="alert" className="sd-agent-error">{error}</p>}
    </div>
    <form className="sd-agent-preview-form" onSubmit={submit}>
      {!!attachments.length && <p className="sd-agent-muted">{attachments.map(file => file.filename).join(" · ")}</p>}
      <Textarea aria-label={t("agentWorkspace.message")} value={input} onChange={event => setInput(event.target.value)}
        placeholder={t("agentWorkspace.message")} rows={2} maxLength={16000} onKeyDown={event => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            if (!disabled && !uploading && !running && input.trim()) event.currentTarget.form?.requestSubmit()
          }
        }} />
      <div className="sd-agent-preview-controls">
        <FilePickerButton label={t("agentWorkspace.attachFile")} icon={<Paperclip />} iconOnly
          disabled={uploading || running} onSelect={([file]) => void upload(file)} />
        {canSearch && <Button type="button" size="icon-sm" variant={web ? "secondary" : "ghost"}
          aria-label={t("agentWorkspace.webSearch")} aria-pressed={web} title={t("agentWorkspace.webSearch")}
          onClick={() => setWeb(!web)}><Globe /></Button>}
        {running
          ? <Button type="button" size="icon-sm" variant="outline" className="ms-auto" onClick={() => controller.current?.abort()}
              aria-label={t("agentWorkspace.stop")}><Square /></Button>
          : <Button type="submit" size="icon-sm" className="ms-auto" disabled={disabled || uploading || !input.trim()}
              aria-label={t("agentWorkspace.send")}><ArrowUp /></Button>}
      </div>
    </form>
  </section>
}
