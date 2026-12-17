import { useState } from "react"
import { ArrowUpRight } from "lucide-react"
import { discoverChatSkills, getAgentWorkspace, type AccountSkill } from "@/api/client"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { useT } from "@/i18n/use-t"
import { useAppStore } from "@/stores/app-store"
import { splitSkillMessage } from "@/lib/chat-skill-commands"
import "./chat-skills.css"

export function ChatSkillLink({ id, name, agentId }: { id?: string; name: string; agentId?: string }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [skill, setSkill] = useState<AccountSkill>()
  const [error, setError] = useState("")

  async function inspect() {
    setOpen(true)
    setError("")
    setSkill(undefined)
    try {
      let target = id
      if (!target) {
        // Older conversations only stored the name. Never guess between duplicates.
        const matches = (await discoverChatSkills(agentId ?? null)).filter(row => row.name === name)
        if (matches.length !== 1) { setError(t("agentWorkspace.unavailableSkill")); return }
        target = matches[0].id
      }
      const entry = (await getAgentWorkspace()).skills.find(row => row.id === target && row.available)
      if (entry) setSkill(entry)
      else setError(t("agentWorkspace.unavailableSkill"))
    } catch {
      setError(t("agentWorkspace.failed"))
    }
  }

  const paths = skill ? [...new Set([...Object.keys(skill.resources ?? {}), ...(skill.package_paths ?? [])])] : []
  return <>
    <button type="button" className="sd-chat-skill-link" aria-haspopup="dialog" onClick={() => void inspect()}>/{name}</button>
    {open && <Dialog open onOpenChange={setOpen}>
      <DialogContent className="sd-chat-skill-dialog sm:max-w-xl">
        <DialogHeader>
          <DialogTitle className="break-words">{skill?.name ?? name}</DialogTitle>
          <DialogDescription className="break-words">{skill?.description ?? (error || t("agentWorkspace.loadingSkill"))}</DialogDescription>
        </DialogHeader>
        {skill && <div className="sd-chat-skill-detail">
          <div className="sd-chat-skill-scope">{t(skill.global_visible ? "agentWorkspace.globalSkills" : "agentWorkspace.scope.private")}
            {skill.globally_enabled === false && " · " + t("agentWorkspace.globalDisabled")}</div>
          <p>{skill.body}</p>
          {!!paths.length && <details>
            <summary>{t("agentWorkspace.resources")}</summary>
            <ul>{paths.map(path => <li key={path}>{path}</li>)}</ul>
          </details>}
        </div>}
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)}>{t("agentWorkspace.close")}</Button>
          {skill && <Button onClick={() => {
            setOpen(false)
            const store = useAppStore.getState()
            store.setSkillSettingsId(skill.id)
            store.setSidebarView("agents")
          }}>{t("agentWorkspace.openSkill")}<ArrowUpRight/></Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>}
  </>
}

export function UserMessageText({ content, skills, agentId }: {
  content: string; skills?: { id: string; name: string }[]; agentId?: string
}) {
  const { names, body } = splitSkillMessage(content)
  return <p>{names.map(name => <span key={name}><ChatSkillLink name={name}
    id={skills?.find(skill => skill.name === name)?.id} agentId={agentId}/>{" "}</span>)}{body}</p>
}
