import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertTriangle, CloudOff, Inbox, Loader2, RefreshCw, X } from 'lucide-react'
import { ApiError, errorText, get } from './api'
import type { CompStatus, Decision, Quality } from './types'

// ---------------------------------------------------------------- data loading

export type Loadable<T> = {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
  setData: (d: T) => void
}

/** GET a path; reloads when the path changes. `poll` refreshes in the background (ms). */
export function useApi<T>(path: string | null, poll = 0): Loadable<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(!!path)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((t) => t + 1), [])
  useEffect(() => {
    if (!path) return
    const ctl = new AbortController()
    setLoading(true)
    get<T>(path, ctl.signal)
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e) => {
        if (!(e instanceof DOMException && e.name === 'AbortError')) setError(e)
      })
      .finally(() => {
        if (!ctl.signal.aborted) setLoading(false)
      })
    return () => ctl.abort()
  }, [path, tick])
  useEffect(() => {
    if (!poll || !path) return
    const t = setInterval(reload, poll)
    return () => clearInterval(t)
  }, [poll, path, reload])
  return { data, error, loading, reload, setData }
}

// ---------------------------------------------------------------- states

export function Loading({ text = 'Loading…' }: { text?: string }) {
  return (
    <div className="state" role="status">
      <Loader2 className="spin" size={22} /> {text}
    </div>
  )
}

export function Processing({ text, started }: { text: string; started?: number }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [])
  const s = started ? Math.floor((now - started) / 1000) : null
  return (
    <div className="processing" role="status" aria-live="polite">
      <Loader2 className="spin" size={18} />
      <span>{text}</span>
      {s !== null && <span className="mute nowrap">{s} s</span>}
      <div className="bar"><i /></div>
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state empty">
      <Inbox size={28} />
      <b>{title}</b>
      {children && <div className="mute">{children}</div>}
    </div>
  )
}

export function ErrorBox({ error, retry, prefix }: { error: unknown; retry?: () => void; prefix?: string }) {
  const kind = error instanceof ApiError ? error.kind : 'error'
  const problems = error instanceof ApiError ? error.problems : []
  const Icon = kind === 'offline' ? CloudOff : AlertTriangle
  const title =
    kind === 'offline' ? 'Offline' : kind === 'unavailable' ? 'Not available' : kind === 'busy' ? 'Busy' : kind === 'blocked' ? 'Not yet' : 'Error'
  return (
    <div className={`alert ${kind === 'unavailable' || kind === 'busy' ? 'warn' : 'bad'}`} role="alert">
      <Icon size={18} />
      <div>
        <b>{title}: </b>
        {prefix ? `${prefix} ` : ''}
        {errorText(error)}
        {problems.length > 0 && (
          <ul>
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
      </div>
      {retry && (
        <button className="btn ghost sm" onClick={retry}>
          <RefreshCw size={14} /> Try again
        </button>
      )}
    </div>
  )
}

/** Renders loading / error / offline / empty, else children. */
export function View<T>({
  q,
  empty,
  children,
}: {
  q: Loadable<T>
  empty?: (d: T) => ReactNode | null
  children: (d: T) => ReactNode
}) {
  if (q.data === null && q.loading) return <Loading />
  if (q.data === null && q.error) return <ErrorBox error={q.error} retry={q.reload} />
  if (q.data === null) return null
  const e = empty?.(q.data)
  return (
    <>
      {q.error ? <ErrorBox error={q.error} retry={q.reload} prefix="Showing the last loaded data." /> : null}
      {e ? e : children(q.data)}
    </>
  )
}

// ---------------------------------------------------------------- badges

export const QUALITY_LABEL: Record<Quality, string> = {
  good: 'Good',
  damaged: 'Damaged',
  rotten: 'Rotten',
  mixed: 'Mixed quality',
  uncertain: 'Uncertain',
  image_insufficient: 'Image insufficient',
  not_checked: 'Not checked',
}

export function QualityBadge({ q }: { q: Quality | null | undefined }) {
  const v = q || 'not_checked'
  const tone = v === 'good' ? 'ok' : v === 'rotten' || v === 'damaged' ? 'bad' : v === 'not_checked' ? 'mute' : 'warn'
  return <span className={`chip ${tone}`}>{QUALITY_LABEL[v] ?? v}</span>
}

export const COMP_LABEL: Record<CompStatus, string> = {
  ok: 'OK',
  missing: 'Missing',
  extra: 'Extra',
  short: 'Short',
  over: 'Over',
  quality: 'Quality',
  unit_unknown: 'Unit unknown',
  unidentified: 'Unidentified',
  pending: 'Pending',
}

export function CompChip({ s }: { s: CompStatus }) {
  const tone = s === 'ok' ? 'ok' : s === 'missing' || s === 'short' || s === 'unidentified' ? 'bad' : s === 'pending' ? 'mute' : 'warn'
  return <span className={`chip ${tone}`}>{COMP_LABEL[s] ?? s}</span>
}

export const DECISION_LABEL: Record<Decision, string> = { pending: 'Pending', accept: 'Accepted', partial: 'Partial', reject: 'Rejected' }

export function StatusChip({ s }: { s: string }) {
  const tone = s === 'confirmed' || s === 'sent' ? 'ok' : s === 'cancelled' || s === 'failed' ? 'bad' : s === 'draft' || s === 'pending' ? 'warn' : 'mute'
  const label: Record<string, string> = { draft: 'Draft', confirmed: 'Confirmed', cancelled: 'Cancelled', sent: 'Sent', pending: 'Pending', failed: 'Failed' }
  return <span className={`chip ${tone}`}>{label[s] ?? s}</span>
}

export function DemoTag({ show = true, text = 'Demo' }: { show?: boolean | number; text?: string }) {
  return show ? <span className="chip demo" title="Fictional demo data">{text}</span> : null
}

// ---------------------------------------------------------------- layout bits

export function PageHead({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="pagehead">
      <div>
        <h1>{title}</h1>
        {sub && <p className="mute">{sub}</p>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  )
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
    return () => d?.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={`modal ${wide ? 'wide' : ''}`}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="modal-head">
        <h2>{title}</h2>
        <button className="icon-btn" onClick={onClose} aria-label="Close">
          <X size={20} />
        </button>
      </div>
      <div className="modal-body">{children}</div>
    </dialog>
  )
}

// ---------------------------------------------------------------- formatting

export function kg(v: number | null | undefined, unit = 'kg'): string {
  if (v === null || v === undefined) return '—'
  return `${Number(v.toFixed(3)).toLocaleString()} ${unit}`
}

export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return '—'
  return v.toLocaleString(undefined, { maximumFractionDigits: digits })
}

export function when(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

export function ms(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  return v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`
}
