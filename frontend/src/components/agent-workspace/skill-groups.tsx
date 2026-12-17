import { useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import {
  closestCenter, DndContext, DragOverlay, KeyboardSensor, PointerSensor, pointerWithin,
  useDraggable, useDroppable, useSensor, useSensors,
} from "@dnd-kit/core"
import { sortableKeyboardCoordinates } from "@dnd-kit/sortable"
import { ChevronRight, Folder, FolderMinus, FolderOpen, GripVertical, MoreHorizontal, Pencil } from "lucide-react"
import {
  createSkillGroup, dissolveSkillGroup, moveSkillItem, renameSkillGroup, setSkillPackEnabled,
  type AccountSkill, type SkillPack,
} from "@/api/client"
import { readSourceScoped, writeSourceScoped } from "@/api/source-scope"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { MenuItem, SoftMenu } from "@/components/ui/menu"
import { useT } from "@/i18n/use-t"
import { dropMove, sectionKey, type SkillSection } from "@/lib/skill-groups"

export type GroupAction = { kind: "create" } | { kind: "rename" | "dissolve"; group: SkillPack }

export function SkillGroupDialog({ action, close, saved }: {
  action: GroupAction; close: () => void; saved: () => void
}) {
  const t = useT()
  const [name, setName] = useState(action.kind === "create" ? "" : action.group.name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const dissolve = action.kind === "dissolve"
  const title = t(dissolve ? "agentWorkspace.dissolveGroup" : action.kind === "rename" ? "agentWorkspace.renameGroup" : "agentWorkspace.newGroup")
  return <Dialog open onOpenChange={open => { if (!open && !busy) close() }}>
    <DialogContent>
      <form className="grid min-w-0 gap-4" onSubmit={async event => {
        event.preventDefault()
        if (busy || (!dissolve && !name.trim())) return
        setBusy(true)
        try {
          if (action.kind === "dissolve") await dissolveSkillGroup(action.group.id)
          else if (action.kind === "rename") await renameSkillGroup(action.group.id, name.trim())
          else await createSkillGroup(name.trim())
          saved()
        } catch (problem) {
          setError(problem instanceof Error ? problem.message : t("agentWorkspace.failed"))
        } finally { setBusy(false) }
      }}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          {dissolve && <DialogDescription className="break-words">{t("agentWorkspace.dissolveConfirm", { name })}</DialogDescription>}
        </DialogHeader>
        {!dissolve && <Input aria-label={t("agentWorkspace.groupName")} placeholder={t("agentWorkspace.groupName")}
          autoFocus required maxLength={100} disabled={busy} value={name} onChange={event => setName(event.target.value)} />}
        {error && <p role="alert" className="sd-agent-error">{error}</p>}
        <DialogFooter>
          <Button type="button" variant="ghost" disabled={busy} onClick={close}>{t("agentWorkspace.cancel")}</Button>
          <Button type="submit" variant={dissolve ? "destructive-solid" : "default"} disabled={busy || (!dissolve && !name.trim())}>
            {dissolve ? title : t("agentWorkspace.save")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
}

function GroupMenu({ group, disabled, edit }: { group: SkillPack; disabled: boolean; edit: (action: GroupAction) => void }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLButtonElement>(null)
  const label = t("agentWorkspace.groupActions", { name: group.name })
  return <>
    <Button variant="ghost" size="icon-sm" ref={ref} title={label} aria-label={label} aria-haspopup="menu" aria-expanded={open}
      disabled={disabled} onClick={() => setOpen(!open)}><MoreHorizontal/></Button>
    <SoftMenu portal anchorRef={ref} align="end" open={open} onClose={() => setOpen(false)} autoFocus aria-label={label}>
      <MenuItem onClick={() => { setOpen(false); edit({ kind: "rename", group }) }}><Pencil/>{t("agentWorkspace.renameGroup")}</MenuItem>
      <MenuItem destructive onClick={() => { setOpen(false); edit({ kind: "dissolve", group }) }}><FolderMinus/>{t("agentWorkspace.dissolveGroup")}</MenuItem>
    </SoftMenu>
  </>
}

function Handle({ id, name, disabled }: { id: string; name: string; disabled: boolean }) {
  const t = useT()
  const { setNodeRef, listeners, attributes } = useDraggable({ id, disabled })
  const label = t("agentWorkspace.dragItem", { name })
  return <button type="button" ref={setNodeRef} {...attributes} {...listeners} className="sd-skill-grip"
    title={label} aria-label={label} disabled={disabled}><GripVertical size={15}/></button>
}

function Target({ id, children, line }: { id: string; children: ReactNode; line?: string }) {
  const { setNodeRef } = useDroppable({ id })
  return <div ref={setNodeRef} className="sd-skill-target" data-drop={line}>{children}</div>
}

export function SkillGroups({ sections, account, filtered, busy, act, edit, renderRow }: {
  sections: SkillSection[]; account: string; filtered: boolean; busy: boolean
  act: (operation: () => Promise<unknown>) => Promise<void>
  edit: (action: GroupAction) => void
  renderRow: (skill: AccountSkill, handle: ReactNode) => ReactNode
}) {
  const t = useT()
  const key = "skill-groups-closed:" + account
  const [closed, setClosed] = useState(() => new Set(readSourceScoped<string[]>(key, [])))
  const [active, setActive] = useState("")
  const [over, setOver] = useState("")
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  )
  function fold(id: string, collapse: boolean) {
    const next = new Set(closed)
    if (collapse) next.add(id)
    else next.delete(id)
    setClosed(next)
    writeSourceScoped(key, [...next])
  }
  function clear() { setActive(""); setOver("") }
  const preview = active && over ? dropMove(sections, active, over) : null
  const edge = preview?.after ? "after" : "before"
  const dragged = sections.find(s => sectionKey(s) === active)?.group?.name ??
    sections.flatMap(s => s.skills).find(skill => "s:" + skill.id === active)?.name
  const grouped = sections.some(row => row.group)
  return <DndContext sensors={sensors} autoScroll={{ threshold: { x: .05, y: .15 }, acceleration: 8 }}
    collisionDetection={args => (args.pointerCoordinates ? pointerWithin : closestCenter)(args)}
    onDragStart={event => setActive(String(event.active.id))}
    onDragOver={event => setOver(event.over ? String(event.over.id) : "")}
    onDragCancel={clear}
    onDragEnd={event => {
      clear()
      if (!event.over || busy || filtered) return
      const move = dropMove(sections, String(event.active.id), String(event.over.id))
      if (!move) return
      void act(async () => {
        await moveSkillItem(move)
        if (move.kind === "skill") fold(move.group_id ? "g:" + move.group_id : "loose", false)
      })
    }}>
    {sections.map(section => {
      const { group, skills } = section
      const id = sectionKey(section)
      const name = group?.name ?? t("agentWorkspace.ungrouped")
      const expanded = !grouped || filtered || !closed.has(id)
      const line = preview?.kind === "group" && group && preview.target_id === group.id ? edge : undefined
      const enabled = skills.filter(skill => skill.enabled).length
      return <section className="sd-skill-section" key={id} data-drop={line} data-dragging={active === id || undefined}>
        {grouped && <Target id={id} line={preview?.kind === "skill" && over === id ? "inside" : undefined}>
          <div className="sd-skill-heading">
            {!filtered && group && <Handle id={id} name={name} disabled={busy}/>}
            <button type="button" className="sd-skill-fold" aria-expanded={expanded} onClick={() => fold(id, expanded)}
              disabled={filtered} title={name}>
              {!filtered && <ChevronRight size={14}/>}
              {group && (expanded ? <FolderOpen size={16}/> : <Folder size={16}/>)}
              <span className="truncate">{name}</span>
              <span className="sd-project-count">{skills.length}</span>
            </button>
            {group && !filtered && <>
              {enabled < skills.length && <Button size="xs" variant="ghost" disabled={busy}
                onClick={() => void act(() => setSkillPackEnabled(group.id, true))}>{t("agentWorkspace.enablePack")}</Button>}
              {enabled > 0 && <Button size="xs" variant="ghost" disabled={busy}
                onClick={() => void act(() => setSkillPackEnabled(group.id, false))}>{t("agentWorkspace.disablePack")}</Button>}
              <GroupMenu group={group} disabled={busy} edit={edit}/>
            </>}
          </div>
        </Target>}
        {expanded && <div className="sd-agent-skill-list">
          {skills.map(skill => {
            const skillKey = "s:" + skill.id
            return <Target key={skill.id} id={skillKey} line={preview?.kind === "skill" && over === skillKey ? edge : undefined}>
              {renderRow(skill, filtered ? null : <Handle id={skillKey} name={skill.name} disabled={busy}/>)}
            </Target>
          })}
        </div>}
      </section>
    })}
    {typeof document !== "undefined" && createPortal(<DragOverlay dropAnimation={null}>
      {dragged && <div className="sd-skill-overlay"><GripVertical size={15}/><span className="truncate">{dragged}</span></div>}
    </DragOverlay>, document.body)}
  </DndContext>
}
