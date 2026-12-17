import { DEFAULT_LIVE_TRANSLATE_MODEL, LIVE_TRANSLATE_MODELS } from "./live-translate-models"
import { DashScopeModelSelect } from "./dashscope-model-select"
import { dashScopeASR } from "./dashscope-asr"
import { GlobalAgentToolsSettings } from "./global-agent-tools-settings"
import { HelpHint } from "@/components/shared/help-hint"
import { useEffect, useRef, useState, type CSSProperties } from "react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Combobox } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogKicker,
  DialogTitle,
} from "@/components/ui/dialog"
import { FieldLabel } from "@/components/ui/field-label"
import { Plus, Star, Pencil, Trash2, Plug, Loader2, Eye, EyeOff, Zap, Download, RefreshCw, Sparkles, MessageSquare, ChevronRight } from "lucide-react"
import { DropdownSelect } from "@/components/ui/dropdown-select"
import { cn } from "@/lib/utils"
import { useAppStore } from "@/stores/app-store"
import { useShallow } from "zustand/react/shallow"
import {
  getLLMProviders, type LLMProvider,
  getEmbeddingProviders, createEmbeddingProvider, updateEmbeddingProvider,
  deleteEmbeddingProvider, getEmbeddingProviderImpact, testEmbeddingProvider, setDefaultEmbeddingProvider,
  OPENAI_EMBEDDING_BASE_URL, type EmbeddingProvider,
  getRerankProviders, createRerankProvider, updateRerankProvider,
  deleteRerankProvider, testRerankProvider, setDefaultRerankProvider,
  type RerankProvider,
  getFileTranscriptionProviders, createFileTranscriptionProvider, updateFileTranscriptionProvider,
  deleteFileTranscriptionProvider, setActiveFileTranscriptionProvider, testFileTranscriptionProvider,
  getRealtimeTranscriptionProviders, createRealtimeTranscriptionProvider, updateRealtimeTranscriptionProvider,
  deleteRealtimeTranscriptionProvider, setActiveRealtimeTranscriptionProvider,
  testRealtimeTranscriptionProvider, getActiveProviderInfo,
  type TranscriptionProvider, type LanguageHintOption,
  getConfig, updateConfig, toggleModelLoad, getModelState, getModelStatus, getAvailableModels,
  deleteLocalModels,
  type ModelStatus,
} from "@/api/client"
import { isLocalSourceActive } from "@/api/origin"
import { useProviderTypes } from "@/hooks/use-provider-types"
import { toast } from "sonner"
import { desktopShellAvailable, restartDesktopApp } from "@/lib/desktop-restart"
import { getShellSettings, patchShellSettings } from "@/api/shell-settings"
import { ProviderCard } from "./provider-card"
import type { OneshotSlotSnapshot } from "./oneshot-slots"
import { AddProviderDialog } from "./add-provider-dialog"
import { LocalModelCard } from "./local-model-card"
import { ConnectionInfoCard } from "./connection-info-card"
import { PairingCard } from "./pairing-card"
import { SettingsSwitch } from "./settings-switch"
import { AccentThemeCard } from "./accent-theme-card"
import type { LoadDetail, LoadState } from "./local-model-card"
import { ModelDownloadDialog } from "@/components/model-download-dialog"
import { HotWordsManager } from "./hot-words-manager"
import { PeopleManager } from "./people-manager"
import { PermissionManagerDialog } from "#edition/permission-manager"
import { PermissionEntry } from "#edition/permission-entry"
import { getIdentityMe, type IdentityMe } from "@/api/client"
import { OneShotDashscopeDialog } from "./oneshot-dashscope-dialog"
import { OneShotOpenRouterDialog } from "./oneshot-openrouter-dialog"
import { useT } from "@/i18n/use-t"

const LOCAL_MODEL_BUNDLES = [
  {
    id: "file",
    modelIds: ["transcription", "vad", "speaker", "punc"] as const,
  },
  {
    id: "realtime",
    modelIds: ["realtime"] as const,
  },
] as const

const LOCAL_MODEL_IDS = LOCAL_MODEL_BUNDLES.flatMap((b) => [...b.modelIds])

function InterfaceLanguageCard() {
  const t = useT()
  const locale = useAppStore((s) => s.locale)
  const setLocale = useAppStore((s) => s.setLocale)
  return (
    <section className="pm-settings-section">
      <div className="pm-settings-card">
        <div className="pm-settings-card-head">
          <div className="pm-settings-card-head-text min-w-0">
            <h2 className="pm-settings-card-kicker">{t("settings.interfaceLanguage")}<HelpHint label={t("settings.interfaceLanguage")}>{t("settings.interfaceLanguageHelp")}</HelpHint></h2>
          </div>
          <DropdownSelect
            value={locale}
            onChange={(v) => setLocale(v === "zh-CN" ? "zh-CN" : "en")}
            options={[
              { value: "en", label: t("settings.langEn") },
              { value: "zh-CN", label: t("settings.langZhCN") },
            ]}
          />
        </div>
      </div>
    </section>
  )
}

// OpenRouter transcription models suitable for long audio (file transcription)
const OPENROUTER_TRANSCRIPTION_MODELS = [
  { value: "openai/whisper-large-v3-turbo", label: "OpenAI: Whisper Large V3 Turbo" },
  { value: "openai/whisper-large-v3", label: "OpenAI: Whisper Large V3" },
  { value: "openai/whisper-1", label: "OpenAI: Whisper V1" },
  { value: "openai/gpt-4o-transcribe", label: "OpenAI: GPT-4o Transcribe" },
  { value: "openai/gpt-4o-mini-transcribe", label: "OpenAI: GPT-4o Mini Transcribe" },
  { value: "google/chirp-3", label: "Google: Chirp 3" },
  { value: "nvidia/parakeet-tdt-0.6b-v3", label: "NVIDIA: Parakeet TDT 0.6B V3" },
  { value: "microsoft/mai-transcribe-1.5", label: "Microsoft: MAI Transcribe 1.5" },
  { value: "mistralai/voxtral-mini-transcribe", label: "Mistral: Voxtral Mini Transcribe" },
]

// ── Generic provider card for embedding/rerank ──

interface SimpleProviderCardProps<T extends { id: string; name: string; provider: string; model: string; base_url: string; is_default: boolean }> {
  provider: T
  readOnly?: boolean
  subtitle?: string
  onEdit: (p: T) => void
  onRefresh: () => void
  onTest: (id: string) => Promise<{ success: boolean; error?: string }>
  deleteImpact?: typeof getEmbeddingProviderImpact
  onDelete: (id: string) => Promise<{ message?: string; error?: string }>
  onSetDefault: (id: string) => Promise<{ message?: string; error?: string }>
}

function SimpleProviderCard<T extends { id: string; name: string; provider: string; model: string; base_url: string; is_default: boolean }>({
  provider, readOnly = false, subtitle, onEdit, onRefresh, onTest, onDelete, onSetDefault, deleteImpact,
}: SimpleProviderCardProps<T>) {
  const t = useT()
  const [testing, setTesting] = useState(false)
  const [status, setStatus] = useState<"unknown" | "ready" | "error">("unknown")

  const [impact, setImpact] = useState<Awaited<ReturnType<typeof getEmbeddingProviderImpact>> | null>(null)
  const [checking, setChecking] = useState(false)

  const reviewDelete = async () => {
    if (!deleteImpact) return handleDelete()
    setChecking(true)
    try { setImpact(await deleteImpact(provider.id)) }
    catch { toast.error(t("settings.impactFailed")) }
    finally { setChecking(false) }
  }

  const statusClass =
    status === "ready" ? "is-ready" : status === "error" ? "is-error" : ""

  const handleTest = async () => {
    setTesting(true)
    try {
      const res = await onTest(provider.id)
      setStatus(res.success ? "ready" : "error")
      if (res.success) toast.success(t("settings.connectionOk", { name: provider.name }))
      else toast.error(t("settings.connectionFailed", { name: provider.name, error: res.error || t("errors.connection_failed") }))
    } catch {
      setStatus("error")
      toast.error(t("settings.testFailed"))
    } finally {
      setTesting(false)
    }
  }

  const handleDelete = async () => {
    try {
      const res = await onDelete(provider.id)
      if (res.error) toast.error(res.error)
      else {
        toast.success(
          res.message || t("settings.providerDeleted", { name: provider.name || t("common.unnamed") }),
        )
        setImpact(null)
        onRefresh()
      }
    } catch { toast.error(t("settings.deleteFailed")) }
  }

  const handleSetDefault = async () => {
    try {
      const res = await onSetDefault(provider.id)
      if (res.error) toast.error(res.error)
      else {
        toast.success(
          res.message || t("settings.providerSetDefault", { name: provider.name || t("common.unnamed") }),
        )
        onRefresh()
      }
    } catch { toast.error(t("settings.failedSetDefault")) }
  }

  return (
    <div className="pm-settings-provider-card">
      <div className="pm-settings-provider-top">
        <div className="pm-settings-provider-name-row">
          <span className="pm-settings-provider-name">{provider.name || t("common.unnamed")}</span>
          <span className={cn("pm-settings-status-dot", statusClass)} aria-hidden />
        </div>
        {provider.is_default && (
          <Badge variant="default" className="shrink-0">
            {t("common.default")}
          </Badge>
        )}
      </div>
      <p className="pm-settings-provider-meta">{provider.model || ""}</p>
      {subtitle ? <p className="pm-settings-provider-meta">{subtitle}</p> : null}
      <p className="pm-settings-provider-meta" title={provider.base_url || undefined}>
        {provider.base_url || ""}
      </p>
      <div className="pm-settings-provider-actions">
        <Button variant="ghost" size="sm" onClick={handleTest} disabled={testing}>
          {testing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plug className="h-3 w-3" />}
          {t("common.test")}
        </Button>
        <Button variant="ghost" size="sm" onClick={handleSetDefault} disabled={readOnly || provider.is_default}>
          <Star className="h-3 w-3" />
          {t("common.default")}
        </Button>
        <Button variant="secondary" size="sm" onClick={() => onEdit(provider)} disabled={readOnly}>
          <Pencil className="h-3 w-3" />
          {t("common.edit")}
        </Button>
        <Button variant="destructive" size="sm" disabled={readOnly || checking} onClick={() => void reviewDelete()}>
          <Trash2 className="h-3 w-3" />
          {t("common.delete")}
        </Button>
      </div>
      {impact && <Dialog open onOpenChange={open => { if (!open) setImpact(null) }}>
        <DialogContent className="pm-dialog max-w-md"><DialogHeader>
          <DialogTitle>{t("settings.deleteEmbeddingTitle", {model: provider.name || provider.model})}</DialogTitle>
          <DialogDescription>{t(impact.last_model ? "settings.lastEmbeddingImpact" : "settings.meetingEmbeddingImpact")}</DialogDescription>
        </DialogHeader>
        {impact.collections.length > 0 && <div>
          <p>{t("settings.libraryEmbeddingImpact")}</p>
          <ul className="max-h-48 overflow-y-auto list-disc pl-5">{impact.collections.map(c => <li key={c.id}>{c.name}</li>)}</ul>
        </div>}
        <DialogFooter>
          <Button variant="secondary" onClick={() => setImpact(null)}>{t("common.cancel")}</Button>
          <Button variant="destructive" onClick={() => void handleDelete()}>{t("common.delete")}</Button>
        </DialogFooter></DialogContent>
      </Dialog>}
    </div>
  )
}

// SettingsSwitch 已抽到 ./settings-switch（远程模式极简设置页共用同一份）。

// ── Generic provider dialog for embedding/rerank ──

interface FieldDef {
  dashscopeMode?: keyof typeof dashScopeASR
  key: string
  label: string
  type?: string
  placeholder?: string
  options?: { value: string; label: string }[]
}

interface SimpleProviderDialogProps<T extends { id: string }> {
  open: boolean
  provider: T | null
  title: string
  /** Green dialog kicker — model type: LLM · Embedding · Rerank · Transcription … */
  kicker?: string
  fields: FieldDef[]
  getTransFields?: (form: Record<string, string>) => FieldDef[]
  defaults: Record<string, unknown>
  onOpenChange: (open: boolean) => void
  onSaved: () => void
  onCreate: (data: Record<string, unknown>) => Promise<T>
  onUpdate: (id: string, data: Record<string, unknown>) => Promise<T>
  checkboxField?: string
  checkboxLabel?: string
  modelFetchSection?: string  // "embedding" or "rerank" — enables fetch+dropdown for model field
  renderExtra?: (form: Record<string, string>, set: (k: string, v: string) => void) => React.ReactNode
}

