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

// Phone pass (D36): the 6-digit join code returns a pass scoped to one shared session and one participant, so a
// phone never has to type the long access token. Used only on the #phone screen.
const PASS_KEY = 'topicflow.phone_pass'

export const phonePass = {
  get(): string | null {
    try {
      return localStorage.getItem(PASS_KEY)
    } catch {
      return null
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(PASS_KEY, token)
      else localStorage.removeItem(PASS_KEY)
    } catch {
      /* storage unavailable */
    }
  },
}

/** The phone screen prefers its pass (a stale access token typed earlier must not shadow it); every other screen
 *  uses only the access token (a pass would be refused there anyway). */
export function pickToken(phoneScreen: boolean, pass: string | null, token: string | null): string | null {
  return phoneScreen ? pass ?? token : token
}

function onPhoneScreen(): boolean {
  return typeof location !== 'undefined' && location.hash.startsWith('#phone')
}

/** The bearer value this screen sends (HTTP header, and inside the Live Voice session.start). */
export function currentToken(): string | null {
  return pickToken(onPhoneScreen(), phonePass.get(), accessToken.get())
}

/** Headers for a fetch: the Bearer token when one is stored, plus Content-Type for JSON bodies. */
export function authHeaders(json = false): Record<string, string> {
  const headers: Record<string, string> = {}
  if (json) headers['Content-Type'] = 'application/json'
  const token = currentToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

// A 401 (or a phone pass refused with 403 "forbidden") from any API call or the shared-session event stream is reported here so a screen without its own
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
