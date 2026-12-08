import { useState } from 'react'
import { patch } from '../api'
import type { CompStatus, Delivery } from '../types'
import { COMP_LABEL, CompChip, ErrorBox, QualityBadge, num } from '../ui'
import { NumField } from './common'

const ORDER: CompStatus[] = ['ok', 'missing', 'extra', 'short', 'over', 'quality', 'unit_unknown', 'unidentified', 'pending']

export function SummaryBar({ summary }: { summary: Record<string, number> }) {
  const total = ORDER.reduce((t, k) => t + (summary[k] || 0), 0)
  if (!total) return null
  return (
    <div className="sumbar">
      <div className="sumbar-track" aria-hidden>
        {ORDER.filter((k) => summary[k]).map((k) => (
          <i key={k} className={`s-${k}`} style={{ width: `${(summary[k] / total) * 100}%` }} />
        ))}
      </div>
      <div className="sumbar-legend">
        {ORDER.filter((k) => summary[k]).map((k) => (
          <span key={k} className="nowrap">
            <i className={`s-${k}`} /> {COMP_LABEL[k]} {summary[k]}
          </span>
        ))}
      </div>
    </div>
  )
}

export default function ComparisonTable({ d, readOnly, onChange }: { d: Delivery; readOnly: boolean; onChange: (d: Delivery) => void }) {
  const [err, setErr] = useState<unknown>(null)
  const save = async (lineId: number, body: Record<string, unknown>) => {
    setErr(null)
    try {
      onChange(await patch<Delivery>(`/api/lines/${lineId}`, body))
    } catch (e) {
      setErr(e)
    }
  }
  const rows = d.comparison.rows
  const missing = rows.filter((r) => r.status === 'missing')
  return (
    <section className="card">
      <h2>Receipt vs. received, line by line</h2>
      {missing.length > 0 && (
        <div className="alert bad">
          <b>On the receipt but not received:</b> {missing.map((r) => r.name).join(', ')}
        </div>
      )}
      <SummaryBar summary={d.comparison.summary} />
      {err ? <ErrorBox error={err} /> : null}
      {rows.length === 0 ? (
        <div className="state empty small">Nothing to compare yet.</div>
      ) : (
        <div className="scroll">
          <table className="tbl stack comp">
            <thead>
              <tr>
                <th>Product</th><th>Status</th><th className="num">Billed (kg)</th><th className="num">Received (kg)</th>
                <th className="num">Accepted</th><th className="num">Rejected</th><th>Quality</th><th>Issues</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.line_id} className={`r-${r.status}`}>
                  <td data-l="Product">
                    <b>{r.name}</b>
                    {r.billed_text && r.billed_text !== r.name && <div className="mute small">“{r.billed_text}”</div>}
                  </td>
                  <td data-l="Status"><CompChip s={r.status} /></td>
                  <td data-l="Billed (kg)" className="num">{num(r.billed, 3)}</td>
                  <td data-l="Received (kg)" className="num">
                    {readOnly ? num(r.received, 3) : (
                      <NumField value={r.received} label={`Received kg of ${r.name}`} onSave={(v) => save(r.line_id, { received_qty: v })} />
                    )}
                  </td>
                  <td data-l="Accepted" className="num">{num(r.accepted, 3)}</td>
                  <td data-l="Rejected" className="num">{num(r.rejected, 3)}</td>
                  <td data-l="Quality"><QualityBadge q={r.quality} /></td>
                  <td data-l="Issues" className="small">{r.issues.join('; ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
