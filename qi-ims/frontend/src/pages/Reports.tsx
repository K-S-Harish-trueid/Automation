import { useState } from 'react'
import { Empty, PageHead, QUALITY_LABEL, View, ms, num, useApi } from '../ui'
import type { Quality } from '../types'

type R = {
  days: number
  grns: number
  by_vendor: { vendor: string; deliveries: number; received: number; accepted: number; rejected: number; mismatch_lines: number; lines: number; acceptance_rate: number | null }[]
  by_day: { day: string; accepted: number; rejected: number; deliveries: number }[]
  rejected_by_reason: Record<string, number>
  quality_counts: Record<string, number>
  ai_runs: { service: string; device: string; n: number; ok: number; avg_ms: number | null; max_ms: number | null; avg_load_ms: number | null }[]
}

function DayChart({ days }: { days: R['by_day'] }) {
  const max = Math.max(1, ...days.map((d) => d.accepted + d.rejected))
  return (
    <div className="daychart" role="img" aria-label="Accepted and rejected kilograms per day">
      {days.map((d) => (
        <div className="day" key={d.day} title={`${d.day}: ${num(d.accepted)} kg accepted, ${num(d.rejected)} kg rejected`}>
          <div className="day-bar">
            <i className="rej" style={{ height: `${(d.rejected / max) * 100}%` }} />
            <i className="acc" style={{ height: `${(d.accepted / max) * 100}%` }} />
          </div>
          <span>{d.day.slice(5)}</span>
        </div>
      ))}
    </div>
  )
}

function Bars({ data, unit = '' }: { data: [string, number][]; unit?: string }) {
  const max = Math.max(1, ...data.map(([, v]) => v))
  return (
    <div className="hbars">
      {data.map(([k, v]) => (
        <div className="hbar" key={k}>
          <span className="hbar-label">{k}</span>
          <span className="hbar-track"><i style={{ width: `${(v / max) * 100}%` }} /></span>
          <span className="num nowrap">{num(v)}{unit}</span>
        </div>
      ))}
    </div>
  )
}

export default function Reports() {
  const [days, setDays] = useState(30)
  const q = useApi<R>(`/api/reports?days=${days}`)
  return (
    <>
      <PageHead
        title="Reports and analytics"
        sub="From confirmed Goods Received Notes and measured AI runs only."
        actions={
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period">
            <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option><option value={365}>Last year</option>
          </select>
        }
      />
      <View q={q}>
        {(r) => (
          <>
            <div className="kpis"><div className="kpi"><span>Goods received notes</span><b>{r.grns}</b></div></div>
            {r.grns === 0 && <Empty title="No confirmed deliveries in this period" />}
            {r.grns > 0 && (
              <div className="grid2">
                <section className="card">
                  <h2>Accepted vs rejected per day (kg)</h2>
                  <DayChart days={r.by_day} />
                  <div className="legend-row small"><span className="legend acc">Accepted</span> <span className="legend rej">Rejected</span></div>
                </section>
                <section className="card">
                  <h2>Acceptance rate by vendor</h2>
                  <table className="tbl stack">
                    <thead><tr><th>Vendor</th><th className="num">Deliveries</th><th className="num">Received kg</th><th className="num">Accepted</th><th className="num">Mismatch lines</th></tr></thead>
                    <tbody>
                      {r.by_vendor.map((v) => (
                        <tr key={v.vendor}>
                          <td data-l="Vendor">{v.vendor}</td>
                          <td data-l="Deliveries" className="num">{v.deliveries}</td>
                          <td data-l="Received kg" className="num">{num(v.received)}</td>
                          <td data-l="Accepted" className="num">{v.acceptance_rate === null ? '—' : `${(v.acceptance_rate * 100).toFixed(1)} %`}</td>
                          <td data-l="Mismatch lines" className="num">{v.mismatch_lines} of {v.lines}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
                <section className="card">
                  <h2>Rejected kg by reason</h2>
                  {Object.keys(r.rejected_by_reason).length ? <Bars data={Object.entries(r.rejected_by_reason).sort((a, b) => b[1] - a[1])} unit=" kg" /> : <p className="mute">Nothing rejected.</p>}
                </section>
                <section className="card">
                  <h2>Quality of received lines</h2>
                  <Bars data={Object.entries(r.quality_counts).map(([k, v]) => [QUALITY_LABEL[k as Quality] ?? k, v] as [string, number]).sort((a, b) => b[1] - a[1])} />
                </section>
              </div>
            )}
            <section className="card">
              <h2>AI latency (measured)</h2>
              {r.ai_runs.length === 0 ? (
                <p className="mute">No AI runs recorded in this period. Timings appear here once the models run on the laptop.</p>
              ) : (
                <table className="tbl stack">
                  <thead><tr><th>Service</th><th>Device</th><th className="num">Runs</th><th className="num">Succeeded</th><th className="num">Average</th><th className="num">Slowest</th><th className="num">Average load</th></tr></thead>
                  <tbody>
                    {r.ai_runs.map((a) => (
                      <tr key={`${a.service}-${a.device}`}>
                        <td data-l="Service">{a.service}</td><td data-l="Device">{a.device}</td>
                        <td data-l="Runs" className="num">{a.n}</td><td data-l="Succeeded" className="num">{a.ok}</td>
                        <td data-l="Average" className="num">{ms(a.avg_ms)}</td><td data-l="Slowest" className="num">{ms(a.max_ms)}</td>
                        <td data-l="Average load" className="num">{ms(a.avg_load_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          </>
        )}
      </View>
    </>
  )
}
