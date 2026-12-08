// API client for the Qi backend (FastAPI, same origin; Vite proxies /api in development).
// Every request carries the receiver's name in X-Qi-User (login is switched off for now).

const USER_KEY = 'qi.user'

export function getUser(): string {
  return localStorage.getItem(USER_KEY) || ''
}

export function setUser(name: string): void {
  localStorage.setItem(USER_KEY, name.trim().slice(0, 60))
  window.dispatchEvent(new Event('qi-user'))
}

/** What went wrong, in words the receiver can act on. */
export type ErrorKind = 'offline' | 'unavailable' | 'busy' | 'blocked' | 'error'

export class ApiError extends Error {
  kind: ErrorKind
  status: number
  problems: string[]
  constructor(message: string, kind: ErrorKind, status = 0, problems: string[] = []) {
    super(message)
    this.kind = kind
    this.status = status
    this.problems = problems
  }
}

function detailText(detail: unknown): { text: string; problems: string[] } {
  if (typeof detail === 'string') return { text: detail, problems: [] }
  if (Array.isArray(detail)) {
    // FastAPI validation errors
    return { text: detail.map((d) => (d && typeof d === 'object' && 'msg' in d ? String(d.msg) : String(d))).join('; '), problems: [] }
  }
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: string; problems?: string[] }
    return { text: d.message || JSON.stringify(detail), problems: d.problems || [] }
  }
  return { text: 'Unexpected error.', problems: [] }
}

type Options = {
  method?: string
  body?: unknown
  form?: FormData
  headers?: Record<string, string>
  signal?: AbortSignal
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers || {}) }
  const user = getUser()
  if (user) headers['X-Qi-User'] = user
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  let res: Response
  try {
    res = await fetch(path, { method: opts.method || (body ? 'POST' : 'GET'), headers, body, signal: opts.signal })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError('Cannot reach the Qi server. Check that it is running and that this device is on the same network.', 'offline')
  }
  const text = await res.text()
  let data: unknown = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!res.ok) {
    const raw = data && typeof data === 'object' && 'detail' in data ? (data as { detail: unknown }).detail : data
    const { text: msg, problems } = detailText(raw || res.statusText)
    const kindField = data && typeof data === 'object' && 'kind' in data ? String((data as { kind: unknown }).kind) : ''
    let kind: ErrorKind = 'error'
    if (res.status === 503 || kindField === 'service_unavailable') kind = 'unavailable'
    if (res.status === 429 || kindField === 'busy') kind = 'busy'
    if (res.status === 422 && problems.length) kind = 'blocked'
    if (res.status === 502 || res.status === 504) kind = 'offline'
    throw new ApiError(msg, kind, res.status, problems)
  }
  return data as T
}

export const get = <T,>(path: string, signal?: AbortSignal) => api<T>(path, { signal })
export const post = <T,>(path: string, body?: unknown, headers?: Record<string, string>) =>
  api<T>(path, { method: 'POST', body: body ?? {}, headers })
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: 'PATCH', body })
export const del = <T,>(path: string) => api<T>(path, { method: 'DELETE' })
export const upload = <T,>(path: string, form: FormData) => api<T>(path, { method: 'POST', form })

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return String(e)
}

export function uuid(): string {
  const c: Crypto = globalThis.crypto
  // randomUUID exists only in secure contexts (https or 127.0.0.1); a tablet on plain http over the LAN has not got it
  if (typeof c.randomUUID === 'function') return c.randomUUID()
  const b = new Uint8Array(16)
  c.getRandomValues(b)
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}
