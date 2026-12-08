import { useState } from 'react'
import { Check, Plus, Trash2 } from 'lucide-react'
import { del, patch, post } from '../api'
import type { Decision, Delivery, Line, Product, Quality } from '../types'
import { DECISION_LABEL, ErrorBox, Modal, QUALITY_LABEL, QualityBadge, kg } from '../ui'
import { Crop, NumField, ProductSelect, TextField, findRegion, photoNo, type RegionRef } from './common'

function DecisionDialog({
  line,
  kind,
  onSave,
  onClose,
}: {
  line: Line
  kind: 'partial' | 'reject'
  onSave: (body: Record<string, unknown>) => Promise<boolean>
  onClose: () => void
}) {
  const rec = line.received_qty
  const [acc, setAcc] = useState<string>(kind === 'partial' ? String(line.accepted_qty ?? '') : '0')
  const [reason, setReason] = useState(line.reject_reason || '')
  const accN = acc.trim() === '' ? NaN : Number(acc.replace(',', '.'))
  const rejected = rec !== null && !isNaN(accN) ? Math.round((rec - accN) * 1000) / 1000 : null
  const valid =
    kind === 'reject'
      ? reason.trim() !== ''
      : rec !== null && !isNaN(accN) && accN >= 0 && accN <= rec && (rejected === 0 || reason.trim() !== '')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    const ok = await onSave(
      kind === 'reject' ? { decision: 'reject', reject_reason: reason.trim() } : { decision: 'partial', accepted_qty: accN, reject_reason: reason.trim() || null },
    )
    setBusy(false)
    if (ok) onClose()
  }
  return (
    <Modal title={`${kind === 'partial' ? 'Partly accept' : 'Reject'} ${line.name}`} onClose={onClose}>
      <div className="stackform">
        <p className="mute">Received: {kg(rec)}</p>
        {kind === 'partial' && (
          <label>
            Accepted kg
            <input type="number" inputMode="decimal" min={0} max={rec ?? undefined} step="any" value={acc} onChange={(e) => setAcc(e.target.value)} autoFocus />
          </label>
        )}
        {kind === 'partial' && rejected !== null && rejected >= 0 && <p>Rejected: {kg(rejected)}</p>}
        {kind === 'partial' && rec !== null && !isNaN(accN) && (accN < 0 || accN > rec) && (
          <p className="bad-text">Accepted must be between 0 and {kg(rec)}.</p>
        )}
        <label>
          Reason for rejecting {kind === 'reject' ? 'it' : 'the rest'}
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. rotten, damaged, short weight" autoFocus={kind === 'reject'} />
        </label>
        <div className="row gap">
          <button className="btn primary" disabled={!valid || busy} onClick={save}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button className="btn ghost" onClick={onClose}>Cancel</button>
        </div>
      </div>
    </Modal>
  )
}

