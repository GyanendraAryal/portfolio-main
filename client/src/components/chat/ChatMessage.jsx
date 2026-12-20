import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AlertCircle, Check, Copy, RotateCcw } from 'lucide-react'
import TypingIndicator from './TypingIndicator'

const MARKDOWN_COMPONENTS = {
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="text-orange-500 underline underline-offset-2 hover:text-orange-400"
    >
      {children}
    </a>
  ),
  blockquote: ({ children }) => (
    <blockquote className="my-2 border-l-2 border-orange-500/60 pl-3 text-[var(--color-text-secondary)]">
      {children}
    </blockquote>
  ),
  h1: ({ children }) => (
    <h1 className="mb-2 mt-3 text-base font-semibold first:mt-0">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="mb-2 mt-3 text-sm font-semibold first:mt-0">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="mb-1 mt-2 text-sm font-semibold first:mt-0">{children}</h3>
  ),
  li: ({ children }) => <li className="pl-0.5">{children}</li>,
  ol: ({ children }) => (
    <ol className="my-2 list-decimal space-y-1 pl-5">{children}</ol>
  ),
  p: ({ children }) => (
    <p className="mb-2 whitespace-pre-wrap break-words last:mb-0">{children}</p>
  ),
  pre: ({ children }) => (
    <pre className="my-2 max-w-full overflow-x-auto rounded-lg bg-black/10 p-3 text-xs">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="my-2 max-w-full overflow-x-auto">
      <table className="w-full border-collapse text-left text-xs">{children}</table>
    </div>
  ),
  td: ({ children }) => (
    <td className="border border-[var(--color-border)] px-2 py-1.5 align-top">
      {children}
    </td>
  ),
  th: ({ children }) => (
    <th className="border border-[var(--color-border)] px-2 py-1.5 font-semibold">
      {children}
    </th>
  ),
  ul: ({ children }) => (
    <ul className="my-2 list-disc space-y-1 pl-5">{children}</ul>
  ),
  code: ({ children }) => (
    <code className="break-words rounded bg-black/10 px-1 py-0.5 text-[0.9em] text-orange-500">
      {children}
    </code>
  ),
}

export default function ChatMessage({ message, onRetry, retryDisabled = false }) {
  const { role, content, streaming, error, errorMessage, cancelled } = message
  const isUser = role === 'user'
  const hasError = Boolean(error)
  const canRetry = !isUser && !streaming && (hasError || cancelled)
  const [copyStatus, setCopyStatus] = useState('')
  const copyTimerRef = useRef(null)

  useEffect(() => () => clearTimeout(copyTimerRef.current), [])

  const handleCopy = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
      await navigator.clipboard.writeText(content)
      setCopyStatus('Copied')
    } catch {
      setCopyStatus('Copy failed')
    }

    clearTimeout(copyTimerRef.current)
    copyTimerRef.current = setTimeout(() => setCopyStatus(''), 2000)
  }

  return (
    <article
      className={`mb-4 flex w-full ${isUser ? 'justify-end' : 'justify-start'}`}
      aria-label={isUser ? 'Your message' : 'Assistant response'}
    >
      <div
        className={`group min-w-0 max-w-[90%] rounded-2xl px-4 py-3 text-sm leading-relaxed sm:max-w-[85%]
          ${isUser
            ? 'rounded-br-sm bg-orange-500 text-white'
            : 'rounded-bl-sm border border-[var(--color-border)] bg-[var(--color-bg-elevated)] text-[var(--color-text-primary)]'
          }
          ${hasError ? 'border-red-500/40' : ''}
        `}
      >
        {!isUser && streaming && !content && <TypingIndicator />}

        {!isUser && content && (
          <div className="break-words [&>*:first-child]:mt-0 [&>*:last-child]:mb-0">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>
              {content}
            </ReactMarkdown>
            {streaming && (
              <span
                className="ml-0.5 inline-block h-3.5 w-0.5 animate-pulse align-middle bg-orange-400"
                aria-hidden="true"
              />
            )}
          </div>
        )}

        {isUser && <p className="whitespace-pre-wrap break-words">{content}</p>}

        {hasError && (
          <div
            className="mt-2 flex items-start gap-2 border-t border-red-500/20 pt-2 text-xs text-red-500"
            role="alert"
          >
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{errorMessage || 'The assistant could not respond. Please try again.'}</span>
          </div>
        )}

        {cancelled && (
          <div className="mt-2 border-t border-[var(--color-border)] pt-2 text-xs text-[var(--color-text-muted)]">
            Response stopped before it finished.
          </div>
        )}

        {!isUser && !streaming && (canRetry || (content && !hasError && !cancelled)) && (
          <div className="mt-2 flex items-center justify-end gap-3 border-t border-[var(--color-border)]/70 pt-2">
            {canRetry && (
              <button
                type="button"
                onClick={() => onRetry?.(message.id)}
                disabled={retryDisabled}
                className="inline-flex items-center gap-1 text-xs text-orange-500 hover:text-orange-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RotateCcw className="h-3 w-3" />
                Try again
              </button>
            )}
            {content && !hasError && !cancelled && (
              <button
                type="button"
                onClick={handleCopy}
                aria-label={copyStatus ? `${copyStatus} response` : 'Copy response'}
                className="inline-flex items-center gap-1 text-xs text-[var(--color-text-muted)] transition-colors hover:text-[var(--color-text-primary)]"
              >
                {copyStatus === 'Copied'
                  ? <Check className="h-3 w-3 text-emerald-500" />
                  : <Copy className="h-3 w-3" />
                }
                {copyStatus || 'Copy'}
              </button>
            )}
          </div>
        )}
      </div>
    </article>
  )
}
