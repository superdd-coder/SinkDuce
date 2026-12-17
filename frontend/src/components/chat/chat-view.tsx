import { useReportReviewNavigation } from "@/hooks/use-report-review"
import { ReportViewer } from "./report-viewer"
import { ReportResizeHandle } from "./report-resize-handle"
import { ConversationAssets } from "./conversation-assets"
import type { ReportReference } from "@/api/client"
import { selectedConversationReport } from "@/lib/chat-reports"
import { useEffect, useLayoutEffect, useRef, useState, useCallback, type CSSProperties } from "react"
import { followsLatest, scrollPosition } from "@/lib/chat-scroll"
import { useShallow } from "zustand/react/shallow"
import { useAppStore } from "@/stores/app-store"
import { MessageBubble } from "./message-bubble"
import { ChatInput } from "./chat-input"
import { SessionSidebar } from "./session-sidebar"
import { ArrowDown } from "lucide-react"
import { getLLMProviders } from "@/api/client"
import { cn } from "@/lib/utils"
import { subscribeDomain } from "@/lib/domain-refresh"
import { useT } from "@/i18n/use-t"

export function ChatView() {
  const t = useT()
  const reportRatio = useAppStore((state) => state.reportChatRatio)
  const {
    messages,
    setProviders,
    sessionId,
    sessionHydratedId,
    sessionLoading,
    sessions,
    isStreaming,
    loadSessionMessages,
  } = useAppStore(
    useShallow((s) => ({
      messages: s.messages,
      setProviders: s.setProviders,
      sessionId: s.sessionId,
      sessionHydratedId: s.sessionHydratedId,
      sessionLoading: s.sessionLoading,
      sessions: s.sessions,
      isStreaming: s.isStreaming,
      loadSessionMessages: s.loadSessionMessages,
    }))
  )
  const scrollRef = useRef<HTMLDivElement>(null)
  const composerDockRef = useRef<HTMLDivElement>(null)
  /** Stick to bottom while streaming until user intentionally scrolls. */
  const stickToBottom = useRef(true)
  const [reportSelection, setSelectedReport] = useState<ReportReference | null>(null)
  useReportReviewNavigation(sessionId, setSelectedReport)
  const selectedReport = selectedConversationReport(reportSelection, sessionId, messages)
  const [showScrollBtn, setShowScrollBtn] = useState(false)
  /** Edge fades when content scrolls out under title / stage bottom. */
  const [edgeFade, setEdgeFade] = useState({ top: false, bottom: false })

  const previousPosition = useRef<ReturnType<typeof scrollPosition> | null>(null)
  const ready = !sessionLoading && sessionHydratedId === sessionId

  useEffect(() => {
    const loadProviders = async () => {
      try {
        const list = await getLLMProviders()
        setProviders(list)
      } catch {
        // ignore
      }
    }
    loadProviders()
  }, [])

  // Another device changed the provider/model config → refresh this read-only
  // list so the model picker is not stale. Deliberately only refreshes the list:
  // it must not touch an open settings form, which would clobber in-progress
  // edits there.
  useEffect(() => {
    return subscribeDomain("config", () => {
      void (async () => {
        try {
          setProviders(await getLLMProviders())
        } catch {
          // ignore
        }
      })()
    })
  }, [setProviders])

  // Restore history whenever the active session is not yet hydrated
  useEffect(() => {
    if (!sessionId) return
    if (sessionHydratedId === sessionId) return
    if (sessionLoading) return
    void loadSessionMessages(sessionId)
  }, [sessionId, sessionHydratedId, sessionLoading, loadSessionMessages])

  const updateEdgeFade = useCallback(() => {
    const el = scrollRef.current
    if (!el) {
      setEdgeFade({ top: false, bottom: false })
      return
    }
    const threshold = 6
    const top = el.scrollTop > threshold
    const bottom = el.scrollHeight - el.scrollTop - el.clientHeight > threshold
    setEdgeFade((prev) =>
      prev.top === top && prev.bottom === bottom ? prev : { top, bottom }
    )
  }, [])

  const onScroll = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const current = scrollPosition(el)
    stickToBottom.current = followsLatest(stickToBottom.current, previousPosition.current, current)
    setShowScrollBtn(!stickToBottom.current)
    previousPosition.current = current
    updateEdgeFade()
  }, [updateEdgeFade])

  const scrollToBottom = useCallback(() => {
    stickToBottom.current = true
    setShowScrollBtn(false)
    const el = scrollRef.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" })
  }, [])

  const latestId = messages.at(-1)?.id
  useLayoutEffect(() => {
    if (!ready) return
    const el = scrollRef.current
    if (!el) return
    stickToBottom.current = true
    setShowScrollBtn(false)
    el.scrollTop = el.scrollHeight
    previousPosition.current = scrollPosition(el)
    updateEdgeFade()
  }, [sessionId, ready, latestId, updateEdgeFade])

  // Observe the actual layout, including the animation after the last tool
  // event. No further tokens may arrive to trigger a scroll.
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el || !ready || typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(() => {
      if (stickToBottom.current) el.scrollTop = el.scrollHeight
      previousPosition.current = scrollPosition(el)
      updateEdgeFade()
    })
    observer.observe(el)
    if (el.firstElementChild) observer.observe(el.firstElementChild)
    return () => observer.disconnect()
  }, [sessionId, ready, updateEdgeFade])

  useEffect(() => {
    const dock = composerDockRef.current
    const stage = dock?.parentElement
    if (!dock || !stage || typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(() => {
      if (stage.hasAttribute("data-starter")) return
      stage.style.setProperty("--pm-chat-dock-height", `${dock.offsetHeight}px`)
      const el = scrollRef.current
      if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
    })
    observer.observe(dock)
    return () => observer.disconnect()
  }, [])

  const currentSession = sessions.find((s) => s.id === sessionId)
  const sessionTitle = currentSession?.title || t("chat.newChatTitle")
  // History can be temporarily empty while a saved conversation is loading.
  const showStarter = !sessionLoading && (!sessionId || sessionHydratedId === sessionId)
    && messages.length === 0 && !isStreaming && !selectedReport

  return (
    <div className="pm-chat-report-layout" style={{ "--pm-report-left-w": `${reportRatio * 100}%` } as CSSProperties}>
    <div className="pm-chat">
      <div className="pm-chat-body">
        <SessionSidebar collapsed={!!selectedReport} />

        <div
          className="pm-chat-stage"
        >
          <div className="pm-chat-stage-surface" data-starter={showStarter || undefined}>
            {!showStarter && (
              <div className="pm-chat-stage-head">
                <h1 className="pm-chat-stage-title" title={sessionTitle}>
                  {sessionTitle}
                </h1>
                <ConversationAssets key={sessionId} messages={sessionHydratedId === sessionId ? messages : []} sessionId={sessionId} refreshKey={`${messages.length}:${isStreaming}`} onOpenReport={setSelectedReport} />
              </div>
            )}

            <div className="pm-chat-thread-shell">
              <div
                ref={scrollRef}
                onScroll={onScroll}
                className="pm-chat-thread"
                data-fade-top={edgeFade.top || undefined}
                data-fade-bottom={edgeFade.bottom || undefined}
              >
                <div className="pm-chat-thread-fade" key={sessionId}>
                  {ready && messages.length > 0 && (
                    <div className="pm-chat-thread-inner">
                      {messages.map((msg) => (
                        <MessageBubble
                          onOpenReport={setSelectedReport}
                          key={msg.id}
                          message={msg}
                        />
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div
                aria-hidden
                className={cn(
                  "pm-chat-edge-fade pm-chat-edge-fade--top",
                  edgeFade.top && "is-visible"
                )}
              />
            </div>

            <div
              aria-hidden
              className={cn(
                "pm-chat-edge-fade pm-chat-edge-fade--bottom",
                edgeFade.bottom && "is-visible"
              )}
            />

            {!showStarter && showScrollBtn && (
              <button
                type="button"
                onClick={scrollToBottom}
                className="pm-chat-scroll-btn"
              >
                <ArrowDown className="size-3" />
                {t("chat.scrollBottom")}
              </button>
            )}

            <div className="pm-chat-composer-dock" ref={composerDockRef}>
              {showStarter && <h1 className="pm-chat-starter-title">{t("chat.emptyTitle")}</h1>}
              <ChatInput />
            </div>
          </div>
        </div>

      </div>
    </div>
    {selectedReport && <><ReportResizeHandle /><ReportViewer key={selectedReport.id} report={selectedReport} embedded onClose={() => setSelectedReport(null)} /></>}
    </div>
  )
}
