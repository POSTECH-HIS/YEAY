// Access token for servers with TOPICFLOW_ACCESS_TOKEN set. Kept only in this browser (localStorage).
// Every same-origin API call adds it as a Bearer header; the Live Voice socket sends it inside session.start
// (never in the URL).

const TOKEN_KEY = 'topicflow.access_token'

export const accessToken = {
  get(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY)
    } catch {
      return null
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token)
      else localStorage.removeItem(TOKEN_KEY)
    } catch {
      /* storage unavailable */
    }
  },
}

// Device token: a phone is paired once with a 6-digit code from the operator screen (backend chat/devices.py) and
// keeps this token; the laptop uses the access token. Either one authenticates every API call and the voice socket.
const DEVICE_KEY = 'topicflow.device_token'

export const deviceToken = {
  get(): string | null {
    try {
      return localStorage.getItem(DEVICE_KEY)
    } catch {
      return null
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(DEVICE_KEY, token)
      else localStorage.removeItem(DEVICE_KEY)
    } catch {
      /* storage unavailable */
    }
  },
}

/** The bearer value this browser sends (HTTP header, and inside the Live Voice session.start). */
export function currentToken(): string | null {
  return accessToken.get() ?? deviceToken.get()
}

/** Headers for a fetch: the Bearer token when one is stored, plus Content-Type for JSON bodies. */
export function authHeaders(json = false): Record<string, string> {
  const headers: Record<string, string> = {}
  if (json) headers['Content-Type'] = 'application/json'
  const token = currentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

// A 401 from any API call or the shared-session event stream is reported here so a screen without its own
// token handling (the term app: #operator, #phone) can show the token form instead of a dead end.
type Listener = () => void
const listeners = new Set<Listener>()

export function onUnauthorized(fn: Listener): () => void {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

export function reportUnauthorized() {
  for (const fn of [...listeners]) fn()
}

/** Whether a screen must ask for the access token: the server requires one and none is stored, or one was rejected. */
export function needsTokenGate(authRequired: boolean | undefined, stored: string | null, rejected: boolean): boolean {
  if (rejected) return true
  return authRequired === true && !stored
}
