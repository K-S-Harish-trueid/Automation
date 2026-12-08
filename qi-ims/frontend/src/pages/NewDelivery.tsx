import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Camera, FileText, PlayCircle } from 'lucide-react'
import { post } from '../api'
import type { Delivery, Mode, Vendor } from '../types'
import { ErrorBox, Loading, PageHead, useApi } from '../ui'

export default function NewDelivery() {
  const [params] = useSearchParams()
  const initial = (params.get('mode') as Mode) || null
  const [mode, setMode] = useState<Mode | null>(initial)
  const [vendor, setVendor] = useState<string>('')
  const [busy, setBusy] = useState<string>('')
  const [err, setErr] = useState<unknown>(null)
  const vendors = useApi<Vendor[]>('/api/vendors')
  const nav = useNavigate()
  const [lastInitial, setLastInitial] = useState(initial)
  if (initial !== lastInitial) {
    setLastInitial(initial)
    setMode(initial)
  }

  const start = async () => {
    if (!mode) return
    setBusy('start')
    setErr(null)
    try {
      const d = await post<Delivery>('/api/deliveries', { mode, vendor_id: vendor ? Number(vendor) : null })
      nav(`/deliveries/${d.id}`)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy('')
    }
  }
  const demo = async () => {
    setBusy('demo')
    setErr(null)
    try {
      const d = await post<Delivery>('/api/demo/delivery')
      nav(`/deliveries/${d.id}`)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy('')
    }
  }

  return (
    <>
      <PageHead title="New delivery" sub="Choose how the goods arrived, then the vendor." />
      {err ? <ErrorBox error={err} /> : null}
      <div className="choice">
        <button className={`choice-card ${mode === 'no_receipt' ? 'on' : ''}`} onClick={() => setMode('no_receipt')} aria-pressed={mode === 'no_receipt'}>
          <Camera size={28} />
          <b>Receive without a receipt</b>
          <span className="mute">Photograph the crates, check what Qi finds, enter the weights and decide.</span>
        </button>
        <button className={`choice-card ${mode === 'receipt' ? 'on' : ''}`} onClick={() => setMode('receipt')} aria-pressed={mode === 'receipt'}>
          <FileText size={28} />
          <b>Receive with a receipt</b>
          <span className="mute">Read the vendor's receipt, then compare it line by line with what arrived.</span>
        </button>
      </div>
      <section className="card narrow">
        <label>
          Vendor
          {vendors.loading && !vendors.data ? (
            <Loading text="Loading vendors…" />
          ) : vendors.error && !vendors.data ? (
            <ErrorBox error={vendors.error} retry={vendors.reload} />
          ) : (
            <select value={vendor} onChange={(e) => setVendor(e.target.value)}>
              <option value="">{mode === 'receipt' ? 'Choose later (can be read from the receipt)' : 'Choose a vendor…'}</option>
              {(vendors.data || []).filter((v) => v.active).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}{v.demo ? ' (demo)' : ''}
                </option>
              ))}
            </select>
          )}
        </label>
        <div className="row gap">
          <button className="btn primary" disabled={!mode || !!busy} onClick={start}>
            {busy === 'start' ? 'Starting…' : 'Start receiving'}
          </button>
        </div>
      </section>
      <section className="card narrow demo-card">
        <h2>Try the demo delivery</h2>
        <p className="mute">
          Creates a delivery for a fictional demo vendor with one photo. The photo is a frame from an AI-generated product
          video: it is illustrative, not a real delivery.
        </p>
        <button className="btn" onClick={demo} disabled={!!busy}>
          <PlayCircle size={18} /> {busy === 'demo' ? 'Creating…' : 'Try the demo delivery'}
        </button>
      </section>
    </>
  )
}
