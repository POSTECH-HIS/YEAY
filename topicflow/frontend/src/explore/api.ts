import { authHeaders } from '../api/auth'

// Small JSON fetch helper for the Explorer (same origin; errors carry the server's `detail`).

export async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: authHeaders(body !== undefined),
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
    signal,
  })
  if (!res.ok) {
    let detail = String(res.status)
    try {
      const d = ((await res.json()) as { detail?: unknown }).detail
      if (typeof d === 'string') detail = d
      else if (Array.isArray(d)) detail = d.map((x: { msg?: string }) => x.msg ?? '').filter(Boolean).join('; ') || detail
    } catch {
      /* not json */
    }
    throw new Error(detail)
  }
  return (await res.json()) as T
}
