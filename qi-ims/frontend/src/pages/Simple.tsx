import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Pencil, Plus, Search } from 'lucide-react'
import { patch, post } from '../api'
import type { DeliverySummary, GrnLine, Product, Vendor } from '../types'
import { DemoTag, Empty, ErrorBox, Modal, PageHead, QualityBadge, StatusChip, View, num, useApi, when } from '../ui'

// ---------------------------------------------------------------- inventory

type Inv = {
  items: { product_key: string; name: string; unit: string; accepted: number; rejected: number; deliveries: number; sent_to_rms: number; last_received: string | null }[]
  products_in_catalogue: number
  rms_mode: string
}

export function Inventory() {
  const q = useApi<Inv>('/api/inventory')
  return (
    <>
      <PageHead title="Current inventory" sub="Accepted through Qi, not the RMS stock balance. The RMS stays the inventory system of record." />
      <div className="alert muted small">
        These totals add up every Goods Received Note confirmed in Qi. Sales, wastage and transfers are recorded in the RMS, so
        this is not stock on hand.
      </div>
      <View q={q} empty={(d) => (d.items.length ? null : <Empty title="Nothing accepted through Qi yet" />)}>
        {(d) => (
          <section className="card">
            <p className="small mute">RMS connector mode: {d.rms_mode === 'stub' ? 'stub (local test ledger only)' : d.rms_mode}</p>
            <table className="tbl stack">
              <thead><tr><th>Product</th><th className="num">Accepted kg</th><th className="num">Sent to RMS kg</th><th className="num">Rejected kg</th><th className="num">Deliveries</th><th>Last received</th></tr></thead>
              <tbody>
                {d.items.map((i) => (
                  <tr key={i.product_key}>
                    <td data-l="Product"><b>{i.name}</b></td>
                    <td data-l="Accepted kg" className="num">{num(i.accepted, 3)}</td>
                    <td data-l="Sent to RMS kg" className="num">{num(i.sent_to_rms, 3)}</td>
                    <td data-l="Rejected kg" className="num">{num(i.rejected, 3)}</td>
                    <td data-l="Deliveries" className="num">{i.deliveries}</td>
                    <td data-l="Last received" className="nowrap">{when(i.last_received)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
    </>
  )
}

// ---------------------------------------------------------------- history

export function DeliveryHistory() {
  const [status, setStatus] = useState('')
  const [vendor, setVendor] = useState('')
  const [text, setText] = useState('')
  const [search, setSearch] = useState('')
  const vendors = useApi<Vendor[]>('/api/vendors')
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (vendor) params.set('vendor_id', vendor)
  if (search) params.set('q', search)
  params.set('limit', '300')
  const q = useApi<DeliverySummary[]>(`/api/deliveries?${params}`)
  return (
    <>
      <PageHead title="Delivery history" sub="Every delivery, newest change first." />
      <form className="filters card" onSubmit={(e) => { e.preventDefault(); setSearch(text.trim()) }}>
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option><option value="draft">Draft</option><option value="confirmed">Confirmed</option><option value="cancelled">Cancelled</option>
          </select>
        </label>
        <label>Vendor
          <select value={vendor} onChange={(e) => setVendor(e.target.value)}>
            <option value="">All</option>
            {(vendors.data || []).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
          </select>
        </label>
        <label className="grow">Search receipt, GRN or vendor
          <span className="row gap"><input value={text} onChange={(e) => setText(e.target.value)} /><button className="btn"><Search size={16} /> Search</button></span>
        </label>
      </form>
      <View q={q} empty={(d) => (d.length ? null : <Empty title="No deliveries match" />)}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>Vendor</th><th>Type</th><th>Status</th><th>Receipt</th><th>GRN</th><th className="num">Accepted kg</th><th className="num">Rejected kg</th><th>Updated</th></tr></thead>
              <tbody>
                {d.map((r) => (
                  <tr key={r.id}>
                    <td data-l="Vendor"><Link to={`/deliveries/${r.id}`}>{r.vendor_name || 'No vendor'}</Link> <DemoTag show={r.demo} /></td>
                    <td data-l="Type">{r.mode === 'receipt' ? 'With receipt' : 'Without receipt'}</td>
                    <td data-l="Status"><StatusChip s={r.status} /></td>
                    <td data-l="Receipt">{r.receipt_ref || '—'}</td>
                    <td data-l="GRN">{r.grn_no ? <Link to={`/grns/${r.grn_no}`}>{r.grn_no}</Link> : '—'}</td>
                    <td data-l="Accepted kg" className="num">{num(r.accepted, 3)}</td>
                    <td data-l="Rejected kg" className="num">{num(r.rejected, 3)}</td>
                    <td data-l="Updated" className="nowrap">{when(r.updated)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
    </>
  )
}

// ---------------------------------------------------------------- rejected

type RejectedRow = GrnLine & { grn_no: string; vendor: string | null; confirmed_at: string; delivery_id: string }

export function Rejected() {
  const q = useApi<RejectedRow[]>('/api/rejected')
  return (
    <>
      <PageHead title="Rejected goods" sub="Every line with a rejected quantity on a confirmed Goods Received Note." />
      <View q={q} empty={(d) => (d.length ? null : <Empty title="No rejected goods" />)}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>Product</th><th>Vendor</th><th>GRN</th><th className="num">Rejected kg</th><th className="num">Received kg</th><th>Reason</th><th>Quality</th><th>Date</th></tr></thead>
              <tbody>
                {d.map((r, i) => (
                  <tr key={i}>
                    <td data-l="Product"><b>{r.name}</b></td>
                    <td data-l="Vendor">{r.vendor || '—'}</td>
                    <td data-l="GRN"><Link to={`/grns/${r.grn_no}`}>{r.grn_no}</Link></td>
                    <td data-l="Rejected kg" className="num">{num(r.rejected, 3)}</td>
                    <td data-l="Received kg" className="num">{num(r.received, 3)}</td>
                    <td data-l="Reason">{r.reject_reason || '—'}</td>
                    <td data-l="Quality"><QualityBadge q={r.quality} /></td>
                    <td data-l="Date" className="nowrap">{when(r.confirmed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
    </>
  )
}

// ---------------------------------------------------------------- vendors

function VendorForm({ v, onDone }: { v: Partial<Vendor> | null; onDone: (saved: boolean) => void }) {
  const [f, setF] = useState({ name: v?.name || '', code: v?.code || '', phone: v?.phone || '', rms_id: v?.rms_id || '', notes: v?.notes || '', active: v?.active ?? 1 })
  const [err, setErr] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      const body = { ...f, name: f.name.trim(), code: f.code || null, phone: f.phone || null, rms_id: f.rms_id || null, notes: f.notes || null }
      if (v?.id) await patch(`/api/vendors/${v.id}`, body)
      else await post('/api/vendors', body)
      onDone(true)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={v?.id ? `Edit ${v.name}` : 'Add a vendor'} onClose={() => onDone(false)}>
      <form className="stackform" onSubmit={submit}>
        <label>Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required autoFocus /></label>
        <div className="formgrid">
          <label>Code<input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></label>
          <label>Phone<input value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} type="tel" /></label>
          <label>RMS vendor id<input value={f.rms_id} onChange={(e) => setF({ ...f, rms_id: e.target.value })} /></label>
        </div>
        <label>Notes<input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></label>
        {v?.id && (
          <label className="check-row"><input type="checkbox" checked={!!f.active} onChange={(e) => setF({ ...f, active: e.target.checked ? 1 : 0 })} /> Active</label>
        )}
        {err ? <ErrorBox error={err} /> : null}
        <button className="btn primary" disabled={busy || !f.name.trim()}>{busy ? 'Saving…' : 'Save'}</button>
      </form>
    </Modal>
  )
}

export function Vendors() {
  const q = useApi<Vendor[]>('/api/vendors')
  const [edit, setEdit] = useState<Partial<Vendor> | null | undefined>(undefined)
  return (
    <>
      <PageHead title="Vendors" sub="Demo vendors are fictional." actions={<button className="btn primary" onClick={() => setEdit(null)}><Plus size={18} /> Add vendor</button>} />
      <View q={q} empty={(d) => (d.length ? null : <Empty title="No vendors yet" />)}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>Name</th><th>Code</th><th>Phone</th><th>RMS id</th><th className="num">Confirmed deliveries</th><th>Notes</th><th /></tr></thead>
              <tbody>
                {d.map((v) => (
                  <tr key={v.id} className={v.active ? '' : 'inactive'}>
                    <td data-l="Name"><b>{v.name}</b> <DemoTag show={v.demo} /> {!v.active && <span className="chip mute">Inactive</span>}</td>
                    <td data-l="Code">{v.code || '—'}</td>
                    <td data-l="Phone">{v.phone || '—'}</td>
                    <td data-l="RMS id">{v.rms_id || '—'}</td>
                    <td data-l="Confirmed deliveries" className="num">{v.deliveries ?? 0}</td>
                    <td data-l="Notes" className="small">{v.notes || ''}</td>
                    <td><button className="btn sm" onClick={() => setEdit(v)}><Pencil size={14} /> Edit</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
      {edit !== undefined && <VendorForm v={edit} onDone={(s) => { setEdit(undefined); if (s) q.reload() }} />}
    </>
  )
}

// ---------------------------------------------------------------- catalogue

function convText(c: Record<string, number>) {
  return Object.entries(c).map(([u, k]) => `${u}=${k}`).join(', ')
}

function parseConv(t: string): Record<string, number> | string {
  const out: Record<string, number> = {}
  for (const part of t.split(',').map((s) => s.trim()).filter(Boolean)) {
    const m = part.match(/^([a-zA-Z]+)\s*=\s*(\d+(?:\.\d+)?)$/)
    if (!m) return `“${part}” should look like crate=20`
    out[m[1].toLowerCase()] = Number(m[2])
  }
  return out
}

function ProductForm({ p, onDone }: { p: Product | null; onDone: (saved: boolean) => void }) {
  const [f, setF] = useState({
    name: p?.name || '',
    aliases: (p?.aliases || []).join(', '),
    conversions: convText(p?.conversions || {}),
    ref_price: p?.ref_price ?? '',
    rms_id: p?.rms_id || '',
    active: p?.active ?? 1,
  })
  const [err, setErr] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const conv = parseConv(f.conversions)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (typeof conv === 'string') return
    setBusy(true)
    setErr(null)
    try {
      const body = {
        name: f.name.trim(),
        aliases: f.aliases.split(',').map((s) => s.trim()).filter(Boolean),
        conversions: conv,
        ref_price: f.ref_price === '' ? null : Number(f.ref_price),
        rms_id: f.rms_id || null,
        active: f.active,
      }
      if (p) await patch(`/api/products/${encodeURIComponent(p.key)}`, body)
      else await post('/api/products', body)
      onDone(true)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={p ? `Edit ${p.name}` : 'Add a product'} onClose={() => onDone(false)}>
      <form className="stackform" onSubmit={submit}>
        <label>Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required autoFocus /></label>
        <label>
          Other names (comma separated)
          <input value={f.aliases} onChange={(e) => setF({ ...f, aliases: e.target.value })} placeholder="tomatoes, tamatar, طماطم" />
          <small className="mute">Used to read receipts and voice. The first name is also the plural used for photo identification.</small>
        </label>
        <label>
          Approved conversions to kg
          <input value={f.conversions} onChange={(e) => setF({ ...f, conversions: e.target.value })} placeholder="crate=20, sack=25" />
          {typeof conv === 'string' ? <small className="bad-text">{conv}</small> : <small className="mute">Only these units are converted. Anything else needs a person.</small>}
        </label>
        <div className="formgrid">
          <label>Reference price<input type="number" step="any" min={0} value={f.ref_price} onChange={(e) => setF({ ...f, ref_price: e.target.value })} /></label>
          <label>RMS product id<input value={f.rms_id} onChange={(e) => setF({ ...f, rms_id: e.target.value })} /></label>
        </div>
        {p && <label className="check-row"><input type="checkbox" checked={!!f.active} onChange={(e) => setF({ ...f, active: e.target.checked ? 1 : 0 })} /> Active</label>}
        {err ? <ErrorBox error={err} /> : null}
        <button className="btn primary" disabled={busy || !f.name.trim() || typeof conv === 'string'}>{busy ? 'Saving…' : 'Save'}</button>
      </form>
    </Modal>
  )
}

export function Catalogue() {
  const q = useApi<Product[]>('/api/products')
  const [edit, setEdit] = useState<Product | null | undefined>(undefined)
  return (
    <>
      <PageHead title="Product catalogue" sub="Demo catalogue: fictional starter list. Base unit is kg." actions={<button className="btn primary" onClick={() => setEdit(null)}><Plus size={18} /> Add product</button>} />
      <View q={q} empty={(d) => (d.length ? null : <Empty title="No products yet" />)}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>Product</th><th>Other names</th><th>Conversions</th><th>RMS id</th><th /></tr></thead>
              <tbody>
                {d.map((p) => (
                  <tr key={p.key} className={p.active ? '' : 'inactive'}>
                    <td data-l="Product"><b>{p.name}</b> {!p.active && <span className="chip mute">Inactive</span>}</td>
                    <td data-l="Other names" className="small">{p.aliases.join(', ')}</td>
                    <td data-l="Conversions" className="small">{convText(p.conversions) || '—'}</td>
                    <td data-l="RMS id">{p.rms_id || '—'}</td>
                    <td><button className="btn sm" onClick={() => setEdit(p)}><Pencil size={14} /> Edit</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
      {edit !== undefined && <ProductForm p={edit} onDone={(s) => { setEdit(undefined); if (s) q.reload() }} />}
    </>
  )
}

// ---------------------------------------------------------------- audit

type AuditRow = { id: number; ts: string; username: string | null; action: string; entity: string; entity_id: string; detail: Record<string, unknown> }

export function Audit() {
  const [limit, setLimit] = useState(200)
  const [filter, setFilter] = useState('')
  const q = useApi<AuditRow[]>(`/api/audit?limit=${limit}`)
  return (
    <>
      <PageHead title="Audit log" sub="Every change, with the name typed on the device that made it. Newest first." />
      <div className="filters card">
        <label className="grow">Filter by person, action or record<input value={filter} onChange={(e) => setFilter(e.target.value)} /></label>
      </div>
      <View q={q} empty={(d) => (d.length ? null : <Empty title="Nothing recorded yet" />)}>
        {(d) => {
          const f = filter.toLowerCase()
          const shown = f ? d.filter((r) => `${r.username} ${r.action} ${r.entity} ${r.entity_id}`.toLowerCase().includes(f)) : d
          return (
            <section className="card">
              <table className="tbl stack">
                <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Record</th><th>Detail</th></tr></thead>
                <tbody>
                  {shown.map((r) => (
                    <tr key={r.id}>
                      <td data-l="When" className="nowrap">{when(r.ts)}</td>
                      <td data-l="Who">{r.username || '—'}</td>
                      <td data-l="Action"><code>{r.action}</code></td>
                      <td data-l="Record">{r.entity === 'delivery' ? <Link to={`/deliveries/${r.entity_id}`}>{r.entity_id}</Link> : `${r.entity} ${r.entity_id}`}</td>
                      <td data-l="Detail" className="small mono-wrap">{Object.keys(r.detail).length ? JSON.stringify(r.detail) : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {d.length >= limit && <button className="btn" onClick={() => setLimit(limit + 500)}>Load more</button>}
            </section>
          )
        }}
      </View>
    </>
  )
}

// ---------------------------------------------------------------- users

export function UsersPage() {
  return (
    <>
      <PageHead title="Users" />
      <section className="card narrow">
        <h2>Login is switched off for now</h2>
        <p>
          Each person types their name once on their device (top right). The name is sent with every request and written to
          the <Link to="/audit">audit log</Link>, so every change shows who made it.
        </p>
        <p>
          Because there is no login, anyone who can open this address can make changes. Keep the server on this computer or
          the local network only until accounts with roles (admin, manager, receiver, viewer) are switched on. The database
          already has a users table for that.
        </p>
      </section>
    </>
  )
}
