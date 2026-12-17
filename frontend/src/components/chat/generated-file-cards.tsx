import { useRef, useState } from "react"
import { Download } from "lucide-react"
import { toast } from "sonner"
import { getChatAttachmentSource } from "@/api/client"
import { downloadBlob } from "@/lib/download"
import type { GeneratedFile } from "@/lib/generated-files"
import { useT } from "@/i18n/use-t"
import { ChatAttachmentPreview } from "./chat-attachment-preview"
import { DocumentMark } from "./document-mark"
import "./chat-attachments.css"

const canPreview = /\.(docx|pptx|xlsx|pdf|png|jpe?g|csv|txt)$/i

export function GeneratedFileCards({ files, download = getChatAttachmentSource }: {
  files?: GeneratedFile[]
  download?: (sessionId: string, fileId: string) => Promise<Blob>
}) {
  const t = useT()
  const [selected, setSelected] = useState<GeneratedFile>()
  const trigger = useRef<HTMLButtonElement | null>(null)
  if (!files?.length) return null

  async function save(file: GeneratedFile) {
    try { downloadBlob(await download(file.session_id, file.id), file.filename) }
    catch { toast.error(t("chat.generatedFileDownloadFailed")) }
  }

  return <>
    <div className="pm-generated-files">
      {files.map(file => <div key={file.id} className="pm-generated-file">
        <button className="pm-generated-open" type="button" title={file.filename} onClick={event => {
          if (canPreview.test(file.filename)) {
            trigger.current = event.currentTarget
            setSelected(file)
          } else void save(file)
        }}>
          <DocumentMark filename={file.filename} />
          <span>{file.filename}</span>
        </button>
        <button type="button" title={t("chat.attachments.download")} aria-label={t("chat.attachments.download")}
          onClick={() => void save(file)}><Download size={15} /></button>
      </div>)}
    </div>
    {selected && <ChatAttachmentPreview attachment={{ ...selected, generated: {} }} triggerRef={trigger}
      sourceLoader={download} previewLoader={download === getChatAttachmentSource ? undefined : download}
      onClose={() => setSelected(undefined)} />}
  </>
}
