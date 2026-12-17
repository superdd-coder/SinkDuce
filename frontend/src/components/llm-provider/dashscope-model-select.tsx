import { useEffect, useState } from "react"
import { Loader2, RefreshCw } from "lucide-react"
import { getDashScopeASRModels, type DashScopeASRCatalog, type DashScopeASRMode } from "@/api/client"
import { Button } from "@/components/ui/button"
import { DropdownSelect } from "@/components/ui/dropdown-select"
import { useT } from "@/i18n/use-t"
import { asrOptions } from "./dashscope-asr"
import { SettingsSwitch } from "./settings-switch"

interface Props {
  mode: DashScopeASRMode
  providerId?: string
  apiKey: string
  value: string
  onChange: (value: string) => void
  keepDialect: boolean
  onDialectChange: (value: boolean) => void
}

export function DashScopeModelSelect({
  mode, providerId, apiKey, value, onChange, keepDialect, onDialectChange,
}: Props) {
  const t = useT()
  const [refresh, setRefresh] = useState(0)
  const [catalog, setCatalog] = useState<DashScopeASRCatalog>()
  useEffect(() => {
    const controller = new AbortController()
    setCatalog(undefined)
    const timer = window.setTimeout(() => {
      getDashScopeASRModels(mode, providerId, apiKey.trim(), controller.signal)
        .then(result => { if (!controller.signal.aborted) setCatalog(result) })
        .catch(() => { if (!controller.signal.aborted) setCatalog({ status: "offline", models: [] }) })
    }, apiKey && !apiKey.startsWith("****") ? 650 : 50)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [mode, providerId, apiKey, refresh])

  const selected = catalog?.models.find(m => m.id === value)
  const status = catalog?.status
  return <>
    <div className="flex gap-2">
      <DropdownSelect aria-label={t("library.model")} value={value} onChange={onChange}
        options={asrOptions(mode, value, catalog?.models.map(m => m.id) ?? [])}
        className="min-w-0 flex-1" />
      <Button type="button" variant="ghost" size="icon-sm" title={t("settings.fetchModels")}
        aria-label={t("settings.fetchModels")} disabled={!catalog} onClick={() => setRefresh(n => n + 1)}>
        {catalog ? <RefreshCw className="h-4 w-4" /> : <Loader2 className="h-4 w-4 animate-spin" />}
      </Button>
    </div>
    <p role="status" className="pm-settings-dlg-card-hint mt-1.5">
      {selected && t(selected.instant_words ? "settings.asrInstant" : "settings.asrCompiled",
        { n: selected.max_language_hints })}{" "}
      {status === "denied" ? t("settings.asrDenied") : status === "offline" ? t("settings.asrOffline")
        : status === "online" ? t(selected?.listed ? "settings.asrListed" : "settings.asrBuiltin") : null}
    </p>
    {selected?.supports_keep_dialect && (
      <div className="pm-settings-dlg-pref">
        <label htmlFor={`asr-dialect-${mode}`} className="pm-settings-dlg-pref-label">
          {t("settings.asrDialect")}
        </label>
        <SettingsSwitch id={`asr-dialect-${mode}`} label={t("settings.asrDialect")}
          checked={keepDialect} onCheckedChange={onDialectChange} />
      </div>
    )}
  </>
}
