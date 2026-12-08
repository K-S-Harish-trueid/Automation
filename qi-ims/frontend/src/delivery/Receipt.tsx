import { useRef, useState } from 'react'
import { FileText, Plus, Trash2, TriangleAlert, Upload } from 'lucide-react'
import { del, patch, post, upload } from '../api'
import type { Delivery, Line, Product, Vendor } from '../types'
import { ErrorBox, Processing } from '../ui'
import { NumField, ProductSelect, TextField } from './common'

const UNITS = ['kg', 'g', 'crate', 'sack', 'box', 'pc', 'bunch']

function BilledRow({ line, products, readOnly, onChange }: { line: Line; products: Product[]; readOnly: boolean; onChange: (d: Delivery) => void }) {
  const [err, setErr] = useState<unknown>(null)
  const save = async (body: Record<string, unknown>) => {
    setErr(null)
    try {
      onChange(await patch<Delivery>(`/api/lines/${line.id}`, body))
    } catch (e) {
      setErr(e)
    }
  }
  const remove = async () => {
    if (!window.confirm(`Remove the receipt line “${line.billed_text || line.name}”?`)) return
    try {
      onChange(await del<Delivery>(`/api/lines/${line.id}`))
    } catch (e) {
      setErr(e)
    }
  }
  const m = line.quality_detail?.receipt_match
  const warnings = [...(line.quality_detail?.warnings || [])]
  if (m && m.status !== 'matched') warnings.push(`name not matched to the catalogue${m.catalogue_item ? ` (closest: ${m.catalogue_item})` : ''}`)
  if (!line.product_key) warnings.push('choose the product')
  return (
    <>
      <tr>
        <td data-l="As written">
          <TextField value={line.billed_text} label="Item as written on the receipt" disabled={readOnly} onSave={(v) => save({ billed_text: v })} />
        </td>
        <td data-l="Product">
          <ProductSelect
            products={products}
            value={line.product_key}
            disabled={readOnly}
            onChange={(k) => save({ product_key: k, identity: 'confirmed' })}
          />
        </td>
        <td data-l="Billed qty">
          <NumField value={line.billed_qty} label="Billed quantity" disabled={readOnly} onSave={(v) => save({ billed_qty: v })} />
        </td>
        <td data-l="Unit">
          <select aria-label="Billed unit" value={line.billed_unit || 'kg'} disabled={readOnly} onChange={(e) => save({ billed_unit: e.target.value })}>
            {[...new Set([...UNITS, line.billed_unit || 'kg'])].map((u) => <option key={u}>{u}</option>)}
          </select>
        </td>
        <td data-l="Price">
          <NumField value={line.billed_price} label="Unit price" disabled={readOnly} onSave={(v) => save({ billed_price: v })} />
        </td>
        <td data-l="Warnings" className="small warn-text">{warnings.join('; ')}</td>
        <td>
          {!readOnly && (
            <button className="icon-btn" onClick={remove} aria-label="Remove receipt line">
              <Trash2 size={16} />
            </button>
          )}
        </td>
      </tr>
      {err ? (
        <tr>
          <td colSpan={7}><ErrorBox error={err} /></td>
        </tr>
      ) : null}
    </>
  )
}

