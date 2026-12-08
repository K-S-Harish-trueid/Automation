import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Ban, CheckCircle2, ClipboardCheck, GitCompare, TriangleAlert } from 'lucide-react'
import { patch, post, uuid } from '../api'
import type { Delivery, Grn, Product, Vendor } from '../types'
import { DemoTag, ErrorBox, Loading, PageHead, StatusChip, useApi, when } from '../ui'
import Photos from '../delivery/Photos'
import Lines from '../delivery/Lines'
import Voice from '../delivery/Voice'
import Receipt from '../delivery/Receipt'
import ComparisonTable from '../delivery/ComparisonTable'
import CheckDialog from '../delivery/CheckDialog'
import { findRegion, type RegionRef } from '../delivery/common'

export function Problems({ problems }: { problems: string[] }) {
  if (!problems.length) {
    return (
      <div className="alert ok small">
        <CheckCircle2 size={16} /> Everything needed is filled in. You can confirm the goods received.
      </div>
    )
  }
  return (
    <div className="alert warn">
      <TriangleAlert size={18} />
      <div>
        <b>Before confirming:</b>
        <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
      </div>
    </div>
  )
}

export default function Receive() {
  const { id } = useParams()
  const q = useApi<Delivery>(`/api/deliveries/${id}`)
  const products = useApi<Product[]>('/api/products')
  const vendors = useApi<Vendor[]>('/api/vendors')
  const [idem] = useState(uuid) // one Idempotency-Key per delivery screen: a double tap cannot create two GRNs
  const [open, setOpen] = useState<{ photoId: number; n: number } | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [err, setErr] = useState<unknown>(null)
  const nav = useNavigate()

  if (!q.data && q.loading) return <Loading text="Loading the delivery…" />
  if (!q.data) return <ErrorBox error={q.error} retry={q.reload} />
  const d = q.data
  const onChange = (x: Delivery) => q.setData(x)
  const readOnly = d.status !== 'draft'
  const prods = products.data || []
  const vends = (vendors.data || []).filter((v) => v.active || v.id === d.vendor_id)
  const openRef: RegionRef | null = open ? findRegion(d, open.photoId, open.n) : null

  const confirm = async () => {
    setConfirming(true)
    setErr(null)
    try {
      const out = await post<{ grn: Grn }>(`/api/deliveries/${d.id}/confirm`, {}, { 'Idempotency-Key': idem })
      nav(`/grns/${out.grn.grn_no}`)
    } catch (e) {
      setErr(e)
      q.reload()
    } finally {
      setConfirming(false)
    }
  }
  const cancel = async () => {
    if (!window.confirm('Cancel this delivery? It stays in the history as cancelled.')) return
    try {
      await post(`/api/deliveries/${d.id}/cancel`)
      q.reload()
    } catch (e) {
      setErr(e)
    }
  }
  const setVendor = async (v: string) => {
    setErr(null)
    try {
      onChange(await patch<Delivery>(`/api/deliveries/${d.id}`, { vendor_id: v ? Number(v) : null }))
    } catch (e) {
      setErr(e)
    }
  }

  return (
    <>
      <PageHead
        title={d.mode === 'receipt' ? 'Receive with a receipt' : 'Receive without a receipt'}
        sub={
          <>
            <StatusChip s={d.status} /> <DemoTag show={d.demo} text="Demo delivery" /> Started {when(d.created)} by {d.created_by || '—'}
          </>
        }
        actions={
          d.mode === 'receipt' && (
            <Link className="btn" to={`/deliveries/${d.id}/comparison`}>
              <GitCompare size={16} /> Comparison
            </Link>
          )
        }
      />
      {d.demo ? <p className="mute small">{d.notes}</p> : null}
      {q.error ? <ErrorBox error={q.error} retry={q.reload} prefix="Could not refresh." /> : null}
      {products.error ? <ErrorBox error={products.error} retry={products.reload} prefix="Product list:" /> : null}
      {d.status === 'confirmed' && d.grn_no && (
        <div className="alert ok">
          <CheckCircle2 size={18} /> Confirmed as <Link to={`/grns/${d.grn_no}`}>{d.grn_no}</Link> by {d.confirmed_by} on {when(d.confirmed_at)}.
        </div>
      )}
      {d.status === 'cancelled' && <div className="alert muted">This delivery was cancelled.</div>}

      {d.mode === 'no_receipt' && (
        <section className="card narrow-inline">
          <label>
            Vendor
            <select value={d.vendor_id ?? ''} disabled={readOnly} onChange={(e) => setVendor(e.target.value)}>
              <option value="">Choose a vendor…</option>
              {vends.map((v) => (
                <option key={v.id} value={v.id}>{v.name}{v.demo ? ' (demo)' : ''}</option>
              ))}
            </select>
          </label>
        </section>
      )}

      {d.mode === 'receipt' && <Receipt d={d} products={prods} vendors={vends} readOnly={readOnly} onChange={onChange} />}

      <div className="receive-grid">
        <Photos d={d} readOnly={readOnly} onChange={onChange} onOpen={(r) => setOpen({ photoId: r.photo.id, n: r.region.n })} />
        <div className="receive-side">
          <Lines d={d} products={prods} readOnly={readOnly} onChange={onChange} onOpen={(r) => setOpen({ photoId: r.photo.id, n: r.region.n })} />
          <Voice d={d} readOnly={readOnly} onChange={onChange} />
        </div>
      </div>

      {d.mode === 'receipt' && <ComparisonTable d={d} readOnly={readOnly} onChange={onChange} />}

      {!readOnly && (
        <section className="card confirm-card">
          <h2>Confirm goods received</h2>
          <Problems problems={d.problems} />
          {err ? <ErrorBox error={err} /> : null}
          <div className="row gap wrap">
            <button className="btn primary lg" disabled={d.problems.length > 0 || confirming} onClick={confirm}>
              <ClipboardCheck size={20} /> {confirming ? 'Confirming…' : 'Confirm goods received'}
            </button>
            <button className="btn ghost" onClick={cancel} disabled={confirming}>
              <Ban size={16} /> Cancel delivery
            </button>
          </div>
          <p className="mute small">
            Confirming creates the Goods Received Note and queues the accepted quantities for the RMS. Only this button can
            confirm; voice cannot.
          </p>
        </section>
      )}

      {openRef && (
        <CheckDialog d={d} at={openRef} products={prods} readOnly={readOnly} onChange={onChange} onClose={() => setOpen(null)} />
      )}
    </>
  )
}