function LineRow({
  d,
  line,
  products,
  readOnly,
  onChange,
  onOpen,
}: {
  d: Delivery
  line: Line
  products: Product[]
  readOnly: boolean
  onChange: (d: Delivery) => void
  onOpen: (r: RegionRef) => void
}) {
  const [err, setErr] = useState<unknown>(null)
  const [dialog, setDialog] = useState<'partial' | 'reject' | null>(null)
  const save = async (body: Record<string, unknown>) => {
    setErr(null)
    try {
      onChange(await patch<Delivery>(`/api/lines/${line.id}`, body))
      return true
    } catch (e) {
      setErr(e)
      return false
    }
  }
  const remove = async () => {
    if (!window.confirm(`Remove ${line.name} from this delivery?`)) return
    setErr(null)
    try {
      onChange(await del<Delivery>(`/api/lines/${line.id}`))
    } catch (e) {
      setErr(e)
    }
  }
  const counted = line.evidence.filter((e) => !e.duplicate_of)
  const dec = (k: Decision) => {
    if (k === 'accept') save({ decision: 'accept' })
    else setDialog(k as 'partial' | 'reject')
  }
  const needsProduct = !line.product_key
  return (
    <div className={`line ${line.decision}`}>
      <div className="line-main">
        <div className="line-name">
          {needsProduct ? (
            <>
              <b className="bad-text">{line.name}</b>
              <ProductSelect products={products} value={null} disabled={readOnly} onChange={(k) => save({ product_key: k, identity: 'confirmed' })} />
            </>
          ) : (
            <>
              <b>{line.name}</b>{' '}
              {line.identity === 'confirmed' ? (
                <span className="chip ok">Confirmed</span>
              ) : (
                !readOnly && (
                  <button className="btn sm" onClick={() => save({ identity: 'confirmed' })}>
                    <Check size={14} /> Confirm product
                  </button>
                )
              )}
            </>
          )}
          <div className="mute small">
            {line.source === 'detection' ? 'From photo' : line.source === 'receipt' ? 'From receipt' : line.source === 'voice' ? 'From voice' : 'Added by hand'}
            {line.billed_qty !== null && ` · billed ${line.billed_qty} ${line.billed_unit || 'kg'}`}
            {counted.length > 0 && ` · ${counted.length} crate${counted.length === 1 ? '' : 's'} seen`}
          </div>
        </div>
        <label className="line-qty">
          Received kg
          <NumField value={line.received_qty} label={`Received kg of ${line.name}`} disabled={readOnly} placeholder="kg" onSave={(v) => save({ received_qty: v })} />
        </label>
        <div className="line-dec">
          <div className="seg" role="group" aria-label="Decision">
            {(['accept', 'partial', 'reject'] as Decision[]).map((k) => (
              <button
                key={k}
                className={`seg-btn ${k} ${line.decision === k ? 'on' : ''}`}
                disabled={readOnly || (k !== 'reject' && line.received_qty === null)}
                onClick={() => dec(k)}
                aria-pressed={line.decision === k}
                title={k !== 'reject' && line.received_qty === null ? 'Enter the quantity received first' : undefined}
              >
                {k === 'accept' ? 'Accept' : k === 'partial' ? 'Partial' : 'Reject'}
              </button>
            ))}
          </div>
          <div className="small">
            {line.decision === 'pending' ? (
              <span className="mute">No decision yet</span>
            ) : (
              <>
                {DECISION_LABEL[line.decision]}: {kg(line.accepted_qty)} accepted · {kg(line.rejected_qty)} rejected
              </>
            )}
          </div>
        </div>
        <div className="line-q">
          <QualityBadge q={line.quality} />
          {!readOnly && (
            <select
              aria-label={`Quality of ${line.name}`}
              className="sm"
              value=""
              onChange={(e) => e.target.value && save({ quality: e.target.value as Quality })}
            >
              <option value="">Set quality…</option>
              {(Object.keys(QUALITY_LABEL) as Quality[]).filter((k) => k !== 'not_checked').map((k) => (
                <option key={k} value={k}>{QUALITY_LABEL[k]}</option>
              ))}
            </select>
          )}
          {line.quality_detail?.manual && <span className="mute small">set by hand</span>}
        </div>
        {!readOnly && (
          <button className="icon-btn" onClick={remove} aria-label={`Remove ${line.name}`}>
            <Trash2 size={18} />
          </button>
        )}
      </div>
      {(line.rejected_qty ?? 0) > 0 && (
        <label className="line-reason">
          Reason for the rejected {kg(line.rejected_qty)}
          <TextField value={line.reject_reason} label="Reject reason" disabled={readOnly} placeholder="Required" onSave={(v) => save({ reject_reason: v })} />
        </label>
      )}
      {line.evidence.length > 0 && (
        <div className="thumbs">
          {line.evidence.map((e) => {
            const ref = findRegion(d, e.photo_id, e.n)
            if (!ref) return null
            return (
              <button
                key={`${e.photo_id}-${e.n}`}
                className={`thumb ${e.duplicate_of ? 'dup' : ''}`}
                onClick={() => onOpen(ref)}
                title={e.duplicate_of ? 'Possible duplicate, not counted' : `Photo ${photoNo(d, e.photo_id)} #${e.n}`}
              >
                <Crop photo={ref.photo} box={e.box} />
                <span>{photoNo(d, e.photo_id)}#{e.n}</span>
              </button>
            )
          })}
        </div>
      )}
      {err ? <ErrorBox error={err} /> : null}
      {dialog && <DecisionDialog line={line} kind={dialog} onSave={save} onClose={() => setDialog(null)} />}
    </div>
  )
}

export default function Lines({
  d,
  products,
  readOnly,
  onChange,
  onOpen,
}: {
  d: Delivery
  products: Product[]
  readOnly: boolean
  onChange: (d: Delivery) => void
  onOpen: (r: RegionRef) => void
}) {
  const [key, setKey] = useState('')
  const [err, setErr] = useState<unknown>(null)
  const used = new Set(d.lines.map((l) => l.product_key))
  const add = async () => {
    setErr(null)
    try {
      onChange(await post<Delivery>(`/api/deliveries/${d.id}/lines`, { product_key: key }))
      setKey('')
    } catch (e) {
      setErr(e)
    }
  }
  const totals = d.lines.reduce(
    (t, l) => ({ rec: t.rec + (l.received_qty || 0), acc: t.acc + (l.accepted_qty || 0), rej: t.rej + (l.rejected_qty || 0) }),
    { rec: 0, acc: 0, rej: 0 },
  )
  return (
    <section className="card">
      <div className="section-head">
        <h2>Products found</h2>
        <span className="mute small">
          {d.lines.length} line{d.lines.length === 1 ? '' : 's'} · received {kg(totals.rec)} · accepted {kg(totals.acc)} · rejected {kg(totals.rej)}
        </span>
      </div>
      <p className="mute small">One line per product. Enter the weight from the scale; Qi never estimates kilograms from a photo.</p>
      {d.lines.length === 0 && <div className="state empty small">No products yet. Analyse a photo, use voice, or add a product below.</div>}
      <div className="lines">
        {d.lines.map((l) => (
          <LineRow key={l.id} d={d} line={l} products={products} readOnly={readOnly} onChange={onChange} onOpen={onOpen} />
        ))}
      </div>
      {!readOnly && (
        <div className="row gap wrap add-line">
          <ProductSelect
            products={products.filter((p) => !used.has(p.key))}
            value={key}
            onChange={setKey}
            placeholder="Add a product by hand…"
            label="Add a product"
          />
          <button className="btn" disabled={!key} onClick={add}>
            <Plus size={16} /> Add product
          </button>
        </div>
      )}
      {err ? <ErrorBox error={err} /> : null}
    </section>
  )
}
