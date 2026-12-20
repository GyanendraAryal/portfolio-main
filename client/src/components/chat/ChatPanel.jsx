import { useEffect, useLayoutEffect, useRef, useState, useCallback } from 'react'
import { AlertCircle, ArrowDown, Send, Square, X } from 'lucide-react'
import useChat from '../../hooks/useChat'
import ChatMessage from './ChatMessage'
import SuggestedQuestions from './SuggestedQuestions'

const LOW_REMAINING_THRESHOLD = 5
const MAX_INPUT_LENGTH = 500
const BOTTOM_SCROLL_THRESHOLD = 80

export default function ChatPanel() {
  const {
    closeChat,
    messages,
    sendMessage,
    retryMessage,
    cancelResponse,
    isStreaming,
    rateLimitRemaining,
    retryAfter,
    error,
    clearError,
  } = useChat()

  const [input, setInput] = useState('')
  const [showScrollButton, setShowScrollButton] = useState(false)
  const scrollRef = useRef(null)
  const inputRef = useRef(null)
  const panelRef = useRef(null)
  const shouldStickToBottomRef = useRef(true)

  const isBlocked = isStreaming || retryAfter > 0 || rateLimitRemaining === 0
  const hasInlineError = messages.some((message) => message.error)
  const showErrorBanner = error && !hasInlineError
  const characterCount = Array.from(input).length
  const showSuggestions = messages.length === 0 && !isStreaming
  const latestMessage = messages[messages.length - 1]
  const assistiveStatus = isStreaming
    ? 'Assistant is responding.'
    : latestMessage?.role === 'assistant'
      ? latestMessage.error
        ? 'The assistant response failed.'
        : latestMessage.cancelled
          ? 'The response was stopped.'
          : latestMessage.content
            ? 'Assistant response complete.'
            : ''
      : ''

  useEffect(() => {
    const scrollElement = scrollRef.current
    if (!scrollElement || !shouldStickToBottomRef.current) return

    scrollElement.scrollTo({
      top: scrollElement.scrollHeight,
      behavior: isStreaming ? 'auto' : 'smooth',
    })
  }, [isStreaming, messages])

  useLayoutEffect(() => {
    const textarea = inputRef.current
    if (!textarea) return
    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 128)}px`
  }, [input])

  useEffect(() => {
    const t = setTimeout(() => inputRef.current?.focus(), 60)
    return () => clearTimeout(t)
  }, [])

  useEffect(() => {
    const panel = panelRef.current
    if (!panel) return

    const focusable = () => Array.from(
      panel.querySelectorAll(
        'button, [href], input, textarea, [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((element) => !element.disabled)

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        closeChat()
        return
      }
      if (e.key === 'Tab') {
        const items = focusable()
        if (!items.length) return
        const first = items[0]
        const last = items[items.length - 1]
        if (e.shiftKey) {
          if (document.activeElement === first) {
            e.preventDefault()
            last.focus()
          }
        } else if (document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }

    panel.addEventListener('keydown', handleKeyDown)
    return () => panel.removeEventListener('keydown', handleKeyDown)
  }, [closeChat])

  const updateScrollPosition = useCallback(() => {
    const element = scrollRef.current
    if (!element) return
    const distanceFromBottom = element.scrollHeight - element.scrollTop - element.clientHeight
    const isNearBottom = distanceFromBottom <= BOTTOM_SCROLL_THRESHOLD
    shouldStickToBottomRef.current = isNearBottom
    setShowScrollButton(!isNearBottom)
  }, [])

  const scrollToLatest = useCallback(() => {
    const element = scrollRef.current
    if (!element) return
    shouldStickToBottomRef.current = true
    setShowScrollButton(false)
    element.scrollTo({ top: element.scrollHeight, behavior: 'smooth' })
  }, [])

  const handleSend = useCallback(() => {
    const trimmed = input.trim()
    if (!trimmed || isBlocked) return
    clearError()
    sendMessage(trimmed)
    setInput('')
  }, [input, isBlocked, sendMessage, clearError])

  const handleKeyDown = (e) => {
    if (
      e.key === 'Enter'
      && !e.shiftKey
      && !e.nativeEvent.isComposing
      && e.nativeEvent.keyCode !== 229
    ) {
      e.preventDefault()
      handleSend()
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-end
        sm:items-end sm:justify-end
        p-0 sm:p-4 md:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="chat-title"
    >
      <div
        className="absolute inset-0 bg-black/40 sm:hidden"
        onClick={closeChat}
        aria-hidden="true"
      />

      <div
        ref={panelRef}
        className="relative flex flex-col
          h-[100dvh] w-full
          sm:h-[min(640px,calc(100dvh-2rem))] sm:max-h-[calc(100dvh-2rem)] sm:w-[420px]
          sm:rounded-2xl
          bg-[var(--color-bg-surface)]
          border border-[var(--color-border)]
          shadow-[0_24px_80px_rgba(0,0,0,0.5)]
          animate-[fadeUp_0.25s_ease-out_both]"
      >
        <div className="flex items-center justify-between px-4 py-3
          border-b border-[var(--color-border)] shrink-0">
          <div>
            <p id="chat-title" className="text-sm font-semibold text-[var(--color-text-primary)]">
              Gyanendra's Assistant
            </p>
            <p className="text-xs text-[var(--color-text-muted)]">
              Ask about skills, experience, projects, or education
            </p>
          </div>
          <button
            type="button"
            onClick={closeChat}
            aria-label="Close chat"
            className="p-1.5 rounded-lg text-[var(--color-text-muted)]
              hover:text-[var(--color-text-primary)] hover:bg-[var(--color-bg-elevated)]
              transition-colors duration-150"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {retryAfter > 0 && (
          <div className="shrink-0 border-b border-orange-500/20 bg-orange-500/10 px-4 py-2">
            <p className="text-xs text-orange-400" role="status">
              Please wait {retryAfter >= 60
                ? `${Math.ceil(retryAfter / 60)} minute${Math.ceil(retryAfter / 60) === 1 ? '' : 's'}`
                : `${retryAfter} second${retryAfter === 1 ? '' : 's'}`} before sending another message.
            </p>
          </div>
        )}

        {retryAfter === 0
          && rateLimitRemaining !== null
          && rateLimitRemaining <= LOW_REMAINING_THRESHOLD && (
          <div className="px-4 py-2 bg-orange-500/10 border-b border-orange-500/20 shrink-0">
            <p className="text-xs text-orange-400">
              {rateLimitRemaining === 0
                ? 'Daily message limit reached. Please try again later.'
                : `${rateLimitRemaining} message${rateLimitRemaining !== 1 ? 's' : ''} remaining today.`}
            </p>
          </div>
        )}

        {showErrorBanner && (
          <div className="px-4 py-2 bg-red-500/10 border-b border-red-500/20 shrink-0
            flex items-start gap-2">
            <AlertCircle className="w-3.5 h-3.5 text-red-400 mt-0.5 shrink-0" />
            <p className="text-xs text-red-400 flex-1">{error}</p>
            <button
              type="button"
              onClick={clearError}
              aria-label="Dismiss error"
              className="text-red-400 hover:text-red-300 text-xs underline shrink-0"
            >
              Dismiss
            </button>
          </div>
        )}

        {messages.length === 0 && (
          <div className="px-4 pt-4 pb-2 shrink-0">
            <p className="text-sm text-[var(--color-text-secondary)] leading-relaxed">
              Hi! I can answer questions about the portfolio owner using details from their resume.
            </p>
          </div>
        )}

        <div className="relative min-h-0 flex-1">
          <div
            ref={scrollRef}
            onScroll={updateScrollPosition}
            className="h-full overflow-y-auto overscroll-contain px-4 py-3"
            role="log"
            aria-live="off"
            aria-label="Chat messages"
          >
            {messages.map((message) => (
              <ChatMessage
                key={message.id}
                message={message}
                onRetry={retryMessage}
                retryDisabled={isBlocked}
              />
            ))}
          </div>
          {showScrollButton && (
            <button
              type="button"
              onClick={scrollToLatest}
              className="absolute bottom-3 left-1/2 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-[var(--color-border)] bg-[var(--color-bg-surface)] px-3 py-1.5 text-xs text-[var(--color-text-primary)] shadow-lg"
            >
              <ArrowDown className="h-3.5 w-3.5" />
              Latest message
            </button>
          )}
        </div>

        {showSuggestions && (
          <SuggestedQuestions
            onSelect={(question) => {
              clearError()
              sendMessage(question)
            }}
          />
        )}

        <div className="shrink-0 border-t border-[var(--color-border)] px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3">
          <div className="flex items-end gap-2
            bg-[var(--color-bg-elevated)] rounded-xl
            border border-[var(--color-border)]
            focus-within:border-orange-500/60 focus-within:ring-2 focus-within:ring-orange-500/25
            transition-colors duration-150">
            <textarea
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask about skills, experience, projects…"
              rows={1}
              maxLength={MAX_INPUT_LENGTH}
              disabled={isBlocked}
              aria-label="Chat input"
              aria-multiline="true"
              aria-describedby="chat-input-hint"
              className="flex-1 bg-transparent resize-none
                px-3 py-2.5
                text-sm text-[var(--color-text-primary)]
                placeholder:text-[var(--color-text-muted)]
                !outline-none
                disabled:opacity-50 disabled:cursor-not-allowed
                max-h-32 overflow-y-auto"
            />
            <button
              type="button"
              onClick={isStreaming ? cancelResponse : handleSend}
              disabled={isStreaming ? false : (!input.trim() || isBlocked)}
              aria-label={isStreaming ? 'Stop response' : 'Send message'}
              className="m-1.5 flex h-9 w-9 items-center justify-center rounded-lg
                bg-orange-500 hover:bg-orange-600
                text-white
                disabled:opacity-40 disabled:cursor-not-allowed
                transition-colors duration-150 shrink-0"
            >
              {isStreaming
                ? <Square className="h-3.5 w-3.5 fill-current" />
                : <Send className="h-4 w-4" />
              }
            </button>
          </div>
          <p id="chat-input-hint" className="mt-1 flex justify-between text-[10px] text-[var(--color-text-muted)]">
            <span>Shift+Enter for newline</span>
            {characterCount >= MAX_INPUT_LENGTH - 100 && (
            <span>{characterCount}/{MAX_INPUT_LENGTH}</span>
            )}
          </p>
        </div>
        <span className="sr-only" role="status" aria-live="polite">
          {assistiveStatus}
        </span>
      </div>
    </div>
  )
}
