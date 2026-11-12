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

/** Headers for a fetch: the Bearer token when one is stored, plus Content-Type for JSON bodies. */
export function authHeaders(json = false): Record<string, string> {
  const headers: Record<string, string> = {}
  if (json) headers['Content-Type'] = 'application/json'
  const token = accessToken.get()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}
