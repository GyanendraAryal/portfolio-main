import { createContext } from 'react'

export const ChatContext = createContext({
  isOpen: false,
  openChat: () => {},
  closeChat: () => {},
  messages: [],
  sendMessage: async () => {},
  retryMessage: () => {},
  cancelResponse: () => {},
  isStreaming: false,
  rateLimitRemaining: null,
  retryAfter: 0,
  error: null,
  clearError: () => {},
  sessionId: '',
})
