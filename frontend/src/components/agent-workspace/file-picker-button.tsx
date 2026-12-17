import { useRef, type ReactNode } from "react"
import { Button } from "@/components/ui/button"

export function FilePickerButton({ label, icon, accept, folder, disabled, iconOnly, onSelect }: {
  label: string
  icon: ReactNode
  accept?: string
  folder?: boolean
  disabled?: boolean
  iconOnly?: boolean
  onSelect: (files: File[]) => void
}) {
  const picker = useRef<HTMLInputElement>(null)
  return <>
    <Button type="button" variant={iconOnly ? "ghost" : "outline"} size={iconOnly ? "icon-sm" : "sm"}
      title={iconOnly ? label : undefined} aria-label={iconOnly ? label : undefined}
      disabled={disabled} onClick={() => picker.current?.click()}>
      {icon}{!iconOnly && label}
    </Button>
    <input type="file" hidden disabled={disabled} accept={accept} ref={element => {
      picker.current = element
      if (folder) element?.setAttribute("webkitdirectory", "")
    }} onChange={event => {
      const files = Array.from(event.target.files ?? [])
      event.target.value = ""
      if (files.length) onSelect(files)
    }} />
  </>
}
