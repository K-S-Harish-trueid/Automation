import { useRef, useState } from 'react'
import { Camera, CheckCircle2, ScanSearch, Trash2, TriangleAlert } from 'lucide-react'
import { del, get, post, upload } from '../api'
import type { Delivery, Photo } from '../types'
import { DemoTag, ErrorBox, Processing, ms } from '../ui'
import { photoNo, regionTone, type RegionRef } from './common'

const STAGE_NAME: Record<string, string> = { detect: 'Detection', identify: 'Identification and quality', vlm: 'Visual reasoning' }

function PhotoCard({
  d,
  photo,
  readOnly,
  onChange,
  onOpen,
}: {
  d: Delivery
  photo: Photo
  readOnly: boolean
  onChange: (d: Delivery) => void
  onOpen: (r: RegionRef) => void
}) {
  const [started, setStarted] = useState<number | null>(null)
  const [err, setErr] = useState<unknown>(null)
  const a = photo.analysis
  const regions = a?.regions || []
  const dups = regions.filter((r) => r.possible_duplicate_of).length
  const check = photo.image_check

  const analyse = async () => {
    setStarted(Date.now())
    setErr(null)
    try {
      onChange(await post<Delivery>(`/api/photos/${photo.id}/analyze`, {}))
    } catch (e) {
      setErr(e)
    } finally {
      setStarted(null)
    }
  }
  const remove = async () => {
    if (!window.confirm('Remove this photo? Its boxes are removed from the product evidence.')) return
    setErr(null)
    try {
      await del(`/api/photos/${photo.id}`)
      onChange(await get<Delivery>(`/api/deliveries/${d.id}`))
    } catch (e) {
      setErr(e)
    }
  }

  return (
    <div className="photo-card">
      <div className="photo-head">
        <b>Photo {photoNo(d, photo.id)}</b>
        <DemoTag show={photo.demo} text="Illustrative: AI-generated video frame" />
        <span className="spacer" />
        {!readOnly && (
          <>
            <button className="btn primary sm" onClick={analyse} disabled={started !== null}>
              <ScanSearch size={16} /> {a ? 'Analyse again' : 'Analyse photo'}
            </button>
            <button className="icon-btn" onClick={remove} aria-label="Remove photo" disabled={started !== null}>
              <Trash2 size={18} />
            </button>
          </>
        )}
      </div>
      <div className="photo-frame">
        <img src={photo.url} alt={`Delivery photo ${photoNo(d, photo.id)}`} />
        {regions.map((r) => {
          const tone = regionTone(r)
          const [x, y, w, h] = r.box
          const whole = r.label === 'whole photo'
          const name = r.identity?.key ? r.identity.name : 'Check it'
          return (
            <button
              key={r.n}
              className={`box ${tone} ${whole ? 'whole' : ''}`}
              style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }}
              onClick={() => onOpen({ photo, region: r })}
              aria-label={`Region ${r.n}: ${name}`}
              title={
                r.possible_duplicate_of
                  ? `Possibly the same crate as photo ${photoNo(d, r.possible_duplicate_of.photo_id)} #${r.possible_duplicate_of.n}`
                  : name
              }
            >
              <span className="box-tag">
                {r.n}
                <span className="box-name">{tone === 'dup' ? 'same crate?' : tone === 'check' ? `${name} · check it` : name}</span>
              </span>
            </button>
          )
        })}
        {started !== null && <div className="photo-busy" />}
      </div>
      {started !== null && <Processing text="Analysing: detection, identification and quality. This can take 10–30 seconds." started={started} />}
      {err ? <ErrorBox error={err} prefix={undefined} /> : null}
      <div className="photo-info">
        {check &&
          (check.ok ? (
            <span className="ok-text small"><CheckCircle2 size={14} /> Image check passed ({check.metrics.width}×{check.metrics.height})</span>
          ) : (
            <div className="warn-text small">
              <TriangleAlert size={14} /> Image check: {check.issues.join('; ')}
            </div>
          ))}
        {a && (
          <>
            <div className="small">
              {regions.length} region{regions.length === 1 ? '' : 's'} found
              {dups > 0 && ` · ${dups} possible duplicate${dups === 1 ? '' : 's'} not counted`}
              {a.how && ` · ${a.how === 'containers' ? 'crates' : a.how === 'produce' ? 'produce' : 'whole photo'}`}
              {a.total_ms !== undefined && ` · ${ms(a.total_ms)} measured`}
            </div>
            {Object.entries(a.stages)
              .filter(([, s]) => !s.ok)
              .map(([k, s]) => (
                <div key={k} className="warn-text small">
                  {STAGE_NAME[k] || k} not available: {s.error}
                </div>
              ))}
            {regions
              .filter((r) => r.possible_duplicate_of)
              .map((r) => (
                <div key={r.n} className="mute small">
                  #{r.n}: possibly the same crate as photo {photoNo(d, r.possible_duplicate_of!.photo_id)} #{r.possible_duplicate_of!.n}. Not counted.
                </div>
              ))}
          </>
        )}
      </div>
    </div>
  )
}

export default function Photos({
  d,
  readOnly,
  onChange,
  onOpen,
}: {
  d: Delivery
  readOnly: boolean
  onChange: (d: Delivery) => void
  onOpen: (r: RegionRef) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [err, setErr] = useState<unknown>(null)

  const add = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setBusy(Date.now())
    setErr(null)
    try {
      // one request per photo so a duplicate photo does not stop the others
      const errors: unknown[] = []
      for (const f of Array.from(files)) {
        const form = new FormData()
        form.append('files', f)
        try {
          await upload<Photo[]>(`/api/deliveries/${d.id}/photos`, form)
        } catch (e) {
          errors.push(e)
        }
      }
      onChange(await get<Delivery>(`/api/deliveries/${d.id}`))
      if (errors.length) setErr(errors[0])
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(null)
      if (input.current) input.current.value = ''
    }
  }

  return (
    <section className="card">
      <div className="section-head">
        <h2>Photos of the goods</h2>
        {!readOnly && (
          <label className="btn">
            <Camera size={18} /> Take or upload photos
            <input
              ref={input}
              type="file"
              accept="image/*"
              capture="environment"
              multiple
              hidden
              onChange={(e) => add(e.target.files)}
            />
          </label>
        )}
      </div>
      <p className="mute small">
        Take several photos if the crates do not fit in one. A crate that looks like one already seen in another photo is
        shown grey and dashed and is not counted. Boxes: <span className="legend good">identified, good</span>{' '}
        <span className="legend check">check it</span> <span className="legend dup">possible duplicate</span>. Weights are
        never estimated from photos.
      </p>
      {busy !== null && <Processing text="Uploading and checking the photos…" started={busy} />}
      {err ? <ErrorBox error={err} /> : null}
      {d.photos.length === 0 ? (
        <div className="state empty small">No photos yet.</div>
      ) : (
        <div className="photos">
          {d.photos.map((p) => (
            <PhotoCard key={p.id} d={d} photo={p} readOnly={readOnly} onChange={onChange} onOpen={onOpen} />
          ))}
        </div>
      )}
    </section>
  )
}
