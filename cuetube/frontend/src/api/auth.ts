// Access token for servers with CUETUBE_ACCESS_TOKEN set. Kept only in this browser (localStorage).
// Every same-origin API call adds it as a Bearer header; the Live Voice socket sends it inside session.start
// (never in the URL).

/** A value kept in this browser's localStorage (null when storage is unavailable). `legacyKey`: the key of before the
 *  rename (TopicFlow -> CueTube, 2026-12-17); a value found only there is moved to `key`, so a paired phone or a
 *  logged-in laptop stays signed in. */
export function stored(key: string, legacyKey?: string) {
  return {
    get(): string | null {
      try {
        const value = localStorage.getItem(key)
        if (value !== null || !legacyKey) return value
        const old = localStorage.getItem(legacyKey)
        if (old !== null) {
          localStorage.setItem(key, old)
          localStorage.removeItem(legacyKey)
        }
        return old
      } catch {
        return null
      }
    },
    set(value: string | null) {
      try {
        if (value) localStorage.setItem(key, value)
        else localStorage.removeItem(key)
      } catch {
        /* storage unavailable */
      }
    },
  }
}

export const accessToken = stored('cuetube.access_token', 'topicflow.access_token')

// Device token: a phone is paired once with a 6-digit code from the operator screen (backend chat/devices.py) and
// keeps this token; the laptop uses the access token. Either one authenticates every API call and the voice socket.
export const deviceToken = stored('cuetube.device_token', 'topicflow.device_token')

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

// Operator login (ID + password): the server returns an operator session token, kept exactly like the access token
// (same storage, same Bearer header, same voice socket field). Logging out ends it on the server too.

/** What a failed login means for the person: wrong ID/password, too many attempts, or anything else. */
export function loginFailure(status: number): 'invalid' | 'locked' | 'error' {
  if (status === 401) return 'invalid'
  if (status === 429) return 'locked'
  return 'error'
}

/** Logs in; on success the token is stored and null is returned, otherwise the failure kind. */
export async function login(username: string, password: string): Promise<null | 'invalid' | 'locked' | 'error'> {
  let res: Response
  try {
    res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
      credentials: 'omit',
    })
  } catch {
    return 'error'
  }
  if (!res.ok) return loginFailure(res.status)
  const data = (await res.json().catch(() => null)) as { token?: string } | null
  if (!data?.token) return 'error'
  accessToken.set(data.token)
  return null
}

/** Ends this browser's login (server side first, then the stored token). */
export async function logout(): Promise<void> {
  try {
    await fetch('/api/auth/logout', { method: 'POST', headers: authHeaders(), credentials: 'omit' })
  } catch {
    /* offline: the token still expires on its own */
  }
  accessToken.set(null)
}