export default function Receipt({
  d,
  products,
  vendors,
  readOnly,
  onChange,
}: {
  d: Delivery
  products: Product[]
  vendors: Vendor[]
  readOnly: boolean
  onChange: (d: Delivery) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [err, setErr] = useState<unknown>(null)
  const [ocrError, setOcrError] = useState<string | null>(null)
  const [dupWarning, setDupWarning] = useState<string | null>(null)
  const [newKey, setNewKey] = useState('')

  const send = async (files: FileList | null) => {
    const f = files?.[0]
    if (!f) return
    setBusy(Date.now())
    setErr(null)
    setOcrError(null)
    try {
      const form = new FormData()
      form.append('file', f)
      const out = await upload<Delivery>(`/api/deliveries/${d.id}/receipt`, form)
      setOcrError(out.ocr_error || null)
      setDupWarning(out.duplicate_warning || null)
      onChange(out)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(null)
      if (input.current) input.current.value = ''
    }
  }
  const saveHead = async (body: Record<string, unknown>) => {
    setErr(null)
    try {
      onChange(await patch<Delivery>(`/api/deliveries/${d.id}`, body))
    } catch (e) {
      setErr(e)
    }
  }
  const addLine = async () => {
    setErr(null)
    try {
      onChange(await post<Delivery>(`/api/deliveries/${d.id}/lines`, { product_key: newKey, billed_qty: null, billed_unit: 'kg', source: 'receipt' }))
      setNewKey('')
    } catch (e) {
      setErr(e)
    }
  }
  const billed = d.lines.filter((l) => l.source === 'receipt' || l.billed_qty !== null || l.billed_text)
  const used = new Set(d.lines.map((l) => l.product_key))

  return (
    <section className="card">
      <div className="section-head">
        <h2>What the vendor says was delivered</h2>
        {!readOnly && (
          <label className="btn">
            <Upload size={18} /> {d.receipt_image_url ? 'Replace receipt photo' : 'Upload or photograph the receipt'}
            <input ref={input} type="file" accept="image/*" capture="environment" hidden onChange={(e) => send(e.target.files)} />
          </label>
        )}
      </div>
      {busy !== null && <Processing text="Reading the receipt with Nuqta OCR. This can take up to a minute or two." started={busy} />}
      {err ? <ErrorBox error={err} /> : null}
      {ocrError && (
        <div className="alert warn" role="alert">
          <TriangleAlert size={18} />
          <div>
            <b>Receipt reader not available: </b>
            {ocrError.replace(/^Receipt reader \(Nuqta OCR\) is not available: /, '')}
            <div className="small">The receipt photo is saved. Type the header and lines below by hand.</div>
          </div>
        </div>
      )}
      {dupWarning && (
        <div className="alert bad" role="alert">
          <TriangleAlert size={18} /> <div><b>Possible duplicate receipt: </b>{dupWarning}</div>
        </div>
      )}
      <div className="receipt">
        <div className="receipt-img">
          {d.receipt_image_url ? (
            <a href={d.receipt_image_url} target="_blank" rel="noreferrer" title="Open full size">
              <img src={d.receipt_image_url} alt="Receipt" />
            </a>
          ) : (
            <div className="state empty small">
              <FileText size={28} /> No receipt photo yet. You can still type the receipt.
            </div>
          )}
        </div>
        <div className="receipt-form">
          <div className="formgrid">
            <label>
              Vendor
              <select value={d.vendor_id ?? ''} disabled={readOnly} onChange={(e) => saveHead({ vendor_id: e.target.value ? Number(e.target.value) : null })}>
                <option value="">Choose…</option>
                {vendors.map((v) => (
                  <option key={v.id} value={v.id}>{v.name}{v.demo ? ' (demo)' : ''}</option>
                ))}
              </select>
              {d.receipt?.supplier && <small className="mute">Read on receipt: {d.receipt.supplier}</small>}
            </label>
            <label>
              Receipt number
              <TextField value={d.receipt_ref} label="Receipt number" disabled={readOnly} onSave={(v) => saveHead({ receipt_ref: v.trim() || null })} />
            </label>
            <label>
              Date
              <TextField value={d.receipt_date} label="Receipt date" type="date" disabled={readOnly} onSave={(v) => saveHead({ receipt_date: v || null })} />
            </label>
            <label>
              Total {d.receipt_currency ? `(${d.receipt_currency})` : ''}
              <NumField value={d.receipt_total} label="Receipt total" disabled={readOnly} onSave={(v) => saveHead({ receipt_total: v })} />
            </label>
          </div>
          {d.receipt_checks.length > 0 && (
            <div className="alert warn small">
              <TriangleAlert size={16} />
              <ul>{d.receipt_checks.map((c, i) => <li key={i}>{c.text}</li>)}</ul>
            </div>
          )}
          <div className="scroll">
            <table className="tbl stack billed">
              <thead>
                <tr><th>Item as written</th><th>Product</th><th>Billed qty</th><th>Unit</th><th>Unit price</th><th>Warnings</th><th /></tr>
              </thead>
              <tbody>
                {billed.length === 0 && (
                  <tr><td colSpan={7} className="mute">No receipt lines yet.</td></tr>
                )}
                {billed.map((l) => (
                  <BilledRow key={l.id} line={l} products={products} readOnly={readOnly} onChange={onChange} />
                ))}
              </tbody>
            </table>
          </div>
          {!readOnly && (
            <div className="row gap wrap">
              <ProductSelect products={products.filter((p) => !used.has(p.key))} value={newKey} onChange={setNewKey} placeholder="Add a receipt line by hand…" label="Add receipt line" />
              <button className="btn" disabled={!newKey} onClick={addLine}>
                <Plus size={16} /> Add line
              </button>
            </div>
          )}
          {d.receipt?.raw_text && (
            <details className="small">
              <summary>Text read by OCR</summary>
              <pre>{d.receipt.raw_text}</pre>
            </details>
          )}
        </div>
      </div>
    </section>
  )
}
