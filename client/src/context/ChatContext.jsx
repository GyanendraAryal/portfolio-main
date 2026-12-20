import { useState, useCallback, useRef, useEffect, useLayoutEffect } from 'react'
import { ChatContext } from './ChatContextValue'
import { streamChat } from '../api/chat'

const STORAGE_KEY = 'chat_history'
const SESSION_KEY = 'chat_session_id'
const MAX_INPUT_LENGTH = 500
const MAX_HISTORY_MESSAGES = 80

function makeId(prefix) {
  const randomId = globalThis.crypto?.randomUUID?.()
  return `${prefix}_${randomId || `${Date.now()}_${Math.random().toString(36).slice(2, 10)}`}`
}

function makeSessionId() {
  return makeId('sess')
}

const storage = {
  get(key) {
    try {
      if (typeof window === 'undefined') return null
      const value = window.sessionStorage.getItem(key)
      return value === null ? null : JSON.parse(value)
    } catch {
      return null
    }
  },
  set(key, value) {
    try {
      if (typeof window !== 'undefined') {
        window.sessionStorage.setItem(key, JSON.stringify(value))
      }
    } catch {
      // Storage is optional; the current chat still works without it.
    }
  },
}

function loadMessages() {
  const saved = storage.get(STORAGE_KEY)
  if (!Array.isArray(saved)) return []

  return saved
    .filter((message) =>
      message
      && (message.role === 'user' || message.role === 'assistant')
      && typeof message.content === 'string'
    )
    .slice(-MAX_HISTORY_MESSAGES)
    .map((message) => ({
      ...message,
      id: message.id ?? makeId('message'),
      streaming: false,
      error: Boolean(message.error),
      errorMessage: typeof message.errorMessage === 'string' ? message.errorMessage : null,
      cancelled: Boolean(
        message.cancelled || (message.streaming && !message.error && !message.content)
      ),
    }))
}

function friendlyError(error) {
  if (error?.code === 'rate_limited') {
    return 'You have reached the short-term message limit.'
  }
  if (error?.code === 'stream_error') {
    return 'The assistant could not finish that response. Please try again.'
  }
  if (error?.code === 'http_error') {
    return error.status === 400
      ? error.message
      : 'The chat service is temporarily unavailable. Please try again.'
  }
  return 'Could not connect to the assistant. Check your connection and try again.'
}