function SimpleProviderDialog<T extends { id: string }>({
  open, provider, title, kicker, fields, getTransFields, defaults, onOpenChange, onSaved, onCreate, onUpdate,
  checkboxField = "is_default", checkboxLabel,
  modelFetchSection, renderExtra,
}: SimpleProviderDialogProps<T>) {
  const t = useT()
  const resolvedCheckboxLabel = checkboxLabel ?? t("settings.setAsDefault")
  const [form, setForm] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [showApiKey, setShowApiKey] = useState(false)
  const [fetchingModels, setFetchingModels] = useState(false)
  const [availableModels, setAvailableModels] = useState<string[]>([])

  // Resolve fields dynamically if getTransFields is provided
  const resolvedFields = getTransFields ? getTransFields(form) : fields

  useEffect(() => {
    if (!open) return
    const source = provider as Record<string, unknown> | null
    const adapter = String(source?.adapter ?? defaults.adapter ?? "")
    const initialFields = getTransFields ? getTransFields({ adapter }) : fields
    const init: Record<string, string> = {}
    init[checkboxField] = String(source?.[checkboxField] ?? defaults[checkboxField] ?? false)
    init.keep_dialect = String(source?.keep_dialect ?? false)
    for (const f of initialFields) {
      init[f.key] = String(source?.[f.key] ?? defaults[f.key] ?? "")
      if (f.dashscopeMode && !init[f.key]) {
        const models = dashScopeASR[f.dashscopeMode]
        init[f.key] = provider ? models.fallback : models.recommended
      }
    }
    setForm(init)
    setShowApiKey(false)
    setAvailableModels([])
  }, [provider, open])

  const set = (key: string, value: string) => setForm(prev => {
    if (key === "adapter" && getTransFields && prev.adapter !== value) {
      // No cross-provider credentials or stale model IDs on adapter changes.
      const next: Record<string, string> = { name: prev.name, adapter: value, [checkboxField]: prev[checkboxField] }
      for (const f of getTransFields(next)) {
        next[f.key] ??= f.dashscopeMode ? dashScopeASR[f.dashscopeMode].recommended : String(defaults[f.key] ?? "")
      }
      return next
    }
    return { ...prev, [key]: value }
  })
  const openAIEmbedding = modelFetchSection === "embedding" && form.provider === "openai"
  const modelBaseUrl = form.base_url?.trim() || (openAIEmbedding ? OPENAI_EMBEDDING_BASE_URL : "")

  const fetchModels = async () => {
    if (!modelBaseUrl) {
      toast.error(t("settings.enterBaseUrlFirst"))
      return
    }
    if (!modelFetchSection) return
    setFetchingModels(true)
    try {
      const res = await getAvailableModels(modelFetchSection, {
        base_url: modelBaseUrl,
        api_key: form.api_key || undefined,
        provider: form.provider || undefined,
      })
      if (res.error) {
        toast.error(res.error)
      } else {
        setAvailableModels(res.models || [])
        if (res.models?.length) {
          toast.success(t("settings.foundModels", { n: res.models.length }))
        } else {
          toast.info(t("settings.noModelsReturned"))
        }
      }
    } catch (err) {
      toast.error(t("settings.failedFetchModels", { error: err instanceof Error ? err.message : String(err) }))
    } finally {
      setFetchingModels(false)
    }
  }

  const handleSave = async () => {
    if (!form.name?.trim()) { toast.error(t("common.nameRequired")); return }
    setSaving(true)
    try {
      const data: Record<string, unknown> = {}
      for (const f of resolvedFields) {
        const v = form[f.key]
        if (f.dashscopeMode) data.keep_dialect = form.keep_dialect === "true"
        if (f.type === "number") data[f.key] = parseInt(v) || 0
        else data[f.key] = v
      }
      // CREATE may set the exclusive flag; EDIT leaves it untouched so saving
      // an edit can never silently move (or drop) the default/active flag.
      if (!provider) data[checkboxField] = form[checkboxField] === "true"
      if (provider) await onUpdate(provider.id, data)
      else await onCreate(data)
      toast.success(provider ? t("settings.updated") : t("common.created"))
      onSaved()
    } catch (err) {
      toast.error(t("common.failedWithError", { error: err instanceof Error ? err.message : String(err) }))
    } finally { setSaving(false) }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn(
          "pm-dialog pm-dialog--silk pm-settings-dlg",
          "sm:max-w-md",
          "!animate-none data-open:!animate-none data-closed:!animate-none",
        )}
        overlayClassName="pm-dialog-overlay--silk"
      >
        <DialogHeader>
          <DialogKicker>{kicker || title}</DialogKicker>
          <DialogTitle>{provider ? t("settings.editProvider") : t("settings.addProvider")}</DialogTitle>
          <DialogDescription>
            {provider
              ? t("settings.updateProviderDesc", { kind: title.toLowerCase() })
              : t("settings.addProviderDesc", { kind: title.toLowerCase() })}
          </DialogDescription>
        </DialogHeader>
        <div className="pm-settings-dlg-scroll">
          <div className="pm-dialog-body pm-settings-dlg-body">
            <section className="pm-settings-dlg-card">
              <span className="pm-settings-dlg-card-kicker">{t("settings.connection")}</span>
              <div className="pm-settings-dlg-fields">
                {resolvedFields.map((f) => (
                  <div key={f.key} className="pm-settings-dlg-field">
                    <FieldLabel>{f.label}</FieldLabel>
                    {f.dashscopeMode ? (
                      open && <DashScopeModelSelect mode={f.dashscopeMode} value={form.model || ""}
                        keepDialect={form.keep_dialect === "true"} onDialectChange={v => set("keep_dialect", String(v))}
                        providerId={provider?.id} apiKey={form.api_key || ""} onChange={v => set("model", v)} />
                    ) : f.key === "model" && modelFetchSection && !f.options?.length ? (
                      <>
                        <div className="flex gap-2">
                          <Combobox
                            value={form.model || ""}
                            onChange={(v) => set("model", v)}
                            options={availableModels}
                            placeholder={f.placeholder}
                            className="flex-1"
                          />
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            onClick={fetchModels}
                            disabled={fetchingModels || !modelBaseUrl}
                            title={t("settings.fetchModels")}
                          >
                            {fetchingModels ? (
                              <Loader2 className="h-4 w-4 animate-spin" />
                            ) : (
                              <RefreshCw className="h-4 w-4" />
                            )}
                          </Button>
                        </div>
                        {availableModels.length === 0 && !fetchingModels && modelBaseUrl && (
                          <p className="pm-settings-dlg-card-hint mt-1.5">
                            {t("settings.refreshToFetch")}
                          </p>
                        )}
                      </>
                    ) : f.options ? (
                      <DropdownSelect
                        value={form[f.key] || ""}
                        onChange={(v) => set(f.key, v)}
                        options={f.options}
                      />
                    ) : f.key === "api_key" ? (
                      <div className="pm-settings-dlg-secret">
                        <Input
                          type={showApiKey ? "text" : "password"}
                          value={form[f.key] || ""}
                          onChange={(e) => set(f.key, e.target.value)}
                          placeholder={f.placeholder}
                        />
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          className="pm-settings-dlg-secret-btn"
                          onClick={() => setShowApiKey(!showApiKey)}
                        >
                          {showApiKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                        </Button>
                      </div>
                    ) : (
                      <Input
                        type={f.type || "text"}
                        value={form[f.key] || ""}
                        onChange={(e) => set(f.key, e.target.value)}
                        placeholder={f.placeholder}
                      />
                    )}
                  </div>
                ))}
                {renderExtra?.(form, set)}
              </div>
              <div className="pm-settings-dlg-pref">
                <p className="pm-settings-dlg-pref-label">
                  {t("settings.preferWhenMultiple")}
                </p>
                {provider ? (
                  // Edit: the exclusive flag is state, not an action — show it
                  // as a static badge; switching default/active stays on the
                  // card's dedicated button.
                  form[checkboxField] === "true" && (
                    <span className="pm-field-chip is-on is-static">
                      <Star className="h-3 w-3" strokeWidth={1.75} />
                      {t("common.default")}
                    </span>
                  )
                ) : (
                  <button
                    type="button"
                    className={cn("pm-field-chip", form[checkboxField] === "true" && "is-on")}
                    aria-pressed={form[checkboxField] === "true"}
                    onClick={() =>
                      set(checkboxField, form[checkboxField] === "true" ? "false" : "true")
                    }
                  >
                    <Star className="h-3 w-3" strokeWidth={1.75} />
                    {form[checkboxField] === "true" ? t("common.default") : resolvedCheckboxLabel}
                  </button>
                )}
              </div>
            </section>
          </div>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
          <Button variant="default" onClick={handleSave} disabled={saving}>
            {saving ? t("common.saving") : provider ? t("common.update") : t("common.create")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ── Transcription provider card ──

// LiveTranslate providers live in the realtime provider list but are managed
// in their own "Live translation" section — never shown as transcription.
const LIVE_TRANSLATE_ADAPTER = "dashscope_livetranslate_realtime"

interface TranscriptionProviderCardProps {
  provider: TranscriptionProvider
  kind: "file" | "realtime"
  onEdit: (p: TranscriptionProvider) => void
  onRefresh: () => void
  onDelete: (id: string) => Promise<{ message?: string; error?: string }>
  onSetActive: (id: string) => Promise<{ message?: string; error?: string }>
  onTest: (id: string) => Promise<{ success: boolean; message?: string; error?: string }>
}

function TranscriptionProviderCard({ provider, onEdit, onRefresh, onDelete, onSetActive, onTest }: TranscriptionProviderCardProps) {
  const t = useT()
  const modelLabel = provider.model || provider.adapter

  const [status, setStatus] = useState<"unknown" | "ready" | "error">("unknown")
  const [testing, setTesting] = useState(false)
  const statusClass =
    status === "ready" ? "is-ready" : status === "error" ? "is-error" : ""

  const handleTest = async () => {
    setTesting(true)
    try {
      const res = await onTest(provider.id)
      if (res.success) {
        setStatus("ready")
        toast.success(res.message || t("settings.testPassed"))
      } else {
        setStatus("error")
        toast.error(res.error || t("settings.testFailed"))
      }
    } catch {
      setStatus("error")
      toast.error(t("settings.testFailed"))
    } finally {
      setTesting(false)
    }
  }

  const handleDelete = async () => {
    try {
      const res = await onDelete(provider.id)
      if (res.error) toast.error(res.error)
      else {
        toast.success(
          res.message || t("settings.providerDeleted", { name: provider.name || t("common.unnamed") }),
        )
        onRefresh()
      }
    } catch { toast.error(t("settings.deleteFailed")) }
  }

  const handleSetActive = async () => {
    try {
      const res = await onSetActive(provider.id)
      if (res.error) toast.error(res.error)
      else {
        toast.success(
          res.message || t("settings.providerSetDefault", { name: provider.name || t("common.unnamed") }),
        )
        onRefresh()
      }
    } catch { toast.error(t("settings.failedSetDefault")) }
  }

  return (
    <div className="pm-settings-provider-card">
      <div className="pm-settings-provider-top">
        <div className="pm-settings-provider-name-row">
          <span className="pm-settings-provider-name">{provider.name || t("common.unnamed")}</span>
          <span className={cn("pm-settings-status-dot", statusClass)} aria-hidden />
        </div>
        {provider.is_active && (
          <Badge variant="default" className="shrink-0">
            {t("common.default")}
          </Badge>
        )}
      </div>
      <p className="pm-settings-provider-meta">{modelLabel}</p>
      <div className="min-h-[1rem]" />
      <div className="pm-settings-provider-actions">
        <Button variant="ghost" size="sm" onClick={handleSetActive} disabled={provider.is_active}>
          <Star className="h-3 w-3" />
          {t("common.default")}
        </Button>
        <Button variant="ghost" size="sm" onClick={handleTest} disabled={testing}>
          {testing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Zap className="h-3 w-3" />}
          {t("common.test")}
        </Button>
        <Button variant="secondary" size="sm" onClick={() => onEdit(provider)}>
          <Pencil className="h-3 w-3" />
          {t("common.edit")}
        </Button>
        <Button variant="destructive" size="sm" onClick={handleDelete}>
          <Trash2 className="h-3 w-3" />
          {t("common.delete")}
        </Button>
      </div>
    </div>
  )
}

// ── Main View ──

export function LLMProviderView() {
  const t = useT()
  const { providers, setProviders, developerMode, toggleDeveloperMode } = useAppStore(
    useShallow((s) => ({
      providers: s.providers,
      setProviders: s.setProviders,
      developerMode: s.developerMode,
      toggleDeveloperMode: s.toggleDeveloperMode,
    }))
  )
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editingProvider, setEditingProvider] = useState<LLMProvider | null>(null)
  const [modelDownloadOpen, setModelDownloadOpen] = useState(false)

  // Embedding providers
  const [embProviders, setEmbProviders] = useState<EmbeddingProvider[]>([])
  const [embDialogOpen, setEmbDialogOpen] = useState(false)
  const [editingEmb, setEditingEmb] = useState<EmbeddingProvider | null>(null)

  // Rerank providers
  const [rerankProviders, setRerankProviders] = useState<RerankProvider[]>([])
  const [rerankDialogOpen, setRerankDialogOpen] = useState(false)
  const [editingRerank, setEditingRerank] = useState<RerankProvider | null>(null)

  // File transcription providers
  const [fileTransProviders, setFileTransProviders] = useState<TranscriptionProvider[]>([])
  const [fileTransDialogOpen, setFileTransDialogOpen] = useState(false)
  const [editingFileTrans, setEditingFileTrans] = useState<TranscriptionProvider | null>(null)

  // Realtime transcription providers
  const [rtTransProviders, setRtTransProviders] = useState<TranscriptionProvider[]>([])
  const [rtTransDialogOpen, setRtTransDialogOpen] = useState(false)
  const [editingRtTrans, setEditingRtTrans] = useState<TranscriptionProvider | null>(null)

  // Live translation (LiveTranslate) providers — stored in the same
  // realtime provider list, but surfaced in their own Settings section.
  const [ltDialogOpen, setLtDialogOpen] = useState(false)
  const [editingLt, setEditingLt] = useState<TranscriptionProvider | null>(null)

  // Hot words manager
  const [hotWordsManagerOpen, setHotWordsManagerOpen] = useState(false)
  const [hotWordsSupported, setHotWordsSupported] = useState(false)
  const [peopleManagerOpen, setPeopleManagerOpen] = useState(false)
  const [permissionManagerOpen, setPermissionManagerOpen] = useState(false)
  // 当前操作者画像：决定这张卡是否出现（仅 acl.manage）。
  // 拿不到就不显示（保守化妆；后端另有强制）。
  const [identity, setIdentity] = useState<IdentityMe | null>(null)
  // RBAC（化妆）：设置页卡片的可见性。
  // - 配置类（模型/embedding/rerank/转写/翻译/Web/解析/高级）← 能力 `config.write`
  // - 热词 / 人物 ← 各自的**域 read 档**（三域没有 modules 开关）
  // - 权限管理 ← `acl.manage`
  // 拿不到画像时（首帧 / 拉取失败），只显示个人界面偏好。
  // 真正的墙是服务端（/api/config 的路由器级闸门等）；这里只是别让用户
  // 点进一个必然 403 的地方。
  const canWriteConfig = identity?.capabilities?.["config.write"] === true
  const canManageEmbedding = identity?.role_id === "owner" || identity?.role_id === "admin"
  const canManageKeys = identity?.capabilities?.["key.manage"] === true
  useEffect(() => {
    let alive = true
    getIdentityMe()
      .then((me) => {
        if (alive) setIdentity(me)
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [])

  // OneShot Dashscope dialog
  const [oneshotDialogOpen, setOneshotDialogOpen] = useState(false)
const [openrouterDialogOpen, setOpenrouterDialogOpen] = useState(false)

  // Language hints config editor state for file transcription openai_compatible adapter
  const [fileTransLangHints, setFileTransLangHints] = useState<LanguageHintOption[]>([])

  // Local model catalog (download management)
  const [localModelCatalog, setLocalModelCatalog] = useState<ModelStatus[]>([])
  const [deletingModelIds, setDeletingModelIds] = useState<Set<string>>(new Set())
  const [deleteLocalModelsOpen, setDeleteLocalModelsOpen] = useState(false)

  // Visual Model selection
  const [visualModelId, setVisualModelId] = useState<string>("")

  // Chat Model selection
  const [chatModelId, setChatModelId] = useState<string>("")

  // MinerU cloud parsing options
  const MINERU_MODEL_OPTIONS = [
    { value: "pipeline", label: t("settings.pipelineDefault") },
    { value: "vlm", label: t("settings.mineruVlm") },
    { value: "MinerU-HTML", label: t("settings.mineruHtml") },
  ]
  const MINERU_LANGUAGE_OPTIONS = [
    { value: "ch", label: t("settings.mineruLangCh") },
    { value: "ch_server", label: t("settings.mineruLangChServer") },
    { value: "en", label: t("settings.mineruLangEn") },
    { value: "japan", label: t("settings.mineruLangJa") },
    { value: "korean", label: t("settings.mineruLangKo") },
    { value: "chinese_cht", label: t("settings.mineruLangCht") },
    { value: "ta", label: t("settings.mineruLangTa") },
    { value: "te", label: t("settings.mineruLangTe") },
    { value: "ka", label: t("settings.mineruLangKa") },
    { value: "el", label: t("settings.mineruLangEl") },
    { value: "th", label: t("settings.mineruLangTh") },
    { value: "latin", label: t("settings.mineruLangLatin") },
    { value: "arabic", label: t("settings.mineruLangArabic") },
    { value: "cyrillic", label: t("settings.mineruLangCyrillic") },
    { value: "east_slavic", label: t("settings.mineruLangEastSlavic") },
    { value: "devanagari", label: t("settings.mineruLangDevanagari") },
  ]

  const [ragTopK,setRagTopK]=useState("20");const [ragRerankTopK,setRagRerankTopK]=useState("5");const [ragMaxParallel,setRagMaxParallel]=useState("10");const [ragMaxIter,setRagMaxIter]=useState("8");const [ragSearchMode,setRagSearchMode]=useState("hybrid");const [ragMinScore,setRagMinScore]=useState("25")
  const [dirTopK,setDirTopK]=useState("20");const [dirRerankTopK,setDirRerankTopK]=useState("5");const [dirSearchMode,setDirSearchMode]=useState("hybrid");const [dirRerankEnabled,setDirRerankEnabled]=useState(true);const [dirMinScore,setDirMinScore]=useState("25")
  const [enrichMaxParallel,setEnrichMaxParallel]=useState("50");const [enrichModel,setEnrichModel]=useState("")
  const [meetingModel,setMeetingModel]=useState("")
  const [liveSummaryModel,setLiveSummaryModel]=useState("")
  const [agenticQueryModel,setAgenticQueryModel]=useState("")
  const [noteDistillModel,setNoteDistillModel]=useState("")
  const [showAdvanced,setShowAdvanced]=useState(false)
  const [showModelConfig,setShowModelConfig]=useState(false)
  // 远程模式开关（Advanced 区，canWriteConfig 闸门之内）。值 = config.yaml
  // 顶层 remote_mode；切换只落盘，重启后由桌面壳读它决定启动形态。
  // 容器部署：开关归 .env 管，这里只读显示当前模式。
  // 远程模式：开关是**壳自己的**——读写都走瘦壳 shell-settings，
  // 绝不能 updateConfig 到远端盒子（那是别人的 config.yaml）。
  const containerDeployment = useAppStore((s) => s.containerDeployment)
  const remoteShellMode = useAppStore((s) => s.remoteShellMode)
  const [remoteMode,setRemoteMode]=useState<boolean|null>(null)
  const [remoteRestartAsk,setRemoteRestartAsk]=useState(false)
  useEffect(()=>{
    let alive=true
    const load = remoteShellMode
      ? getShellSettings().then((s)=>s.remote_mode)
      : getConfig().then((c)=>Boolean((c as Record<string, unknown>).remote_mode))
    load.then((v)=>{ if(alive) setRemoteMode(Boolean(v)) }).catch(()=>{})
    return ()=>{ alive=false }
  },[])
  const _toggleRemoteMode=()=>{
    const next=!(remoteMode??false)
    setRemoteMode(next)
    const req = remoteShellMode
      ? patchShellSettings({ remote_mode: next })
      : updateConfig("remote_mode",{remote_mode:next})
    req
      .then(()=>setRemoteRestartAsk(true))
      .catch(()=>{ setRemoteMode(!next); toast.error(t("remoteMode.settings.saveFailed")) })
  }
  const _saveRag=(mode?:string)=>updateConfig("rag",{top_k:parseInt(ragTopK)||20,rerank_top_k:parseInt(ragRerankTopK)||5,max_parallel_queries:parseInt(ragMaxParallel)||10,max_iterations:parseInt(ragMaxIter)||8,default_search_mode:mode??ragSearchMode,min_score:(parseInt(ragMinScore)||0)/100}).catch(()=>{})
  const _saveDir=(mode?:string)=>updateConfig("direct_rag",{top_k:parseInt(dirTopK)||20,rerank_top_k:parseInt(dirRerankTopK)||5,use_reranker:dirRerankEnabled,default_search_mode:mode??dirSearchMode,min_score:(parseInt(dirMinScore)||0)/100}).catch(()=>{})
  // MinerU cloud parsing settings
  const [mineruEnabled, setMineruEnabled] = useState(false)
  const [mineruToken, setMineruToken] = useState("")
  const [mineruModel, setMineruModel] = useState("pipeline")
  const [mineruOcr, setMineruOcr] = useState(false)
  const [mineruFormula, setMineruFormula] = useState(true)
  const [mineruTable, setMineruTable] = useState(true)
  const [mineruLanguage, setMineruLanguage] = useState("ch")
  const [showMineruToken, setShowMineruToken] = useState(false)

  // Web search (Tavily) — Settings only stores API key; Chat UI owns the toggle
  const [webSearchApiKey, setWebSearchApiKey] = useState("")
  const [showWebSearchKey, setShowWebSearchKey] = useState(false)

  // Runtime load states from backend
  const [loadStates, setLoadStates] = useState<Record<string, LoadState>>({})
  const [loadDetails, setLoadDetails] = useState<Record<string, LoadDetail>>({})
  const loadStatesRef = useRef(loadStates)
  loadStatesRef.current = loadStates
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const asLoadState = (v: string | undefined): LoadState => {
    if (v === "loading" || v === "loaded" || v === "error" || v === "unloaded") return v
    return "unloaded"
  }

  const asLoadDetail = (
    d?: { state?: string; message?: string; error?: string; started_at?: number; load_s?: number },
  ): LoadDetail | undefined => {
    if (!d) return undefined
    return {
      state: d.state ? asLoadState(d.state) : undefined,
      message: d.message,
      error: d.error,
      started_at: d.started_at,
      load_s: d.load_s,
    }
  }

  // Model download status (id → downloaded)
  const [modelDownloaded, setModelDownloaded] = useState<Record<string, boolean>>({})

  const refreshModelDownloaded = async () => {
    try {
      const status = await getModelStatus()
      setLocalModelCatalog(status)
      const map: Record<string, boolean> = {}
      for (const m of status) {
        map[m.id] = m.downloaded
      }
      // builtin-local-file needs transcription + vad + speaker + punc
      // builtin-local-rt needs realtime
      const fileTransReady = (map.transcription && map.vad && map.speaker && map.punc)
      setModelDownloaded({
        "builtin-local-file": !!fileTransReady,
        "builtin-local-rt": map.realtime || false,
      })
    } catch { /* ignore */ }
  }

  // Fetch runtime load states, poll while any model is loading/downloading
  const refreshLoadStates = async () => {
    try {
      const state = await getModelState()
      const server = state.load_states || {}
      const prev = loadStatesRef.current
      // Merge: keep local "loading" until server reports a real terminal/loading state
      const next: Record<string, LoadState> = { ...prev }
      for (const [id, st] of Object.entries(server)) {
        next[id] = asLoadState(st)
      }
      // Toast only on real transitions from loading → loaded/error
      for (const [id, st] of Object.entries(next)) {
        const was = prev[id]
        if (was === "loading" && st === "loaded") {
          const detail = state.load_details?.[id]
          const took =
            typeof detail?.load_s === "number" ? t("settings.inSeconds", { n: detail.load_s }) : ""
          toast.success(
            id === "builtin-local-rt"
              ? t("settings.rtModelReady", { took })
              : t("settings.fileModelReady", { took }),
          )
        }
        if (was === "loading" && st === "error") {
          const detail = state.load_details?.[id]
          toast.error(detail?.error || detail?.message || t("settings.modelLoadFailed"))
        }
      }
      setLoadStates(next)
      setLoadDetails((prevDetails) => {
        const merged: Record<string, LoadDetail> = { ...prevDetails }
        for (const [id, d] of Object.entries(state.load_details || {})) {
          const parsed = asLoadDetail(d)
          if (parsed) merged[id] = parsed
        }
        return merged
      })
      return next
    } catch {
      return loadStatesRef.current
    }
  }

  const startPolling = (immediate = true) => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current)
      pollTimerRef.current = null
    }
    const poll = async () => {
      const states = await refreshLoadStates()
      // Avoid hammering full catalog during pure load; still refresh lightly
      const stillLoading = Object.values(states).some((v) => v === "loading")
      let stillDownloading = false
      try {
        const ms = await getModelStatus()
        setLocalModelCatalog(ms)
        stillDownloading = ms.some(
          (m) => m.status === "downloading" || m.status === "extracting"
        )
        const map: Record<string, boolean> = {}
        for (const m of ms) map[m.id] = m.downloaded
        setModelDownloaded({
          "builtin-local-file": !!(map.transcription && map.vad && map.speaker && map.punc),
          "builtin-local-rt": map.realtime || false,
        })
      } catch { /* ignore */ }
      if (stillLoading || stillDownloading) {
        // Fast poll while loading so UI feels responsive
        pollTimerRef.current = setTimeout(poll, stillLoading ? 500 : 1500)
      } else {
        pollTimerRef.current = null
      }
    }
    if (immediate) void poll()
    else pollTimerRef.current = setTimeout(poll, 500)
  }

  // Auto-poll on mount if anything is in progress
  useEffect(() => {
    const init = async () => {
      await refreshLoadStates()
      await refreshModelDownloaded()
      try {
        const ms = await getModelStatus()
        const states = await getModelState()
        const isLoading = Object.values(states.load_states || {}).some((v) => v === "loading")
        const isDownloading = ms.some(
          (m) => m.status === "downloading" || m.status === "extracting"
        )
        if (isLoading || isDownloading) {
          startPolling(true)
        }
      } catch { /* ignore */ }
    }
    init()
    return () => {
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current)
    }
  }, [])

  // Extract built-in providers from each list
  const builtinFileTrans = fileTransProviders.find((p) => p.id === "builtin-local-file") ?? null
  const builtinRtTrans = rtTransProviders.find((p) => p.id === "builtin-local-rt") ?? null

  // Filter out built-in local providers — those are shown in Local Models section
  const cloudFileProviders = fileTransProviders.filter((p) => !p.id.startsWith("builtin-"))
  const ltTranslationProviders = rtTransProviders.filter(
    (p) => !p.id.startsWith("builtin-") && p.adapter === LIVE_TRANSLATE_ADAPTER,
  )
  const cloudRtProviders = rtTransProviders.filter(
    (p) => !p.id.startsWith("builtin-") && p.adapter !== LIVE_TRANSLATE_ADAPTER,
  )

  // ── LLM ──
  const fetchProviders = async () => {
    try {
      const list = await getLLMProviders()
      setProviders(list.map((p) => ({ ...p, status: "unknown" as const })))
      // Provider mutations reconcile the saved slot on the server. Merely
      // opening Settings (including for personal colors) only reads it.
      getConfig().then(c => {
        setChatModelId(typeof c.default_chat_model === "string" ? c.default_chat_model : "")
      }).catch(() => {})
    } catch { toast.error(t("settings.failedToLoadProviders")) }
  }

  // ── Embedding ──
  const fetchEmbProviders = async () => {
    try { setEmbProviders(await getEmbeddingProviders()) } catch { /* ignore */ }
  }

  // ── Rerank ──
  const fetchRerankProviders = async () => {
    try { setRerankProviders(await getRerankProviders()) } catch { /* ignore */ }
  }

  const refreshHotWordsSupport = async () => {
    try {
      const info = await getActiveProviderInfo()
      setHotWordsSupported(
        !!info.file?.supports_hot_words || !!info.realtime?.supports_hot_words,
      )
    } catch {
      setHotWordsSupported(false)
    }
  }

  // ── File Transcription ──
  const fetchFileTransProviders = async () => {
    try { setFileTransProviders(await getFileTranscriptionProviders()) } catch { /* ignore */ }
    void refreshHotWordsSupport()
  }

  // ── Realtime Transcription ──
  const fetchRtTransProviders = async () => {
    try { setRtTransProviders(await getRealtimeTranscriptionProviders()) } catch { /* ignore */ }
    void refreshHotWordsSupport()
  }

  const confirmDeleteLocalModels = async () => {
    const ids = [...LOCAL_MODEL_IDS]
    const hasFiles = ids.some((id) => {
      const m = localModelCatalog.find((x) => x.id === id)
      return m?.downloaded || m?.status === "error"
    })
    if (!hasFiles) {
      setDeleteLocalModelsOpen(false)
      toast.message(t("settings.nothingToDelete"))
      return
    }
    setDeletingModelIds((prev) => new Set([...prev, ...ids]))
    try {
      const res = await deleteLocalModels(ids)
      if (!res.success) {
        toast.error(res.error || t("settings.deleteFailed"))
      } else {
        const freed = res.freed_mb ? t("settings.freedMb", { n: res.freed_mb }) : ""
        toast.success(t("settings.localModelsDeleted", { freed }))
        setDeleteLocalModelsOpen(false)
      }
      await refreshModelDownloaded()
      await refreshLoadStates()
      fetchFileTransProviders()
      fetchRtTransProviders()
    } catch (e) {
      toast.error(String(e))
    } finally {
      setDeletingModelIds((prev) => {
        const next = new Set(prev)
        ids.forEach((id) => next.delete(id))
        return next
      })
    }
  }

  const applyLlmSlotConfig = (c: Awaited<ReturnType<typeof getConfig>>) => {
    setVisualModelId(typeof c.visual_model_id === "string" ? c.visual_model_id : "")
    setChatModelId(typeof c.default_chat_model === "string" ? c.default_chat_model : "")
    const e = c.enrichment
    if (!e) return
    if (typeof e.max_parallel_context === "number") setEnrichMaxParallel(String(e.max_parallel_context))
    if (typeof e.enrichment_model === "string") setEnrichModel(e.enrichment_model)
    if (typeof e.meeting_model === "string") setMeetingModel(e.meeting_model)
    if (typeof e.live_summary_model === "string") setLiveSummaryModel(e.live_summary_model)
    if (typeof e.agentic_query_model === "string") setAgenticQueryModel(e.agentic_query_model)
    if (typeof e.note_distill_model === "string") setNoteDistillModel(e.note_distill_model)
  }

  const applyOneshotSlots = (slots?: OneshotSlotSnapshot) => {
    if (!slots) return
    setVisualModelId(slots.visual_model_id)
    setChatModelId(slots.default_chat_model)
    setEnrichModel(slots.enrichment_model)
    setMeetingModel(slots.meeting_model)
    setAgenticQueryModel(slots.agentic_query_model)
    setNoteDistillModel(slots.note_distill_model)
  }

  const refreshAfterOneshot = (slots?: OneshotSlotSnapshot) => {
    applyOneshotSlots(slots)
    fetchProviders()
    fetchEmbProviders()
    fetchRerankProviders()
    fetchFileTransProviders()
    fetchRtTransProviders()
    getConfig()
      .then((c) => {
        if (!slots) {
          applyLlmSlotConfig(c)
          return
        }
        if (typeof c.visual_model_id === "string" && c.visual_model_id) setVisualModelId(c.visual_model_id)
        if (typeof c.default_chat_model === "string" && c.default_chat_model) setChatModelId(c.default_chat_model)
        const e = c.enrichment
        if (!e) return
        if (typeof e.enrichment_model === "string" && e.enrichment_model) setEnrichModel(e.enrichment_model)
        if (typeof e.meeting_model === "string" && e.meeting_model) setMeetingModel(e.meeting_model)
        if (typeof e.live_summary_model === "string" && e.live_summary_model) setLiveSummaryModel(e.live_summary_model)
        if (typeof e.agentic_query_model === "string" && e.agentic_query_model) setAgenticQueryModel(e.agentic_query_model)
        if (typeof e.note_distill_model === "string" && e.note_distill_model) setNoteDistillModel(e.note_distill_model)
      })
      .catch(() => {})
  }

  useEffect(() => {
    fetchProviders()
    fetchEmbProviders()
    fetchRerankProviders()
    fetchFileTransProviders()
    fetchRtTransProviders()
    refreshModelDownloaded()
    getConfig().then((c) => {
      applyLlmSlotConfig(c)
      if(c.rag){if(typeof c.rag.top_k==="number")setRagTopK(String(c.rag.top_k));if(typeof c.rag.rerank_top_k==="number")setRagRerankTopK(String(c.rag.rerank_top_k));if(typeof c.rag.max_parallel_queries==="number")setRagMaxParallel(String(c.rag.max_parallel_queries));if(typeof c.rag.max_iterations==="number")setRagMaxIter(String(c.rag.max_iterations));if(typeof c.rag.default_search_mode==="string")setRagSearchMode(c.rag.default_search_mode);if(typeof c.rag.min_score==="number")setRagMinScore(String(c.rag.min_score))}
      if(c.direct_rag){if(typeof c.direct_rag.top_k==="number")setDirTopK(String(c.direct_rag.top_k));if(typeof c.direct_rag.rerank_top_k==="number")setDirRerankTopK(String(c.direct_rag.rerank_top_k));if(typeof c.direct_rag.default_search_mode==="string")setDirSearchMode(c.direct_rag.default_search_mode);setDirRerankEnabled(c.direct_rag.use_reranker!==false);if(typeof c.direct_rag.min_score==="number")setDirMinScore(String(c.direct_rag.min_score))}
      // Load MinerU config
      if (c.mineru) {
        setMineruEnabled(!!c.mineru.enabled)
        setMineruToken(typeof c.mineru.api_token === "string" ? c.mineru.api_token : "")
        setMineruModel(typeof c.mineru.model_version === "string" ? c.mineru.model_version : "pipeline")
        setMineruOcr(!!c.mineru.is_ocr)
        setMineruFormula(c.mineru.enable_formula !== false)
        setMineruTable(c.mineru.enable_table !== false)
        setMineruLanguage(typeof c.mineru.language === "string" ? c.mineru.language : "ch")
      }
      // Load Web Search (Tavily) API key only
      if (c.web_search) {
        setWebSearchApiKey(typeof c.web_search.api_key === "string" ? c.web_search.api_key : "")
      }
    }).catch(() => {})
  }, [])

  const handleAdd = () => { setEditingProvider(null); setDialogOpen(true) }
  const handleEdit = (provider: LLMProvider) => { setEditingProvider(provider); setDialogOpen(true) }
  const handleSaved = () => { setDialogOpen(false); setEditingProvider(null); fetchProviders() }

  // Dynamic provider type lists from backend registry
  const providerTypes = useProviderTypes()
  const embOptions = providerTypes.embedding.map((p) => ({ value: p.name, label: p.display_name }))
  const rerankOptions = providerTypes.reranker.map((p) => ({ value: p.name, label: p.display_name }))
  const ftAdapterOpts = providerTypes.file_transcription.map((p) => ({ value: p.name, label: p.display_name }))
  // LiveTranslate providers are managed in the Live translation section.
  const rtAdapterOpts = providerTypes.realtime_transcription
    .filter((p) => p.name !== LIVE_TRANSLATE_ADAPTER)
    .map((p) => ({ value: p.name, label: p.display_name }))

  const embFields: FieldDef[] = [
    { key: "name", label: t("common.name"), placeholder: t("settings.embedding") },
    { key: "provider", label: t("library.provider"), options: embOptions },
    { key: "model", label: t("library.model"), placeholder: "text-embedding-3-small" },
    { key: "base_url", label: t("settings.baseUrl"), placeholder: OPENAI_EMBEDDING_BASE_URL },
    { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
    { key: "batch_size", label: t("settings.batchSize"), type: "number", placeholder: "10" },
  ]

  const rerankFields: FieldDef[] = [
    { key: "name", label: t("common.name"), placeholder: t("settings.reranker") },
    { key: "provider", label: t("library.provider"), options: rerankOptions },
    { key: "model", label: t("library.model"), placeholder: "rerank-multilingual-v3.0" },
    { key: "base_url", label: t("settings.baseUrl"), placeholder: "https://api.cohere.com/v1" },
    { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
  ]

  const fileTransFields: FieldDef[] = [
    { key: "name", label: t("common.name"), placeholder: t("settings.fileTranscription") },
    { key: "adapter", label: t("settings.adapter"), options: ftAdapterOpts },
  ]

  const getFileTransFields = (form: Record<string, string>): FieldDef[] => {
    const adapter = form.adapter || ""
    // Local FunASR is ONNX-only (CPU via onnxruntime); no torch device picker.
    if (adapter === "openai_compatible") {
      return [
        ...fileTransFields,
        { key: "base_url", label: t("settings.baseUrl"), placeholder: "https://api.openai.com/v1" },
        { key: "model", label: t("library.model"), placeholder: "whisper-1" },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
      ]
    }
    if (adapter === "openrouter") {
      return [
        ...fileTransFields,
        { key: "base_url", label: t("settings.baseUrl"), placeholder: "https://openrouter.ai/api/v1" },
        { key: "model", label: t("library.model"), options: OPENROUTER_TRANSCRIPTION_MODELS },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-or-v1-..." },
      ]
    }
    if (adapter === "dashscope_funasr") {
      return [
        ...fileTransFields,
        {
          key: "model",
          label: t("library.model"),
          dashscopeMode: "file",
        },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
      ]
    }
    // Other remote adapters: only api_key
    return [
      ...fileTransFields,
      { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
    ]
  }

  const rtTransFields: FieldDef[] = [
    { key: "name", label: t("common.name"), placeholder: t("settings.realtimeTranscription") },
    { key: "adapter", label: t("settings.adapter"), options: rtAdapterOpts },
  ]

  const getRtTransFields = (form: Record<string, string>): FieldDef[] => {
    const adapter = form.adapter || ""
    // Local FunASR realtime is ONNX-only (CPU); no torch device picker.
    if (adapter === "openai_compatible") {
      return [
        ...rtTransFields,
        { key: "base_url", label: t("settings.baseUrl"), placeholder: "https://api.openai.com/v1" },
        { key: "model", label: t("library.model"), placeholder: "gpt-4o-realtime-preview" },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
      ]
    }
    if (adapter === "dashscope_funasr_realtime") {
      return [
        ...rtTransFields,
        {
          key: "model",
          label: t("library.model"),
          dashscopeMode: "realtime",
        },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
      ]
    }
    if (adapter === "dashscope_livetranslate_realtime") {
      return [
        ...rtTransFields,
        {
          key: "model",
          label: t("library.model"),
          options: LIVE_TRANSLATE_MODELS,
        },
        { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
        { key: "workspace_id", label: t("settings.workspaceId"), placeholder: "llm-xxxxxxxx (optional)" },
      ]
    }
    return [
      ...rtTransFields,
      { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
    ]
  }

  // Live translation dialog: adapter is locked to LiveTranslate (injected on
  // save) — the form only edits name / model / key / workspace.
  const ltTransFields: FieldDef[] = [
    { key: "name", label: t("common.name"), placeholder: t("settings.liveTranslation") },
    {
      key: "model",
      label: t("library.model"),
      options: LIVE_TRANSLATE_MODELS,
    },
    { key: "api_key", label: t("settings.apiKey"), type: "password", placeholder: "sk-..." },
    { key: "workspace_id", label: t("settings.workspaceId"), placeholder: "llm-xxxxxxxx (optional)" },
  ]


  const visualModelOptions = (() => {
    const visualModels = providers.flatMap((p) =>
      (p.visual_model_ids || []).map((m) => ({
        value: `${p.id}|${m}`,
        label: `${p.name || p.id} / ${m}`,
      })),
    )
    return [{ value: "", label: t("settings.noneDisabled") }, ...visualModels]
  })()

  const chatModelOptions = (() => {
    const chatModels = providers
      .flatMap((p) =>
        (p.selected_models || (p.model ? [p.model] : [])).map((m) => ({
          value: `${p.id}|${m}`,
          label: `${p.name || p.id} / ${m}`,
          isFunctionCall: ((p as { function_call_model_ids?: string[] }).function_call_model_ids || []).includes(m),
        })),
      )
      .filter((cm) => cm.isFunctionCall)
    return [{ value: "", label: t("common.default") }, ...chatModels.map(({ value, label }) => ({ value, label }))]
  })()

  const coerceSlotValue = (stored: string, options: { value: string }[]) => {
    if (!stored) return ""
    if (options.some((o) => o.value === stored)) return stored
    const hit = options.find((o) => o.value.endsWith(`|${stored}`))
    return hit?.value ?? stored
  }

  const meetingModelOptions = (() => {
    const meetingModels = providers.flatMap((p) =>
      (p.selected_models || (p.model ? [p.model] : [])).map((m) => ({
        value: `${p.id}|${m}`,
        label: `${p.name || p.id} / ${m}`,
      })),
    )
    return [{ value: "", label: t("common.default") }, ...meetingModels]
  })()

  const enrichModelOptions = (() => {
    const models = providers.flatMap((p) =>
      (p.selected_models || (p.model ? [p.model] : [])).map((m) => ({
        value: `${p.id}|${m}`,
        label: `${p.name || p.id} / ${m}`,
      })),
    )
    // Keep a bare provider-id value selectable so older configs still display.
    if (enrichModel && !enrichModel.includes("|") && !models.some((o) => o.value === enrichModel)) {
      const p = providers.find((x) => x.id === enrichModel)
      models.unshift({
        value: enrichModel,
        label: p ? t("settings.providerDefaultLabel", { name: p.name || p.id }) : enrichModel,
      })
    }
    return [{ value: "", label: t("common.default") }, ...models]
  })()

  const saveMineru = async (patch: Record<string, unknown>) => {
    await updateConfig("mineru", {
      enabled: mineruEnabled,
      api_token: mineruToken,
      base_url: "https://mineru.net/api/v4",
      model_version: mineruModel,
      is_ocr: mineruOcr,
      enable_formula: mineruFormula,
      enable_table: mineruTable,
      language: mineruLanguage,
      ...patch,
    })
  }

  return (
    <div className="pm-settings">
      <div className="pm-settings-inner">
        <header className="pm-settings-mast">
          <h1 className="pm-settings-page-title">{t("settings.pageTitle")}</h1>
        </header>

        {/* 配置类卡片：仅持有 config.write 的角色可见（owner/admin）。
            member/visitor 的界面里这些卡不存在。 */}
        {canWriteConfig && (
          <>
        {/* Both quick setup presets also write a global embedding connection. */}
        {canManageEmbedding && <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text min-w-0">
                <h2 className="pm-settings-card-kicker">{t("settings.quickSetup")}</h2>
              </div>
              <div className="flex flex-wrap gap-2 shrink-0">
                <Button variant="secondary" size="sm" onClick={() => setOneshotDialogOpen(true)}>
                  <Zap className="h-3.5 w-3.5" />
                  Dashscope
                </Button>
                <Button variant="secondary" size="sm" onClick={() => setOpenrouterDialogOpen(true)}>
                  <Zap className="h-3.5 w-3.5" />
                  OpenRouter
                </Button>
              </div>
            </div>
          </div>
        </section>}

        {/* Models — one section soft-float card */}
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text">
                <h2 className="pm-settings-card-kicker">{t("settings.models")}<HelpHint label={t("settings.models")}>{t("settings.modelsDesc")}</HelpHint></h2>
              </div>
              <Button variant="default" size="sm" onClick={handleAdd}>{t("common.add")}</Button>
            </div>
            <div className="pm-settings-card-body">
              <div className="pm-settings-provider-grid">
                {providers.filter((p) => !p.id.startsWith("builtin-")).map((p) => (
                  <ProviderCard key={p.id} provider={p} onEdit={handleEdit} onRefresh={fetchProviders} />
                ))}
              </div>

              <div className="pm-settings-fold-card">
                <button
                  type="button"
                  className={cn("pm-settings-fold-trigger", showModelConfig && "is-open")}
                  onClick={() => setShowModelConfig(!showModelConfig)}
                  aria-expanded={showModelConfig}
                >
                  <span className="pm-settings-subhead">{t("settings.moreSlots")}</span>
                  <ChevronRight className="pm-settings-fold-chev" strokeWidth={1.75} />
                </button>
                <div className={cn("pm-config-fold", showModelConfig && "is-open")}>
                  <div className="pm-config-fold-inner">
                    <div className="pm-settings-fold-body">
                      <div className="pm-settings-model-fields">
                        {/* Image description */}
                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.imageDescription")}</FieldLabel>
                          {visualModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <Sparkles className="h-5 w-5" />
                              <p className="pm-meta">{t("settings.noVisualModels")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(visualModelId, visualModelOptions)}
                              onChange={async (v) => {
                                setVisualModelId(v)
                                try {
                                  await updateConfig("visual_model_id", { visual_model_id: v || null })
                                  toast.success(t("settings.visualModelUpdated"))
                                } catch {
                                  toast.error(t("settings.failedVisualModel"))
                                }
                              }}
                              options={visualModelOptions}
                              placeholder={t("settings.noneDisabled")}
                            />
                          )}
                        </div>

                        {/* Chat model */}
                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.chatModel")}</FieldLabel>
                          {chatModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <MessageSquare className="h-5 w-5" />
                              <p className="pm-meta">{t("settings.noChatModels")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(chatModelId, chatModelOptions)}
                              onChange={async (v) => {
                                setChatModelId(v)
                                try {
                                  await updateConfig("default_chat_model", { default_chat_model: v || null })
                                  toast.success(t("settings.chatModelUpdated"))
                                } catch {
                                  toast.error(t("settings.failedChatModel"))
                                }
                              }}
                              options={chatModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>

                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.meetingSummaryModel")}</FieldLabel>
                          {meetingModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <p className="pm-meta">{t("settings.noLlmProviders")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(meetingModel, meetingModelOptions)}
                              onChange={async (v) => {
                                setMeetingModel(v)
                                try {
                                  await updateConfig("enrichment", {
                                    meeting_model: v,
                                  })
                                  toast.success(t("settings.meetingModelUpdated"))
                                } catch {
                                  toast.error(t("settings.failedToUpdate"))
                                }
                              }}
                              options={meetingModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>

                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.liveSummaryModel")}</FieldLabel>
                          {meetingModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <p className="pm-meta">{t("settings.noLlmProviders")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(liveSummaryModel, meetingModelOptions)}
                              onChange={async (v) => {
                                setLiveSummaryModel(v)
                                try {
                                  await updateConfig("enrichment", {
                                    live_summary_model: v,
                                  })
                                  toast.success(t("settings.liveSummaryModelUpdated"))
                                } catch {
                                  toast.error(t("settings.failedToUpdate"))
                                }
                              }}
                              options={meetingModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>

                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.libraryLlm")}</FieldLabel>
                          {enrichModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <p className="pm-meta">{t("settings.noLlmProviders")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(enrichModel, enrichModelOptions)}
                              onChange={async (v) => {
                                setEnrichModel(v)
                                try {
                                  await updateConfig("enrichment", {
                                    enrichment_model: v,
                                  })
                                  toast.success(t("settings.libraryLlmUpdated"))
                                } catch {
                                  toast.error(t("settings.failedToUpdate"))
                                }
                              }}
                              options={enrichModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>

                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.agenticQuery")}</FieldLabel>
                          {enrichModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <p className="pm-meta">{t("settings.noLlmProviders")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(agenticQueryModel, enrichModelOptions)}
                              onChange={async (v) => {
                                setAgenticQueryModel(v)
                                try {
                                  await updateConfig("enrichment", {
                                    agentic_query_model: v,
                                  })
                                  toast.success(t("settings.agenticQueryUpdated"))
                                } catch {
                                  toast.error(t("settings.failedToUpdate"))
                                }
                              }}
                              options={enrichModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>

                        <div className="pm-settings-model-field">
                          <FieldLabel>{t("settings.noteDistill")}</FieldLabel>
                          {enrichModelOptions.length <= 1 ? (
                            <div className="pm-settings-empty">
                              <p className="pm-meta">{t("settings.noLlmProviders")}</p>
                            </div>
                          ) : (
                            <DropdownSelect
                              value={coerceSlotValue(noteDistillModel, enrichModelOptions)}
                              onChange={async (v) => {
                                setNoteDistillModel(v)
                                try {
                                  await updateConfig("enrichment", {
                                    note_distill_model: v,
                                  })
                                  toast.success(t("settings.noteDistillUpdated"))
                                } catch {
                                  toast.error(t("settings.failedToUpdate"))
                                }
                              }}
                              options={enrichModelOptions}
                              placeholder={t("common.default")}
                            />
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Embedding */}
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text">
                <h2 className="pm-settings-card-kicker">{t("settings.embeddingModels")}<HelpHint label={t("settings.embeddingModels")}>{t("settings.embeddingDesc")}</HelpHint></h2>
                {!canManageEmbedding && <p className="pm-meta">{t("errors.embedding_admin_required")}</p>}
              </div>
              <Button
                variant="default"
                size="sm"
                disabled={!canManageEmbedding}
                onClick={() => { setEditingEmb(null); setEmbDialogOpen(true) }}
              >
                {t("common.add")}
              </Button>
            </div>
            <div className="pm-settings-card-body">
              <div className="pm-settings-provider-grid">
                {embProviders.filter((p) => !p.id.startsWith("builtin-")).map((p) => (
                  <SimpleProviderCard
                    key={p.id}
                    provider={p}
                    onEdit={(p) => { setEditingEmb(p); setEmbDialogOpen(true) }}
                    readOnly={!canManageEmbedding}
                    onRefresh={fetchEmbProviders}
                    onTest={testEmbeddingProvider}
                    onDelete={deleteEmbeddingProvider}
                    deleteImpact={getEmbeddingProviderImpact}
                    onSetDefault={setDefaultEmbeddingProvider}
                  />
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* Rerank */}
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text">
                <h2 className="pm-settings-card-kicker">{t("settings.rerankModels")}<HelpHint label={t("settings.rerankModels")}>{t("settings.rerankDesc")}</HelpHint></h2>
              </div>
              <Button
                variant="default"
                size="sm"
                onClick={() => { setEditingRerank(null); setRerankDialogOpen(true) }}
              >
                {t("common.add")}
              </Button>
            </div>
            <div className="pm-settings-card-body">
              <div className="pm-settings-provider-grid">
                {rerankProviders.filter((p) => !p.id.startsWith("builtin-")).map((p) => (
                  <SimpleProviderCard
                    key={p.id}
                    provider={p}
                    onEdit={(p) => { setEditingRerank(p); setRerankDialogOpen(true) }}
                    onRefresh={fetchRerankProviders}
                    onTest={testRerankProvider}
                    onDelete={deleteRerankProvider}
                    onSetDefault={setDefaultRerankProvider}
                  />
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* Transcription */}
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text">
                <h2 className="pm-settings-card-kicker">{t("settings.transcription")}<HelpHint label={t("settings.transcription")}>{t("settings.transcriptionDesc")}</HelpHint></h2>
              </div>
            </div>
            <div className="pm-settings-card-body">
              <div>
                <div className="pm-settings-card-head mb-2">
                  <h3 className="pm-settings-subhead">{t("settings.fileTranscription")}</h3>
                  <Button
                    variant="default"
                    size="sm"
                    onClick={() => {
                      setEditingFileTrans(null)
                      setFileTransLangHints([])
                      setFileTransDialogOpen(true)
                    }}
                  >
                    {t("common.add")}
                  </Button>
                </div>
                <div className="pm-settings-provider-grid">
                  {builtinFileTrans && (
                    <LocalModelCard
                      id={builtinFileTrans.id}
                      name={builtinFileTrans.name}
                      model={builtinFileTrans.model || builtinFileTrans.adapter}
                      isDefault={builtinFileTrans?.is_active ?? false}
                      loadState={loadStates[builtinFileTrans.id] || "unloaded"}
                      loadDetail={loadDetails[builtinFileTrans.id]}
                      isDownloaded={modelDownloaded["builtin-local-file"] ?? false}
                      onTest={async () => {
                        const r = await testFileTranscriptionProvider(builtinFileTrans.id)
                        return {
                          success: !!r.success,
                          message: r.message,
                          error: r.error,
                          code: (r as { code?: string }).code,
                        }
                      }}
                      onSetDefault={async () => {
                        const res = await setActiveFileTranscriptionProvider(builtinFileTrans.id)
                        fetchFileTransProviders()
                        startPolling(true)
                        const adapter = (res as { adapter?: string })?.adapter
                        toast.success(
                          adapter
                            ? t("settings.defaultFileTransNamed", { adapter })
                            : t("settings.defaultFileTrans"),
                        )
                      }}
                      onToggleLoad={async (action) => {
                        const id = builtinFileTrans.id
                        if (action === "load") {
                          // Optimistic loading only — never optimistic "loaded"
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: {
                              state: "loading",
                              message: t("settings.loadingFilePack"),
                              started_at: Date.now() / 1000,
                            },
                          }))
                        }
                        const res = await toggleModelLoad(id, action)
                        if (!res.success) {
                          // Revert optimistic loading
                          await refreshLoadStates()
                          return res
                        }
                        // Apply only the real status from server
                        if (res.status === "loading") {
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: {
                              ...(d[id] || {}),
                              state: "loading",
                              message: res.message || d[id]?.message,
                              started_at: d[id]?.started_at ?? Date.now() / 1000,
                            },
                          }))
                          startPolling(true)
                        } else if (res.status === "loaded") {
                          setLoadStates((s) => ({ ...s, [id]: "loaded" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: { state: "loaded", message: res.message || t("common.ready") },
                          }))
                        } else if (res.status === "unloaded") {
                          setLoadStates((s) => ({ ...s, [id]: "unloaded" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: { state: "unloaded", message: res.message || t("settings.unloaded") },
                          }))
                        } else if (action === "load") {
                          // Unknown status while loading — keep loading + poll
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          startPolling(true)
                        }
                        fetchFileTransProviders()
                        return res
                      }}
                      onDownload={() => setModelDownloadOpen(true)}
                    />
                  )}
                  {cloudFileProviders.map((p) => (
                    <TranscriptionProviderCard
                      key={p.id}
                      provider={p}
                      kind="file"
                      onEdit={(p) => {
                        setEditingFileTrans(p)
                        setFileTransLangHints(p.language_hints_config || [])
                        setFileTransDialogOpen(true)
                      }}
                      onRefresh={fetchFileTransProviders}
                      onDelete={deleteFileTranscriptionProvider}
                      onSetActive={setActiveFileTranscriptionProvider}
                      onTest={testFileTranscriptionProvider}
                    />
                  ))}
                </div>
              </div>

              <div>
                <div className="pm-settings-card-head mb-2">
                  <h3 className="pm-settings-subhead">{t("settings.realtimeTranscription")}</h3>
                  <Button
                    variant="default"
                    size="sm"
                    onClick={() => {
                      setEditingRtTrans(null)
                      setRtTransDialogOpen(true)
                    }}
                  >
                    {t("common.add")}
                  </Button>
                </div>
                <div className="pm-settings-provider-grid">
                  {builtinRtTrans && (
                    <LocalModelCard
                      id={builtinRtTrans.id}
                      name={builtinRtTrans.name}
                      model={builtinRtTrans.model || builtinRtTrans.adapter}
                      isDefault={builtinRtTrans?.is_active ?? false}
                      loadState={loadStates[builtinRtTrans.id] || "unloaded"}
                      loadDetail={loadDetails[builtinRtTrans.id]}
                      isDownloaded={modelDownloaded["builtin-local-rt"] ?? false}
                      onTest={async () => {
                        const r = await testRealtimeTranscriptionProvider(builtinRtTrans.id)
                        return {
                          success: !!r.success,
                          message: r.message,
                          error: r.error,
                          code: (r as { code?: string }).code,
                        }
                      }}
                      onSetDefault={async () => {
                        const res = await setActiveRealtimeTranscriptionProvider(builtinRtTrans.id)
                        fetchRtTransProviders()
                        startPolling(true)
                        const adapter = (res as { adapter?: string })?.adapter
                        toast.success(
                          adapter
                            ? t("settings.defaultRtTransNamed", { adapter })
                            : t("settings.defaultRtTrans"),
                        )
                      }}
                      onToggleLoad={async (action) => {
                        const id = builtinRtTrans.id
                        if (action === "load") {
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: {
                              state: "loading",
                              message: t("settings.loadingRtModel"),
                              started_at: Date.now() / 1000,
                            },
                          }))
                        }
                        const res = await toggleModelLoad(id, action)
                        if (!res.success) {
                          await refreshLoadStates()
                          return res
                        }
                        if (res.status === "loading") {
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: {
                              ...(d[id] || {}),
                              state: "loading",
                              message: res.message || d[id]?.message,
                              started_at: d[id]?.started_at ?? Date.now() / 1000,
                            },
                          }))
                          startPolling(true)
                        } else if (res.status === "loaded") {
                          setLoadStates((s) => ({ ...s, [id]: "loaded" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: { state: "loaded", message: res.message || t("common.ready") },
                          }))
                        } else if (res.status === "unloaded") {
                          setLoadStates((s) => ({ ...s, [id]: "unloaded" }))
                          setLoadDetails((d) => ({
                            ...d,
                            [id]: { state: "unloaded", message: res.message || t("settings.unloaded") },
                          }))
                        } else if (action === "load") {
                          setLoadStates((s) => ({ ...s, [id]: "loading" }))
                          startPolling(true)
                        }
                        fetchRtTransProviders()
                        return res
                      }}
                      onDownload={() => setModelDownloadOpen(true)}
                    />
                  )}
                  {cloudRtProviders.map((p) => (
                    <TranscriptionProviderCard
                      key={p.id}
                      provider={p}
                      kind="realtime"
                      onEdit={(p) => {
                        setEditingRtTrans(p)
                        setRtTransDialogOpen(true)
                      }}
                      onRefresh={fetchRtTransProviders}
                      onDelete={deleteRealtimeTranscriptionProvider}
                      onSetActive={setActiveRealtimeTranscriptionProvider}
                      onTest={testRealtimeTranscriptionProvider}
                    />
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Live translation (LiveTranslate) */}
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text min-w-0">
                <h2 className="pm-settings-card-kicker">{t("settings.liveTranslation")}<HelpHint label={t("settings.liveTranslation")}>{t("settings.liveTranslationSettingsDesc")}</HelpHint></h2>
              </div>
              <Button
                variant="default"
                size="sm"
                onClick={() => {
                  setEditingLt(null)
                  setLtDialogOpen(true)
                }}
              >
                {t("common.add")}
              </Button>
            </div>
            {ltTranslationProviders.length === 0 ? (
              <p className="pm-settings-card-desc">
                {t("settings.liveTranslationEmpty")}
              </p>
            ) : (
              <div className="pm-settings-provider-grid">
                {ltTranslationProviders.map((p) => (
                  <TranscriptionProviderCard
                    key={p.id}
                    provider={p}
                    kind="realtime"
                    onEdit={(p) => {
                      setEditingLt(p)
                      setLtDialogOpen(true)
                    }}
                    onRefresh={fetchRtTransProviders}
                    onDelete={deleteRealtimeTranscriptionProvider}
                    onSetActive={setActiveRealtimeTranscriptionProvider}
                    onTest={testRealtimeTranscriptionProvider}
                  />
                ))}
              </div>
            )}
          </div>
        </section>

          </>
        )}

        {/* Hot words：管理卡属管理面 → 仅 config.write（owner/admin）。 */}
        {canWriteConfig && (
        <section className="pm-settings-section">
          <div className={cn("pm-settings-card", !hotWordsSupported && "opacity-60")}>
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text min-w-0">
                <h2 className="pm-settings-card-kicker">{t("settings.hotWords")}<HelpHint label={t("settings.hotWords")}>{t("settings.hotWordsDesc")}</HelpHint></h2>
                {!hotWordsSupported && <p className="pm-settings-card-desc">{t("settings.hotWordsUnavailable")}</p>}
              </div>
              <Button
                variant="default"
                size="sm"
                disabled={!hotWordsSupported}
                title={
                  hotWordsSupported
                    ? t("settings.manageHotWords")
                    : t("settings.hotWordsUnavailableTitle")
                }
                onClick={() => {
                  if (!hotWordsSupported) return
                  setHotWordsManagerOpen(true)
                }}
              >
                {t("common.manage")}
              </Button>
            </div>
          </div>
        </section>
        )}

        {/* People：同为管理面 → 仅 config.write。 */}
        {canWriteConfig && (
        <section className="pm-settings-section">
          <div className="pm-settings-card">
            <div className="pm-settings-card-head">
              <div className="pm-settings-card-head-text min-w-0">
                <h2 className="pm-settings-card-kicker">{t("settings.people")}<HelpHint label={t("settings.people")}>{t("settings.peopleDesc")}</HelpHint></h2>
              </div>
              <Button variant="default" size="sm" onClick={() => setPeopleManagerOpen(true)}>
                {t("common.manage")}
              </Button>
            </div>
          </div>
        </section>
        )}

        {/* 配置类卡片续：webSearch / mineru / advanced（同样需 config.write） */}
        {canWriteConfig && (
          <>
        {/* Web search（配置类）*/}
        <section className="pm-settings-section">
        <div className="pm-settings-card">
          <div className="pm-settings-card-head-text">
            <h2 className="pm-settings-card-kicker">{t("settings.webSearch")}<HelpHint label={t("settings.webSearch")}>{t("settings.tavilyHelp")}</HelpHint></h2>
          </div>
          <div className="pm-config-field">
            <FieldLabel>{t("settings.tavilyKey")}</FieldLabel>
            <div className="relative">
              <Input
                type={showWebSearchKey ? "text" : "password"}
                value={webSearchApiKey}
                onChange={(e) => setWebSearchApiKey(e.target.value)}
                onBlur={async () => {
                  try {
                    await updateConfig("web_search", {
                      provider: "tavily",
                      api_key: webSearchApiKey,
                    })
                    toast.success(
                      webSearchApiKey.trim()
                        ? t("settings.tavilyKeySaved")
                        : t("settings.tavilyKeyCleared"),
                    )
                  } catch {
                    toast.error(t("settings.failedSaveTavily"))
                  }
                }}
                placeholder="tvly-..."
                className="pr-10"
              />
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="absolute right-1 top-1/2 -translate-y-1/2"
                onClick={() => setShowWebSearchKey(!showWebSearchKey)}
              >
                {showWebSearchKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </Button>
            </div>
          </div>
        </div>
        </section>

        <GlobalAgentToolsSettings />

        {/* MinerU */}
        <section className="pm-settings-section">
        <div className="pm-settings-card">
          <div className="pm-settings-row-between">
            <div className="min-w-0">
                <h2 className="pm-settings-card-kicker">{t("settings.mineru")}<HelpHint label={t("settings.mineru")}>{t("settings.mineruDesc")}</HelpHint></h2>
            </div>
            <SettingsSwitch
              id="pm-settings-mineru"
              label={t("settings.enableMineru")}
              checked={mineruEnabled}
              onCheckedChange={async (next) => {
                setMineruEnabled(next)
                try {
                  await saveMineru({ enabled: next })
                  toast.success(next ? t("settings.mineruEnabled") : t("settings.mineruDisabled"))
                } catch {
                  toast.error(t("settings.failedMineru"))
                  setMineruEnabled(!next)
                }
              }}
            />
          </div>

          <div className={cn("pm-config-fold", mineruEnabled && "is-open")}>
            <div className="pm-config-fold-inner">
              <div className="space-y-4 pt-1">
                <div className="pm-config-field">
                  <FieldLabel>{t("settings.apiToken")}</FieldLabel>
                  <div className="relative">
                    <Input
                      type={showMineruToken ? "text" : "password"}
                      value={mineruToken}
                      onChange={(e) => setMineruToken(e.target.value)}
                      onBlur={async () => {
                        try {
                          await saveMineru({ api_token: mineruToken })
                        } catch { /* ignore */ }
                      }}
                      placeholder={t("settings.mineruTokenPh")}
                      disabled={!mineruEnabled}
                      className="pr-10"
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      className="absolute right-1 top-1/2 -translate-y-1/2"
                      onClick={() => setShowMineruToken(!showMineruToken)}
                      disabled={!mineruEnabled}
                    >
                      {showMineruToken ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </Button>
                  </div>
                </div>

                <div className="pm-config-grid">
                  <div className="pm-config-field">
                    <FieldLabel>{t("settings.modelVersion")}</FieldLabel>
                    <DropdownSelect
                      value={mineruModel}
                      onChange={async (v) => {
                        setMineruModel(v)
                        try {
                          await saveMineru({ model_version: v })
                        } catch { /* ignore */ }
                      }}
                      options={MINERU_MODEL_OPTIONS}
                      disabled={!mineruEnabled}
                    />
                  </div>
                  <div className="pm-config-field">
                    <FieldLabel>{t("settings.language")}</FieldLabel>
                    <DropdownSelect
                      value={mineruLanguage}
                      onChange={async (v) => {
                        setMineruLanguage(v)
                        try {
                          await saveMineru({ language: v })
                        } catch { /* ignore */ }
                      }}
                      options={MINERU_LANGUAGE_OPTIONS}
                      disabled={!mineruEnabled}
                    />
                  </div>
                </div>

                <div>
                  <FieldLabel>{t("settings.parsingOptions")}</FieldLabel>
                  <div className="space-y-3 mt-2">
                    {(
                      [
                        {
                          key: "ocr",
                          label: t("settings.forceOcr"),
                          desc: t("settings.forceOcrDesc"),
                          checked: mineruOcr,
                          set: setMineruOcr,
                          patch: (v: boolean) => ({ is_ocr: v }),
                        },
                        {
                          key: "formula",
                          label: t("settings.formulaRecognition"),
                          desc: t("settings.formulaDesc"),
                          checked: mineruFormula,
                          set: setMineruFormula,
                          patch: (v: boolean) => ({ enable_formula: v }),
                        },
                        {
                          key: "table",
                          label: t("settings.tableRecognition"),
                          desc: t("settings.tableDesc"),
                          checked: mineruTable,
                          set: setMineruTable,
                          patch: (v: boolean) => ({ enable_table: v }),
                        },
                      ] as const
                    ).map((opt) => (
                      <div key={opt.key} className="pm-settings-row-between">
                        <div className="min-w-0">
                          <p className="pm-label text-[var(--pm-ink)]">{opt.label}</p>
                          <p className="pm-meta mt-0.5">{opt.desc}</p>
                        </div>
                        <SettingsSwitch
                          id={`pm-settings-mineru-${opt.key}`}
                          label={opt.label}
                          checked={opt.checked}
                          disabled={!mineruEnabled}
                          onCheckedChange={async (next) => {
                            opt.set(next)
                            try {
                              await saveMineru(opt.patch(next))
                            } catch {
                              opt.set(!next)
                            }
                          }}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
        </section>
          </>
        )}

        {/* 连接信息 / 局域网共享（发钥匙）：管理面 → 需 key.manage，
            且只在本机来源下显示（连别人的盒子时那是管别人的后端）。
            切来源的入口在左上角切换器里，始终可用。 */}
        {canManageKeys && isLocalSourceActive() && (
          <>
            <ConnectionInfoCard />
            <PairingCard />
          </>
        )}

        <InterfaceLanguageCard />
        <AccentThemeCard />

        <PermissionEntry allowed={identity?.capabilities?.["acl.manage"] === true}
          onOpen={() => setPermissionManagerOpen(true)} />

        {/* Advanced：调节 RAG 参数 → 同属配置面。原先**漏了门控**（member 也能看到）。 */}
        {canWriteConfig && (
        <section className="pm-settings-section">
          <div className="pm-settings-card pm-settings-fold-card">
          <button
            type="button"
            className={cn("pm-settings-fold-trigger", showAdvanced && "is-open")}
            onClick={() => {
              setShowAdvanced(!showAdvanced)
              if (!showAdvanced) {
                setTimeout(
                  () =>
                    document
                      .getElementById("pm-settings-advanced")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" }),
                  100,
                )
              }
            }}
            aria-expanded={showAdvanced}
          >
            <span className="pm-settings-card-kicker">{t("settings.advanced")}</span>
            <ChevronRight className="pm-settings-fold-chev" strokeWidth={1.75} />
          </button>

          <div
            id="pm-settings-advanced"
            className={cn("pm-config-fold", showAdvanced && "is-open")}
          >
            <div className="pm-config-fold-inner">
              <div className="pm-settings-fold-body">
                <div className="pm-settings-adv-stack">
                  {/* Enrichment */}
                  <div className="pm-settings-adv-block">
                    <div className="pm-settings-adv-head">
                      <h3 className="pm-settings-subhead">{t("settings.enrichment")}<HelpHint label={t("settings.enrichment")}>{t("settings.enrichmentDesc")}</HelpHint></h3>
                    </div>
                    <div className="pm-settings-adv-grid">
                      <div className="pm-settings-adv-field">
                        <FieldLabel>{t("settings.parallel")}</FieldLabel>
                        <Input
                          inputMode="numeric"
                          value={enrichMaxParallel}
                          onChange={(e) => setEnrichMaxParallel(e.target.value)}
                          onBlur={() => {
                            const v = parseInt(enrichMaxParallel) || 50
                            setEnrichMaxParallel(String(Math.max(1, Math.min(100, v))))
                            updateConfig("enrichment", {
                              max_parallel_context: v,
                              batch_poll_interval: 30,
                              enrichment_model: enrichModel,
                            }).catch(() => {})
                          }}
                        />
                      </div>
                    </div>
                  </div>

                  {/* Agentic RAG */}
                  <div className="pm-settings-adv-block">
                    <div className="pm-settings-adv-head">
                      <h3 className="pm-settings-subhead">{t("settings.agenticDefaults")}<HelpHint label={t("settings.agenticDefaults")}>{t("settings.agenticDesc")}</HelpHint></h3>
                    </div>
                    <div className="pm-settings-adv-toolbar">
                      <button
                        type="button"
                        className={cn("pm-field-chip", ragSearchMode === "hybrid" && "is-on")}
                        onClick={() => {
                          const m = ragSearchMode === "hybrid" ? "dense" : "hybrid"
                          setRagSearchMode(m)
                          _saveRag(m)
                        }}
                      >
                        {ragSearchMode === "hybrid" ? t("settings.hybrid") : t("settings.dense")}
                      </button>
                    </div>
                    <div className="pm-settings-adv-fields-stack">
                      <div className="pm-settings-adv-grid">
                        {(
                          [
                            {
                              label: t("settings.topK"),
                              value: ragTopK,
                              set: setRagTopK,
                              min: 1,
                              max: 100,
                              fallback: 20,
                            },
                            {
                              label: t("settings.rerankTopK"),
                              value: ragRerankTopK,
                              set: setRagRerankTopK,
                              min: 1,
                              max: 50,
                              fallback: 5,
                            },
                            {
                              label: t("settings.parallel"),
                              value: ragMaxParallel,
                              set: setRagMaxParallel,
                              min: 1,
                              max: 32,
                              fallback: 10,
                            },
                            {
                              label: t("settings.iter"),
                              value: ragMaxIter,
                              set: setRagMaxIter,
                              min: 1,
                              max: 20,
                              fallback: 8,
                            },
                          ] as const
                        ).map((field) => (
                          <div key={field.label} className="pm-settings-adv-field">
                            <FieldLabel>{field.label}</FieldLabel>
                            <Input
                              inputMode="numeric"
                              value={field.value}
                              onChange={(e) => field.set(e.target.value)}
                              onBlur={() => {
                                const v = parseInt(field.value) || field.fallback
                                field.set(String(Math.max(field.min, Math.min(field.max, v))))
                                _saveRag()
                              }}
                            />
                          </div>
                        ))}
                      </div>
                      {/* Dense-only: Min score — silk fold, no hard cut */}
                      <div
                        className={cn(
                          "pm-settings-adv-fold",
                          ragSearchMode === "dense" && "is-open",
                        )}
                      >
                        <div className="pm-settings-adv-fold-inner">
                          <div className="pm-settings-adv-grid pm-settings-adv-fold-pad">
                            <div className="pm-settings-adv-field">
                              <FieldLabel>{t("settings.minScore")}</FieldLabel>
                              <Input
                                inputMode="numeric"
                                value={ragMinScore}
                                onChange={(e) => setRagMinScore(e.target.value)}
                                onBlur={() => {
                                  const v = parseInt(ragMinScore) || 25
                                  setRagMinScore(String(Math.max(0, Math.min(100, v))))
                                  _saveRag()
                                }}
                              />
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Direct RAG */}
                  <div className="pm-settings-adv-block">
                    <div className="pm-settings-adv-head">
                      <h3 className="pm-settings-subhead">{t("settings.directDefaults")}<HelpHint label={t("settings.directDefaults")}>{t("settings.directDesc")}</HelpHint></h3>
                    </div>
                    <div className="pm-settings-adv-toolbar">
                      <button
                        type="button"
                        className={cn("pm-field-chip", dirRerankEnabled && "is-on")}
                        onClick={() => {
                          const n = !dirRerankEnabled
                          setDirRerankEnabled(n)
                          setDirTopK(n ? "20" : "10")
                          updateConfig("direct_rag", { use_reranker: n }).catch(() => {})
                        }}
                      >
                        {dirRerankEnabled ? t("settings.rerankOn") : t("settings.rerankOff")}
                      </button>
                      <button
                        type="button"
                        className={cn("pm-field-chip", dirSearchMode === "hybrid" && "is-on")}
                        onClick={() => {
                          const m = dirSearchMode === "hybrid" ? "dense" : "hybrid"
                          setDirSearchMode(m)
                          _saveDir(m)
                        }}
                      >
                        {dirSearchMode === "hybrid" ? t("settings.hybrid") : t("settings.dense")}
                      </button>
                    </div>
                    <div className="pm-settings-adv-fields-stack">
                      <div className="pm-settings-adv-grid">
                        <div className="pm-settings-adv-field">
                          <FieldLabel>{t("settings.topK")}</FieldLabel>
                          <Input
                            inputMode="numeric"
                            value={dirTopK}
                            onChange={(e) => setDirTopK(e.target.value)}
                            onBlur={() => {
                              const v = parseInt(dirTopK) || (dirRerankEnabled ? 20 : 10)
                              setDirTopK(String(Math.max(1, Math.min(100, v))))
                              _saveDir()
                            }}
                          />
                        </div>
                      </div>
                      {/* Rerank on: Rerank Top K */}
                      <div
                        className={cn(
                          "pm-settings-adv-fold",
                          dirRerankEnabled && "is-open",
                        )}
                      >
                        <div className="pm-settings-adv-fold-inner">
                          <div className="pm-settings-adv-grid pm-settings-adv-fold-pad">
                            <div className="pm-settings-adv-field">
                              <FieldLabel>{t("settings.rerankTopK")}</FieldLabel>
                              <Input
                                inputMode="numeric"
                                value={dirRerankTopK}
                                onChange={(e) => setDirRerankTopK(e.target.value)}
                                onBlur={() => {
                                  const v = parseInt(dirRerankTopK) || 5
                                  setDirRerankTopK(String(Math.max(1, Math.min(50, v))))
                                  _saveDir()
                                }}
                              />
                            </div>
                          </div>
                        </div>
                      </div>
                      {/* Dense: Min score */}
                      <div
                        className={cn(
                          "pm-settings-adv-fold",
                          dirSearchMode === "dense" && "is-open",
                        )}
                      >
                        <div className="pm-settings-adv-fold-inner">
                          <div className="pm-settings-adv-grid pm-settings-adv-fold-pad">
                            <div className="pm-settings-adv-field">
                              <FieldLabel>{t("settings.minScore")}</FieldLabel>
                              <Input
                                inputMode="numeric"
                                value={dirMinScore}
                                onChange={(e) => setDirMinScore(e.target.value)}
                                onBlur={() => {
                                  const v = parseInt(dirMinScore) || 25
                                  setDirMinScore(String(Math.max(0, Math.min(100, v))))
                                  _saveDir()
                                }}
                              />
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Local model download management */}
                  <div className="pm-settings-adv-block">
                    {(() => {
                      const LOCAL_BUNDLES = LOCAL_MODEL_BUNDLES
                      const allIds = LOCAL_MODEL_IDS
                      const allMembers = allIds
                        .map((id) => localModelCatalog.find((m) => m.id === id))
                        .filter(Boolean) as ModelStatus[]
                      const catalogKnown = allMembers.length > 0
                      const allDone =
                        catalogKnown && allMembers.every((m) => m.downloaded)
                      const anyDownloading = allMembers.some(
                        (m) =>
                          m.status === "downloading" ||
                          m.status === "extracting"
                      )
                      const anyExtracting = allMembers.some(
                        (m) => m.status === "extracting"
                      )
                      const downloadProgress = Math.max(
                        0,
                        ...allMembers
                          .filter(
                            (m) =>
                              m.status === "downloading" ||
                              m.status === "extracting"
                          )
                          .map((m) => Math.round(m.progress || 0)),
                        0
                      )
                      const deletingAll = allIds.some((id) =>
                        deletingModelIds.has(id)
                      )
                      const primaryActionLabel = anyExtracting
                        ? t("common.extracting")
                        : anyDownloading
                          ? t("settings.downloadingPct", { n: downloadProgress })
                          : t("common.download")
                      // Only crossfade on semantic phase change — not every % tick
                      const primaryActionPhase = anyExtracting
                        ? "extracting"
                        : anyDownloading
                          ? "downloading"
                          : "idle"

                      return (
                        <>
                    <div className="pm-settings-adv-head">
                      <div>
                        <h3 className="pm-settings-subhead">{t("settings.localDownloads")}<HelpHint label={t("settings.localDownloads")}>{t("settings.localDownloadsDesc")}</HelpHint></h3>
                      </div>
                      <div className="pm-settings-adv-toolbar">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            refreshModelDownloaded()
                            toast.success(t("settings.statusRefreshed"))
                          }}
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          {t("common.refresh")}
                        </Button>
                        {allDone ? (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setDeleteLocalModelsOpen(true)}
                            disabled={deletingAll || anyDownloading}
                          >
                            {deletingAll ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                            {t("common.delete")}
                          </Button>
                        ) : (
                          <Button
                            variant="default"
                            size="sm"
                            className={cn(
                              "pm-settings-dl-btn",
                              anyDownloading && "is-busy"
                            )}
                            style={
                              {
                                ["--pm-dl-pct" as string]: `${
                                  anyDownloading
                                    ? Math.min(
                                        100,
                                        Math.max(0, downloadProgress)
                                      )
                                    : 0
                                }%`,
                              } as CSSProperties
                            }
                            onClick={() => {
                              if (anyDownloading || deletingAll) return
                              setModelDownloadOpen(true)
                            }}
                            disabled={deletingAll}
                            aria-busy={anyDownloading || undefined}
                            title={
                              anyExtracting
                                ? t("settings.extractingOnnx")
                                : anyDownloading
                                  ? t("settings.downloadingTitle", { n: downloadProgress })
                                  : t("models.downloadLocal")
                            }
                          >
                            <span className="pm-settings-dl-btn-inner">
                              {anyDownloading ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Download className="h-3.5 w-3.5" />
                              )}
                              <span
                                className="pm-settings-dl-btn-text"
                                key={primaryActionPhase}
                              >
                                {primaryActionLabel}
                              </span>
                            </span>
                          </Button>
                        )}
                      </div>
                    </div>
                    <div className="pm-settings-local-model-stack">
                      {LOCAL_BUNDLES.map((bundle) => {
                        const members = bundle.modelIds
                          .map((id) => localModelCatalog.find((m) => m.id === id))
                          .filter(Boolean) as ModelStatus[]
                        const known = members.length > 0
                        const packDone =
                          known && members.every((m) => m.downloaded)
                        const anyPackDownloaded = members.some((m) => m.downloaded)
                        const anyPackDownloading = members.some(
                          (m) =>
                            m.status === "downloading" ||
                            m.status === "extracting"
                        )
                        const anyError = members.some((m) => m.status === "error")
                        const totalMb = members.reduce(
                          (s, m) => s + (m.size_mb || 0),
                          0
                        )
                        // Progress only on toolbar Download button — cards stay calm
                        const statusLabel = !known
                          ? t("common.unknown")
                          : anyPackDownloading
                            ? t("settings.inProgress")
                            : anyError
                              ? t("common.error")
                              : packDone
                                ? t("common.ready")
                                : anyPackDownloaded
                                  ? t("settings.partial")
                                  : t("settings.notDownloaded")
                        const badgeVariant = anyError
                          ? "destructive"
                          : packDone
                            ? "default"
                            : anyPackDownloading
                              ? "secondary"
                              : "outline"
                        return (
                          <div key={bundle.id} className="pm-settings-provider-card">
                            <div className="pm-settings-provider-top">
                              <div className="pm-settings-provider-name-row">
                                <span className="pm-settings-provider-name">
                                  {bundle.id === "file" ? t("settings.filePack") : t("settings.realtimePack")}
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <Badge
                                  variant={
                                    badgeVariant as
                                      | "default"
                                      | "secondary"
                                      | "destructive"
                                      | "outline"
                                  }
                                >
                                  {statusLabel}
                                </Badge>
                              </div>
                            </div>

                            <p className="pm-settings-provider-meta">
                              {bundle.id === "file" ? t("settings.filePackDesc") : t("settings.realtimePackDesc")}
                              {totalMb > 0 ? ` · ~${totalMb} MB` : ""}
                            </p>

                            {members.length > 0 && (
                              <ul className="pm-settings-local-model-parts">
                                {members.map((m) => (
                                  <li key={m.id}>
                                    <span>{m.display_name || m.id}</span>
                                    <span className="pm-settings-local-model-part-status">
                                      {m.downloaded
                                        ? t("common.ready")
                                        : m.status === "error"
                                          ? t("common.error")
                                          : anyPackDownloading
                                            ? "…"
                                            : "—"}
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )
                      })}
                      {localModelCatalog.length === 0 && (
                        <p className="pm-settings-adv-desc" style={{ margin: 0 }}>
                          {t("settings.loadingModelStatus")}
                        </p>
                      )}
                    </div>
                        </>
                      )
                    })()}
                  </div>

                  {/* Remote mode（重启后生效；瘦壳形态由桌面壳在启动时决定） */}
                  <div className="pm-settings-adv-row">
                    <div className="pm-settings-adv-row-text">
                      <h3 className="pm-settings-subhead">{t("remoteMode.settings.modeTitle")}</h3>
                      <p className="pm-settings-adv-desc">
                        {containerDeployment
                          ? t("remoteMode.containerHint")
                          : t("remoteMode.settings.modeDescNormal")}
                      </p>
                      {!containerDeployment && remoteRestartAsk && (
                        <div className="pm-remote-restart-note is-inline">
                          <span>{t("remoteMode.gate.restartRequired")}</span>
                          {desktopShellAvailable() && (
                            <div className="pm-remote-restart-note__actions">
                              <Button size="xs" onClick={() => void restartDesktopApp()}>
                                <RefreshCw className="h-3 w-3" strokeWidth={1.75} />
                                {t("remoteMode.gate.restartNow")}
                              </Button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                    <div className="pm-settings-adv-row-actions">
                      {containerDeployment ? (
                        <span className="shrink-0 rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground">
                          {(remoteMode ?? false)
                            ? t("remoteMode.settings.on")
                            : t("remoteMode.settings.off")}
                        </span>
                      ) : (
                        <SettingsSwitch
                          id="pm-settings-remote-mode"
                          label={t("remoteMode.settings.modeTitle")}
                          checked={remoteMode ?? false}
                          onCheckedChange={_toggleRemoteMode}
                        />
                      )}
                    </div>
                  </div>

                  {/* Developer mode */}
                  <div className="pm-settings-adv-row">
                    <div className="pm-settings-adv-row-text">
                      <h3 className="pm-settings-subhead">{t("settings.developerMode")}<HelpHint label={t("settings.developerMode")}>{t("settings.developerModeDesc")}</HelpHint></h3>
                    </div>
                    <div className="pm-settings-adv-row-actions">
                      <SettingsSwitch
                        id="pm-settings-dev"
                        label={t("settings.developerMode")}
                        checked={developerMode}
                        onCheckedChange={() => toggleDeveloperMode()}
                      />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
          </div>
        </section>
        )}

        {/* Dialogs */}
        <AddProviderDialog
          open={dialogOpen}
          provider={editingProvider}
          onOpenChange={setDialogOpen}
          onSaved={handleSaved}
        />

        <SimpleProviderDialog
          open={embDialogOpen}
          provider={editingEmb}
          title={t("settings.embeddingProvider")}
          kicker={t("settings.embeddingKicker")}
          fields={embFields}
          defaults={{ provider: "openai_compatible", batch_size: "10", is_default: "false" }}
          onOpenChange={setEmbDialogOpen}
          onSaved={() => {
            setEmbDialogOpen(false)
            setEditingEmb(null)
            fetchEmbProviders()
          }}
          onCreate={(data) => createEmbeddingProvider(data as Partial<EmbeddingProvider>)}
          onUpdate={(id, data) => updateEmbeddingProvider(id, data as Partial<EmbeddingProvider>)}
          modelFetchSection="embedding"
        />

        <SimpleProviderDialog
          open={rerankDialogOpen}
          provider={editingRerank}
          title={t("settings.rerankProvider")}
          kicker={t("settings.rerankKicker")}
          fields={rerankFields}
          defaults={{ provider: "openai_compatible", is_default: "false" }}
          onOpenChange={setRerankDialogOpen}
          onSaved={() => {
            setRerankDialogOpen(false)
            setEditingRerank(null)
            fetchRerankProviders()
          }}
          onCreate={(data) => createRerankProvider(data as Partial<RerankProvider>)}
          onUpdate={(id, data) => updateRerankProvider(id, data as Partial<RerankProvider>)}
          modelFetchSection="rerank"
        />

        <SimpleProviderDialog
          open={fileTransDialogOpen}
          provider={editingFileTrans}
          title={t("settings.fileTransProvider")}
          kicker={t("settings.fileTranscription")}
          fields={fileTransFields}
          getTransFields={getFileTransFields}
          defaults={{ adapter: ftAdapterOpts[0]?.value ?? "", is_active: "false", device: "auto" }}
          onOpenChange={(open) => {
            setFileTransDialogOpen(open)
            if (!open) setFileTransLangHints([])
          }}
          onSaved={() => {
            setFileTransDialogOpen(false)
            setEditingFileTrans(null)
            setFileTransLangHints([])
            fetchFileTransProviders()
          }}
          onCreate={async (data) => {
            const payload = { ...data }
            if (fileTransLangHints.length > 0) payload.language_hints_config = fileTransLangHints
            return createFileTranscriptionProvider(payload as Partial<TranscriptionProvider>)
          }}
          onUpdate={async (id, data) => {
            const payload = { ...data }
            payload.language_hints_config = fileTransLangHints
            return updateFileTranscriptionProvider(id, payload as Partial<TranscriptionProvider>)
          }}
          checkboxField="is_active"
          checkboxLabel={t("settings.setAsActive")}
          modelFetchSection="transcription"
          renderExtra={(form) => {
            if (form.adapter !== "openai_compatible") return null
            const add = () => setFileTransLangHints((prev) => [...prev, { code: "", label: "" }])
            const remove = (idx: number) =>
              setFileTransLangHints((prev) => prev.filter((_, i) => i !== idx))
            const update = (idx: number, field: string, value: string) =>
              setFileTransLangHints((prev) =>
                prev.map((item, i) => (i === idx ? { ...item, [field]: value } : item)),
              )
            return (
              <div className="space-y-2">
                <div className="pm-settings-row-between">
                  <FieldLabel className="mb-0">{t("settings.languageHints")}<HelpHint label={t("settings.languageHints")}>{t("settings.codesHelp")}</HelpHint></FieldLabel>
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={(e) => {
                      e.preventDefault()
                      add()
                    }}
                  >
                    <Plus className="h-3 w-3" />
                    {t("common.add")}
                  </Button>
                </div>
                {fileTransLangHints.map((hint, idx) => (
                  <div key={idx} className="flex gap-2 items-center">
                    <Input
                      className="flex-1"
                      placeholder={t("settings.codeEg")}
                      value={hint.code}
                      onChange={(e) => update(idx, "code", e.target.value)}
                    />
                    <Input
                      className="flex-1"
                      placeholder={t("settings.labelEg")}
                      value={hint.label}
                      onChange={(e) => update(idx, "label", e.target.value)}
                    />
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={(e) => {
                        e.preventDefault()
                        remove(idx)
                      }}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                ))}
              </div>
            )
          }}
        />

        <SimpleProviderDialog
          open={rtTransDialogOpen}
          provider={editingRtTrans}
          title={t("settings.rtTransProvider")}
          kicker={t("settings.realtimeTranscription")}
          fields={rtTransFields}
          getTransFields={getRtTransFields}
          defaults={{ adapter: rtAdapterOpts[0]?.value ?? "", is_active: "false", device: "auto" }}
          onOpenChange={setRtTransDialogOpen}
          onSaved={() => {
            setRtTransDialogOpen(false)
            setEditingRtTrans(null)
            fetchRtTransProviders()
          }}
          onCreate={(data) =>
            createRealtimeTranscriptionProvider(data as Partial<TranscriptionProvider>)
          }
          onUpdate={(id, data) =>
            updateRealtimeTranscriptionProvider(id, data as Partial<TranscriptionProvider>)
          }
          checkboxField="is_active"
          checkboxLabel={t("settings.setAsActive")}
          modelFetchSection="transcription"
        />

        <SimpleProviderDialog
          open={ltDialogOpen}
          provider={editingLt}
          title={t("settings.liveTranslation")}
          kicker={t("settings.liveTranslation")}
          fields={ltTransFields}
          defaults={{ model: DEFAULT_LIVE_TRANSLATE_MODEL, is_active: "true" }}
          onOpenChange={setLtDialogOpen}
          onSaved={() => {
            setLtDialogOpen(false)
            setEditingLt(null)
            fetchRtTransProviders()
          }}
          onCreate={(data) =>
            createRealtimeTranscriptionProvider({
              adapter: LIVE_TRANSLATE_ADAPTER,
              ...data,
            } as Partial<TranscriptionProvider>)
          }
          onUpdate={(id, data) =>
            updateRealtimeTranscriptionProvider(id, {
              adapter: LIVE_TRANSLATE_ADAPTER,
              ...data,
            } as Partial<TranscriptionProvider>)
          }
          checkboxField="is_active"
          checkboxLabel={t("settings.setAsActive")}
        />
      </div>

      <Dialog
        open={deleteLocalModelsOpen}
        onOpenChange={(v) => {
          if (deletingModelIds.size > 0) return
          setDeleteLocalModelsOpen(v)
        }}
      >
        <DialogContent
          className="pm-dialog pm-dialog-confirm sm:max-w-[320px]"
          showCloseButton={false}
        >
          <DialogHeader>
            <DialogKicker>{t("settings.localModels")}</DialogKicker>
            <DialogTitle>{t("settings.deleteLocalModelsQ")}</DialogTitle>
            <DialogDescription>
              {t("settings.deleteLocalModelsBody")}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={deletingModelIds.size > 0}
              onClick={() => setDeleteLocalModelsOpen(false)}
            >
              {t("common.cancel")}
            </Button>
            <Button
              type="button"
              variant="destructive-solid"
              size="sm"
              disabled={deletingModelIds.size > 0}
              onClick={() => void confirmDeleteLocalModels()}
            >
              {deletingModelIds.size > 0 ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : null}
              {t("common.delete")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ModelDownloadDialog
        open={modelDownloadOpen}
        onOpenChange={setModelDownloadOpen}
        onDownloadStart={() => {
          startPolling(true)
          void refreshModelDownloaded()
        }}
        onComplete={() => {
          fetchProviders()
          fetchEmbProviders()
          fetchRerankProviders()
          refreshModelDownloaded()
          startPolling()
        }}
      />
      <HotWordsManager open={hotWordsManagerOpen} onOpenChange={setHotWordsManagerOpen} />
      <PeopleManager open={peopleManagerOpen} onOpenChange={setPeopleManagerOpen} />
      <PermissionManagerDialog
        open={permissionManagerOpen}
        onOpenChange={setPermissionManagerOpen}
        isLocal={!!identity?.is_local}
      />
      <OneShotDashscopeDialog
        open={oneshotDialogOpen}
        onOpenChange={setOneshotDialogOpen}
        onSaved={refreshAfterOneshot}
      />
      <OneShotOpenRouterDialog
        open={openrouterDialogOpen}
        onOpenChange={setOpenrouterDialogOpen}
        onSaved={refreshAfterOneshot}
      />

    </div>
  )

}
