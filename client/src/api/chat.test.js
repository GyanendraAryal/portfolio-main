import assert from 'node:assert/strict'
import test from 'node:test'
import { streamChat } from './chat.js'

const encoder = new TextEncoder()

function eventStream(chunks, { status = 200, headers = {} } = {}) {
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })

  return new Response(body, {
    status,
    headers: { 'Content-Type': 'text/event-stream', ...headers },
  })
}

async function withFetch(response, run) {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => response
  try {
    return await run()
  } finally {
    globalThis.fetch = originalFetch
  }
}

test('parses events split across arbitrary network chunks', async () => {
  const tokens = []
  const response = eventStream([
    'data: {"token":"**skill',
    's**: Python"}\r',
    '\n\r\n',
    'data: {"done": true}\n\n',
  ])

  const result = await withFetch(response, () => (
    streamChat('skills?', 'session', (token) => tokens.push(token))
  ))

  assert.equal(result.answer, '**skills**: Python')
  assert.deepEqual(tokens, ['**skills**: Python'])
})

test('rejects stream errors and incomplete responses instead of showing blank answers', async () => {
  const errorResponse = eventStream(['data: {"error":"Assistant unavailable"}\n\n'])
  await assert.rejects(
    withFetch(errorResponse, () => streamChat('skills?', 'session', () => {})),
    (error) => error.code === 'stream_error',
  )

  const incompleteResponse = eventStream(['data: {"token":"Partial"}\n\n'])
  await assert.rejects(
    withFetch(incompleteResponse, () => streamChat('skills?', 'session', () => {})),
    (error) => error.code === 'incomplete_stream',
  )
})

test('rejects malformed and empty completion events', async () => {
  const malformedResponse = eventStream(['data: not-json\n\n'])
  await assert.rejects(
    withFetch(malformedResponse, () => streamChat('skills?', 'session', () => {})),
    (error) => error.code === 'invalid_stream',
  )

  const emptyResponse = eventStream(['data: {"done":true}\n\n'])
  await assert.rejects(
    withFetch(emptyResponse, () => streamChat('skills?', 'session', () => {})),
    (error) => error.code === 'empty_response',
  )
})

test('preserves rate-limit cooldown and remaining-quota headers', async () => {
  const response = new Response(JSON.stringify({ message: 'Too many requests.' }), {
    status: 429,
    headers: {
      'Content-Type': 'application/json',
      'Retry-After': '12',
      'X-RateLimit-Remaining': '4',
    },
  })

  await assert.rejects(
    withFetch(response, () => streamChat('skills?', 'session', () => {})),
    (error) => (
      error.code === 'rate_limited'
      && error.retryAfter === 12
      && error.remaining === 4
    ),
  )
})
