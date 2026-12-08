import { useEffect, useRef, useState } from 'react'
import { Check, Mic, Square } from 'lucide-react'
import { post, upload } from '../api'
import type { Delivery, VoiceParse, VoiceProposal } from '../types'
import { ErrorBox, Processing } from '../ui'

const ACTION: Record<VoiceProposal['action'], string> = {
  set_received: 'Set received',
  reject: 'Reject',
  confirm: 'Confirm product',
}

function describe(p: VoiceProposal): string {
  if (p.action === 'confirm') return `Confirm that ${p.name} is the right product`
  const q = `${p.qty} ${p.unit || 'kg'}`
  return p.action === 'reject' ? `Reject ${q} of ${p.name}` : `${p.name}: received ${q}`
}

export default function Voice({ d, readOnly, onChange }: { d: Delivery; readOnly: boolean; onChange: (d: Delivery) => void }) {
  const [text, setText] = useState('')
  const [heard, setHeard] = useState<string | null>(null)
  const [result, setResult] = useState<VoiceParse | null>(null)
  const [applied, setApplied] = useState<Set<number>>(new Set())
  const [busy, setBusy] = useState<{ what: string; at: number } | null>(null)
  const [err, setErr] = useState<unknown>(null)
  const [rec, setRec] = useState<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const canRecord = typeof window !== 'undefined' && 'MediaRecorder' in window && !!navigator.mediaDevices?.getUserMedia

  useEffect(() => () => rec?.stream.getTracks().forEach((t) => t.stop()), [rec])

  const parse = async (t: string) => {
    if (!t.trim()) return
    setBusy({ what: 'Reading the command…', at: Date.now() })
    setErr(null)
    try {
      setResult(await post<VoiceParse>(`/api/deliveries/${d.id}/voice/parse`, { text: t }))
      setApplied(new Set())
    } catch (e) {
      setErr(e)
    } finally {
      setBusy(null)
    }
  }

  const start = async () => {
    setErr(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const r = new MediaRecorder(stream)
      chunks.current = []
      r.ondataavailable = (e) => e.data.size && chunks.current.push(e.data)
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop())
        setRec(null)
        const blob = new Blob(chunks.current, { type: r.mimeType || 'audio/webm' })
        const form = new FormData()
        form.append('file', blob, `voice.${(r.mimeType || 'audio/webm').includes('ogg') ? 'ogg' : r.mimeType.includes('mp4') ? 'm4a' : 'webm'}`)
        setBusy({ what: 'Turning speech into text (Whisper)…', at: Date.now() })
        try {
          const out = await upload<{ text: string }>('/api/voice/transcribe', form)
          setHeard(out.text)
          setText(out.text)
          setBusy(null)
          await parse(out.text)
        } catch (e) {
          setErr(e)
          setBusy(null)
        }
      }
      r.start()
      setRec(r)
    } catch (e) {
      setErr(
        new Error(
          window.isSecureContext
            ? `Microphone not available: ${e instanceof Error ? e.message : String(e)}`
            : 'Microphone not available: browsers allow it only on https or on this computer (127.0.0.1). Type the command instead.',
        ),
      )
    }
  }

  const apply = async (i: number, p: VoiceProposal) => {
    setErr(null)
    try {
      onChange(await post<Delivery>(`/api/deliveries/${d.id}/voice/apply`, { proposal: p }))
      setApplied((s) => new Set(s).add(i))
    } catch (e) {
      setErr(e)
    }
  }

  if (readOnly) return null
  return (
    <section className="card">
      <h2>Speak it or type it</h2>
      <p className="mute small">
        For example: “Tomato 10 kilograms, onion fifteen point five kilo”, “Reject 2 kg of potatoes”, “Confirm cucumber”. Each
        change is shown first and applies only when you tap Apply. Voice can never confirm the whole delivery.
      </p>
      <form
        className="row gap wrap"
        onSubmit={(e) => {
          e.preventDefault()
          setHeard(null)
          parse(text)
        }}
      >
        <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type what was delivered…" aria-label="Voice or typed command" />
        <button className="btn" disabled={!text.trim() || !!busy}>Read it</button>
        {canRecord &&
          (rec ? (
            <button type="button" className="btn danger" onClick={() => rec.stop()}>
              <Square size={16} /> Stop
            </button>
          ) : (
            <button type="button" className="btn" onClick={start} disabled={!!busy}>
              <Mic size={16} /> Speak
            </button>
          ))}
      </form>
      {rec && <div className="recording small"><span className="rec-dot" /> Recording… tap Stop when you finish.</div>}
      {busy && <Processing text={busy.what} started={busy.at} />}
      {err ? <ErrorBox error={err} prefix={undefined} /> : null}
      {result && (
        <div className="voice-out">
          {heard !== null && <p className="small">Heard: “{heard}”</p>}
          <p className="small mute">Understood as: “{result.normalised}”</p>
          {result.proposals.length === 0 && <p className="small">No changes found in that.</p>}
          <div className="proposals">
            {result.proposals.map((p, i) => (
              <div key={i} className={`proposal ${applied.has(i) ? 'done' : ''}`}>
                <div>
                  <span className="chip mute">{ACTION[p.action]}</span>
                  <div><b>{describe(p)}</b></div>
                  <div className="mute small">
                    from “{p.text}”{p.action !== 'confirm' && p.unit_heard === false ? ' · no unit heard, kg assumed' : ''}
                  </div>
                </div>
                <button className="btn primary sm" disabled={applied.has(i)} onClick={() => apply(i, p)}>
                  <Check size={14} /> {applied.has(i) ? 'Applied' : 'Apply'}
                </button>
              </div>
            ))}
          </div>
          {result.refused.map((r, i) => (
            <div key={`r${i}`} className="alert warn small">Not done: “{r.text}”. {r.reason}</div>
          ))}
          {result.unclear.map((r, i) => (
            <div key={`u${i}`} className="alert muted small">Did not understand “{r.text}”: {r.reason}</div>
          ))}
        </div>
      )}
    </section>
  )
}
