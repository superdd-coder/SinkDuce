import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react"
import { ArrowLeft, Archive, Copy, FolderPlus, MessageCircle, Search, UserRound, Users, X, BookOpen, Bot, FileUp, FolderUp, Globe, Plus } from "lucide-react"
import {
  archiveAgentPreset, getAgentWorkspace, getLLMProviders, importSkillArchive, importSkillFolder, importWorkspaceSkill, saveAgentPreset, saveWorkspaceSkill,
  setAccountSkill, setGlobalSkillEnabled, type AccountSkill, type AgentDraft, type AgentPreset,
  type AgentScope, type AgentWorkspace, type SkillDraft,
} from "@/api/client"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { DropdownSelect } from "@/components/ui/dropdown-select"
import { FieldLabel } from "@/components/ui/field-label"
import { Input } from "@/components/ui/input"
import { MenuCheck, MenuItem } from "@/components/ui/menu"
import { Tabs, TabsContent, TabsIndicator, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { SettingsSwitch } from "@/components/llm-provider/settings-switch"
import { useT } from "@/i18n/use-t"
import { toast } from "sonner"
import { agentModels, catalogRows, skillChoices, type Shelf } from "@/lib/agent-catalog"
import { newId } from "@/lib/uuid"
import { agentFeatures, availableFeatureTools } from "@/lib/agent-features"
import { useAppStore } from "@/stores/app-store"
import { groupSections } from "@/lib/skill-groups"
import { SkillGroupDialog, SkillGroups, type GroupAction } from "./skill-groups"
import { AgentPreview } from "./agent-preview"
import { FilePickerButton } from "./file-picker-button"
import "./agent-workspace.css"

const newAgent: AgentDraft = {
  name: "", description: "", provider_id: "", model: "", instructions: "", scope: "private",
  role_ids: [], skill_ids: [], tool_ids: [],
}
const newSkill: SkillDraft = { name: "", description: "", body: "", global_visible: false }
const agentKey = () => new URLSearchParams(window.location.search).get("agent")
const membership = (ids: string[], id: string) => ids.includes(id) ? ids.filter(item => item !== id) : [...ids, id]

export function AgentWorkspaceView({ active }: { active: boolean }) {
  const t = useT()
  const [shelf, setShelf] = useState<Shelf>("all")
  const [search, setSearch] = useState("")
  const [pending, setPending] = useState(false)
  const latest = useRef(0)
  const changeShelf = (value: Shelf) => { setShelf(value); setSearch("") }
  const [workspace, setWorkspace] = useState<AgentWorkspace>()
  const [selection, setSelection] = useState<string | null>(agentKey)
  const [copyDraft, setCopyDraft] = useState<AgentDraft>()
  const [groupAction, setGroupAction] = useState<GroupAction>()
  const [skillEditor, setSkillEditor] = useState<AccountSkill | "new" | null>(null)
  const [markdownDraft, setMarkdownDraft] = useState<{ id: string; content: string }>()
  const [error, setError] = useState("")
  const skillSettingsId = useAppStore(state => state.skillSettingsId)
  const accountId = useAppStore(state => state.identity?.actor_id)
  const roleId = useAppStore(state => state.identity?.role_id)
  const reload = useCallback(async () => {
    const version = ++latest.current
    try {
      const result = await getAgentWorkspace()
      if (version !== latest.current) return
      setWorkspace(result)
      setError("")
      const store = useAppStore.getState()
      if (store.sidebarView === "agents" && store.skillSettingsId) {
        const skill = result.skills.find(row => row.id === store.skillSettingsId && row.available)
        store.setSkillSettingsId(null)
        if (!skill) { setError(t("agentWorkspace.unavailableSkill")); return }
        setSelection(null)
        setSearch("")
        setShelf(skill.joined ? "skills" : "global")
        setSkillEditor(skill)
      }
    } catch (problem) {
      if (version === latest.current) setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    }
  }, [t])

  useEffect(() => {
    if (active && skillSettingsId) void reload()
  }, [active, skillSettingsId, reload])
  useEffect(() => {
    if (!active) return
    if (!useAppStore.getState().skillSettingsId) void reload()
    let stopped = false
    void getLLMProviders().then(providers => {
      if (!stopped) useAppStore.getState().setProviders(providers)
    }).catch(() => {})
    return () => { stopped = true }
  }, [active, reload, accountId, roleId])
  useEffect(() => {
    const restore = () => { if (active) { setSelection(agentKey()) } }
    window.addEventListener("popstate", restore)
    return () => window.removeEventListener("popstate", restore)
  }, [active])

  function openAgent(id: string | null) {
    const url = new URL(window.location.href)
    if (id) url.searchParams.set("agent", id)
    else url.searchParams.delete("agent")
    if (agentKey() !== id) {
      if (agentKey()) window.history.replaceState(window.history.state, "", url)
      else window.history.pushState(window.history.state, "", url)
    }
    setSelection(id)
  }

  async function act(operation: () => Promise<unknown>) {
    if (pending) return
    setPending(true)
    try {
      await operation()
      await reload()
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    } finally { setPending(false) }
  }

  function inspectImportedSkill(skill: AccountSkill) {
    if (skill.requires_scripts || skill.ignored_files?.length) setSkillEditor(skill)
  }

  async function importFile(file: File) {
    if (file.name.toLowerCase().endsWith(".zip")) {
      const { skills } = await importSkillArchive(file)
      const flagged = skills.find(skill => skill.requires_scripts || skill.ignored_files?.length)
      if (flagged) inspectImportedSkill(flagged)
      return
    }
    if (file.size > 48_000) throw new Error(t("agentWorkspace.skillFileTooLarge"))
    const markdown = await file.text()
    try {
      inspectImportedSkill(await importWorkspaceSkill(markdown))
    } catch (problem) {
      if (problem && typeof problem === "object" && "code" in problem && problem.code === "skill_metadata_required") {
        setMarkdownDraft({ id: newId(), content: markdown })
        setSkillEditor("new")
      } else throw problem
    }
  }

  async function startChat(id: string) {
    if (pending) return
    setPending(true)
    const store = useAppStore.getState()
    try {
      await store.initSession()
      store.setActiveAgentId(id)
      openAgent(null)
      store.setSidebarView("chat")
      void store.refreshSessionList()
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    } finally { setPending(false) }
  }

  const alert = error && <div className="sd-agent-actions">
    <p role="alert" className="sd-agent-error">{error}</p>
    <Button size="sm" variant="outline" onClick={() => void reload()}>{t("agentWorkspace.refresh")}</Button>
  </div>
  const groups = [
    { title: t("agentWorkspace.agents"), items: [
      { value: "all", label: t("agentWorkspace.allAgents"), icon: Bot },
      { value: "mine", label: t("agentWorkspace.myAgents"), icon: UserRound },
      { value: "shared", label: t("agentWorkspace.sharedAgents"), icon: Users },
    ] },
    { title: t("agentWorkspace.skills"), items: [
      { value: "skills", label: t("agentWorkspace.mySkills"), icon: BookOpen },
      { value: "global", label: t("agentWorkspace.globalSkills"), icon: Globe },
    ] },
  ] as const
  const options = groups.flatMap(group => [...group.items])
  const title = options.find(item => item.value === shelf)?.label
  const selected = workspace?.agents.find(agent => selection === agent.id)
  const catalog = workspace && catalogRows(workspace, shelf, search)
  const personal = shelf === "skills"
  const sections = workspace && personal ? groupSections(workspace, search) : []
  const searchLabel = t(catalog?.isSkills ? "agentWorkspace.searchSkills" : "agentWorkspace.searchAgents")
  function showImports() { changeShelf("skills") }

  return <div className="pm-shell-workspace sd-agent-workspace">
    {!selection && <aside className="pm-shell-collections sd-project-rail sd-agent-rail" aria-label={t("agentWorkspace.title")}>
      <div className="pm-shell-collections-surface">
        <nav className="pm-shell-col-list">
          {groups.map(group => <div key={group.title}>
            <div className="pm-shell-collections-head pm-rail-head">
              <h2 className="pm-shell-collections-title pm-rail-title">{group.title}</h2>
            </div>
            {group.items.map(({ value, label, icon: Icon }) => {
              const rows = workspace && catalogRows(workspace, value, "")
              return <button key={value} type="button" aria-current={shelf === value ? "page" : undefined}
                className={`pm-shell-col-row ${shelf === value ? "is-active" : ""}`} onClick={() => changeShelf(value)}>
                <Icon size={16}/><span className="pm-shell-col-name">{label}</span>
                {rows && <span className="sd-project-count">{rows.agents.length + rows.skills.length}</span>}
              </button>
            })}
          </div>)}
        </nav>
      </div>
    </aside>}
    <div className="pm-shell-stage-slot">
      <section className="pm-stage pm-float-surface sd-agent-stage" aria-label={t("agentWorkspace.title")} aria-busy={!workspace && !error}>
        {alert}
        {workspace && selection && (selection === "new" || selected
          ? <AgentEditor key={selection} workspace={workspace} existing={selected} initialDraft={copyDraft}
              onBack={() => openAgent(null)} onChat={() => void startChat(selection)} starting={pending}
              onSaved={async id => { await reload(); openAgent(id); toast.success(t("agentWorkspace.saved")) }}
              onCopy={draft => { setCopyDraft(draft); openAgent("new") }}
              onArchived={async () => { openAgent(null); await reload() }} />
          : <div className="sd-agent-empty"><p>{t("agentWorkspace.unavailableAgent")}</p>
            <Button variant="outline" onClick={() => openAgent(null)}><ArrowLeft/>{t("agentWorkspace.agents")}</Button></div>)}
        {!selection && workspace && catalog && <>
          <header className="sd-agent-stage-head">
            <h1 className="pm-chat-stage-title">{title}</h1>
            <div className="sd-agent-mobile-nav">
              <DropdownSelect size="sm" aria-label={t("agentWorkspace.title")} value={shelf}
                options={options} onChange={value => changeShelf(value as Shelf)} />
            </div>
            <label className="sd-library-search">
              <Search size={15} />
              <input value={search} onChange={event => setSearch(event.target.value)} aria-label={searchLabel} placeholder={searchLabel} />
              {search && <button type="button" aria-label={t("common.clear")} onClick={() => setSearch("")}><X size={14}/></button>}
            </label>
            <div className="sd-agent-actions">
              {catalog.isSkills ? <>
                {personal && <Button size="icon-sm" variant="ghost" title={t("agentWorkspace.newGroup")}
                  aria-label={t("agentWorkspace.newGroup")} disabled={pending} onClick={() => setGroupAction({ kind: "create" })}>
                  <FolderPlus/>
                </Button>}
                <FilePickerButton label={t("agentWorkspace.importSkill")} icon={<FileUp />} iconOnly disabled={pending}
                  accept=".md,.zip,text/markdown,application/zip" onSelect={([file]) => void act(async () => { await importFile(file); showImports() })} />
                <FilePickerButton label={t("agentWorkspace.importFolder")} icon={<FolderUp />} iconOnly folder disabled={pending} onSelect={files => {
                  void act(async () => {
                    const { skills } = await importSkillFolder(files)
                    const flagged = skills.find(skill => skill.requires_scripts || skill.ignored_files?.length)
                    if (flagged) inspectImportedSkill(flagged)
                    showImports()
                  })
                }} />
                <Button size="sm" aria-label={t("agentWorkspace.newSkill")} onClick={() => { setMarkdownDraft(undefined); setSkillEditor("new") }}>
                  <Plus /><span>{t("agentWorkspace.newSkill")}</span>
                </Button>
              </> : <Button size="sm" aria-label={t("agentWorkspace.newAgent")} onClick={() => { setCopyDraft(undefined); openAgent("new") }}>
                <Plus /><span>{t("agentWorkspace.newAgent")}</span>
              </Button>}
            </div>
          </header>
          <div className="sd-agent-panel" id={personal ? "skill-group-panel" : undefined} key={shelf}>
            {!catalog.isSkills && <div className="sd-agent-grid">
              {catalog.agents.map(agent => <article className="sd-agent-card" key={agent.id}>
                <button className="sd-agent-card-main" type="button" onClick={() => openAgent(agent.id)}>
                  <span className="sd-agent-card-heading"><Bot size={18} />
                    <strong className="truncate" title={agent.name}>{agent.name}</strong>
                  </span>
                  {agent.description && <span className="line-clamp-2" title={agent.description}>{agent.description}</span>}
                </button>
                <div className="sd-agent-card-meta">
                  <span className="truncate" title={agent.model}>{agent.model}</span>
                  <span>{t(`agentWorkspace.scope.${agent.scope}`)}</span>
                  <Button size="icon-sm" variant="outline" disabled={pending} title={t("agentWorkspace.startChat")}
                    aria-label={`${t("agentWorkspace.startChat")} · ${agent.name}`} onClick={() => void startChat(agent.id)}><MessageCircle /></Button>
                </div>
              </article>)}
            </div>}
            {personal && <SkillGroups key={workspace.account_id} account={workspace.account_id} sections={sections}
              filtered={!!search.trim()} busy={pending} act={act} edit={setGroupAction}
              renderRow={(skill, handle) => <SkillRow skill={skill} handle={handle} personal
                workspace={workspace} pending={pending} open={setSkillEditor} act={act}/>} />}
            {shelf === "global" && <div className="sd-agent-skill-list">
              {catalog.skills.map(skill => <SkillRow key={skill.id} skill={skill} workspace={workspace}
                pending={pending} open={setSkillEditor} act={act}/>)}
            </div>}
            {!catalog.skills.length && !catalog.agents.length && !sections.length && <div className="sd-agent-empty">
              {catalog.isSkills ? <BookOpen size={26}/> : <Bot size={26}/>}
              {search.trim() ? <><p>{t("agentWorkspace.noMatches")}</p>
                <Button size="sm" variant="outline" onClick={() => setSearch("")}>{t("common.clear")}</Button></> :
                <><p>{t(!catalog.isSkills ? "agentWorkspace.noAgents" : personal ? "agentWorkspace.noSkills" : "agentWorkspace.noGlobal")}</p>
                  {personal && <Button size="sm" variant="outline" onClick={() => changeShelf("global")}>{t("agentWorkspace.browse")}</Button>}
                  {!catalog.isSkills && <p>{t("agentWorkspace.agentHint")}</p>}</>}
            </div>}
          </div>
          {groupAction && <SkillGroupDialog action={groupAction} close={() => setGroupAction(undefined)}
            saved={() => {
              if (groupAction.kind === "create") { setSearch(""); document.getElementById("skill-group-panel")?.scrollTo(0, 0) }
              setGroupAction(undefined)
              void reload()
            }}/>}
          {skillEditor && <SkillEditor key={skillEditor === "new" ? (markdownDraft?.id ?? "new") : skillEditor.id}
            markdownDraft={skillEditor === "new" ? markdownDraft?.content : undefined}
            skill={skillEditor === "new" ? undefined : skillEditor} editable={skillEditor === "new" || skillEditor.owner_id === workspace.account_id}
            onJoin={async id => { await setAccountSkill(id, true); changeShelf("skills") }}
            canPublish={workspace.can_publish} onClose={() => setSkillEditor(null)}
            onSaved={() => { if (skillEditor === "new") showImports(); setSkillEditor(null); void reload(); toast.success(t("agentWorkspace.saved")) }} />}
        </>}
      </section>
    </div>
  </div>
}

function SkillRow({ skill, handle, personal, workspace, pending, open, act }: {
  skill: AccountSkill; handle?: ReactNode; personal?: boolean; workspace: AgentWorkspace; pending: boolean
  open: (skill: AccountSkill) => void; act: (operation: () => Promise<unknown>) => Promise<void>
}) {
  const t = useT()
  const name = skill.available ? skill.name : t("agentWorkspace.unavailableSkill")
  const off = skill.globally_enabled === false
  return <div className="sd-agent-skill">
    {handle}
    <button type="button" className="sd-agent-skill-title" disabled={!skill.available} onClick={() => open(skill)}
      title={skill.available ? `${name}\n${skill.description}` : name}>
      <span className="sd-skill-visibility" title={t(skill.global_visible ? "agentWorkspace.scope.global" : "agentWorkspace.scope.private")}
        role="img" aria-label={t(skill.global_visible ? "agentWorkspace.scope.global" : "agentWorkspace.scope.private")}>
        {skill.global_visible ? <Globe size={15}/> : <UserRound size={15}/>}
      </span>
      <span className="sd-agent-skill-option-text"><span>{name}</span>
        <span className="sd-agent-skill-option-description">{skill.available && skill.description}</span>
      </span>
    </button>
    {off && <span className="sd-agent-muted">{t("agentWorkspace.globalDisabled")}</span>}
    {personal ? <>
      <div className="sd-agent-remove">
        {skill.owner_id !== workspace.account_id && <Button variant="ghost" size="icon-sm" disabled={pending}
          title={t("agentWorkspace.remove")} aria-label={`${t("agentWorkspace.remove")} · ${name}`}
          onClick={() => void act(() => setAccountSkill(skill.id, null))}><X /></Button>}
      </div>
      <SettingsSwitch id={`account-skill-${skill.id}`} label={`${name} · ${t("agentWorkspace.enabledHere")}`}
        checked={skill.available && skill.enabled && !off} disabled={pending || !skill.available || off}
        onCheckedChange={next => void act(() => setAccountSkill(skill.id, next))} />
    </> : <>
      {!off && (skill.joined ? <span className="sd-agent-muted">{t("agentWorkspace.joined")}</span>
        : <Button variant="outline" size="sm" disabled={pending || !skill.available} title={t("agentWorkspace.join")}
          aria-label={`${t("agentWorkspace.join")} · ${name}`}
          onClick={() => void act(() => setAccountSkill(skill.id, true))}><Plus/>{t("agentWorkspace.join")}</Button>)}
      {workspace.can_publish && <label className="sd-agent-global sd-agent-muted" title={t("agentWorkspace.globalSwitchHelp")}>
        {t("agentWorkspace.globalEnabled")}
        <SettingsSwitch id={`global-skill-${skill.id}`} label={`${t("agentWorkspace.globalEnabled")} · ${name}`}
          checked={!off} disabled={pending} onCheckedChange={next => void act(() => setGlobalSkillEnabled(skill.id, next))} />
      </label>}
    </>}
  </div>
}

function AgentOption({ children, checked, mixed = false, disabled, onClick, title }: {
  children: ReactNode; checked: boolean; mixed?: boolean; disabled?: boolean; onClick: () => void; title?: string
}) {
  return <MenuItem className="sd-agent-option" role="checkbox" aria-checked={mixed ? "mixed" : checked}
    active={mixed} disabled={disabled} title={title} onClick={onClick}>
    <span className="sd-agent-option-label">{children}</span>
    <MenuCheck checked={checked} mixed={mixed} />
  </MenuItem>
}

function AgentEditor({ workspace, existing, initialDraft, onBack, onChat, starting, onSaved, onCopy, onArchived }: {
  workspace: AgentWorkspace; existing?: AgentPreset; initialDraft?: AgentDraft;
  onBack: () => void; onChat: () => void; starting: boolean
  onSaved: (id: string) => Promise<void>; onCopy: (draft: AgentDraft) => void; onArchived: () => Promise<void>
}) {
  const t = useT()
  const fieldId = useId()
  const [archiveOpen, setArchiveOpen] = useState(false)
  const providers = useAppStore(state => state.providers)
  const [draft, setDraft] = useState<AgentDraft>(() => existing ?? initialDraft ?? newAgent)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [confirmPublish, setConfirmPublish] = useState(false)
  const owned = !existing || existing.owner_id === workspace.account_id
  // A background reload must not advance the revision used to save this draft.
  const [baseline, setBaseline] = useState(existing)
  const [discard, setDiscard] = useState(false)
  const [preview, setPreview] = useState(false)
  const [query, setQuery] = useState("")
  const dirty = JSON.stringify(baseline ?? newAgent) !== JSON.stringify(draft)
  const models = agentModels(providers)
  const privateDependencies = draft.scope === "private" ? [] :
    workspace.skills.filter(skill => draft.skill_ids.includes(skill.id) && !skill.global_visible)
  const missing = draft.skill_ids.filter(id => !workspace.skills.some(skill => skill.id === id && skill.available && skill.globally_enabled !== false))
  const { listed: listedSkills, all, cleared } = skillChoices(workspace.skills, draft.skill_ids, query)
  const skillLimit = 50 // AgentDraft.skill_ids in the API
  const features = agentFeatures(workspace.tools)
  const selectableToolIds = features.flatMap(availableFeatureTools).map(tool => tool.id)
  const selectedTools = new Set(draft.tool_ids)
  const chosen = models.find(item => item.provider_id === draft.provider_id && item.model === draft.model)
  const validModel = Boolean(chosen)
  const invalid = !draft.name.trim() || !validModel || (draft.scope === "roles" && !draft.role_ids.length)
  const update = <Key extends keyof AgentDraft>(key: Key, value: AgentDraft[Key]) => {
    setConfirmPublish(false)
    setDraft(current => ({ ...current, [key]: value }))
  }

  async function save() {
    if (busy || invalid || !owned) return
    if (privateDependencies.length && !confirmPublish) {
      setConfirmPublish(true)
      return
    }
    setBusy(true)
    setError("")
    try {
      const saved = await saveAgentPreset(draft, baseline, confirmPublish)
      setConfirmPublish(false)
      setBaseline(saved)
      setDraft(saved)
      await onSaved(saved.id)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
    } finally {
      setBusy(false)
    }
  }

  const heading = existing?.name || t("agentWorkspace.newAgent")
  return <>
    <header className="sd-agent-stage-head sd-agent-edit-head">
      <Button size="icon-sm" variant="ghost" disabled={busy || starting} aria-label={t("agentWorkspace.agents")}
        onClick={() => dirty ? setDiscard(true) : onBack()}><ArrowLeft /></Button>
      <h1 className="pm-chat-stage-title" title={heading}>{heading}</h1>
      <div className="sd-agent-actions">
        {existing && <Button variant="ghost" size="icon-sm" title={t("agentWorkspace.copy")} aria-label={t("agentWorkspace.copy")}
          disabled={busy || starting} onClick={() => onCopy({
            ...draft, name: `${draft.name.slice(0, 84)} — ${t("agentWorkspace.copy")}`, scope: "private", role_ids: [],
            skill_ids: draft.skill_ids.filter(id => workspace.skills.some(skill => skill.id === id)),
          })}><Copy /></Button>}
        {existing && (owned || workspace.can_manage_shared) && <Button variant="ghost" size="icon-sm" title={t("agentWorkspace.archive")}
          aria-label={t("agentWorkspace.archive")} disabled={busy || starting} onClick={() => setArchiveOpen(true)}><Archive /></Button>}
        <Button className="sd-agent-preview-toggle" size="sm" variant="outline" aria-pressed={preview} onClick={() => setPreview(!preview)}>
          {t(preview ? "agentWorkspace.configure" : "agentWorkspace.preview")}
        </Button>
        {existing && !dirty ? <Button size="sm" disabled={busy || starting} onClick={onChat} aria-label={t("agentWorkspace.startChat")}>
          <MessageCircle/><span>{t("agentWorkspace.startChat")}</span>
        </Button> : owned && <Button size="sm" disabled={invalid || busy || starting} onClick={() => void save()}>{t("agentWorkspace.save")}</Button>}
      </div>
    </header>
    {error && <p role="alert" className="sd-agent-error">{error}</p>}
    <div className="sd-agent-detail" data-preview={preview}>
      <Tabs className="sd-agent-editor-pane" defaultValue="configure">
        <TabsList aria-label={t("agentWorkspace.configure")}>
          <TabsTrigger value="configure">{t("agentWorkspace.configure")}</TabsTrigger>
          <TabsTrigger value="capabilities">{t("agentWorkspace.capabilities")}</TabsTrigger>
          <TabsIndicator/>
        </TabsList>
        <TabsContent value="configure" className="sd-agent-editor-scroll">
          <fieldset className="sd-agent-editor" disabled={!owned || busy || starting}>
          <div className="sd-agent-field">
            <FieldLabel htmlFor={`${fieldId}-name`}>{t("agentWorkspace.name")}</FieldLabel>
            <Input id={`${fieldId}-name`} value={draft.name} maxLength={100}
              onChange={event => update("name", event.target.value)} required />
          </div>
          <div className="sd-agent-field">
            <FieldLabel htmlFor={`${fieldId}-description`}>{t("agentWorkspace.description")}</FieldLabel>
            <Input id={`${fieldId}-description`} value={draft.description} maxLength={600}
              onChange={event => update("description", event.target.value)} />
          </div>
          <div className="sd-agent-field">
            <FieldLabel htmlFor={`${fieldId}-model`}>{t("agentWorkspace.model")}</FieldLabel>
            <DropdownSelect id={`${fieldId}-model`} value={chosen?.value ?? ""} options={models}
              disabled={!owned || busy || starting || !models.length} searchable
              placeholder={draft.model || t("agentWorkspace.chooseModel")}
              valueContent={chosen ? <span className="truncate">{chosen.model} · {chosen.detail}</span> : undefined}
              onChange={value => {
                const model = models.find(item => item.value === value)
                if (model) setDraft(current => ({ ...current, provider_id: model.provider_id, model: model.model }))
              }} />
            {owned && !validModel && (!models.length || draft.model) &&
              <p className="sd-agent-muted">{t(models.length ? "agentWorkspace.chooseModel" : "agentWorkspace.noModel")}</p>}
          </div>
          <div className="sd-agent-field">
            <FieldLabel htmlFor={`${fieldId}-instructions`}>{t("agentWorkspace.instructions")}</FieldLabel>
            <Textarea id={`${fieldId}-instructions`} className="sd-agent-instructions" rows={7} placeholder={t("agentWorkspace.instructionsHint")} maxLength={16000}
              value={draft.instructions} onChange={event => update("instructions", event.target.value)} />
          </div>
          <div className="sd-agent-field">
            <FieldLabel htmlFor={`${fieldId}-scope`}>{t("agentWorkspace.sharing")}</FieldLabel>
            <DropdownSelect id={`${fieldId}-scope`} value={draft.scope} disabled={!owned || busy || starting} onChange={value => {
              const scope = value as AgentScope
              setConfirmPublish(false)
              setDraft(current => ({ ...current, scope, role_ids: scope === "roles" ? current.role_ids : [] }))
            }} options={(["private", "global", "roles"] as const).map(scope => ({
              value: scope, label: t(`agentWorkspace.scope.${scope}`),
            }))} />
          </div>
          {draft.scope === "roles" && <div className="sd-agent-options">
            {workspace.roles.map(role => <AgentOption key={role.id} checked={draft.role_ids.includes(role.id)}
              onClick={() => update("role_ids", membership(draft.role_ids, role.id))}>{role.name}</AgentOption>)}
          </div>}
          </fieldset>
        </TabsContent>
        <TabsContent value="capabilities" className="sd-agent-editor-scroll">
          <fieldset className="sd-agent-editor" disabled={!owned || busy || starting}>
          <section className="sd-agent-option-group">
            <div className="sd-agent-section-head">
              <h3 className="pm-settings-subhead">{t("agentWorkspace.skills")}</h3>
              <div className="sd-agent-actions">
                <Button type="button" variant="ghost" size="xs" aria-label={t("agentWorkspace.selectAllSkills")}
                  disabled={all.length === draft.skill_ids.length || all.length > skillLimit}
                  onClick={() => update("skill_ids", all)}>
                  {t("agentWorkspace.selectAll")}
                </Button>
                <Button type="button" variant="ghost" size="xs" disabled={cleared.length === draft.skill_ids.length}
                  onClick={() => update("skill_ids", cleared)}>{t("common.clear")}</Button>
              </div>
            </div>
            {workspace.skills.length > skillLimit && <p className="sd-agent-muted">{t("agentWorkspace.skillLimit", { count: draft.skill_ids.length, max: skillLimit })}</p>}
            {workspace.skills.length > 6 && <label className="sd-library-search">
              <Search size={15}/><input type="search" value={query} onChange={event => setQuery(event.target.value)}
                aria-label={t("agentWorkspace.searchSkills")} placeholder={t("agentWorkspace.searchSkills")} />
            </label>}
            <div className="sd-agent-options sd-agent-skill-options">
              {listedSkills.map(skill => {
                const name = skill.available ? skill.name : t("agentWorkspace.unavailableSkill")
                const description = skill.available ? skill.description : ""
                return <AgentOption key={skill.id} checked={draft.skill_ids.includes(skill.id)}
                  disabled={!draft.skill_ids.includes(skill.id) && draft.skill_ids.length >= skillLimit}
                  title={description ? `${name}\n${description}` : name}
                  onClick={() => update("skill_ids", membership(draft.skill_ids, skill.id))}>
                  <span className="sd-agent-skill-option-text">
                    <span className="sd-agent-skill-option-name">{name}</span>
                    <span className="sd-agent-skill-option-description">{description}</span>
                  </span>
                </AgentOption>
              })}
              {!listedSkills.length && <p className="sd-agent-muted">{t(query.trim() ? "agentWorkspace.noMatches" : "agentWorkspace.noSkills")}</p>}
            </div>
          </section>
          {!!missing.length && <p className="sd-agent-muted">{t("agentWorkspace.inactiveSkills")}</p>}
          <section className="sd-agent-option-group">
            <div className="sd-agent-section-head">
              <h3 className="pm-settings-subhead">{t("agentWorkspace.features")}</h3>
              <div className="sd-agent-actions">
                <Button type="button" variant="ghost" size="xs" aria-label={t("agentWorkspace.selectAllFeatures")}
                  disabled={selectableToolIds.every(id => selectedTools.has(id))}
                  onClick={() => update("tool_ids", [...new Set([...draft.tool_ids, ...selectableToolIds])])}>
                  {t("agentWorkspace.selectAll")}
                </Button>
                <Button type="button" variant="ghost" size="xs" disabled={!selectedTools.size}
                  onClick={() => update("tool_ids", [])}>{t("common.clear")}</Button>
              </div>
            </div>
            <div className="sd-agent-options">
              {features.map(feature => {
                const available = availableFeatureTools(feature)
                const hasSelection = feature.tools.some(tool => selectedTools.has(tool.id))
                const checked = available.length > 0 && available.every(tool => selectedTools.has(tool.id))
                const mixed = hasSelection && !checked
                return <AgentOption key={feature.id} title={feature.id === "code" ? t("agentWorkspace.codeHelp") : undefined}
                  checked={checked} mixed={mixed} disabled={!available.length && !hasSelection} onClick={() => {
                    const ids = new Set(feature.tools.map(tool => tool.id))
                    update("tool_ids", checked || !available.length
                      ? draft.tool_ids.filter(id => !ids.has(id))
                      : [...new Set([...draft.tool_ids, ...available.map(tool => tool.id)])])
                  }}>
                  {t(`agentWorkspace.feature.${feature.id}`)}
                  {!available.length && <small className="block sd-agent-muted">{t("agentWorkspace.featureUnavailable")}</small>}
                </AgentOption>
              })}
            </div>
          </section>
          </fieldset>
        </TabsContent>
      </Tabs>
      <AgentPreview draft={draft} agentId={owned ? undefined : existing?.id} disabled={invalid}
        canSearch={features.some(feature => feature.id === "web" && availableFeatureTools(feature).some(tool => selectedTools.has(tool.id)))} />
    </div>
    <Dialog open={discard} onOpenChange={setDiscard}>
      <DialogContent>
        <DialogHeader><DialogTitle>{t("agentWorkspace.discardTitle")}</DialogTitle></DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setDiscard(false)}>{t("agentWorkspace.cancel")}</Button>
          <Button variant="destructive-solid" onClick={onBack}>{t("agentWorkspace.discard")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
    <Dialog open={confirmPublish} onOpenChange={open => { if (!busy) setConfirmPublish(open) }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("agentWorkspace.publishSkill")}</DialogTitle>
          <DialogDescription>{t(workspace.can_publish ? "agentWorkspace.publishNotice" : "agentWorkspace.publishDenied")}</DialogDescription>
        </DialogHeader>
        <ul className="max-h-[35vh] overflow-auto break-words">{privateDependencies.map(skill => <li key={skill.id}>{skill.name}</li>)}</ul>
        {error && <p role="alert" className="sd-agent-error">{error}</p>}
        <DialogFooter>
          <Button variant="ghost" disabled={busy} onClick={() => setConfirmPublish(false)}>{t("agentWorkspace.cancel")}</Button>
          {workspace.can_publish && <Button disabled={busy} onClick={() => void save()}>{t("agentWorkspace.publishAndSave")}</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
    {existing && <Dialog open={archiveOpen} onOpenChange={open => { if (!busy) setArchiveOpen(open) }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("agentWorkspace.archive")}</DialogTitle>
          <DialogDescription>{t("agentWorkspace.archiveConfirm")}</DialogDescription>
        </DialogHeader>
        {error && <p role="alert" className="sd-agent-error">{error}</p>}
        <DialogFooter>
          <Button type="button" variant="ghost" disabled={busy} onClick={() => setArchiveOpen(false)}>{t("agentWorkspace.cancel")}</Button>
          <Button type="button" variant="destructive-solid" disabled={busy} onClick={async () => {
            setBusy(true)
            setError("")
            try { await archiveAgentPreset(existing.id); setArchiveOpen(false); await onArchived() }
            catch (problem) { setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed")) }
            finally { setBusy(false) }
          }}>{t("agentWorkspace.archive")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>}
  </>
}

function SkillEditor({ skill, markdownDraft, editable, canPublish, onClose, onSaved, onJoin }: {
  onJoin: (id: string) => Promise<void>
  skill?: AccountSkill; markdownDraft?: string; editable: boolean; canPublish: boolean; onClose: () => void; onSaved: () => void
}) {
  const t = useT()
  const fieldId = useId()
  const paths = [...Object.keys(skill?.resources ?? {}), ...(skill?.package_paths ?? [])]
  const [draft, setDraft] = useState<SkillDraft>(skill ?? { ...newSkill, body: markdownDraft ?? "" })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [discard, setDiscard] = useState(false)
  function close() {
    if (busy) return
    if (editable && JSON.stringify(draft) !== JSON.stringify(skill ?? newSkill)) setDiscard(true)
    else onClose()
  }
  return <Dialog open onOpenChange={open => { if (!open) close() }}>
    <DialogContent className="sd-agent-skill-dialog sm:max-w-xl">
      <DialogHeader><DialogTitle>{skill?.name || t("agentWorkspace.newSkill")}</DialogTitle></DialogHeader>
      <form className="sd-agent-skill-form" onSubmit={async event => {
          event.preventDefault()
          if (!editable || busy) return
          setBusy(true)
          setError("")
          try { await saveWorkspaceSkill(draft, skill?.id); onSaved() }
          catch (problem) { setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed")) }
          finally { setBusy(false) }
        }}>
          <div className="sd-agent-editor-scroll">
          {markdownDraft !== undefined && <p className="sd-agent-muted">{t("agentWorkspace.completeSkillMetadata")}</p>}
          <fieldset className="sd-agent-editor" disabled={busy}>
            <div className="sd-agent-field">
              <FieldLabel htmlFor={`${fieldId}-name`}>{t("agentWorkspace.name")}</FieldLabel>
              <Input id={`${fieldId}-name`} value={draft.name} readOnly={!editable} placeholder="meeting-summary" maxLength={64} required
                pattern="[a-z0-9]+(-[a-z0-9]+)*" onChange={event => setDraft({ ...draft, name: event.target.value })} />
            </div>
            <div className="sd-agent-field">
              <FieldLabel htmlFor={`${fieldId}-description`}>{t("agentWorkspace.description")}</FieldLabel>
              <Textarea id={`${fieldId}-description`} value={draft.description} readOnly={!editable} rows={2} placeholder={t("agentWorkspace.triggerHint")} maxLength={1024} required
                onChange={event => setDraft({ ...draft, description: event.target.value })} />
            </div>
            <div className="sd-agent-field">
              <FieldLabel htmlFor={`${fieldId}-instructions`}>{t("agentWorkspace.instructions")}</FieldLabel>
              <Textarea id={`${fieldId}-instructions`} className="sd-agent-instructions" rows={7}
                readOnly={!editable} value={draft.body} maxLength={40000} required onChange={event => setDraft({ ...draft, body: event.target.value })} />
            </div>
            {editable && canPublish && <div className="pm-settings-row-between">
              <label htmlFor={`${fieldId}-global`}>{t("agentWorkspace.publishSkill")}</label>
              <SettingsSwitch id={`${fieldId}-global`} label={t("agentWorkspace.publishSkill")} checked={draft.global_visible}
                disabled={!canPublish || !editable || busy} onCheckedChange={next => setDraft({ ...draft, global_visible: next })} />
            </div>}
          </fieldset>
          {draft.requires_scripts && <p className="sd-agent-muted">{t(paths.some(path => path.startsWith("scripts/") && path.endsWith(".py")) ? "agentWorkspace.scriptsReady" : "agentWorkspace.scriptsUnavailable")}</p>}
          {!!draft.ignored_files?.length && <details>
            <summary>{t("agentWorkspace.skippedResources")}</summary>
            <ul>{draft.ignored_files.map(path => <li key={path}>{path}</li>)}</ul>
          </details>}
          {paths.length > 0 && <details>
            <summary>{t("agentWorkspace.resources")}</summary>
            <ul>{paths.map(path => <li key={path}>{path}</li>)}</ul>
          </details>}
          {error && <p role="alert" className="sd-agent-error">{error}</p>}
          </div>
          <DialogFooter>
            {editable && <Button type="submit" disabled={busy}>{t("agentWorkspace.save")}</Button>}
            {!editable && skill && !skill.joined && skill.globally_enabled !== false &&
              <Button type="button" disabled={busy} onClick={async () => {
                setBusy(true)
                try { await onJoin(skill.id); onSaved() }
                catch (problem) { setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed")) }
                finally { setBusy(false) }
              }}>{t("agentWorkspace.join")}</Button>}
            <Button variant="ghost" type="button" disabled={busy} onClick={close}>{t("agentWorkspace.close")}</Button>
          </DialogFooter>
      </form>
      <Dialog open={discard} onOpenChange={setDiscard}>
        <DialogContent>
          <DialogHeader><DialogTitle>{t("agentWorkspace.discardTitle")}</DialogTitle></DialogHeader>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDiscard(false)}>{t("agentWorkspace.cancel")}</Button>
            <Button variant="destructive-solid" onClick={onClose}>{t("agentWorkspace.discard")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </DialogContent>
  </Dialog>
}
