import { useState } from 'react'
import { Check } from 'lucide-react'
import { patch, post } from '../api'
import type { Delivery, Product, Quality } from '../types'
import { ErrorBox, Modal, QUALITY_LABEL, QualityBadge } from '../ui'
import { Crop, ProductSelect, lineForRegion, photoNo, type RegionRef } from './common'

const CROP_INSET = 0.06 // same trim as backend ai/detect.crop(), so quality tiles line up with the crop

export default function CheckDialog({
  d,
  at,
  products,
  readOnly,
  onChange,
  onClose,
}: {
  d: Delivery
  at: RegionRef
  products: Product[]
  readOnly: boolean
  onChange: (d: Delivery) => void
  onClose: () => void
}) {
  const { photo, region } = at
  const line = lineForRegion(d, photo.id, region.n)
  const idn = region.identity
  const q = region.quality
  const [key, setKey] = useState<string>(line?.product_key || idn?.key || '')
  const [quality, setQuality] = useState<Quality>(line?.quality || q?.status || 'not_checked')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState<unknown>(null)
  const [saved, setSaved] = useState('')

  const run = async (what: string, fn: () => Promise<Delivery>) => {
    setBusy(what)
    setErr(null)
    setSaved('')
    try {
      onChange(await fn())
      setSaved(what)
    } catch (e) {
      setErr(e)
    } finally {
      setBusy('')
    }
  }
  const confirmProduct = () =>
    run('product', () =>
      line
        ? patch<Delivery>(`/api/lines/${line.id}`, { identity: 'confirmed', product_key: key })
        : post<Delivery>(`/api/deliveries/${d.id}/lines`, { product_key: key, source: 'detection' }),
    )
  const saveQuality = () => line && run('quality', () => patch<Delivery>(`/api/lines/${line.id}`, { quality }))

  const dup = region.possible_duplicate_of
  return (
    <Modal title={`Check it: photo ${photoNo(d, photo.id)}, #${region.n}`} onClose={onClose} wide>
      <div className="checkdlg">
        <div className="check-img">
          <Crop photo={photo} box={region.box} inset={q?.tiles?.length ? CROP_INSET : 0} maxWidth={520}>
            {(q?.suspicious || []).map((t, i) => (
              <span
                key={i}
                className="tile"
                style={{ left: `${t.box[0] * 100}%`, top: `${t.box[1] * 100}%`, width: `${t.box[2] * 100}%`, height: `${t.box[3] * 100}%` }}
                title={`${t.worst} (${Math.round(t.worst_share * 100)}%)`}
              />
            ))}
          </Crop>
          {(q?.suspicious?.length ?? 0) > 0 && <p className="small mute">Red outlines: areas the quality check found suspicious.</p>}
          {dup && (
            <div className="alert muted small">
              Possibly the same crate as photo {photoNo(d, dup.photo_id)} #{dup.n}
              {region.duplicate_similarity ? ` (similarity ${region.duplicate_similarity})` : ''}. It is not counted.
            </div>
          )}
        </div>
        <div className="check-side">
          <h3>What is it?</h3>
          {!idn ? (
            <p className="mute">Not identified: the identification model was not available for this photo. Choose the product.</p>
          ) : (
            <>
              <p className="small mute">
                {idn.status === 'identified' ? 'Identified' : idn.status === 'unknown' ? `Looks like ${idn.name}` : 'Uncertain'} · scores are the
                model's relative share between catalogue names, not a probability of being right.
              </p>
              <div className="suggest">
                {idn.top.map((t) => (
                  <button
                    key={t.key!}
                    className={`suggest-btn ${key === t.key ? 'on' : ''}`}
                    onClick={() => setKey(t.key!)}
                    disabled={readOnly}
                    aria-pressed={key === t.key}
                  >
                    <b>{t.name}</b>
                    <span className="mute small">{Math.round(t.p * 100)}%</span>
                  </button>
                ))}
              </div>
            </>
          )}
          <label>
            Product
            <ProductSelect products={products} value={key} onChange={setKey} disabled={readOnly} />
          </label>
          {line && (
            <p className="small mute">
              Line: <b>{line.name}</b> · {line.identity === 'confirmed' ? 'identity confirmed' : 'identity not confirmed yet'}
            </p>
          )}
          {!readOnly && (
            <button className="btn primary" disabled={!key || busy !== ''} onClick={confirmProduct}>
              <Check size={16} /> {busy === 'product' ? 'Saving…' : 'Confirm product'}
            </button>
          )}
          {saved === 'product' && <span className="ok-text small"> Saved.</span>}

          <h3>Visible quality</h3>
          {!q ? (
            <p className="mute">Not checked by AI for this region. Record the quality yourself below.</p>
          ) : (
            <div className="qbox">
              <QualityBadge q={q.status} />
              {q.reasons.length > 0 && (
                <ul className="small">
                  {q.reasons.map((r) => <li key={r}>{r}</li>)}
                </ul>
              )}
              {q.defects.length > 0 && <p className="small">Defects seen: {q.defects.join(', ')}</p>}
              {q.vlm?.note && <p className="small">Visual reasoning: {q.vlm.note}</p>}
              {q.method && <p className="small mute">Method: {q.method}</p>}
              <p className="small mute">{q.note || 'Visible appearance only. A photo cannot show firmness, internal condition or food safety.'}</p>
              <p className="small mute">The AI quality result is a suggestion. Confirm it or change it.</p>
            </div>
          )}
          {line && !readOnly && (
            <div className="row gap wrap">
              <label className="grow">
                Quality for {line.name} (whole line)
                <select value={quality} onChange={(e) => setQuality(e.target.value as Quality)}>
                  {(Object.keys(QUALITY_LABEL) as Quality[]).map((k) => (
                    <option key={k} value={k}>{QUALITY_LABEL[k]}</option>
                  ))}
                </select>
              </label>
              <button className="btn" onClick={saveQuality} disabled={busy !== ''}>
                {busy === 'quality' ? 'Saving…' : 'Set quality'}
              </button>
              {saved === 'quality' && <span className="ok-text small">Saved.</span>}
            </div>
          )}
          {err ? <ErrorBox error={err} /> : null}
        </div>
      </div>
    </Modal>
  )
}
