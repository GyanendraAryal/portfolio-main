/**
 * Stream chat events from POST /api/chat/.
 *
 * @param {string} message
 * @param {string} sessionId
 * @param {(token: string) => void} onToken
 * @param {AbortSignal} [signal]
 * @returns {Promise<{answer: string, rateLimitRemaining: number|null}>}
 */

const BASE_URL = import.meta.env?.VITE_API_URL || 'http://127.0.0.1:8000/api'

function readRateLimitRemaining(response) {
  const value = response.headers.get('X-RateLimit-Remaining')
  if (value === null) return null

  const remaining = Number(value)
  return Number.isFinite(remaining) ? remaining : null
}

function parseRetryAfter(response) {
  const value = response.headers.get('Retry-After')
  if (!value) return 60

  const seconds = Number(value)
  if (Number.isFinite(seconds)) return Math.max(1, Math.ceil(seconds))

  const date = Date.parse(value)
  return Number.isNaN(date)
    ? 60
    : Math.max(1, Math.ceil((date - Date.now()) / 1000))
}

async function responseError(response) {
  let detail = `Request failed (${response.status}).`
  try {
    const body = await response.json()
    detail = body?.message || body?.detail || detail
  } catch {
    // Keep the status-based message for an empty or non-JSON error body.
  }
  return detail
}

function parseEvent(eventText, onToken, state) {
  const data = eventText
    .replace(/^\uFEFF/, '')
    .split(/\r?\n/)
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).replace(/^ /, ''))
    .join('\n')

  if (!data) return

  let event
  try {
    event = JSON.parse(data)
  } catch {
    const error = new Error('The assistant sent an unreadable response.')
    error.code = 'invalid_stream'
    throw error
  }

  if (!event || typeof event !== 'object' || Array.isArray(event)) {
    const error = new Error('The assistant sent an invalid response.')
    error.code = 'invalid_stream'
    throw error
  }

  if (typeof event.error === 'string' && event.error) {
    const error = new Error(event.error)
    error.code = 'stream_error'
    throw error
  }

  if (event.done === true) {
    state.finished = true
    return
  }

  if (typeof event.token === 'string' && event.token) {
    state.answer += event.token
    onToken(event.token)
  }
}

export async function streamChat(message, sessionId, onToken, signal) {
  const response = await fetch(`${BASE_URL}/chat/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, session_id: sessionId }),
    signal,
  })

  const rateLimitRemaining = readRateLimitRemaining(response)

  if (response.status === 429) {
    const error = new Error(await responseError(response))
    error.code = 'rate_limited'
    error.retryAfter = parseRetryAfter(response)
    error.remaining = rateLimitRemaining
    throw error
  }

  if (!response.ok) {
    const error = new Error(await responseError(response))
    error.code = 'http_error'
    error.status = response.status
    throw error
  }

  if (!response.body?.getReader) {
    const error = new Error('The assistant response stream is unavailable.')
    error.code = 'invalid_stream'
    throw error
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const state = { answer: '', finished: false }
  let buffer = ''
  let streamEnded = false

  try {
    while (!state.finished) {
      const { done, value } = await reader.read()

      if (done) {
        streamEnded = true
        buffer += decoder.decode()
        if (buffer.trim()) parseEvent(buffer, onToken, state)
        break
      }

      buffer += decoder.decode(value, { stream: true })
      const events = buffer.split(/\r?\n\r?\n/)
      buffer = events.pop() ?? ''

      for (const eventText of events) {
        parseEvent(eventText, onToken, state)
        if (state.finished) break
      }
    }

    if (!state.finished) {
      const error = new Error('The assistant response ended before it was complete.')
      error.code = 'incomplete_stream'
      throw error
    }

    if (!state.answer.trim()) {
      const error = new Error('The assistant returned an empty response.')
      error.code = 'empty_response'
      throw error
    }

    return { answer: state.answer, rateLimitRemaining }
  } finally {
    if (!streamEnded) {
      await reader.cancel().catch(() => {})
    }
  }
}