export function ChatProvider({ children }) {
  const [isOpen, setIsOpen] = useState(false)
  const [messages, setMessages] = useState(loadMessages)
  const [isStreaming, setIsStreaming] = useState(false)
  const [rateLimitRemaining, setRateLimitRemaining] = useState(null)
  const [retryAfter, setRetryAfter] = useState(0)
  const [hasRateLimitCooldown, setHasRateLimitCooldown] = useState(false)
  const [error, setError] = useState(null)
  const [sessionId] = useState(() => {
    const saved = storage.get(SESSION_KEY)
    const id = typeof saved === 'string' && saved ? saved : makeSessionId()
    storage.set(SESSION_KEY, id)
    return id
  })

  const messagesRef = useRef(messages)
  const abortRef = useRef(null)
  const streamingRef = useRef(false)

  useLayoutEffect(() => {
    messagesRef.current = messages
  }, [messages])

  useEffect(() => {
    storage.set(STORAGE_KEY, messages)
  }, [messages])

  useEffect(() => {
    if (!hasRateLimitCooldown || retryAfter <= 0) return undefined

    const step = retryAfter > 60 ? 60 : 1
    const timer = setTimeout(() => {
      const remaining = Math.max(0, retryAfter - step)
      setRetryAfter(remaining)
      if (remaining === 0) {
        setHasRateLimitCooldown(false)
        setRateLimitRemaining((count) => (count === 0 ? null : count))
      }
    }, step * 1000)
    return () => clearTimeout(timer)
  }, [hasRateLimitCooldown, retryAfter])

  const openChat = useCallback(() => setIsOpen(true), [])

  const cancelResponse = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  const closeChat = useCallback(() => {
    setIsOpen(false)
    abortRef.current?.abort()
  }, [])

  const clearError = useCallback(() => setError(null), [])

  const runRequest = useCallback(async (text, assistantId) => {
    if (streamingRef.current) return

    streamingRef.current = true
    setIsStreaming(true)
    setError(null)

    const controller = new AbortController()
    abortRef.current = controller
    setMessages((previous) => previous.map((message) => (
      message.id === assistantId
        ? {
            ...message,
            content: '',
            streaming: true,
            error: false,
            errorMessage: null,
            cancelled: false,
          }
        : message
    )))

    try {
      const result = await streamChat(
        text,
        sessionId,
        (token) => {
          setMessages((previous) => previous.map((message) => (
            message.id === assistantId
              ? { ...message, content: message.content + token }
              : message
          )))
        },
        controller.signal,
      )

      if (result.rateLimitRemaining !== null) {
        setRateLimitRemaining(result.rateLimitRemaining)
      }
      setRetryAfter(0)
      setHasRateLimitCooldown(false)
      setMessages((previous) => previous.map((message) => (
        message.id === assistantId
          ? {
              ...message,
              content: result.answer,
              streaming: false,
              error: false,
              errorMessage: null,
              cancelled: false,
            }
          : message
      )))
    } catch (requestError) {
      if (controller.signal.aborted || requestError?.name === 'AbortError') {
        setMessages((previous) => previous.map((message) => (
          message.id === assistantId
            ? { ...message, streaming: false, cancelled: true }
            : message
        )))
        return
      }

      const message = friendlyError(requestError)
      setError(message)
      if (Number.isFinite(requestError?.remaining)) {
        setRateLimitRemaining(requestError.remaining)
      }
      if (requestError?.code === 'rate_limited') {
        const cooldown = Math.max(1, requestError.retryAfter ?? 60)
        setRetryAfter(cooldown)
        setHasRateLimitCooldown(true)
      }
      setMessages((previous) => previous.map((item) => (
        item.id === assistantId
          ? {
              ...item,
              streaming: false,
              error: true,
              errorMessage: message,
              cancelled: false,
            }
          : item
      )))
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        streamingRef.current = false
        setIsStreaming(false)
      }
    }
  }, [sessionId])

  const sendMessage = useCallback((text) => {
    const trimmed = text.trim()
    if (!trimmed) return

    if (Array.from(trimmed).length > MAX_INPUT_LENGTH) {
      setError(`Please keep your message under ${MAX_INPUT_LENGTH} characters.`)
      return
    }
    if (streamingRef.current || retryAfter > 0 || rateLimitRemaining === 0) return

    const userId = makeId('message')
    const assistantId = makeId('message')
    setMessages((previous) => [
      ...previous,
      { role: 'user', content: trimmed, id: userId },
      {
        role: 'assistant',
        content: '',
        id: assistantId,
        replyTo: userId,
        streaming: true,
      },
    ].slice(-MAX_HISTORY_MESSAGES))
    void runRequest(trimmed, assistantId)
  }, [rateLimitRemaining, retryAfter, runRequest])

  const retryMessage = useCallback((assistantId) => {
    if (streamingRef.current || retryAfter > 0 || rateLimitRemaining === 0) return

    const assistant = messagesRef.current.find((message) => message.id === assistantId)
    if (!assistant || (!assistant.error && !assistant.cancelled)) return

    let userMessage = messagesRef.current.find(
      (message) => message.id === assistant.replyTo && message.role === 'user',
    )
    if (!userMessage) {
      const assistantIndex = messagesRef.current.indexOf(assistant)
      userMessage = messagesRef.current
        .slice(0, assistantIndex)
        .reverse()
        .find((message) => message.role === 'user')
    }
    if (userMessage) void runRequest(userMessage.content, assistantId)
  }, [rateLimitRemaining, retryAfter, runRequest])

  return (
    <ChatContext.Provider value={{
      isOpen,
      openChat,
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
      sessionId,
    }}>
      {children}
    </ChatContext.Provider>
  )
}
