import { useEffect, useState } from "react"
import { toast } from "sonner"
import { getGlobalAgentTools, setGlobalAgentTools, type AgentTool } from "@/api/client"
import { HelpHint } from "@/components/shared/help-hint"
import { Button } from "@/components/ui/button"
import { useT } from "@/i18n/use-t"
import { agentFeatures } from "@/lib/agent-features"
import { useAppStore } from "@/stores/app-store"
import { SettingsSwitch } from "./settings-switch"

const disabledIds = (tools: AgentTool[]) => tools.filter(tool => !tool.enabled).map(tool => tool.id)

export function GlobalAgentToolsSettings() {
  const t = useT()
  const active = useAppStore(state => state.sidebarView === "llm_provider")
  const [tools, setTools] = useState<AgentTool[]>([])
  const [disabled, setDisabled] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [retry, setRetry] = useState(0)
  const changed = tools.some(tool => tool.enabled === disabled.includes(tool.id))

  useEffect(() => {
    if (!active || changed) return
    let current = true
    setBusy(true)
    setError("")
    void getGlobalAgentTools().then(catalog => {
      if (!current) return
      setTools(catalog)
      setDisabled(disabledIds(catalog))
    }).catch(problem => {
      if (current) setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    }).finally(() => { if (current) setBusy(false) })
    return () => { current = false }
  }, [active, changed, retry, t])

  async function save() {
    setBusy(true)
    setError("")
    try {
      await setGlobalAgentTools(disabled)
      setTools(previous => previous.map(tool => ({ ...tool, enabled: !disabled.includes(tool.id) })))
      toast.success(t("agentWorkspace.saved"))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    } finally {
      setBusy(false)
    }
  }

  return <section className="pm-settings-section">
    <div className="pm-settings-card" aria-busy={busy}>
      <div className="pm-settings-card-head">
        <div className="pm-settings-card-head-text">
          <h2 className="pm-settings-card-kicker">{t("agentWorkspace.globalTools")}
            <HelpHint label={t("agentWorkspace.globalTools")}>{t("agentWorkspace.globalToolsHelp")}</HelpHint>
          </h2>
        </div>
        {changed && <div className="pm-settings-adv-row-actions">
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => setDisabled(disabledIds(tools))}>{t("agentWorkspace.cancel")}</Button>
          <Button size="sm" disabled={busy} onClick={() => void save()}>{t("agentWorkspace.save")}</Button>
        </div>}
        {error && !changed && <Button size="sm" variant="outline" disabled={busy}
          onClick={() => setRetry(n => n + 1)}>{t("agentWorkspace.refresh")}</Button>}
      </div>
      {error && <p role="alert" className="pm-settings-adv-desc">{error}</p>}
      <div className="pm-settings-card-body">
        {agentFeatures(tools).map(feature => {
          const ids = new Set(feature.tools.map(tool => tool.id))
          const off = feature.tools.filter(tool => disabled.includes(tool.id)).length
          const label = t(`agentWorkspace.feature.${feature.id}`)
          const unavailable = feature.tools.every(tool => !tool.available || (feature.id === "code" && tool.id === "list_conversation_files"))
          return <div className="pm-settings-adv-row" key={feature.id}>
            <div className="pm-settings-adv-row-text">
              <h3 className="pm-settings-subhead">
                <label htmlFor={`agent-global-${feature.id}`}>{label}</label>
                {feature.id === "code" && <HelpHint label={label}>{t("agentWorkspace.codeHelp")}</HelpHint>}
              </h3>
              {off > 0 && off < ids.size && <p className="pm-settings-adv-desc">{t("agentWorkspace.partiallyEnabled")}</p>}
              {unavailable && <p className="pm-settings-adv-desc">{t("agentWorkspace.toolUnavailable")}</p>}
            </div>
            <div className="pm-settings-adv-row-actions">
              <SettingsSwitch id={`agent-global-${feature.id}`} label={label}
                checked={off === 0} disabled={busy} onCheckedChange={next => {
                  setDisabled(current => next ? current.filter(id => !ids.has(id)) : [...new Set([...current, ...ids])])
                }} />
            </div>
          </div>
        })}
      </div>
    </div>
  </section>
}
